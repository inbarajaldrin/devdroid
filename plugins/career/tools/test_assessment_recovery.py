"""Pure native terminal reconciliation with actual broker/component/store paths.

Typed EngineEvidence and emulated final process receipts prove local contracts,
not DOM execution. No Chrome, service IO, provider calls or public admin issuer.
"""
import environment
from copy import deepcopy
import hashlib
import os
from pathlib import Path

import pytest

from assessment_native import NativeAssessments
from company_work import CompanyWork, run
from integrations import OpenCLIBrowser
from native_final import resolve_final
from runtime import Refused, locked, read_json, write_json
from test_assessment_ownership import history, refresh, engine
from test_assessment_mutation import boundary
from test_assessment_work import source_definition
from test_followups import app, source, message
from worker_queue import WorkerQueue, close_company, company_reservations
from work_request_store import route_native_request
from workflow import digest
from site_adapters import SiteAdapters, OPENCLI_VERSION


def install_reader(h, body='async(hashFiles,catalog,core)=>core'):
    site=Path.home()/'.opencli/clis'/h.record['binding']['adapter_site']
    site.mkdir(parents=True,exist_ok=True)
    (site/'reader.js').write_text(body)
    write_json(site/'career.json',dict(version=1,opencli=OPENCLI_VERSION,site=h.record['binding']['adapter_site'],
        platform=dict(version=1,commands={},reader=dict(path='reader.js',sha256=hashlib.sha256(body.encode()).hexdigest())),companies={}))
    assert SiteAdapters().describe(h.record['binding']['adapter_site'])['reader']['source']==body
    return site


@pytest.fixture
def filled(history,monkeypatch):
    h=history
    install_reader(h)
    monkeypatch.delattr(h.owner.owner,'knowledge')
    h.browser.evidence['definition']=h.owner.owner.definition(h.browser.page)[0]
    broker,did=h.admit(monkeypatch)
    actual=engine(h,broker,did)
    scope=broker.workers.receipt(did)['scope']
    return h,broker,scope,actual


def no_native(h,broker,monkeypatch):
    def forbidden(*args,**kwargs):pytest.fail('Recovery must not call native IO, owner construction, engine or Ask.')
    monkeypatch.setattr(broker,'owner',forbidden)
    monkeypatch.setattr(broker,'engine',forbidden)
    monkeypatch.setattr(OpenCLIBrowser,'_command',forbidden)
    monkeypatch.setattr(OpenCLIBrowser,'_proof',forbidden)
    monkeypatch.setattr(h.browser,'read',forbidden)


def parent_recover(broker,scope,*,before=None):
    # Exact person approval/CAS is parent-owned; this fixture models that callback.
    with locked(broker._attempt(scope['dispatch_id'],'initial').parent,blocking=False):
        evidence,result,verified,entry=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
        shown=digest(evidence)
        if before:before()
        def verify(exact,submitted):
            assert exact==scope and submitted==result
            fresh,res,actual,raw=broker.assessment_recovery_evidence(exact,attempt_nonce=submitted['attempt_nonce'])
            if digest(fresh)!=shown:raise Refused('COMPANY_RESULT_STALE','Person-approved evidence changed.')
            return actual
        final=broker.workers.recover_result(scope,result,verify_recovery=verify)
        close_company(broker.root,scope)
        return final


def changed_preferences(h):
    settings=read_json(h.root/'settings.json');settings['daily_target']=9
    write_json(h.root/'settings.json',settings)


def test_fresh_broker_filled_recovery_is_readonly_capture_then_same_journal_releases(filled,monkeypatch):
    h,prior,scope,actual=filled;changed_preferences(h)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    before=read_json(prior._attempt(scope['dispatch_id'],'initial'))
    evidence,result,verified,entry=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert verified['state']=='filled' and verified['recovery_evidence_digest']==digest(evidence)
    assert evidence['source_current_state']=='current' and evidence['latest_request']==scope['current_request_id']
    assert 'values' not in evidence and entry['state']=='pending'
    assert prior.workers.receipt(scope['dispatch_id']).get('verified') is not True
    assert company_reservations(h.root)[0]['state']=='active'
    final=parent_recover(broker,scope)
    assert final['verified'] and final['state']=='completed' and final['work_receipt']==verified
    event=next(e for e in final['events'] if e['event']=='result')
    assert event['recovery']=={'version':1,'kind':'actual-terminal'} and event['scope']==scope
    assert h.followups.status(h.request['id'])['state']=='completed'
    assert company_reservations(h.root)[0]['state']=='closed'
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==before==actual
    assert len(h.cli.calls)==1 and len(h.writes)==1


@pytest.mark.parametrize('change',['labels','history','body','facts','snapshot','private'])
def test_filled_recovery_requires_current_source_local_snapshot_facts_and_lease(filled,monkeypatch,message,change):
    h,prior,scope,actual=filled
    if change in ('labels','history','body'):refresh(h,message,change)
    elif change=='facts':(h.root/'profile.yml').write_text('name: Changed confirmed fact\n')
    elif change=='snapshot':
        path=h.owner.native._path(h.record['id'],'fill');value=read_json(path)
        value['rows'][0]['value']='Changed local snapshot';value['digest']=digest({k:v for k,v in value.items() if k!='digest'})
        write_json(path,value)
    else:
        path=h.browser._path(h.browser.state['handle']);value=read_json(path);value['tab']='other-tab';write_json(path,value)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    with pytest.raises(Refused):parent_recover(broker,scope)
    assert company_reservations(h.root)[0]['state']=='active'
    assert prior.workers.receipt(scope['dispatch_id']).get('verified') is not True
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual


def submitted(filled,monkeypatch):
    h,broker,oldscope,actual=filled
    broker.finish(oldscope['dispatch_id'],{'attempt_nonce':'initial'})
    plan=h.owner.native.preview_submit(h.record['id'])
    final=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='person-final')
    routed=route_native_request(h.root,final['id']);records=[]
    result=WorkerQueue(h.root,action_callback=lambda context,row,**kwargs:records.append(
        broker.dispatch(row,current_request_id=routed,action='submit'))).run(
            [broker.owned(routed,h.record['id'],'submit')],action='submit',current_request_id=routed)
    assert result['ok']
    scope=records[0]['scope'];browser=h.browser
    def preflight(name,approved,context=None):
        capability=resolve_final(browser,context,dry_run=True)
        capability.validate_context();capability.validate_approved(approved)
        capability.pre_execute(approved[2]);capability.before_dispatch(context['browser'])
        return {'career_preflight':True}
    def guard(name,approved,context=None):
        capability=resolve_final(browser,context,dry_run=False)
        capability.validate_context();capability.validate_approved(approved)
        capability.pre_execute(approved[2]);capability.before_dispatch(context['browser'])
        # Emulate the external guard receipt and typed confirmation page, not DOM.
        receipt={'career_submit':True,'click_method':'guarded-dom','nonce':'a'*64}
        browser.steps=[deepcopy(browser.page)]
        browser.evidence.update(final_request_id=final['id'],final_receipt=receipt)
        browser.page.update(fields=[],confirmation='Assessment received')
        return receipt
    monkeypatch.setattr(browser,'preflight_submit',preflight)
    monkeypatch.setattr(browser,'submit',guard)
    terminal=broker.engine(scope['dispatch_id'])
    assert terminal['state']=='submitted',terminal
    assert h.followups.status(final['id'])['state']=='completed'
    return h,broker,scope,terminal,final


@pytest.mark.parametrize('change',['labels','history','body'])
def test_confirmed_submitted_receipt_reconciles_historically_without_current_browser_io(filled,monkeypatch,message,change):
    h,prior,scope,actual,final=submitted(filled,monkeypatch)
    refresh(h,message,change);changed_preferences(h)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    evidence,res,verified,entry=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert evidence['source_current_state']=='stale' and verified['state']=='submitted'
    raw=deepcopy(h.followups.status(final['id']))
    closed=parent_recover(broker,scope)
    assert closed['state']=='completed' and closed['work_receipt']['native_receipt']==raw['receipt']
    assert h.followups.status(final['id'])==raw
    assert all(row['state']=='closed' for row in company_reservations(h.root))
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual
    assert len(h.cli.calls)==2 and len(h.writes)==1


@pytest.mark.parametrize('change',['receipt','intent','execution','unconsumed','observation','snapshot'])
def test_submitted_recovery_requires_crosslinked_actual_consumed_confirmation_receipts(filled,monkeypatch,change):
    h,prior,scope,actual,final=submitted(filled,monkeypatch)
    if change=='observation':
        path=h.owner.owner.path();value=read_json(path);value['final_request_id']='f'*32
    elif change=='snapshot':
        path=h.owner.native._path(h.record['id'],'fill');value=read_json(path);value['digest']='f'*64
    else:
        path=h.followups._request_path(final['id']);value=read_json(path)
        if change=='receipt':value['receipt']={'career_submit':True}
        elif change=='intent':value['intent']={'request_id':'f'*32,'attempted_at':'actual'}
        elif change=='execution':value['execution']={}
        else:value.pop('execution_started_at')
    write_json(path,value)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    with pytest.raises(Refused):parent_recover(broker,scope)
    assert company_reservations(h.root)[-1]['state']=='active' or any(r['state']=='active' for r in company_reservations(h.root))
    assert prior.workers.receipt(scope['dispatch_id']).get('verified') is not True


def test_exact_unconsumed_held_without_browser_lease_can_reconcile(history,monkeypatch):
    h=history;prior,did=h.admit(monkeypatch)
    def refused(*args,**kwargs):raise Refused('BROWSER_CONTEXT','Before any mutation.')
    monkeypatch.setattr(h.browser,'authorize_write',refused)
    actual=prior.engine(did,assessment_answers={'version':1,'step_id':'reasoning','values':{h.field['name']:'An updated reasoning answer.'}})
    assert actual['state']=='held' and not h.writes
    h.browser._path(h.browser.state['handle']).unlink()
    scope=prior.workers.receipt(did)['scope'];broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    final=parent_recover(broker,scope)
    assert final['state']=='held' and final['verified']
    assert h.followups.status(h.request['id'])['state']=='held' and company_reservations(h.root)[0]['state']=='closed'


@pytest.mark.parametrize('change',['running','uncertain','model','cancelled','latest','scope','mutation','absent','prior-unknown','prior-stamp','prior-link','prior-fifo'])
def test_unknown_or_mismatched_actual_attempt_never_releases(filled,monkeypatch,change):
    h,prior,scope,actual=filled;path=prior._attempt(scope['dispatch_id'],'initial');value=read_json(path)
    if change=='absent':path.unlink()
    elif change=='latest':write_json(prior._path(scope['dispatch_id'],'latest.json'),{'nonce':'different'})
    elif change=='mutation':
        obs=read_json(h.owner.owner.path());obs['io']['state']='running';write_json(h.owner.owner.path(),obs)
    elif change.startswith('prior-'):
        older=deepcopy(value);older['nonce']='other-intentional-attempt'
        other=prior._attempt(scope['dispatch_id'],'other-intentional-attempt')
        if change=='prior-link':
            foreign=h.root/'unowned-copy.json';write_json(foreign,older);other.symlink_to(foreign)
        elif change=='prior-fifo':os.mkfifo(other)
        else:
            if change=='prior-unknown':older['state']='unknown'
            else:older['nonce']='different-from-filename'
            write_json(other,older)
    else:
        if change=='scope':value['scope']['company_revision']='foreign'
        else:value['state']=change
        write_json(path,value)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    with pytest.raises(Refused):parent_recover(broker,scope)
    assert company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('failure',['digest','work','publisher'])
def test_recovery_projection_failure_retains_pointer_reservation_and_cannot_retry(filled,monkeypatch,failure):
    h,prior,scope,actual=filled;broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    evidence,result,verified,entry=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    calls=[]
    if failure=='publisher':
        def bad(event):
            if event['event']=='result':calls.append(event);raise OSError('Unavailable publication.')
        broker.publisher=bad
    else:
        original=broker.assessment_recovery_evidence
        def changed(*args,**kwargs):
            result=original(*args,**kwargs);calls.append(result)
            if failure=='digest':result[2]['recovery_evidence_digest']='f'*64
            else:result[2]['agent_notes']=['Changed after parent verification']
            return result
        monkeypatch.setattr(broker,'assessment_recovery_evidence',changed)
    def verify(exact,submitted):return deepcopy(verified)
    with pytest.raises(Refused) as error:broker.workers.recover_result(scope,result,verify_recovery=verify)
    assert error.value.code=='COMPANY_JOURNAL_CALLBACK'
    record=broker.workers.receipt(scope['dispatch_id'])
    assert record['verified'] and record['error']['code']=='COMPANY_JOURNAL_CALLBACK'
    assert company_reservations(h.root)[0]['state']=='active'
    for repeat in (broker,CompanyWork(h.root)):
        with pytest.raises(Refused) as error:repeat.workers.recover_result(scope,result,verify_recovery=verify)
        assert error.value.code=='COMPANY_JOURNAL_CALLBACK'
    assert len(calls)==1 and read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual


def test_person_capture_changed_after_preview_is_not_accepted(filled,monkeypatch):
    h,prior,scope,actual=filled;broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    def changed():changed_preferences(h)
    with pytest.raises(Refused) as error:parent_recover(broker,scope,before=changed)
    assert error.value.code=='COMPANY_RESULT_STALE'
    assert prior.workers.receipt(scope['dispatch_id']).get('verified') is not True
    assert company_reservations(h.root)[0]['state']=='active'


def test_no_agent_recovery_operation_or_input_marker(filled,monkeypatch):
    h,prior,scope,actual=filled
    for operation in ('recover','recovery','assessment-recovery'):
        with pytest.raises(Refused) as error:run(h.root,scope['dispatch_id'],operation=operation)
        assert error.value.code=='COMPANY_TOOL'
    with pytest.raises(Refused):prior.finish(scope['dispatch_id'],{'attempt_nonce':'initial','recovery':True})
    assert prior.workers.receipt(scope['dispatch_id']).get('verified') is not True
    assert company_reservations(h.root)[0]['state']=='active'


def test_ordinary_result_event_shape_and_native_validation_stay_unchanged(filled):
    h,broker,scope,actual=filled
    final=broker.finish(scope['dispatch_id'],{'attempt_nonce':'initial'})
    event=next(e for e in final['events'] if e['event']=='result')
    assert 'recovery' not in event and 'recovery_evidence_digest' not in event['work_receipt']
    assert event['work_receipt']['native_receipt']==actual['work_receipt']['native_receipt']
    assert h.followups.status(h.request['id'])['state']=='completed'


def test_internal_marker_alone_is_not_recovery_authority(filled,monkeypatch):
    h,prior,scope,actual=filled;broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    forged=dict(actual['work_receipt'],company_scope=scope,recovery_evidence_digest='f'*64)
    event=dict(event='result',scope=scope,result={'attempt_nonce':'initial'},work_receipt=forged,
               recovery={'version':1,'kind':'actual-terminal'})
    with pytest.raises(Refused) as error:broker.journal(event)
    assert error.value.code=='COMPANY_RESULT_STALE'
    assert h.followups.status(h.request['id'])['state']=='pending'
    assert prior.workers.receipt(scope['dispatch_id']).get('verified') is not True
    projection=read_json(broker.requests.execution_directory(scope['current_request_id'])/'applications'/(scope['application_id']+'.json'))
    assert projection['state']=='queued' and company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('field',['current_request_id','application_id','selection'])
def test_recovery_capture_requires_exact_reserved_scope(filled,monkeypatch,field):
    h,prior,scope,actual=filled;broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    wrong=deepcopy(scope);wrong[field]='different'
    with pytest.raises(Refused):broker.assessment_recovery_evidence(wrong,attempt_nonce='initial')
    assert company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('changed',['active','epoch'])
def test_sidecar_still_checks_exact_active_actor_epoch_before_recovery_verifier(filled,monkeypatch,changed):
    h,prior,scope,actual=filled;broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    path=broker.workers._file('companies',scope['company_key']);owner=read_json(path)
    if changed=='active':owner['active']='different-dispatch'
    else:owner['epoch']='00000000-0000-4000-8000-000000000001'
    write_json(path,owner)
    def forbidden(*args):pytest.fail('Invalid active epoch reached trusted recovery verifier.')
    with pytest.raises(Refused):broker.workers.recover_result(scope,{'attempt_nonce':'initial'},verify_recovery=forbidden)
    assert read_json(path)==owner and company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('target',['attempt','observation','current-source'])
def test_malformed_local_data_refuses_typed_without_echoing_or_closing(filled,monkeypatch,target):
    h,prior,scope,actual=filled
    if target=='attempt':path=prior._attempt(scope['dispatch_id'],'initial')
    elif target=='observation':path=h.owner.owner.path()
    else:
        source=h.followups.read_assessment_record(h.record['id'])['source']
        path=h.followups._path('observations',digest([source['account'],source['message_id']])+'.json')
    path.write_text('private-terminal-sentinel not JSON')
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    with pytest.raises(Refused) as error:broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert error.value.code=='COMPANY_RESULT_UNVERIFIED' and 'private-terminal-sentinel' not in str(error.value)
    assert company_reservations(h.root)[0]['state']=='active'


def test_submitted_capture_cas_detects_a_second_stale_source_refresh(filled,monkeypatch,message):
    h,prior,scope,actual,final=submitted(filled,monkeypatch)
    refresh(h,message,'labels')
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    evidence,_,_,_=broker.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert evidence['source_current_state']=='stale'
    with pytest.raises(Refused) as error:parent_recover(broker,scope,before=lambda:refresh(h,message,'history'))
    assert error.value.code=='COMPANY_RESULT_STALE'
    assert any(row['state']=='active' for row in company_reservations(h.root))
    assert h.followups.status(final['id'])['state']=='completed'
