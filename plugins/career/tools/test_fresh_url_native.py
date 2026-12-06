"""Unseeded URL through public data choices, company work and a fresh native final.

Only source HTTP, sign-in grants and model/process transports are fixture seams.
The actual guarded engine, stock CDP writer and current requests own all effects.
"""
import environment
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
from threading import Thread

import pytest

import career
import intake
import serve
import work_requests
from current_requests import CurrentRequests
from integrations import OpenCLIBrowser
from runtime import read_json, write_json
from setup import prepare
from site_adapters import SiteAdapters
from test_form_reader import reader
from test_onboarding import values, roles
from test_site_companies import public_runtime
from test_workflow import Agents, Text, MATERIAL
from testing.company_cli import company_cli
from worker_queue import company_reservations
from workflow import Workflow


SOURCE='https://platform.example.invalid/jobs/fresh'
APPLICATION='https://employer.example.invalid/application'
CONFIRMATION='https://employer.example.invalid/confirmation'
COMPANY=dict(id='explicit-company',name='Personally selected company',login='employer-login',
             adapter='employer-fixture',adapter_company='explicit-layer')


def role_choices():
    return {name:dict(app='codex',model='explicit-fixture-model',reasoning_effort='high',
        count=0 if name=='reviewer' else 1,confirmed=True) for name in roles()}


@dataclass
class Tour:
    root:Path
    native:object
    log:Path
    agents:object
    text:object
    cv:Path
    proof:Path
    transport:object=None

    def workflow(self,application=None):
        settings=read_json(self.root/'settings.json')
        browser=OpenCLIBrowser(settings,root=self.root,runner=self.native.runner)
        return Workflow(self.root,posting_id=application['id'] if application else None,
                        browser=browser,agents=self.agents,text=self.text)

    def posts(self):
        return [row for row in read_json(self.log,[]) if row['method']=='POST']


@pytest.fixture
def tour(tmp_path,monkeypatch,reader,public_runtime,browser_dependencies,request):
    proof=Path(os.environ.get('CAREER_TOUR_PROOF_DIR',str(tmp_path/'retained-proof')))/'cases'/request.node.name
    proof.mkdir(parents=True,exist_ok=True)
    root=tmp_path/'career';prepare(root)
    cv=tmp_path/'provided-cv.txt';cv.write_text(MATERIAL)
    assert not list((root/'data/postings').glob('*.json'))
    # Initialize one actual owned target, then fulfill public origins on that tab.
    reader('<h1>Owned fixture target</h1>')
    log=tmp_path/'native-requests.json';write_json(log,[])
    configuration=tmp_path/'intercept.json'
    write_json(configuration,dict(source_url=SOURCE,application_url=APPLICATION,confirmation_url=CONFIRMATION,
        log=str(log),source_html='<h1 id="role">Observed research engineer</h1><p id="company">Platform employer label</p>'
            '<p id="description">An observed synthetic role.</p><a id="apply" href="'+APPLICATION+'">Apply externally</a>',
        application_html='<h1>Application</h1><form action="/confirmation" method="post">'
            '<label for="email">Email</label><input id="email" name="email" type="email" required '
            'oninput="window.tourInputs++"><button type="submit">Submit application</button></form>'
            '<script>window.tourInputs=0;</script>'))
    helper=Path(__file__).parent/'testing/tour_intercept.mjs'
    process=subprocess.Popen(['node',str(helper),browser_dependencies['opencli'],str(configuration)],
        env=reader.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:ready=json.loads(pool.submit(process.stdout.readline).result(timeout=15))
            except BaseException:
                process.terminate();raise
        assert ready['ready'] and ready['target']==reader.env['CAREER_FIXTURE_TARGET']
        adapter_home=tmp_path/'adapters';monkeypatch.setattr(Path,'home',lambda:adapter_home)
        clis=adapter_home/'.opencli/clis';source=clis/'tour-discovery';source.mkdir(parents=True)
        write_json(source/'career.json',dict(version=1,site='tour-discovery',platform=dict(version=1,commands={
            'detail':dict(name='job',help='Read the observed fixture posting',browser=True,access='read',domain='platform.example.invalid')})))
        (source/'job.js').write_text("import {cli} from '@jackwener/opencli/registry';\n"
            "cli({site:'tour-discovery',name:'job',browser:true,access:'read',domain:'platform.example.invalid',"
            "description:'Read the observed posting',args:[{name:'url',positional:true,required:true}],func:async(page,args)=>{"
            "await page.goto(args.url);return [await page.evaluate(()=>({title:document.querySelector('#role').textContent,"
            "company:document.querySelector('#company').textContent,description:document.querySelector('#description').textContent,"
            "url:location.href,external_url:document.querySelector('#apply').href}))];}});\n")
        employer=clis/COMPANY['adapter'];employer.mkdir()
        source_reader=Path(__file__).parent/'fixtures/native-reader.js'
        shutil.copyfile(source_reader,employer/'reader.js')
        write_json(employer/'career.json',dict(version=1,site=COMPANY['adapter'],
            platform=dict(version=1,commands={},reader=dict(path='reader.js',sha256=hashlib.sha256(source_reader.read_bytes()).hexdigest())),
            companies={COMPANY['adapter_company']:dict(version=1,commands={})}))
        def source_runner(argv,**kwargs):
            assert argv[0]=='node' and argv[2:6]==['run','jobs','--site','tour-discovery']
            assert argv[-3:]==['tour-discovery','job',SOURCE]
            command=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
            result=subprocess.run(['node',str(command),browser_dependencies['opencli'],str(clis),
                'tour-discovery','job',json.dumps({'url':SOURCE})],env=reader.env,text=True,capture_output=True,timeout=30)
            assert result.returncode==0,result.stderr
            return json.dumps(json.loads(result.stdout)['result'])
        source_api=SiteAdapters(clis,runner=source_runner)
        monkeypatch.setattr(intake,'_adapters',lambda:source_api)
        monkeypatch.setattr(intake,'check_link',lambda url:dict(url=url,status=200))
        active=Tour(root,reader,log,Agents(),Text(),cv,proof)
        yield active
    finally:
        if process.poll() is None:
            process.stdin.close()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=5)
        (proof/'interceptor.stdout').write_text(process.stdout.read())
        (proof/'interceptor.stderr').write_text(process.stderr.read())
        write_json(proof/'process.json',dict(pid=process.pid,returncode=process.returncode))
        shutil.copytree(root,proof/'career',dirs_exist_ok=True,symlinks=True)
        if 'clis' in locals():shutil.copytree(clis,proof/'clis',dirs_exist_ok=True,symlinks=True)
        shutil.copyfile(configuration,proof/'intercept.json');shutil.copyfile(log,proof/'native-requests.json')
        if 'active' in locals() and active.transport is not None:write_json(proof/'actor-calls.json',active.transport.calls)
        process.stdout.close();process.stderr.close()


@pytest.fixture
def api(tour,monkeypatch):
    store=serve.Store(tour.root/'data/postings');store.workflow=tour.workflow
    monkeypatch.setattr(serve.Handler,'store',store,raising=False)
    monkeypatch.setattr(serve.Handler,'token','synthetic-tour-token',raising=False)
    monkeypatch.setattr(serve.Handler,'files_root',tour.root,raising=False)
    monkeypatch.setattr(serve.Handler,'action_dispatcher',staticmethod(lambda *a,**k:{'ok':True,'state':'queued'}))
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    responses=[]
    def request(method,path,body=None):
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=30)
        connection.request(method,'/api'+path,json.dumps(body) if body is not None else None,
                           {'Authorization':'Bearer synthetic-tour-token','Content-Type':'application/json'})
        response=connection.getresponse();payload=json.loads(response.read());connection.close()
        responses.append(dict(method=method,path=path,status=response.status,payload=payload))
        write_json(tour.proof/'api.json',responses)
        assert response.status in (200,202),(response.status,payload)
        return payload
    yield request
    server.shutdown();server.server_close();thread.join()


def configure_tour(tour,api):
    view=api('GET','/onboarding')
    while view['next_step']!='tour_result':
        step=view['next_step'];answer=values(step)
        if step=='intake_resume':answer=dict(resume=str(tour.cv),update_resume=False,convert_latex=False,all_upfront=False)
        elif step=='cv_curation':answer=dict(strategy='as-is',instructions='')
        elif step=='profile':answer=dict(facts={'contact':{'email':'person@example.org'}})
        elif step=='targets':answer=dict(targets={'companies':[COMPANY]})
        elif step=='tour_job':
            answer=dict(job=SOURCE,roles=role_choices())
        view=api('POST','/onboarding/answer',dict(step_id=step,values=answer,revision=view['revision']))
    proposed=api('GET','/onboarding/proposal?revision='+str(view['revision']))
    api('POST','/onboarding/configure',dict(revision=view['revision'],digest=proposed['digest']))
    assert not list((tour.root/'data/postings').glob('*.json'))
    workflow=tour.workflow()
    for key,value in [('account','synthetic'),('live_browser_writes','Enabled'),('notifications','Disabled')]:
        workflow.dispatch('save',target={'setting':key},value=value)
    api('POST','/intake/channels',dict(channel='forwarded',enabled=True))
    return view['tour']['job']


def associated(tour,api):
    selected_url=configure_tour(tour,api);assert selected_url==SOURCE
    event=api('POST','/intake',dict(url=selected_url,channel='forwarded'))
    pid=event['posting_id'];rec=tour.workflow().record(pid)
    assert rec['company']=='Unknown company' and rec['untrusted']
    shown=api('POST','/intake/detail',dict(pid=pid,adapter='tour-discovery',arguments=[rec['url']]))
    assert shown['observed']['company']=='Platform employer label'
    result=api('POST','/intake/associate',dict(pid=pid,detail_id=shown['id'],seen=shown['seen'],
        company_key=COMPANY['id'],site=COMPANY['login'],application_url_field='external_url'))
    assert result['record']['adapter']==COMPANY['adapter'] and result['record']['source_evidence']['adapter']=='tour-discovery'
    assert result['record']['company']==COMPANY['name']!=shown['observed']['company']
    assert result['record']['untrusted'] and not list((tour.root/'.private/current-requests').glob('*.json'))
    return pid


def execute(tour,monkeypatch,capsys):
    original=work_requests.execute
    before=read_json(tour.root/'settings.json')['roles']
    transport=company_cli(tour.root,monkeypatch,workflow_factory=tour.workflow)
    tour.transport=transport
    assert read_json(tour.root/'settings.json')['roles']==before
    monkeypatch.setattr(work_requests,'execute',lambda root,request_id:original(root,request_id,
        workflow_factory=tour.workflow,agent_runner=transport))
    def run(request_id):
        assert career.main(['--home',str(tour.root),'work-request',request_id])==0
        result=json.loads(capsys.readouterr().out)
        write_json(tour.proof/('work-request-'+request_id+'.json'),result)
        return result
    return run,transport


def filled(tour,api,run,pid):
    action=api('POST','/today/apply',dict(ids=[pid],by='phone'))
    assert action['state']=='queued' and not tour.posts()
    result=run(action['request_id'])
    assert result['state']=='completed' and result['applications'][0]['state']=='filled',result
    workflow=tour.workflow();fill=workflow.fill(pid)
    assert fill['complete'] and fill['rows'][0]['value']=='person@example.org' and fill['rows'][0]['verified']
    assert tour.native.command('eval','[document.querySelector("#email").value,window.tourInputs]')==['person@example.org',1]
    assert not tour.posts() and all(row['state']=='closed' for row in company_reservations(tour.root))
    return workflow


def test_fresh_url_public_intake_company_worker_fill_then_fresh_person_native_final(tour,api,monkeypatch,capsys):
    pid=associated(tour,api);run,transport=execute(tour,monkeypatch,capsys)
    workflow=filled(tour,api,run,pid)
    preview=api('GET','/postings/'+pid+'/preview')
    final=api('POST','/postings/'+pid+'/approve-submit',dict(fill_digest=preview['fill_digest'],by='phone'))
    assert not tour.posts()
    result=run(final['request_id'])
    assert result['state']=='completed' and result['applications'][0]['state']=='submitted',result
    assert tour.workflow().record(pid)['status']=='applied'
    assert len(tour.posts())==1 and tour.posts()[0]['url']==CONFIRMATION
    assert 'email=person%40example.org' in tour.posts()[0]['postData']
    assert len(transport.calls)==2 and transport.calls[0]['session']==transport.calls[1]['session']
    assert '--start' not in transport.calls[1]['argv']
    assert CurrentRequests(tour.root).read(final['request_id'])['applications'][pid]['state']=='completed'


def test_fresh_person_final_refuses_native_url_drift_without_submit(tour,api,monkeypatch,capsys):
    pid=associated(tour,api);run,transport=execute(tour,monkeypatch,capsys)
    filled(tour,api,run,pid)
    preview=api('GET','/postings/'+pid+'/preview')
    final=api('POST','/postings/'+pid+'/approve-submit',dict(fill_digest=preview['fill_digest'],by='phone'))
    # Actual owned DOM mutation after the fresh final request; no posting rewrite.
    tour.native.command('eval',"history.pushState({},'', '/changed');location.href")
    result=run(final['request_id'])
    assert result['state']=='held',result
    assert result['applications'][0]['error']['code']=='WRONG_APPLICATION',result
    assert not tour.posts() and tour.native.command('eval','window.tourInputs')==1
    assert tour.workflow().record(pid)['status']!='applied'
    assert len(transport.calls)==2 and transport.calls[0]['session']==transport.calls[1]['session']
