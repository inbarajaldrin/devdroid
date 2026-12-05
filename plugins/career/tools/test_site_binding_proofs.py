"""Proof matcher mechanics; these tests publish no browser-binding claims."""
import environment
from copy import deepcopy
import hashlib

import pytest

from runtime import Refused
from site_binding_proofs import READERS,COMMON_HELPERS,OPERABLE,REFUSAL,apply_catalog,binding_contract,fixture_proof


@pytest.fixture
def contract(tmp_path):
    code=tmp_path/'code';tools=code/'tools';tools.mkdir(parents=True)
    for name in (*READERS,*COMMON_HELPERS,'integrations.py'):(tools/name).write_text(('#' if name.endswith('.py') else '//')+' fixture contract bytes\n')
    check=binding_contract({'source':'example_page.py','symbol':'set_text','source_sha256':'a'*64,
        'facility':'integrations.OpenCLIBrowser.fill','expected_effects':[],'status':'requires-visible-proof'},
        source_file_sha256='b'*64,reader_sha256='c'*64,code=code)
    return code,check


def evidence(capability='operable'):
    return dict(status='passed',capability=capability,
        assertions=sorted(OPERABLE if capability=='operable' else REFUSAL),
        tests=['synthetic matcher fixture; no browser claim'],
        fixtures=[{'name':'matcher-only artifact','sha256':hashlib.sha256(b'fixture').hexdigest()}],effects=[])


def test_individual_exact_contract_matches_and_unknown_binding_stays_pending(contract):
    code,check=contract;proof=fixture_proof(check,evidence())
    other=dict(check,binding_id='d'*64,symbol='different')
    result=apply_catalog([check,other],{'version':1,'bindings':[proof]},code=code)
    assert result[0]['status']=='verified' and result[0]['readability']=='fixture-verified'
    assert result[1]['status']=='requires-visible-proof'
    assert apply_catalog([check],code=code)==[check]


@pytest.mark.parametrize('key,value',[('source_sha256','d'*64),('source_file_sha256','e'*64),
    ('reader_sha256','f'*64),('symbol','other'),('facility','integrations.OpenCLIBrowser.read')])
def test_source_or_reader_contract_drift_never_reuses_proof(contract,key,value):
    code,check=contract;proof=fixture_proof(check,evidence())
    changed=dict(check,**{key:value})
    assert apply_catalog([changed],{'version':1,'bindings':[proof]},code=code)[0]['status']=='requires-visible-proof'


def test_actual_core_byte_change_invalidates_even_precomputed_contract(contract):
    code,check=contract;proof=fixture_proof(check,evidence())
    (code/'tools/site-state.js').write_text('// changed normalized selector contract\n')
    assert apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]['status']=='requires-visible-proof'


@pytest.mark.parametrize('name',COMMON_HELPERS)
def test_actual_called_helper_change_invalidates_proof(contract,name):
    code,check=contract;proof=fixture_proof(check,evidence())
    (code/'tools'/name).write_text('# changed called helper\n')
    assert apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]['status']=='requires-visible-proof'


def test_unrelated_ui_does_not_invalidate_browser_contract(contract):
    code,check=contract;proof=fixture_proof(check,evidence())
    (code/'tools/serve.py').write_text('# unrelated UI change\n')
    assert apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]['status']=='verified'


def test_workflow_contract_tracks_entry_planner_and_browser_integration(contract):
    code,base=contract
    (code/'tools/workflow.py').write_text('# journey fixture\n')
    (code/'tools/entry_plans.py').write_text('# planner fixture\n')
    check=binding_contract(dict(base,facility='workflow.Workflow.dispatch'),source_file_sha256='b'*64,reader_sha256='c'*64,code=code)
    proof=fixture_proof(check,evidence());(code/'tools/entry_plans.py').write_text('# changed planner\n')
    assert apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]['status']=='requires-visible-proof'


@pytest.mark.parametrize('name',['workflow.py','site_adapters.py','submit-page.js'])
def test_native_read_and_final_guard_dependency_change_invalidates_binding(contract,name):
    code,check=contract;proof=fixture_proof(check,evidence())
    (code/'tools'/name).write_text('# changed called reader or final guard dependency\n')
    assert apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]['status']=='requires-visible-proof'


@pytest.mark.parametrize('name',['stored_files.py','stored_file_browser.py','stored-file-guard.js','stored-file-page.js'])
def test_optional_stored_file_helper_appearance_invalidates_browser_proof(contract,name):
    code,check=contract;proof=fixture_proof(check,evidence())
    assert check['core_contract']['files'][name] is None
    (code/'tools'/name).write_text('# newly installed stored-file helper\n')
    assert apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]['status']=='requires-visible-proof'


@pytest.mark.parametrize('statement',["from roles import run", "import roles as chosen", "import importlib\ndef load():return importlib.import_module('roles')", "from importlib import import_module as load\ndef call():return load('roles')"])
def test_local_python_import_closure_tracks_role_and_policy_data_without_execution(contract,statement):
    code,old=contract;tools=code/'tools'
    (tools/'integrations.py').write_text(statement+'\n')
    (tools/'roles.py').write_text("from review_policy import choose\nraise RuntimeError('NEVER IMPORT ORIGINAL CORE MODULE')\n")
    (tools/'review_policy.py').write_text('def choose():return True\n')
    check=binding_contract(old,source_file_sha256='b'*64,reader_sha256='c'*64,code=code)
    assert {'roles.py','review_policy.py'}<=set(check['core_contract']['files'])
    proof=fixture_proof(check,evidence());(tools/'review_policy.py').write_text('def choose():return False\n')
    assert apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]['status']=='requires-visible-proof'


def test_safe_refusal_records_deferred_readability_without_claiming_operation(contract):
    code,check=contract;proof=fixture_proof(check,evidence('refuses-unreadable-state'))
    result=apply_catalog([check],{'version':1,'bindings':[proof]},code=code)[0]
    assert result['status']=='verified' and result['readability']=='deferred'
    assert result['capability']=='refuses-unreadable-state'


def test_exact_refusal_catalog_never_completes_a_real_conversion(tmp_path):
    from site_adapter_import import convert,assert_complete
    source=tmp_path/'source';source.mkdir()
    (source/'example_page.py').write_text('STATE="() => ({title: \\"Fixture\\"})"\nclass Page:\n    pass\n')
    receipt=convert(source,tmp_path/'first')
    assert not receipt['pending'] and len(receipt['binding_checks'])==1
    check=receipt['binding_checks'][0]
    catalog={'version':1,'bindings':[fixture_proof(check,evidence('refuses-unreadable-state'))]}
    result=convert(source,tmp_path/'again',binding_catalog=catalog)
    assert result['binding_checks'][0]['status']=='verified'
    assert result['binding_checks'][0]['readability']=='deferred' and not result['complete']
    with pytest.raises(Refused) as error:assert_complete(result)
    assert error.value.code=='ADAPTER_BINDING_UNPROVEN'


def test_primitive_and_refusal_evidence_cannot_verify_automation_bundle(contract):
    code,check=contract;check=binding_contract(dict(check,status='requires-automation-proof',expected_effects=['upload','history','skills','links']),
        source_file_sha256=check['source_file_sha256'],reader_sha256=check['reader_sha256'],code=code)
    for item in (evidence(),evidence('refuses-unreadable-state')):
        with pytest.raises(Refused) as error:fixture_proof(check,item)
        assert error.value.code=='ADAPTER_AUTOMATION_UNPROVEN'
    complete=evidence();complete['effects']=list(check['expected_effects'])
    assert fixture_proof(check,complete)['evidence']['effects']==check['expected_effects']


@pytest.mark.parametrize('change',['status','assertions','tests','fixtures'])
def test_unpassed_or_incomplete_fixture_cannot_create_catalog_entry(contract,change):
    _,check=contract;item=evidence();item[change]='failed' if change=='status' else []
    with pytest.raises(Refused):fixture_proof(check,item)


def test_conflicting_catalog_entries_are_a_typed_refusal(contract):
    code,check=contract;proof=fixture_proof(check,evidence());other=deepcopy(proof)
    other['evidence']['fixtures'][0]['name']='different observed artifact'
    with pytest.raises(Refused) as error:apply_catalog([check],{'version':1,'bindings':[proof,other]},code=code)
    assert error.value.code=='ADAPTER_BINDING_CATALOG'
