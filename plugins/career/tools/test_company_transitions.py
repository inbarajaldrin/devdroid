"""Local actor transitions through CompanyWorkers and real stock-shaped CLI IO."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
from threading import Event, Thread

import pytest

import company_workers
from integrations import Agents
from runtime import Refused, read_json, write_json
from test_company_workers import Harness, refused
from worker_queue import WorkerQueue, reserve_company, close_company, company_reservations

KEY = 'owned:company/A'
FIXTURE = Path(__file__).parent / 'fixtures/company-workers/transition-ask.py'


def owner(h):
    return read_json(h.workers._file('companies', KEY))


def change(h, key='daily_target', value=7):
    settings = read_json(h.root / 'settings.json')
    settings[key] = value
    write_json(h.root / 'settings.json', settings)


class Person:
    """Trusted parent seam: look up durable person confirmation, never an agent bool."""
    def __init__(self, h, plan):
        self.h, self.calls = h, []
        self.path = h.root / '.private/fixture-person-confirmation.json'
        write_json(self.path, dict(version=1, kind='person-confirmed', plan_digest=plan['digest'],
                                  company_key=plan['company_key'], choice=plan['choice'],
                                  authorization_id='opaque person confirmation / 1'))

    def __call__(self, plan):
        self.calls.append(deepcopy(plan))
        # Parent obligation: actor.active alone cannot prove journal/close completion.
        if any(row['state'] == 'active' and row['scope']['company_key'] == plan['company_key']
               for row in company_reservations(self.h.root)):
            raise Refused('PARENT_UNSETTLED', 'The actual durable reservation has not closed.')
        receipt = read_json(self.path)
        if receipt.get('plan_digest') != plan['digest']:
            raise Refused('PARENT_CONFIRMATION', 'No person confirmed this exact plan.')
        return receipt


def idle(tmp_path, monkeypatch, app='codex'):
    h = Harness(tmp_path, monkeypatch, app)
    first = h.dispatch()
    h.finish(first)
    return h, first


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_unchanged_native_reuse_is_local_exact_authorized_cas_and_keeps_session(tmp_path, monkeypatch, app):
    h, first = idle(tmp_path, monkeypatch, app)
    before = owner(h)
    prompt = h.cli.calls[0]['prompt']
    assert '--operation observe' in prompt and '--operation learning-preview' in prompt
    assert 'learning-publish or learning-inspect' in prompt and '--input-file' in prompt
    assert 'docs/company-learning.md' in prompt and 'does not grant browser writes' in prompt
    state_path = h.workers._agent_path(before)
    state_bytes = state_path.read_bytes()
    assert before['version'] == 2 and first['actor_epoch'] == before['epoch']
    assert set(first['scope']) == {'dispatch_id', 'current_request_id', 'application_id', 'action',
                                   'company_key', 'company_revision', 'site', 'selection'}
    change(h, value='private new planning preference')
    refused('COMPANY_PREFERENCES_STALE', lambda: h.dispatch('role-b'))
    plan = h.workers.transition_preview(KEY, choice='reuse')
    assert owner(h) == before and state_path.read_bytes() == state_bytes
    assert plan['changed_paths'] == [['daily_target']]
    assert 'private new planning preference' not in json.dumps(plan)
    assert 'settings' not in plan and 'selection' not in plan and 'session' not in plan
    person = Person(h, plan)
    result = h.workers.transition_apply(plan, authorize_transition=person)
    after = owner(h)
    assert result['authorization'] == read_json(person.path)
    assert after['last_transition'] == result and len(person.calls) == 1
    assert after['epoch'] == before['epoch'] and after['actor_revision'] == before['actor_revision'] + 1
    assert after['session'] == before['session'] and state_path.read_bytes() == state_bytes
    assert len(h.cli.calls) == 1
    assert h.workers.transition_apply(plan, authorize_transition=person) == result
    assert len(person.calls) == 1
    h.workers = h.instance()
    second = h.dispatch('role-b')
    assert second['state'] == 'queued' and second['actor_epoch'] == first['actor_epoch']
    assert h.cli.calls[1]['session'] == h.cli.calls[0]['session']
    assert '--start' not in h.cli.calls[1]['argv']
    assert h.workers.receipt(first['scope']['dispatch_id']) == h.finish(first)
    refused('COMPANY_SCOPE_INACTIVE', lambda: h.workers.scope(first['scope']['dispatch_id']))


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_explicit_replacement_uses_new_epoch_name_path_without_overwriting_old_agent(tmp_path, monkeypatch, app):
    h, first = idle(tmp_path, monkeypatch, app)
    before = owner(h)
    old_path = h.workers._agent_path(before)
    old_bytes = old_path.read_bytes()
    plan = h.workers.transition_preview(KEY, choice='replace')
    result = h.workers.transition_apply(plan, authorize_transition=Person(h, plan))
    after = owner(h)
    assert result['from_epoch'] == before['epoch'] and result['to_epoch'] == after['epoch']
    assert after['epoch'] != before['epoch'] and after['name'] != before['name']
    assert after['state_path'] != before['state_path'] and after['session'] is None
    assert not h.workers._agent_path(after).exists() and old_path.read_bytes() == old_bytes
    assert after['retired_epochs'][before['epoch']]['session'] == before['session']
    second = h.dispatch('role-b')
    assert second['state'] == 'queued' and second['actor_epoch'] != first['actor_epoch']
    assert '--start' in h.cli.calls[1]['argv'] and len(h.cli.calls) == 2
    assert h.cli.calls[1]['session'] != h.cli.calls[0]['session'] and old_path.read_bytes() == old_bytes


@pytest.mark.parametrize('app', ['codex', 'claude'])
def test_replacement_next_launch_uses_exact_changed_provider_model_and_effort(tmp_path, monkeypatch, app):
    h = Harness(tmp_path, monkeypatch)
    ask = tmp_path / 'stock-shaped-ask.py'; shutil.copyfile(FIXTURE, ask)
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    calls = []
    def runner(argv, **kwargs):
        calls.append(deepcopy(argv))
        return subprocess.run(argv, **kwargs)
    h.workers.agents = Agents(h.settings, root=tmp_path, message_runner=runner)
    first = h.dispatch(); h.finish(first)
    settings = read_json(tmp_path / 'settings.json')
    settings['roles']['worker'].update(app=app, model='new-explicit-model', reasoning_effort='low')
    write_json(tmp_path / 'settings.json', settings)
    refused('COMPANY_TRANSITION_NATIVE', lambda: h.workers.transition_preview(KEY, choice='reuse'))
    plan = h.workers.transition_preview(KEY, choice='replace')
    h.workers.transition_apply(plan, authorize_transition=Person(h, plan))
    second = h.dispatch('role-b')
    assert second['state'] == 'queued' and len(calls) == 2
    assert calls[1][calls[1].index('--model') + 1] == 'new-explicit-model'
    assert calls[1][calls[1].index('--effort') + 1] == 'low'
    assert ('--codex' in calls[1]) == (app == 'codex') and '--start' in calls[1]
    assert second['transport']['app'] == app


@pytest.mark.parametrize(('key', 'value'), [('model', 'new-explicit-model'), ('app', 'claude'),
                                         ('reasoning_effort', 'low'), ('name', 'new-chosen-name')])
def test_native_reuse_refuses_without_provider_capability(tmp_path, monkeypatch, key, value):
    h, _ = idle(tmp_path, monkeypatch)
    before = owner(h)
    settings = read_json(tmp_path / 'settings.json')
    settings['roles']['worker'][key] = value
    write_json(tmp_path / 'settings.json', settings)
    refused('COMPANY_TRANSITION_NATIVE', lambda: h.workers.transition_preview(KEY, choice='reuse'))
    plan = h.workers.transition_preview(KEY, choice='replace')
    h.workers.transition_apply(plan, authorize_transition=Person(h, plan))
    assert owner(h)['epoch'] != before['epoch'] and len(h.cli.calls) == 1


@pytest.mark.parametrize('field', ['prompt', 'context'])
def test_prompt_and_context_reuse_remain_unsupported_without_provider_transition(tmp_path, monkeypatch, field):
    h, _ = idle(tmp_path, monkeypatch, 'claude')
    if field == 'prompt':
        (tmp_path / 'roles').mkdir()
        (tmp_path / 'roles/worker.md').write_text('An explicitly revised worker prompt.')
    else:
        settings = read_json(tmp_path / 'settings.json')
        settings['roles']['worker']['model_context_tokens'] = 400000
        write_json(tmp_path / 'settings.json', settings)
    refused('COMPANY_TRANSITION_NATIVE', lambda: h.workers.transition_preview(KEY, choice='reuse'))
    assert len(h.cli.calls) == 1


@pytest.mark.parametrize('mode', ['accepted', 'ack_lost'])
def test_active_and_uncertain_cannot_transition_or_release_ownership(tmp_path, monkeypatch, mode):
    h = Harness(tmp_path, monkeypatch, mode=mode)
    h.dispatch()
    before = owner(h)
    for choice in ('reuse', 'replace'):
        refused('COMPANY_TRANSITION_ACTIVE', lambda: h.workers.transition_preview(KEY, choice=choice))
    assert owner(h) == before and len(h.cli.calls) == 1


def test_opaque_legacy_actor_cannot_acquire_fabricated_snapshot(tmp_path, monkeypatch):
    h, _ = idle(tmp_path, monkeypatch)
    path = h.workers._file('companies', KEY)
    legacy = owner(h)
    legacy['version'] = 1
    for key in ('semantic_preferences', 'epoch', 'actor_revision', 'state_path', 'retired_epochs'):
        legacy.pop(key)
    write_json(path, legacy)
    change(h)
    for choice in ('reuse', 'replace'):
        refused('COMPANY_TRANSITION_LEGACY', lambda: h.workers.transition_preview(KEY, choice=choice))
    assert read_json(path) == legacy and len(h.cli.calls) == 1


@pytest.mark.parametrize('receipt', [True, False, None, {'by': 'user'}, {'version': 1}])
def test_agent_boolean_or_incomplete_confirmation_never_authorizes(tmp_path, monkeypatch, receipt):
    h, _ = idle(tmp_path, monkeypatch)
    change(h)
    plan = h.workers.transition_preview(KEY, choice='reuse')
    before = owner(h)
    refused('COMPANY_TRANSITION_AUTHORITY', lambda: h.workers.transition_apply(plan, authorize_transition=lambda p: receipt))
    refused('COMPANY_TRANSITION_AUTHORITY', lambda: h.workers.transition_apply(plan, authorize_transition=True))
    assert owner(h) == before and len(h.cli.calls) == 1


@pytest.mark.parametrize('field', ['plan_digest', 'company_key', 'choice', 'authorization_id', 'version'])
def test_parent_confirmation_must_correspond_to_exact_plan(tmp_path, monkeypatch, field):
    h, _ = idle(tmp_path, monkeypatch)
    change(h)
    plan = h.workers.transition_preview(KEY, choice='reuse')
    person = Person(h, plan)
    receipt = read_json(person.path)
    receipt[field] = None
    before = owner(h)
    refused('COMPANY_TRANSITION_AUTHORITY', lambda: h.workers.transition_apply(plan, authorize_transition=lambda p: receipt))
    assert owner(h) == before


@pytest.mark.parametrize('drift', ['settings', 'company', 'membership', 'new-dispatch'])
def test_authorizer_runs_outside_lock_and_cas_rechecks_after_it(tmp_path, monkeypatch, drift):
    h, _ = idle(tmp_path, monkeypatch)
    change(h)
    plan = h.workers.transition_preview(KEY, choice='reuse')
    person = Person(h, plan)
    def authorize(displayed):
        result = person(displayed)
        # A sidecar read here would deadlock if the parent verifier ran under its gate.
        h.workers.receipt(owner(h)['last_scope']['dispatch_id'])
        if drift == 'settings':
            change(h, value=8)
        elif drift == 'company':
            h.owned['role-a']['company_revision'] = 'v2'
        elif drift == 'membership':
            h.workers.validate_scope = lambda *args: (_ for _ in ()).throw(Refused('PARENT_REQUEST', 'Cancelled request.'))
        else:
            # Launch new work from the original unchanged preferences while confirmation is pending.
            settings = read_json(tmp_path / 'settings.json'); settings.pop('daily_target')
            write_json(tmp_path / 'settings.json', settings)
            h.dispatch('role-b')
        return result
    code = {'settings': 'COMPANY_TRANSITION_STALE', 'company': 'COMPANY_SCOPE_STALE',
            'membership': 'PARENT_REQUEST', 'new-dispatch': 'COMPANY_TRANSITION_ACTIVE'}[drift]
    refused(code, lambda: h.workers.transition_apply(plan, authorize_transition=authorize))
    assert 'last_transition' not in owner(h)


def test_concurrent_preview_cas_and_tampered_plan_never_apply_twice(tmp_path, monkeypatch):
    h, _ = idle(tmp_path, monkeypatch)
    change(h)
    one = h.workers.transition_preview(KEY, choice='reuse')
    two = h.workers.transition_preview(KEY, choice='replace')
    tampered = dict(one, changed_paths=[])
    person = Person(h, one)
    refused('COMPANY_TRANSITION_STALE', lambda: h.workers.transition_apply(tampered, authorize_transition=person))
    assert not person.calls
    h.workers.transition_apply(one, authorize_transition=person)
    refused('COMPANY_TRANSITION_STALE', lambda: h.workers.transition_apply(two, authorize_transition=Person(h, two)))


def test_parent_verifier_holds_unclosed_durable_reservation_after_actor_finishes(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    h.workers.journal = lambda event: reserve_company(tmp_path, event['scope']) if event['event'] == 'dispatch' else h.events.append(event)
    records = []
    def action(context, application, **kwargs):
        records.append(h.dispatch())
        h.finish(records[0])
    queue = WorkerQueue(tmp_path, action_callback=action)
    assert queue.run([h.owned['role-a']], action='fill', current_request_id='opaque request / A?\nunchanged')['ok']
    assert owner(h)['active'] is None and company_reservations(tmp_path)[0]['state'] == 'active'
    change(h)
    plan = h.workers.transition_preview(KEY, choice='reuse')
    person = Person(h, plan)
    refused('PARENT_UNSETTLED', lambda: h.workers.transition_apply(plan, authorize_transition=person))
    assert 'last_transition' not in owner(h)
    close_company(tmp_path, records[0]['scope'])
    assert h.workers.transition_apply(plan, authorize_transition=person)['authorization']['plan_digest'] == plan['digest']


@pytest.mark.parametrize('after_commit', [False, True])
def test_transition_authorization_and_actor_have_one_commit_and_inspectable_lost_reply(
        tmp_path, monkeypatch, after_commit):
    h, _ = idle(tmp_path, monkeypatch)
    change(h)
    plan = h.workers.transition_preview(KEY, choice='replace')
    person = Person(h, plan)
    before = owner(h)
    real_write = company_workers.write_json
    def interrupted(path, data):
        if after_commit:
            real_write(path, data)
        raise OSError('Fixture interrupted atomic company update.')
    monkeypatch.setattr(company_workers, 'write_json', interrupted)
    with pytest.raises(OSError):
        h.workers.transition_apply(plan, authorize_transition=person)
    if after_commit:
        committed = owner(h)
        assert committed['epoch'] != before['epoch']
        assert committed['last_transition']['authorization'] == read_json(person.path)
        assert h.workers.transition_apply(plan, authorize_transition=person) == committed['last_transition']
        assert len(person.calls) == 1
    else:
        assert owner(h) == before and 'last_transition' not in owner(h)
    assert len(h.cli.calls) == 1


@pytest.mark.parametrize('field', ['epoch', 'semantic_preferences', 'actor_revision', 'state_path', 'retired_epochs'])
def test_malformed_new_actor_is_not_downgraded_to_legacy_or_replaced(tmp_path, monkeypatch, field):
    h, _ = idle(tmp_path, monkeypatch)
    corrupted = owner(h)
    corrupted[field] = None
    write_json(h.workers._file('companies', KEY), corrupted)
    refused('COMPANY_JOURNAL', lambda: h.workers.transition_preview(KEY, choice='replace'))
    assert len(h.cli.calls) == 1


def test_authorizer_failure_and_mutated_durable_receipt_are_typed(tmp_path, monkeypatch):
    h, _ = idle(tmp_path, monkeypatch)
    change(h)
    plan = h.workers.transition_preview(KEY, choice='reuse')
    before = owner(h)
    def unavailable(plan):
        raise RuntimeError('Fixture parent authority store unavailable.')
    refused('COMPANY_TRANSITION_AUTHORITY', lambda: h.workers.transition_apply(plan, authorize_transition=unavailable))
    assert owner(h) == before
    h.workers.transition_apply(plan, authorize_transition=Person(h, plan))
    damaged = owner(h)
    damaged['last_transition']['authorization']['choice'] = 'replace'
    write_json(h.workers._file('companies', KEY), damaged)
    refused('COMPANY_JOURNAL', lambda: h.workers.transition_apply(plan, authorize_transition=Person(h, plan)))


@pytest.mark.parametrize('settings_change', ['count', 'materials'])
def test_captured_semantic_snapshot_does_not_reintroduce_admission_or_receipt_noise(
        tmp_path, monkeypatch, settings_change):
    h = Harness(tmp_path, monkeypatch)
    if settings_change == 'materials':
        change(h, 'application_materials', {'resume': {'mode': 'ready', 'evidence': {'attempt': 'first'}}})
    first = h.dispatch(); h.finish(first)
    settings = read_json(tmp_path / 'settings.json')
    if settings_change == 'count':
        settings['roles']['worker']['count'] = 0
    else:
        settings['application_materials']['resume']['evidence'] = {'attempt': 'second'}
    write_json(tmp_path / 'settings.json', settings)
    plan = h.workers.transition_preview(KEY, choice='reuse')
    assert plan['changed_paths'] == [] and plan['from_preferences'] == plan['to_preferences']
    if settings_change == 'count':
        refused('ROLE_DISABLED', lambda: h.dispatch('role-b'))
    else:
        assert h.dispatch('role-b')['state'] == 'queued'


@pytest.mark.parametrize('app', ['codex', 'claude'])
@pytest.mark.parametrize('choice', ['reuse', 'replace'])
@pytest.mark.parametrize('reconcile', ['ordinary', 'recovery'])
def test_real_external_cli_late_metadata_is_epoch_owned_after_transition_and_new_role(
        tmp_path, monkeypatch, app, choice, reconcile):
    h = Harness(tmp_path, monkeypatch, app)
    ask = tmp_path / 'stock-shaped-ask.py'
    shutil.copyfile(FIXTURE, ask)
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    ready_read, ready_write = os.pipe()
    release_read, release_write = os.pipe()
    calls, results = [], []
    second_thread = None
    def runner(argv, **kwargs):
        assert kwargs == dict(text=True, capture_output=True)
        calls.append(deepcopy(argv))
        if len(calls) == 1:
            env = dict(os.environ, COMPANY_FIXTURE_READY_FD=str(ready_write), COMPANY_FIXTURE_RELEASE_FD=str(release_read))
            return subprocess.run(argv, **kwargs, env=env, pass_fds=(ready_write, release_read))
        return subprocess.run(argv, **kwargs)
    h.workers.agents = Agents(h.settings, root=tmp_path, message_runner=runner)
    thread = Thread(target=lambda: results.append(h.dispatch()))
    thread.start()
    try:
        assert select.select([ready_read], [], [], 10)[0], 'External CLI did not reach its metadata gate.'
        assert os.read(ready_read, 5) == b'ready'
        first = read_json(next((tmp_path / '.private/company-workers/dispatches').glob('*.json')))
        before = owner(h)
        old_path = h.workers._agent_path(before)
        assert not old_path.exists()  # Actual external process has not written metadata yet.
        if reconcile == 'recovery':
            change(h)
            h.actual[first['scope']['dispatch_id']] = dict(id='role-a', state='filled', actual_receipt='guarded-work')
            assert h.workers.recover_result(first['scope'], {}, verify_recovery=h.verify)['verified'] is True
        else:
            assert h.finish(first)['verified'] is True
        change(h)
        plan = h.workers.transition_preview(KEY, choice=choice)
        h.workers.transition_apply(plan, authorize_transition=Person(h, plan))
        if choice == 'reuse':
            # The next same-epoch role waits on Agents' SAME named-message lock.
            admitted = Event()
            original_journal = h.workers.journal
            def journal(event):
                original_journal(event)
                if event['event'] == 'dispatch' and event['scope']['application_id'] == 'role-b':
                    admitted.set()
            h.workers.journal = journal
            second_results = []
            second_thread = Thread(target=lambda: second_results.append(h.dispatch('role-b')))
            second_thread.start()
            assert admitted.wait(5)
        else:
            second_results = [h.dispatch('role-b')]
        newer = owner(h)
        new_active = newer['active']
        assert new_active and new_active != first['scope']['dispatch_id']
        os.write(release_write, b'1')
        thread.join(10)
        assert not thread.is_alive()
        if choice == 'reuse':
            second_thread.join(10)
            assert not second_thread.is_alive()
        assert results[0]['verified'] is True and results[0]['state'] == 'completed'
        assert second_results[0]['state'] == 'queued'
        current = owner(h)
        assert current['active'] == new_active and len(calls) == 2
        old_session = read_json(old_path)['session']
        if choice == 'replace':
            assert current['session'] != old_session
            assert current['retired_epochs'][before['epoch']]['session'] == old_session
            assert '--start' in calls[1] and current['state_path'] != before['state_path']
        else:
            assert current['session'] == old_session
            assert '--session' in calls[1] and '--start' not in calls[1]
        binding = read_json(h.workers._file('sessions', [app, old_session]))
        assert binding == {'company_key': KEY, 'actor_epoch': before['epoch']}
        refused('COMPANY_SCOPE_INACTIVE', lambda: h.workers.scope(first['scope']['dispatch_id']))
    finally:
        if thread.is_alive():
            os.write(release_write, b'1')
            thread.join(10)
        if second_thread is not None and second_thread.is_alive():
            second_thread.join(10)
        for fd in (ready_read, ready_write, release_read, release_write):
            os.close(fd)
