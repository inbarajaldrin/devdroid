"""Public definitions feed actual workflow planning and current-request checks."""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

import integrations
from application_schema import ApplicationSchema, require_values
from current_requests import CurrentRequests
from runtime import Refused, read_json, write_json
from site_schema_reads import render_site_reads
from test_site_schema_reads import source,core_source
from test_site_companies import public_runtime
from test_workflow import system,current_request,seed
from test_steps import Steps
from test_form_reader import reader
from workflow import Workflow


def definition(key='email',label='Email',required=True,options=None):
    return dict(key=key,label=label,required=required,options=options or [])


class Definitions:
    def __init__(self,fields,status='available'):
        self.value=dict(status=status,fields=fields,source={'site':'fixture','helper':'core-schema'},evidence={})
        self.calls=[]

    def invoke(self,*args,**kwargs):
        self.calls.append((args,kwargs))
        return {'result':deepcopy(self.value)}


def schema(fields,**kwargs):
    return ApplicationSchema(dict(site='fixture',schema_resolver={'company':'source-read','arguments':[]}),
        {'id':'job','url':'https://fixture.invalid/job'},'https://fixture.invalid/job',adapters=Definitions(fields,**kwargs))


def test_metadata_keeps_every_native_contract_and_unknown_inventory():
    current=dict(url='https://fixture.invalid/job',fields=[dict(name='Email',selector='#email',required=False,
        type='select',value='Native',options=['Native'],write={'command':'select'},compare={'mode':'exact'})],
        unreadable=['unknown'],unknown=[{'selector':'#other'}],safety_fields=[{'human_only':True}],blocked=True)
    before=deepcopy(current)
    observed=schema([definition(options=['API'])]).observe(current)
    assert current==before
    assert observed['fields'][0]==dict(before['fields'][0],schema_key='email',schema_required=True,
        schema_binding={'step':'application','name':'Email','selector':'#email','id':'','key':''})
    assert {key:value for key,value in observed.items() if key!='fields'}=={key:value for key,value in current.items() if key!='fields'}


@pytest.mark.parametrize('fields,native',[
    ([definition('a','Name'),definition('b','Name')],[{'name':'Name'}]),
    ([definition('a','Name')],[{'name':'Name'},{'name':'Name'}]),
    ([definition('a','A')],[{'name':'A','id':'a'},{'name':'B','id':'a'}]),
])
def test_ambiguous_definition_or_native_labels_cannot_claim_coverage(fields,native):
    with pytest.raises(Refused) as error:schema(fields).observe({'fields':native})
    assert error.value.code=='APPLICATION_SCHEMA_AMBIGUOUS'


def test_exact_ids_reserve_matches_before_label_fallback():
    instance=schema([definition('a','Name'),definition('b','Other')])
    page=instance.observe({'fields':[{'id':'a','name':'Other'},{'id':'b','name':'Name'}]})
    assert [field['schema_key'] for field in page['fields']]==['a','b']
    instance.require_coverage()
    with pytest.raises(Refused):instance.observe({'step':{'id':'other'},'fields':[{'id':'a','name':'Other'}]})


def test_no_policy_ignores_nonstring_candidate_keys_before_using_actual_id():
    instance=schema([definition()])
    assert instance.observe({'fields':[{'id':'email','key':None,'name':'Email'}]})['fields'][0]['schema_key']=='email'


@pytest.mark.parametrize('bad',[None,False,[definition(),definition()], [dict(definition(),required=1)], [dict(definition(),selector='#invented')]])
def test_malformed_definitions_are_typed_refusals(bad):
    with pytest.raises(Refused) as error:schema(bad)
    assert error.value.code=='ADAPTER_SCHEMA_RECEIPT'


def test_unavailable_is_not_verified_empty_or_unsupported():
    schema([]).require_coverage()
    schema(None,status='unsupported').require_coverage()
    with pytest.raises(Refused) as error:schema(None,status='unavailable')
    assert error.value.code=='APPLICATION_SCHEMA_UNAVAILABLE'


def test_no_fill_retains_the_existing_no_verified_fill_gate(system):
    require_values(None)
    assert 'no verified fill' in system.gate('job-one')


def test_observation_alone_never_proves_an_answer():
    instance=schema([definition()])
    instance.observe({'fields':[{'id':'email','name':'Email'}]})
    fill={'schema':instance.receipt(),'rows':[dict(schema_key='email',schema_binding=instance.coverage['email'],value='person@example.org',verified=False)]}
    with pytest.raises(Refused) as error:require_values(fill)
    assert error.value.code=='APPLICATION_SCHEMA_INCOMPLETE'
    fill['rows'][0]['verified']=True
    require_values(fill)


@pytest.mark.parametrize('change',[{'selector':'#changed'},{'id':'changed'},{'name':'New label'}])
def test_saved_native_bindings_must_match_before_any_reuse(change):
    instance=schema([definition()])
    field={'id':'email','name':'Email','selector':'#email'}
    instance.observe({'fields':[field]})
    fresh=schema([definition()]);fresh.compare(instance.receipt())
    with pytest.raises(Refused) as error:fresh.observe({'fields':[{**field,**change}]})
    assert error.value.code=='FORM_CHANGED'


def test_saved_optional_bindings_cannot_silently_disappear():
    original=schema([definition(required=False)])
    original.observe({'fields':[{'name':'Email','selector':'#email'}]})
    fresh=schema([definition(required=False)]);fresh.compare(original.receipt())
    with pytest.raises(Refused) as error:fresh.observe({'fields':[]})
    assert error.value.code=='FORM_CHANGED'


def test_same_step_reobservation_drops_stale_coverage_and_rejects_saved_drift():
    instance=schema([definition('a','API label',required=False)])
    page={'step':{'id':'stepA'},'fields':[{'id':'a','name':'Native label','selector':'#field'}]}
    instance.observe(page)
    saved=instance.receipt()
    changed=deepcopy(page);changed['fields'][0]['id']='other'
    instance.observe(changed)
    assert instance.coverage=={}
    fresh=schema([definition('a','API label',required=False)]);fresh.compare(saved)
    fresh.observe(page)
    with pytest.raises(Refused) as error:fresh.observe(changed)
    assert error.value.code=='FORM_CHANGED'


@pytest.fixture
def installed(system,core_source,public_runtime,tmp_path,monkeypatch):
    home=tmp_path/'adapter-home';monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    directory=home/'.opencli/clis/greenhouse';directory.mkdir(parents=True)
    rendered=render_site_reads(core_source,'greenhouse')
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    resolver=dict(rendered['schema_resolver'],files={name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()})
    write_json(directory/'career.json',dict(version=1,site='greenhouse',platform=dict(version=1,commands={},schema_resolver=resolver),
        companies={'source-read':dict(version=1,commands={'detail':rendered['command']})}))
    (directory/'package.json').write_text('{"type":"module"}')
    data=tmp_path/'definition.json';log=tmp_path/'schema-requests.json'
    def set_fields(fields):
        write_json(data,{'questions':[{'label':field['label'],'required':field['required'],
            'fields':[{'name':field['key'],'type':'input_text','values':[{'label':option} for option in field['options']]}]} for field in fields]})
    set_fields([definition()])
    preload=tmp_path/'fetch.mjs'
    preload.write_text("import fs from 'node:fs';globalThis.fetch=async(url,init)=>{const calls=fs.existsSync(LOG)?JSON.parse(fs.readFileSync(LOG)):[];calls.push(String(url));fs.writeFileSync(LOG,JSON.stringify(calls));return new Response(fs.readFileSync(DATA),{status:200});};".replace('LOG',json.dumps(str(log))).replace('DATA',json.dumps(str(data))))
    def runner(argv,**kwargs):
        assert 'site-adapter-public.mjs' in argv[1]
        result=subprocess.run([argv[0],'--import',str(preload),*argv[1:]],capture_output=True,text=True,timeout=20)
        assert result.returncode==0,result.stderr
        return result.stdout
    monkeypatch.setattr(integrations,'run',runner)
    rec=system.record('job-one');rec.update(adapter='greenhouse',url='https://boards.greenhouse.io/fixture/jobs/42');system.save(rec)
    for field in system.browser.fields:
        if field['name']=='Email':field.update(id='email',required=False)
    return dict(set_fields=set_fields,log=log,directory=directory,system=system)


def fill(system):
    system.dispatch('pick','job-one',decision='approved')
    system.dispatch('fill','job-one')
    return system.fill('job-one')


def approve(system):
    for box in system.review('job-one')['boxes']:
        if box['state']!='approved':system.dispatch('box','job-one',name=box['name'],decision='approve')
    system.dispatch('approve-submit','job-one',by='phone',fill_digest=system.review('job-one')['fill_digest'])


def test_generated_public_schema_reaches_fill_review_and_exact_request(installed):
    system=installed['system'];filled=fill(system)
    row=next(row for row in filled['rows'] if row['name']=='Email')
    assert row['schema_key']=='email' and row['schema_required'] is True and row['required'] is False
    assert row['verified'] and filled['schema']['coverage']['email']['name']=='Email'
    assert Workflow.approval_content(filled)['schema']['digest']==filled['schema']['digest']
    approve(system);request=current_request(system)
    system.dispatch('submit','job-one',current_request_id=request)
    assert system.browser.clicks==['Submit application']
    assert len(read_json(installed['log']))>=2


def test_required_api_only_field_holds_before_native_fill(installed):
    system=installed['system'];installed['set_fields']([definition(),definition('server_only','Server-only requirement')])
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code=='APPLICATION_SCHEMA_UNOBSERVED'
    assert 'Server-only requirement' in str(error.value) and not system.browser.writes and not system.browser.clicks


def test_server_schema_change_refuses_current_request_before_restore_or_click(installed):
    system=installed['system'];fill(system);approve(system);request=current_request(system)
    before=list(system.browser.writes)
    installed['set_fields']([definition(),definition('new','New required answer')])
    with pytest.raises(Refused) as error:system.dispatch('submit','job-one',current_request_id=request)
    assert error.value.code in ('FORM_CHANGED','APPLICATION_SCHEMA_UNOBSERVED')
    assert system.browser.clicks==[]
    assert not read_json(system.adir('job-one')/'submit-intent.json',{}).get('attempted_at')


def test_approved_reopen_compares_definition_before_restoring_any_field(installed):
    system=installed['system'];filled=fill(system);approve(system)
    system.approved_resume=(__import__('workflow').digest(filled),__import__('workflow').digest(system.review('job-one')),
                            deepcopy(system.record('job-one')['ruling']))
    for field in system.browser.fields:field['value']=''
    before=list(system.browser.writes)
    installed['set_fields']([definition(required=False)])
    with pytest.raises(Refused) as error:system._journey(system.record('job-one'),system.browser.read(),
        system.browser.url,'demo',system.material_digest(system.record('job-one'),include_rules=False))
    assert error.value.code=='FORM_CHANGED' and system.browser.writes==before


def test_saved_walk_rejects_same_label_replacement_before_restoration(installed):
    system=installed['system'];filled=fill(system)
    for field in system.browser.fields:
        if field['name']=='Email':field.update(id='new-email',value='')
    before=list(system.browser.writes)
    with pytest.raises(Refused) as error:system._walk_saved(deepcopy(filled))
    assert error.value.code=='FORM_CHANGED' and system.browser.writes==before and not system.browser.clicks


def test_final_readback_cannot_complete_after_losing_required_binding(installed):
    system=installed['system'];installed['set_fields']([definition(label='API-only label')])
    original=system.browser.fill
    def changed(name,value,kind):
        receipt=original(name,value,kind)
        if name=='Email':
            next(field for field in system.browser.fields if field['name']==name)['id']='changed-email'
        return receipt
    system.browser.fill=changed
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code in ('READBACK_MISMATCH','APPLICATION_SCHEMA_UNOBSERVED')
    assert not (system.fill('job-one') or {}).get('complete') and not system.browser.clicks


def test_multistep_coverage_uses_this_journey_rows(installed):
    system=installed['system'];system.browser=Steps()
    installed['set_fields']([definition(),definition('start','Start date')])
    filled=fill(system)
    assert filled['schema']['coverage']['email']['step']=='contact'
    assert filled['schema']['coverage']['start']['step']=='replies'
    require_values(filled)
    missing=deepcopy(filled);missing['rows']=[row for row in missing['rows'] if row.get('schema_key')!='start']
    with pytest.raises(Refused):require_values(missing)


def test_api_required_missing_fact_asks_without_changing_native_required(installed):
    system=installed['system'];installed['set_fields']([definition('unknown','Personal fact')])
    system.browser.fields.append(dict(name='Personal fact',id='unknown',type='text',required=False,value=''))
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code=='MISSING_FACT'
    row=next(row for row in system.fill('job-one')['rows'] if row['name']=='Personal fact')
    assert row['schema_required'] and not row['required'] and row['missing']
    assert any('required definition answer' in reason for reason in system.gate('job-one'))


def test_apply_request_also_binds_schema_signature_and_native_mapping(installed):
    system=installed['system'];filled=fill(system)
    requests=CurrentRequests(system.root)
    request=requests.issue(system,[dict(id='job-one',approved_content=system.approval_content(filled),
        material_digest=system.material_digest(system.record('job-one')))],by='phone',intent='apply')
    changed=deepcopy(filled);changed['schema']['digest']='0'*64
    write_json(system.adir('job-one')/'form_fill.json',changed)
    with pytest.raises(Refused) as error:requests.validate(system,request['id'],'job-one')
    assert error.value.code=='STALE_REQUEST' and not system.browser.clicks


def test_proposed_schema_bound_answers_match_the_actual_fresh_journey(installed):
    system=installed['system'];template=fill(system)
    system.dispatch('park','job-one')
    seed(system,'fresh',adapter='greenhouse')
    rec=system.record('fresh');rec['url']='https://boards.greenhouse.io/fixture/jobs/43';system.save(rec)
    proposed=system.dispatch('propose','fresh',template_id='job-one')
    assert proposed['state']=='proposed',proposed
    assert proposed['live_verified'] is False and not system.fill('fresh')
    requests=CurrentRequests(system.root)
    request=requests.issue(system,[dict(id='fresh',approved_content=proposed['approved_content'],
        material_digest=proposed['material_digest'])],by='phone',intent='apply')
    for field in system.browser.fields:field['value']=''
    system.dispatch('pick','fresh',decision='approved')
    system.dispatch('fill','fresh')
    actual=system.fill('fresh')
    assert proposed['approved_content']==system.approval_content(actual)
    requests.validate(system,request['id'],'fresh')
    assert not system.browser.clicks


def test_public_definition_and_native_required_contract_reach_same_dom_preflight(installed,reader):
    from integrations import OpenCLIBrowser
    system=installed['system']
    html='''<h1>Application</h1><form id="application"><label>Email<input id="email" type="email"></label>
      <button type="submit">Submit application</button></form>
      <script>window.finalClicks=0;document.querySelector('form').onsubmit=e=>{e.preventDefault();window.finalClicks++};</script>'''
    reader(html)
    path=reader.url.removeprefix(reader.base)
    reader.pages[path+'?gh_jid=42']=html
    url=reader.url+'?gh_jid=42'
    reader.command('open',url)
    manifest=read_json(installed['directory']/'career.json')
    manifest['platform']['schema_resolver']['input_defaults']={'board':'fixture'}
    write_json(installed['directory']/'career.json',manifest)
    rec=system.record('job-one');rec['url']=url;system.save(rec)
    settings=read_json(system.root/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled')
    write_json(system.root/'settings.json',settings)
    system.browser=OpenCLIBrowser(settings,root=system.root,runner=reader.runner)
    filled=fill(system)
    assert filled['rows'][0]['required'] is False and filled['rows'][0]['schema_required'] is True
    approve(system);request=current_request(system)
    last=filled['steps'][-1]
    approved=(deepcopy(last['rows']),last.get('prefix'),last['url'],last)
    assert system.browser.preflight_submit('Submit application',approved=approved,
        context=system.submit_context('job-one',request))['career_preflight']
    reader.command('eval',"document.querySelector('#email').id='changed-email';true")
    with pytest.raises(Refused) as error:system.browser.preflight_submit('Submit application',approved=approved,
        context=system.submit_context('job-one',request))
    assert error.value.code=='FORM_CHANGED'
    reader.command('eval',"document.querySelector('#changed-email').id='email';true")
    installed['set_fields']([definition(),definition('new','New server requirement')])
    with pytest.raises(Refused) as error:system.browser.preflight_submit('Submit application',approved=approved,
        context=system.submit_context('job-one',request))
    assert error.value.code=='FORM_CHANGED'
    assert reader.command('eval','window.finalClicks')==0 and not reader.posts
    assert not read_json(system.adir('job-one')/'submit-intent.json',{})
