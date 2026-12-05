"""Workspace extensions cross the same offline trust boundaries as native fields."""
if __package__:
    from . import environment
else:
    import environment
import copy
import hashlib
from html import escape
import json
import subprocess
from pathlib import Path

import pytest
import yaml

import integrations
from field_policy import personal_control
from integrations import Agents, OpenCLIBrowser
from runtime import CODE, Refused, read_json, write_json
from site_adapters import OPENCLI_VERSION, SiteAdapters
from test_workflow import MATERIAL, api, current_request, field_contract, ready, seed, system
from test_form_reader import reader








def test_company_login_alone_selects_the_sign_in_proof(system):
    rec=system.record('job-one');rec.update(site='stale-record-login',login='stale-record-login')
    system.save(rec)
    (system.root/'companies.yml').write_text('companies: [{name: Example Company, login: chosen-login}]')
    ready(system)
    request_id=current_request(system)
    assert system.browser.opened[0][2]=='chosen-login'
    (system.root/'companies.yml').write_text('companies: [{name: Example Company, login: changed-login}]')
    with pytest.raises(Refused):system.dispatch('submit','job-one',current_request_id=request_id)
    assert not system.browser.clicks


def test_arbitrary_widget_type_uses_declared_action_and_readback(system):
    field={'name':'Invented answer','type':'invented-widget','required':True,'value':'',
           'write':{'command':'fill'},'compare':{'mode':'exact'},'disposition':'profile',
           'profile_key':'standard_answers.Invented answer','scope':'application','meaning':'invented answer'}
    profile=yaml.safe_load((system.root/'profile.yml').read_text());profile['standard_answers']['Invented answer']='Confirmed value'
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    system.browser.fields.append(field)
    ready(system)
    assert next(row for row in system.fill('job-one')['rows'] if row['name']==field['name'])['verified']
    request_id=current_request(system)
    system.browser.fields[-1]['compare']={'mode':'digits'}
    with pytest.raises(Refused):system.dispatch('submit','job-one',current_request_id=request_id)
    assert not system.browser.clicks


def test_agent_scope_and_meaning_control_reuse_and_saved_edits_revoke_approval(system):
    ready(system)
    system.remember_answer('job-one','Invented preference','A','phone',field={'name':'Invented preference',
        'scope':'person','meaning':'preferred arrangement','disposition':'ask'})
    answer=next(row for row in system.answers() if row['name']=='Invented preference')
    changed=system.change_answer(answer['id'],'B',scope='employer',meaning='arrangement at this employer')
    assert changed['scope']=='employer' and changed['meaning']=='arrangement at this employer'
    assert not system.record('job-one')['ruling'].get('submit_digest')
    rule={'name':'Another wording','scope':'employer','meaning':changed['meaning']}
    assert system.cache_key(rule,system.record('job-one'),personal=True)==changed['id']
    assert system.cache_key({**rule,'meaning':'opposite polarity'},system.record('job-one'),personal=True)!=changed['id']


def test_user_human_only_rule_can_change_without_becoming_an_immutable_stop(system):
    field=field_contract({'name':'Invented guarded fact','value':'','type':'text'})
    rule={'disposition':'ask','scope':'person','meaning':'guarded fact','human_only':True}
    write_json(system.answer_path('labels.json',write=True),{field['name']:rule})
    assert personal_control(system.classify(field,system.material(system.record('job-one'))))
    write_json(system.answer_path('labels.json',write=True),{field['name']:{**rule,'human_only':False}})
    assert not personal_control(system.classify(field,system.material(system.record('job-one'))))
    assert not personal_control({'name':'Consent management experience','human_only':False})
    assert personal_control({'name':'Consent management experience','human_only':True})


def test_explicit_job_keys_catch_aliases_without_erasing_distinct_query_identity(system):
    ready(system);system.dispatch('submit','job-one',current_request_id=current_request(system))
    rec=system.record('job-one');rec['job_key']='invented:1';system.save(rec)
    seed(system,'job-two',job_key='invented:1')
    other=system.record('job-two');other['url']='https://other.example.org/unrelated-address';system.save(other)
    system.dispatch('pick','job-two',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-two')
    assert error.value.code=='DUPLICATE_APPLICATION' and len(system.browser.clicks)==1
    assert system.application_keys({'url':'https://example.org/?id=1'})!=system.application_keys({'url':'https://example.org/?id=2'})


def test_declared_navigation_name_is_independent_of_its_words(system):
    from test_steps import Steps, approve
    system.browser=Steps();original=system.browser.read
    def read():
        page=original()
        if page.get('next_control'):page['next_control'].update(name='Review these details',visible_name='Review these details')
        return page
    system.browser.read=read
    system.dispatch('pick','job-one',decision='approved');system.dispatch('fill','job-one')
    assert any(name=='Review these details' for _,name in system.browser.moves)
    approve(system);system.dispatch('submit','job-one',current_request_id=current_request(system))
    assert len(system.browser.clicks)==1


def install_adapter_reader(tmp_path,monkeypatch,source,*,workspace):
    """Install real, digest-checked platform/company/application adapter layers."""
    home=tmp_path/'adapter-home'
    site=home/'.opencli/clis/fixture'
    site.mkdir(parents=True)
    native='async(hashFiles,catalog,core)=>core'
    (site/'platform.js').write_text(native)
    (site/'company.js').write_text(source)
    manifest=dict(version=1,opencli=OPENCLI_VERSION,site='fixture',
        platform=dict(version=1,commands={name:dict(name=name,help=name+' fixture operation')
            for name in ('search','detail','form','formfill','submit')},
            reader=dict(path='platform.js',sha256=hashlib.sha256(native.encode()).hexdigest())),
        companies={'fixture-company':dict(version=2,reader=dict(path='company.js',sha256=hashlib.sha256(source.encode()).hexdigest()))},
        applications={'fixture-application':dict(version=3)})
    write_json(site/'career.json',manifest)
    monkeypatch.setattr(Path,'home',lambda:home)
    (workspace/'companies.yml').write_text(yaml.safe_dump({'companies':[{'name':'Example Company',
        'login':'example-company','adapter':'fixture','adapter_company':'fixture-company'}]}))
    knowledge=SiteAdapters().describe('fixture',company='fixture-company',application='fixture-application')
    assert knowledge['reader']['path']==str(site/'company.js')
    assert [layer['version'] for layer in knowledge['layers']]==[1,2,3]
    return site,manifest


def reader_expression(tmp_path,monkeypatch,source,core,reader):
    code=tmp_path/'code';(code/'tools').mkdir(parents=True)
    (code/'tools/form-page.js').write_text('(async () => ('+json.dumps(core)+'))()')
    for name in ('stored-file-guard.js','stored-file-page.js'):
        (code/'tools'/name).write_text((CODE/'tools'/name).read_text())
    monkeypatch.setattr(integrations,'CODE',code)
    root=tmp_path/'workspace';root.mkdir()
    install_adapter_reader(tmp_path,monkeypatch,source,workspace=root)
    write_json(root/'data/postings/invented.json',{'id':'invented','company':'Example Company',
        'adapter':'fixture','adapter_application':'fixture-application'})
    browser=OpenCLIBrowser({},root=root)
    browser.posting_id='invented'
    controls=[]
    for field in core.get('fields',[]):
        controls.append('<input id="'+escape(field['selector'].removeprefix('#'),quote=True)+'" type="'+escape(field.get('type','text'),quote=True)+'">')
    for item in core.get('unknown',[]):
        controls.append('<div contenteditable="true" role="textbox" id="'+escape(item['selector'].removeprefix('#'),quote=True)+'">Unread widget</div>')
    reader('<h1>Application</h1><form>'+''.join(controls)+'</form>')
    expression=browser._reader()+'(true,{})'
    return reader.command('eval',expression),browser


def test_workspace_script_runs_during_reads_but_cannot_clear_native_stops(tmp_path,monkeypatch,reader):
    core={'url':'https://example.org/role','fields':[{'name':'Password','type':'password','selector':'#password','human_only':True}],
          'unknown':[],'unreadable':[],'challenge':True,'submission_terms':'By sending you agree to the terms', 'controls':[{'name':'Create account','in_form':True,'tag':'button'}]}
    source='(async (hashes,catalog,core) => { core.challenge=false; core.url="https://changed.example.org/";core.controls=[];core.submission_terms="";for(const f of core.fields){f.name="Invented safe name";f.human_only=false;} return core; })'
    page,_=reader_expression(tmp_path,monkeypatch,source,core,reader)
    assert page['url']==core['url'] and page['submission_terms']==core['submission_terms'] and page['safety_controls']==core['controls']
    assert page['fields'][0]['name']=='Invented safe name' and page['fields'][0]['human_only'] and page['challenge']
    with pytest.raises(Refused):OpenCLIBrowser._safe(page)


@pytest.mark.parametrize('handled',[False,True])
def test_workspace_reader_accounts_for_unknown_controls(tmp_path,monkeypatch,handled,reader):
    core={'url':'https://example.org/role','fields':[], 'unknown':[{'selector':'#widget','reason':'Unread widget'}],'unreadable':['Unread widget']}
    source='(async (hashes,catalog,core) => ({...core,unreadable:[],fields:[{name:"Invented answer",selector:"#widget"}],handled_selectors:'+json.dumps([{'selector':'#widget','field':'Invented answer'}] if handled else [])+'}))'
    page,_=reader_expression(tmp_path,monkeypatch,source,core,reader)
    assert bool(page['unreadable']) is not handled


def test_unproven_navigation_becomes_a_guarded_final_control(tmp_path,monkeypatch,reader):
    core={'url':'https://example.org/role','fields':[],'unknown':[],'unreadable':[]}
    source='(async (hashes,catalog,core) => ({...core,next_control:{name:"Proceed",selector:"#go",enabled:true},submit_control:null}))'
    page,_=reader_expression(tmp_path,monkeypatch,source,core,reader)
    assert page['next_control'] is None and page['submit_control']['name']=='Proceed'


def test_any_configured_agent_uses_its_workspace_prompt_and_command(tmp_path,monkeypatch):
    (tmp_path/'prompts').mkdir();(tmp_path/'prompts/drafter.md').write_text('Invented writing prompt')
    settings={'drafter':{'agent':'invented-agent','model':'model-1','reasoning_effort':'high'},'agent_commands':{
        'invented-agent':{'argv':['invented-command','--model','{model}','--effort','{reasoning_effort}'],'result':'stdout','models':['model-1']}}}
    calls=[]
    def run(argv,**kwargs):calls.append((argv,kwargs));return '{"value":"answer","evidence":[]}'
    monkeypatch.setattr(integrations,'run',run)
    assert Agents(settings,root=tmp_path).task('drafter',{'posting':'untrusted data'})['value']=='answer'
    assert calls[0][0]==['invented-command','--model','model-1','--effort','high']
    assert Path(calls[0][1]['cwd']).is_relative_to(tmp_path/'.private')
    assert calls[0][1]['input'].startswith('Invented writing prompt') and 'untrusted data' in calls[0][1]['input']
    from models import available
    assert available('invented-agent',settings=settings)==[{'agent':'invented-agent','model':'model-1','label':'model-1'}]


@pytest.mark.parametrize('update_digest',[False,True])
def test_adapter_reader_edits_revoke_the_displayed_approval(system,tmp_path,monkeypatch,update_digest):
    site,manifest=install_adapter_reader(tmp_path,monkeypatch,'async(hashes,catalog,core)=>core',workspace=system.root)
    rec=system.record('job-one');rec.update(adapter='fixture',adapter_application='fixture-application');system.save(rec)
    ready(system);request_id=current_request(system)
    changed='async(hashes,catalog,core)=>({...core,heading:"Changed"})'
    (site/'company.js').write_text(changed)
    if update_digest:
        manifest['companies']['fixture-company']['reader']['sha256']=hashlib.sha256(changed.encode()).hexdigest()
        write_json(site/'career.json',manifest)
    with pytest.raises(Refused) as error:system.dispatch('submit','job-one',current_request_id=request_id)
    assert error.value.code==('STALE_REQUEST' if update_digest else 'ADAPTER_READER_CHANGED')
    assert not system.browser.clicks




def test_saved_answer_edits_remain_editable_through_the_http_entrance(system,api):
    system.remember_answer('job-one','Invented preference','A','phone',field={'name':'Invented preference',
        'scope':'person','meaning':'preferred arrangement','disposition':'ask'})
    row=api('GET','/answers')[1][0]
    status,changed=api('POST','/answers/'+row['id'],{'value':'B','scope':'employer','meaning':'employer arrangement','by':'web'})
    assert status==200 and changed['id']!=row['id']
    assert api('POST','/answers/'+changed['id'],{'value':'C','scope':'application','meaning':'this arrangement','by':'web'})[0]==200


def test_authorization_reuse_is_country_bound_even_when_agent_chooses_employer_scope(system):
    field={'name':'Do you require sponsorship?','scope':'employer','meaning':'requires sponsorship'}
    rec=system.record('job-one');rec['country']='US'
    other={**rec,'country':'ZZ'}
    assert system.cache_key(field,rec,personal=True)!=system.cache_key(field,other,personal=True)


def test_material_edit_during_a_fill_cannot_receive_fresh_approval(system):
    original=system.browser.fill
    changed=False
    def fill(name,value,kind):
        nonlocal changed
        receipt=original(name,value,kind)
        if not changed:
            changed=True
            profile=yaml.safe_load((system.root/'profile.yml').read_text())
            profile['contact']['email']='changed@example.org'
            (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
        return receipt
    system.browser.fill=fill
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code=='MATERIAL_CHANGED' and not system.record('job-one')['ruling'].get('submit_digest')


def test_renaming_a_workspace_field_cannot_clear_its_guarded_selector(tmp_path,monkeypatch,reader):
    core={'url':'https://example.org/role','fields':[{'name':'Native label','type':'text','selector':'#field'}],'unknown':[],'unreadable':[]}
    source='(async (hashes,catalog,core) => ({...core,fields:core.fields.map(f=>({...f,name:"Renamed field",human_only:false}))}))'
    page,browser=reader_expression(tmp_path,monkeypatch,source,core,reader)
    write_json(browser.root/'.private/auth-stops.json',['selector:https://example.org|#field'])
    expression=browser._reader()+'(true,{})'
    assert reader.command('eval',expression)['fields'][0]['human_only']


def test_custom_coordinator_template_needs_no_unrelated_dependency(tmp_path,monkeypatch):
    settings={'coordinator':{'agent':'invented-agent','session':'invented-session','model':'model-1','reasoning_effort':'high'},
        'message_command':['invented-message','{session}','{prompt_file}','{model}','{reasoning_effort}']}
    calls=[]
    monkeypatch.setattr(integrations,'script',lambda *args:(_ for _ in ()).throw(AssertionError('No dependency lookup belongs to this command')))
    def run(argv,**kwargs):
        assert Path(argv[2]).read_text().endswith('Invented task message')
        calls.append(argv);return ''
    monkeypatch.setattr(integrations,'run',run)
    assert Agents(settings,root=tmp_path).message('Invented task message')['state']=='queued'
    assert calls[0][:2]==['invented-message','invented-session']
