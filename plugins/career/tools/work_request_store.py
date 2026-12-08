"""Closed routing over application and Followups assessment request authorities.

Views and execution paths are projections; this module never issues requests.
"""
from copy import deepcopy
from pathlib import Path
import re

from current_requests import CurrentRequests
from runtime import PERSON_BY, Refused, read_json, slug


def _native_id(request_id):
    match = re.fullmatch(r'assessment-(fill|submit):([a-f0-9]{32})', request_id) if isinstance(request_id, str) else None
    if match:
        return match.groups()
    if not isinstance(request_id, str) or not re.fullmatch(r'[a-f0-9]{32}', request_id):
        raise Refused('CURRENT_REQUEST_REQUIRED', 'Use an exact application or routed assessment request ID.')
    return None


def route_native_request(root, raw_request_id):
    from followups import Followups
    followups = Followups(root)
    request = followups.status(raw_request_id)
    plan = followups.plan(request['plan_id'])
    action = {'fill-assessment': 'fill', 'submit-assessment': 'submit'}.get(plan['action'])
    if not action:
        raise Refused('ASSESSMENT_NATIVE_SOURCE_REQUIRED', 'This request is not a native assessment action.')
    routed = 'assessment-' + action + ':' + raw_request_id
    WorkRequestStore(root).read(routed)
    return routed


class WorkRequestStore:
    def __init__(self, root, *, reader=None):
        self.root = Path(root).expanduser().resolve()
        self.applications = CurrentRequests(self.root)
        self.directory = self.applications.directory  # Existing application admin views remain application-only.
        self.reader = reader

    def _read_json(self, path, default=None):
        return self.reader.json(path, default) if self.reader is not None else read_json(path, default)

    @staticmethod
    def kind(request_id):
        return 'assessment' if _native_id(request_id) else 'application'

    def execution_directory(self, request_id):
        native = _native_id(request_id)
        key = 'assessment-' + native[0] + '-' + native[1] if native else request_id
        return self.root / '.private/work-requests' / key

    def unsettled(self):
        """Read current unsettled membership across the two owned journals."""
        states = {'pending', 'claimed', 'dispatching', 'uncertain'}
        for pid, request_id in self._read_json(self.directory / 'latest.json', {}).items():
            request = self.applications.read(request_id, reader=self.reader)
            if request['applications'].get(pid, {}).get('state') in states:
                yield request_id, pid, request['intent']
        from followups import Followups
        followups = Followups(self.root, reader=self.reader)
        for slot, raw in self._read_json(followups._path('latest.json'), {}).items():
            request = followups.status(raw)
            plan = followups.plan(request['plan_id'])
            action = {'fill-assessment': 'fill', 'submit-assessment': 'submit'}.get(plan['action'])
            if action is None or request['state'] not in states:
                continue
            if slot != followups._request_slot(plan):
                raise Refused('CURRENT_REQUEST_REQUIRED', 'The current assessment resource slot changed.')
            routed = 'assessment-' + action + ':' + raw
            _, _, _, _, record = self._native_membership(routed)
            yield routed, record['id'], action

    def _native_membership(self, request_id, *, browser=None):
        from assessment_native import NativeAssessments
        parsed = _native_id(request_id)
        if parsed is None:
            raise Refused('ASSESSMENT_NATIVE_SOURCE_REQUIRED', 'Use a routed assessment request.')
        action, raw = parsed
        owner = NativeAssessments(self.root, browser=browser, reader=self.reader)
        request = owner.followups.status(raw)
        plan = owner.followups.plan(request['plan_id'])
        aid = plan.get('target', {}).get('assessment_id')
        record = owner.ownership(aid)
        if (request.get('by') not in PERSON_BY or request.get('authority') != {'kind': 'current-user-request'}
                or request.get('plan_digest') != plan['digest'] or request.get('target') != plan['target']
                or plan['action'] != action + '-assessment' or plan['target'] != owner.target(record, plan['action'])
                or plan['source'] != owner.followups.read_assessment_record(aid)['source']):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'This assessment request does not match its exact source, binding and action.')
        return action, raw, owner, request, record

    def _native(self, request_id, *, browser=None):
        selected = self._native_membership(request_id, browser=browser)
        action, raw, owner, request, record = selected
        if owner.read(record['id']) != record:
            raise Refused('CURRENT_REQUEST_REQUIRED', 'The current assessment binding changed during validation.')
        return selected

    def read(self, request_id):
        if not _native_id(request_id):
            return self.applications.read(request_id, reader=self.reader)
        action, raw, owner, request, record = self._native(request_id)
        entry = deepcopy(request)
        entry['id'] = record['id']
        return dict(version=1, id=request_id, intent=action, kind='assessment', by=request['by'],
                    applications={record['id']: entry})

    def execution_entry(self, request_id, pid):
        native = _native_id(request_id)
        if native:
            from followups import Followups
            request = Followups(self.root).status(native[1])
            if request.get('target', {}).get('assessment_id') != pid:
                raise Refused('CURRENT_REQUEST_REQUIRED', 'The actual request names a different assessment.')
            return request
        return self.applications.read(request_id)['applications'][pid]

    def selection(self, request_id, pid, *, intent=None, state='pending'):
        if not _native_id(request_id):
            return self.applications.selection(request_id, pid, intent=intent, state=state)
        action, raw, owner, request, record = self._native(request_id)
        if record['id'] != pid or (intent is not None and intent != action):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'The current assessment request does not name this target/action.')
        owner.pending(raw, pid, action=action, state=state)
        return self.read(request_id)

    def owned(self, request_id, pid, action):
        if _native_id(request_id):
            selected, raw, owner, request, record = self._native_membership(request_id)
            if selected != action or record['id'] != pid:
                raise Refused('CURRENT_REQUEST_REQUIRED', 'This request does not name the assessment action.')
            binding = record['binding']
            return dict(id=pid, company_key=binding['company_key'], company_revision=binding['company_revision'],
                        site=binding['adapter_site'])
        request = self.read(request_id)
        if request.get('by') not in PERSON_BY or request.get('intent') != action or pid not in request.get('applications', {}):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'This user request does not name this company action.')
        pid = slug(pid)
        from workspace import Workspace, company, company_identity
        root = Workspace(self.root)
        path = root.data / 'postings' / (pid + '.json')
        if not path.resolve().is_relative_to(self.root):
            raise Refused('WORKSPACE_PATH', 'The company record must remain in this workspace.')
        rec = self._read_json(path)
        if not isinstance(rec, dict) or rec.get('id') != pid:
            raise Refused('NOT_FOUND', 'No owned application record.')
        selected = company(self.root, rec, reader=self.reader)
        identity = company_identity(rec, selected)
        site = selected.get('adapter') or rec.get('adapter') or rec.get('site')
        if not all(isinstance(value, str) and value.strip() for value in (identity, site)):
            raise Refused('COMPANY_SCOPE', 'The application needs an explicit company and adapter site.')
        from workflow import digest
        revision = digest({'company': identity, 'name': rec.get('company'),
                           'identity_revision': selected.get('identity_revision')})
        return dict(id=pid, company_key=identity, company_revision=revision, site=site)

    @staticmethod
    def snapshot(owner, pid):
        from assessment_work import AssessmentWork
        if isinstance(owner, AssessmentWork):
            return owner.native.snapshot(pid)
        return CurrentRequests.snapshot(owner, pid)

    def validate(self, owner, request_id, pid, *, state='pending'):
        if _native_id(request_id):
            return self.selection(request_id, pid, intent=_native_id(request_id)[0], state=state)
        return self.applications.validate(owner, request_id, pid, state=state)

    def bind(self, owner, request_id, pid):
        """One-tap applications only (CurrentRequests.bind); assessments have no one tap."""
        if _native_id(request_id):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'An assessment request is never a one-tap request.')
        return self.applications.bind(owner, request_id, pid)

    def finish(self, request_id, pid, *, state, only_pending=False, **kwargs):
        if not _native_id(request_id):
            return self.applications.finish(request_id, pid, state=state, only_pending=only_pending, **kwargs)
        action, raw, owner, request, record = self._native(request_id)
        if only_pending and request['state'] != 'pending':
            return request
        if state == 'completed':
            raise Refused('ASSESSMENT_EVIDENCE', 'Assessment completion needs the actual native receipt.')
        return owner.finalize(raw, pid, state=state, receipt=dict(id=pid, state=state, **kwargs))

    def project(self, request_id, pid, work, *, browser):
        action, raw, owner, request, record = self._native(request_id, browser=browser)
        if record['id'] != pid:
            raise Refused('ASSESSMENT_EVIDENCE', 'The actual result names a different assessment.')
        if request['state'] == 'cancelled' and not request.get('execution_started_at'):
            return request  # Preserve the person's terminal cancellation, as application projection does.
        state = 'completed' if work['state'] in ('filled', 'submitted') else work['state']
        return owner.finalize(raw, pid, state=state, receipt=work.get('native_receipt', work))

    @staticmethod
    def _cancelled_fill_request(action, raw, entry, latest_raw):
        from assessment_native import require, text
        from followups import Followups
        require(action == 'fill' and entry.get('state') == 'cancelled'
                and entry.get('cancelled_by') in PERSON_BY and text(entry.get('finished_at'))
                and latest_raw == raw and not any(key in entry for key in
                    ('claimed_at', 'execution_started_at', 'intent', 'execution', 'receipt')),
                'COMPANY_RESULT_UNVERIFIED')
        # Membership already binds this target to the actual owned native record.
        marker = Followups._fill_mutation(entry, assessment_id=entry['target']['assessment_id'],
                                         binding_digest=entry['target']['binding_digest'])
        require(marker is None or marker['state'] == 'verified', 'COMPANY_RESULT_UNVERIFIED')

    def _native_terminal(self, scope, attempt):
        """Validate existing local terminal evidence; never bind or read a browser."""
        from assessment_native import require, hexid
        from integrations import Agents, OpenCLIBrowser
        from workflow import digest
        action, raw, native, entry, record = self._native_membership(scope['current_request_id'])
        pid, binding = record['id'], record['binding']
        require(action == scope['action'] and pid == scope['application_id'] and
                all(scope[k] == binding[v] for k, v in (('company_key','company_key'),
                    ('company_revision','company_revision'), ('site','adapter_site'))), 'COMPANY_SCOPE_STALE')
        work = attempt.get('work_receipt')
        require(isinstance(work, dict) and work.get('id') == pid and work.get('state') == attempt.get('state')
                and work['state'] in ('filled','submitted','held'), 'COMPANY_RESULT_UNVERIFIED')
        cancelled = entry.get('state') == 'cancelled'
        require(entry.get('state') in ('pending','completed','held','cancelled'), 'COMPANY_RESULT_UNVERIFIED')
        observed = self._read_json(native._path(pid, 'observations'))
        if observed is not None:
            require(isinstance(observed, dict) and type(observed.get('version')) is int and observed['version'] == 1
                    and observed.get('assessment_id') == pid and observed.get('binding_digest') == record['binding_digest'],
                    'COMPANY_RESULT_UNVERIFIED')
            require('io' not in observed or (isinstance(observed['io'], dict)
                    and observed['io'].get('state') == 'verified'), 'COMPANY_RESULT_UNVERIFIED')
        plan = native.followups.plan(entry['plan_id'])
        assistance = native.followups.read_assessment_record(pid)
        source = assistance['source']
        cached = self._read_json(native.followups._path('observations', digest([source['account'], source['message_id']])+'.json'))
        if cached is not None:
            native.followups._saved_source(cached)
            require((cached['account'], cached['message_id']) == (source['account'], source['message_id']),
                    'COMPANY_RESULT_UNVERIFIED')
        latest = self._read_json(native.followups._path('latest.json'), {})
        require(isinstance(latest, dict), 'COMPANY_RESULT_UNVERIFIED')
        latest_raw = latest.get(native.followups._request_slot(plan))
        try:
            native.read(pid)
            source_state = 'current'
        except Refused as error:
            if error.code != 'FOLLOWUP_STALE': raise
            source_state = 'stale'
        snapshot = None
        knowledge = None
        if cancelled:
            self._cancelled_fill_request(action, raw, entry, latest_raw)
            require(work['state'] in ('filled','held') and 'submission_snapshot' not in attempt
                    and not any(key in (observed or {}) for key in
                        ('final_receipt','final_request_id')), 'COMPANY_RESULT_UNVERIFIED')
            if work['state'] == 'filled':
                snapshot = native.fill(pid)  # Historical stamp, not current readiness/facts/files.
                require(snapshot.get('complete') is True and snapshot == attempt.get('snapshot')
                        and work.get('native_receipt') == dict(assessment_id=pid,
                            snapshot_digest=snapshot['digest'], browser=snapshot['browser']), 'COMPANY_RESULT_STALE')
        elif work['state'] == 'filled':
            require(action == 'fill' and entry['state'] == 'pending', 'COMPANY_RESULT_UNVERIFIED')
            native.pending(raw, pid, action='fill')
            snapshot = native.snapshot(pid)  # Fresh local facts/files; no BrowserOwner/native IO.
            require(snapshot == attempt.get('snapshot') and work.get('native_receipt') == dict(
                assessment_id=pid, snapshot_digest=snapshot['digest'], browser=snapshot['browser']), 'COMPANY_RESULT_STALE')
            from assessment_work import assessment_definition, assessment_knowledge
            from runtime import RegularReader
            from site_adapters import SiteAdapters
            knowledge = assessment_knowledge(binding, reader=RegularReader(SiteAdapters().root.resolve()))
            steps = (observed or {}).get('steps')
            require(isinstance(steps, list) and steps and isinstance(steps[-1], dict), 'COMPANY_RESULT_UNVERIFIED')
            definition, _ = assessment_definition(steps[-1], binding=binding,
                context=native.followups.read_assessment_source(pid)['assessment'], knowledge=knowledge)
            require(definition == snapshot['definition'], 'COMPANY_RESULT_STALE')
        elif work['state'] == 'submitted':
            receipt = work.get('native_receipt')
            intent = entry.get('intent')
            require(action == 'submit' and entry['state'] == 'completed' and entry.get('execution_started_at')
                    and isinstance(intent, dict) and intent.get('request_id') == raw and intent.get('attempted_at')
                    and isinstance(receipt, dict) and receipt.get('career_submit') is True
                    and receipt.get('click_method') == 'guarded-dom' and hexid(receipt.get('nonce'), 64)
                    and entry.get('receipt') == receipt and attempt.get('submission_snapshot') == receipt,
                    'COMPANY_RESULT_UNVERIFIED')
            snapshot = native.fill(pid)
            require(entry.get('execution') == snapshot and isinstance(observed, dict)
                    and observed.get('final_request_id') == raw and observed.get('final_receipt') == receipt,
                    'COMPANY_RESULT_UNVERIFIED')
        else:
            require(entry['state'] == 'pending' and not entry.get('execution_started_at')
                    and not entry.get('claimed_at') and not entry.get('intent')
                    and not (observed or {}).get('final_receipt'), 'COMPANY_RESULT_UNVERIFIED')
        if snapshot is not None:
            require(isinstance(observed, dict) and observed.get('definition') == snapshot.get('definition')
                    and snapshot.get('binding_digest') == record['binding_digest']
                    and snapshot.get('assistance_digest') == record['assistance_digest']
                    and snapshot.get('context_digest') == binding['context_digest'], 'COMPANY_RESULT_UNVERIFIED')
        if snapshot is not None and not cancelled:
            lease = snapshot.get('browser')
            require(isinstance(lease, dict) and isinstance(lease.get('handle'), str), 'ASSESSMENT_BROWSER_CHANGED')
            # Reuse the component's private-lease validator; construction performs no native IO.
            browser = OpenCLIBrowser({}, root=self.root)
            private = Agents._private_path(self.root, '.private/browser/' + lease['handle'] + '.json')
            browser.state = self._read_json(private)
            require(isinstance(browser.state, dict), 'ASSESSMENT_BROWSER_CHANGED')
            from assessment_native import NativeAssessments
            require(NativeAssessments(self.root, browser=browser, reader=self.reader)._owner(record) == lease, 'ASSESSMENT_BROWSER_CHANGED')
        evidence = dict(version=1, kind='native-assessment-terminal', request=digest(entry), plan=digest(plan),
            binding=digest(record), assistance=digest(assistance), current_source=digest(cached),
            observation=digest(observed), snapshot=digest(snapshot), source_current_state=source_state,
            facts=(snapshot or {}).get('facts_digest'), files=digest((snapshot or {}).get('files')),
            metadata=digest(knowledge),
            latest_request=scope['current_request_id'] if latest_raw == raw else None, latest_raw=digest(latest_raw))
        if cancelled:
            evidence.update(kind='native-assessment-cancellation',
                reconciliation_kind='person-cancelled-native-fill', prior_work_state=work['state'])
            work = dict(id=pid, state='cancelled', cancellation=dict(version=1,
                kind='person-cancelled-native-fill', request_id=raw, request_digest=digest(entry),
                prior_attempt_digest=digest(attempt), prior_work_state=work['state'], prior_work_digest=digest(work)))
        return evidence, deepcopy(work), entry

    def project_recovered(self, scope, work, result):
        """Closed local projection after the broker re-verifies its recovery tuple."""
        from assessment_native import require, hexid
        action, raw, native, entry, record = self._native_membership(scope['current_request_id'])
        pid = record['id']
        owned = self.owned(scope['current_request_id'], pid, action)
        require(pid == scope['application_id'] and action == scope['action'] and work.get('company_scope') == scope
                and all(owned[k] == scope[k] for k in ('company_key','company_revision','site'))
                and work.get('id') == pid and isinstance(result, dict) and set(result) == {'attempt_nonce'}
                and isinstance(result['attempt_nonce'], str) and hexid(work.get('recovery_evidence_digest'), 64),
                'COMPANY_RESULT_UNVERIFIED')
        if work['state'] == 'cancelled':
            from workflow import digest
            plan = native.followups.plan(entry['plan_id'])
            latest = self._read_json(native.followups._path('latest.json'), {})
            require(isinstance(latest, dict), 'COMPANY_RESULT_UNVERIFIED')
            self._cancelled_fill_request(action, raw, entry, latest.get(native.followups._request_slot(plan)))
            cancellation = work.get('cancellation')
            require(isinstance(cancellation, dict) and set(cancellation) == {'version','kind','request_id',
                    'request_digest','prior_attempt_digest','prior_work_state','prior_work_digest'}
                    and type(cancellation['version']) is int and cancellation['version'] == 1
                    and cancellation['kind'] == 'person-cancelled-native-fill'
                    and cancellation['request_id'] == raw and cancellation['request_digest'] == digest(entry)
                    and cancellation['prior_work_state'] in ('filled','held')
                    and hexid(cancellation['prior_attempt_digest'], 64)
                    and hexid(cancellation['prior_work_digest'], 64), 'COMPANY_RESULT_UNVERIFIED')
            return entry  # Personal cancellation is already durable; never manufacture it here.
        if work['state'] == 'submitted':
            require(entry['state'] == 'completed' and entry.get('execution_started_at')
                    and entry.get('receipt') == work.get('native_receipt'), 'COMPANY_RESULT_UNVERIFIED')
            return entry
        require(work['state'] in ('filled','held') and entry['state'] == 'pending'
                and not entry.get('execution_started_at') and not entry.get('claimed_at'), 'COMPANY_RESULT_UNVERIFIED')
        if work['state'] == 'filled':
            native.pending(raw, pid, action='fill')
            snapshot = native.snapshot(pid)
            require(work.get('native_receipt') == dict(assessment_id=pid, snapshot_digest=snapshot['digest'],
                    browser=snapshot['browser']), 'COMPANY_RESULT_STALE')
        return native.followups.finish_native(raw, pid,
            state='completed' if work['state'] == 'filled' else 'held', receipt=work.get('native_receipt', work))

    def freeze_uncertain(self, request_id, pid, work):
        from assessment_native import NativeAssessments
        native = _native_id(request_id)
        if native:
            owner = NativeAssessments(self.root)
            request = owner.followups.status(native[1])
            if request['state'] not in ('completed', 'uncertain'):
                owner.finalize(native[1], pid, state='uncertain', receipt=work)

    def verify_submission(self, request_id, pid, work):
        action, raw, owner, request, record = self._native(request_id)
        if (action != 'submit' or record['id'] != pid or request['state'] != 'completed'
                or not request.get('execution_started_at') or request.get('receipt') != work.get('native_receipt')):
            raise Refused('COMPANY_RESULT_UNVERIFIED', 'No confirmed consumed assessment final matches this scope.')
