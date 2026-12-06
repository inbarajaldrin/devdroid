"""Public source-choice DATA only: no Chrome, original imports or writers."""
import environment
import ast
from copy import deepcopy
import hashlib
import importlib.machinery
import importlib.util
import json
import marshal
import os
from pathlib import Path
import shutil
import subprocess
import struct
import sys
import pytest
from runtime import Refused
from site_adapter_import import Source
from site_adapters import OPENCLI_VERSION, resolver_descriptor
from site_answer_bindings import render_answer_bindings
from site_port_protocol import prepare_port
from site_schema_reads import _fingerprint
from test_site_answer_bindings import snapshot

BASE=Path(__file__).parent/'fixtures/site-answer-bindings'
CAPTURE=Path(__file__).parent/'fixtures/site-answer-choices/source.json'

def fixture_source(path):
    shutil.copytree(BASE,path)
    fragments=json.loads(CAPTURE.read_text())['fragments']
    target=path/'apply_linkedin.py'
    target.write_text(target.read_text()+'\n'+'\n\n'.join(fragments['apply_linkedin'].values())+'\n')
    headers={'linkedin_page':'import form_page as FP\n',
        'form_page':'import re\nimport apply as A\nimport workday_page as WP\nRefused, DriverError, guarded = WP.Refused, WP.DriverError, WP.guarded\n',
        'workday_page':''}
    for module,header in headers.items():
        (path/(module+'.py')).write_text('from __future__ import annotations\nraise RuntimeError("Original choice source must never execute")\n'+header+'\n\n'.join(fragments[module].values())+'\n')
    return path

@pytest.fixture
def source(tmp_path):
    return fixture_source(tmp_path/'source')

@pytest.fixture
def rendered(source):
    return render_answer_bindings(Source(source),'linkedin')

def program(tmp_path,rendered):
    root=tmp_path/'clis/linkedin'
    root.mkdir(parents=True)
    for name,text in rendered['files'].items():(root/name).write_text(text)
    return root

def invoke(root,context,field,operation='resolve-choice',**extra):
    reply=subprocess.run([sys.executable,'-I',str(root/'bound-answers.py')],input=json.dumps(
        dict(operation=operation,context=context,arguments=dict(field=field,**extra))),
        text=True,capture_output=True,timeout=15)
    return reply,json.loads(reply.stdout)

def observed(context,label='Location (city)',widget='typeahead',options=()):
    field=dict(name=label,selector='#current',id='current',type='combobox',required=True,value='',
        options=list(options),write={'command':'inspect-choice'},compare={'mode':'exact'},
        choice={'requires_search':True,'search_selector':'#current'})
    context['profile']['location'].update(state='Example State',state_code='ES',country='United States')
    context['fields']=[deepcopy(field)]
    context['step_fields']=[dict(fid='current-source',label=label,widget=widget,required=True,value='',
        options=[dict(text=o) for o in options],refs={'input':{'sel':'#current','nth':None}})]
    context['step_labels']=[label]
    return field

def public_call(root,context,field,operation):
    selected=os.environ.get('CAREER_TEST_OPENCLI')
    if not selected:pytest.skip('Select existing pinned OpenCLI; this data suite installs and launches nothing')
    package=Path(selected)
    assert json.loads((package/'package.json').read_text())['version']==OPENCLI_VERSION
    runner=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
    result=subprocess.run(['node',str(runner),str(package),str(root.parent),'linkedin','bound-answers',
        json.dumps(dict(helper=operation,input=json.dumps({'field':field}),context=json.dumps(context)))],
        env=dict(os.environ,PATH=str(Path(sys.executable).parent)+os.pathsep+os.environ['PATH']),
        text=True,capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)['result']

@pytest.mark.parametrize('widget,label,options,expected',[
    ('typeahead','Location (city)',['RIVERTON — ES'],'RIVERTON — ES'),
    ('typeahead','Location (city)',['Riverton, ES','Riverton, Example State, United States'],'Riverton, Example State, United States'),
    ('typeahead','Location (city)',['Other Riverton, ES'],None),
    ('combobox','Location (city)',['Riverton, Example State, United States County'],None),
    ('combobox','City, State',['Riverton ES County'],'Riverton ES County'),
    ('select','Location (city)',['Riverton, Example State, United States County'],'Riverton, Example State, United States County'),
    ('radio','Location (city)',['Riverton, Example State, United States County'],'Riverton, Example State, United States County'),
    ('select','Phone country code',['United States +1','United States +2'],None),
    ('typeahead','Location (city)',['Riverton, ES','RIVERTON ES'],None),
    ('typeahead','Location (city)',[],None),('text','Location (city)',[],None)])
def test_source_choice_matrix_through_public_opencli(rendered,snapshot,tmp_path,widget,label,options,expected):
    root=program(tmp_path,rendered)
    field=observed(snapshot,label,widget,options)
    before=deepcopy(snapshot)
    result=public_call(root,snapshot,field,'resolve-choice')
    assert result['version']==1 and result['matched'] is True
    if expected is None:assert result['missing'] and 'value' not in result
    else:assert result['value']==expected and expected in options and not result.get('missing')
    raw=subprocess.run([sys.executable,'-I',str(root/'bound-answers.py')],input=json.dumps(
        dict(operation='decide',context=snapshot,arguments={'f':snapshot['step_fields'][0]})),
        text=True,capture_output=True,check=True)
    assert result['source_decision']==json.loads(raw.stdout)['data']
    assert snapshot==before and not any(k in result for k in ('selector','grant','current_request_id','execute'))

def test_source_query_and_raw_metadata_are_additive_data(rendered,snapshot,tmp_path):
    root=program(tmp_path,rendered)
    field=observed(snapshot)
    result=public_call(root,snapshot,field,'resolve-field')
    choice=result['choice']
    assert choice['version']==1 and choice['writer_route']=='linkedin-typeahead'
    assert choice['query']=='Riverton' and choice['strict'] is True and choice['source_widget']=='typeahead'
    assert choice['source_decision']['required'] is True
    assert choice['alternatives']==choice['source_decision']['alternatives']
    field=observed(snapshot,'Mobile phone number','text')
    ordinary=public_call(root,snapshot,field,'resolve-field')
    assert ordinary['matched'] and ordinary['value']=='5551234567' and 'choice' not in ordinary

def test_typeahead_uses_exact_matcher_even_without_strict(rendered,snapshot,tmp_path):
    root=program(tmp_path,rendered)
    snapshot['profile']['contact']['email']={'value':'person@example.invalid','query':'person','alternatives':['other@example.invalid']}
    field=observed(snapshot,'Email','typeahead',['person@example.invalid extra'])
    _,result=invoke(root,snapshot,field)
    assert result['ok'] and result['data']['missing'] and 'strict' not in result['data']['source_decision']
    field=observed(snapshot,'Email','typeahead',['OTHER@EXAMPLE.INVALID'])
    _,result=invoke(root,snapshot,field)
    assert result['data']['value']=='OTHER@EXAMPLE.INVALID'

@pytest.mark.parametrize('change',['caller-decision','stale-options','absent-options','missing-profile','unclaimed','confirmation'])
def test_choice_requires_current_observations(rendered,snapshot,tmp_path,change):
    root=program(tmp_path,rendered)
    field=observed(snapshot,options=['Riverton, ES'])
    extra={}
    if change=='caller-decision':extra['source_decision']={'value':'Invented'}
    elif change=='stale-options':field['options']=['Caller-supplied different list']
    elif change=='absent-options':snapshot['fields'][0].pop('options')
    elif change=='missing-profile':snapshot['profile'].pop('location')
    elif change=='unclaimed':snapshot['step_fields']=[]
    else:snapshot['profile']['location']['display']={'value':'Riverton, ES','confirm':True}
    reply,result=invoke(root,snapshot,field,**extra)
    if change in ('caller-decision','stale-options','absent-options'):
        assert reply.returncode==2 and result['code']=='ADAPTER_CONTEXT_REQUIRED'
    elif change=='unclaimed':assert result['data']=={'version':1,'matched':False}
    else:assert result['data']['missing'] and 'value' not in result['data']

@pytest.mark.parametrize('module,addition',[
    ('form_page','\nexact_index = lambda *a: 0\n'),
    ('form_page','\ncapture = [exact_index]\ncapture[0].__defaults__ = ()\n'),
    ('form_page','\ndef capture(fn=exact_index): return fn\n'),
    ('apply','\nPLACEHOLDER.add("changed")\n'),('apply','\nimport re as norm\n'),
    ('apply_linkedin','\nimport form_page as captured\ncaptured.exact_index = lambda *a: 0\n'),
    ('linkedin_page','\nsetattr(FP, "exact_index", lambda *a: 0)\n'),
    ('workday_page','\nguarded.__code__ = None\n')])
def test_unknown_provenance_withholds_only_choice(source,snapshot,tmp_path,module,addition):
    path=source/(module+'.py')
    path.write_text(path.read_text()+addition)
    if module == 'apply' and 'PLACEHOLDER.add' in addition:
        # This also breaks the existing ordinary answer closure: retain its
        # stronger dependency refusal rather than manufacture a usable port.
        with pytest.raises(Refused) as error:render_answer_bindings(Source(source),'linkedin')
        assert error.value.code == 'ADAPTER_ANSWER_DEPENDENCY'
        return
    rendered=render_answer_bindings(Source(source),'linkedin')
    assert 'choice_resolver' not in rendered['field_resolver']
    assert rendered['replacements']=={'apply_linkedin.py':['decide']}
    root=program(tmp_path,rendered)
    field=observed(snapshot,'Mobile phone number','text')
    reply,result=invoke(root,snapshot,field,'resolve-field')
    assert reply.returncode==0 and result['data']['value']=='5551234567' and 'choice' not in result['data']
    reply,result=invoke(root,snapshot,field)
    assert reply.returncode==2 and result['code']=='ADAPTER_CONTEXT_REQUIRED'

def test_nonretiring_proofs_and_hashed_descriptor(source,rendered,tmp_path):
    assert rendered['field_resolver']['choice_resolver']=={'version':1,'arguments':['--helper','resolve-choice']}
    proof=[row for row in rendered['proof'] if row.get('subset')]
    assert {'write','pick_typeahead','fill_field','exact_index','guarded'}=={row['symbol'] for row in proof}
    for row in proof:
        tree=ast.parse((source/row['source']).read_text())
        original=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==row['symbol'])
        assert row['source_sha256']==hashlib.sha256(ast.unparse(original).encode()).hexdigest()
        assert row['source_module_sha256']==hashlib.sha256((source/row['source']).read_bytes()).hexdigest()
    port=prepare_port(Source(source),'linkedin','answer-bindings',rendered)
    assert port['replacements']=={'apply_linkedin.py':['decide']}
    root=program(tmp_path,rendered)
    descriptor={**rendered['field_resolver'],'files':port['file_hashes']}
    assert resolver_descriptor(root,descriptor,kind='field_resolver')['choice_resolver']['version']==1
    (root/'bound-answers.py').write_text('changed')
    with pytest.raises(Refused) as error:resolver_descriptor(root,descriptor,kind='field_resolver')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'

@pytest.mark.parametrize('choice',[None,{}, {'version':True,'arguments':['--helper','resolve-choice']},
    {'version':1,'arguments':['--helper','other']},
    {'version':1,'arguments':['--helper','resolve-choice'],'grant':True}])
def test_closed_descriptor(rendered,tmp_path,choice):
    root=program(tmp_path,rendered)
    descriptor={**rendered['field_resolver'],'choice_resolver':choice,
        'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}
    with pytest.raises(Refused) as error:resolver_descriptor(root,descriptor,kind='field_resolver')
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'

def test_static_cache_receipt_and_complete_module_evidence():
    capture=json.loads(CAPTURE.read_text())
    assert capture['snapshot_sha256']=='e4137aecdeb151e8e2d65024356514c2d7ea924d5daf48957b9fd932aa9cc0aa'
    selected=os.environ.get('CAREER_CHOICE_CACHE_ROOT')
    if not selected:return
    cache=Path(selected)
    assert hashlib.sha256((cache/'snapshot.json').read_bytes()).hexdigest()==capture['snapshot_sha256']
    for module,expected in capture['source_files'].items():
        raw=(cache/'tools'/module).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==expected['sha256']
        assert _fingerprint(ast.parse(raw))==expected['syntax_sha256']
    rendered=render_answer_bindings(Source(cache/'tools'),'linkedin')
    assert rendered['field_resolver']['choice_resolver']['version']==1


def test_exact_cached_source_through_public_data_command(snapshot,tmp_path):
    selected=os.environ.get('CAREER_CHOICE_CACHE_ROOT')
    if not selected:pytest.skip('Select the existing immutable code-only cache; never discover or audit originals')
    cache=Path(selected)
    capture=json.loads(CAPTURE.read_text())
    assert hashlib.sha256((cache/'snapshot.json').read_bytes()).hexdigest()==capture['snapshot_sha256']
    rendered=render_answer_bindings(Source(cache/'tools'),'linkedin')
    root=program(tmp_path,rendered)
    field=observed(snapshot,options=['Riverton, ES'])
    result=public_call(root,snapshot,field,'resolve-choice')
    assert result['value']=='Riverton, ES' and result['source_decision']['query']=='Riverton'
    # Source initializer/classes/writers never enter this emitted data closure.
    tree=ast.parse(rendered['files']['bound-answers.py'])
    assert {node.name for node in ast.walk(tree) if isinstance(node,ast.ClassDef)} == {'CoreContext','ContextError'}
    assert not {'write','retry_format','pick_typeahead','fill_field'} & {
        node.name for node in ast.walk(tree) if isinstance(node,ast.FunctionDef)}
    assert all(not isinstance(node,ast.Import) or all(item.name not in capture['fragments'] for item in node.names)
               for node in ast.walk(tree))


def test_stdlib_shadow_cannot_supply_a_new_matcher(source):
    # This body is also inert AST input. Even a pure replacement is unrecognized.
    (source/'re.py').write_text('def compile(*a,**k): return None\ndef sub(*a,**k): return "wrong"\n')
    from site_answer_bindings import _choice_binding
    assert _choice_binding(Source(source)) is None


@pytest.mark.parametrize('relative', ['re.pyc','re/__init__.pyc',
    're'+importlib.machinery.EXTENSION_SUFFIXES[-1], 're/__init__'+importlib.machinery.EXTENSION_SUFFIXES[-1]])
def test_all_importable_stdlib_shadows_withhold_without_loading(source,relative):
    target=source/relative
    target.parent.mkdir(parents=True,exist_ok=True)
    if relative.endswith('.pyc'):
        text='raise AssertionError("SYNTHETIC_SHADOW_MUST_NOT_EXECUTE")\n'
        code=compile(text,'synthetic-shadow.py','exec')
        target.write_bytes(importlib.util.MAGIC_NUMBER+struct.pack('<III',0,0,len(text.encode()))+marshal.dumps(code))
    else:
        target.write_bytes(b'This synthetic extension must never be loaded')
    spec=importlib.machinery.PathFinder.find_spec('re',[str(source)])
    assert spec is not None and Path(spec.origin)==target
    assert isinstance(spec.loader,(importlib.machinery.SourcelessFileLoader,importlib.machinery.ExtensionFileLoader))
    assert 'choice_resolver' not in render_answer_bindings(Source(source),'linkedin')['field_resolver']


def test_disabled_resolver_never_forces_the_optional_helper(rendered,tmp_path):
    assert resolver_descriptor(tmp_path,{**rendered['field_resolver'],'enabled':False},kind='field_resolver') is None


def test_group_route_is_only_data_and_missing_decisions_stay_complete(rendered,snapshot,tmp_path):
    root=program(tmp_path,rendered)
    field=observed(snapshot,'Preferred languages','checkbox_group',['A','B'])
    snapshot['answers']['Preferred languages']='A; B'
    _,ordinary=invoke(root,snapshot,field,'resolve-field')
    assert ordinary['data']['choice']['writer_route']=='checkbox-group'
    _,chosen=invoke(root,snapshot,field)
    assert chosen['data']['missing'] and 'value' not in chosen['data']
    assert 'writer effect remains pending' in chosen['data']['missing']
    field=observed(snapshot)
    snapshot['profile'].pop('location')
    _,missing=invoke(root,snapshot,field,'resolve-field')
    assert missing['data']['missing'] and missing['data']['choice']['source_decision']['needs']


@pytest.mark.parametrize('widget,expected',[('typeahead',None),('select','first@example.invalid')])
def test_source_routes_preserve_their_different_pipe_candidate_semantics(rendered,snapshot,tmp_path,widget,expected):
    root=program(tmp_path,rendered)
    snapshot['profile']['contact']['email']='first@example.invalid | second@example.invalid'
    field=observed(snapshot,'Email',widget,['first@example.invalid'])
    _,result=invoke(root,snapshot,field)
    if expected is None:assert result['data']['missing'] and 'value' not in result['data']
    else:assert result['data']['value']==expected
