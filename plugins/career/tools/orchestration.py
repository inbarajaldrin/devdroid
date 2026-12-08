"""Public role execution, application queue and named coordinator event delivery."""
from __future__ import annotations

import json
from pathlib import Path

from integrations import Agents
from roles import RoleCatalog
from runtime import Refused, assert_writable, read_json
from worker_queue import WorkerQueue


class Orchestrator:
    def __init__(self, root, *, agents=None, workflow_factory=None, action_callback=None, settings=None):
        self.root = Path(root)
        self.settings = read_json(self.root / 'settings.json', settings or {})
        self.agents = agents or Agents(self.settings, root=self.root)
        self.queue = WorkerQueue(self.root, action_callback=action_callback, workflow_factory=workflow_factory,
                                 settings=self.settings) if action_callback else None

    def roles(self):
        return RoleCatalog(self.root, self.settings).catalog()

    def run_role(self, name, context):
        assert_writable(self.root)
        role = RoleCatalog(self.root, self.settings).get(name)
        if not role['enabled']:
            return {'state': 'disabled', 'role': name, 'results': []}
        # Worker count is how many companies the queue works on at once; each company's
        # applications go to its one persistent agent (CompanyWorkers), not through here.
        count = 1 if name == 'worker' else role['count']
        return {'state': 'completed', 'role': name,
                'results': [self.agents.task(name, context) for _ in range(count)]}

    def event(self, kind, payload, *, current_request_id=None):
        """Deliver once through /ask; never retry or convert an event into authority."""
        assert_writable(self.root)
        if not isinstance(kind, str) or not kind.strip():
            raise Refused('COORDINATOR_EVENT', 'Provide an event kind.')
        message = json.dumps({'kind': kind, 'payload': payload, 'current_request_id': current_request_id},
                             ensure_ascii=False)
        try:
            receipt = self.agents.message(message)
            if not isinstance(receipt, dict) or receipt.get('ok') is not True or receipt.get('state') != 'queued':
                raise Refused('COORDINATOR_DELIVERY', 'The coordinator did not confirm event delivery.')
            return {'ok': True, 'state': 'queued', 'kind': kind}
        except Refused as error:
            return {'ok': False, 'state': 'delivery_failed', 'kind': kind,
                    'error': {'code': error.code, 'message': 'Coordinator delivery failed; retain the event and inspect before retrying.'}}

    def apply(self, applications, *, action, current_request_id=None, cancel_event=None):
        if not self.queue:
            raise Refused('WORKER_ACTION', 'Inject the workflow action callback before applying.')
        return self.queue.run(applications, action=action, current_request_id=current_request_id,
                              cancel_event=cancel_event)

    def cancel(self):
        if self.queue:
            self.queue.cancel()
