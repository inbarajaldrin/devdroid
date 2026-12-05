"""Deterministic fixture callbacks exercise worker isolation and scheduling."""
if __package__:
    from . import environment
else:
    import environment

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from threading import Event, Lock

import pytest

from runtime import Refused
from worker_queue import WorkerQueue


def jobs(*sites):
    return [{'id': 'application-' + str(i), 'site': site, 'nested': {'original': True}}
            for i, site in enumerate(sites)]


def test_three_parallel_workers_skip_busy_site_and_preserve_opaque_request(tmp_path):
    three_started, guard = Event(), Lock()
    active, maximum, seen, contexts = Counter(), Counter(), [], []
    original = jobs('one', 'one', 'two', 'three')
    request = object()
    def factory(application):
        context = object()
        with guard:
            contexts.append(context)
        return context
    def callback(workflow, application, *, action, current_request_id, cancel_event):
        assert action == 'fill' and current_request_id is request
        with guard:
            active['total'] += 1
            active[application['site']] += 1
            for key, count in active.items():
                maximum[key] = max(maximum[key], count)
            seen.append(application['id'])
            if active['total'] == 3:
                three_started.set()
        assert three_started.wait(3), 'Queue must dispatch eligible sites instead of blocking behind a busy site'
        application['nested']['original'] = False
        with guard:
            active['total'] -= 1
            active[application['site']] -= 1
        return workflow is not None
    result = WorkerQueue(tmp_path, workflow_factory=factory, action_callback=callback).run(
        original, action='fill', current_request_id=request)
    assert result['ok'] and maximum['total'] == 3
    assert maximum['one'] == maximum['two'] == maximum['three'] == 1
    assert [row['id'] for row in result['applications']] == [row['id'] for row in original]
    assert set(seen[:3]) == {'application-0', 'application-2', 'application-3'}
    assert len({id(context) for context in contexts}) == 4
    assert all(row['nested']['original'] for row in original)


@pytest.mark.parametrize('per_site', [2, None])
def test_user_may_raise_or_remove_same_site_limit(tmp_path, per_site):
    both = Event()
    count, guard = [], Lock()
    def callback(*args, **kwargs):
        with guard:
            count.append(True)
            if len(count) == 2:
                both.set()
        assert both.wait(3)
    queue = WorkerQueue(tmp_path, action_callback=callback,
                        settings={'roles': {'worker': {'count': 2, 'per_site': per_site}}})
    assert queue.run(jobs('one', 'one'), action='fill')['ok']


def test_failure_is_isolated_sanitized_and_other_workers_finish(tmp_path):
    def callback(context, application, **kwargs):
        if application['id'] == 'application-0':
            raise RuntimeError('PRIVATE CONTENT MUST NOT ESCAPE')
        return application['id']
    result = WorkerQueue(tmp_path, action_callback=callback).run(jobs('one', 'two'), action='fill')
    assert not result['ok']
    assert [row['state'] for row in result['applications']] == ['failed', 'completed']
    assert 'PRIVATE CONTENT' not in str(result)


def test_cancellation_does_not_start_pending_work(tmp_path):
    calls = []
    queue = None
    def callback(context, application, *, cancel_event, **kwargs):
        calls.append(application['id'])
        queue.cancel()
        assert cancel_event.is_set()
    queue = WorkerQueue(tmp_path, action_callback=callback, settings={'roles': {'worker': {'count': 1}}})
    result = queue.run(jobs('one', 'one', 'two'), action='fill')
    assert calls == ['application-0']
    assert [row['state'] for row in result['applications']] == ['completed', 'cancelled', 'cancelled']


def test_external_precancel_does_not_create_workflow(tmp_path):
    cancelled = Event()
    cancelled.set()
    def forbidden(*args, **kwargs):
        pytest.fail('Cancelled work must not launch a workflow or agent')
    result = WorkerQueue(tmp_path, workflow_factory=forbidden, action_callback=forbidden).run(
        jobs('one'), action='submit', current_request_id=None, cancel_event=cancelled)
    assert result['applications'][0]['state'] == 'cancelled'


def test_shared_workflow_context_is_refused(tmp_path):
    shared = object()
    result = WorkerQueue(tmp_path, workflow_factory=lambda app: shared, action_callback=lambda *a, **k: {}).run(
        jobs('one', 'one'), action='fill')
    assert result['applications'][1]['error']['code'] == 'WORKER_CONTEXT'


@pytest.mark.parametrize('applications', [[{'id': 'a'}], [{'id': 'a', 'site': ''}],
    [{'id': 'a', 'site': 'one'}, {'id': 'a', 'site': 'two'}]])
def test_invalid_application_batch_refuses_before_actions(tmp_path, applications):
    with pytest.raises(Refused) as error:
        WorkerQueue(tmp_path, action_callback=lambda *a, **k: pytest.fail('Invalid batch')).run(applications, action='fill')
    assert error.value.code == 'WORKER_APPLICATION'


def test_queue_does_not_invent_submit_authority(tmp_path):
    observed = []
    def callback(context, application, *, current_request_id, **kwargs):
        observed.append(current_request_id)
        raise Refused('CURRENT_REQUEST_REQUIRED', 'The workflow requires the current user request.')
    result = WorkerQueue(tmp_path, action_callback=callback).run(jobs('one'), action='submit')
    assert observed == [None]
    assert result['applications'][0]['error']['code'] == 'CURRENT_REQUEST_REQUIRED'


@pytest.mark.parametrize('count,first_site,second_site', [(1, 'one', 'two'), (2, 'one', 'one')])
def test_independent_request_queues_share_workspace_limits(tmp_path, count, first_site, second_site):
    started, release, forbidden = Event(), Event(), Event()
    settings = {'roles': {'worker': {'count': count, 'per_site': 1}}}
    def first(*args, **kwargs):
        started.set()
        assert release.wait(5)
    def second(*args, **kwargs):
        forbidden.set()
    with ThreadPoolExecutor(max_workers=2) as requests:
        a = requests.submit(WorkerQueue(tmp_path, settings=settings, action_callback=first).run,
                            jobs(first_site), action='fill')
        assert started.wait(3)
        b = requests.submit(WorkerQueue(tmp_path, settings=settings, action_callback=second).run,
                            jobs(second_site), action='fill')
        try:
            assert not forbidden.wait(.25), 'Another request bypassed the workspace worker/site limit'
        finally:
            release.set()
        assert a.result(timeout=5)['ok'] and b.result(timeout=5)['ok']
    assert forbidden.is_set()


@pytest.mark.parametrize('per_site', [2, None])
def test_independent_queues_can_use_configured_parallel_same_site_slots(tmp_path, per_site):
    both, guard = Event(), Lock()
    seen = []
    def callback(*args, **kwargs):
        with guard:
            seen.append(True)
            if len(seen) == 2:
                both.set()
        assert both.wait(3)
    settings = {'roles': {'worker': {'count': 2, 'per_site': per_site}}}
    with ThreadPoolExecutor(max_workers=2) as requests:
        futures = [requests.submit(WorkerQueue(tmp_path, settings=settings, action_callback=callback).run,
                                   jobs('same'), action='fill') for _ in range(2)]
        assert all(future.result(timeout=5)['ok'] for future in futures)


def test_waiting_request_cancels_before_factory_or_action(tmp_path):
    started, release, cancelled = Event(), Event(), Event()
    def first(*args, **kwargs):
        started.set()
        assert release.wait(5)
    def forbidden(*args, **kwargs):
        pytest.fail('Cancelled admission must not create a context or call an action')
    settings = {'roles': {'worker': {'count': 1}}}
    with ThreadPoolExecutor(max_workers=2) as requests:
        a = requests.submit(WorkerQueue(tmp_path, settings=settings, action_callback=first).run,
                            jobs('one'), action='fill')
        assert started.wait(3)
        b = requests.submit(WorkerQueue(tmp_path, settings=settings, action_callback=forbidden,
                            workflow_factory=forbidden).run, jobs('two'), action='fill', cancel_event=cancelled)
        cancelled.set()
        try:
            assert b.result(timeout=3)['applications'][0]['state'] == 'cancelled'
        finally:
            release.set()
        assert a.result(timeout=3)['ok']


def test_changed_policy_waits_for_existing_owners_then_uses_new_limits(tmp_path):
    started, release, second = Event(), Event(), Event()
    def first(*args, **kwargs):
        started.set()
        assert release.wait(5)
    def next_callback(*args, **kwargs):
        second.set()
    with ThreadPoolExecutor(max_workers=2) as requests:
        a = requests.submit(WorkerQueue(tmp_path, action_callback=first,
                            settings={'roles': {'worker': {'count': 3, 'per_site': 1}}}).run,
                            jobs('one'), action='fill')
        assert started.wait(3)
        b = requests.submit(WorkerQueue(tmp_path, action_callback=next_callback,
                            settings={'roles': {'worker': {'count': 2, 'per_site': None}}}).run,
                            jobs('two'), action='fill')
        try:
            assert not second.wait(.2)
        finally:
            release.set()
        assert a.result(timeout=5)['ok']
        assert b.result(timeout=5)['policy'] == {'count': 2, 'per_site': None}
    assert second.is_set()


@pytest.mark.parametrize('crash', [False, True])
def test_separate_processes_share_slots_and_exit_releases_without_replaying_work(tmp_path, crash):
    child = """
import environment
import sys
from worker_queue import WorkerQueue
def action(*args, **kwargs):
    print('admitted', flush=True)
    sys.stdin.readline()
WorkerQueue(sys.argv[1], settings={'roles': {'worker': {'count': 1}}},
            action_callback=action).run([{'id': 'other-request', 'site': 'one'}], action='fill')
"""
    process = subprocess.Popen([sys.executable, '-c', child, str(tmp_path)],
        cwd=Path(__file__).parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    entered = Event()
    try:
        with ThreadPoolExecutor(max_workers=2) as requests:
            assert requests.submit(process.stdout.readline).result(timeout=5).strip() == 'admitted'
            future = requests.submit(WorkerQueue(tmp_path, action_callback=lambda *a, **k: entered.set(),
                settings={'roles': {'worker': {'count': 1}}}).run, jobs('two'), action='fill')
            try:
                assert not entered.wait(.2), 'A separate CLI request bypassed an active workspace owner'
            finally:
                if crash:
                    process.kill()
                else:
                    process.stdin.write('finish\n'); process.stdin.flush()
                process.wait(timeout=5)
            assert future.result(timeout=5)['ok']
        assert entered.is_set()
    finally:
        if process.poll() is None:
            process.kill(); process.wait(timeout=5)
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()


@pytest.mark.parametrize('pause', [{'count': 0}, {'enabled': False}])
def test_live_pause_holds_pending_without_killing_active_or_creating_more_contexts(tmp_path, pause):
    from roles import RoleCatalog
    from runtime import write_json

    write_json(tmp_path / 'settings.json', {'roles': {'worker': dict(app='codex', model='explicit-fixture',
        reasoning_effort='high', count=1, per_site=1)}})
    updated, release, forbidden = Event(), Event(), Event()
    contexts, calls = [], []
    def factory(application):
        contexts.append(application['id'])
        return object()
    def callback(context, application, *, cancel_event, **kwargs):
        calls.append(application['id'])
        if application['id'] != 'application-0':
            forbidden.set()
            return
        RoleCatalog(tmp_path).configure('worker', pause, confirmed=True)
        updated.set()
        assert release.wait(5)
        assert not cancel_event.is_set(), 'A role pause must not cancel already active work.'
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(WorkerQueue(tmp_path, action_callback=callback, workflow_factory=factory).run,
                                 jobs('one', 'two', 'three'), action='fill')
        try:
            assert updated.wait(3)
            assert not forbidden.wait(.15)
        finally:
            release.set()
        result = future.result(timeout=5)
    assert calls == contexts == ['application-0']
    assert [item['state'] for item in result['applications']] == ['completed', 'held', 'held']
    assert all(item['error']['code'] == 'ROLE_DISABLED' for item in result['applications'][1:])
    assert not result['ok'] and result['policy']['count'] == pause.get('count', 1)


@pytest.mark.parametrize('initial,change,sites', [
    ({'count': 1, 'per_site': 1}, {'count': 2}, ('one', 'two', 'three')),
    ({'count': 2, 'per_site': 1}, {'per_site': 2}, ('one', 'one', 'one')),
    ({'count': 1, 'per_site': 1}, {'count': 2, 'per_site': None}, ('one', 'one', 'one')),
])
def test_live_positive_policy_drains_old_phase_then_uses_real_new_parallel_capacity(tmp_path, initial, change, sites):
    from roles import RoleCatalog
    from runtime import write_json

    write_json(tmp_path / 'settings.json', {'roles': {'worker': dict(app='codex', model='explicit-fixture',
        reasoning_effort='high', **initial)}})
    changed, release, old_finished, both = Event(), Event(), Event(), Event()
    starts, guard = [], Lock()
    def callback(context, application, **kwargs):
        if application['id'] == 'application-0':
            RoleCatalog(tmp_path).configure('worker', change, confirmed=True)
            changed.set()
            assert release.wait(5)
            old_finished.set()
        else:
            assert old_finished.is_set(), 'New policy admitted work before the old owner finished.'
            with guard:
                starts.append(application['id'])
                if len(starts) == 2:
                    both.set()
            assert both.wait(3), 'The new executor/site capacity was not applied to pending work.'
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(WorkerQueue(tmp_path, action_callback=callback).run, jobs(*sites), action='fill')
        try:
            assert changed.wait(3)
            assert not both.wait(.15) and not starts
        finally:
            release.set()
        result = future.result(timeout=5)
    assert result['ok'] and both.is_set()
    assert result['policy'] == {**initial, **change}


def test_live_policy_refresh_preserves_other_request_durable_barrier(tmp_path):
    from roles import RoleCatalog
    from runtime import write_json
    from test_company_admission import saved, row, settings
    from worker_queue import close_company, company_reservations

    original, reservation = saved(tmp_path, row('other-request', 'elsewhere', 'other-company'), policy=settings(2, 1))
    write_json(tmp_path / 'settings.json', {'roles': {'worker': dict(app='codex', model='explicit-fixture',
        reasoning_effort='high', count=2, per_site=1)}})
    changed, first_finished, both = Event(), Event(), Event()
    starts, guard = [], Lock()
    def callback(context, application, **kwargs):
        if application['id'] == 'application-0':
            RoleCatalog(tmp_path).configure('worker', {'count': 3, 'per_site': 2}, confirmed=True)
            changed.set()
            first_finished.set()
        else:
            with guard:
                starts.append(application['id'])
                if len(starts) == 2:
                    both.set()
            assert both.wait(3)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(WorkerQueue(tmp_path, action_callback=callback).run,
                                 jobs('one', 'one', 'one'), action='fill')
        assert changed.wait(3) and first_finished.wait(3)
        try:
            assert not both.wait(.15) and not starts
            assert company_reservations(tmp_path) == [reservation]
        finally:
            close_company(tmp_path, original)
        result = future.result(timeout=5)
    assert result['ok'] and both.is_set() and result['policy'] == {'count': 3, 'per_site': 2}


@pytest.mark.parametrize('pause', [True, False])
def test_live_queue_change_uses_real_company_transport_without_new_company_identity(tmp_path, monkeypatch, pause):
    from roles import RoleCatalog
    from runtime import write_json
    from test_company_workers import Harness

    h = Harness(tmp_path, monkeypatch)
    settings = h.settings
    settings['roles']['worker'].update(count=1, per_site=1)
    write_json(tmp_path / 'settings.json', settings)
    receipts, guard = {}, Lock()
    def callback(context, application, *, action, current_request_id, **kwargs):
        dispatched = h.workers.dispatch(application, action=action, current_request_id=current_request_id)
        if application['id'] == 'role-a':
            RoleCatalog(tmp_path).configure('worker', {'count': 0} if pause else {'count': 2, 'per_site': 2}, confirmed=True)
        final = h.finish(dispatched)
        with guard:
            receipts[application['id']] = dispatched
        return final
    result = WorkerQueue(tmp_path, action_callback=callback).run(
        [h.owned['role-a'], h.owned['role-b'], h.owned['role-c']], action='fill', current_request_id='queue-opaque-request')
    if pause:
        assert [item['state'] for item in result['applications']] == ['completed', 'held', 'held']
        assert len(h.cli.calls) == 1 and set(receipts) == {'role-a'}
    else:
        assert result['ok'] and len(h.cli.calls) == 3
        assert receipts['role-a']['transport']['session'] == receipts['role-b']['transport']['session']
        assert receipts['role-a']['scope']['selection']['choices']['editable_settings']['count'] == 1
        assert receipts['role-b']['scope']['selection']['choices']['editable_settings']['count'] == 2
        assert sum('--start' in call['argv'] for call in h.cli.calls) == 2  # One per explicit company.
