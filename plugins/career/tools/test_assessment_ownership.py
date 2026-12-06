"""Historical identity is read-only; current-source work stays strict. No Chrome."""
import environment
import base64
from copy import deepcopy
import json
import subprocess

import pytest

from assessment_native import NativeAssessments
from company_work import CompanyWork
from integrations import Agents
from runtime import Refused, read_json, write_json
from test_assessment_mutation import Boundary, boundary
from test_assessment_work import source_definition
from test_followups import app, source, message
from test_company_workers import CLI, configured
from worker_queue import WorkerQueue, company_reservations
from work_request_store import route_native_request
from workflow import digest


@pytest.fixture
def history(boundary):
    boundary.browser.evidence['definition']['step_ids'] = ['reasoning']
    return boundary


def refresh(h, message, change):
    previous = h.followups.read_assessment_record(h.record['id'])
    observed = deepcopy(message)
    if change == 'labels':observed['labelIds'] = ['INBOX','UNREAD','STARRED']
    elif change == 'history':observed['historyId'] = 'metadata-history-2'
    else:observed['payload']['body']['data'] = base64.urlsafe_b64encode(b'A different assessment task.').decode().rstrip('=')
    current = h.followups.record_message('fixture-mail', observed)
    assert current['source_version'] != previous['source']['source_version']
    assert h.followups.read_assessment_record(h.record['id']) == previous
    return current


def answers(h):
    return dict(version=1,step_id='reasoning',values={h.field['name']:'An updated reasoning answer.'})


def engine(h, broker, did):
    actual = broker.engine(did,assessment_answers=answers(h))
    assert actual['state'] == 'filled' and actual['snapshot']['complete'] is True, actual
    return actual


def files(root):
    return {p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.mark.parametrize('change',['labels','history','body'])
def test_completed_membership_survives_refresh_readonly_but_current_entrances_stay_stale(history,monkeypatch,message,change):
    h=history;broker,did=h.admit(monkeypatch)
    expected=broker.owned(h.routed,h.record['id'],'fill')
    saved=h.followups.read_assessment_record(h.record['id'])
    engine(h,broker,did)
    closed=broker.finish(did,{'attempt_nonce':'initial'})
    assert closed['verified'] and h.followups.status(h.request['id'])['state']=='completed'
    assert company_reservations(h.root)[0]['state']=='closed'
    refresh(h,message,change)
    before=files(h.root)
    assert h.followups.read_assessment_record(h.record['id'])==saved
    assert h.owner.native.ownership(h.record['id'])==h.record
    assert broker.owned(h.routed,h.record['id'],'fill')==expected
    for operation in (lambda:h.followups.read_assessment_source(h.record['id']),
        lambda:h.owner.native.read(h.record['id']),lambda:broker.requests._native(h.routed),
        lambda:broker.requests.read(h.routed),
        lambda:broker.requests.selection(h.routed,h.record['id'],intent='fill'),
        lambda:route_native_request(h.root,h.request['id']),
        lambda:h.owner.native.preview_fill(h.record['id']),lambda:h.owner.native.preview_submit(h.record['id'])):
        with pytest.raises(Refused) as error:operation()
        assert error.value.code=='FOLLOWUP_STALE'
    assert files(h.root)==before and len(h.cli.calls)==1


@pytest.mark.parametrize('change',['labels','history','body'])
def test_actual_filled_projection_stays_held_after_source_refresh(history,monkeypatch,message,change):
    h=history;broker,did=h.admit(monkeypatch)
    actual=engine(h,broker,did)
    refresh(h,message,change)
    assert broker.owned(h.routed,h.record['id'],'fill')['id']==h.record['id']
    with pytest.raises(Refused) as error:broker.finish(did,{'attempt_nonce':'initial'})
    assert error.value.code=='FOLLOWUP_STALE'
    assert read_json(broker._attempt(did,'initial'))==actual
    assert broker.workers.receipt(did).get('verified') is not True
    assert broker.workers.receipt(did)['state']=='held'
    assert h.followups.status(h.request['id'])['state']=='pending'
    assert company_reservations(h.root)[0]['state']=='active' and len(h.cli.calls)==1


@pytest.mark.parametrize('change',['labels','history','body'])
def test_new_dispatch_stale_source_refuses_before_any_ask_or_durable_reservation(history,monkeypatch,message,change):
    h=history;settings=configured();write_json(h.root/'settings.json',settings)
    ask=h.root/'fixture-ask.py';ask.write_text('# Boundary only.\n');monkeypatch.setenv('ASK_SCRIPT',str(ask))
    calls=[]
    def forbidden(*args,**kwargs):calls.append(args);pytest.fail('Stale new dispatch reached Ask.')
    broker=CompanyWork(h.root,agents=Agents(settings,root=h.root,message_runner=forbidden))
    refresh(h,message,change)
    row=broker.owned(h.routed,h.record['id'],'fill')
    result=WorkerQueue(h.root,action_callback=lambda context,application,**kwargs:
        broker.dispatch(application,current_request_id=h.routed,action='fill')).run(
            [row],action='fill',current_request_id=h.routed)
    assert result['applications'][0]['state']=='failed'
    assert result['applications'][0]['error']['code']=='FOLLOWUP_STALE'
    assert calls==[] and company_reservations(h.root)==[] and h.writes==[]


@pytest.mark.parametrize('change',['labels','history','body'])
def test_new_engine_attempt_checks_current_source_before_any_native_io(history,monkeypatch,message,change):
    h=history;broker,did=h.admit(monkeypatch)
    refresh(h,message,change)
    result=broker.engine(did,assessment_answers=answers(h))
    assert result['state']=='held' and result['work_receipt']['error']['code']=='FOLLOWUP_STALE'
    assert not h.writes and h.owner.uncertain is False and len(h.cli.calls)==1
    assert company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('change',['labels','history'])
def test_verified_complete_then_metadata_refresh_before_ack_still_reconciles_same_session(history,monkeypatch,message,change):
    h=history;original=CLI.__call__;captured=[]
    def before_ack(cli,argv,**kwargs):
        output=original(cli,argv,**kwargs)
        if len(cli.calls)!=1:return output
        scope=json.loads(next(line for line in cli.calls[-1]['prompt'].splitlines()
            if line.startswith('Scope data ')).split(': ',1)[1])
        publisher=CompanyWork(h.root,workflow_factory=lambda row:h.owner)
        actual=engine(h,publisher,scope['dispatch_id'])
        result=publisher.finish(scope['dispatch_id'],{'attempt_nonce':actual['nonce']})
        assert result['verified'] and result['state']=='completed'
        captured.append(refresh(h,message,change))
        return output
    monkeypatch.setattr(CLI,'__call__',before_ack)
    broker,did=h.admit(monkeypatch)
    record=broker.workers.receipt(did)
    assert record['verified'] and record['state']=='completed'
    assert any(e['event']=='transport' and e['transport']['event']=='session-known' for e in record['events'])
    company=read_json(broker.workers._file('companies',record['scope']['company_key']))
    assert company['session']==h.cli.calls[0]['session'] and company['active'] is None
    native=NativeAssessments(h.root)
    context=h.followups.read_assessment_record(h.record['id'])['assessment']
    aid=h.followups.record_assessment(captured[0],request='Fresh role task',by='phone',context=context)['id']
    native.bind(aid,h.record['binding'],by='phone')
    plan=native.preview_fill(aid)
    request=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='fresh-role')
    routed=route_native_request(h.root,request['id']);records=[]
    result=WorkerQueue(h.root,action_callback=lambda context,row,**kwargs:records.append(
        broker.dispatch(row,current_request_id=routed,action='fill'))).run(
            [broker.owned(routed,aid,'fill')],action='fill',current_request_id=routed)
    assert result['ok'] and records[0]['state']=='queued'
    assert h.cli.calls[1]['session']==h.cli.calls[0]['session'] and '--start' not in h.cli.calls[1]['argv']


def restamp(record):
    record['digest']=digest({k:v for k,v in record.items() if k!='digest'})


@pytest.mark.parametrize('change',['envelope','by','stamp','source-version','message-id','raw-body','untrusted','missing-source'])
def test_saved_assistance_and_embedded_observation_stamps_are_validated(history,change):
    h=history;path=h.followups._path('assessments',h.record['id']+'.json');record=read_json(path)
    if change=='envelope':record['request']='Replaced without its immutable stamp'
    elif change=='by':record['by']='agent';restamp(record)
    elif change=='stamp':record['requested_at']=False;restamp(record)
    elif change=='missing-source':record['source']=None;restamp(record)
    else:
        saved=record['source']
        if change=='source-version':saved['source_version']='f'*64
        elif change=='message-id':saved['message_id']='foreign-message'
        elif change=='raw-body':saved['message']['payload']['body']['data']=base64.urlsafe_b64encode(b'Changed raw only').decode()
        else:saved['untrusted']=False
        if change!='source-version':saved['source_version']=digest({k:v for k,v in saved.items() if k!='source_version'})
        restamp(record)
    write_json(path,record)
    with pytest.raises(Refused):h.followups.read_assessment_record(h.record['id'])
    with pytest.raises(Refused):h.owner.native.ownership(h.record['id'])


@pytest.mark.parametrize('change',['digest','assistance','source-version','context','by','version'])
def test_historical_binding_validation_is_not_bypassed(history,change):
    h=history;path=h.owner.native._path(h.record['id'],'binding');record=read_json(path)
    if change=='digest':record['binding_digest']='f'*64
    else:
        if change=='assistance':record['assistance_digest']='f'*64
        elif change=='source-version':record['source_version']='f'*64
        elif change=='context':record['binding']['context_digest']='f'*64
        elif change=='by':record['by']='agent'
        else:record['version']=True
        record['binding_digest']=digest({k:v for k,v in record.items() if k!='binding_digest'})
    write_json(path,record)
    with pytest.raises(Refused):h.owner.native.ownership(h.record['id'])


@pytest.mark.parametrize('change',['request','application','action','company-target','plan-source','plan-stamp'])
def test_saved_membership_requires_exact_request_action_target_and_canonical_plan(history,change):
    h=history;store=CompanyWork(h.root).requests
    request_path=h.followups._request_path(h.request['id']);request=read_json(request_path)
    if change=='application':
        with pytest.raises(Refused):store.owned(h.routed,'f'*32,'fill')
        return
    if change=='action':
        with pytest.raises(Refused):store.owned(h.routed,h.record['id'],'submit')
        return
    if change=='request':request['target']['assessment_id']='f'*32
    else:
        plan=h.followups.plan(request['plan_id'])
        if change=='company-target':plan['target']['company_key']='foreign-company'
        elif change=='plan-source':plan['source']['source_version']='f'*64
        else:plan['display']={}
        if change!='plan-stamp':
            plan['digest']=plan['id']=digest({k:v for k,v in plan.items() if k not in ('id','digest')})
            request.update(plan_id=plan['id'],plan_digest=plan['digest'],target=deepcopy(plan['target']))
        write_json(h.followups._path('plans',plan['id']+'.json'),plan)
    write_json(request_path,request)
    with pytest.raises(Refused):store.owned(h.routed,h.record['id'],'fill')


def test_optional_owned_application_company_identity_still_current_after_cache_refresh(history,monkeypatch,message):
    h=history
    posting=dict(id='actual-role',company='Explicit Company')
    write_json(h.root/'data/postings/actual-role.json',posting)
    (h.root/'companies.yml').write_text('companies: [{name: Explicit Company, key: explicit-company, identity_revision: one}]\n')
    revision=digest(dict(company='explicit-company',name='Explicit Company',identity_revision='one'))
    # Fresh explicit binding uses the current record; no fake posting is created by production.
    context=h.followups.read_assessment_record(h.record['id'])['assessment']
    source=h.followups.read_assessment_record(h.record['id'])['source']
    aid=h.followups.record_assessment(source,request='Task for this existing role',by='phone',context=context)['id']
    binding=dict(h.record['binding'],owned_application_id='actual-role',company_revision=revision)
    native=NativeAssessments(h.root);saved=native.bind(aid,binding,by='phone')
    refresh(h,message,'labels')
    assert native.ownership(aid)==saved
    posting['company']='Foreign Company';write_json(h.root/'data/postings/actual-role.json',posting)
    with pytest.raises(Refused) as error:native.ownership(aid)
    assert error.value.code=='ASSESSMENT_BINDING'
