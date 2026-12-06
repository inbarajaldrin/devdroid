"""Pure last-boundary current permission, distinct from historical membership/ACK."""
import environment
import subprocess

import pytest

from company_work import CompanyWork
from company_workers import CompanyWorkers
from integrations import Agents
from runtime import Refused, write_json
from test_assessment_ownership import history, refresh
from test_assessment_mutation import boundary
from test_assessment_work import source_definition
from test_followups import app, source, message
from test_company_workers import CLI, Harness, configured
from worker_queue import WorkerQueue, company_reservations


def dispatch_boundary(h, monkeypatch, publication, *, provider='codex'):
    settings=configured(provider);write_json(h.root/'settings.json',settings)
    ask=h.root/'fixture-ask.py';ask.write_text('# External stock-shaped Ask boundary only.\n')
    monkeypatch.setenv('ASK_SCRIPT',str(ask))
    cli=CLI(provider);events=[]
    def runner(argv,**kwargs):
        assert kwargs==dict(text=True,capture_output=True)
        assert 'dispatch' in events
        return subprocess.CompletedProcess(argv,0,cli(argv),'')
    def journal(event):
        events.append(event['event'])
        if event['event']=='dispatch':publication()
    broker=CompanyWork(h.root,agents=Agents(settings,root=h.root,message_runner=runner),
                       workflow_factory=lambda row:h.owner,journal=journal)
    records=[]
    result=WorkerQueue(h.root,workflow_factory=lambda row:h.owner,action_callback=lambda context,row,**kwargs:
        records.append(broker.dispatch(row,current_request_id=h.routed,action='fill'))).run(
            [broker.owned(h.routed,h.record['id'],'fill')],action='fill',current_request_id=h.routed)
    assert result['ok'],result
    return broker,records[0],cli,events


@pytest.mark.parametrize('provider',['codex','claude'])
@pytest.mark.parametrize('change',['labels','history','body'])
def test_dispatch_publication_refresh_denies_new_ask_at_last_current_check(history,monkeypatch,message,provider,change):
    h=history
    broker,record,cli,events=dispatch_boundary(h,monkeypatch,lambda:refresh(h,message,change),provider=provider)
    assert events.count('dispatch')==1 and 'delivery-failed' in events
    assert not cli.calls and record['error']['code']=='FOLLOWUP_STALE'
    assert broker.owned(h.routed,h.record['id'],'fill')['id']==h.record['id']
    assert company_reservations(h.root)[0]['state']=='active' and not h.writes
    with pytest.raises(Refused) as error:broker.dispatch(broker.owned(h.routed,h.record['id'],'fill'),
        current_request_id=h.routed,action='fill')
    assert error.value.code=='FOLLOWUP_STALE' and not cli.calls


def test_dispatch_publication_person_cancellation_denies_new_ask(history,monkeypatch):
    h=history
    def changed():
        h.followups.cancel(h.request['id'],by='phone')
    broker,record,cli,events=dispatch_boundary(h,monkeypatch,changed)
    assert not cli.calls and record['error']['code']=='CURRENT_REQUEST_REQUIRED'
    assert events.count('dispatch')==1 and company_reservations(h.root)[0]['state']=='active'
    assert h.writes==[]


def test_dispatch_company_gate_refuses_a_new_person_request_during_publication(history,monkeypatch):
    h=history
    def changed():
        plan=h.followups.plan(h.request['plan_id'])
        with pytest.raises(Refused) as error:
            h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='fresh-person-request')
        assert error.value.code=='BUSY'
        # The failed issuance cannot supersede the already admitted person request.
        assert h.owner.native.pending(h.request['id'],h.record['id'],action='fill')['id']==h.request['id']
    broker,record,cli,events=dispatch_boundary(h,monkeypatch,changed)
    assert record['state']=='queued' and len(cli.calls)==1 and events.count('dispatch')==1
    assert company_reservations(h.root)[0]['state']=='active' and h.writes==[]


def test_valid_current_permission_after_publication_dispatches_once(history,monkeypatch):
    h=history
    broker,record,cli,events=dispatch_boundary(h,monkeypatch,lambda:None)
    assert record['state']=='queued' and len(cli.calls)==1 and events.count('dispatch')==1
    assert company_reservations(h.root)[0]['state']=='active' and h.writes==[]


def test_new_work_validator_is_not_result_permission_or_late_ack_validation(tmp_path,monkeypatch):
    h=Harness(tmp_path,monkeypatch)
    validated=[]
    h.workers.validate_live_scope=lambda scope:validated.append(scope)
    first=h.dispatch()
    assert validated==[first['scope']]
    def forbidden(scope):pytest.fail('Actual terminal verification must not require pending new-work permission.')
    h.workers.validate_live_scope=forbidden
    final=h.finish(first)
    assert final['verified'] and final['state']=='completed' and len(h.cli.calls)==1


def test_current_permission_callback_is_optional_trusted_configuration_not_json_boolean(tmp_path,monkeypatch):
    h=Harness(tmp_path,monkeypatch)
    with pytest.raises(Refused) as error:
        CompanyWorkers(tmp_path,validate_scope=h.validate,verify_result=h.verify,journal=h.events.append,
                       validate_live_scope=True)
    assert error.value.code=='COMPANY_CONFIG'
    assert h.workers.validate_live_scope is None
