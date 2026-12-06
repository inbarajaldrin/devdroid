"""Workday write-policy DATA through the detached compiler and public runner."""
import environment
import ast
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from site_adapter_import import Source
from site_answer_bindings import render_answer_bindings
from runtime import Refused
from test_site_companies import public_runtime

FIXTURE = Path(__file__).parent / 'fixtures/site-answer-bindings'
POLICY = FIXTURE / 'workday-policy'


@pytest.fixture(scope='module')
def policy_program(tmp_path_factory):
    root = tmp_path_factory.mktemp('information-policy')
    source = root / 'source'
    shutil.copytree(FIXTURE, source)
    for name in ('apply_workday.py', 'workday_page.py'):
        shutil.copy2(POLICY / name, source / name)
    rendered = render_answer_bindings(Source(source), 'workday')
    program = root / 'workday'
    program.mkdir()
    for name, content in rendered['files'].items():
        (program / name).write_text(content)
    return source, program, rendered


@pytest.fixture
def observed():
    field = dict(name='Email Address', selector='#actual-email-input', id='actual-email-input',
                 aid='emailAddress-input', type='email', value='', options=[], required=True,
                 write={'command':'fill'}, compare={'mode':'exact'})
    row = dict(key='formField-emailAddress', aid='formField-emailAddress', aidNth=0,
               label='Email Address', widget='text', value='', required=True, options=[],
               refs={'input':{'sel':'#actual-email-input', 'nth':None,
                              'facts':{'tag':'input','type':'email','id':'actual-email-input'}}})
    context = dict(profile={'contact':{'email':'profile@example.invalid','phone':'+1 555 123 4567'},
                            'answers':{'how_heard':'Careers'}, 'location':{}, 'name':{}},
                   rules=[], company='Fixture Company', fields=[deepcopy(field)], step_fields=[row],
                   answers={}, reuse_answers=[], state={})
    return context, field


def call(program, context, field=None, operation='resolve-field-policy', arguments=None):
    if arguments is None:
        arguments = {'field':field}
    reply = subprocess.run([sys.executable,'-I',str(program/'bound-answers.py')],
        input=json.dumps({'context':context,'arguments':arguments,'operation':operation}),
        text=True,capture_output=True,timeout=15)
    return reply, json.loads(reply.stdout)


def result(program, context, field=None, operation='resolve-field-policy', arguments=None):
    reply, payload = call(program,context,field,operation,arguments)
    assert reply.returncode == 0, payload
    return payload['data']


@pytest.mark.parametrize('native_value',['', '   ', 'different@example.invalid'])
def test_policy_uses_source_container_aid_and_preserves_full_spec(policy_program,observed,native_value):
    _, program, _ = policy_program
    context, field = observed
    field['value'] = context['fields'][0]['value'] = native_value
    context['step_fields'][0]['value'] = native_value
    specs = result(program,context,operation='my_information_specs',arguments={})
    spec = next(s for s in specs if s['aid']=='formField-emailAddress')
    answer = result(program,context,field)
    assert answer == dict(version=2,matched=True,value='profile@example.invalid',meaning='contact.email',
                         source='profile: contact.email',write_policy={'version':1,'spec':spec})
    assert spec['only_if_empty'] is True
    assert field['value'] == native_value  # This helper performs no preserve/write/readiness decision.
    legacy = result(program,context,field,operation='resolve-field')
    assert 'version' not in legacy and 'write_policy' not in legacy


@pytest.mark.parametrize('aid,profile_key,extra',[
    ('formField-source','answers.how_heard',{'cascade':True}),
    ('formField-phoneType','phone_type',{'confirm':True,'confirm_via':'contact.phone_type'}),
    ('formField-countryRegion','location.state',{'alternatives':['VA','Commonwealth of Virginia']}),
])
def test_policy_preserves_cascade_alternatives_confirmation_and_missing(policy_program,observed,aid,profile_key,extra):
    _, program, _ = policy_program
    context, field = observed
    context['step_fields'][0]['aid'] = aid
    context['profile']['location'] = {'state':{'value':'Virginia','alternatives':['Commonwealth of Virginia']},'state_code':'VA'}
    if aid=='formField-source':
        context['profile']['answers'] = {}  # Missing answers still carry cascade and the full spec.
    answer = result(program,context,field)
    specs = result(program,context,operation='my_information_specs',arguments={})
    spec = next(s for s in specs if s['aid']==aid)
    assert answer['write_policy'] == {'version':1,'spec':spec}
    assert answer['version']==2 and answer['meaning']==profile_key
    for key,value in extra.items():assert spec[key]==value
    if aid in ('formField-source','formField-phoneType'):assert answer['missing']
    if aid=='formField-phoneType':
        assert spec['value']=='Mobile' and spec['alternatives']==['Cell','Mobile Phone']


@pytest.mark.parametrize('change',[
    'value','write','options','name','id','extra','unowned','nth-one','nth-bool','nth-string',
    'nth-missing','hidden','duplicate-aid','duplicate-row','nth-reference','bool-number','nonfinite',
])
def test_policy_refuses_stale_or_unowned_current_contract(policy_program,observed,change):
    _, program, _ = policy_program
    context, field = observed
    row = context['step_fields'][0]
    if change in ('value','name','id'):field[change]='changed'
    elif change=='write':field['write']={'command':'check'}
    elif change=='options':field['options']=['Unobserved']
    elif change=='extra':field['new_unobserved']='value'
    elif change=='unowned':row['refs']['input']['sel']='#other'
    elif change=='nth-one':row['aidNth']=1
    elif change=='nth-bool':row['aidNth']=False
    elif change=='nth-string':row['aidNth']='0'
    elif change=='nth-missing':row.pop('aidNth')
    elif change=='hidden':row['visible']=False
    elif change=='duplicate-aid':context['step_fields'].append({**row,'refs':{'input':{'sel':'#other','nth':None}},'aidNth':1})
    elif change=='duplicate-row':context['step_fields'].append(deepcopy(row))
    elif change=='nth-reference':row['refs']['input']['nth']=0
    elif change=='bool-number':field['required']=1
    elif change=='nonfinite':field['value']=context['fields'][0]['value']=float('nan')
    reply, payload = call(program,context,field)
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED',payload


def test_policy_helper_is_closed_and_workday_only(policy_program,observed,tmp_path):
    _, program, _ = policy_program
    context, field = observed
    reply, payload = call(program,context,arguments={'field':field,'cascade':False})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'
    rendered = render_answer_bindings(Source(FIXTURE),'smartrecruiters')
    for name,content in rendered['files'].items():(tmp_path/name).write_text(content)
    reply, payload = call(tmp_path,context,field)
    assert reply.returncode==2 and payload['code']=='ADAPTER_OPERATION'


def test_policy_preserves_raw_alternatives_while_reusing_observed_option_matcher(policy_program,observed):
    _,program,_=policy_program
    context,field=observed
    context['step_fields'][0]['aid']='formField-countryRegion'
    context['profile']['location']={'state':'Virginia','state_code':'VA'}
    field.update(type='select',options=[{'label':'VA','selector':'#option-va','nth':0}])
    context['fields']=[deepcopy(field)]
    answer=result(program,context,field)
    assert answer['value']=='VA'
    assert answer['write_policy']['spec']['value']=='Virginia'
    assert answer['write_policy']['spec']['alternatives']==['VA']
    field['options']=context['fields'][0]['options']=['Unrelated']
    answer=result(program,context,field)
    assert answer['missing'] and answer['write_policy']['spec']['alternatives']==['VA']


def test_policy_provenance_is_subset_only_and_v1_descriptor_is_unchanged(policy_program):
    from site_schema_reads import _fingerprint
    source, _, rendered = policy_program
    legacy = render_answer_bindings(Source(FIXTURE),'workday')
    assert rendered['field_resolver']==legacy['field_resolver']
    assert rendered['field_resolver']['version']==1
    assert rendered['replacements']==legacy['replacements']
    assert set(rendered['source_modules'])=={'apply.py','apply_workday.py','workday_page.py'}
    proofs = [p for p in rendered['proof'] if p.get('scope')=='write-policy-metadata']
    assert len(proofs)==4 and all(p['subset']=='write-policy-metadata' for p in proofs)
    for proof in proofs:
        path=source/proof['source'];tree=ast.parse(path.read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==proof['symbol'])
        assert proof['source_sha256']==hashlib.sha256(ast.unparse(node).encode()).hexdigest()
        assert proof['syntax_sha256']==_fingerprint(node)
        assert proof['source_module_sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
    module=Source(POLICY)
    recorded=json.loads((POLICY/'source.json').read_text())
    assert hashlib.sha256(module.constant('workday_page','FIELDS').encode()).hexdigest()==recorded['workday_page.py']['fields_sha256']
    code=rendered['files']['bound-answers.py']
    assert 'Original source fixture must never execute' not in code
    assert 'def fill_my_information(' not in code and 'def set_text(' not in code


@pytest.mark.parametrize('target,statement',[
    ('apply_workday.py','my_information_specs = lambda *args: []'),
    ('apply_workday.py','captured = my_information_specs'),
    ('workday_page.py','set_text.__defaults__ = (True,)'),
    ('workday_page.py','def unrelated(): return 1'),
    ('apply.py','choose_option = lambda *args: None'),
])
def test_policy_withholds_unknown_module_bindings_without_disabling_raw(policy_program,observed,tmp_path,target,statement):
    source, _, _ = policy_program
    altered=tmp_path/'source';shutil.copytree(source,altered)
    path=altered/target;path.write_text(path.read_text()+'\n'+statement+'\n')
    try:
        rendered=render_answer_bindings(Source(altered),'workday')
    except Refused as error:
        # Existing raw closure gates can already reject a changed emitted dependency.
        assert error.code=='ADAPTER_ANSWER_DEPENDENCY'
        return
    assert 'write_policy_provenance' not in rendered
    assert not any(p.get('scope')=='write-policy-metadata' for p in rendered['proof'])
    program=tmp_path/'program';program.mkdir()
    for name,text in rendered['files'].items():(program/name).write_text(text)
    context,field=observed
    reply,payload=call(program,context,field)
    assert reply.returncode==2 and payload['code']=='ADAPTER_OPERATION'
    assert result(program,context,operation='my_information_specs',arguments={})


def test_v2_descriptor_remains_typed_unsupported(tmp_path):
    from site_adapters import resolver_descriptor
    with pytest.raises(Refused) as error:
        resolver_descriptor(tmp_path,{'version':2,'company':'answer-bindings','arguments':['--helper','resolve-field-policy']},kind='field_resolver')
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'


def test_policy_receipts_cannot_retire_writer_and_notes_are_hashed(policy_program,public_runtime):
    from site_port_protocol import prepare_port
    source,_,rendered=policy_program
    prepared=prepare_port(Source(source),'workday','answer-bindings',rendered)
    assert prepared['file_hashes']['WRITE_POLICY.md']==hashlib.sha256(rendered['files']['WRITE_POLICY.md'].encode()).hexdigest()
    forged=deepcopy(rendered)
    forged['replacements']['apply_workday.py'].append('fill_my_information')
    with pytest.raises(Refused) as error:
        prepare_port(Source(source),'workday','answer-bindings',forged)
    assert error.value.code=='ADAPTER_PORT_PROOF'


@pytest.mark.parametrize('shape',['source','sourceless','package','dangling-link'])
def test_policy_uses_shared_stdlib_shadow_guard(policy_program,observed,tmp_path,shape):
    source,_,_=policy_program
    altered=tmp_path/'source';shutil.copytree(source,altered)
    if shape=='package':
        (altered/'json').mkdir();(altered/'json/__init__.py').write_text("raise RuntimeError('never execute')")
    elif shape=='dangling-link':(altered/'json.py').symlink_to('missing-fixture')
    else:(altered/('json.pyc' if shape=='sourceless' else 'json.py')).write_bytes(b"raise RuntimeError('never execute')\n")
    rendered=render_answer_bindings(Source(altered),'workday')
    assert 'write_policy_provenance' not in rendered
    assert not any(p.get('scope')=='write-policy-metadata' for p in rendered['proof'])
    for name,text in rendered['files'].items():(tmp_path/name).write_text(text)
    context,field=observed
    reply,payload=call(tmp_path,context,field)
    assert reply.returncode==2 and payload['code']=='ADAPTER_OPERATION'


def test_policy_refuses_unadmitted_emitted_module_instead_of_pruning(policy_program,monkeypatch):
    import site_answer_bindings as compiler
    source,_,_=policy_program
    monkeypatch.setattr(compiler,'_INFORMATION_POLICY_MODULES',{
        k:v for k,v in compiler._INFORMATION_POLICY_MODULES.items() if k!='apply'})
    rendered=render_answer_bindings(Source(source),'workday')
    assert 'write_policy_provenance' not in rendered
    assert 'apply.py' in rendered['source_modules']


def test_policy_refuses_raw_module_drift_after_cached_ast(policy_program,tmp_path):
    source,_,_=policy_program
    altered=tmp_path/'source';shutil.copytree(source,altered)
    model=Source(altered)
    model.module('workday_page')
    path=altered/'workday_page.py';path.write_text(path.read_text()+'\nset_text = lambda *args: None\n')
    rendered=render_answer_bindings(model,'workday')
    assert 'write_policy_provenance' not in rendered
    assert not any(p.get('scope')=='write-policy-metadata' for p in rendered['proof'])


@pytest.mark.parametrize('aid',['formField-emailAddress','formField-phoneType','formField-source','formField-countryRegion'])
def test_policy_through_public_opencli(policy_program,observed,tmp_path,browser_dependencies,aid):
    _, program, _ = policy_program
    context, field = observed
    context['step_fields'][0]['aid']=aid
    clis=tmp_path/'clis';shutil.copytree(program,clis/'workday')
    runner=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
    args={'helper':'resolve-field-policy','context':json.dumps(context),'input':json.dumps({'field':field})}
    reply=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'workday','bound-answers',json.dumps(args)],
                         capture_output=True,text=True,timeout=30)
    assert reply.returncode==0,reply.stderr
    actual=json.loads(reply.stdout)['result']
    assert actual==result(program,context,field)
    assert actual['version']==2 and actual['write_policy']['spec']['aid']==aid


def test_cached_source_policy_through_public_opencli(observed,tmp_path,browser_dependencies):
    selected=os.environ.get('CAREER_INFORMATION_CACHE_ROOT')
    if not selected:
        pytest.skip('Select an existing immutable code-only snapshot; never discover originals')
    cache=Path(selected)
    capture=json.loads((FIXTURE.parent/'site-answer-choices/source.json').read_text())
    snapshot_path=cache/'snapshot.json'
    assert hashlib.sha256(snapshot_path.read_bytes()).hexdigest()==capture['snapshot_sha256']
    snapshot=json.loads(snapshot_path.read_text())
    expected={row['path']:row['sha256'] for row in snapshot['source']['files']}
    source=cache/'tools'
    before={name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in expected}
    assert before==expected
    rendered=render_answer_bindings(Source(source,expected=expected),'workday')
    assert rendered.get('write_policy_provenance') and not rendered['pending']
    clis=tmp_path/'clis';program=clis/'workday';program.mkdir(parents=True)
    for name,content in rendered['files'].items():(program/name).write_text(content)
    context,field=observed
    assert context['step_fields'][0]['aid']!=field['id'] and context['step_fields'][0]['aid']!=field['aid']
    runner=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
    args={'helper':'resolve-field-policy','context':json.dumps(context),'input':json.dumps({'field':field})}
    reply=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'workday','bound-answers',json.dumps(args)],
                         capture_output=True,text=True,timeout=30)
    assert reply.returncode==0,reply.stderr
    answer=json.loads(reply.stdout)['result']
    assert answer['version']==2 and answer['value']=='profile@example.invalid'
    spec=answer['write_policy']['spec']
    assert answer['write_policy']['version']==1 and spec['aid']=='formField-emailAddress'
    assert spec['only_if_empty'] is True and type(spec['confirm']) is bool
    assert spec['value']=='profile@example.invalid' and spec['alternatives']==[]
    tree=ast.parse(rendered['files']['bound-answers.py'])
    functions={node.name for node in ast.walk(tree) if isinstance(node,ast.FunctionDef)}
    assert not functions & {'fill_field','fill_my_information','set_text','pick_cascade','fill_leftovers'}
    assert before=={name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in expected}
