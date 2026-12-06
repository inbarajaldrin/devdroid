"""Personal recovery plans reconcile actual cancelled work without native IO."""
import environment
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from company_admin import CompanyAdmin
from company_work import CompanyWork
from current_requests import fingerprint
from runtime import Refused, read_json, write_json
from test_assessment_recovery import (
    filled, history, boundary, app, source, message, source_definition,
    no_native, refresh,
)
from test_followups_public import http_api
from worker_queue import company_reservations


def cancelled_admin(filled, monkeypatch):
    h, prior, scope, actual = filled
    h.followups.cancel(h.request['id'], by='phone')
    broker = CompanyWork(h.root)
    no_native(h, broker, monkeypatch)
    paths = [h.followups._request_path(h.request['id']),
             prior._attempt(scope['dispatch_id'], 'initial'),
             h.owner.native._path(h.record['id'], 'observations'),
             h.owner.native._path(h.record['id'], 'fill')]
    saved = {path: path.read_bytes() for path in paths}
    return h, broker, scope, saved, CompanyAdmin(h.root, broker=broker)


@pytest.mark.parametrize('change', [None, 'history'])
def test_person_cancel_plan_names_reconciliation_and_retains_engine_history(filled, monkeypatch, message, change):
    h, broker, scope, saved, admin = cancelled_admin(filled, monkeypatch)
    if change:
        refresh(h, message, change)
    plan = admin.recovery_preview(scope['dispatch_id'])
    assert plan['reconciliation_kind'] == 'person-cancelled-native-fill'
    assert plan['prior_work_state'] == 'filled'
    assert plan['state'] == plan['request_state'] == 'cancelled'
    assert plan['current_request'] and plan['target_kind'] == 'assessment'
    assert plan['source_current_state'] == ('stale' if change else 'current')
    assert not {'answers', 'snapshot', 'execution', 'preferences', 'values'} & set(plan)
    with pytest.raises(Refused) as error:
        admin.recovery_apply(plan, by='agent')
    assert error.value.code == 'PERSON_APPROVAL'
    result = admin.recovery_apply(plan, by='phone')
    assert result['verified'] and result['state'] == 'cancelled'
    assert result['work_receipt']['cancellation']['prior_work_state'] == 'filled'
    assert admin.recovery_apply(plan, by='phone') == result
    assert all(path.read_bytes() == data for path, data in saved.items())
    assert company_reservations(h.root)[0]['state'] == 'closed'
    assert len(h.cli.calls) == len(h.writes) == 1


def test_cancel_plan_recaptures_raw_person_cancellation_before_release(filled, monkeypatch):
    h, broker, scope, saved, admin = cancelled_admin(filled, monkeypatch)
    plan = admin.recovery_preview(scope['dispatch_id'])
    path = h.followups._request_path(h.request['id'])
    raw = read_json(path)
    raw['cancelled_by'] = 'web'
    write_json(path, raw)
    with pytest.raises(Refused) as error:
        admin.recovery_apply(plan, by='phone')
    assert error.value.code == 'COMPANY_RESULT_STALE'
    assert not broker.workers.receipt(scope['dispatch_id']).get('verified')
    assert company_reservations(h.root)[0]['state'] == 'active'
    assert all(p.read_bytes() == data for p, data in saved.items() if p != path)


def test_cancel_plan_checks_mail_capture_again_inside_person_callback(filled, monkeypatch, message):
    h, broker, scope, saved, admin = cancelled_admin(filled, monkeypatch)
    plan = admin.recovery_preview(scope['dispatch_id'])
    confirm = admin._confirmation
    def changed(*args):
        result = confirm(*args)
        refresh(h, message, 'history')
        return result
    monkeypatch.setattr(admin, '_confirmation', changed)
    with pytest.raises(Refused) as error:
        admin.recovery_apply(plan, by='phone')
    assert error.value.code == 'COMPANY_RESULT_STALE'
    assert company_reservations(h.root)[0]['state'] == 'active'
    assert all(path.read_bytes() == data for path, data in saved.items())


def test_cancel_recovery_keeps_company_gate_through_person_confirmation(filled, monkeypatch):
    h, broker, scope, saved, admin = cancelled_admin(filled, monkeypatch)
    next_plan = h.owner.native.preview_fill(h.record['id'])
    plan = admin.recovery_preview(scope['dispatch_id'])
    entered, release = Event(), Event()
    confirm = admin._confirmation
    def paused(*args):
        entered.set()
        assert release.wait(5)
        return confirm(*args)
    monkeypatch.setattr(admin, '_confirmation', paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(admin.recovery_apply, plan, by='phone')
        assert entered.wait(5)
        try:
            with pytest.raises(Refused) as error:
                h.followups.request(next_plan['id'], by='phone',
                    displayed_digest=next_plan['digest'], request_nonce='during-cancel-recovery')
            assert error.value.code == 'BUSY'
        finally:
            release.set()
        assert pending.result(timeout=5)['state'] == 'cancelled'
    assert all(path.read_bytes() == data for path, data in saved.items())
    assert len(h.cli.calls) == len(h.writes) == 1


@pytest.mark.parametrize('mount,by', [('/api', 'phone'), ('/web/api', 'web')])
def test_public_mount_cancel_recovery_uses_actual_person_and_saved_plan(filled, monkeypatch, http_api, mount, by):
    h, broker, scope, saved, admin = cancelled_admin(filled, monkeypatch)
    status, plan = http_api('POST', mount+'/company-agents/recovery-preview', {'dispatch_id': scope['dispatch_id']})
    assert status == 200, plan
    assert plan['reconciliation_kind'] == 'person-cancelled-native-fill'
    assert plan['prior_work_state'] == 'filled'
    status, error = http_api('POST', mount+'/company-agents/recover', {'plan': plan, 'by': 'agent'})
    assert status == 409 and error['code'] == 'PERSON_APPROVAL'
    status, result = http_api('POST', mount+'/company-agents/recover', {'plan': plan})
    assert status == 200, result
    assert result['verified'] and result['state'] == 'cancelled'
    assert http_api('POST', mount+'/company-agents/recover', {'plan': plan}) == (200, result)
    confirmation = read_json(broker._path('confirmations', fingerprint(dict(
        version=1, kind='company-recovery', by=by, plan_digest=plan['digest']))+'.json'))
    assert confirmation['by'] == by
    assert all(path.read_bytes() == data for path, data in saved.items())
    assert company_reservations(h.root)[0]['state'] == 'closed'
    assert len(h.cli.calls) == len(h.writes) == 1
