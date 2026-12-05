"""Application-isolated worker scheduling; authority belongs to the action callback."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
from pathlib import Path
from threading import Event, Lock

from roles import RoleCatalog
from runtime import Refused, assert_writable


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

        with ThreadPoolExecutor(max_workers=count, thread_name_prefix='career-worker') as executor:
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
                    pending.remove((index, row))
                    sites[row['site']] += 1
                    active[executor.submit(execute, row)] = (index, row)
                if not active:
                    continue
                completed, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in completed:
                    index, row = active.pop(future)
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
