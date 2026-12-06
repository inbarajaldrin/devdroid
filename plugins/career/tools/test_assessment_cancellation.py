"""Known native fill cancellation reconciles actual history, never new work.

Pure component/process fixtures. The parent owns the exact person plan, attempt
and company gates; these tests exercise the same helper, sidecar and journal.
"""
import environment
from copy import deepcopy
import json
import os

import pytest

from company_work import CompanyWork
from company_admin import CompanyAdmin
from assessment_native import NativeAssessments
from integrations import OpenCLIBrowser
from runtime import Refused, RegularReader, locked, write_json
from test_assessment_recovery import (
    filled, history, boundary, app, source, message, source_definition,
    no_native, parent_recover, refresh, install_reader,
)
from test_assessment_ownership import answers
from test_company_workers import CLI
from test_regular_reader import bounded
from work_request_store import WorkRequestStore
from worker_queue import company_reservations
from workflow import digest
from workspace import company_gate


def preserve(h, broker, scope):
    reader=RegularReader(h.root)
    paths=[broker._attempt(scope['dispatch_id'],'initial'),h.followups._request_path(h.request['id']),
           h.owner.native._path(h.record['id'],'fill'),h.owner.owner.path()]
    return {str(path):reader.bytes(path) for path in paths if reader.is_file(path)}


def forbid_new_io(h, broker, monkeypatch):
    no_native(h,broker,monkeypatch)
    def forbidden(*args,**kwargs):pytest.fail('Cancellation must not construct a browser or inspect current adapter metadata.')
    monkeypatch.setattr(OpenCLIBrowser,'__init__',forbidden)
    from site_adapters import SiteAdapters
    monkeypatch.setattr(SiteAdapters,'describe',forbidden)
    for method in ('snapshot','_facts','_files'):
        monkeypatch.setattr(NativeAssessments,method,forbidden)


def recover(h, broker, scope):
    with company_gate(h.root,scope['company_key']):
        return parent_recover(broker,scope)


@pytest.fixture
def cancelled(filled):
    h,prior,scope,actual=filled
    raw=h.followups.cancel(h.request['id'],by='phone')
    assert raw['state']=='cancelled'
    return h,prior,scope,actual,raw


def test_known_cancelled_fill_has_distinct_closed_receipt_and_unchanged_history(cancelled,monkeypatch):
    h,prior,scope,actual,raw=cancelled
    before=preserve(h,prior,scope)
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    evidence,result,verified,entry=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert evidence['kind']=='native-assessment-cancellation'
    assert evidence['reconciliation_kind']=='person-cancelled-native-fill' and evidence['prior_work_state']=='filled'
    assert evidence['source_current_state']=='current' and evidence['latest_request']==scope['current_request_id']
    assert result=={'attempt_nonce':'initial'} and entry==raw
    assert verified['state']=='cancelled' and verified['id']==scope['application_id']
    assert 'native_receipt' not in verified and 'snapshot' not in verified
    cancellation=verified['cancellation']
    assert cancellation==dict(version=1,kind='person-cancelled-native-fill',request_id=h.request['id'],
        request_digest=digest(raw),prior_attempt_digest=digest(actual),
        prior_work_state='filled',prior_work_digest=digest(actual['work_receipt']))
    assert verified['recovery_evidence_digest']==digest(evidence)
    assert preserve(h,prior,scope)==before
    closed=recover(h,broker,scope)
    assert closed['verified'] and closed['state']=='cancelled' and closed['work_receipt']==verified
    assert next(event for event in closed['events'] if event['event']=='result')['recovery']=={'version':1,'kind':'actual-terminal'}
    assert preserve(h,prior,scope)==before and company_reservations(h.root)[0]['state']=='closed'
    assert len(h.cli.calls)==1 and len(h.writes)==1


@pytest.mark.parametrize('change',['mail','facts','reader','private-lease'])
def test_historical_cancellation_after_current_readiness_drift_never_claims_ready(cancelled,monkeypatch,message,change):
    h,prior,scope,actual,raw=cancelled
    if change=='mail':refresh(h,message,'history')
    elif change=='facts':(h.root/'profile.yml').write_text('name: A newly confirmed fact\n')
    elif change=='reader':install_reader(h,'async(hashFiles,catalog,core)=>({...core})')
    else:h.browser._path(h.browser.state['handle']).unlink()
    before=preserve(h,prior,scope)
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    evidence,_,verified,_=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert evidence['source_current_state']==('stale' if change=='mail' else 'current')
    assert verified['state']=='cancelled'
    assert recover(h,broker,scope)['state']=='cancelled'
    assert preserve(h,prior,scope)==before and len(h.writes)==1 and len(h.cli.calls)==1


def test_known_held_without_mutation_or_lease_can_reconcile_person_cancellation(history,monkeypatch):
    h=history;prior,did=h.admit(monkeypatch)
    def refused(*args,**kwargs):raise Refused('BROWSER_CONTEXT','Before any native mutation.')
    monkeypatch.setattr(h.browser,'authorize_write',refused)
    actual=prior.engine(did,assessment_answers=answers(h));assert actual['state']=='held' and not h.writes
    h.followups.cancel(h.request['id'],by='web')
    scope=prior.workers.receipt(did)['scope'];before=preserve(h,prior,scope)
    h.browser._path(h.browser.state['handle']).unlink()
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    evidence,_,verified,_=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert evidence['prior_work_state']=='held' and verified['cancellation']['prior_work_state']=='held'
    assert recover(h,broker,scope)['state']=='cancelled'
    assert preserve(h,prior,scope)==before and not h.writes and len(h.cli.calls)==1


def test_known_held_after_validated_write_keeps_actual_mutation_history(history,monkeypatch):
    h=history;prior,did=h.admit(monkeypatch)
    def held(*args,**kwargs):raise Refused('FORM_ERRORS','After validated write, before fill snapshot.')
    monkeypatch.setattr(h.owner.native,'record_fill',held)
    actual=prior.engine(did,assessment_answers=answers(h))
    assert actual['state']=='held' and len(h.writes)==1 and h.owner.uncertain is False
    assert RegularReader(h.root).json(h.owner.owner.path())['io']['state']=='verified'
    h.followups.cancel(h.request['id'],by='phone')
    scope=prior.workers.receipt(did)['scope'];before=preserve(h,prior,scope)
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    assert recover(h,broker,scope)['work_receipt']['cancellation']['prior_work_state']=='held'
    assert preserve(h,prior,scope)==before and len(h.writes)==1


@pytest.mark.parametrize('damage',[
    'cancel-origin','cancel-time','claim','intent','execution','consumed','receipt',
    'attempt-state','work-state','work-id','attempt-final','snapshot-stamp','snapshot-crosslink',
    'snapshot-definition','source-stamp','source-body','binding','io-running','io-unknown',
    'observation-final','observation-final-id','observation-identity',
    'prior-unknown','prior-running','prior-submitted','prior-work-missing',
])
def test_cancelled_request_never_masks_tampered_or_unknown_actual_evidence(cancelled,monkeypatch,damage):
    h,prior,scope,actual,raw=cancelled
    reader=RegularReader(h.root)
    if damage in ('cancel-origin','cancel-time','claim','intent','execution','consumed','receipt'):
        path=h.followups._request_path(h.request['id']);value=reader.json(path)
        key={'cancel-origin':'cancelled_by','cancel-time':'finished_at','claim':'claimed_at',
             'intent':'intent','execution':'execution','consumed':'execution_started_at','receipt':'receipt'}[damage]
        value[key]={'cancel-origin':'agent','cancel-time':False}.get(damage,{})
    elif damage.startswith('prior-'):
        path=prior._attempt(scope['dispatch_id'],'older-attempt');value=deepcopy(actual);value['nonce']='older-attempt'
        if damage=='prior-work-missing':value.pop('work_receipt')
        else:
            value['state']=damage.split('-',1)[1]
            value['work_receipt']['state']=value['state']
    elif damage.startswith('attempt-') or damage.startswith('work-'):
        path=prior._attempt(scope['dispatch_id'],'initial');value=reader.json(path)
        if damage=='attempt-state':value['state']='uncertain'
        elif damage=='attempt-final':value['submission_snapshot']={}
        elif damage=='work-state':value['work_receipt']['state']='submitted'
        else:value['work_receipt']['id']='f'*32
    elif damage.startswith('snapshot-'):
        path=h.owner.native._path(h.record['id'],'fill');value=reader.json(path)
        if damage=='snapshot-stamp':value['digest']='f'*64
        elif damage=='snapshot-crosslink':
            value['complete']=False;value['digest']=digest({k:v for k,v in value.items() if k!='digest'})
        else:
            path=h.owner.owner.path();value=reader.json(path);value['definition']['source_version']='f'*64
    elif damage.startswith('source-'):
        path=h.followups._path('assessments',h.record['id']+'.json');value=reader.json(path)
        if damage=='source-stamp':value['source']['source_version']='f'*64
        else:value['source']['message']['id']='foreign-message'
        value['digest']=digest({k:v for k,v in value.items() if k!='digest'})
    elif damage=='binding':
        path=h.owner.native._path(h.record['id'],'binding');value=reader.json(path);value['binding_digest']='f'*64
    else:
        path=h.owner.owner.path();value=reader.json(path)
        if damage.startswith('io-'):value['io']['state']=damage.split('-',1)[1]
        elif damage=='observation-final':value['final_receipt']={}
        elif damage=='observation-final-id':value['final_request_id']='f'*32
        else:value['assessment_id']='f'*32
    write_json(path,value)
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    with pytest.raises(Refused):broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert company_reservations(h.root)[0]['state']=='active'
    assert not broker.workers.receipt(scope['dispatch_id']).get('verified')
    assert len(h.cli.calls)==1 and len(h.writes)==1


@pytest.mark.parametrize('special',['fifo','link','after-stat-fifo'])
def test_cancelled_evidence_uses_existing_regular_descriptor_decoder(cancelled,monkeypatch,special):
    import runtime
    h,prior,scope,actual,raw=cancelled
    target=h.followups._request_path(h.request['id'])
    if special=='fifo':target.unlink();os.mkfifo(target)
    elif special=='link':
        saved=target.with_suffix('.copy');saved.write_bytes(target.read_bytes());target.unlink();target.symlink_to(saved)
    else:
        assert target.is_file();original=os.open
        def swapped(name,flags,*args,**kwargs):
            if name==target.name and kwargs.get('dir_fd') is not None:
                target.unlink();os.mkfifo(target)
            return original(name,flags,*args,**kwargs)
        monkeypatch.setattr(runtime.os,'open',swapped)
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    bounded(lambda:broker.assessment_recovery_evidence(scope,attempt_nonce='initial'))
    assert company_reservations(h.root)[0]['state']=='active'


def test_queued_no_attempt_remains_unsupported_without_manufacturing_engine_history(history,monkeypatch):
    h=history;prior,did=h.admit(monkeypatch);scope=prior.workers.receipt(did)['scope']
    h.followups.cancel(h.request['id'],by='phone')
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    with pytest.raises(Refused):broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert not list(prior._attempt(did,'initial').parent.glob('*.json')) and not h.writes
    assert company_reservations(h.root)[0]['state']=='active' and len(h.cli.calls)==1


def test_current_resource_and_unmatched_request_are_required(cancelled,monkeypatch):
    h,prior,scope,actual,raw=cancelled
    # A new exact resource request is actual personal authority, not edited fixture state.
    plan=h.owner.native.preview_fill(h.record['id'])
    latest=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='new-fill')
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    with pytest.raises(Refused):broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    with pytest.raises(Refused) as error:CompanyAdmin(h.root,broker=broker).recovery_preview(scope['dispatch_id'])
    assert error.value.code=='COMPANY_RECOVERY_ACTIVE'
    assert h.followups.status(latest['id'])['state']=='pending' and company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('failure',['publisher','projection'])
def test_cancelled_projection_failure_never_retries_or_releases_after_restart(cancelled,monkeypatch,failure):
    h,prior,scope,actual,raw=cancelled;calls=[];before=preserve(h,prior,scope)
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    if failure=='publisher':
        def failed(event):
            if event['event']=='result':calls.append(event);raise OSError('Unavailable publication.')
        broker.publisher=failed
    else:
        def failed(*args,**kwargs):calls.append(args);raise OSError('Unavailable local projection.')
        monkeypatch.setattr(WorkRequestStore,'project_recovered',failed)
    for owner in (broker,broker,CompanyWork(h.root)):
        with pytest.raises(Refused) as error:recover(h,owner,scope)
        assert error.value.code=='COMPANY_JOURNAL_CALLBACK'
        with pytest.raises(Refused) as ordinary:owner.finish(scope['dispatch_id'],{'attempt_nonce':'initial'})
        assert ordinary.value.code=='COMPANY_JOURNAL_CALLBACK'
    assert len(calls)==1 and preserve(h,prior,scope)==before
    assert company_reservations(h.root)[0]['state']=='active'
    assert broker.workers.receipt(scope['dispatch_id'])['verified']


def test_existing_person_admin_replay_returns_actual_cancelled_receipt_without_new_callback(cancelled,monkeypatch):
    h,prior,scope,actual,raw=cancelled;before=preserve(h,prior,scope);events=[]
    broker=CompanyWork(h.root,journal=lambda event:events.append(event));forbid_new_io(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker);plan=admin.recovery_preview(scope['dispatch_id'])
    assert plan['state']=='cancelled' and plan['request_state']=='cancelled'
    result=admin.recovery_apply(plan,by='phone')
    assert result['state']=='cancelled'
    assert CompanyAdmin(h.root).recovery_apply(plan,by='phone')==result
    assert len([event for event in events if event['event']=='result'])==1
    assert preserve(h,prior,scope)==before
    attempts=list(prior._attempt(scope['dispatch_id'],'initial').parent.glob('*.json'))
    historical=CompanyWork(h.root)
    assert historical.engine(scope['dispatch_id'],assessment_answers=answers(h))==actual
    with pytest.raises(Refused) as error:historical.engine(scope['dispatch_id'],attempt_nonce='forbidden-after-close',assessment_answers=answers(h))
    assert error.value.code=='COMPANY_SCOPE_INACTIVE'
    assert list(prior._attempt(scope['dispatch_id'],'initial').parent.glob('*.json'))==attempts
    assert len(h.writes)==1 and len(h.cli.calls)==1


def test_actual_cancellation_before_stock_ack_reconciles_same_session_and_private_epoch(history,monkeypatch):
    h=history;install_reader(h);monkeypatch.delattr(h.owner.owner,'knowledge')
    h.browser.evidence['definition']=h.owner.owner.definition(h.browser.page)[0]
    original=CLI.__call__;completed=[]
    def before_ack(cli,argv,**kwargs):
        output=original(cli,argv,**kwargs)
        scope=json.loads(next(line for line in cli.calls[-1]['prompt'].splitlines() if line.startswith('Scope data ')).split(': ',1)[1])
        publisher=CompanyWork(h.root,workflow_factory=lambda row:h.owner)
        actual=publisher.engine(scope['dispatch_id'],assessment_answers=answers(h))
        assert actual['state']=='filled'
        h.followups.cancel(h.request['id'],by='phone')
        # Dispatch already owns the company gate until the CLI returns its ACK.
        completed.append(parent_recover(publisher,scope))
        return output
    monkeypatch.setattr(CLI,'__call__',before_ack)
    broker,did=h.admit(monkeypatch)
    record=broker.workers.receipt(did)
    assert completed[0]['state']==record['state']=='cancelled' and record['verified']
    assert any(event['event']=='transport' and event['transport']['event']=='session-known' for event in record['events'])
    actor=RegularReader(h.root).json(broker.workers._file('companies',record['scope']['company_key']))
    assert actor['epoch']==record['actor_epoch'] and actor['active'] is None
    assert actor['session']==h.cli.calls[0]['session']
    assert company_reservations(h.root)[0]['state']=='closed' and len(h.cli.calls)==1 and len(h.writes)==1


@pytest.mark.parametrize('state',['running','uncertain','null','wrong-binding','bad-id'])
def test_saved_unresolved_mutation_holds_even_when_observation_is_verified(cancelled,monkeypatch,state):
    h,prior,scope,actual,raw=cancelled
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    _,result,verified,_=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert RegularReader(h.root).json(h.owner.owner.path())['io']['state']=='verified'
    path=h.followups._request_path(h.request['id']);value=RegularReader(h.root).json(path)
    if state=='null':value['fill_mutation']=None
    elif state=='wrong-binding':value['fill_mutation']['binding_digest']='f'*64
    elif state=='bad-id':value['fill_mutation']['id']=False
    else:value['fill_mutation']['state']=state
    write_json(path,value)
    before=preserve(h,prior,scope)
    with pytest.raises(Refused):broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    with pytest.raises(Refused):WorkRequestStore(h.root,reader=RegularReader(h.root)).project_recovered(scope,verified,result)
    assert preserve(h,prior,scope)==before and company_reservations(h.root)[0]['state']=='active'
    assert not broker.workers.receipt(scope['dispatch_id']).get('verified')


@pytest.mark.parametrize('drift',['mail','profile','writing','reader'])
def test_actual_person_cancellation_after_historical_drift_does_not_need_current_readiness(filled,monkeypatch,message,drift):
    h,prior,scope,actual=filled
    if drift=='mail':refresh(h,message,'history')
    elif drift=='profile':(h.root/'profile.yml').write_text('name: New confirmed fact\n')
    elif drift=='writing':(h.root/'writing.md').write_text('New confirmed personal writing.\n')
    else:install_reader(h,'async(hashFiles,catalog,core)=>({...core})')
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    h.followups.cancel(h.request['id'],by='phone')
    before=preserve(h,prior,scope)
    result=recover(h,broker,scope)
    assert result['state']=='cancelled' and result['work_receipt']['cancellation']['prior_work_state']=='filled'
    assert preserve(h,prior,scope)==before and len(h.writes)==1 and len(h.cli.calls)==1


@pytest.mark.parametrize('field',['active','epoch'])
def test_person_cancel_never_releases_changed_active_owner_or_private_epoch(cancelled,monkeypatch,field):
    h,prior,scope,actual,raw=cancelled
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    path=broker.workers._file('companies',scope['company_key']);actor=RegularReader(h.root).json(path)
    if field=='active':actor['active']='00000000-0000-4000-8000-000000000001'
    else:actor['epoch']='00000000-0000-4000-8000-000000000001'
    write_json(path,actor);before=preserve(h,prior,scope)
    with pytest.raises(Refused):recover(h,broker,scope)
    assert preserve(h,prior,scope)==before and company_reservations(h.root)[0]['state']=='active'
    assert RegularReader(h.root).json(path)==actor


def test_cancel_capture_binds_all_known_prior_attempt_evidence(cancelled,monkeypatch):
    h,prior,scope,actual,raw=cancelled
    older=deepcopy(actual);older['nonce']='earlier-known'
    path=prior._attempt(scope['dispatch_id'],older['nonce']);write_json(path,older)
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    evidence,_,_,_=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert evidence['prior_attempts']==digest(sorted([older,actual],key=lambda row:digest(row['nonce'])))
    admin=CompanyAdmin(h.root,broker=broker);plan=admin.recovery_preview(scope['dispatch_id'])
    older['finished_at']='changed-saved-terminal-stamp';write_json(path,older)
    with pytest.raises(Refused) as error:admin.recovery_apply(plan,by='phone')
    assert error.value.code=='COMPANY_RESULT_STALE'
    assert company_reservations(h.root)[0]['state']=='active' and len(h.writes)==1


def test_closed_projection_rechecks_actual_cancel_after_journal_tuple_capture(cancelled,monkeypatch):
    h,prior,scope,actual,raw=cancelled
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    original=WorkRequestStore.project_recovered;calls=[]
    def changed(store,exact,work,result):
        calls.append(exact)
        path=h.followups._request_path(h.request['id']);value=RegularReader(h.root).json(path)
        value['fill_mutation']['state']='running';write_json(path,value)
        return original(store,exact,work,result)
    monkeypatch.setattr(WorkRequestStore,'project_recovered',changed)
    before=RegularReader(h.root).bytes(prior._attempt(scope['dispatch_id'],'initial'))
    with pytest.raises(Refused) as error:recover(h,broker,scope)
    assert error.value.code=='COMPANY_JOURNAL_CALLBACK' and len(calls)==1
    assert RegularReader(h.root).bytes(prior._attempt(scope['dispatch_id'],'initial'))==before
    assert company_reservations(h.root)[0]['state']=='active'
    with pytest.raises(Refused):recover(h,CompanyWork(h.root),scope)
    assert len(calls)==1


def test_existing_attempt_gate_holds_cancellation_recovery_without_new_engine_work(cancelled,monkeypatch):
    h,prior,scope,actual,raw=cancelled
    broker=CompanyWork(h.root);forbid_new_io(h,broker,monkeypatch)
    before=preserve(h,prior,scope)
    with locked(prior._attempt(scope['dispatch_id'],'initial').parent,blocking=False):
        with pytest.raises(Refused) as error:CompanyAdmin(h.root,broker=broker).recovery_preview(scope['dispatch_id'])
        assert error.value.code=='BUSY'
    assert preserve(h,prior,scope)==before and company_reservations(h.root)[0]['state']=='active'
    assert len(h.writes)==1 and len(h.cli.calls)==1
