"""Opted-in radio DATA only: real pinned public runner, no source/browser execution."""
import environment
import ast
from copy import deepcopy
import hashlib
import importlib.machinery
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import pytest
from runtime import CODE, Refused, write_json
from site_adapter_import import Source
from site_adapters import OPENCLI_VERSION, SiteAdapters, resolver_descriptor
from site_answer_bindings import render_answer_bindings

TOOLS=Path(__file__).parent
BASE=TOOLS/'fixtures/site-answer-bindings'
FIXTURE=TOOLS/'fixtures/source-radio-data'
PUBLIC=TOOLS/'site-adapter-public.mjs'
ENTRY=CODE.parent/'sign-in/scripts/sign-in.mjs'


@pytest.fixture(autouse=True)
def data_only(monkeypatch):
    import integrations
    import workflow
    original_lookup=pytest.FixtureRequest.getfixturevalue
    def lookup(request,name):
        if any(token in name.lower() for token in ('reader','journey','browser','native')):
            raise AssertionError('Forbidden DATA fixture: '+name)
        return original_lookup(request,name)
    monkeypatch.setattr(pytest.FixtureRequest,'getfixturevalue',lookup)
    def deny(*args,**kwargs):raise AssertionError('No browser, socket, or journey in radio DATA tests')
    for name in ('open','bind','read','fill','_command'):
        monkeypatch.setattr(integrations.OpenCLIBrowser,name,deny)
    monkeypatch.setattr(workflow.Workflow,'_journey',deny)
    monkeypatch.setattr(socket.socket,'bind',deny)
    monkeypatch.delenv('NODE_OPTIONS',raising=False)
    node=Path(shutil.which('node')).resolve()
    original_process=subprocess.Popen
    def process(argv,*args,**kwargs):
        if (not isinstance(argv,(list,tuple)) or len(argv)<6 or
                kwargs.get('shell') or kwargs.get('executable') or Path(argv[0]).name!='node' or
                Path(shutil.which(str(argv[0]),path=(kwargs.get('env') or os.environ).get('PATH')) or '/missing-node').resolve()!=node or
                Path(argv[1]).resolve()!=PUBLIC.resolve() or
                Path(argv[2]).resolve()!=ENTRY.resolve() or argv[4:6]!=['workday','bound-answers']):
            raise AssertionError('Only the actual pinned public DATA command may start a process')
        return original_process(argv,*args,**kwargs)
    monkeypatch.setattr(subprocess,'Popen',process)


def inert_source(path):
    shutil.copytree(BASE,path)
    for name in ('apply_workday.py','workday_page.py'):
        shutil.copy2(BASE/'workday-policy'/name,path/name)
    return path


@pytest.fixture
def source(tmp_path,request):
    if getattr(request,'param',None)=='cached':
        selected=os.environ.get('CAREER_RADIO_CACHE_ROOT')
        if not selected:pytest.skip('Select only an existing immutable code-only cache; never audit originals')
        cache=Path(selected)
        capture=json.loads((TOOLS/'fixtures/site-answer-choices/source.json').read_text())
        snapshot=cache/'snapshot.json'
        assert hashlib.sha256(snapshot.read_bytes()).hexdigest()==capture['snapshot_sha256']
        expected={row['path']:row['sha256'] for row in json.loads(snapshot.read_text())['source']['files']}
        before={name:hashlib.sha256((cache/'tools'/name).read_bytes()).hexdigest() for name in expected}
        assert before==expected
        request.addfinalizer(lambda: _unchanged_cache(cache/'tools',before))
        return cache/'tools'
    return inert_source(tmp_path/'source')


def _unchanged_cache(root,expected):
    assert {name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in expected}==expected


@pytest.fixture
def observed():
    fixture=json.loads((FIXTURE/'observed.json').read_text())
    context=fixture['context'];field=fixture['field']
    context.update(fields=[deepcopy(field)],step_fields=[fixture['source']],step_labels=[field['name']])
    return context,field


@pytest.fixture
def public(tmp_path,monkeypatch,source):
    selected=os.environ.get('CAREER_TEST_OPENCLI')
    assert selected,'Select existing pinned OpenCLI; this suite never installs dependencies'
    package=Path(selected)
    assert json.loads((package/'package.json').read_text())['version']==OPENCLI_VERSION
    commander=package/'node_modules/commander'
    if not (commander/'esm.mjs').is_file():commander=package.parent.parent/'commander'
    assert (commander/'esm.mjs').is_file()
    signin=tmp_path/'signin'
    for path,target in [(package,signin/'opencli/node_modules/@jackwener/opencli'),
                        (commander,signin/'opencli/node_modules/commander')]:
        target.parent.mkdir(parents=True,exist_ok=True);target.symlink_to(path,target_is_directory=True)
    monkeypatch.setenv('SIGN_IN_HOME',str(signin));monkeypatch.setenv('SIGN_IN_SCRIPT',str(ENTRY))
    rendered=render_answer_bindings(Source(source),'workday',radio_choice=True)
    clis=tmp_path/'clis';directory=clis/'workday';directory.mkdir(parents=True)
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    descriptor=dict(rendered['field_resolver'],files={name:hashlib.sha256(text.encode()).hexdigest()
                                                    for name,text in rendered['files'].items()})
    write_json(directory/'package.json',{'type':'module'})
    write_json(directory/'career.json',dict(version=1,opencli=OPENCLI_VERSION,site='workday',
        platform=dict(version=1,commands={},field_resolver=descriptor),
        companies={'answer-bindings':dict(version=1,commands={'detail':rendered['command']})}))
    attempts=[]
    def run(argv,**kwargs):
        item=dict(argv=deepcopy(argv));attempts.append(item);write_json(tmp_path/'public-attempts.json',attempts)
        result=subprocess.run(argv,text=True,capture_output=True,timeout=30)
        item.update(returncode=result.returncode,stdout=result.stdout,stderr=result.stderr)
        write_json(tmp_path/'public-attempts.json',attempts)
        if result.returncode:
            error=json.loads(result.stderr);raise Refused(error['code'],error['error'])
        return result.stdout
    api=SiteAdapters(clis,runner=run)
    assert api.describe('workday')['field_resolver']['choice_resolver']==dict(version=1,arguments=['--helper','resolve-choice'])
    def call(context,field,operation='resolve-choice',extra=None):
        return api.invoke('workday','detail',['--helper',operation,'--input',json.dumps(dict(field=field,**(extra or {}))),
            '--context',json.dumps(context)],company='answer-bindings')['result']['data']
    return call,rendered,attempts,directory


def labels(context,field,texts):
    locators=list(field['option_selectors'].values())
    field['options']=list(texts);field['option_selectors']=dict(zip(texts,locators))
    context['fields'][0]=deepcopy(field)
    for option,text in zip(context['step_fields'][0]['options'],texts):option['text']=text


def test_confirmed_policy_and_choice_recompute_full_spec_and_source_aid(public,observed):
    call,rendered,attempts,_=public;context,field=observed;before=deepcopy(context)
    policy=call(context,field,'resolve-field-policy');choice=call(context,field)
    assert policy['version']==2 and choice['version']==1 and policy['value']==choice['value']=='No, never'
    spec=policy['write_policy']['spec']
    assert spec['aid']==context['step_fields'][0]['aid'] and spec['aid'] not in (field['aid'],field['id'])
    assert spec['rule']==dict(match=['previously worked'],answer='No',confirm=False,note='Explicit fixture rule')
    assert choice['source_decision']==spec==choice['write_policy']['spec']==policy['choice']['source_decision']
    assert spec['value']=='No' and policy['choice']['writer_route']=='form-field' and policy['choice']['source_widget']=='radio'
    assert context==before and all('site-adapter-public.mjs' in row['argv'][1] for row in attempts)
    assert rendered['field_resolver']['version']==2
    assert rendered['replacements']=={'apply_workday.py':['prefill_source','education_entries','my_information_specs','resolve']}


@pytest.mark.parametrize('source',['cached'],indirect=True)
def test_exact_cached_closure_through_public_radio_data(public,observed):
    call,rendered,attempts,_=public;context,field=observed
    policy=call(context,field,'resolve-field-policy');choice=call(context,field)
    assert policy['value']==choice['value']=='No, never'
    assert choice['source_decision']==policy['write_policy']['spec']
    assert choice['source_decision']['aid']=='formField-candidateIsPreviousWorker'
    assert {row['source'] for row in rendered['radio_choice_provenance']}=={'apply_workday.py','workday_page.py','apply.py'}
    assert len(attempts)==2 and all(row['returncode']==0 for row in attempts)
    emitted=ast.parse(rendered['files']['bound-answers.py'])
    assert not any(node.name.endswith(('_fill_field','_pick_radio','_fill_my_information'))
                   for node in ast.walk(emitted) if isinstance(node,ast.FunctionDef))


@pytest.mark.parametrize('answer,options,expected',[
    ('Yes',['YES, previously','No, never'],'YES, previously'),
    ('Unknown | No',['Yes, previously','No, never'],'No, never'),
    ('No',['Yes, previously','Never'],None),('No',['NO','no'],None)])
def test_source_pipe_candidates_and_duplicate_domain(public,observed,answer,options,expected):
    call,_,_,_=public;context,field=observed;context['rules'][0]['answer']=answer;labels(context,field,options)
    result=call(context,field)
    assert result['source_decision']['value']==answer and result['write_policy']['spec']==result['source_decision']
    if expected is None:assert result['missing'] and 'value' not in result
    else:assert result['value']==expected


@pytest.mark.parametrize('kind',['missing','confirm','confirm-via'])
def test_missing_policy_keeps_raw_spec_rule_and_confirmation(public,observed,kind):
    call,_,_,_=public;context,field=observed
    if kind=='missing':context['rules']=[]
    elif kind=='confirm':context['rules'][0]['confirm']=True
    else:context['step_fields'][0]['aid']='formField-phoneType'
    policy=call(context,field,'resolve-field-policy');choice=call(context,field)
    assert policy['missing'] and choice['missing'] and 'value' not in choice
    assert policy['write_policy']['spec']==choice['source_decision']==choice['write_policy']['spec']
    if kind=='confirm':assert choice['source_decision']['rule']['confirm'] is True
    if kind=='confirm-via':assert choice['source_decision']['confirm_via']=='contact.phone_type' and choice['source_decision']['value']=='Mobile'


@pytest.mark.parametrize('change',[
    'map-order','map-missing','map-extra','map-duplicate','labels-duplicate','unknown-root','root-hint',
    'nth','ref-extra','facts-extra','wrong-tag','wrong-source-order','checked-int','checked-two','source-value',
    'field-bool-int','field-map','field-extra','source-extra','source-key-bool','aid-nth-bool','unknown-aid',
    'multiowner','unresolved','duplicate-source','nonfinite'])
def test_malformed_or_noncurrent_inventory_refuses(public,observed,change):
    call,_,_,_=public;context,field=observed;source=context['step_fields'][0]
    if change=='map-order':field['option_selectors']=dict(reversed(list(field['option_selectors'].items())))
    elif change=='map-missing':field['option_selectors'].pop('No, never')
    elif change=='map-extra':field['option_selectors']['Other']='#other'
    elif change=='map-duplicate':field['option_selectors']['No, never']='#native-yes'
    elif change=='labels-duplicate':field['options']=['Yes, previously','Yes, previously']
    elif change=='unknown-root':field['option_selectors']['No, never']={'selector':'#native-no','roots':['#unobserved-root']}
    elif change=='root-hint':source['options'][1]['ref']['root_id']='invented'
    elif change=='nth':source['options'][1]['ref']['nth']=0
    elif change=='ref-extra':source['options'][1]['ref']['invented']=True
    elif change=='facts-extra':source['options'][1]['ref']['facts']['invented']=True
    elif change=='wrong-tag':source['options'][1]['ref']['facts']['tag']='button'
    elif change=='wrong-source-order':source['options'].reverse()
    elif change=='checked-int':source['options'][0]['checked']=0
    elif change=='checked-two':
        for row in source['options']:row['checked']=True
    elif change=='source-value':source['value']='No, never'
    elif change=='field-bool-int':field['required']=1
    elif change=='field-map':field['option_selectors']['No, never']='#caller-replacement'
    elif change=='field-extra':field['extra_raw_fact']='caller only'
    elif change=='source-extra':source['extra']=True
    elif change=='source-key-bool':source['key']=False
    elif change=='aid-nth-bool':source['aidNth']=False
    elif change=='unknown-aid':source['aid']='formField-unknown'
    elif change=='multiowner':context['fields'].append(dict(field,name='Other',selector='#native-no'))
    elif change=='unresolved':source['options'][1]['ref']['sel']='#unobserved'
    elif change=='duplicate-source':context['step_fields'].append(deepcopy(source))
    elif change=='nonfinite':context['profile']['invalid']=float('nan')
    if change not in ('field-bool-int','field-map','field-extra'):context['fields'][0]=deepcopy(field)
    with pytest.raises(Refused) as error:call(context,field)
    assert error.value.code=='ADAPTER_CONTEXT_REQUIRED'


def test_foreign_unsupported_source_widget_keeps_spec_without_choice(public,observed):
    call,_,_,_=public;context,field=observed
    field.update(type='text',options=[],write={'command':'fill'});field.pop('option_selectors')
    context['fields']=[deepcopy(field)]
    row=context['step_fields'][0];row.update(widget='text',options=[],refs={'input':row['options'][0]['ref']})
    result=call(context,field)
    assert result['missing'] and 'value' not in result and result['write_policy']['spec']['aid']==row['aid']


def test_nonradio_policy_does_not_validate_unrelated_radio_inventory(public,observed):
    call,_,_,_=public;context,field=observed
    context['profile']['contact']['email']='known@example.invalid'
    field.update(type='email',options=[],write={'command':'fill'});field.pop('option_selectors')
    context['fields']=[deepcopy(field),dict(name='Unclaimed legacy radio',type='radio',selector='#background',
        options=[],write={'command':'check'},value='',required=False)]
    row=context['step_fields'][0];row.update(aid='formField-emailAddress',widget='text',options=[],
        refs={'input':row['options'][0]['ref']})
    result=call(context,field,'resolve-field-policy')
    assert result['version']==2 and result['value']=='known@example.invalid' and 'choice' not in result


@pytest.mark.parametrize('operation',['resolve-choice','resolve-field-policy'])
@pytest.mark.parametrize('key',['required','option_selectors','unknown_current_property'])
def test_whole_typed_current_field_is_required_for_both_routes(public,observed,operation,key):
    call,_,_,_=public;context,field=observed
    if key=='required':field[key]=1
    elif key=='option_selectors':field[key]=dict(reversed(list(field[key].items())))
    else:field[key]='not in current snapshot'
    with pytest.raises(Refused) as error:call(context,field,operation)
    assert error.value.code=='ADAPTER_CONTEXT_REQUIRED'


def test_changed_rule_and_checked_value_are_recomputed_not_cached(public,observed):
    call,_,_,_=public;context,field=observed
    first=call(context,field)
    context['rules'][0]['answer']='Yes'
    field['value']='No, never';context['fields'][0]=deepcopy(field)
    context['step_fields'][0]['value']='No, never';context['step_fields'][0]['options'][1]['checked']=True
    second=call(context,field)
    assert first['value']=='No, never' and second['value']=='Yes, previously'
    assert second['source_decision']['rule']['answer']=='Yes' and field['value']=='No, never'
    with pytest.raises(Refused) as error:call(context,field,extra={'source_decision':first['source_decision']})
    assert error.value.code=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('operation',['resolve-choice','resolve-field-policy'])
def test_radio_public_input_cannot_replace_context_with_legacy_envelope(public,observed,operation):
    call,_,_,_=public;context,field=observed
    replacement=deepcopy(context);replacement['rules'][0]['answer']='Yes'
    with pytest.raises(Refused) as error:
        call(context,field,operation,extra={'context':replacement,'arguments':{'field':field}})
    assert error.value.code=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('module,addition',[
    ('apply_workday','\nfill_field = lambda *args: True\n'),
    ('apply_workday','\ncaptured = [fill_field]\ncaptured[0].__defaults__ = ()\n'),
    ('workday_page','\npick_radio = lambda *args: True\n'),
    ('workday_page','\nimport apply as captured\ncaptured.choose_option = lambda *args: 0\n'),
    ('workday_page','\ndef unrelated(): return 1\n'),('apply','\nchoose_option = lambda *args: 0\n')])
def test_unknown_module_environments_withhold_optin(source,module,addition):
    path=source/(module+'.py');path.write_text(path.read_text()+addition)
    try:result=render_answer_bindings(Source(source),'workday',radio_choice=True)
    except Refused as error:
        assert error.code.startswith('ADAPTER_ANSWER_');return
    assert result['field_resolver']['version']==1 and 'radio_choice_provenance' not in result and result['pending']


@pytest.mark.parametrize('suffix',['.py','.pyc',importlib.machinery.EXTENSION_SUFFIXES[0]])
def test_stdlib_shadow_withholds_without_loading(source,suffix):
    (source/('re'+suffix)).write_bytes(b'raise RuntimeError("must never load")')
    try:result=render_answer_bindings(Source(source),'workday',radio_choice=True)
    except Refused as error:
        assert error.code.startswith('ADAPTER_ANSWER_');return
    assert 'radio_choice_provenance' not in result and result['field_resolver']['version']==1 and result['pending']


def test_no_browser_writer_emitted_and_source_ast_stable(source):
    view=Source(source);before={name:ast.dump(view.module(name)['tree'],include_attributes=False)
                              for name in ('apply_workday','workday_page','apply')}
    result=render_answer_bindings(view,'workday',radio_choice=True)
    emitted=ast.parse(result['files']['bound-answers.py'])
    names={node.name for node in ast.walk(emitted) if isinstance(node,(ast.FunctionDef,ast.ClassDef))}
    assert not any(name.endswith(('_fill_field','_fill_my_information','_pick_radio','_set_text','_Page','_guarded'))
                   or name in {'fill_field','fill_my_information','pick_radio','set_text','Page','guarded'} for name in names)
    assert '_radio_values' in names and 'Original source fixture must never execute' not in result['files']['bound-answers.py']
    assert before=={name:ast.dump(view.module(name)['tree'],include_attributes=False) for name in before}
    assert len([row for row in result['proof'] if row.get('subset')=='radio-choice-data'])==5


@pytest.mark.parametrize('site,flag',[('workday',1),('workday',None),('linkedin',True),('unknown',True)])
def test_renderer_optin_is_explicit_boolean_and_workday_only(source,site,flag):
    with pytest.raises(Refused) as error:render_answer_bindings(Source(source),site,radio_choice=flag)
    assert error.value.code=='ADAPTER_ANSWER_BINDING'


def test_default_five_rendered_objects_and_files_are_byte_identical(source):
    expected=json.loads((FIXTURE/'legacy-five.json').read_text())
    for site in ('bamboohr','smartrecruiters','workday','linkedin','workday-policy'):
        actual=render_answer_bindings(Source(source if site=='workday-policy' else BASE),'workday' if site=='workday-policy' else site)
        assert hashlib.sha256(json.dumps(actual,sort_keys=True).encode()).hexdigest()==expected[site]['rendered_sha256']
        assert {name:hashlib.sha256(text.encode()).hexdigest() for name,text in actual['files'].items()}==expected[site]['files']
        assert actual['field_resolver']==expected[site]['field_resolver']


@pytest.mark.parametrize('choice',[{'version':2,'arguments':['--helper','resolve-choice']},
    {'version':1,'arguments':['--helper','other']},{'version':1,'arguments':['--helper','resolve-choice'],'extra':True}])
def test_v2_facet_remains_closed(public,choice):
    _,rendered,_,directory=public;descriptor=dict(rendered['field_resolver'],choice_resolver=choice,
        files={name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()})
    with pytest.raises(Refused) as error:resolver_descriptor(directory,descriptor,kind='field_resolver')
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'


def test_tripwires_are_active(request):
    for name in ('reader','journey','native','browser_dependencies'):
        with pytest.raises(AssertionError):request.getfixturevalue(name)
    with pytest.raises(AssertionError):subprocess.run(['python3','original.py'])
    with pytest.raises(AssertionError):subprocess.run(['node',str(TOOLS/'testing/opencli_local.mjs')])
    with socket.socket() as connection:
        with pytest.raises(AssertionError):connection.bind(('127.0.0.1',0))
