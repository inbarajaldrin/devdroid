"""Inert source DATA -> actual public OpenCLI -> one-action collection planner."""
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

from entry_plans import plan_entries
from runtime import Refused
from site_adapter_import import Source
from site_adapters import SiteAdapters
from site_entry_bindings import render_link_bindings
from test_site_companies import public_runtime

FIXTURE = Path(__file__).parent / 'fixtures/workday-links'


@pytest.fixture
def source(tmp_path):
    root = tmp_path / 'inert-source'; root.mkdir()
    for file in FIXTURE.glob('*.py.txt'):
        (root / file.name.removesuffix('.txt')).write_bytes(file.read_bytes())
    return root


@pytest.fixture
def program(source, tmp_path):
    rendered = render_link_bindings(Source(source), 'workday')
    assert rendered['pending'] == []
    root = tmp_path / 'generated'; root.mkdir()
    for name, text in rendered['files'].items():
        (root / name).write_text(text)
    return root, rendered


def field(selector, value, name):
    return dict(selector=selector, value=value, name=name, type='text', required=False,
                write={'command':'fill'}, compare={'mode':'exact'})


@pytest.fixture
def observed():
    page = dict(url='https://fixture.invalid/application', step={'id':'experience','label':'My Experience'},
                ready=True, unknown=[], blocked=[], fields=[field('#li','','LinkedIn'),
                field('#website','https://portfolio.invalid/me','Website 1'),
                field('#other','https://unrelated.invalid/keep','Website 2'),field('#outside','Keep this','Other question')],
                site_fields=[dict(aid=aid,aidNth=index,refs={'input':{'sel':sel,'nth':None}})
                    for aid,index,sel in [('formField-linkedInAccount',0,'#li'),
                    ('formField-websiteAddress',0,'#website'),('formField-websiteAddress',1,'#other')]],
                repeaters=[dict(name='Websites',selector='#websites',observed_complete=True,
                    entries=[dict(name='Website 1',selector='#row1',field_selectors=['#website'],save_control=None),
                             dict(name='Website 2',selector='#row2',field_selectors=['#other'],save_control=None)],
                    add_control=dict(selector='#add',name='Add another website',tag='button',type='button',
                        enabled=True,non_submitting=True,evidence='Observed type=button within Websites'))])
    for row,native in zip(page['site_fields'],page['fields']):
        row.update(value=native['value'],widget='text',required=False,visible=True)
    return dict(context={'profile':{'contact':{'linkedin':'https://linkedin.invalid/me',
        'github':'https://github.invalid/me','website':'https://portfolio.invalid/me'}}},
        arguments={'page':page,'adds':[{'ctx':'websites','ref':{'sel':'#add','nth':None}}], 'options':{'options':[]}})


def resolve(program, observed):
    root, _ = program
    result = subprocess.run([sys.executable,'-I',str(root/'link-bindings.py')],
        input=json.dumps(dict(operation='resolve-links',**observed)),text=True,capture_output=True,timeout=10)
    payload=json.loads(result.stdout)
    assert result.returncode==0 and payload['ok'] is True,payload
    return payload['data']


def plan(program, observed, progress=None):
    return plan_entries(observed['arguments']['page'],observed['context']['profile'],{},
                        progress=progress,collection=resolve(program,observed))


def set_value(observed, selector, value):
    """Supply agreeing source/native captures for a fixture field transition."""
    page=observed['arguments']['page']
    next(f for f in page['fields'] if f['selector']==selector)['value']=value
    next(f for f in page['site_fields'] if f['refs']['input']['sel']==selector)['value']=value


def filled(observed, planned):
    action=planned['next']; assert action['action']=='fill'
    set_value(observed, action['field']['selector'], action['value'])
    return dict(planned['progress'],after=deepcopy(action))


def added(observed, planned):
    assert planned['next']['action']=='add'
    page=observed['arguments']['page']; page['fields'].append(field('#new','','Website 3'))
    page['site_fields'].append(dict(aid='formField-websiteAddress',aidNth=2,value='',widget='text',required=False,
                                    visible=True,refs={'input':{'sel':'#new','nth':None}}))
    page['repeaters'][0]['entries'].append(dict(name='Website 3',selector='#row3',field_selectors=['#new'],save_control=None))
    return dict(planned['progress'],after=deepcopy(planned['next']))


def test_source_order_preserve_alias_and_one_action_trace(program, observed):
    original=deepcopy(observed)
    first=plan(program,observed)
    assert observed==original
    assert first['next']['profile_key']=='contact.linkedin'
    progress=filled(observed,first)
    second=plan(program,observed,progress)
    assert second['next']['action']=='add' and second['next']['profile_key']=='contact.github'
    third=plan(program,observed,added(observed,second))
    assert third['next']['field']['selector']=='#new' and third['next']['profile_key']=='contact.github'
    final=plan(program,observed,filled(observed,third))
    assert final['status']=='complete' and final['next'] is None
    assert final['coverage']['scope']=='collection-only'
    assert [(a['source_id'],a['selector']) for a in final['coverage']['associations']]==[
        ('linkedin','#li'),('github','#new'),('website','#website')]
    assert '#other' in final['coverage']['preserved']
    assert observed['context']==original['context']
    for sel in ['#website','#other','#outside']:
        assert next(f for f in observed['arguments']['page']['fields'] if f['selector']==sel)==next(f for f in original['arguments']['page']['fields'] if f['selector']==sel)


def test_real_site_adapters_public_data_entrance(program, observed, tmp_path, public_runtime):
    root,rendered=program;clis=tmp_path/'clis';site=clis/'workday';shutil.copytree(root,site)
    (site/'career.json').write_text(json.dumps(dict(version=1,site='workday',platform={
        'version':1,'commands':{'detail':rendered['command']}})))
    calls=[]
    def run(argv,**kwargs):
        calls.append(argv)
        result=subprocess.run(argv,text=True,capture_output=True,timeout=30)
        assert result.returncode==0,result.stderr
        return result.stdout
    actual=SiteAdapters(clis,runner=run).invoke('workday','detail',[
        '--helper','resolve-links','--input',json.dumps(observed['arguments']),'--context',json.dumps(observed['context'])])
    assert actual['result']=={'ok':True,'data':resolve(program,observed)}
    assert len(calls)==1 and 'site-adapter-public.mjs' in calls[0][1]
    planned=plan_entries(observed['arguments']['page'],observed['context']['profile'],{},collection=actual['result']['data'])
    assert planned['next']['profile_key']=='contact.linkedin'
    def public_plan(progress):
        reply=SiteAdapters(clis,runner=run).invoke('workday','detail',[
            '--helper','resolve-links','--input',json.dumps(observed['arguments']),'--context',json.dumps(observed['context'])])
        return plan_entries(observed['arguments']['page'],observed['context']['profile'],{},
                            progress=progress,collection=reply['result']['data'])
    add=public_plan(filled(observed,planned))
    assert add['next']['action']=='add'
    fill=public_plan(added(observed,add))
    assert fill['next']['field']['selector']=='#new'
    final=public_plan(filled(observed,fill))
    assert final['status']=='complete' and len(final['coverage']['associations'])==3
    assert '#other' in final['coverage']['preserved']
    assert len(calls)==4 and all('site-adapter-public.mjs' in argv[1] for argv in calls)


def without_linkedin(observed):
    observed['context']['profile']['contact']['linkedin']=None


def refused(program, observed, progress=None):
    with pytest.raises(Refused) as caught:
        plan(program, observed, progress)
    assert caught.value.code=='ENTRY_PLAN_HOLD'
    return str(caught.value)


def test_aliases_reuse_one_physical_row_after_effective_person_choice(program, observed):
    without_linkedin(observed)
    # This is resolved person DATA, not a new permission bit or profile rewrite.
    observed['context']['effective']={'contact.github':{'value':'https://portfolio.invalid/me','confirm':False}}
    original=deepcopy(observed)
    result=plan(program,observed)
    assert result['status']=='complete' and result['next'] is None
    assert [(a['source_id'],a['selector']) for a in result['coverage']['associations']]==[
        ('github','#website'),('website','#website')]
    assert result['coverage']['preserved']==['#li','#other']
    assert observed==original
    assert [s['source_ref'] for s in resolve(program,observed)['sources']]==[
        'contact.linkedin','contact.github','contact.website']


@pytest.mark.parametrize('value',[' https://portfolio.invalid/me','https://portfolio.invalid/me/', '   '])
def test_no_url_normalization_or_input_trim(program, observed, value):
    without_linkedin(observed)
    observed['context']['effective']={'contact.github':value}
    set_value(observed,'#other','')
    action=plan(program,observed)['next']
    assert action['field']['selector']=='#other' and action['value']==value


def test_first_empty_native_row_not_positional_source_zip(program, observed):
    without_linkedin(observed)
    set_value(observed,'#website','')
    set_value(observed,'#other','')
    first=plan(program,observed)
    assert first['next']['profile_key']=='contact.github' and first['next']['field']['selector']=='#website'
    second=plan(program,observed,filled(observed,first))
    assert second['next']['profile_key']=='contact.website' and second['next']['field']['selector']=='#other'


@pytest.mark.parametrize('mode',['no-values','no-section','social-only'])
def test_explicit_noop_never_global_readiness(program, observed, mode):
    page=observed['arguments']['page']
    if mode=='no-values':
        observed['context']['profile']={}
        reason='no-desired-values'
    else:
        without_linkedin(observed)
        page.update(fields=[page['fields'][0],page['fields'][3]],site_fields=page['site_fields'][:1],repeaters=[])
        observed['arguments']['adds']=[] if mode=='no-section' else [{'ctx':'social','ref':{'sel':'#add','nth':None}}]
        reason='section-absent'
    before=deepcopy(observed)
    result=plan(program,observed)
    assert result['status']=='noop' and result['reason']==reason and result['next'] is None
    assert result['coverage']['scope']=='collection-only' and result['coverage']['associations']==[]
    assert observed==before


@pytest.mark.parametrize('kind',['equal','conflicting'])
def test_populated_dedicated_requires_unassigned_policy_integration(program, observed, kind):
    set_value(observed,'#li',observed['context']['profile']['contact']['linkedin']
        if kind=='equal' else 'Existing person LinkedIn')
    assert 'write-policy' in refused(program,observed)


@pytest.mark.parametrize('choice',[{'value':'Chosen URL','confirm':True},'Ask me every time'])
def test_confirmation_and_reserved_value_hold_before_any_allocation(program, observed, choice):
    observed['context']['effective']={'contact.github':choice}
    assert 'person' in refused(program,observed)


@pytest.mark.parametrize('damage',[
    'unknown','blocked','credential-outside','reserved','disabled','wrong-write','normalized-comparison',
    'unowned-field','duplicate-entry','duplicate-name','uncertified','collapsed','save','rooted-ref','nth-ref',
    'shared-owner','two-groups','missing-source-row','duplicate-native'])
def test_complete_inventory_identity_and_safety_refusals(program, observed, damage):
    page=observed['arguments']['page'];group=page['repeaters'][0]
    if damage in ('unknown','blocked'):page[damage]=['Retain this unknown/control']
    if damage=='credential-outside':page['fields'][3].update(type='password',value='PRIVATE_SENTINEL')
    if damage=='reserved':page['fields'][0]['human_only']=True
    if damage=='disabled':page['fields'][2]['disabled']=True
    if damage=='wrong-write':page['fields'][2]['write']={'command':'eval'}
    if damage=='normalized-comparison':page['fields'][1]['compare']={'mode':'casefold'}
    if damage=='unowned-field':group['entries'][0]['field_selectors'].append('#outside')
    if damage=='duplicate-entry':group['entries'][1]['selector']='#row1'
    if damage=='duplicate-name':group['entries'][1]['name']='Website 1'
    if damage=='uncertified':group['observed_complete']=False
    if damage=='collapsed':group['collapsed']=True
    if damage=='save':group['entries'][0]['save_control']=deepcopy(group['add_control'])
    if damage=='rooted-ref':page['site_fields'][1]['refs']['input']={'roots':[{'selector':'#host'}],'selector':'#website'}
    if damage=='nth-ref':page['site_fields'][1]['refs']['input']={'sel':'input','nth':1}
    if damage=='shared-owner':group['entries'][1]['field_selectors']=['#website']
    if damage=='two-groups':
        other=deepcopy(group);other.update(selector='#another',name='Another');page['repeaters'].append(other)
    if damage=='missing-source-row':page['site_fields'].pop()
    if damage=='duplicate-native':page['fields'].append(deepcopy(page['fields'][1]))
    before=deepcopy(observed)
    refused(program,observed)
    assert observed==before


@pytest.mark.parametrize('boundary',['open','unknown','wrong-source-add','submit-add','zero-entries'])
def test_unsupported_add_conditions_are_holds_not_completion(program, observed, boundary):
    without_linkedin(observed)
    page=observed['arguments']['page'];group=page['repeaters'][0]
    if boundary=='open':observed['arguments']['options']={'options':[{'text':'An open option'}]}
    if boundary=='unknown':observed['arguments'].pop('options')
    if boundary=='wrong-source-add':observed['arguments']['adds'][0]['ref']['sel']='#wrong-add'
    if boundary=='submit-add':group['add_control'].update(type='submit',non_submitting=False)
    if boundary=='zero-entries':
        page['site_fields']=page['site_fields'][:1];page['fields']=[page['fields'][0],page['fields'][3]];group['entries']=[]
    refused(program,observed)


@pytest.mark.parametrize('damage',['same-observation','wrong-value','outside','step','repeaters','effective','raw-source','pending-source'])
def test_dedicated_pending_never_replays_without_exact_readback(program, observed, damage):
    planned=plan(program,observed)
    progress=dict(planned['progress'],after=deepcopy(planned['next']))
    if damage!='same-observation':filled(observed,planned)
    page=observed['arguments']['page']
    if damage=='wrong-value':set_value(observed,'#li','Unverified')
    if damage=='outside':page['fields'][3]['value']='Unexpected mutation'
    if damage=='step':page['step']={'id':'different'}
    if damage=='repeaters':page['repeaters'][0]['name']='Changed'
    if damage=='effective':observed['context']['effective']={'contact.github':'Changed person choice'}
    if damage=='raw-source':observed['context']['profile']['contact']['website']='Changed profile'
    if damage=='pending-source':progress['after']['profile_path']='contact.github'
    refused(program,observed,progress)


@pytest.mark.parametrize('damage',['no-growth','multi-growth','prefilled','outside','new-foreign-field','identity'])
def test_existing_after_validates_add_without_replay(program, observed, damage):
    without_linkedin(observed)
    planned=plan(program,observed)
    assert planned['next']['action']=='add'
    progress=dict(planned['progress'],after=deepcopy(planned['next']))
    if damage!='no-growth':added(observed,planned)
    page=observed['arguments']['page']
    if damage=='multi-growth':
        page['fields'].append(field('#extra','','Website 4'))
        page['site_fields'].append(dict(aid='formField-url',value='',refs={'input':{'sel':'#extra','nth':None}}))
        page['repeaters'][0]['entries'].append(dict(name='Website 4',selector='#row4',field_selectors=['#extra'],save_control=None))
    if damage=='prefilled':set_value(observed,'#new','Already occupied after Add')
    if damage=='outside':page['fields'][3]['value']='Unexpected'
    if damage=='new-foreign-field':page['fields'].append(field('#extra','','Unowned new field'))
    if damage=='identity':page['repeaters'][0]['entries'][0]['selector']='#replaced-row'
    refused(program,observed,progress)


def test_repeated_fill_readback_and_retained_owner_drift(program, observed):
    without_linkedin(observed)
    set_value(observed,'#other','')
    first=plan(program,observed)
    progress=filled(observed,first)
    page=observed['arguments']['page']
    set_value(observed,'#other',' https://github.invalid/me ')
    refused(program,observed,progress)
    set_value(observed,'#other','https://github.invalid/me')
    complete=plan(program,observed,progress)
    assert complete['status']=='complete'
    page['repeaters'][0]['entries'][1]['selector']='#new-identity-same-input'
    refused(program,observed,complete['progress'])


def test_duplicate_exact_matches_refuse_identity_guess(program, observed):
    without_linkedin(observed)
    observed['context']['effective']={'contact.github':'https://portfolio.invalid/me'}
    set_value(observed,'#other','https://portfolio.invalid/me')
    assert 'unique physical' in refused(program,observed)


@pytest.mark.parametrize('invalid',[None,[],False,{'unexpected':'value'}])
def test_malformed_context_is_typed_not_a_default(program, observed, invalid):
    root,_=program
    observed['context']['effective']=invalid
    result=subprocess.run([sys.executable,'-I',str(root/'link-bindings.py')],
        input=json.dumps(dict(operation='resolve-links',**observed)),text=True,capture_output=True,timeout=10)
    payload=json.loads(result.stdout)
    assert result.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('module,change',[
    ('apply_workday','order'),('apply_workday','pval'),('apply_workday','initializer'),
    ('apply','pget'),('workday_page','set_text'),('workday_page','ADDS')])
def test_whole_current_source_environment_gates_every_closure_change(source, module, change):
    cached=Source(source)
    cached.module(module)
    path=source/(module+'.py');text=path.read_text()
    replacements={'order':("('LinkedIn', 'GitHub', 'Website')","('Website', 'GitHub', 'LinkedIn')"),
        'pval':('return A.pget(profile, key)','return (None, {})'),
        'pget':('return (str(node), meta)','return (None, meta)'),
        'set_text':('str(value).strip()','str(value).lower()'),
        'ADDS':('add-button','different-add')}
    if change=='initializer':text+="\nraise RuntimeError('SOURCE MUST NEVER EXECUTE')\n"
    else:
        before,after=replacements[change]
        assert before in text
        text=text.replace(before,after)
    path.write_text(text)
    rendered=render_link_bindings(cached,'workday')
    assert rendered['pending'] and rendered['files']=={} and rendered['replacements']=={}


@pytest.mark.parametrize('name',['json.py','re.pyc','copy/__init__.py'])
def test_shadowed_stdlib_cannot_enter_pure_port(source,name):
    path=source/name;path.parent.mkdir(exist_ok=True)
    path.write_text("raise RuntimeError('NEVER IMPORT SOURCE SHADOW')")
    assert render_link_bindings(Source(source),'workday')['pending']


def test_pins_literals_and_only_gated_pure_closure_are_emitted(program, source):
    _,rendered=program
    assert rendered['policy']==dict(order=['LinkedIn','GitHub','Website'],
        paths=['contact.linkedin','contact.github','contact.website'],dedicated_aid='formField-linkedInAccount',
        url_aids=['formField-websiteAddress','formField-websiteUrl','formField-url'],
        entry_contexts=['website','link'],add_contexts=['website','link','social'])
    pins=json.loads((FIXTURE/'source-pins.json').read_text())
    for receipt in rendered['proof'][0]['modules']:
        assert receipt['source_module_sha256']==pins['modules'][receipt['source'].removesuffix('.py')]['fixture_raw_sha256']
    code=rendered['files']['link-bindings.py']
    for forbidden in ['def fill_links(', 'def set_text(', 'def add_block(', 'import workday_page', 'import apply as']:
        assert forbidden not in code
    assert 'def pval(' in code and 'pget' in code and 'pnode' in code
    assert rendered['replacements']=={} and 'DATA only' in rendered['proof'][0]['subset']
    assert render_link_bindings(Source(source),'lever')['files']=={}


def test_ordinary_branch_and_pending_postcondition_are_structurally_unchanged():
    from site_schema_reads import _fingerprint
    import entry_plans
    tree=ast.parse(Path(entry_plans.__file__).read_text())
    functions={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
    assert _fingerprint(functions['_after'])=='c203e021a6c84ba1283cdb150b0dba91aa91e08121adf393914a1b45a1a8061e'
    ordinary=deepcopy(functions['plan_entries'])
    assert ast.unparse(ordinary.body[1].test)=='collection is not None'
    ordinary.body.pop(1)
    assert ordinary.args.kwonlyargs.pop().arg=='collection'
    ordinary.args.kw_defaults.pop()
    assert _fingerprint(ordinary)=='886c7ae6fcac66b006aaa9b910df1f19cae753f76e4a2c25202f968d101943b4'


def test_actual_pval_pget_pnode_scalar_and_metadata_contract(program, observed):
    observed['context']['profile']={'contact':{
        'linkedin':{'value':123,'note':'Person note','alternatives':['Exact alternative'],'query':'Exact query'},
        'github':False,'website':None}}
    packet=resolve(program,observed)
    assert [source['value'] for source in packet['sources']]==['123','False',None]
    assert packet['sources'][0]['meta']=={'note':'Person note','alternatives':['Exact alternative'],'query':'Exact query'}


@pytest.mark.parametrize('damage',['missing-value','stale-value','hidden-source'])
def test_source_and_native_capture_must_agree_before_reuse(program, observed, damage):
    row=observed['arguments']['page']['site_fields'][1]
    if damage=='missing-value':row.pop('value')
    if damage=='stale-value':row['value']='Earlier page value'
    if damage=='hidden-source':row['visible']=False
    assert 'source-bound DATA' in refused(program,observed)


def test_dedicated_binding_precedes_generic_section_guard(program, observed):
    page=observed['arguments']['page']
    page.update(fields=[page['fields'][0],page['fields'][3]],site_fields=page['site_fields'][:1],repeaters=[])
    observed['arguments']['adds']=[]
    first=plan(program,observed)
    assert first['next']['field']['selector']=='#li'
    result=plan(program,observed,filled(observed,first))
    assert result['status']=='noop' and result['reason']=='section-absent'
    assert result['coverage']['associations'][0]['source_id']=='linkedin'


@pytest.mark.parametrize('damage',['source-id','inline-proof','known','pending-field','pending-group','progress-type'])
def test_malformed_optional_packet_or_progress_is_typed(program, observed, damage):
    packet=resolve(program,observed)
    first=plan_entries(observed['arguments']['page'],observed['context']['profile'],{},collection=packet)
    progress=None
    if damage=='source-id':packet['dedicated'][0]['source_id']=[]
    if damage=='inline-proof':packet['evidence']['inline']=True
    if damage=='known':progress=dict(first['progress'],collection={'digest':first['progress']['collection']['digest'],'known':[{'source_id':[]}]})
    if damage in ('pending-field','pending-group'):
        progress=dict(first['progress'],after=deepcopy(first['next']))
        if damage=='pending-field':progress['after']['field']=None
        else:progress['after']['group_selector']=[]
    if damage=='progress-type':progress=[]
    with pytest.raises(Refused) as error:
        plan_entries(observed['arguments']['page'],observed['context']['profile'],{},collection=packet,progress=progress)
    assert error.value.code=='ENTRY_PLAN_HOLD'


def test_empty_desired_zero_rows_is_noop_not_add_support(program, observed):
    observed['context']['profile']={}
    page=observed['arguments']['page']
    page.update(fields=page['fields'][:1],site_fields=page['site_fields'][:1])
    page['repeaters'][0]['entries']=[]
    result=plan(program,observed)
    assert result['status']=='noop' and result['reason']=='no-desired-values' and result['next'] is None
