"""Full company agents call the public engine and finish with actual receipts."""
import environment
from copy import deepcopy
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from company_work import CompanyWork, run
from current_requests import CurrentRequests
from integrations import Agents
from runtime import Refused, read_json, write_json
from test_company_workers import CLI, configured
from test_work_requests import search, picked, prepared, issue
from test_workflow import seed
from worker_queue import WorkerQueue


@pytest.fixture
def company(search, monkeypatch):
    base, _, factory = search
    settings=read_json(base.root/'settings.json')
    settings.setdefault('roles',{}).update(configured()['roles'])
    write_json(base.root/'settings.json',settings)
    ask=base.root/'fixture-ask.py';ask.write_text('# External CLI replaced, never executed.\n')
    monkeypatch.setenv('ASK_SCRIPT',str(ask))
    cli=CLI('codex')
    def runner(argv,**kwargs):
        assert kwargs == dict(text=True,capture_output=True)
        return subprocess.CompletedProcess(argv,0,stdout=cli(argv),stderr='')
    broker=CompanyWork(base.root,agents=Agents(settings,root=base.root,message_runner=runner),workflow_factory=factory)
    return broker, cli


def dispatch(company, workflow, intent='fill'):
    broker,_=company
    request=issue(workflow,intent)
    record=admitted(broker,'job-one',request,intent)
    return request,record['scope']['dispatch_id']


def admitted(broker,pid,request,intent):
    row=broker.owned(request,pid,intent)
    queue=WorkerQueue(broker.root,action_callback=lambda context,application,**kwargs:
        broker.workers.dispatch(application,current_request_id=kwargs['current_request_id'],action=kwargs['action']))
    result=queue.run([row],action=intent,current_request_id=request)
    assert result['applications'][0]['state']=='completed',result
    return result['applications'][0]['result']


def test_acceptance_is_not_completion_and_engine_and_finish_are_distinct(company,search):
    workflow=picked(search);broker,cli=company
    request,did=dispatch(company,workflow)
    assert not workflow.browser.opened
    assert broker.workers.receipt(did)['state']=='queued'
    tool=broker.engine(did)
    assert tool['state']=='filled' and workflow.browser.opened and not workflow.browser.clicks
    assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='pending'
    assert broker.workers.receipt(did)['state']=='queued'
    final=broker.finish(did,dict(attempt_nonce='initial',notes=['Exact company observation']))
    assert final['verified'] and final['state']=='completed'
    actual=read_json(workflow.root/'.private/work-requests'/request/'applications/job-one.json')
    assert actual['state']=='filled' and actual['agent_notes']==['Exact company observation']
    assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='completed'
    assert len(cli.calls)==1


def test_engine_nonce_is_idempotent_and_completion_claim_without_receipt_is_refused(company,search):
    workflow=picked(search);broker,_=company
    _,did=dispatch(company,workflow)
    first=broker.engine(did,attempt_nonce='person-observed first tool')
    before=deepcopy(workflow.browser.opened)
    assert broker.engine(did,attempt_nonce='person-observed first tool')==first
    assert workflow.browser.opened==before
    with pytest.raises(Refused) as error: broker.finish(did,dict(attempt_nonce='invented'))
    assert error.value.code=='COMPANY_RESULT_UNVERIFIED'
    assert not workflow.browser.clicks


def test_agent_can_learn_from_held_engine_without_closing_current_fill_request(company,search):
    workflow=picked(search);broker,_=company
    workflow.browser.blocked=True
    request,did=dispatch(company,workflow)
    first=broker.engine(did)
    assert first['state']=='held'
    assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='pending'
    workflow.browser.blocked=False;workflow.browser.persist()
    second=broker.engine(did,attempt_nonce='explicit retry after person removed blocking surface')
    assert second['state']=='filled'
    final=broker.finish(did,dict(attempt_nonce=second['nonce'],opencli_commands=[['fixture','read']]))
    assert final['verified'] and final['work_receipt']['opencli_commands']==[['fixture','read']]
    assert not workflow.browser.clicks


def test_submit_tool_uses_exact_current_request_and_final_receipt(company,search):
    workflow=prepared(search);broker,_=company
    request,did=dispatch(company,workflow,'submit')
    result=broker.engine(did)
    assert result['state']=='submitted'
    assert workflow.browser.clicks==['Submit application']
    with pytest.raises(Refused) as error:broker.engine(did,attempt_nonce='another submission attempt')
    assert error.value.code=='COMPANY_TOOL_COMPLETED'
    final=broker.finish(did,dict(attempt_nonce='initial'))
    assert final['work_receipt']['state']=='submitted'
    assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='completed'
    assert broker.engine(did)==result
    assert len(workflow.browser.clicks)==1


def test_changed_fill_after_engine_cannot_be_completed_from_agent_prose(company,search):
    workflow=picked(search);broker,_=company
    _,did=dispatch(company,workflow)
    broker.engine(did)
    fill=workflow.fill('job-one');fill['heading']='Changed after engine readback'
    write_json(workflow.adir('job-one')/'form_fill.json',fill)
    with pytest.raises(Refused) as error: broker.finish(did,dict(attempt_nonce='initial',notes=['done']))
    assert error.value.code=='COMPANY_RESULT_STALE'
    assert not broker.workers.receipt(did).get('verified')


def test_interrupted_engine_receipt_never_replays_in_this_or_new_attempt(company,search):
    workflow=picked(search);broker,_=company
    _,did=dispatch(company,workflow)
    def interrupt(*args,**kwargs): raise KeyboardInterrupt()
    workflow.browser.open=interrupt
    with pytest.raises(KeyboardInterrupt): broker.engine(did)
    assert broker.engine(did)['state']=='uncertain'
    with pytest.raises(Refused) as error: broker.engine(did,attempt_nonce='try again')
    assert error.value.code=='COMPANY_TOOL_UNCERTAIN'
    assert not workflow.browser.opened


def test_company_identity_survives_application_layer_and_reuses_real_named_session(company,search):
    workflow=picked(search);broker,cli=company
    _,did=dispatch(company,workflow)
    broker.engine(did);broker.finish(did,dict(attempt_nonce='initial'))
    seed(workflow,'job-two')
    rec=workflow.record('job-two');rec['adapter_application']='job-two-layer';workflow.save(rec)
    second=picked(search,'job-two')
    request=issue(second,'fill',('job-two',))
    next_record=admitted(broker,'job-two',request,'fill')
    assert next_record['scope']['company_key']==broker.workers.receipt(did)['scope']['company_key']
    assert len(cli.calls)==2 and '--start' not in cli.calls[1]['argv']
    assert cli.calls[0]['session']==cli.calls[1]['session']


def test_finish_cannot_select_an_older_successful_attempt(company,search):
    workflow=picked(search);broker,_=company
    _,did=dispatch(company,workflow)
    broker.engine(did)
    broker.engine(did,attempt_nonce='second intentional read and fill')
    with pytest.raises(Refused) as error: broker.finish(did,dict(attempt_nonce='initial'))
    assert error.value.code=='COMPANY_RESULT_UNVERIFIED'


def test_public_run_entrance_reads_the_same_attempt_and_finishes_with_real_workflow(company,search):
    workflow=picked(search);broker,_=company
    _,did=dispatch(company,workflow)
    result=run(workflow.root,did,workflow_factory=search[2])
    assert result['state']=='filled'
    assert run(workflow.root,did,workflow_factory=search[2])==result
    final=run(workflow.root,did,operation='finish',result={'attempt_nonce':'initial'},workflow_factory=search[2])
    assert final['state']=='completed' and final['verified']
    assert not workflow.browser.clicks


def test_actual_cli_uses_the_same_engine_and_exact_result_file(company,search,monkeypatch,capsys):
    import career
    import company_work
    workflow=picked(search);broker,_=company
    _,did=dispatch(company,workflow)
    implementation=company_work.CompanyWork
    monkeypatch.setattr(company_work,'CompanyWork',lambda root,**kwargs: implementation(root,workflow_factory=search[2]))
    prefix=['--home',str(workflow.root),'company-work',did]
    assert career.main(prefix)==0
    output=json.loads(capsys.readouterr().out)
    assert output['state']=='filled'
    result_file=workflow.root/'company-result.json'
    write_json(result_file,dict(attempt_nonce='initial',notes=['Actual public CLI completion']))
    assert career.main([*prefix,'--operation','finish','--result-file',str(result_file)])==0
    final=json.loads(capsys.readouterr().out)
    assert final['verified'] and final['work_receipt']['agent_notes']==['Actual public CLI completion']
    assert not workflow.browser.clicks


@pytest.mark.parametrize('operation,payload',[
    ('observe',{}),('engine',{}),('learning-preview',None),
    ('learning-preview',{'layer':'platform','edit':{},'expected_revision':'x','site':'other'}),
    ('learning-publish',[]),('learning-inspect','plan'),
])
def test_tool_input_shape_refuses_before_constructing_company_broker(tmp_path,monkeypatch,operation,payload):
    import company_work
    monkeypatch.setattr(company_work,'CompanyWork',lambda *args,**kwargs:pytest.fail('Invalid input must not create a broker.'))
    with pytest.raises(Refused) as error:
        run(tmp_path,'dispatch',operation=operation,payload=payload)
    assert error.value.code=='COMPANY_TOOL'


def test_cli_refuses_unreadable_json_and_wrong_result_operation(tmp_path):
    import career
    prefix=['--home',str(tmp_path),'company-work','dispatch','--operation','learning-preview']
    path=tmp_path/'invalid.json';path.write_text('{')
    for option in ('--input-file','--result-file'):
        with pytest.raises(Refused) as error:career.main([*prefix,option,str(path)])
        assert error.value.code=='COMPANY_TOOL'


def test_finish_cannot_release_assignment_while_new_engine_attempt_is_running(company,search,monkeypatch):
    workflow=picked(search);broker,_=company
    _,did=dispatch(company,workflow)
    broker.engine(did)
    entered,release=Event(),Event()
    original=workflow.dispatch
    def pause(action,*args,**kwargs):
        if action=='fill':
            entered.set();assert release.wait(5)
        return original(action,*args,**kwargs)
    monkeypatch.setattr(workflow,'dispatch',pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        attempt=pool.submit(broker.engine,did,attempt_nonce='new intentional attempt')
        assert entered.wait(5)
        try:
            with pytest.raises(Refused) as error:broker.finish(did,dict(attempt_nonce='initial'))
            assert error.value.code=='BUSY'
            assert broker.workers.scope(did)['dispatch_id']==did
        finally:release.set()
        assert attempt.result()['state']=='filled'
    final=broker.finish(did,dict(attempt_nonce='new intentional attempt'))
    assert final['verified'] and final['state']=='completed' and not workflow.browser.clicks
