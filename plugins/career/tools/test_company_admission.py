"""Real queue leases and durable company reservations, without agent/site actions."""
if __package__:
    from . import environment
else:
    import environment

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
import uuid

import pytest

from runtime import Refused, write_json
from worker_queue import WorkerQueue, _Admission, reserve_company, close_company, company_reservations


def row(name='one', site='site-one', company='owned:company/A'):
    return dict(id=name, site=site, company_key=company)


def scope(application):
    return dict(dispatch_id=str(uuid.uuid4()), current_request_id='opaque / request?\nunchanged',
                application_id=application['id'], action='fill', company_key=application['company_key'],
                company_revision='revision-A', site=application['site'], selection={'captured': 'original'})


def settings(count=3, per_site=1):
    return {'roles': {'worker': dict(count=count, per_site=per_site)}}


def saved(root, application=None, *, policy=None):
    application = application or row()
    original = scope(application)
    receipts = []
    def action(*args, **kwargs):
        receipts.append(reserve_company(root, original))
    assert WorkerQueue(root, settings=policy or settings(), action_callback=action).run([application], action='fill', current_request_id=original['current_request_id'])['ok']
    return original, receipts[0]


def refused(operation):
    with pytest.raises(Refused) as error:
        operation()
    assert error.value.code == 'WORKER_ADMISSION'


def test_inventory_is_readonly_empty_or_exact_active_and_closed(tmp_path):
    root = tmp_path / 'absent-workspace'
    assert company_reservations(root) == [] and not root.exists()
    original, record = saved(root)
    assert company_reservations(root) == [record]
    assert record['scope'] == original and record['policy'] == {'count': 3, 'per_site': 1}
    listing = company_reservations(root)
    listing[0]['scope']['current_request_id'] = 'tampered'
    assert company_reservations(root) == [record]
    closed = close_company(root, original)
    assert closed['state'] == 'closed' and closed['scope'] == original
    assert close_company(root, original) == closed
    assert company_reservations(root) == [closed]
    refused(lambda: reserve_company(root, original))


def test_same_company_serializes_across_sites_while_other_company_runs(tmp_path):
    first, other, release, second = Event(), Event(), Event(), Event()
    rows = [row('a', 'one'), row('b', 'two'), row('c', 'three', 'owned:company/B')]
    def action(context, application, **kwargs):
        if application['id'] == 'a':
            first.set()
            assert release.wait(5)
        elif application['id'] == 'b':
            second.set()
        else:
            other.set()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(WorkerQueue(tmp_path, action_callback=action).run, rows, action='fill')
        try:
            assert first.wait(3) and other.wait(3)
            assert not second.wait(.15)
        finally:
            release.set()
        assert future.result(timeout=5)['ok']
    assert second.is_set()


def test_matching_live_slot_and_reservation_count_once_globally_and_per_site(tmp_path):
    both = Event()
    rows = [row('a'), row('b', company='owned:company/B')]
    original = scope(rows[0])
    def action(context, application, **kwargs):
        if application['id'] == 'a':
            one = reserve_company(tmp_path, original)
            assert reserve_company(tmp_path, original) == one
            assert both.wait(3), 'Live FD plus matching reservation double-counted capacity.'
            close_company(tmp_path, original)
        else:
            both.set()
    assert WorkerQueue(tmp_path, settings=settings(2, 2), action_callback=action).run(rows, action='fill', current_request_id=original['current_request_id'])['ok']
    assert both.is_set()


def test_closed_reservation_still_counts_live_fd_until_callback_finishes(tmp_path):
    closed, release = Event(), Event()
    original = scope(row())
    def action(*args, **kwargs):
        reserve_company(tmp_path, original)
        close_company(tmp_path, original)
        closed.set()
        assert release.wait(5)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(WorkerQueue(tmp_path, settings=settings(1), action_callback=action).run, [row()], action='fill', current_request_id=original['current_request_id'])
        try:
            assert closed.wait(3)
            assert _Admission(tmp_path, 1, 1).acquire('different', 'owned:company/B') is None
        finally:
            release.set()
        assert future.result(timeout=5)['ok']
    lease = _Admission(tmp_path, 1, 1).acquire('different', 'owned:company/B')
    assert lease is not None
    lease.close()


def test_durable_global_site_company_limits_and_policy_barrier_after_fd_exit(tmp_path):
    original, record = saved(tmp_path)
    admission = _Admission(tmp_path, 3, 1)
    assert admission.acquire('site-one', 'owned:company/B') is None
    assert admission.acquire('different', 'owned:company/A') is None
    assert _Admission(tmp_path, 2, None).acquire('different', 'owned:company/B') is None
    lease = admission.acquire('different', 'owned:company/B')
    assert lease is not None
    lease.close()
    second, _ = saved(tmp_path, row('two', 'two', 'owned:company/B'))
    third, _ = saved(tmp_path, row('three', 'three', 'owned:company/C'))
    assert admission.acquire('four', 'owned:company/D') is None
    close_company(tmp_path, second)
    lease = admission.acquire('four', 'owned:company/D')
    assert lease is not None
    lease.close()
    close_company(tmp_path, original)
    close_company(tmp_path, third)
    lease = _Admission(tmp_path, 2, None).acquire('four', 'owned:company/D')
    assert lease is not None
    lease.close()


@pytest.mark.parametrize('crash', [False, True])
def test_reservation_survives_parent_fd_exit_and_close_in_another_process_releases(tmp_path, crash):
    child = '''
import environment
import json,sys
from worker_queue import WorkerQueue,reserve_company
row={'id':'child','site':'one','company_key':'explicit-company'}
scope={'dispatch_id':'child-dispatch','current_request_id':'request / opaque','application_id':'child','action':'fill','company_key':'explicit-company','company_revision':'v1','site':'one','selection':{}}
def action(*args,**kwargs):
 reserve_company(sys.argv[1],scope)
 print(json.dumps(scope),flush=True)
 sys.stdin.readline()
WorkerQueue(sys.argv[1],settings={'roles':{'worker':{'count':1}}},action_callback=action).run([row],action='fill',current_request_id=scope['current_request_id'])
'''
    process = subprocess.Popen([sys.executable, '-c', child, str(tmp_path)], cwd=Path(__file__).parent,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            original = json.loads(executor.submit(process.stdout.readline).result(timeout=5))
        if crash:
            process.kill()
        else:
            process.stdin.write('finish\n'); process.stdin.flush()
        assert process.wait(timeout=5) == (-9 if crash else 0)
        assert _Admission(tmp_path, 1, 1).acquire('two', 'another-company') is None
        # The inventory carries the original scope without assuming the agent stopped.
        assert company_reservations(tmp_path)[0]['scope'] == original
        close_company(tmp_path, original)
        lease = _Admission(tmp_path, 1, 1).acquire('two', 'another-company')
        assert lease is not None
        lease.close()
    finally:
        if process.poll() is None:
            process.kill(); process.wait(timeout=5)
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()


def test_reservation_policy_comes_from_owned_lease_not_changed_settings_or_scope(tmp_path):
    original = scope(row())
    def action(*args, **kwargs):
        write_json(tmp_path / 'settings.json', settings(7, None))
        record = reserve_company(tmp_path, original)
        assert record['policy'] == {'count': 3, 'per_site': 1}
        assert record['scope'] == original
    assert WorkerQueue(tmp_path, action_callback=action).run([row()], action='fill', current_request_id=original['current_request_id'])['ok']
    assert _Admission(tmp_path, 7, None).acquire('other', 'owned:company/B') is None
    close_company(tmp_path, original)


def test_pause_new_admission_keeps_reservation_until_actual_parent_close(tmp_path):
    original, record = saved(tmp_path)
    write_json(tmp_path / 'settings.json', settings(0))
    with pytest.raises(Refused) as error:
        WorkerQueue(tmp_path, action_callback=lambda *a, **kw: pytest.fail('Paused')).run([row('new')], action='fill')
    assert error.value.code == 'ROLE_DISABLED'
    assert company_reservations(tmp_path) == [record]
    assert close_company(tmp_path, original)['state'] == 'closed'


def test_reserve_requires_matching_company_site_scope_and_single_dispatch_per_live_lease(tmp_path):
    original = scope(row())
    refused(lambda: reserve_company(tmp_path, original))
    def action(*args, **kwargs):
        refused(lambda: reserve_company(tmp_path, dict(original, company_key='other-company')))
        refused(lambda: reserve_company(tmp_path, dict(original, site='other-site')))
        refused(lambda: reserve_company(tmp_path, dict(original, current_request_id='other-request')))
        refused(lambda: reserve_company(tmp_path, dict(original, application_id='other-application')))
        refused(lambda: reserve_company(tmp_path, dict(original, action='submit')))
        refused(lambda: reserve_company(tmp_path / 'other-workspace', original))
        record = reserve_company(tmp_path, original)
        refused(lambda: reserve_company(tmp_path, dict(original, dispatch_id='another-dispatch')))
        refused(lambda: close_company(tmp_path, dict(original, current_request_id='wrong-request')))
        assert company_reservations(tmp_path) == [record]
        close_company(tmp_path, original)
    assert WorkerQueue(tmp_path, action_callback=action).run([row()], action='fill', current_request_id=original['current_request_id'])['ok']


@pytest.mark.parametrize('damage', ['policy', 'scope', 'token', 'state', 'filename', 'closed-opaque'])
def test_invalid_reservations_hold_instead_of_guessing_legacy_or_freeing_capacity(tmp_path, damage):
    original, record = saved(tmp_path)
    path = tmp_path / '.private/company-admission' / (original['dispatch_id'] + '.json')
    if damage == 'policy':
        record['policy']['count'] = 0
    elif damage == 'scope':
        record['scope'].pop('current_request_id')
    elif damage == 'token':
        record['slot_token'] = 'legacy-opaque-token'
    elif damage == 'state':
        record['state'] = 'uncertain'
    elif damage == 'filename':
        path = path.rename(path.with_name('wrong-name.json'))
    else:
        record = {'version': 1, 'state': 'closed', 'legacy': 'opaque'}
    write_json(path, record)
    refused(lambda: company_reservations(tmp_path))
    refused(lambda: _Admission(tmp_path, 3, 1).acquire('other', 'other-company'))


@pytest.mark.parametrize('mismatch', ['policy', 'company_key', 'site'])
def test_live_and_durable_token_match_must_also_match_ownership_and_policy(tmp_path, mismatch):
    original = scope(row())
    def action(*args, **kwargs):
        record = reserve_company(tmp_path, original)
        damaged = deepcopy(record)
        if mismatch == 'policy':
            damaged['policy']['count'] = 4
        else:
            damaged['scope'][mismatch] = 'different-owned-value'
        path = tmp_path / '.private/company-admission' / (original['dispatch_id'] + '.json')
        write_json(path, damaged)
        refused(lambda: _Admission(tmp_path, 3, 1).acquire('other', 'other-company'))
        write_json(path, record)
        close_company(tmp_path, original)
    assert WorkerQueue(tmp_path, action_callback=action).run([row()], action='fill', current_request_id=original['current_request_id'])['ok']


def test_inventory_and_scanner_refuse_symlink_record_or_directory(tmp_path):
    original, record = saved(tmp_path)
    directory = tmp_path / '.private/company-admission'
    path = directory / (original['dispatch_id'] + '.json')
    outside = tmp_path / 'outside.json'
    path.rename(outside)
    path.symlink_to(outside)
    refused(lambda: company_reservations(tmp_path))
    path.unlink()
    outside.rename(path)
    moved = tmp_path / 'outside-directory'
    directory.rename(moved)
    directory.symlink_to(moved, target_is_directory=True)
    refused(lambda: company_reservations(tmp_path))
    refused(lambda: _Admission(tmp_path, 3, 1).acquire('other', 'other-company'))


def test_nonregular_reservation_refuses_without_waiting_for_a_fifo_writer(tmp_path):
    original, record = saved(tmp_path)
    path = tmp_path / '.private/company-admission' / (original['dispatch_id'] + '.json')
    path.unlink()
    os.mkfifo(path)
    refused(lambda: company_reservations(tmp_path))
    refused(lambda: _Admission(tmp_path, 3, 1).acquire('other', 'other-company'))


def test_waiting_durable_owner_cancellation_never_constructs_or_replays(tmp_path):
    original, record = saved(tmp_path, policy=settings(1))
    cancel, entered, started = Event(), Event(), Event()
    def forbidden(*args, **kwargs):
        entered.set()
        pytest.fail('Cancelled work cannot create a workflow or replay an action.')
    def run():
        started.set()
        return WorkerQueue(tmp_path, settings=settings(1), action_callback=forbidden,
            workflow_factory=forbidden).run([row('new', 'two', 'owned:company/B')], action='fill', cancel_event=cancel)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(run)
        assert started.wait(3)
        try:
            assert not entered.wait(.15)
        finally:
            cancel.set()
        result = future.result(timeout=3)
    assert result['applications'][0]['state'] == 'cancelled'
    assert company_reservations(tmp_path) == [record]
    close_company(tmp_path, original)
