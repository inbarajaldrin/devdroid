"""Personal actor transitions share real company/request/admission boundaries."""
import environment
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import http.client
from http.server import ThreadingHTTPServer
import json
import os
import pty
import subprocess
import sys
from threading import Event,Thread

import pytest

from company_admin import CompanyAdmin
from current_requests import CurrentRequests
from runtime import CODE,Refused,read_json,write_json
import serve
from test_company_work import company,dispatch,admitted
from test_work_requests import search,picked,issue,prepared
from test_workflow import seed
from worker_queue import company_reservations


def idle(company,search):
    workflow=picked(search);broker,transport=company
    request,did=dispatch(company,workflow)
    broker.engine(did);broker.finish(did,{'attempt_nonce':'initial'})
    return workflow,broker,transport,broker.workers.receipt(did)['scope']['company_key']


def change(workflow):
    settings=read_json(workflow.root/'settings.json');settings['daily_target']=7
    write_json(workflow.root/'settings.json',settings)


def test_person_adopts_preferences_then_next_actual_role_reuses_the_company_session(company,search):
    workflow,broker,transport,key=idle(company,search)
    change(workflow)
    admin=CompanyAdmin(workflow.root,broker=broker)
    plan=admin.transition_preview(key,choice='reuse')
    assert plan['changed_paths']==[['daily_target']]
    before=(deepcopy(workflow.browser.writes),deepcopy(workflow.browser.clicks),len(transport.calls))
    result=admin.transition_apply(plan,by='web')
    assert result['from_epoch']==result['to_epoch']
    assert admin.transition_apply(plan,by='web')==result
    confirmation=read_json(broker._path('confirmations',result['authorization']['authorization_id']+'.json'))
    assert confirmation['by']=='web' and confirmation['plan_digest']==plan['digest']
    assert (workflow.browser.writes,workflow.browser.clicks,len(transport.calls))==before
    seed(workflow,'job-two');second=picked(search,'job-two')
    request=issue(second,'fill',('job-two',));admitted(broker,'job-two',request,'fill')
    assert len(transport.calls)==2 and '--start' not in transport.calls[1]['argv']
    assert transport.calls[0]['session']==transport.calls[1]['session']


def test_transition_refuses_an_unsettled_request_without_changing_actor(company,search):
    workflow,broker,transport,key=idle(company,search)
    change(workflow)
    request=issue(workflow,'fill')
    path=broker.workers._file('companies',key);before=path.read_bytes()
    with pytest.raises(Refused) as error:CompanyAdmin(workflow.root,broker=broker).transition_preview(key,choice='reuse')
    assert error.value.code=='COMPANY_TRANSITION_ACTIVE'
    assert path.read_bytes()==before and len(transport.calls)==1
    assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='pending'


def test_actual_result_without_reservation_close_cannot_transition(company,search):
    workflow=picked(search);broker,transport=company
    request,did=dispatch(company,workflow);broker.engine(did)
    scope=broker.workers.receipt(did)['scope']
    broker.workers.record_result(scope,{'attempt_nonce':'initial'})
    assert read_json(broker.workers._file('companies',scope['company_key']))['active'] is None
    assert company_reservations(workflow.root)[0]['state']=='active'
    change(workflow)
    with pytest.raises(Refused) as error:CompanyAdmin(workflow.root,broker=broker).transition_preview(scope['company_key'],choice='reuse')
    assert error.value.code=='COMPANY_TRANSITION_ACTIVE' and len(transport.calls)==1


def test_changed_proposal_refuses_before_recording_person_confirmation(company,search):
    workflow,broker,transport,key=idle(company,search);change(workflow)
    admin=CompanyAdmin(workflow.root,broker=broker)
    plan=admin.transition_preview(key,choice='reuse')
    settings=read_json(workflow.root/'settings.json');settings['daily_target']=8
    write_json(workflow.root/'settings.json',settings)
    with pytest.raises(Refused) as error:admin.transition_apply(plan,by='phone')
    assert error.value.code=='COMPANY_TRANSITION_STALE'
    assert not broker._path('confirmations').exists() and len(transport.calls)==1


def test_transition_gate_blocks_new_same_company_requests_and_dispatch_during_confirmation(company,search,monkeypatch):
    workflow,broker,transport,key=idle(company,search)
    change(workflow);admin=CompanyAdmin(workflow.root,broker=broker)
    plan=admin.transition_preview(key,choice='reuse')
    entered,release=Event(),Event();confirm=admin._confirmation
    def paused(*args):
        entered.set();assert release.wait(5)
        return confirm(*args)
    monkeypatch.setattr(admin,'_confirmation',paused)
    latest=(workflow.root/'.private/current-requests/latest.json').read_bytes()
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(admin.transition_apply,plan,by='phone')
        assert entered.wait(5)
        try:
            with pytest.raises(Refused) as error:issue(workflow,'fill')
            assert error.value.code=='BUSY'
            original=broker.workers.receipt(next(iter(company_reservations(workflow.root)))['scope']['dispatch_id'])['scope']
            row=broker.owned(original['current_request_id'],'job-one','fill')
            with pytest.raises(Refused) as error:broker.dispatch(row,current_request_id=original['current_request_id'],action='fill')
            assert error.value.code=='BUSY'
            assert (workflow.root/'.private/current-requests/latest.json').read_bytes()==latest
            seed(workflow,'other-company')
            rec=workflow.record('other-company');rec['company']='Another explicit company';workflow.save(rec)
            assert issue(workflow,'fill',('other-company',))
            assert len(transport.calls)==1
        finally:release.set()
        assert pending.result(timeout=5)['choice']=='reuse'


@pytest.fixture(params=[serve.Handler,serve.LinkPageHandler])
def actor_api(request,search):
    root=search[0].root
    handler=type('ActorFixtureHandler',(request.param,),dict(token='actor-person-token',files_root=root,
        store=serve.Store(root/'data/postings',root/'data/applications'),log_message=lambda *args:None,deliver=False))
    server=ThreadingHTTPServer(('127.0.0.1',0),handler)
    thread=Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True);thread.start()
    def call(path,body=None,*,authenticated=True,method='POST'):
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
        headers={'Authorization':'Bearer actor-person-token'} if authenticated else {}
        connection.request(method,path,body=json.dumps(body) if body is not None else None,headers=headers)
        response=connection.getresponse();raw=response.read();connection.close()
        return response.status,json.loads(raw) if raw else None
    yield call
    server.shutdown();server.server_close();thread.join(2)


@pytest.mark.parametrize('mount,by',[('/web/api','web'),('/api','phone')])
def test_both_authenticated_personal_mounts_transition_exact_plan_without_agent_launch(company,search,actor_api,mount,by):
    workflow,broker,transport,key=idle(company,search);change(workflow)
    status,plan=actor_api(mount+'/company-agents/transition-preview',{'company_key':key,'choice':'reuse'})
    assert status==200,plan
    status,error=actor_api(mount+'/company-agents/transition',{'plan':plan,'by':'agent'})
    assert status==409 and error['code']=='PERSON_APPROVAL'
    status,result=actor_api(mount+'/company-agents/transition',{'plan':plan})
    assert status==200,result
    proof=read_json(broker._path('confirmations',result['authorization']['authorization_id']+'.json'))
    assert proof['by']==by and proof['plan_digest']==plan['digest']
    assert actor_api(mount+'/company-agents/transition',{'plan':plan})==(200,result)
    assert len(transport.calls)==1 and not workflow.browser.clicks


def test_actor_http_authentication_precedes_parsing_and_get_has_no_apply_entrance(search,actor_api):
    assert actor_api('/web/api/company-agents/transition',{'plan':'bad'},authenticated=False)[0]==401
    assert actor_api('/api/company-agents/transition',method='GET')[0]==404


def test_actual_cli_requires_personal_tty_then_persists_exact_transition(company,search,tmp_path):
    workflow,broker,transport,key=idle(company,search);change(workflow)
    prefix=[sys.executable,str(CODE/'tools/career.py'),'--home',str(workflow.root),'company-agent']
    preview=subprocess.run([*prefix,'transition-preview',key,'--choice','reuse'],capture_output=True,text=True,check=True)
    plan=json.loads(preview.stdout);path=tmp_path/'transition-plan.json';write_json(path,plan)
    argv=[*prefix,'transition','--plan-file',str(path)]
    refused=subprocess.run(argv,input='yes\n',capture_output=True,text=True)
    assert refused.returncode!=0 and 'PERSON_APPROVAL' in refused.stderr
    master,slave=pty.openpty()
    try:
        process=subprocess.Popen(argv,stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        os.write(master,b'yes\n');output,error=process.communicate(timeout=10)
        assert process.returncode==0,error
    finally:os.close(master);os.close(slave)
    result=json.loads(output)
    proof=read_json(broker._path('confirmations',result['authorization']['authorization_id']+'.json'))
    assert proof['by']=='terminal-person' and len(transport.calls)==1


def stale_filled(company,search):
    workflow=picked(search);broker,transport=company
    request,did=dispatch(company,workflow);actual=broker.engine(did)
    change(workflow)
    with pytest.raises(Refused) as error:broker.workers.scope(did)
    assert error.value.code=='COMPANY_PREFERENCES_STALE'
    return workflow,broker,transport,request,did,actual


def test_person_recovers_actual_filled_result_with_fresh_settings_and_no_browser_replay(company,search):
    workflow,broker,transport,request,did,attempt=stale_filled(company,search)
    admin=CompanyAdmin(workflow.root,broker=broker)
    before=(deepcopy(workflow.browser.writes),len(transport.calls))
    original=broker._attempt(did,'initial').read_bytes()
    plan=admin.recovery_preview(did)
    assert plan['state']=='filled' and plan['current_request'] and plan['request_state']=='pending'
    final=admin.recovery_apply(plan,by='phone')
    assert final['verified'] and final['state']=='completed'
    assert company_reservations(workflow.root)[0]['state']=='closed'
    assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='completed'
    assert admin.recovery_apply(plan,by='phone')==final
    assert broker._attempt(did,'initial').read_bytes()==original
    assert (workflow.browser.writes,len(transport.calls))==before and not workflow.browser.clicks


@pytest.mark.parametrize('changed',['source','fill','settings'])
def test_recovery_rechecks_current_material_and_plan_before_completion(company,search,changed):
    workflow,broker,transport,request,did,attempt=stale_filled(company,search)
    admin=CompanyAdmin(workflow.root,broker=broker);plan=admin.recovery_preview(did)
    if changed=='source':
        from pathlib import Path
        Path(workflow.settings['resume']).write_text('New source bytes must invalidate historical filled proof.')
    elif changed=='fill':
        fill=workflow.fill('job-one');fill['heading']='Changed after actual fill'
        write_json(workflow.adir('job-one')/'form_fill.json',fill)
    else:
        settings=read_json(workflow.root/'settings.json');settings['daily_target']=8
        write_json(workflow.root/'settings.json',settings)
    before=(deepcopy(workflow.browser.writes),len(transport.calls))
    with pytest.raises(Refused) as error:admin.recovery_apply(plan,by='web')
    assert error.value.code=='COMPANY_RESULT_STALE'
    assert company_reservations(workflow.root)[0]['state']=='active'
    assert not broker.workers.receipt(did).get('verified')
    assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='pending'
    assert (workflow.browser.writes,len(transport.calls))==before


@pytest.mark.parametrize('cancelled',[True,False])
def test_recovery_records_history_without_reviving_cancelled_or_superseded_requests(company,search,cancelled):
    workflow,broker,transport,request,did,attempt=stale_filled(company,search)
    if cancelled:broker.requests.finish(request,'job-one',state='cancelled',reason='Person stopped this request.')
    else:replacement=issue(workflow,'fill')
    admin=CompanyAdmin(workflow.root,broker=broker);plan=admin.recovery_preview(did)
    final=admin.recovery_apply(plan,by='web')
    assert final['work_receipt']['state']=='filled' and company_reservations(workflow.root)[0]['state']=='closed'
    if cancelled:assert broker.requests.read(request)['applications']['job-one']['state']=='cancelled'
    else:
        assert read_json(broker.requests.directory/'latest.json')['job-one']==replacement
        assert broker.requests.read(replacement)['applications']['job-one']['state']=='pending'
    with pytest.raises(Refused) as error:broker.engine(did,attempt_nonce='old capability cannot restart')
    assert error.value.code=='COMPANY_SCOPE_INACTIVE' and len(transport.calls)==1


def test_cancellation_before_recovery_projection_is_never_replaced_with_completed(company,search,monkeypatch):
    workflow,broker,transport,request,did,attempt=stale_filled(company,search)
    admin=CompanyAdmin(workflow.root,broker=broker);plan=admin.recovery_preview(did)
    finish=broker.requests.finish
    def cancel_before_pending_projection(request_id,pid,**kwargs):
        assert kwargs.get('only_pending') is True
        CurrentRequests(workflow.root).finish(request_id,pid,state='cancelled',reason='Person cancelled before result projection.')
        return finish(request_id,pid,**kwargs)
    # CompanyWork.journal passes its exact existing request store to the shared
    # conditional projection; the cancellation uses the real ledger entrance.
    monkeypatch.setattr(broker.requests,'finish',cancel_before_pending_projection)
    assert admin.recovery_apply(plan,by='web')['work_receipt']['state']=='filled'
    assert broker.requests.read(request)['applications']['job-one']['state']=='cancelled'
    assert company_reservations(workflow.root)[0]['state']=='closed'


def test_recovery_attempt_gate_prevents_new_engine_or_finish_during_person_confirmation(company,search,monkeypatch):
    workflow,broker,transport,request,did,attempt=stale_filled(company,search)
    admin=CompanyAdmin(workflow.root,broker=broker);plan=admin.recovery_preview(did)
    confirm=admin._confirmation;entered,release=Event(),Event()
    def paused(*args):
        entered.set();assert release.wait(5)
        return confirm(*args)
    monkeypatch.setattr(admin,'_confirmation',paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(admin.recovery_apply,plan,by='web')
        assert entered.wait(5)
        try:
            for call in (lambda:broker.engine(did,attempt_nonce='racing new engine'),
                         lambda:broker.finish(did,{'attempt_nonce':'initial'})):
                with pytest.raises(Refused) as error:call()
                assert error.value.code=='BUSY'
            assert not broker._attempt(did,'racing new engine').exists() and len(transport.calls)==1
        finally:release.set()
        assert pending.result(timeout=5)['state']=='completed'


def test_recovery_cannot_resolve_a_running_or_uncertain_engine_by_person_prose(company,search):
    workflow=picked(search);broker,transport=company
    request,did=dispatch(company,workflow)
    def interrupt(*args,**kwargs):raise KeyboardInterrupt()
    workflow.browser.open=interrupt
    with pytest.raises(KeyboardInterrupt):broker.engine(did)
    admin=CompanyAdmin(workflow.root,broker=broker)
    for unused in range(2):
        with pytest.raises(Refused) as error:admin.recovery_preview(did)
        assert error.value.code=='COMPANY_RESULT_UNVERIFIED'
    assert company_reservations(workflow.root)[0]['state']=='active' and len(transport.calls)==1
    assert broker._attempt(did,'initial').exists()


def test_recovery_verifies_exact_confirmed_submission_without_using_current_material(company,search,monkeypatch):
    workflow=prepared(search);broker,transport=company
    request,did=dispatch(company,workflow,'submit')
    original_submit=type(workflow.browser).submit
    def consumed(browser,name,approved=None,context=None):
        CurrentRequests(workflow.root).begin_action(workflow,request,'job-one',browser=context['browser'])
        return original_submit(browser,name,approved=approved,context=context)
    monkeypatch.setattr(type(workflow.browser),'submit',consumed)
    actual=broker.engine(did);assert actual['state']=='submitted',json.dumps(actual['work_receipt'])
    change(workflow)
    from pathlib import Path
    Path(workflow.settings['resume']).write_text('New CV after confirmed submission does not undo that actual historical send.')
    admin=CompanyAdmin(workflow.root,broker=broker);plan=admin.recovery_preview(did)
    final=admin.recovery_apply(plan,by='phone')
    assert final['work_receipt']['state']=='submitted'
    assert len(workflow.browser.clicks)==1 and len(transport.calls)==1
    assert admin.recovery_apply(plan,by='phone')==final


@pytest.mark.parametrize('mount',['/web/api','/api'])
def test_public_http_recovery_uses_actual_receipt_and_person_surface(company,search,actor_api,mount):
    workflow,broker,transport,request,did,attempt=stale_filled(company,search)
    status,plan=actor_api(mount+'/company-agents/recovery-preview',{'dispatch_id':did})
    assert status==200,plan
    assert actor_api(mount+'/company-agents/recover',{'plan':plan,'by':'agent'})[0]==409
    status,final=actor_api(mount+'/company-agents/recover',{'plan':plan})
    assert status==200,final
    assert final['state']=='completed' and final['verified'] and len(transport.calls)==1
    assert actor_api(mount+'/company-agents/recover',{'plan':plan})==(200,final)
    assert company_reservations(workflow.root)[0]['state']=='closed'


def test_recovery_refuses_submitted_status_without_consumed_final_action_proof(company,search):
    workflow=prepared(search);broker,transport=company
    request,did=dispatch(company,workflow,'submit')
    assert broker.engine(did)['state']=='submitted'
    change(workflow)
    with pytest.raises(Refused) as error:CompanyAdmin(workflow.root,broker=broker).recovery_preview(did)
    assert error.value.code=='COMPANY_RESULT_UNVERIFIED'
    assert company_reservations(workflow.root)[0]['state']=='active'
    assert len(workflow.browser.clicks)==1 and len(transport.calls)==1


def test_actual_cli_personally_recovers_same_terminal_receipt(company,search,tmp_path):
    workflow,broker,transport,request,did,attempt=stale_filled(company,search)
    prefix=[sys.executable,str(CODE/'tools/career.py'),'--home',str(workflow.root),'company-agent']
    output=subprocess.run([*prefix,'recovery-preview',did],capture_output=True,text=True,check=True)
    plan=json.loads(output.stdout);path=tmp_path/'recovery-plan.json';write_json(path,plan)
    argv=[*prefix,'recover','--plan-file',str(path)]
    assert subprocess.run(argv,input='yes\n',capture_output=True,text=True).returncode!=0
    master,slave=pty.openpty()
    try:
        process=subprocess.Popen(argv,stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        os.write(master,b'yes\n');output,error=process.communicate(timeout=10)
        assert process.returncode==0,error
    finally:os.close(master);os.close(slave)
    assert json.loads(output)['work_receipt']['state']=='filled'
    assert company_reservations(workflow.root)[0]['state']=='closed' and len(transport.calls)==1
