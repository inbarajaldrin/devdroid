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
from current_requests import fingerprint
from integrations import Agents
from runtime import Refused, RegularReader, locked, now, read_json, write_json
from worker_queue import reserve_company, close_company, company_reservations
from work_request_store import WorkRequestStore

# Adapter notes are meant to be short; this caps what one assignment message carries.
NOTES_LIMIT = 24000


class CompanyWork:
    def __init__(self, root, *, agents=None, workflow_factory=None, journal=None):
        self.root = Path(root).expanduser().resolve()
        self.requests = WorkRequestStore(self.root)
        self.workflow_factory = workflow_factory
        self.contexts, self.context_lock = {}, Lock()
        self.publisher = journal
        self.workers = CompanyWorkers(self.root, agents=agents,
            validate_scope=self.owned, verify_result=self.verify_result, journal=self.journal,
            validate_live_scope=self._validate_live_scope)

    def _path(self, *parts):
        return Agents._private_path(self.root, str(Path('.private/company-work').joinpath(*parts)))

    def workflow(self, pid):
        with self.context_lock:
            if pid not in self.contexts:
                from workflow import Workflow
                self.contexts[pid] = (self.workflow_factory({'id':pid}) if self.workflow_factory else
                                      Workflow(self.root, posting_id=pid))
            return self.contexts[pid]

    def owner(self, scope):
        if self.requests.kind(scope['current_request_id']) == 'application':
            return self.workflow(scope['application_id'])
        from assessment_work import AssessmentWork
        pid = scope['application_id']
        key = ('assessment', pid)
        with self.context_lock:
            if key not in self.contexts:
                owner = (self.workflow_factory({'id': pid, 'kind': 'assessment'}) if self.workflow_factory
                         else AssessmentWork(self.root, pid))
                if not isinstance(owner, AssessmentWork) or owner.target_id != pid or owner.root != self.root:
                    raise Refused('ASSESSMENT_BROWSER_OWNER_REQUIRED', 'Use this target’s engine-owned assessment context.')
                self.contexts[key] = owner
            return self.contexts[key]

    def bind(self, workflow, pid, *, kind='application'):
        key = ('assessment', pid) if kind == 'assessment' else pid
        with self.context_lock:
            if key in self.contexts and self.contexts[key] is not workflow:
                raise Refused('APPLICATION_CONTEXT', 'This company tool already owns a different application context.')
            self.contexts[key] = workflow

    def owned(self, request_id, application_id, action, *, reader=None):
        requests = WorkRequestStore(self.root, reader=reader) if reader is not None else self.requests
        return requests.owned(request_id, application_id, action)

    def _validate_live_scope(self, scope):
        self.requests.selection(scope['current_request_id'], scope['application_id'], intent=scope['action'])

    def dispatch(self, application, *, current_request_id, action):
        from workspace import company_gate
        owned=self.owned(current_request_id,application['id'],action)
        with company_gate(self.root,owned['company_key']):
            if self.owned(current_request_id,application['id'],action)!=owned:
                raise Refused('COMPANY_SCOPE_STALE','Company ownership changed before dispatch.')
            if self.requests.kind(current_request_id) == 'assessment':
                self.requests.selection(current_request_id, application['id'], intent=action)
                adapter = None
            else:
                adapter = self.adapter_briefing(application['id'], owned['site'])
            return self.workers.dispatch(application,current_request_id=current_request_id,action=action,adapter=adapter)

    def adapter_briefing(self, pid, site):
        """Read the site's OpenCLI adapter for this application: folder, command help and notes.

        This is how what earlier assignments learned reaches the next one. A missing
        or unreadable adapter is reported by code so the agent can create or repair it.
        """
        from site_adapters import SiteAdapters, identifier
        adapters = SiteAdapters()
        try:
            from workspace import Workspace, company
            site = identifier(site)
            rec = read_json(Workspace(self.root).data / 'postings' / (pid + '.json'), {})
            knowledge = adapters.describe(site, company=company(self.root, rec).get('adapter_company'),
                                          application=rec.get('adapter_application'))
        except Refused as error:
            return dict(site=site, folder=str(adapters.root / str(site)), state=error.code)
        notes, room = [], NOTES_LIMIT
        for note in knowledge['notes']:
            text = note['text'] if len(note['text']) <= room else note['text'][:room] + '\n[cut here; read the file for the rest]'
            room = max(0, room - len(note['text']))
            notes.append(dict(layer=note['layer'], path=note['path'], text=text))
        return dict(site=site, folder=str(adapters.root / site), state='ready', layers=knowledge['layers'],
                    commands={operation: {key: command[key] for key in ('name', 'help') if key in command}
                              for operation, command in knowledge['commands'].items()},
                    notes=notes)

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
            target = self.requests.execution_directory(scope['current_request_id'])/'applications'/(scope['application_id']+'.json')
            write_json(target,dict(id=scope['application_id'],state='queued',company_scope=deepcopy(scope)))
        directory = self._path(scope['dispatch_id'])
        with locked(directory):
            path = directory/'events.json'
            events = read_json(path, [])
            events.append(deepcopy(event))
            write_json(path, events)
        if event['event'] == 'result':
            work = deepcopy(event['work_receipt'])
            directory = self.requests.execution_directory(scope['current_request_id'])
            native = self.requests.kind(scope['current_request_id']) == 'assessment'
            recovered = native and event.get('recovery') == {'version': 1, 'kind': 'actual-terminal'}
            if not recovered:
                write_json(directory/'applications'/(scope['application_id']+'.json'), work)
            if native:
                if recovered:
                    evidence, result, verified, _ = self.assessment_recovery_evidence(
                        scope, attempt_nonce=event['result']['attempt_nonce'])
                    if (result != event['result'] or verified != work
                            or work.get('recovery_evidence_digest') != fingerprint(evidence)):
                        raise Refused('COMPANY_RESULT_STALE', 'Recovery evidence changed before local result projection.')
                    WorkRequestStore(self.root, reader=RegularReader(self.root)).project_recovered(scope, work, result)
                    write_json(directory/'applications'/(scope['application_id']+'.json'), work)
                else:
                    self.requests.project(scope['current_request_id'], scope['application_id'], work,
                                          browser=self.owner(scope).browser)
            else:
                from work_requests import _finish_pending
                _finish_pending(self.requests, scope['current_request_id'], scope['application_id'],
                    'completed' if work['state'] in ('filled','submitted','completed') else work['state'])
        if self.publisher:
            self.publisher(deepcopy(event))

    def assessment_recovery_evidence(self, scope, *, attempt_nonce):
        """Capture actual native terminal data for the parent's person/CAS verifier.

        The parent owns the attempt gate, active epoch and person authorization.
        This method never enters CompanyWorkers or performs native browser IO.
        """
        if (not isinstance(scope, dict) or set(scope) != {'dispatch_id','current_request_id',
                'application_id','action','company_key','company_revision','site','selection'}
                or self.requests.kind(scope['current_request_id']) != 'assessment'):
            raise Refused('COMPANY_RESULT_UNVERIFIED', 'Use the exact saved native assessment scope.')
        try:
            reader = RegularReader(self.root)
            self.reservation(scope)
            path = self._attempt(scope['dispatch_id'], attempt_nonce)
            if reader.json(self._path(scope['dispatch_id'], 'latest.json')) != {'nonce':attempt_nonce}:
                raise Refused('COMPANY_RESULT_STALE', 'Recovery needs the latest actual engine attempt.')
            attempt = reader.json(path)
            if (not isinstance(attempt, dict) or type(attempt.get('version')) is not int or attempt['version'] != 1
                    or attempt.get('scope') != scope or attempt.get('dispatch_id') != scope['dispatch_id']
                    or attempt.get('nonce') != attempt_nonce or attempt.get('state') not in ('filled','submitted','held')):
                raise Refused('COMPANY_RESULT_UNVERIFIED', 'No nonuncertain terminal native engine receipt matches this scope.')
            priors = []
            for candidate in path.parent.glob('*.json'):
                candidate = self._path(scope['dispatch_id'], 'attempts', candidate.name)
                if not candidate.is_file():
                    raise Refused('COMPANY_RESULT_UNVERIFIED', 'Terminal evidence must be a regular owned receipt file.')
                prior = reader.json(candidate)
                if (not isinstance(prior, dict) or type(prior.get('version')) is not int or prior['version'] != 1
                        or prior.get('scope') != scope or prior.get('dispatch_id') != scope['dispatch_id']
                        or not isinstance(prior.get('nonce'), str) or fingerprint(prior['nonce']) != candidate.stem
                        or prior.get('state') not in ('filled','submitted','held','cancelled')):
                    raise Refused('COMPANY_RESULT_UNVERIFIED', 'Unknown or in-flight mutation cannot be reconciled as terminal.')
                priors.append(prior)
            evidence, work, entry = WorkRequestStore(self.root, reader=reader)._native_terminal(scope, attempt)
            if evidence['kind'] == 'native-assessment-cancellation':
                for prior in priors:
                    previous = prior.get('work_receipt')
                    if (prior['state'] not in ('filled','held','cancelled') or not isinstance(previous, dict)
                            or previous.get('id') != scope['application_id'] or previous.get('state') != prior['state']
                            or 'submission_snapshot' in prior
                            or (isinstance(previous.get('native_receipt'), dict)
                                and previous['native_receipt'].get('career_submit'))):
                        raise Refused('COMPANY_RESULT_UNVERIFIED', 'Cancellation needs known nonuncertain prior work without a consumed final.')
                evidence['prior_attempts'] = fingerprint(sorted(priors, key=lambda row:fingerprint(row['nonce'])))
            evidence.update(scope=fingerprint(scope), attempt=fingerprint(attempt),
                            settings=fingerprint(reader.json(self.root/'settings.json', {})), verified=fingerprint(work))
            verified = dict(work, company_scope=deepcopy(scope), agent_notes=[], opencli_commands=[],
                            recovery_evidence_digest=fingerprint(evidence))
            return evidence, {'attempt_nonce':attempt_nonce}, verified, entry
        except Refused:
            raise
        except (OSError, ValueError, TypeError, KeyError):
            raise Refused('COMPANY_RESULT_UNVERIFIED', 'Inspect unreadable or malformed local terminal evidence without replaying.') from None

    def engine(self, dispatch_id, *, attempt_nonce='initial', cancel_event=None, assessment_answers=None):
        answers_digest = None
        if assessment_answers is not None:
            scope = self.workers.receipt(dispatch_id)['scope']
            if self.requests.kind(scope['current_request_id']) != 'assessment' or scope['action'] != 'fill':
                raise Refused('COMPANY_TOOL', 'Answer data is accepted only for assessment-fill engine work.')
            from assessment_work import validate_answers
            assessment_answers = validate_answers(assessment_answers)
            answers_digest = fingerprint(assessment_answers)
        path = self._attempt(dispatch_id, attempt_nonce)
        with locked(path.parent, blocking=False):
            saved = read_json(path)
            if saved is not None:
                if not isinstance(saved, dict) or saved.get('nonce') != attempt_nonce or saved.get('dispatch_id') != dispatch_id:
                    raise Refused('COMPANY_ATTEMPT', 'Inspect the invalid tool receipt without repeating it.')
                if saved.get('assessment_answers_digest') != answers_digest:
                    raise Refused('COMPANY_ATTEMPT_CONFLICT', 'This nonce already binds different answer data; inspect its original receipt.')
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
            workflow = self.owner(scope)
            directory = self.requests.execution_directory(scope['current_request_id'])
            intent = dict(version=1, dispatch_id=dispatch_id, nonce=attempt_nonce,
                scope=scope, state='running', started_at=now())
            if self.requests.kind(scope['current_request_id']) == 'assessment':
                intent['assessment_answers_digest'] = answers_digest
            write_json(path, intent)
            write_json(self._path(dispatch_id, 'latest.json'), {'nonce':attempt_nonce})
            from work_requests import _perform
            receipt = _perform(workflow, {'id':scope['application_id']}, action=scope['action'],
                current_request_id=scope['current_request_id'], cancel_event=cancel_event or Event(),
                directory=directory, receipt_path=self._path(dispatch_id,'attempts',path.stem+'.engine'), finish_pending=False,
                assessment_answers=assessment_answers)
            result = dict(intent, state=receipt['state'], work_receipt=receipt, finished_at=now())
            result['continuation'] = {'operation':'finish', 'result':{'attempt_nonce':attempt_nonce,
                'notes':[], 'opencli_commands':[]},
                'message':'Inspect or learn before finishing. A new intentional engine attempt needs a new nonce.'}
            if receipt['state'] == 'filled':
                result['snapshot'] = self.requests.snapshot(workflow, scope['application_id'])
            if receipt['state'] == 'submitted':
                result['submission_snapshot'] = (deepcopy(receipt['native_receipt'])
                    if self.requests.kind(scope['current_request_id']) == 'assessment'
                    else self.submission_snapshot(workflow,scope))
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
        workflow = workflow if workflow is not None else self.owner(scope)
        if (work['state'] == 'filled' and self.requests.kind(scope['current_request_id']) == 'assessment'
                and workflow.browser.state is None):
            workflow.bind_existing()
        if work['state'] == 'filled' and attempt.get('snapshot') != self.requests.snapshot(workflow, scope['application_id']):
            raise Refused('COMPANY_RESULT_STALE', 'The filled application changed before the agent finished.')
        if work['state'] == 'submitted':
            if self.requests.kind(scope['current_request_id']) == 'assessment':
                self.requests.verify_submission(scope['current_request_id'], scope['application_id'], work)
                return dict(deepcopy(work), company_scope=deepcopy(scope),
                    agent_notes=deepcopy(result.get('notes', [])), opencli_commands=deepcopy(result.get('opencli_commands', [])))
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
        workflow = self.owner(scope)
        target = (workflow.target_id if self.requests.kind(scope['current_request_id']) == 'assessment' else workflow.posting_id)
        if Path(workflow.root).resolve() != self.root or target != scope['application_id']:
            raise Refused('APPLICATION_CONTEXT', 'This tool owns one workspace and application.')
        return scope, workflow

    def observe(self, dispatch_id):
        """Expose native unknown facts only while this exact assignment is active."""
        with locked(self._attempt(dispatch_id, 'initial').parent, blocking=False):
            scope, workflow = self._tool_scope(dispatch_id)
            page = workflow.observe(scope['application_id'])
            result = dict(scope=scope, observation=page)
            if self.requests.kind(scope['current_request_id']) == 'assessment':
                try:
                    result['assessment_task'] = workflow.task_context()
                except Refused as error:
                    if error.code not in ('ASSESSMENT_COVERAGE_REQUIRED','FORM_UNREADABLE'):
                        raise
                    result['assessment_task_error'] = {'code':error.code}
                # Keep native facts authoritative, including credentials which
                # appeared while the source-defined task metadata was read.
                result['observation'] = workflow.observe(scope['application_id'])
            if self._tool_scope(dispatch_id)[0] != scope:
                raise Refused('COMPANY_SCOPE', 'The company scope changed during observation.')
            return result

    def _learning_meta(self, scope, workflow):
        if self.requests.kind(scope['current_request_id']) != 'application':
            raise Refused('COMPANY_LEARNING_SCOPE', 'Assessment source learning needs a separate owned target contract.')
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
    if operation == 'engine' and payload is not None:
        from assessment_work import validate_answers
        try:
            validate_answers(payload)
        except Refused as error:
            raise Refused('COMPANY_TOOL', 'Supply exact assessment answer data for the engine operation.') from error
    if operation.startswith('learning-'):
        if not isinstance(payload, dict) or result is not None:
            raise Refused('COMPANY_TOOL', 'Supply the exact learning JSON input without a completion result.')
        if operation == 'learning-preview' and set(payload) != {'layer','edit','expected_revision'}:
            raise Refused('COMPANY_TOOL', 'Preview needs exactly layer, edit and expected_revision.')
    elif payload is not None and operation != 'engine':
        raise Refused('COMPANY_TOOL', 'JSON input belongs to learning or assessment-fill engine work.')
    broker = CompanyWork(root, **dependencies)
    if operation == 'engine':
        return broker.engine(dispatch_id, attempt_nonce=attempt_nonce, assessment_answers=payload)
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
