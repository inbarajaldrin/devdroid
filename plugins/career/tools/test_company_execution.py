"""Actual request queue, full-agent transport, public tool and durable admission."""
import environment
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time

from company_work import CompanyWork
from current_requests import CurrentRequests
from integrations import Agents
from runtime import read_json, write_json
from worker_queue import WorkerQueue, _Admission, company_reservations
from test_work_requests import search, picked, issue, execute
from test_workflow import seed
import work_requests


def wait_for(predicate):
    until=time.monotonic()+5
    checked=Event()
    while time.monotonic()<until:
        value=predicate()
        if value:return value
        checked.wait(.01)
    raise AssertionError('The fixture event did not occur.')


def test_acknowledgement_holds_queue_and_site_until_actual_agent_tool_finishes(search):
    workflow=picked(search)
    request=issue(workflow,'fill')
    cli=search[2].agent_runner;cli.mode='ack-only'
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(execute,search,request)
        call=wait_for(lambda:cli.calls and cli.calls[0])
        scope=call['scope']
        assert not pending.done() and not workflow.browser.opened
        assert _Admission(workflow.root,3,1).acquire(scope['site'],'another company') is None
        broker=CompanyWork(workflow.root,workflow_factory=search[2])
        actual=broker.engine(scope['dispatch_id'])
        assert actual['state']=='filled' and not pending.done()
        assert CurrentRequests(workflow.root).read(request)['applications']['job-one']['state']=='pending'
        broker.finish(scope['dispatch_id'],{'attempt_nonce':'initial'})
        completed=pending.result(timeout=5)
    assert completed['state']=='completed' and len(cli.calls)==1
    assert company_reservations(workflow.root)[0]['state']=='closed'
    assert not workflow.browser.clicks


def test_lost_ask_ack_keeps_capacity_without_filling_or_replaying(search):
    workflow=picked(search);cli=search[2].agent_runner;cli.mode='lost-ack'
    request=issue(workflow,'fill')
    result=execute(search,request)
    assert result['state']=='uncertain' and not workflow.browser.opened
    scope=cli.calls[0]['scope']
    assert _Admission(workflow.root,3,1).acquire(scope['site'],'another company') is None
    assert execute(search,request)==result and len(cli.calls)==1
    assert company_reservations(workflow.root)[0]['state']=='active'


def test_same_company_roles_reuse_one_agent_sequentially_on_real_request(search):
    workflow=picked(search);seed(workflow,'job-two');picked(search,'job-two')
    request=issue(workflow,'fill',('job-one','job-two'))
    result=execute(search,request)
    cli=search[2].agent_runner
    assert result['state']=='completed' and [row['state'] for row in result['applications']]==['filled','filled']
    assert len(cli.calls)==2 and cli.calls[0]['session']==cli.calls[1]['session']
    assert '--start' in cli.calls[0]['argv'] and '--start' not in cli.calls[1]['argv']
    assert all(row['state']=='closed' for row in company_reservations(workflow.root))


def test_restart_reconciles_reserved_dispatch_without_second_ask_or_engine_call(search):
    workflow=picked(search);request=issue(workflow,'fill');cli=search[2].agent_runner;cli.mode='ack-only'
    directory=workflow.root/'.private/work-requests'/request
    write_json(directory/'receipt.json',dict(version=1,request_id=request,intent='fill',state='running'))
    broker=CompanyWork(workflow.root,workflow_factory=search[2],
        agents=Agents(read_json(workflow.root/'settings.json'),root=workflow.root,message_runner=cli))
    row=broker.owned(request,'job-one','fill')
    queue=WorkerQueue(workflow.root,action_callback=lambda context,application,**kw:
        broker.workers.dispatch(application,current_request_id=kw['current_request_id'],action=kw['action']))
    result=queue.run([row],action='fill',current_request_id=request)
    did=result['applications'][0]['result']['scope']['dispatch_id']
    # Emulate death between durable reservation and the parent's app projection.
    (directory/'applications/job-one.json').unlink()
    current=work_requests.execute(workflow.root,request,agent_runner=cli)
    assert current['state']=='running' and 'finished_at' not in current
    assert len(cli.calls)==1 and not workflow.browser.opened
    assert _Admission(workflow.root,3,1).acquire(row['site'],'another company') is None
    broker.engine(did);broker.finish(did,{'attempt_nonce':'initial'})
    final=work_requests.execute(workflow.root,request,agent_runner=cli)
    assert final['state']=='completed' and len(cli.calls)==1
    assert len(workflow.browser.opened)==1 and not workflow.browser.clicks


def test_lost_ask_ack_after_actual_engine_work_can_finish_and_reconcile_without_replay(search):
    workflow=picked(search);request=issue(workflow,'fill');cli=search[2].agent_runner;cli.mode='work-lost-ack'
    initial=execute(search,request)
    assert initial['state']=='uncertain' and workflow.fill('job-one')['complete']
    before=list(workflow.browser.writes)
    did=cli.calls[0]['scope']['dispatch_id']
    broker=CompanyWork(workflow.root,workflow_factory=search[2])
    assert broker.workers.receipt(did)['state']=='uncertain'
    final=broker.finish(did,{'attempt_nonce':'initial'})
    assert final['verified'] and final['state']=='completed'
    completed=execute(search,request)
    assert completed['state']=='completed' and completed['applications'][0]['state']=='filled'
    assert execute(search,request)==completed and len(cli.calls)==1
    assert workflow.browser.writes==before and not workflow.browser.clicks
    assert company_reservations(workflow.root)[0]['state']=='closed'
