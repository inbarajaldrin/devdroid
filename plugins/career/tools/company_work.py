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
        from workspace import company as company_for, company_identity
        company = company_for(self.root, rec)
        identity = company_identity(rec,company)
        site = company.get('adapter') or rec.get('adapter') or rec.get('site')
        if not all(isinstance(v, str) and v.strip() for v in (identity, site)):
            raise Refused('COMPANY_SCOPE', 'The application needs an explicit company and adapter site.')
        # Adapter code may change as the company agent learns; identity does not.
        revision = fingerprint({'company':identity, 'name':rec.get('company'),
            'identity_revision':company.get('identity_revision')})
        return dict(id=pid, company_key=identity, company_revision=revision, site=site)

    def dispatch(self, application, *, current_request_id, action):
        from workspace import company_gate
        owned=self.owned(current_request_id,application['id'],action)
        with company_gate(self.root,owned['company_key']):
            if self.owned(current_request_id,application['id'],action)!=owned:
                raise Refused('COMPANY_SCOPE_STALE','Company ownership changed before dispatch.')
            return self.workers.dispatch(application,current_request_id=current_request_id,action=action)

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
            if receipt['state'] == 'submitted':
                result['submission_snapshot'] = self.submission_snapshot(workflow,scope)
            write_json(path, result)
            return result

    def submission_snapshot(self,workflow,scope):
        return dict(submission=deepcopy(workflow.record(scope['application_id']).get('submission')),
            request_entry=deepcopy(self.requests.read(scope['current_request_id'])['applications'][scope['application_id']]))

    def verify_result(self, scope, result, *, workflow=None):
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
        workflow = workflow if workflow is not None else self.workflow(scope['application_id'])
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

    def _tool_scope(self, dispatch_id):
        scope = self.workers.scope(dispatch_id)
        self.reservation(scope)
        self.requests.selection(scope['current_request_id'], scope['application_id'], intent=scope['action'])
        workflow = self.workflow(scope['application_id'])
        if Path(workflow.root).resolve() != self.root or workflow.posting_id != scope['application_id']:
            raise Refused('APPLICATION_CONTEXT', 'This tool owns one workspace and application.')
        return scope, workflow

    def observe(self, dispatch_id):
        """Expose native unknown facts only while this exact assignment is active."""
        with locked(self._attempt(dispatch_id, 'initial').parent, blocking=False):
            scope, workflow = self._tool_scope(dispatch_id)
            page = workflow.observe(scope['application_id'])
            if self._tool_scope(dispatch_id)[0] != scope:
                raise Refused('COMPANY_SCOPE', 'The company scope changed during observation.')
            return dict(scope=scope, observation=page)

    def _learning_meta(self, scope, workflow):
        from site_adapters import SiteAdapters, identifier
        rec = workflow.record(scope['application_id'])
        company = workflow.company(rec)
        adapters = SiteAdapters()
        site = identifier(company.get('adapter') or rec.get('adapter') or rec.get('site'))
        if site != scope['site']:
            raise Refused('COMPANY_LEARNING_SCOPE', 'Learning must use this application’s owned adapter namespace.')
        layers = ['platform']
        if company.get('adapter_company'):
            layers.append('companies/' + identifier(company['adapter_company']))
        if rec.get('adapter_application'):
            layers.append('applications/' + identifier(rec['adapter_application']))
        return dict(clis=str(adapters.root.resolve()), site=site, layers=layers)

    def _learning_capture(self, scope, workflow):
        from urllib.parse import urlsplit
        page = workflow.observe(scope['application_id'])
        self._tool_scope(scope['dispatch_id'])
        state = deepcopy(workflow.browser.state)
        private = read_json(workflow.browser._path(state['handle']))
        origin = urlsplit(state['origin'])
        actual = urlsplit(page['url'])
        if (origin.scheme, origin.netloc) != (actual.scheme, actual.netloc) or actual.scheme != 'https':
            raise Refused('IDENTITY_OR_PAGE', 'Learning left the owned application origin.')
        return dict(meta=self._learning_meta(scope, workflow), url=page['url'], origin=actual.scheme+'://'+actual.netloc,
                    browser=state, private=private, application=deepcopy(workflow.active_state(scope['application_id'])))

    def _learning_check(self, scope, workflow, captured):
        private = workflow.browser._path(captured['browser']['handle'])
        if (self._tool_scope(scope['dispatch_id'])[0] != scope
                or workflow.active_state(scope['application_id']) != captured['application']
                or read_json(private) != captured['private'] or self._learning_meta(scope, workflow) != captured['meta']
                or self._learning_capture(scope, workflow) != captured):
            raise Refused('COMPANY_LEARNING_STALE', 'The owned application, local capture or learning target changed.')

    def _learning_path(self, dispatch_id, digest, *, outcome=False):
        if not isinstance(digest, str) or len(digest) != 64 or any(char not in '0123456789abcdef' for char in digest):
            raise Refused('COMPANY_LEARNING_PLAN', 'Use the exact saved learning plan digest.')
        return self._path(dispatch_id, 'learning', digest+('.outcome' if outcome else '')+'.json')

    def _learning_saved(self, dispatch_id, plan):
        if not isinstance(plan, dict):
            raise Refused('COMPANY_LEARNING_PLAN', 'Use the exact previewed learning plan.')
        saved = read_json(self._learning_path(dispatch_id, plan.get('digest')))
        scope = self.workers.receipt(dispatch_id)['scope']
        if (not isinstance(saved, dict) or saved.get('version') != 1 or saved.get('scope') != scope
                or saved.get('plan') != plan or saved.get('capture', {}).get('meta', {}).get('site') != plan.get('site')):
            raise Refused('COMPANY_LEARNING_PLAN', 'This plan was not captured for the exact company assignment.')
        return saved

    def learning_preview(self, dispatch_id, layer, edit, *, expected_revision):
        """Preview local source/notes without granting actions or inventing layer keys."""
        import adapter_learning
        from urllib.parse import urlsplit
        with locked(self._attempt(dispatch_id, 'initial').parent, blocking=False):
            scope, workflow = self._tool_scope(dispatch_id)
            captured = self._learning_capture(scope, workflow)
            meta = captured['meta']
            if layer not in meta['layers']:
                raise Refused('COMPANY_LEARNING_SCOPE', 'Choose platform or this record’s exact configured company/application layer.')
            patch = edit.get('layer') if isinstance(edit, dict) else None
            commands = patch.get('commands', {}) if isinstance(patch, dict) else {}
            if isinstance(commands, dict) and any(isinstance(command, dict) and command.get('browser') is True
                    and command.get('domain') != urlsplit(captured['origin']).hostname for command in commands.values()):
                raise Refused('COMPANY_LEARNING_SCOPE', 'Browser command domains must match the current owned origin.')
            plan = adapter_learning.preview(meta['clis'], meta['site'], layer, edit, expected_revision=expected_revision)
            self._learning_check(scope, workflow, captured)
            path = self._learning_path(dispatch_id, plan['digest'])
            previous = read_json(path)
            saved = dict(version=1, scope=deepcopy(scope), plan=plan, capture=captured)
            if previous is not None and previous != saved:
                raise Refused('COMPANY_LEARNING_STALE', 'Inspect the earlier captured preview instead of rebinding it.')
            if previous is None:
                write_json(path, saved)
            return plan

    def learning_publish(self, dispatch_id, plan):
        """Commit one exact preview in its freshly checked opaque owned context."""
        import adapter_learning
        plan = deepcopy(plan)
        with locked(self._attempt(dispatch_id, 'initial').parent, blocking=False):
            saved = self._learning_saved(dispatch_id, plan)
            scope, workflow = self._tool_scope(dispatch_id)
            captured = saved['capture']
            outcome = self._learning_path(dispatch_id, plan['digest'], outcome=True)
            prior = read_json(outcome)
            if prior is not None:
                raise Refused('COMPANY_LEARNING_RECONCILE', 'Inspect the previous publication outcome; never replay a commit.')
            self._learning_check(scope, workflow, captured)
            opaque = object()
            def execute(context, commit):
                if context is not opaque:
                    raise Refused('COMPANY_LEARNING_SCOPE', 'The publication callback lost its opaque owned context.')
                self._learning_check(scope, workflow, captured)
                receipt = commit()
                evidence = dict(version=1, scope=scope, plan_digest=plan['digest'], receipt=receipt, state='committed')
                write_json(outcome, evidence)
                try:
                    self._learning_check(scope, workflow, captured)
                except Exception as error:
                    evidence.update(state='uncertain', error={'code':error.code if isinstance(error, Refused) else 'COMPANY_LEARNING_STALE'})
                    write_json(outcome, evidence)
                    raise Refused('COMPANY_LEARNING_UNCERTAIN', 'Publication committed before an ownership change; inspect the retained actual receipt without replaying.') from error
                return receipt
            return adapter_learning.publish(captured['meta']['clis'], plan, context=opaque, execute=execute)

    def learning_inspect(self, dispatch_id, plan):
        """Reconcile one saved local plan even after uncertainty/closure; no browser IO."""
        import adapter_learning
        from site_adapters import SiteAdapters
        plan = deepcopy(plan)
        saved = self._learning_saved(dispatch_id, plan)
        scope = saved['scope']
        owned = self.owned(scope['current_request_id'], scope['application_id'], scope['action'])
        if owned['company_key'] != scope['company_key'] or str(SiteAdapters().root.resolve()) != saved['capture']['meta']['clis']:
            raise Refused('COMPANY_LEARNING_SCOPE', 'The saved plan no longer belongs to this owned company and adapter root.')
        result = adapter_learning.inspect(saved['capture']['meta']['clis'], plan)
        evidence = read_json(self._learning_path(dispatch_id, plan['digest'], outcome=True))
        return dict(result, publication=deepcopy(evidence))

    def reservation(self, scope):
        rows = [row for row in company_reservations(self.root) if row['scope']['dispatch_id'] == scope['dispatch_id']]
        if len(rows) != 1 or rows[0]['state'] != 'active' or rows[0]['scope'] != scope:
            raise Refused('WORKER_ADMISSION','This tool needs its exact active company reservation.')
        return rows[0]


def run(root, dispatch_id, *, operation='engine', attempt_nonce='initial', result=None, payload=None, **dependencies):
    if operation.startswith('learning-'):
        if not isinstance(payload, dict) or result is not None:
            raise Refused('COMPANY_TOOL', 'Supply the exact learning JSON input without a completion result.')
        if operation == 'learning-preview' and set(payload) != {'layer','edit','expected_revision'}:
            raise Refused('COMPANY_TOOL', 'Preview needs exactly layer, edit and expected_revision.')
    elif payload is not None:
        raise Refused('COMPANY_TOOL', 'Only learning operations accept a JSON input.')
    broker = CompanyWork(root, **dependencies)
    if operation == 'engine':
        return broker.engine(dispatch_id, attempt_nonce=attempt_nonce)
    if operation == 'finish':
        return broker.finish(dispatch_id, result)
    if operation == 'receipt':
        return broker.workers.receipt(dispatch_id)
    if operation == 'observe':
        return broker.observe(dispatch_id)
    if operation == 'learning-preview':
        return broker.learning_preview(dispatch_id, **payload)
    if operation == 'learning-publish':
        return broker.learning_publish(dispatch_id, payload)
    if operation == 'learning-inspect':
        return broker.learning_inspect(dispatch_id, payload)
    raise Refused('COMPANY_TOOL', 'Use an engine, finish, receipt, observation or learning operation for this assignment.')
