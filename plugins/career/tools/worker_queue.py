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
from threading import Event, Lock, local
import uuid

from roles import RoleCatalog
from runtime import Refused, assert_writable, locked, now, write_json

_LEASE = local()


def _directory(root, name, *, create=False):
    for path in (root / '.private', root / '.private' / name):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise Refused('WORKER_ADMISSION', 'Admission paths must remain inside the workspace without symlinks.')
        if path.exists() and not path.is_dir():
            raise Refused('WORKER_ADMISSION', 'Admission directories must be local directories.')
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _gate(root, *, blocking=True):
    directory = _directory(root, 'worker-slots', create=True)
    if (directory / '.workflow.lock').is_symlink():
        raise Refused('WORKER_ADMISSION', 'Admission lock must be a local file.')
    return locked(directory, blocking=blocking)


def _scope(scope):
    fields = ('dispatch_id', 'current_request_id', 'application_id', 'action', 'company_key', 'company_revision', 'site')
    if (not isinstance(scope, dict) or set(scope) != {*fields, 'selection'}
            or any(not isinstance(scope.get(key), str) or not scope[key].strip() for key in fields)
            or scope['action'] not in ('fill', 'submit', 'apply') or not isinstance(scope['selection'], dict)):
        raise Refused('WORKER_ADMISSION', 'Use the exact owned company dispatch scope.')
    identifier = scope['dispatch_id']
    if (Path(identifier).name != identifier or identifier in ('.', '..') or len(identifier.encode()) > 200
            or any(ord(char) < 32 for char in identifier)):
        raise Refused('WORKER_ADMISSION', 'Dispatch IDs must be safe single filename components, without changing their value.')
    return scope


def _policy(value):
    return (isinstance(value, dict) and set(value) == {'count', 'per_site'}
            and type(value['count']) is int and value['count'] > 0
            and (value['per_site'] is None or (type(value['per_site']) is int and value['per_site'] > 0)))


def _token(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _reservation(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError()
            value = json.load(stream)
        fields = {'version', 'state', 'scope', 'policy', 'slot_token'}
        if (not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] != 1
                or value.get('state') not in ('active', 'closed')
                or set(value) != fields | ({'closed_at'} if value['state'] == 'closed' else set())
                or not _policy(value.get('policy')) or not _token(value.get('slot_token'))
                or (value['state'] == 'closed' and (not isinstance(value['closed_at'], str) or not value['closed_at']))):
            raise ValueError()
        _scope(value['scope'])
        if path.name != value['scope']['dispatch_id'] + '.json':
            raise ValueError()
        return value
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Refused('WORKER_ADMISSION', 'Preserve and inspect the invalid durable admission record; do not guess or replay.') from error


def _reservations(root):
    directory = _directory(root, 'company-admission')
    return [_reservation(path) for path in sorted(directory.glob('*.json'))]


def company_reservations(root):
    """Read all validated active/closed records without mutation or FD inference."""
    return deepcopy(_reservations(Path(root).resolve()))


def _save_reservation(path, item):
    write_json(path, item)
    fd = os.open(path.parent, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def reserve_company(root, scope):
    """Persist the exact dispatch inside its existing queue lease, before delivery.

    Policy comes from that lease, never a mutable setting or execution capability.
    This is admission bookkeeping; the parent validates request/action authority.
    """
    root = Path(root).resolve()
    assert_writable(root)
    scope = _scope(scope)
    owned = getattr(_LEASE, 'owned', None)
    if not owned or owned[0] != root or owned[1].closed:
        raise Refused('WORKER_ADMISSION', 'Reserve a company only inside its owned queue callback.')
    if (scope['application_id'] != owned[2]['id'] or scope['action'] != owned[3]
            or scope['current_request_id'] != owned[4]):
        raise Refused('WORKER_ADMISSION', 'The reservation must match the admitted application, action and opaque request.')
    with _gate(root):
        stream = owned[1]
        stream.seek(0)
        try:
            owner = _Admission.owner(json.load(stream))
        except (ValueError, OSError) as error:
            raise Refused('WORKER_ADMISSION', 'Inspect the current queue lease before reserving work.') from error
        if (owner['version'] != 2 or owner['site'] != scope['site'] or owner['company_key'] != scope['company_key']):
            raise Refused('WORKER_ADMISSION', 'The dispatch must match its explicit company and site lease.')
        policy = {key: owner[key] for key in ('count', 'per_site')}
        directory = _directory(root, 'company-admission', create=True)
        path = directory / (scope['dispatch_id'] + '.json')
        existing = _reservations(root)
        for item in existing:
            if item['scope']['dispatch_id'] == scope['dispatch_id']:
                if item['scope'] != scope or item['policy'] != policy or item['slot_token'] != owner['slot_token']:
                    raise Refused('WORKER_ADMISSION', 'A reservation cannot be rebound to a different scope or lease.')
                return deepcopy(item)
            if item['state'] == 'active' and item['slot_token'] == owner['slot_token']:
                raise Refused('WORKER_ADMISSION', 'This live lease already reserves another dispatch.')
        item = dict(version=1, state='active', scope=deepcopy(scope), policy=policy, slot_token=owner['slot_token'])
        _save_reservation(path, item)
        return item


def close_company(root, scope):
    """Parent-only bookkeeping after a verified terminal nonuncertain work result.

    No live lease is required: guarded work can finish after its parent exits.
    An ACK, cancellation request or uncertain result must never call this helper.
    """
    root = Path(root).resolve()
    assert_writable(root)
    scope = _scope(scope)
    with _gate(root):
        path = _directory(root, 'company-admission') / (scope['dispatch_id'] + '.json')
        item = _reservation(path)
        if item['scope'] != scope:
            raise Refused('WORKER_ADMISSION', 'Close only the exact reserved company dispatch scope.')
        if item['state'] != 'closed':
            item.update(state='closed', closed_at=now())
            _save_reservation(path, item)
        return item


class _Admission:
    """Workspace capacity combines live descriptors and durable company owners.

    Slot metadata describes a currently locked owner only. Unlocked slots are
    reusable; their old metadata is never evidence that a worker is running.
    Exec does not inherit slots. A callback's fork-only descendant can retain
    its inherited descriptor until it exits, conservatively retaining capacity.
    """
    def __init__(self, root, count, per_site):
        root = self.root = Path(root).resolve()
        self.directory = _directory(root, 'worker-slots', create=True)
        if (self.directory / '.workflow.lock').is_symlink():
            raise Refused('WORKER_SLOTS', 'Worker admission lock must be a local file.')
        self.policy = dict(count=count, per_site=per_site)

    @staticmethod
    def owner(value):
        fields = {'version', 'site', 'count', 'per_site'}
        if isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 2:
            fields |= {'company_key', 'slot_token'}
        if (not isinstance(value, dict) or set(value) != fields or type(value.get('version')) is not int
                or value['version'] not in (1, 2) or not isinstance(value.get('site'), str) or not value['site'].strip()
                or not _policy({key: value.get(key) for key in ('count', 'per_site')})
                or (value['version'] == 2 and (not isinstance(value.get('company_key'), str)
                    or not value['company_key'].strip() or not _token(value.get('slot_token'))))):
            raise Refused('WORKER_SLOTS', 'An active worker slot has invalid scheduling data.')
        return value

    def _owners(self, live):
        """Join only identical slot tokens with matching scheduling/ownership data."""
        tokens = [owner['slot_token'] for owner in live if owner['version'] == 2]
        if len(tokens) != len(set(tokens)):
            raise Refused('WORKER_ADMISSION', 'Multiple live slots claim the same reservation token.')
        active = list(live)
        reserved = set()
        for item in _reservations(self.root):
            if item['state'] == 'closed':
                continue
            token = item['slot_token']
            if token in reserved:
                raise Refused('WORKER_ADMISSION', 'Multiple active reservations claim the same slot token.')
            reserved.add(token)
            owner = dict(site=item['scope']['site'], company_key=item['scope']['company_key'], **item['policy'])
            matches = [slot for slot in live if slot.get('slot_token') == token]
            if matches:
                if any(matches[0].get(key) != value for key, value in owner.items()):
                    raise Refused('WORKER_ADMISSION', 'A live slot and durable reservation disagree about ownership or policy.')
            else:
                active.append(owner)
        return active

    def _open(self, path):
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise Refused('WORKER_SLOTS', 'Worker admission slots must be writable local files.') from error
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise Refused('WORKER_SLOTS', 'Worker admission slots must be regular files.')
        return os.fdopen(fd, 'r+')

    def acquire(self, site, company_key=None):
        """Return an owned open slot, or None while another worker holds capacity."""
        try:
            with _gate(self.root, blocking=False), ExitStack() as files:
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
                        active.append(self.owner(owner))
                    else:
                        if free is None:
                            free = path
                active = self._owners(active)
                # A changed configuration takes effect after current owners finish,
                # rather than combining incompatible limits in overlapping queues.
                if (any(any(owner.get(key) != value for key, value in self.policy.items()) for owner in active) or
                        len(active) >= self.policy['count'] or
                        (company_key is not None and any(owner.get('company_key') == company_key for owner in active)) or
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
                    metadata = dict(version=1, site=site, **self.policy)
                    if company_key is not None:
                        metadata.update(version=2, company_key=company_key, slot_token=str(uuid.uuid4()))
                    json.dump(metadata, owner)
                    owner.flush()
                    os.fsync(owner.fileno())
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

    def _configuration(self):
        role = RoleCatalog(self.root, self.settings).get('worker')
        count, per_site = role['count'], role.get('per_site', 1)
        if per_site is not None and (type(per_site) is not int or per_site < 1):
            raise Refused('ROLE_CONFIG', 'Worker per_site must be a positive integer or null for unlimited.')
        return role['enabled'], dict(count=count, per_site=per_site)

    def _run(self, applications, *, action, current_request_id, cancel_event):
        enabled, policy = self._configuration()
        if not enabled:
            raise Refused('ROLE_DISABLED', 'The worker role is disabled; choose another applying arrangement.')
        count, per_site = policy['count'], policy['per_site']
        rows = [deepcopy(row) for row in applications]
        ids = set()
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'].strip()
                    or not isinstance(row.get('site'), str) or not row['site'].strip() or row['id'] in ids
                    or ('company_key' in row and (not isinstance(row['company_key'], str) or not row['company_key'].strip()))):
                raise Refused('WORKER_APPLICATION', 'Provide unique application ids and their explicit adapter site.')
            ids.add(row['id'])
        results, pending, active, sites = [None] * len(rows), list(enumerate(rows)), {}, Counter()
        contexts, context_lock = [], Lock()
        admission = _Admission(self.root, count, per_site) if rows else None

        def execute(row, lease):
            previous = getattr(_LEASE, 'owned', None)
            _LEASE.owned = (self.root.resolve(), lease, deepcopy(row), action, current_request_id)
            try:
                return perform(row)
            finally:
                _LEASE.owned = previous

        def perform(row):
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

        def hold_pending(code):
            for index, row in pending:
                results[index] = dict(id=row['id'], state='held', error=dict(code=code,
                    message='Worker admission is held by current role settings; no pending action was launched.'))
            pending.clear()

        with ExitStack() as leases:
            capacity = count
            executor = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix='career-worker')
            try:
                while pending or active:
                    if cancel_event.is_set():
                        for index, row in pending:
                            results[index] = {'id': row['id'], 'state': 'cancelled'}
                        pending.clear()
                    for index, row in list(pending):
                        if cancel_event.is_set():
                            break
                        try:
                            enabled, policy = self._configuration()
                        except (Refused, OSError, ValueError) as error:
                            hold_pending(error.code if isinstance(error, Refused) else 'ROLE_CONFIG')
                            break
                        if not enabled:
                            hold_pending('ROLE_DISABLED')
                            break
                        if policy != admission.policy:
                            # Existing callbacks keep their captured policy. No new
                            # local work starts until they have all finished.
                            if active:
                                break
                            if capacity != policy['count']:
                                executor.shutdown(wait=True)
                                capacity = policy['count']
                                executor = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix='career-worker')
                            admission = _Admission(self.root, policy['count'], policy['per_site'])
                        if len(active) >= policy['count']:
                            break
                        if policy['per_site'] is not None and sites[row['site']] >= policy['per_site']:
                            continue
                        lease = admission.acquire(row['site'], row.get('company_key'))
                        if lease is None:
                            continue
                        leases.enter_context(lease)
                        pending.remove((index, row))
                        sites[row['site']] += 1
                        active[executor.submit(execute, row, lease)] = (index, row, lease)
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
            finally:
                executor.shutdown(wait=True)
        return {'ok': all(row['state'] == 'completed' for row in results), 'applications': results,
                'policy': policy}
