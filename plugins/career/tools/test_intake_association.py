"""Unseeded public intake, actual public detail CLI, explicit data association."""
import environment
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Event, Thread

import pytest

import career
import intake
import serve
from current_requests import CurrentRequests
from integrations import run as dependency_run
from runtime import Refused, read_json, write_json
from setup import prepare
from site_adapters import SiteAdapters
from test_site_companies import public_runtime
from test_workflow import Browser, Agents, Text
from workflow import Workflow


URL='https://platform.example.org/jobs/fresh'
APPLICATION='https://employer.example.org/jobs/fresh'
COMPANY=dict(id='chosen-company',name='Personally Chosen Company',login='chosen-login',
             adapter='employer-platform',adapter_company='chosen-layer')


@pytest.fixture
def home(tmp_path,public_runtime,monkeypatch):
    root=tmp_path/'career';prepare(root)
    workflow=Workflow(root,browser=Browser(),agents=Agents(),text=Text())
    # This existing public configuration entrance owns the personal choice.
    workflow.dispatch('save',target={'setup_object':'targets'},value=json.dumps({'companies':[COMPANY]}))
    assert list((root/'data/postings').glob('*.json'))==[]
    intake.configure(workflow,'forwarded',enabled=True)
    observed=dict(title='Actually observed role',company='Different observed company label',url=URL,
                  external_url=APPLICATION,description='Observed fixture source description.')
    payload=tmp_path/'observed-detail.json';write_json(payload,[observed])
    clis=tmp_path/'clis';site=clis/'platform-discovery';site.mkdir(parents=True)
    manifest=dict(version=1,site='platform-discovery',platform=dict(version=1,commands={'detail':dict(
        name='job',help='Read one fixture posting',browser=False,access='read',transport='public')}))
    write_json(site/'career.json',manifest)
    (site/'job.js').write_text("import {cli} from '@jackwener/opencli/registry';import fs from 'node:fs';\n"
        "cli({site:'platform-discovery',name:'job',browser:false,access:'read',description:'Read one source posting',"
        "args:[{name:'url',positional:true,required:true}],func:async(args)=>{if(args.url!=="+json.dumps(URL)+")"
        "throw new Error('Wrong actual source URL');return JSON.parse(fs.readFileSync("+json.dumps(str(payload))+",'utf8'));}});\n")
    actual=SiteAdapters(clis,runner=dependency_run)
    monkeypatch.setattr(intake,'_adapters',lambda:actual)
    monkeypatch.setattr(intake,'check_link',lambda url:dict(url=url,status=200))
    return dict(workflow=workflow,root=root,api=actual,site=site,payload=payload,observed=observed)


@pytest.fixture
def system(home):return home['workflow']  # Existing HTTP harness, with no seeded posting.


@pytest.fixture
def api(system,monkeypatch):
    store=serve.Store(system.root/'data/postings');store._workflow=system
    monkeypatch.setattr(serve.Handler,'store',store,raising=False)
    monkeypatch.setattr(serve.Handler,'token','synthetic-api-token',raising=False)
    monkeypatch.setattr(serve.Handler,'files_root',system.root,raising=False)
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    def request(method,path,body=None,token='synthetic-api-token',mount='/web/api'):
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        connection.request(method,mount+path,body=json.dumps(body) if body is not None else None,
            headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        response=connection.getresponse();data=json.loads(response.read());connection.close()
        return response.status,data
    yield request
    server.shutdown();server.server_close();thread.join()


def add(home,**kwargs):
    event=intake.add(home['workflow'],URL,**kwargs)
    return event['posting_id']


def capture(home,pid):
    return intake.detail(home['workflow'],pid,adapter='platform-discovery',arguments=[URL])


def selection(capture):
    return dict(detail_id=capture['id'],seen=capture['seen'],company_key=COMPANY['id'],
                site=COMPANY['login'],application_url_field='external_url')


def test_unknown_public_intake_then_real_detail_and_explicit_separate_company_routing(home):
    workflow=home['workflow'];pid=add(home)
    initial=workflow.record(pid)
    assert initial['company']=='Unknown company' and initial['untrusted'] and not initial.get('adapter')
    shown=capture(home,pid)
    assert shown['observed']==home['observed'] and shown['companies']==[COMPANY]
    assert shown['adapter']=='platform-discovery' and shown['receipt']['knowledge']['commands']['detail']['access']=='read'
    assert workflow.record(pid)==initial
    result=intake.associate(workflow,pid,**selection(shown),by='web')
    rec=workflow.record(pid)
    assert rec['company']==COMPANY['name']!=shown['observed']['company']
    assert (rec['adapter'],rec['adapter_company'],rec['site'],rec['login'])==(
        COMPANY['adapter'],COMPANY['adapter_company'],COMPANY['login'],COMPANY['login'])
    assert rec['source_evidence']['adapter']=='platform-discovery'
    assert rec['url']==URL and rec['posting']['apply_url']==APPLICATION and rec['untrusted'] is True
    assert result['association']['original_intake_apply_url']==URL and rec['source']=='forwarded'
    assert not workflow.browser.opened and not workflow.browser.writes and not workflow.browser.clicks
    assert not workflow.agents.tasks and not workflow.agents.messages
    assert not list((home['root']/'.private/current-requests').glob('*.json'))
    with pytest.raises(Refused):CurrentRequests(home['root']).read(shown['id'])


def test_original_intake_evidence_is_preserved_and_add_retry_deduplicates(home):
    original=dict(adapter='original-discovery',posting={'title':'Original observed title'})
    pid=add(home,evidence=original);shown=capture(home,pid)
    intake.associate(home['workflow'],pid,**selection(shown),by='phone')
    rec=home['workflow'].record(pid)
    assert rec['source_evidence']==original and rec['intake_association']['discovery_adapter']=='platform-discovery'
    event=intake.add(home['workflow'],URL)
    assert event['state']=='duplicate' and event['posting_id']==pid
    assert len(list((home['root']/'data/postings').glob('*.json')))==1


def test_existing_signin_login_spelling_is_not_changed_to_an_adapter_namespace(home):
    row=dict(COMPANY,login='Employer.login_v2')
    home['workflow'].dispatch('save',target={'setup_object':'targets','replace':True},value=json.dumps({'companies':[row]}))
    pid=add(home);shown=capture(home,pid);args=dict(selection(shown),site=row['login'])
    result=intake.associate(home['workflow'],pid,**args,by='web')
    assert result['record']['login']==row['login'] and result['record']['adapter']==row['adapter']


def test_positional_source_url_with_query_is_bound_as_a_complete_argument(home):
    url=URL+'?location=US'
    pid=intake.add(home['workflow'],url)['posting_id']
    script=home['site']/'job.js';script.write_text(script.read_text().replace(json.dumps(URL),json.dumps(url)))
    shown=intake.detail(home['workflow'],pid,adapter='platform-discovery',arguments=[url])
    assert shown['url']==url and shown['arguments']==[url]


@pytest.mark.parametrize('change',['seen','capture','record','knowledge','company'])
def test_association_compare_and_swap_refuses_changed_inputs_without_enriching(home,change):
    workflow=home['workflow'];pid=add(home);shown=capture(home,pid);args=selection(shown)
    if change=='seen':args['seen']='0'*64
    elif change=='capture':
        path=intake._capture_path(home['root'],shown['id']);saved=read_json(path)
        saved['observed']['external_url']='https://other.example.org/application';write_json(path,saved)
    elif change=='record':
        path=home['root']/'data/postings'/(pid+'.json');rec=read_json(path);rec['url']='https://platform.example.org/changed';write_json(path,rec)
    elif change=='knowledge':
        path=home['site']/'career.json';manifest=read_json(path);manifest['platform']['version']+=1;write_json(path,manifest)
    else:
        row=dict(COMPANY,login='changed-login')
        workflow.dispatch('save',target={'setup_object':'targets','replace':True},value=json.dumps({'companies':[row]}))
    before=workflow.record(pid)
    with pytest.raises(Refused):intake.associate(workflow,pid,**args,by='phone')
    assert workflow.record(pid)==before and not before.get('intake_association')


@pytest.mark.parametrize('change',['company','site','url-field','by'])
def test_association_requires_personal_explicit_existing_choices(home,change):
    pid=add(home);shown=capture(home,pid);args=dict(selection(shown),by='web')
    args[{'company':'company_key','site':'site','url-field':'application_url_field','by':'by'}[change]]={
        'company':'invented-company','site':'guessed-platform-login','url-field':'inferred_url','by':'agent'}[change]
    before=home['workflow'].record(pid)
    with pytest.raises(Refused):intake.associate(home['workflow'],pid,**args)
    assert home['workflow'].record(pid)==before


def test_unsettled_request_blocks_association_even_when_record_still_new(home):
    workflow=home['workflow'];pid=add(home);shown=capture(home,pid)
    CurrentRequests(home['root']).issue(workflow,[{'id':pid}],by='web',intent='fill')
    with pytest.raises(Refused) as error:intake.associate(workflow,pid,**selection(shown),by='web')
    assert error.value.code=='INTAKE_ASSOCIATION_STATE' and not workflow.record(pid).get('intake_association')


def test_existing_reservation_blocks_association_without_retargeting_actor_work(home):
    from worker_queue import WorkerQueue,reserve_company
    workflow=home['workflow'];pid=add(home);shown=capture(home,pid)
    scope=dict(dispatch_id='fixture-dispatch',current_request_id='fixture-request',application_id=pid,
        action='fill',company_key='Unknown company',company_revision='fixture-revision',site='platform-discovery',selection={})
    def reserve(*args,**kwargs):reserve_company(home['root'],scope)
    assert WorkerQueue(home['root'],settings={'roles':{'worker':{'count':1}}},action_callback=reserve).run(
        [dict(id=pid,site=scope['site'],company_key=scope['company_key'])],action='fill',current_request_id=scope['current_request_id'])['ok']
    before=workflow.record(pid)
    with pytest.raises(Refused) as error:intake.associate(workflow,pid,**selection(shown),by='phone')
    assert error.value.code=='INTAKE_ASSOCIATION_STATE' and workflow.record(pid)==before


@pytest.mark.parametrize('change',['approved','attempt-intent'])
def test_approval_or_attempt_evidence_refuses_association(home,change):
    workflow=home['workflow'];pid=add(home);shown=capture(home,pid)
    if change=='approved':workflow.dispatch('pick',pid,decision='approved',by='phone')
    else:
        # A concurrent attempt tombstone is failure-injection after public intake.
        write_json(workflow.adir(pid)/'submit-intent.json',{'attempted_at':'historical fixture attempt'})
    before=workflow.record(pid)
    with pytest.raises(Refused):intake.associate(workflow,pid,**selection(shown),by='phone')
    assert workflow.record(pid)==before


@pytest.mark.parametrize('kind',['write-command','multiple-rows','missing-url-argument'])
def test_detail_requires_one_read_only_result_for_this_url(home,kind):
    workflow=home['workflow'];pid=add(home)
    if kind=='write-command':
        path=home['site']/'career.json';manifest=read_json(path)
        manifest['platform']['commands']['detail']['access']='write';write_json(path,manifest)
    elif kind=='multiple-rows':write_json(home['payload'],[home['observed'],home['observed']])
    before=workflow.record(pid)
    with pytest.raises(Refused):
        intake.detail(workflow,pid,adapter='platform-discovery',arguments=[] if kind=='missing-url-argument' else [URL])
    assert workflow.record(pid)==before and not (home['root']/'.private/intake-details').exists()


def test_company_gate_serializes_association_with_current_request_issuer(home,monkeypatch):
    workflow=home['workflow'];pid=add(home);shown=capture(home,pid)
    describe=home['api'].describe;entered=Event();release=Event()
    def hold(*args,**kwargs):
        result=describe(*args,**kwargs);entered.set();assert release.wait(5);return result
    monkeypatch.setattr(home['api'],'describe',hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(intake.associate,workflow,pid,**selection(shown),by='phone')
        assert entered.wait(5)
        try:
            with pytest.raises(Refused) as error:CurrentRequests(home['root']).issue(workflow,[{'id':pid}],by='web',intent='fill')
            assert error.value.code=='BUSY'
        finally:release.set()
        assert future.result(timeout=5)['posting_id']==pid


def test_cli_detail_and_personal_association_share_public_operations(home,tmp_path,monkeypatch,capsys):
    pid=add(home);arguments=tmp_path/'arguments.json';write_json(arguments,[URL])
    prefix=['--home',str(home['root']),'intake']
    assert career.main(prefix+['detail',pid,'--adapter','platform-discovery','--arguments-file',str(arguments)])==0
    shown=json.loads(capsys.readouterr().out)
    args=prefix+['associate',pid,'--detail-id',shown['id'],'--seen',shown['seen'],'--company-key',COMPANY['id'],
        '--site',COMPANY['login'],'--application-url-field','external_url']
    monkeypatch.setattr('sys.stdin.isatty',lambda:False)
    with pytest.raises(Refused):career.main(args)
    assert home['workflow'].record(pid)['company']=='Unknown company'
    capsys.readouterr()
    monkeypatch.setattr('sys.stdin.isatty',lambda:True);monkeypatch.setattr('builtins.input',lambda prompt:'yes')
    assert career.main(args)==0
    assert home['workflow'].record(pid)['intake_association']['by']=='terminal-person'


@pytest.mark.parametrize('mount,by',[('/web/api','web'),('/api','phone')])
def test_authenticated_http_add_detail_and_associate_use_strict_additive_routes(home,api,mount,by):
    request=lambda *args,**kwargs:api(*args,**kwargs,mount=mount)
    status,event=request('POST','/intake',dict(url=URL,channel='forwarded'))
    assert status==200 and event['state']=='accepted';pid=event['posting_id']
    assert request('POST','/intake',dict(url=URL,channel='forwarded'))[1]['posting_id']==pid
    body=dict(pid=pid,adapter='platform-discovery',arguments=[URL])
    assert request('POST','/intake/detail',body,token='invalid')[0]==401
    assert not (home['root']/'.private/intake-details').exists()
    assert request('POST','/intake/detail',dict(body,rec={'company':'invented'}))[0]==400
    status,shown=request('POST','/intake/detail',body);assert status==200
    association=dict(selection(shown),pid=pid)
    assert request('POST','/intake/associate',dict(association,by='agent'))[0]==409
    assert request('POST','/intake/associate',dict(association,roles={'worker':{}}))[0]==400
    status,result=request('POST','/intake/associate',association)
    assert status==200 and result['association']['by']==by
    assert result['record']['adapter']==COMPANY['adapter'] and result['record']['untrusted']
