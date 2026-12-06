"""Personal native recovery uses actual local terminal evidence, never native IO."""
import environment
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import multiprocessing
import os
import pty
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event

import pytest

from company_admin import CompanyAdmin
from company_work import CompanyWork
from current_requests import fingerprint
from runtime import CODE, Refused, read_json, write_json
from test_assessment_recovery import (
    filled, history, boundary, app, source, message, source_definition,
    no_native, submitted, refresh, changed_preferences,
)
from worker_queue import company_reservations
from test_followups_public import http_api


def test_person_recovers_saved_native_fill_with_fresh_broker_and_exact_idempotent_plan(filled,monkeypatch):
    h,prior,scope,actual=filled
    changed_preferences(h)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker)
    before=prior._attempt(scope['dispatch_id'],'initial').read_bytes()
    plan=admin.recovery_preview(scope['dispatch_id'])
    assert plan['target_kind']=='assessment' and plan['source_current_state']=='current'
    assert plan['state']=='filled' and plan['request_state']=='pending' and plan['current_request']
    assert not {'answers','values','snapshot','preferences','execution'} & set(plan)
    result=admin.recovery_apply(plan,by='phone')
    assert result['verified'] and result['state']=='completed'
    assert h.followups.status(h.request['id'])['state']=='completed'
    assert admin.recovery_apply(plan,by='phone')==result
    assert prior._attempt(scope['dispatch_id'],'initial').read_bytes()==before
    assert all(row['state']=='closed' for row in company_reservations(h.root))
    assert len(h.cli.calls)==1 and len(h.writes)==1


def test_person_recovers_confirmed_native_submission_after_mail_refresh_without_new_work(filled,monkeypatch,message):
    h,prior,scope,actual,request=submitted(filled,monkeypatch)
    refresh(h,message,'history');changed_preferences(h)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker)
    request_before=deepcopy(h.followups.status(request['id']))
    plan=admin.recovery_preview(scope['dispatch_id'])
    assert plan['state']=='submitted' and plan['source_current_state']=='stale'
    result=admin.recovery_apply(plan,by='web')
    assert result['verified'] and result['state']=='completed'
    assert h.followups.status(request['id'])==request_before
    assert all(row['state']=='closed' for row in company_reservations(h.root))
    assert len(h.cli.calls)==2 and len(h.writes)==1


def test_stale_native_fill_is_not_historical_completion(filled,monkeypatch,message):
    h,prior,scope,actual=filled
    refresh(h,message,'labels')
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    with pytest.raises(Refused) as error:CompanyAdmin(h.root,broker=broker).recovery_preview(scope['dispatch_id'])
    assert error.value.code=='FOLLOWUP_STALE'
    assert not broker.workers.receipt(scope['dispatch_id']).get('verified')
    assert company_reservations(h.root)[0]['state']=='active'
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual


def test_unconsumed_native_hold_without_lease_keeps_its_actual_outcome(history,monkeypatch):
    h=history;prior,did=h.admit(monkeypatch)
    def refused(*args,**kwargs):raise Refused('BROWSER_CONTEXT','Before any native mutation.')
    monkeypatch.setattr(h.browser,'authorize_write',refused)
    actual=prior.engine(did,assessment_answers={'version':1,'step_id':'reasoning',
        'values':{h.field['name']:'An updated reasoning answer.'}})
    assert actual['state']=='held' and not h.writes
    h.browser._path(h.browser.state['handle']).unlink()
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker);plan=admin.recovery_preview(did)
    result=admin.recovery_apply(plan,by='phone')
    assert result['state']=='held' and result['verified']
    assert h.followups.status(h.request['id'])['state']=='held'
    assert company_reservations(h.root)[0]['state']=='closed'
    assert read_json(prior._attempt(did,'initial'))==actual and not h.writes


def test_native_publication_failure_is_not_retried_by_person_recovery(filled,monkeypatch):
    h,prior,scope,actual=filled;calls=[]
    def failed(event):
        if event['event']=='result':calls.append(event);raise OSError('Fixture publication unavailable.')
    broker=CompanyWork(h.root,journal=failed);no_native(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker);plan=admin.recovery_preview(scope['dispatch_id'])
    for owner in (admin,admin,CompanyAdmin(h.root)):
        with pytest.raises(Refused) as error:owner.recovery_apply(plan,by='phone')
        assert error.value.code=='COMPANY_JOURNAL_CALLBACK'
    assert len(calls)==1 and h.followups.status(h.request['id'])['state']=='completed'
    assert company_reservations(h.root)[0]['state']=='active'
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual


@pytest.mark.parametrize('value',[[],{'not-this-request':True}])
def test_malformed_unmatched_inventory_refuses_typed_without_exposing_private_data(filled,monkeypatch,value):
    h,prior,scope,actual=filled
    write_json(h.root/'.private/current-requests/latest.json',value)
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    with pytest.raises(Refused):CompanyAdmin(h.root,broker=broker).recovery_preview(scope['dispatch_id'])
    assert company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('change',['plan','source','settings','epoch'])
def test_native_person_capture_is_rechecked_before_projection(filled,monkeypatch,message,change):
    h,prior,scope,actual=filled
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker);plan=admin.recovery_preview(scope['dispatch_id'])
    if change=='plan':plan['source_current_state']='stale'
    elif change=='source':refresh(h,message,'history')
    elif change=='settings':changed_preferences(h)
    else:
        path=broker.workers._file('companies',scope['company_key']);actor=read_json(path)
        actor['epoch']='00000000-0000-4000-8000-000000000001';write_json(path,actor)
    with pytest.raises(Refused):admin.recovery_apply(plan,by='phone')
    assert not broker.workers.receipt(scope['dispatch_id']).get('verified')
    assert company_reservations(h.root)[0]['state']=='active'
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual


def test_native_recovery_company_gate_blocks_person_issuer_during_confirmation(filled,monkeypatch):
    h,prior,scope,actual=filled
    next_plan=h.owner.native.preview_fill(h.record['id'])
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker);plan=admin.recovery_preview(scope['dispatch_id'])
    entered,release=Event(),Event();confirm=admin._confirmation
    def paused(*args):
        entered.set();assert release.wait(5)
        return confirm(*args)
    monkeypatch.setattr(admin,'_confirmation',paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(admin.recovery_apply,plan,by='phone')
        assert entered.wait(5)
        try:
            with pytest.raises(Refused) as error:h.followups.request(next_plan['id'],by='phone',
                displayed_digest=next_plan['digest'],request_nonce='new-person-choice')
            assert error.value.code=='BUSY'
        finally:release.set()
        assert pending.result(timeout=5)['verified']
    assert len(h.cli.calls)==1 and len(h.writes)==1


def test_other_current_native_request_cannot_be_closed_by_older_terminal_recovery(filled,monkeypatch):
    h,prior,scope,actual=filled
    plan=h.owner.native.preview_fill(h.record['id'])
    replacement=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='replacement')
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    with pytest.raises(Refused) as error:CompanyAdmin(h.root,broker=broker).recovery_preview(scope['dispatch_id'])
    assert error.value.code=='COMPANY_RECOVERY_ACTIVE'
    assert h.followups.status(replacement['id'])['state']=='pending'
    assert company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('mount,by',[('/api','phone'),('/web/api','web')])
def test_both_authenticated_mounts_recover_native_receipts_through_default_owner(filled,monkeypatch,http_api,mount,by):
    h,prior,scope,actual=filled
    no_native(h,prior,monkeypatch)
    status,plan=http_api('POST',mount+'/company-agents/recovery-preview',{'dispatch_id':scope['dispatch_id']})
    assert status==200,plan
    assert plan['target_kind']=='assessment'
    status,error=http_api('POST',mount+'/company-agents/recover',{'plan':plan,'by':'agent'})
    assert status==409 and error['code']=='PERSON_APPROVAL'
    status,receipt=http_api('POST',mount+'/company-agents/recover',{'plan':plan})
    assert status==200,receipt
    assert http_api('POST',mount+'/company-agents/recover',{'plan':plan})==(200,receipt)
    proof=read_json(prior._path('confirmations',fingerprint(
        dict(version=1,kind='company-recovery',by=by,plan_digest=plan['digest']))+'.json'))
    assert proof['by']==by
    assert h.followups.status(h.request['id'])['state']=='completed'
    assert len(h.cli.calls)==1 and len(h.writes)==1


def test_native_recovery_cli_requires_personal_tty_and_uses_exact_saved_preview(filled,monkeypatch,tmp_path):
    h,prior,scope,actual=filled;no_native(h,prior,monkeypatch)
    # Path.home is isolated per fixture; a fresh CLI sees the process's separate
    # test home. Install identical reviewed metadata there for the real loader.
    site=h.record['binding']['adapter_site']
    destination=Path(os.environ['HOME'])/'.opencli/clis'/site
    shutil.copytree(Path.home()/'.opencli/clis'/site,destination,dirs_exist_ok=True)
    prefix=[sys.executable,str(CODE/'tools/career.py'),'--home',str(h.root),'company-agent']
    shown=subprocess.run([*prefix,'recovery-preview',scope['dispatch_id']],capture_output=True,text=True)
    assert shown.returncode==0,shown.stderr
    plan=json.loads(shown.stdout);path=tmp_path/'native-recovery-plan.json';write_json(path,plan)
    argv=[*prefix,'recover','--plan-file',str(path)]
    refused=subprocess.run(argv,input='yes\n',capture_output=True,text=True)
    assert refused.returncode and 'PERSON_APPROVAL' in refused.stderr
    master,slave=pty.openpty()
    try:
        process=subprocess.Popen(argv,stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        os.write(master,b'yes\n');output,error=process.communicate(timeout=10)
        assert process.returncode==0,error
    finally:os.close(master);os.close(slave)
    assert json.loads(output)['verified'] and h.followups.status(h.request['id'])['state']=='completed'
    assert len(h.cli.calls)==1 and len(h.writes)==1


@pytest.mark.parametrize('target',['latest','outcome','dispatch','actor-after-confirm','unmatched-latest'])
def test_native_admin_actual_capture_reads_refuse_fifo_without_waiting(filled,monkeypatch,target):
    h,prior,scope,actual=filled
    broker=CompanyWork(h.root);no_native(h,broker,monkeypatch)
    admin=CompanyAdmin(h.root,broker=broker);plan=admin.recovery_preview(scope['dispatch_id'])
    paths={'latest':broker._path(scope['dispatch_id'],'latest.json'),
        'outcome':broker._path(scope['dispatch_id'],'recovery.json'),
        'dispatch':broker.workers._file('dispatches',scope['dispatch_id']),
        'actor-after-confirm':broker.workers._file('companies',scope['company_key']),
        'unmatched-latest':h.root/'.private/current-requests/latest.json'}
    path=paths[target];old=path.read_bytes() if path.exists() else None
    def replace():
        path.parent.mkdir(parents=True,exist_ok=True)
        path.unlink(missing_ok=True);os.mkfifo(path)
    if target=='actor-after-confirm':
        confirm=admin._confirmation
        def replaced(*args):
            result=confirm(*args);replace();return result
        monkeypatch.setattr(admin,'_confirmation',replaced)
    else:replace()
    context=multiprocessing.get_context('fork');queue=context.Queue()
    def invoke():
        try:admin.recovery_apply(plan,by='phone')
        except Refused as error:queue.put(error.code)
        except Exception as error:queue.put(type(error).__name__)
        else:queue.put('unexpected-success')
    process=context.Process(target=invoke)
    try:
        process.start();process.join(3)
        assert not process.is_alive(),'Recovery must not wait for a FIFO writer.'
        assert process.exitcode==0
        assert queue.get(timeout=1)=='LOCAL_RECORD'
    finally:
        if process.is_alive():process.terminate();process.join(3)
        path.unlink(missing_ok=True)
        if old is not None:path.write_bytes(old)
        queue.close();queue.join_thread()
    assert company_reservations(h.root)[0]['state']=='active'
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual
