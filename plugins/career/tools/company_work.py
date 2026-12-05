"""A company agent's public tool; actual engine receipts determine completion.

An engine attempt does not end the agent's assignment. The agent may learn from
a held attempt and intentionally make a new one, then finish with its exact
attempt nonce and notes. Lost replies never repeat an attempt. Named-agent
acceptance is transport evidence, never evidence that an application is done.
"""
from copy import deepcopy
from pathlib import Path
from threading import Event, Lock
import uuid

from company_workers import CompanyWorkers
from current_requests import CurrentRequests, fingerprint
from integrations import Agents
from runtime import PERSON_BY, Refused, locked, now, read_json, slug, write_json
from workspace import Workspace
from worker_queue import reserve_company, close_company, company_reservations


class CompanyWork:
    def __init__(self, root, *, agents=None, workflow_factory=None, journal=None):
        self.root = Path(root).expanduser().resolve()
        self.requests = CurrentRequests(self.root)
        self.workflow_factory = workflow_factory
        self.contexts, self.context_lock = {}, Lock()
        self.publisher = journal
        self.workers = CompanyWorkers(self.root, agents=agents,
            validate_scope=self.owned, verify_result=self.verify_result, journal=self.journal)

    def _path(self, *parts):
        return Agents._private_path(self.root, str(Path('.private/company-work').joinpath(*parts)))

    def workflow(self, pid):
        with self.context_lock:
            if pid not in self.contexts:
                from workflow import Workflow
                self.contexts[pid] = (self.workflow_factory({'id':pid}) if self.workflow_factory else
                                      Workflow(self.root, posting_id=pid))
            return self.contexts[pid]

    def bind(self, workflow, pid):
        with self.context_lock:
            if pid in self.contexts and self.contexts[pid] is not workflow:
                raise Refused('APPLICATION_CONTEXT', 'This company tool already owns a different application context.')
            self.contexts[pid] = workflow

    def owned(self, request_id, application_id, action):
        request = self.requests.read(request_id)
        if (request.get('by') not in PERSON_BY or request.get('intent') != action
                or application_id not in request.get('applications', {})):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'This user request does not name this company action.')
        pid = slug(application_id)
        root = Workspace(self.root)
        path = root.data/'postings'/(pid+'.json')
        if not path.resolve().is_relative_to(self.root):
            raise Refused('WORKSPACE_PATH', 'The company record must remain in this workspace.')
        rec = read_json(path)
        if not isinstance(rec, dict) or rec.get('id') != pid:
            raise Refused('NOT_FOUND', 'No owned application record.')
        from workspace import company as company_for, proof_site
        company = company_for(self.root, rec)
        identity = company.get('id') or company.get('key') or rec.get('company')
        site = company.get('adapter') or rec.get('adapter') or rec.get('site')
        if not all(isinstance(v, str) and v.strip() for v in (identity, site)):
            raise Refused('COMPANY_SCOPE', 'The application needs an explicit company and adapter site.')
        # Adapter code may change as the company agent learns; identity does not.
        revision = fingerprint({'company':identity, 'name':rec.get('company'),
            'account':read_json(self.root/'settings.json',{}).get('account'), 'site':site,
            'login':proof_site(self.root, rec),
            'company_layer':company.get('adapter_company') or rec.get('adapter_company')})
        return dict(id=pid, company_key=identity, company_revision=revision, site=site)

    def _attempt(self, dispatch_id, nonce):
        try:
            if str(uuid.UUID(dispatch_id)) != dispatch_id:
                raise ValueError()
        except (ValueError, TypeError, AttributeError) as error:
            raise Refused('COMPANY_SCOPE', 'Use the exact company dispatch ID.') from error
        if (not isinstance(nonce, str) or not nonce or len(nonce) > 256
                or nonce.strip() != nonce or any(ord(c) < 32 for c in nonce)):
            raise Refused('COMPANY_ATTEMPT', 'Name this intentional tool attempt with a nonempty nonce.')
        return self._path(dispatch_id, 'attempts', fingerprint(nonce)+'.json')

    def journal(self, event):
        scope = event['scope']
        if event['event'] == 'dispatch':
            reserve_company(self.root, scope)
            target = self.root/'.private/work-requests'/scope['current_request_id']/'applications'/(scope['application_id']+'.json')
            write_json(target,dict(id=scope['application_id'],state='queued',company_scope=deepcopy(scope)))
        directory = self._path(scope['dispatch_id'])
        with locked(directory):
            path = directory/'events.json'
            events = read_json(path, [])
            events.append(deepcopy(event))
            write_json(path, events)
        if event['event'] == 'result':
            work = deepcopy(event['work_receipt'])
            directory = self.root/'.private/work-requests'/scope['current_request_id']
            write_json(directory/'applications'/(scope['application_id']+'.json'), work)
            from work_requests import _finish_pending
            _finish_pending(self.requests, scope['current_request_id'], scope['application_id'],
                'completed' if work['state'] in ('filled','submitted','completed') else work['state'])
        if self.publisher:
            self.publisher(deepcopy(event))

    def engine(self, dispatch_id, *, attempt_nonce='initial', cancel_event=None):
        path = self._attempt(dispatch_id, attempt_nonce)
        with locked(path.parent, blocking=False):
            saved = read_json(path)
            if saved is not None:
                if not isinstance(saved, dict) or saved.get('nonce') != attempt_nonce or saved.get('dispatch_id') != dispatch_id:
                    raise Refused('COMPANY_ATTEMPT', 'Inspect the invalid tool receipt without repeating it.')
                if saved.get('state') == 'running':
                    saved.update(state='uncertain', work_receipt=dict(id=saved['scope']['application_id'],
                        state='uncertain', error={'code':'COMPANY_TOOL_INTERRUPTED'}))
                    write_json(path, saved)
                return saved
            scope = self.workers.scope(dispatch_id)
            self.reservation(scope)
            for prior_path in path.parent.glob('*.json'):
                prior = read_json(prior_path)
                if not isinstance(prior, dict) or prior.get('state') in ('running','uncertain'):
                    raise Refused('COMPANY_TOOL_UNCERTAIN', 'Resolve the existing uncertain tool attempt; do not repeat it.')
                if prior.get('state') == 'submitted':
                    raise Refused('COMPANY_TOOL_COMPLETED', 'Finish the confirmed submission; do not start another engine attempt.')
            workflow = self.workflow(scope['application_id'])
            directory = self.root/'.private/work-requests'/scope['current_request_id']
            intent = dict(version=1, dispatch_id=dispatch_id, nonce=attempt_nonce,
                scope=scope, state='running', started_at=now())
            write_json(path, intent)
            write_json(self._path(dispatch_id, 'latest.json'), {'nonce':attempt_nonce})
            from work_requests import _perform
            receipt = _perform(workflow, {'id':scope['application_id']}, action=scope['action'],
                current_request_id=scope['current_request_id'], cancel_event=cancel_event or Event(),
                directory=directory, receipt_path=self._path(dispatch_id,'attempts',path.stem+'.engine'), finish_pending=False)
            result = dict(intent, state=receipt['state'], work_receipt=receipt, finished_at=now())
            result['continuation'] = {'operation':'finish', 'result':{'attempt_nonce':attempt_nonce,
                'notes':[], 'opencli_commands':[]},
                'message':'Inspect or learn before finishing. A new intentional engine attempt needs a new nonce.'}
            if receipt['state'] == 'filled':
                result['snapshot'] = self.requests.snapshot(workflow, scope['application_id'])
            write_json(path, result)
            return result

    def verify_result(self, scope, result):
        self.reservation(scope)
        if (not isinstance(result, dict) or not set(result).issubset({'attempt_nonce','notes','opencli_commands'})
                or not isinstance(result.get('attempt_nonce'), str)):
            raise Refused('COMPANY_RESULT_UNVERIFIED', 'Finish with the exact actual engine attempt and optional notes.')
        path = self._attempt(scope['dispatch_id'], result['attempt_nonce'])
        if read_json(self._path(scope['dispatch_id'], 'latest.json')) != {'nonce':result['attempt_nonce']}:
            raise Refused('COMPANY_RESULT_UNVERIFIED', 'Finish from the latest intentional engine attempt.')
        attempt = read_json(path)
        if (not isinstance(attempt, dict) or attempt.get('scope') != scope
                or attempt.get('state') not in ('filled','submitted','held','uncertain','cancelled')):
            raise Refused('COMPANY_RESULT_UNVERIFIED', 'No terminal engine receipt matches this company scope.')
        work = attempt.get('work_receipt')
        if (not isinstance(work, dict) or work.get('id') != scope['application_id']
                or work.get('state') != attempt['state']):
            raise Refused('COMPANY_RESULT_UNVERIFIED', 'The actual engine receipt is incomplete.')
        workflow = self.workflow(scope['application_id'])
        if work['state'] == 'filled' and attempt.get('snapshot') != self.requests.snapshot(workflow, scope['application_id']):
            raise Refused('COMPANY_RESULT_STALE', 'The filled application changed before the agent finished.')
        if work['state'] == 'submitted':
            rec = workflow.record(scope['application_id'])
            entry = self.requests.read(scope['current_request_id'])['applications'][scope['application_id']]
            if entry.get('state') != 'completed' or rec.get('status') != 'applied' or not rec.get('submission',{}).get('confirmed_at'):
                raise Refused('COMPANY_RESULT_UNVERIFIED', 'No confirmed submission matches this request.')
        return dict(deepcopy(work), company_scope=deepcopy(scope),
                    agent_notes=deepcopy(result.get('notes', [])),
                    opencli_commands=deepcopy(result.get('opencli_commands', [])))

    def finish(self, dispatch_id, result):
        # Use the engine's gate before the company gate: a new attempt cannot
        # start between latest-receipt verification and ownership release.
        attempts = self._attempt(dispatch_id, 'initial').parent
        with locked(attempts, blocking=False):
            record = self.workers.receipt(dispatch_id)
            # record_result revalidates ownership and actual evidence, including
            # after a lost transport ACK. scope() remains strict for new work.
            scope = record['scope']
            final = self.workers.record_result(scope, result)
            if final.get('verified') and final['state'] != 'uncertain':
                close_company(self.root, scope)
            return final

    def reservation(self, scope):
        rows = [row for row in company_reservations(self.root) if row['scope']['dispatch_id'] == scope['dispatch_id']]
        if len(rows) != 1 or rows[0]['state'] != 'active' or rows[0]['scope'] != scope:
            raise Refused('WORKER_ADMISSION','This tool needs its exact active company reservation.')
        return rows[0]


def run(root, dispatch_id, *, operation='engine', attempt_nonce='initial', result=None, **dependencies):
    broker = CompanyWork(root, **dependencies)
    if operation == 'engine':
        return broker.engine(dispatch_id, attempt_nonce=attempt_nonce)
    if operation == 'finish':
        return broker.finish(dispatch_id, result)
    if operation == 'receipt':
        return broker.workers.receipt(dispatch_id)
    raise Refused('COMPANY_TOOL', 'Use engine, finish or receipt for this company assignment.')
