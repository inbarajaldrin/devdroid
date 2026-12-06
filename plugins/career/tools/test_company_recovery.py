"""Historical actual terminal verification never grants new company work."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
from pathlib import Path

import pytest

from runtime import Refused, read_json, write_json
from test_company_workers import Harness, refused
from test_company_work import company, dispatch
from test_work_requests import search, picked
from worker_queue import company_reservations


def changed(h, first):
    settings = read_json(h.root / 'settings.json')
    settings['daily_target'] = 9
    write_json(h.root / 'settings.json', settings)
    current = h.workers.receipt(first['scope']['dispatch_id'])
    code = 'COMPANY_PREFERENCES_STALE' if current['state'] in ('dispatching', 'queued') else 'COMPANY_SCOPE_INACTIVE'
    refused(code, lambda: h.workers.scope(first['scope']['dispatch_id']))
    return read_json(h.workers._file('companies', first['scope']['company_key']))


def actual(h, first, state='filled'):
    h.actual[first['scope']['dispatch_id']] = dict(id=first['scope']['application_id'], state=state,
                                                actual_receipt='parent-guarded-work')


@pytest.mark.parametrize('app', ['claude', 'codex'])
@pytest.mark.parametrize('state', ['filled', 'submitted', 'completed', 'held', 'cancelled'])
def test_recovery_exact_actual_terminal_skips_only_preferences_and_journals_before_release(
        tmp_path, monkeypatch, app, state):
    h = Harness(tmp_path, monkeypatch, app)
    first = h.dispatch()
    before = changed(h, first)
    result = {'notes': ['Actual historical outcome; no new work.']}
    actual(h, first, state)
    # Normal result permission remains stale and does not call the actual verifier.
    refused('COMPANY_PREFERENCES_STALE', lambda: h.workers.record_result(first['scope'], result))
    assert not h.verifications
    observed = []
    def journal(event):
        h.events.append(event)
        if event['event'] == 'result':
            owner = read_json(h.workers._file('companies', first['scope']['company_key']))
            observed.append(owner['active'])
            assert event['scope'] == first['scope']
            assert event['work_receipt']['actual_receipt'] == 'parent-guarded-work'
    h.workers.journal = journal
    final = h.workers.recover_result(first['scope'], result, verify_recovery=h.verify)
    assert final['verified'] is True
    assert final['state'] == ('completed' if state in ('filled', 'submitted') else state)
    assert observed == [first['scope']['dispatch_id']]
    after = read_json(h.workers._file('companies', first['scope']['company_key']))
    assert after == dict(before, active=None)
    assert final['scope'] == first['scope'] and final['actor_epoch'] == first['actor_epoch']
    assert h.verifications == [(first['scope'], result)] and len(h.cli.calls) == 1
    refused('COMPANY_SCOPE_INACTIVE', lambda: h.workers.scope(first['scope']['dispatch_id']))
    refused('COMPANY_PREFERENCES_STALE', lambda: h.dispatch('role-b'))


@pytest.mark.parametrize('field', ['company_key', 'company_revision', 'site'])
def test_changed_current_owned_record_denies_recovery_before_verifier(tmp_path, monkeypatch, field):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch(); changed(h, first)
    h.owned['role-a'][field] = 'different'
    actual(h, first)
    refused('COMPANY_SCOPE_STALE', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify))
    assert not h.verifications and len(h.cli.calls) == 1
    assert read_json(h.workers._file('companies', first['scope']['company_key']))['active'] == first['scope']['dispatch_id']


@pytest.mark.parametrize('field', ['dispatch_id', 'current_request_id', 'application_id', 'action',
                                 'company_key', 'company_revision', 'site', 'selection'])
def test_recovery_requires_exact_opaque_saved_scope(tmp_path, monkeypatch, field):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch(); changed(h, first)
    wrong = deepcopy(first['scope']); wrong[field] = 'different'
    actual(h, first)
    refused('COMPANY_SCOPE', lambda: h.workers.recover_result(wrong, {}, verify_recovery=h.verify))
    assert not h.verifications and len(h.cli.calls) == 1


@pytest.mark.parametrize('receipt', [True, None, {}, {'state': 'uncertain'}, {'state': 'running'},
                                     {'state': 'queued'}, {'state': 'model-completed'}, {'state': []}])
def test_no_actual_nonuncertain_terminal_authority_never_closes(tmp_path, monkeypatch, receipt):
    h = Harness(tmp_path, monkeypatch, mode='ack_lost')
    first = h.dispatch(); before = changed(h, first)
    refused('COMPANY_RESULT_UNVERIFIED', lambda: h.workers.recover_result(
        first['scope'], {'completed': True}, verify_recovery=lambda scope, result: deepcopy(receipt)))
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == before
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'uncertain'
    assert not [event for event in h.events if event['event'] == 'result'] and len(h.cli.calls) == 1
    refused('COMPANY_RESULT_UNVERIFIED', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=True))


@pytest.mark.parametrize('code', ['ACTUAL_RECEIPT_MISSING', 'PARENT_ENGINE_INFLIGHT', 'MATERIAL_CHANGED',
                                  'COMPANY_RESULT_STALE', 'PARENT_REQUEST_CANCELLED'])
def test_parent_proof_inflight_and_request_refusals_preserve_owned_admission(tmp_path, monkeypatch, code):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch(); before = changed(h, first)
    def verify(scope, result):
        assert scope == first['scope']
        raise Refused(code, 'Parent actual proof does not authorize terminal reconciliation.')
    refused(code, lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=verify))
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == before
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'held'
    assert len(h.cli.calls) == 1


@pytest.mark.parametrize('damage', ['epoch', 'active', 'owner-revision'])
def test_recovery_cannot_close_a_newer_epoch_active_pointer_or_company_revision(tmp_path, monkeypatch, damage):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch(); original = changed(h, first)
    owner = deepcopy(original)
    if damage == 'epoch':
        owner.update(h.workers._new_identity(owner['company_key'], owner['selection'],
                                           '11111111-2222-4333-8444-555555555555'))
    elif damage == 'active':
        owner['active'] = 'newer exact opaque dispatch'
    else:
        owner['company_revision'] = 'new-company-revision'
    write_json(h.workers._file('companies', first['scope']['company_key']), owner)
    actual(h, first)
    code = 'COMPANY_SCOPE_STALE' if damage == 'owner-revision' else 'COMPANY_SCOPE_INACTIVE'
    refused(code, lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify))
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == owner
    assert not h.verifications


def test_journal_failure_retains_active_and_never_automatically_replays_projection(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch(); before = changed(h, first)
    actual(h, first)
    events = []
    def unavailable(event):
        events.append(event)
        raise OSError('Fixture parent projection unavailable.')
    h.workers.journal = unavailable
    refused('COMPANY_JOURNAL_CALLBACK', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify))
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == before
    receipt = h.workers.receipt(first['scope']['dispatch_id'])
    assert receipt['verified'] is True and receipt['state'] == 'held'
    assert receipt['work_receipt']['state'] == 'filled'
    refused('COMPANY_JOURNAL_CALLBACK', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify))
    assert len(events) == 1 and len(h.verifications) == 1 and len(h.cli.calls) == 1


def test_recorded_terminal_with_uncleared_owner_requires_projection_inspection(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    before = read_json(h.workers._file('companies', first['scope']['company_key']))
    final = h.finish(first)
    # Crash window: result persisted/projected, company-pointer write not durable.
    write_json(h.workers._file('companies', first['scope']['company_key']), before)
    events = deepcopy(h.events)
    refused('COMPANY_RESULT_RECORDED', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify))
    assert h.workers.receipt(first['scope']['dispatch_id']) == final
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == before
    assert h.events == events and len(h.verifications) == 1


def test_owned_scope_is_rechecked_after_actual_verifier(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch(); before = changed(h, first)
    actual(h, first)
    def verify(scope, result):
        receipt = h.verify(scope, result)
        h.owned['role-a']['site'] = 'changed-during-verification'
        return receipt
    refused('COMPANY_SCOPE_STALE', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=verify))
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == before
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'held'
    assert not [event for event in h.events if event['event'] == 'result']


def test_uncertain_actual_receipt_does_not_become_terminal_after_refusal(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    h.finish(first, state='uncertain')
    before = changed(h, first)
    actual(h, first, 'uncertain')
    for _ in range(2):
        refused('COMPANY_RESULT_UNVERIFIED', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify))
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == before
    assert h.workers.receipt(first['scope']['dispatch_id'])['work_receipt']['state'] == 'uncertain'
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'uncertain'
    actual(h, first, 'submitted')  # Trusted parent's independently confirmed terminal evidence.
    assert h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify)['state'] == 'completed'
    assert len(h.cli.calls) == 1


def test_completed_recovery_has_no_active_authority_or_effect_on_newer_work(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch(); actual(h, first)
    final = h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify)
    second = h.dispatch('role-b')
    before = read_json(h.workers._file('companies', first['scope']['company_key']))
    refused('COMPANY_SCOPE_INACTIVE', lambda: h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify))
    assert h.workers.receipt(first['scope']['dispatch_id']) == final
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == before
    assert before['active'] == second['scope']['dispatch_id'] and len(h.verifications) == 1
    refused('COMPANY_RESULT_CONFLICT', lambda: h.workers.record_result(first['scope'], {'different': True}))


@pytest.mark.parametrize(('field', 'value', 'new_code'), [('model', None, 'ROLE_INCOMPLETE'),
    ('enabled', False, 'ROLE_DISABLED'), ('count', 0, 'ROLE_DISABLED'),
    ('model_context_tokens', 200000, 'ROLE_CONTEXT_CAPACITY')])
def test_historical_recovery_does_not_reconfigure_or_require_current_native_choices(
        tmp_path, monkeypatch, field, value, new_code):
    h = Harness(tmp_path, monkeypatch, 'claude')
    first = h.dispatch()
    before = read_json(h.workers._file('companies', first['scope']['company_key']))
    settings = read_json(tmp_path / 'settings.json')
    settings['roles']['worker'][field] = value
    write_json(tmp_path / 'settings.json', settings)
    actual(h, first)
    final = h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify)
    assert final['verified'] is True and final['scope'] == first['scope']
    assert read_json(h.workers._file('companies', first['scope']['company_key'])) == dict(before, active=None)
    refused(new_code, lambda: h.dispatch('role-b'))
    assert len(h.cli.calls) == 1


def test_actual_broker_terminal_receipt_verifier_can_reconcile_stale_preferences_without_new_engine(company, search):
    workflow = picked(search); broker, cli = company
    request, did = dispatch(company, workflow)
    attempt = broker.engine(did)
    assert attempt['state'] == 'filled'
    saved = broker.workers.receipt(did)
    settings = read_json(workflow.root / 'settings.json'); settings['daily_target'] = 9
    write_json(workflow.root / 'settings.json', settings)
    refused('COMPANY_PREFERENCES_STALE', lambda: broker.finish(did, {'attempt_nonce': 'initial'}))
    before = deepcopy(workflow.browser.opened), deepcopy(workflow.browser.writes)
    # Actual parent verifier remains authority; this seam adds no person or public route.
    final = broker.workers.recover_result(saved['scope'], {'attempt_nonce': 'initial'}, verify_recovery=broker.verify_result)
    assert final['verified'] is True and final['state'] == 'completed'
    assert final['scope'] == saved['scope'] and final['actor_epoch'] == saved['actor_epoch']
    assert before == (workflow.browser.opened, workflow.browser.writes)
    assert not workflow.browser.clicks and len(cli.calls) == 1
    assert company_reservations(workflow.root)[0]['state'] == 'active'  # Parent closure remains separate.


def test_actual_filled_source_drift_remains_held_reserved_without_extra_engine(company, search, monkeypatch):
    workflow = picked(search); broker, cli = company
    _, did = dispatch(company, workflow)
    attempt = broker.engine(did)
    assert attempt['state'] == 'filled'
    saved = broker.workers.receipt(did)
    attempt_path = broker._attempt(did, 'initial')
    actual_bytes = attempt_path.read_bytes()
    settings = read_json(workflow.root / 'settings.json')
    source = Path(settings['resume'])
    source.write_text(source.read_text() + '\nChanged actual material source.')
    before = deepcopy(workflow.browser.opened), deepcopy(workflow.browser.writes)
    monkeypatch.setattr(broker, 'engine', lambda *args, **kwargs: pytest.fail('Recovery cannot start an engine attempt.'))
    refused('COMPANY_RESULT_STALE', lambda: broker.workers.recover_result(
        saved['scope'], {'attempt_nonce': 'initial'}, verify_recovery=broker.verify_result))
    held = broker.workers.receipt(did)
    assert held['state'] == 'held' and held.get('verified') is not True
    assert held['error']['code'] == 'COMPANY_RESULT_STALE' and attempt_path.read_bytes() == actual_bytes
    assert read_json(broker.workers._file('companies', saved['scope']['company_key']))['active'] == did
    assert company_reservations(workflow.root)[0]['state'] == 'active'
    assert before == (workflow.browser.opened, workflow.browser.writes)
    assert not workflow.browser.clicks and len(cli.calls) == 1
