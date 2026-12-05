"""Source evidence and public data adapter proofs using isolated observed-page fixtures."""
import environment
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from site_adapter_import import Source
from site_entry_bindings import render_entry_bindings


FIXTURE = Path(__file__).parent / 'fixtures/site-entry-bindings'


@pytest.fixture(scope='module')
def program(tmp_path_factory):
    rendered = render_entry_bindings(Source(FIXTURE), 'workday')
    assert rendered['pending'] == []
    root = tmp_path_factory.mktemp('entry-bindings')
    for name,text in rendered['files'].items():
        (root/name).write_text(text)
    return root,rendered


@pytest.fixture
def observed():
    return json.loads((FIXTURE/'current-page.json').read_text())


def call(program, observed):
    root,_ = program
    process = subprocess.run([sys.executable,'-I',str(root/'entry-bindings.py')],
        input=json.dumps(dict(operation='resolve-entries',context=observed['context'],arguments={'page':observed['page']})),
        text=True,capture_output=True,timeout=15)
    return process,json.loads(process.stdout)


def result(program, observed):
    process,payload = call(program,observed)
    assert process.returncode == 0 and payload['ok'] is True,payload
    return payload['data']


def test_source_is_only_ast_and_proof_is_a_subset(program):
    _,rendered = program
    assert rendered['command'] == dict(name='entry-bindings',site='workday',browser=False,transport='public',
        help='Bind current observed Workday entry fields to the chosen profile snapshot.')
    assert rendered['entry_resolver'] == dict(company='entry-bindings',arguments=['--helper','resolve-entries'],
        context_schema=rendered['context_schema'],version=1,enabled=True)
    assert rendered['replacements'] == {} and rendered['pending'] == []
    function = next(n for n in ast.parse((FIXTURE/'apply_workday.py').read_text()).body if isinstance(n,ast.FunctionDef))
    receipt, = rendered['proof']
    assert receipt['source_sha256'] == hashlib.sha256(ast.unparse(function).encode()).hexdigest()
    assert receipt['subset'] == 'current observed entry field bindings'
    rules = {r['aid']:r for r in rendered['entry_rules']}
    assert len(rules) == 13
    assert rules['formField-companyName']['item_path'] == 'employer'
    assert rules['formField-endDate']['when'] == dict(path='current',equals=False)
    emitted = rendered['files']['entry-bindings.py']
    assert 'ensure_blocks' not in emitted and 'must never execute' not in emitted
    assert 'import workday_page' not in emitted and 'import session' not in emitted


def test_current_entries_use_exact_observed_fields_and_profile_paths(program, observed):
    before = deepcopy(observed)
    data = result(program,observed)
    assert observed == before
    assert data['holds'] == []
    assert [(g['selector'],g['profile_path']) for g in data['groups']] == [('#work','work_history'),('#education','education')]
    work,edu = data['groups']
    assert work['observed_complete'] is True and edu['observed_complete'] is True
    assert [e['selector'] for e in work['entries']] == ['#job-new','#job-old']
    assert not any(f['item_path']=='end' for f in work['entries'][0]['fields'])
    old_end, = [f for f in work['entries'][1]['fields'] if f['item_path']=='end']
    assert old_end['selector'] == '#old-end' and old_end['when'] == dict(path='current',equals=False)
    assert edu['entries'][0]['save'] == observed['page']['repeaters'][1]['entries'][0]['save_control']
    assert 'completion' not in edu['entries'][0]
    assert all(e['completion']['mode']=='inline' and 'sha256:' in e['completion']['evidence'] for e in work['entries'])
    assert all('save' not in e for e in work['entries'])
    assert {f['item_path'] for f in edu['entries'][0]['fields']} == {'school','degree','field','gpa','start','end'}


@pytest.mark.parametrize('damage',[
    'nth-only','missing-date-part','missing-site-row','extra-native-control','missing-entry','extra-entry',
    'shared-owner','duplicate-native','duplicate-entry','duplicate-aid-row','no-anchor','unowned-control',
    'mixed-types','conflicting-employer','year-projection','gpa-scale','saved-field-override','unknown-current'])
def test_ambiguous_or_incomplete_observations_hold(program, observed, damage):
    page,profile = observed['page'],observed['context']['profile']
    if damage == 'nth-only':
        page['site_fields'][0]['refs']['input'] = {'sel':'[data-automation-id="text"]','nth':0}
    if damage == 'missing-date-part':
        next(f for f in page['site_fields'] if f['aid']=='formField-endDate')['refs']['year'] = None
    if damage == 'missing-site-row':page['site_fields'].pop(0)
    if damage == 'extra-native-control':page['repeaters'][0]['entries'][0]['field_selectors'].append('#new-question')
    if damage == 'missing-entry':page['repeaters'][0]['entries'].pop()
    if damage == 'extra-entry':page['repeaters'][0]['entries'].append(dict(selector='#future',field_selectors=['#future-title']))
    if damage == 'shared-owner':page['repeaters'][0]['entries'][1]['field_selectors'].append('#new-title')
    if damage == 'duplicate-native':page['fields'].append(deepcopy(page['fields'][0]))
    if damage == 'duplicate-entry':page['repeaters'][0]['entries'][1]['selector']='#job-new'
    if damage == 'duplicate-aid-row':page['site_fields'].append(deepcopy(page['site_fields'][0]))
    if damage == 'no-anchor':
        page['site_fields'][0]['aid']='unknown-title'
    if damage == 'unowned-control':page['repeaters'][0]['entries'][0]['field_selectors'].remove('#new-title')
    if damage == 'mixed-types':page['site_fields'][0]['aid']='formField-school'
    if damage == 'conflicting-employer':profile['work_history'][0]['company']='Different Corp'
    if damage == 'year-projection':profile['education'][0]['start']='2017-09'
    if damage == 'gpa-scale':profile['education'][0]['gpa_scale']='5'
    if damage == 'saved-field-override':observed['context']['answers']['Field of Study']='Different source wording'
    if damage == 'unknown-current':profile['work_history'][1].pop('current')
    data = result(program,observed)
    assert data['holds'] and data['groups'] == [],data


def test_compressed_end_date_refs_bind_actual_owner_not_global_nth(program,observed):
    rows = observed['page']['site_fields']
    for row in rows:row['aidNth']=999
    data = result(program,observed)
    assert data['holds']==[]
    work = data['groups'][0]
    assert [f['selector'] for e in work['entries'] for f in e['fields'] if f['item_path']=='end'] == ['#old-end']


@pytest.mark.parametrize('certification',[None,False,'true',1])
def test_equal_profile_count_does_not_certify_current_group_completeness(program,observed,certification):
    group=observed['page']['repeaters'][0]
    if certification is None:
        group.pop('observed_complete')
    else:
        group['observed_complete']=certification
    data=result(program,observed)
    assert data['groups']==[] and any('observed_complete' in h['reason'] for h in data['holds'])


@pytest.mark.parametrize('ref',[
    {'id':'new-title'}, {'facts':{'id':'new-title'}},
    {'sel':'#new-title','root':'#shadow-host'},
    {'sel':'#new-title','facts':{'root':'#shadow-host'}},
    {'sel':'#new-title','roots':[{'selector':'#shadow-host'}]},
    {'selector':'#new-title','roots':[],'nth':0},
])
def test_unsupported_legacy_identity_never_invents_cross_root_selector(program,observed,ref):
    observed['page']['site_fields'][0]['refs']['input']=ref
    data=result(program,observed)
    assert data['groups']==[]
    assert any(h['code']=='ADAPTER_ENTRY_REFERENCE_UNSUPPORTED' for h in data['holds'])


def test_material_conflict_requires_explicit_profile_choice(program,observed):
    observed['context']['material']={'jobs':[{'title':'CV role','company':'Other Corp'}]}
    assert result(program,observed)['holds']
    observed['context']['entry_sources']={'work_history':'profile'}
    assert result(program,observed)['holds']==[]


def test_missing_save_observation_does_not_establish_inline_completion(program,observed):
    observed['page']['repeaters'][0]['entries'][0].pop('save_control')
    data=result(program,observed)
    assert data['groups']==[]
    assert any(h['code']=='ADAPTER_ENTRY_COMPLETION_UNPROVEN' for h in data['holds'])


@pytest.mark.parametrize('statement',["if False:\n    p.save_entry()", "unrelated = True"])
def test_unknown_or_save_branch_source_cannot_gain_inline_completion(tmp_path,observed,statement):
    source=tmp_path/'source';shutil.copytree(FIXTURE,source)
    file=source/'apply_workday.py'
    tree=ast.parse(file.read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='fill_my_experience')
    function.body[-1:-1]=ast.parse(statement).body
    file.write_text(ast.unparse(tree)+'\n')
    rendered=render_entry_bindings(Source(source),'workday')
    assert rendered['pending']==[] and rendered['replacements']=={}
    program=tmp_path/'program';program.mkdir()
    for name,text in rendered['files'].items():(program/name).write_text(text)
    data=result((program,rendered),observed)
    assert data['groups']==[]
    assert any(h['code']=='ADAPTER_ENTRY_COMPLETION_UNPROVEN' for h in data['holds'])
    # An actual observed Save keeps its own completion path for changed source.
    save=observed['page']['repeaters'][1]['entries'][0]['save_control']
    for group in observed['page']['repeaters']:
        for entry in group['entries']:
            entry['save_control']=dict(save,selector=entry['selector']+'-save')
    data=result((program,rendered),observed)
    assert data['holds']==[] and all('completion' not in e and 'save' in e for g in data['groups'] for e in g['entries'])


def test_prompt_field_uses_exact_native_search_ownership(program,observed):
    page=observed['page']
    field=next(f for f in page['fields'] if f['selector']=='#edu-school')
    field.update(selector='#school-prompt',type='combobox',write={'command':'inspect-prompt'},
        choice={'search_selector':'#edu-school','prompt':{'root_selector':'#school-prompt'}})
    row=next(r for r in page['site_fields'] if r['aid']=='formField-school')
    row.update(widget='multiselect',refs={'search':row['refs']['input']})
    data=result(program,observed)
    assert data['holds']==[]
    school=next(f for f in data['groups'][1]['entries'][0]['fields'] if f['item_path']=='school')
    assert school['selector']=='#school-prompt'


def test_rooted_references_preserve_exact_observed_locator(program,observed):
    page=observed['page']
    value={'roots':[{'selector':'#shadow-host'}],'selector':'#new-title'}
    page['fields'][0]['selector']=value
    page['site_fields'][0]['refs']['input']=deepcopy(value)
    page['repeaters'][0]['entries'][0]['field_selectors'][0]=deepcopy(value)
    data=result(program,observed)
    assert data['holds']==[] and data['groups'][0]['entries'][0]['fields'][0]['selector']==value
    page['site_fields'][0]['refs']['input']={'sel':'#new-title','nth':None}
    assert result(program,observed)['holds']


@pytest.mark.parametrize('current,observed_value,holds',[(True,False,False),(False,False,False),(False,True,True)])
def test_current_checkbox_preserves_source_tick_only_branch(program,observed,current,observed_value,holds):
    page=observed['page']
    observed['context']['profile']['work_history'][0]['current']=current
    page['fields'].append(dict(selector='#is-current',type='checkbox',value=observed_value))
    page['site_fields'].append(dict(aid='formField-currentlyWorkHere',refs={'box':{'sel':'#is-current','nth':None}}))
    page['repeaters'][0]['entries'][0]['field_selectors'].append('#is-current')
    data=result(program,observed)
    assert bool(data['holds'])==holds
    if not holds:
        bindings=[f for f in data['groups'][0]['entries'][0]['fields'] if f['item_path']=='current']
        assert bool(bindings)==current


@pytest.mark.parametrize('key',['profile','answers'])
def test_missing_context_is_typed(program,observed,key):
    observed['context'].pop(key)
    process,payload=call(program,observed)
    assert process.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'


def test_source_branch_change_is_pending_without_replacements(tmp_path):
    shutil.copytree(FIXTURE,tmp_path/'source')
    path=tmp_path/'source/apply_workday.py'
    path.write_text(path.read_text().replace("None if j['current'] else j['end']", "j['end']"))
    rendered=render_entry_bindings(Source(tmp_path/'source'),'workday')
    assert rendered['pending'] and rendered['files']=={} and rendered['replacements']=={}


def test_other_sites_are_not_claimed():
    assert render_entry_bindings(Source(FIXTURE),'lever')['files']=={}


@pytest.mark.parametrize('scenario',['complete','uncertified','legacy-id'])
def test_entry_bindings_through_public_opencli(program,observed,tmp_path,browser_dependencies,scenario):
    root,_=program
    clis=tmp_path/'clis';shutil.copytree(root,clis/'workday')
    runner=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
    if scenario=='uncertified':observed['page']['repeaters'][0].pop('observed_complete')
    if scenario=='legacy-id':observed['page']['site_fields'][0]['refs']['input']={'id':'new-title'}
    arguments=dict(helper='resolve-entries',context=json.dumps(observed['context']),input=json.dumps({'page':observed['page']}))
    process=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'workday','entry-bindings',json.dumps(arguments)],
        text=True,capture_output=True,timeout=30)
    assert process.returncode==0,process.stderr
    actual=json.loads(process.stdout)['result']
    assert actual==result(program,observed)
    assert bool(actual['holds'])==(scenario!='complete')
    if scenario=='complete':
        assert all(g['observed_complete'] is True for g in actual['groups'])
        assert all(e['completion']['mode']=='inline' for e in actual['groups'][0]['entries'])
        assert 'completion' not in actual['groups'][1]['entries'][0]
