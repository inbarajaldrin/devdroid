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
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.applications = CurrentRequests(self.root)
        self.directory = self.applications.directory  # Existing application admin views remain application-only.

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
        for pid, request_id in read_json(self.directory / 'latest.json', {}).items():
            request = self.applications.read(request_id)
            if request['applications'].get(pid, {}).get('state') in states:
                yield request_id, pid, request['intent']
        from followups import Followups
        followups = Followups(self.root)
        for slot, raw in read_json(followups._path('latest.json'), {}).items():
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
        owner = NativeAssessments(self.root, browser=browser)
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
            return self.applications.read(request_id)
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
        rec = read_json(path)
        if not isinstance(rec, dict) or rec.get('id') != pid:
            raise Refused('NOT_FOUND', 'No owned application record.')
        selected = company(self.root, rec)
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
