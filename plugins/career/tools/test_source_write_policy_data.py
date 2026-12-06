"""Pure public prediction packets; inert originals and browser functions never run."""
import environment
import ast
from copy import deepcopy
import hashlib
import importlib.machinery
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from runtime import Refused
from site_adapter_import import Source
from site_adapters import resolver_descriptor
from site_answer_bindings import render_answer_bindings,WRITE_POLICY_CONTEXT_SCHEMA,_write_policy_binding
from site_port_protocol import prepare_port
from test_site_answer_bindings import snapshot
from test_source_choice_data import fixture_source,public_call


TOOLS=Path(__file__).parent
FIXTURE=TOOLS/'fixtures/source-write-policy'
CAPTURE=TOOLS/'fixtures/site-answer-choices/source.json'
ABSENT=object()
SUCCESS={'version','matched','raw_decision','fitted_decision','maxlen_observation','value','source_plan'}
MISSING=SUCCESS-{'value','source_plan'}|{'missing'}


def program(root,rendered):
    target=root/'clis/linkedin';target.mkdir(parents=True)
    for name,text in rendered['files'].items():(target/name).write_text(text)
    return target


@pytest.fixture(scope='module')
def compiled(tmp_path_factory):
    source=Source(FIXTURE);rendered=render_answer_bindings(source,'linkedin')
    return source,rendered,program(tmp_path_factory.mktemp('write-policy-data'),rendered)


def observed(context,*,label='Email',widget='text',value='',options=(),limit=ABSENT):
    field=dict(name=label,type='text',selector='#actual',id='actual',value=value,required=True,
        options=list(options),write={'command':'fill'},compare={'mode':'exact'})
    source=dict(fid='observed-source',label=label,widget=widget,value=value,required=True,
        options=[dict(text=text) for text in options],refs={'input':{'sel':'#actual','nth':None}})
    if limit is not ABSENT:source['maxlen']=limit
    context.update(fields=[deepcopy(field)],step_fields=[source],step_labels=[label])
    return field


def call(program,context,field,*,operation='resolve-write-policy',extra=None):
    args=dict(field=field,**(extra or {}))
    reply=subprocess.run([sys.executable,'-I',str(program/'bound-answers.py')],input=json.dumps(
        dict(operation=operation,context=context,arguments=args)),text=True,capture_output=True,timeout=15)
    return reply,json.loads(reply.stdout)


def result(program,context,field):
    reply,payload=call(program,context,field)
    assert reply.returncode==0,payload
    return payload['data']


@pytest.mark.parametrize('limit,wanted',[(ABSENT,'long primary'),(None,'long primary'),(0,'long primary'),
    (5,'short'),(1,'x'),(12,'long primary'),(5.5,'short')],ids=['absent','null','zero','first-fit','second-fit','exact-boundary','finite-number'])
def test_policy_packet_preserves_source_fit_and_prediction(compiled,snapshot,limit,wanted):
    _,_,root=compiled
    snapshot['profile']['contact']['email']={'value':'long primary','alternatives':['short','x'],'note':'source note','query':'keep query','confirm':True}
    field=observed(snapshot,limit=limit);before=deepcopy(snapshot)
    answer=result(root,snapshot,field)
    assert set(answer)==SUCCESS and answer['value']==wanted
    assert answer['raw_decision']['value']=='long primary'
    assert answer['raw_decision']['alternatives']==answer['fitted_decision']['alternatives']==['short','x']
    # spec_value intentionally omits profile query metadata; preserve its actual result.
    assert answer['raw_decision']==dict(value='long primary',alternatives=['short','x'],note='source note',
        confirm=True,source='profile: contact.email',profile_key='contact.email',profile_value='long primary')
    assert answer['raw_decision']['confirm'] is answer['fitted_decision']['confirm'] is True
    expected=dict(source_widget='text',present=limit is not ABSENT)
    if limit is not ABSENT:expected['value']=limit
    assert answer['maxlen_observation']==expected
    assert answer['source_plan']==dict(ok=True,note=f'would type {wanted!r}')
    if wanted!='long primary':assert answer['fitted_decision']['note']==f'shortest fitting form ({limit}-character box)'
    else:assert answer['fitted_decision']==answer['raw_decision']
    assert snapshot==before


def test_fit_preserves_source_generated_query_strict_and_required_metadata(compiled,snapshot):
    _,_,root=compiled
    snapshot['profile']['location'].update(state='Example State',state_code='ES',country='United States')
    field=observed(snapshot,label='Location (city)',widget='typeahead',limit=12)
    answer=result(root,snapshot,field)
    assert answer['raw_decision']['value']=='Riverton, Example State, United States'
    assert answer['value']=='Riverton, ES'
    for key,value in [('query','Riverton'),('strict',True),('required',True)]:
        assert answer['raw_decision'][key]==answer['fitted_decision'][key]==value
    assert answer['fitted_decision']==dict(answer['raw_decision'],value='Riverton, ES',note='shortest fitting form (12-character box)')
    assert answer['source_plan']==dict(ok=True,note="would type 'Riverton, ES' and pick the suggestion named 'Riverton, ES'")


@pytest.mark.parametrize('missing',['profile','too-long'])
def test_source_missing_has_complete_dicts_and_no_fabricated_plan(compiled,snapshot,missing):
    _,_,root=compiled
    if missing=='profile':snapshot['profile']['contact'].pop('email')
    else:snapshot['profile']['contact']['email']={'value':'too long','alternatives':['also too long']}
    field=observed(snapshot,limit=1)
    answer=result(root,snapshot,field)
    assert set(answer)==MISSING and answer['missing']==answer['fitted_decision']['needs']
    assert not {'value','source_plan'} & answer.keys()
    if missing=='too-long':assert answer['raw_decision']['value']=='too long'


@pytest.mark.parametrize('value',[False,0,''])
def test_false_zero_empty_are_source_values_not_missing(compiled,snapshot,value):
    _,_,root=compiled
    field=observed(snapshot,label='Secondary phone number')
    snapshot['answers']['Secondary phone number']=value
    answer=result(root,snapshot,field)
    assert set(answer)==SUCCESS and answer['value']==value and type(answer['value']) is type(value)
    assert answer['raw_decision']==answer['fitted_decision']
    assert answer['source_plan']==dict(ok=True,note='already set' if value=='' else f'would type {str(value)!r}')


def test_plan_uses_owned_source_value_and_widget_not_native_reclassification(compiled,snapshot):
    _,_,root=compiled
    snapshot['profile']['contact']['email']='5551234567'
    field=observed(snapshot,value='555 123 4567')
    answer=result(root,snapshot,field)
    assert answer['source_plan']==dict(ok=True,note='already set')
    assert answer['maxlen_observation']['source_widget']=='text'


@pytest.mark.parametrize('widget',['select','radio'])
def test_strict_source_prediction_is_distinct_from_actual_writer_matcher(compiled,snapshot,tmp_path,widget):
    _,_,root=compiled
    snapshot['profile']['location'].update(state='Example State',state_code='ES',country='United States')
    option='Riverton, Example State, United States County'
    field=observed(snapshot,label='Location (city)',widget=widget,options=[option])
    answer=public_call(root,snapshot,field,'resolve-write-policy')
    assert answer['fitted_decision']['strict'] is True and answer['source_plan']['ok'] is False
    original=render_answer_bindings(Source(fixture_source(tmp_path/'choice-source')),'linkedin')
    choice=public_call(program(tmp_path/'choice-program',original),snapshot,field,'resolve-choice')
    assert choice['value']==option and choice['source_decision']==answer['raw_decision']


def test_group_plan_false_is_preserved_not_replaced_with_writer_permission(compiled,snapshot):
    _,_,root=compiled
    field=observed(snapshot,label='Preferred languages',widget='checkbox_group',options=['A','B'])
    snapshot['answers']['Preferred languages']='A; B'
    answer=result(root,snapshot,field)
    assert answer['value']=='A; B'
    assert answer['source_plan']==dict(ok=False,note="no filler for widget 'checkbox_group'")
    assert not {'selector','locator','grant','execute','current_request_id'} & answer.keys()


@pytest.mark.parametrize('limit',[True,False,-1,'5',[],{},float('nan'),float('inf')])
def test_malformed_or_boolean_maxlen_is_typed_context_refusal(compiled,snapshot,limit):
    _,_,root=compiled;field=observed(snapshot,limit=limit)
    reply,payload=call(root,snapshot,field)
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED',payload


@pytest.mark.parametrize('key',WRITE_POLICY_CONTEXT_SCHEMA['required'])
def test_complete_snapshot_requires_explicit_known_absence(compiled,snapshot,key):
    _,_,root=compiled;field=observed(snapshot);snapshot.pop(key)
    reply,payload=call(root,snapshot,field)
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED',payload


@pytest.mark.parametrize('key,value',[
    ('profile',[]),('answers',False),('reuse_answers',False),('fields',False),('state',[]),
    ('rules',{}),('step_fields',False),('step_labels',[False]),('channel',False),
    ('company',False),('posting_text',False),('found_on',False)])
def test_wrong_context_shapes_are_not_known_absence(compiled,snapshot,key,value):
    _,_,root=compiled;field=observed(snapshot);snapshot[key]=value
    reply,payload=call(root,snapshot,field)
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED',payload


@pytest.mark.parametrize('change',['duplicate-native','duplicate-source','unowned','stale-value','stale-write','caller-decision','missing-selector','wrong-fid','native-false-shape'])
def test_current_field_ownership_and_input_are_closed(compiled,snapshot,change):
    _,_,root=compiled;field=observed(snapshot);extra=None
    if change=='duplicate-native':snapshot['fields'].append(deepcopy(snapshot['fields'][0]))
    elif change=='duplicate-source':snapshot['step_fields'].append(deepcopy(snapshot['step_fields'][0]))
    elif change=='unowned':snapshot['step_fields'][0]['refs']['input']['sel']='#elsewhere'
    elif change=='stale-value':field['value']='caller change'
    elif change=='stale-write':field['write']={'command':'check'}
    elif change=='caller-decision':extra={'raw_decision':{'value':'invented'}}
    elif change=='missing-selector':field.pop('selector')
    elif change=='wrong-fid':snapshot['step_fields'][0]['fid']=False
    else:snapshot['fields'][0]['write']=False
    reply,payload=call(root,snapshot,field,extra=extra)
    if change=='unowned':assert payload['data']==dict(version=1,matched=False)
    else:assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED',payload


def test_ast_only_gate_and_subset_proofs_include_full_fp_maxlen(compiled,monkeypatch):
    source,rendered,_=compiled
    def forbidden(*a,**k):raise AssertionError('Source/loader/process execution is forbidden while rendering/preparing')
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    monkeypatch.setattr(importlib.machinery.SourceFileLoader,'exec_module',forbidden)
    fresh=render_answer_bindings(source,'linkedin')
    port=prepare_port(source,'linkedin','answer-bindings',fresh)
    assert fresh==rendered and port['replacements']=={'apply_linkedin.py':['decide']}
    proofs=[row for row in fresh['proof'] if row.get('subset')]
    assert {row['symbol'] for row in proofs}=={'fit','plan'}
    for row in proofs:
        original=next(node for node in source.module('apply_linkedin')['tree'].body if isinstance(node,ast.FunctionDef) and node.name==row['symbol'])
        assert row['source_sha256']==hashlib.sha256(ast.unparse(original).encode()).hexdigest()
    fp=next(row for row in fresh['write_prediction_provenance'] if row['source']=='form_page.py')
    assert fp['source_module_sha256']==hashlib.sha256((FIXTURE/'form_page.py').read_bytes()).hexdigest()
    nodes=source.module('form_page')['tree'].body
    assert any(isinstance(n,ast.AugAssign) and isinstance(n.target,ast.Name) and n.target.id=='BASE' and 'MAXLEN' in ast.unparse(n) for n in nodes)
    code=ast.parse(rendered['files']['bound-answers.py'])
    assert not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr in ('fill','click','check','select','poll','fields','list_of') for n in ast.walk(code))


@pytest.mark.parametrize('module,addition',[
    ('apply_linkedin','\nplan = lambda *a: (True,"invented")\n'),
    ('apply_linkedin','\ncaptured_plan = plan\n'),
    ('form_page','\nBASE += "const MAXLEN = () => 1;"\n'),
    ('form_page','\nFIELDS = "() => []"\n'),
    ('form_page','\nimport re as alias\nalias.sub = lambda *a: "wrong"\n'),
    ('apply','\nstr = lambda *a: "wrong"\n'),
    ('workday_page','\nguarded = lambda f:f\n'),
])
def test_changed_imports_captures_and_counter_closure_withhold_optin(tmp_path,module,addition):
    source=tmp_path/'source';shutil.copytree(FIXTURE,source)
    p=source/(module+'.py');p.write_text(p.read_text()+addition)
    try:rendered=render_answer_bindings(Source(source),'linkedin')
    except Refused:return  # Reachable original dependencies can already refuse the ordinary port.
    assert 'write_policy_resolver' not in rendered['field_resolver']
    assert 'WRITE_PREDICTION.md' not in rendered['files']


def test_cached_ast_raw_file_drift_withholds_only_prediction(tmp_path):
    source=tmp_path/'source';shutil.copytree(FIXTURE,source);view=Source(source)
    view.module('form_page')
    with (source/'form_page.py').open('a') as target:target.write('\n# byte drift after parse\n')
    rendered=render_answer_bindings(view,'linkedin')
    assert 'write_policy_resolver' not in rendered['field_resolver']


@pytest.mark.parametrize('relative',['re.py','re.pyc','re/__init__.py','re'+importlib.machinery.EXTENSION_SUFFIXES[-1],'re.py-link'])
def test_shared_import_path_gate_withholds_prediction_without_loading(tmp_path,relative,monkeypatch):
    source=tmp_path/'source';shutil.copytree(FIXTURE,source)
    path=source/relative;path.parent.mkdir(parents=True,exist_ok=True)
    if relative.endswith('-link'):
        target=tmp_path/'inert-re.py';target.write_text('raise AssertionError("MUST_NOT_EXECUTE")')
        (source/'re.py').symlink_to(target)
    else:path.write_bytes(b'Inert shadow must never be loaded')
    def forbidden(*a,**k):raise AssertionError('No module loader or process may execute')
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    monkeypatch.setattr(importlib.machinery.SourceFileLoader,'exec_module',forbidden)
    view=Source(source)
    assert _write_policy_binding(view) is None
    try:rendered=render_answer_bindings(view,'linkedin')
    except Refused as error:
        # A malformed local module or escaping link can refuse the ordinary
        # expansion too. Neither outcome publishes the new capability.
        assert error.code in ('ADAPTER_SOURCE','ADAPTER_PATH','ADAPTER_ANSWER_DEPENDENCY','ADAPTER_DEPENDENCY')
        return
    assert 'write_policy_resolver' not in rendered['field_resolver']


@pytest.mark.parametrize('policy',[None,{}, {'version':True,'arguments':['--helper','resolve-write-policy']},
    {'version':1,'arguments':['--helper','resolve-choice']},
    {'version':1,'arguments':['--helper','resolve-write-policy'],'execute':True}])
def test_closed_write_policy_descriptor(compiled,tmp_path,policy):
    _,rendered,_=compiled
    descriptor={**rendered['field_resolver'],'write_policy_resolver':policy,
        'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}
    with pytest.raises(Refused) as error:resolver_descriptor(tmp_path,descriptor,kind='field_resolver')
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'


@pytest.mark.parametrize('kind',[None,'schema_resolver','entry_resolver'])
def test_descriptor_optin_is_field_only(compiled,tmp_path,kind):
    _,rendered,_=compiled
    descriptor=deepcopy(rendered['field_resolver']);descriptor.pop('coverage')
    with pytest.raises(Refused) as error:resolver_descriptor(tmp_path,descriptor,kind=kind)
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'


def test_descriptor_file_hashes_disable_and_existing_abis(compiled,tmp_path,snapshot):
    _,rendered,root=compiled
    hashes={name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}
    descriptor={**rendered['field_resolver'],'files':hashes}
    assert resolver_descriptor(root,descriptor,kind='field_resolver')['write_policy_resolver']==dict(version=1,arguments=['--helper','resolve-write-policy'])
    assert resolver_descriptor(root,{**descriptor,'enabled':False},kind='field_resolver') is None
    assert 'public_core' not in rendered['command'] and rendered['command']['browser'] is False
    assert 'write_policy_resolver' not in render_answer_bindings(Source(TOOLS/'fixtures/site-answer-bindings'),'workday')['field_resolver']
    field=observed(snapshot)
    legacy=public_call(root,snapshot,field,'resolve-field')
    assert not {'raw_decision','fitted_decision','maxlen_observation','source_plan'} & legacy.keys()
    changed=tmp_path/'changed';changed.mkdir()
    for name,text in rendered['files'].items():(changed/name).write_text(text)
    (changed/'WRITE_PREDICTION.md').write_text('changed')
    with pytest.raises(Refused) as error:resolver_descriptor(changed,descriptor,kind='field_resolver')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'


@pytest.mark.parametrize('extra',['decision','second-context'])
def test_public_wrapper_refuses_extra_or_nested_context_input(compiled,snapshot,extra):
    _,_,root=compiled;field=observed(snapshot)
    selected=os.environ.get('CAREER_TEST_OPENCLI')
    if not selected:pytest.skip('Select existing pinned OpenCLI; no dependencies are installed')
    input_={'field':field,'raw_decision':{}} if extra=='decision' else {'context':snapshot,'arguments':{'field':field}}
    args=dict(helper='resolve-write-policy',input=json.dumps(input_),context=json.dumps(snapshot))
    reply=subprocess.run(['node',str(TOOLS/'testing/opencli_site_adapters.mjs'),selected,str(root.parent),
        'linkedin','bound-answers',json.dumps(args)],text=True,capture_output=True,timeout=30)
    assert reply.returncode!=0 and 'ADAPTER_CONTEXT_REQUIRED' in reply.stderr


def test_actual_cached_source_through_public_write_policy(snapshot,tmp_path):
    selected=os.environ.get('CAREER_CHOICE_CACHE_ROOT')
    if not selected:pytest.skip('Select the existing e413 cache; never discover or audit original source')
    cache=Path(selected);receipt=json.loads(CAPTURE.read_text())
    assert hashlib.sha256((cache/'snapshot.json').read_bytes()).hexdigest()==receipt['snapshot_sha256']
    rendered=render_answer_bindings(Source(cache/'tools'),'linkedin');root=program(tmp_path,rendered)
    snapshot['profile']['contact']['email']={'value':'long primary','alternatives':['short','x']}
    field=observed(snapshot,limit=5)
    actual=public_call(root,snapshot,field,'resolve-write-policy')
    assert actual['value']=='short' and actual['raw_decision']['value']=='long primary'
    assert actual['source_plan']==dict(ok=True,note="would type 'short'")
    assert actual['maxlen_observation']==dict(source_widget='text',present=True,value=5)
    assert rendered['field_resolver']['choice_resolver']==dict(version=1,arguments=['--helper','resolve-choice'])
