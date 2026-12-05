"""Explicit role edits share pure worker capacity checks with company dispatch."""
import environment
import copy
import os

import pytest
import yaml

import company_workers
from roles import RoleCatalog, context_configuration
from runtime import Refused, read_json, write_json


def choices(app='claude',**options):
    return dict(app=app,model='user-chosen-model',reasoning_effort='high') | options


def snapshot(root):
    return {str(path.relative_to(root)):path.read_bytes() for path in root.rglob('*')
            if path.is_file() and path.name!='.workflow.lock'}


def save(catalog,operation,name,selected,prompt='Personal role instructions'):
    return catalog.save(name,selected,prompt) if operation=='save' else catalog.configure(name,selected,confirmed=True,prompt=prompt)


def chain(root):
    catalog=RoleCatalog(root)
    catalog.save('company-runner',choices(model_context_tokens=1000000),'Personal terminal prompt')
    catalog.save('routing-worker',{'merged_into':'company-runner'},'Personal intermediate prompt')
    catalog.save('worker',{'merged_into':'routing-worker'},'Personal worker prompt')
    return catalog


def test_context_validator_reexport_is_the_same_pure_function(tmp_path):
    assert company_workers.context_configuration is context_configuration
    before=snapshot(tmp_path);env=dict(os.environ)
    value=context_configuration(choices())
    assert value['availability']=='unknown' and value['configured_auto_compact_tokens']==400000
    assert value['effective_auto_compact_tokens'] is None
    assert snapshot(tmp_path)==before and dict(os.environ)==env


@pytest.mark.parametrize('operation',['save','configure'])
@pytest.mark.parametrize('capacity,code',[(200000,'ROLE_CONTEXT_CAPACITY'),(399999,'ROLE_CONTEXT_CAPACITY'),
                                       (True,'ROLE_CONTEXT_CONFIG'),('400000','ROLE_CONTEXT_CONFIG')])
def test_explicit_worker_validation_precedes_baseline_and_role_writes(tmp_path,monkeypatch,operation,capacity,code):
    write_json(tmp_path/'settings.json',{'custom':{'preserve':True}})
    catalog=RoleCatalog(tmp_path);before=snapshot(tmp_path)
    monkeypatch.setattr(catalog,'_baseline_defaults',lambda:pytest.fail('Capacity is checked before creating a default observation.'))
    with pytest.raises(Refused) as error:save(catalog,operation,'worker',choices(model_context_tokens=capacity))
    assert error.value.code==code and snapshot(tmp_path)==before
    assert not (tmp_path/'.private/role-defaults.json').exists() and not (tmp_path/'roles/worker.md').exists()


@pytest.mark.parametrize('operation',['save','configure'])
@pytest.mark.parametrize('capacity',[400000,1000000])
def test_supported_worker_capacity_keeps_choices_and_returns_unobserved_metadata(tmp_path,operation,capacity):
    selected=choices(model_context_tokens=capacity);before=copy.deepcopy(selected)
    row=save(RoleCatalog(tmp_path),operation,'worker',selected)
    assert row['model']=='user-chosen-model' and row['model_context_tokens']==capacity
    assert row['worker_context']['availability']=='supported'
    assert row['worker_context']['effective_availability']=='unobserved'
    assert row['worker_context']['effective_auto_compact_tokens'] is None
    assert selected==before


@pytest.mark.parametrize('operation',['save','configure'])
@pytest.mark.parametrize('declared',[False,True])
def test_unknown_worker_capacity_remains_unknown_without_changing_the_model(tmp_path,operation,declared):
    selected=choices(model='a-user-provider-model-with-1m-in-its-name')
    if declared:selected['model_context_tokens']=None
    row=save(RoleCatalog(tmp_path),operation,'worker',selected)
    assert row['model']==selected['model']
    assert row['worker_context']['availability']=='unknown' and row['worker_context']['model_context_tokens'] is None
    stored,_=(tmp_path/'roles/worker.md').read_text().split('\n---\n',1)
    values=yaml.safe_load(stored[4:])
    assert ('model_context_tokens' in values)==declared


@pytest.mark.parametrize('capacity',[1,True,'custom',None])
def test_codex_has_no_context_capacity_cap_or_claude_environment(tmp_path,capacity):
    row=RoleCatalog(tmp_path).configure('worker',choices('codex',model_context_tokens=capacity),confirmed=True)
    assert row['model_context_tokens']==capacity and row['model']=='user-chosen-model'
    assert row['worker_context']['availability']=='not-applicable' and row['worker_context']['context_env']=={}
    assert row['worker_context']['configured_auto_compact_tokens'] is None


@pytest.mark.parametrize('operation',['save','configure'])
@pytest.mark.parametrize('name',['worker','routing-worker','company-runner'])
def test_editing_any_role_on_worker_merge_chain_checks_the_new_effective_worker_before_writing(tmp_path,operation,name):
    catalog=chain(tmp_path);before=snapshot(tmp_path)
    selected=choices(model_context_tokens=200000)
    if operation=='configure':selected['merged_into']=None
    with pytest.raises(Refused) as error:save(catalog,operation,name,selected)
    assert error.value.code=='ROLE_CONTEXT_CAPACITY' and snapshot(tmp_path)==before
    assert catalog.get('worker')['name']=='company-runner'


def test_editing_the_worker_merge_target_reports_its_effective_metadata(tmp_path):
    catalog=chain(tmp_path)
    row=catalog.configure('company-runner',{'model_context_tokens':None},confirmed=True)
    assert row['requested_role']=='company-runner' and row['worker_context']['availability']=='unknown'
    assert catalog.get('worker')['name']=='company-runner'


def test_changing_worker_to_an_existing_small_target_refuses_without_changing_either_file(tmp_path):
    catalog=chain(tmp_path)
    catalog.save('other-runner',choices(model_context_tokens=200000),'Another explicit role')
    before=snapshot(tmp_path)
    with pytest.raises(Refused) as error:catalog.configure('worker',{'merged_into':'other-runner'},confirmed=True)
    assert error.value.code=='ROLE_CONTEXT_CAPACITY' and snapshot(tmp_path)==before


@pytest.mark.parametrize('operation',['save','configure'])
def test_unrelated_edit_does_not_validate_existing_worker_capacity(tmp_path,operation):
    settings={'roles':{'worker':choices(model_context_tokens=200000)},'custom':'keep'}
    write_json(tmp_path/'settings.json',settings)
    before=(tmp_path/'settings.json').read_bytes()
    row=save(RoleCatalog(tmp_path),operation,'reviewer',choices('codex'))
    assert 'worker_context' not in row and (tmp_path/'settings.json').read_bytes()==before
    assert RoleCatalog(tmp_path).get('worker')['model_context_tokens']==200000


@pytest.mark.parametrize('disabled',[{'enabled':False},{'count':0}])
def test_disabled_effective_worker_skips_context_validation(tmp_path,disabled):
    catalog=chain(tmp_path)
    selected=choices(model_context_tokens=200000,**disabled)
    row=catalog.configure('company-runner',selected,confirmed=True)
    assert 'worker_context' not in row and not catalog.get('worker')['enabled']
    assert catalog.validate_worker_context() is None


def test_incomplete_worker_can_still_be_saved_without_new_context_validation(tmp_path):
    selected=choices(model_context_tokens=200000);selected.pop('reasoning_effort')
    catalog=RoleCatalog(tmp_path);row=catalog.save('worker',selected,'Personal prompt')
    assert not row['complete'] and 'worker_context' not in row and catalog.validate_worker_context() is None


def test_third_party_role_choices_are_unchanged_but_dispatch_provider_boundary_remains(tmp_path):
    row=RoleCatalog(tmp_path).configure('worker',choices('custom-cli',model_context_tokens=100000),confirmed=True)
    assert row['app']=='custom-cli' and row['model_context_tokens']==100000 and 'worker_context' not in row
    with pytest.raises(Refused) as error:context_configuration(row)
    assert error.value.code=='AGENT_CONFIG'


def test_read_only_role_inspection_does_not_validate_capacity_or_create_baseline(tmp_path):
    write_json(tmp_path/'settings.json',{'roles':{'worker':choices(model_context_tokens=200000)}})
    before=snapshot(tmp_path);catalog=RoleCatalog(tmp_path)
    assert catalog.get('worker')['complete']
    assert next(row for row in catalog.catalog()['roles'] if row['requested_role']=='worker')['model_context_tokens']==200000
    assert snapshot(tmp_path)==before and not (tmp_path/'.private').exists()


def test_staged_settings_and_pending_role_overrides_use_real_resolution_without_mutating_inputs(tmp_path):
    catalog=chain(tmp_path);before=snapshot(tmp_path)
    staged={'roles':{'worker':{'merged_into':'routing-worker'},'company-runner':choices('codex')}}
    overrides={'company-runner':{'settings':choices('codex',model_context_tokens=1),'prompt':'New chosen prompt'}}
    original=(copy.deepcopy(staged),copy.deepcopy(overrides),copy.deepcopy(catalog.settings))
    result=catalog.validate_worker_context(changed_roles=['company-runner'],settings=staged,overrides=overrides)
    assert result['availability']=='not-applicable' and result['context_env']=={}
    assert (staged,overrides,catalog.settings)==original and snapshot(tmp_path)==before
    # Existing role-file precedence still applies without the pending override.
    metadata=catalog.validate_worker_context(changed_roles=['company-runner'],settings=staged)
    assert metadata['model_context_tokens']==1000000


def test_pure_staged_validator_rejects_small_capacity_before_any_file_exists(tmp_path):
    catalog=RoleCatalog(tmp_path)
    settings={'roles':{'worker':{'merged_into':'router'},'router':{'merged_into':'runner'},
                       'runner':choices(model_context_tokens=200000)}}
    overrides={'runner':{'settings':choices(model_context_tokens=200000),'prompt':'Pending explicit runner prompt'}}
    before=snapshot(tmp_path)
    with pytest.raises(Refused) as error:catalog.validate_worker_context(changed_roles=['runner'],settings=settings,overrides=overrides)
    assert error.value.code=='ROLE_CONTEXT_CAPACITY' and snapshot(tmp_path)==before
    assert catalog.validate_worker_context(changed_roles=['reviewer'],settings=settings) is None
    assert catalog.validate_worker_context(changed_roles=[],settings=settings) is None


def test_unrelated_edit_does_not_gain_validation_of_an_existing_worker_merge_cycle(tmp_path):
    write_json(tmp_path/'settings.json',{'roles':{'worker':{'merged_into':'router'},'router':{'merged_into':'worker'}}})
    catalog=RoleCatalog(tmp_path)
    assert catalog.validate_worker_context(changed_roles=['reviewer']) is None
    with pytest.raises(Refused):catalog.validate_worker_context(changed_roles=['router'])
