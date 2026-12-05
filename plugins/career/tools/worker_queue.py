"""Application-isolated worker scheduling; authority belongs to the action callback."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import ExitStack
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import stat
from threading import Event, Lock

from roles import RoleCatalog
from runtime import Refused, assert_writable, locked


class _Admission:
    """Workspace slots held until the last owning descriptor closes.

    Slot metadata describes a currently locked owner only. Unlocked slots are
    reusable; their old metadata is never evidence that a worker is running.
    Exec does not inherit slots. A callback's fork-only descendant can retain
    its inherited descriptor until it exits, conservatively retaining capacity.
    """
    def __init__(self, root, count, per_site):
        root = Path(root).resolve()
        self.directory = root / '.private/worker-slots'
        if ((root / '.private').is_symlink() or self.directory.is_symlink() or
                not self.directory.resolve().is_relative_to(root)):
            raise Refused('WORKER_SLOTS', 'Worker admission must stay inside its workspace.')
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if (self.directory / '.workflow.lock').is_symlink():
            raise Refused('WORKER_SLOTS', 'Worker admission lock must be a local file.')
        self.policy = dict(count=count, per_site=per_site)

    def _open(self, path):
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise Refused('WORKER_SLOTS', 'Worker admission slots must be writable local files.') from error
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise Refused('WORKER_SLOTS', 'Worker admission slots must be regular files.')
        return os.fdopen(fd, 'r+')

    def acquire(self, site):
        """Return an owned open slot, or None while another worker holds capacity."""
        try:
            with locked(self.directory, blocking=False), ExitStack() as files:
                active, free, indices = [], None, set()
                for path in sorted(self.directory.glob('slot-*.json')):
                    try:
                        index = int(path.stem.removeprefix('slot-'))
                        if index < 0 or path.name != f'slot-{index}.json':
                            raise ValueError()
                    except ValueError as error:
                        raise Refused('WORKER_SLOTS', 'Preserve and repair malformed worker slots.') from error
                    indices.add(index)
                    stream = files.enter_context(self._open(path))
                    try:
                        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        try:
                            owner = json.load(stream)
                        except (ValueError, OSError) as error:
                            raise Refused('WORKER_SLOTS', 'An active worker slot is unreadable.') from error
                        if (not isinstance(owner, dict) or set(owner) != {'version', 'site', 'count', 'per_site'} or
                                type(owner.get('version')) is not int or owner['version'] != 1 or
                                not isinstance(owner.get('site'), str) or not owner['site'].strip() or
                                type(owner.get('count')) is not int or owner['count'] < 1 or
                                (owner.get('per_site') is not None and
                                 (type(owner['per_site']) is not int or owner['per_site'] < 1))):
                            raise Refused('WORKER_SLOTS', 'An active worker slot has invalid scheduling data.')
                        active.append(owner)
                    else:
                        if free is None:
                            free = path
                # A changed configuration takes effect after current owners finish,
                # rather than combining incompatible limits in overlapping queues.
                if (any(any(owner.get(key) != value for key, value in self.policy.items()) for owner in active) or
                        len(active) >= self.policy['count'] or
                        (self.policy['per_site'] is not None and
                         sum(owner['site'] == site for owner in active) >= self.policy['per_site'])):
                    return None
                if free is None:
                    index = 0
                    while index in indices:
                        index += 1
                    free = self.directory / f'slot-{index}.json'
                # ExitStack releases scan locks before the separate owner is opened.
                # The admission gate remains locked throughout this handoff.
                files.close()
                owner = self._open(free)
                try:
                    fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    owner.seek(0)
                    owner.truncate()
                    json.dump(dict(version=1, site=site, **self.policy), owner)
                    owner.flush()
                    return owner
                except BaseException:
                    owner.close()
                    raise
        except Refused as error:
            if error.code == 'BUSY':
                return None
            raise


class WorkerQueue:
    """Run an application batch and return receipts in input order.

    Applications are dictionaries with unique `id` and explicit `site` (the
    OpenCLI adapter name, not a hostname inferred by the scheduler).
    workflow_factory(application) creates a separate context for each job.
    action_callback(workflow, application, *, action, current_request_id,
    cancel_event) performs the parent's guarded action. The request ID is opaque
    and is forwarded unchanged; this scheduler grants no submit authority.
    Workers already running on cancellation finish cooperatively. Pending jobs
    become cancelled, and a failure does not stop unrelated applications.
    Capacity is shared with other queues/processes in this workspace. Changed
    limits wait for current owners to finish before admitting the new policy.
    """
    def __init__(self, root, *, action_callback, workflow_factory=None, settings=None):
        self.root = Path(root)
        self.action_callback, self.workflow_factory = action_callback, workflow_factory
        self.settings = settings
        self.cancel_event, self._run_lock = Event(), Lock()

    def cancel(self):
        self.cancel_event.set()

    def run(self, applications, *, action, current_request_id=None, cancel_event=None):
        assert_writable(self.root)
        if not self._run_lock.acquire(blocking=False):
            raise Refused('WORKERS_BUSY', 'This worker queue is already running a batch.')
        try:
            return self._run(applications, action=action, current_request_id=current_request_id,
                             cancel_event=cancel_event or self.cancel_event)
        finally:
            self._run_lock.release()

    def _run(self, applications, *, action, current_request_id, cancel_event):
        role = RoleCatalog(self.root, self.settings).get('worker')
        if not role['enabled']:
            raise Refused('ROLE_DISABLED', 'The worker role is disabled; choose another applying arrangement.')
        count, per_site = role['count'], role.get('per_site', 1)
        if per_site is not None and (type(per_site) is not int or per_site < 1):
            raise Refused('ROLE_CONFIG', 'Worker per_site must be a positive integer or null for unlimited.')
        rows = [deepcopy(row) for row in applications]
        ids = set()
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'].strip()
                    or not isinstance(row.get('site'), str) or not row['site'].strip() or row['id'] in ids):
                raise Refused('WORKER_APPLICATION', 'Provide unique application ids and their explicit adapter site.')
            ids.add(row['id'])
        results, pending, active, sites = [None] * len(rows), list(enumerate(rows)), {}, Counter()
        contexts, context_lock = [], Lock()
        admission = _Admission(self.root, count, per_site) if rows else None

        def execute(row):
            if cancel_event.is_set():
                return {'id': row['id'], 'state': 'cancelled'}
            context = self.workflow_factory(deepcopy(row)) if self.workflow_factory else None
            if context is not None:
                with context_lock:
                    if any(context is previous for previous in contexts):
                        raise Refused('WORKER_CONTEXT', 'Each application needs a separate workflow context.')
                    contexts.append(context)
            if cancel_event.is_set():
                return {'id': row['id'], 'state': 'cancelled'}
            result = self.action_callback(context, row, action=action, current_request_id=current_request_id,
                                          cancel_event=cancel_event)
            return {'id': row['id'], 'state': 'completed', 'result': result}

        with ExitStack() as leases, ThreadPoolExecutor(max_workers=count, thread_name_prefix='career-worker') as executor:
            while pending or active:
                if cancel_event.is_set():
                    for index, row in pending:
                        results[index] = {'id': row['id'], 'state': 'cancelled'}
                    pending.clear()
                for index, row in list(pending):
                    if len(active) >= count or cancel_event.is_set():
                        break
                    if per_site is not None and sites[row['site']] >= per_site:
                        continue
                    lease = admission.acquire(row['site'])
                    if lease is None:
                        continue
                    leases.enter_context(lease)
                    pending.remove((index, row))
                    sites[row['site']] += 1
                    active[executor.submit(execute, row)] = (index, row, lease)
                if not active:
                    if pending:
                        cancel_event.wait(.05)
                    continue
                completed, _ = wait(active, timeout=.05, return_when=FIRST_COMPLETED)
                for future in completed:
                    index, row, lease = active.pop(future)
                    lease.close()
                    sites[row['site']] -= 1
                    try:
                        results[index] = future.result()
                    except Exception as error:
                        # Dependency exceptions may contain secrets or page text.
                        results[index] = {'id': row['id'], 'state': 'failed',
                                          'error': {'code': error.code if isinstance(error, Refused) else 'WORKER_FAILED',
                                                    'message': 'Application worker failed; inspect its local evidence before retrying.'}}
        return {'ok': all(row['state'] == 'completed' for row in results), 'applications': results,
                'policy': {'count': count, 'per_site': per_site}}
