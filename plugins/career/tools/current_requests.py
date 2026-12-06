"""One current user request names exactly what may be submitted once."""
from copy import deepcopy
from contextlib import ExitStack
from pathlib import Path
import re
import uuid

from runtime import PERSON_BY, Refused, assert_writable, locked, now, read_json, slug, write_json


def fingerprint(value):
    from workflow import digest
    return digest(value)


class CurrentRequests:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.directory = self.root / '.private/current-requests'

    def _path(self, request_id):
        if not isinstance(request_id, str) or not re.fullmatch(r'[a-f0-9]{32}', request_id):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'Use the current user request returned by the tap or submission command.')
        return self.directory / (request_id + '.json')

    def read(self, request_id, *, reader=None):
        record = read_json(self._path(request_id), reader=reader)
        if not isinstance(record, dict) or record.get('version') != 1 or record.get('id') != request_id:
            raise Refused('CURRENT_REQUEST_REQUIRED', 'No current user request names this application.')
        return record

    @staticmethod
    def snapshot(workflow, pid):
        fill, review = workflow.fill(pid), workflow.review(pid)
        if not fill or not fill.get('complete', True) or not fill.get('rows'):
            raise Refused('REQUEST_PREVIEW', 'Preview the complete application before requesting submission.')
        return {'id':pid, 'fill_digest':fingerprint(fill), 'review_digest':fingerprint(review),
                'material_digest':workflow.material_digest(workflow.record(pid)),
                'approved_content':deepcopy(workflow.approval_content(fill))}

    def issue(self, workflow, applications, *, by, intent='submit'):
        assert_writable(self.root)
        if by not in PERSON_BY:
            raise Refused('CURRENT_REQUEST_REQUIRED', 'A standing grant or an agent cannot create the user’s current submission request.')
        if intent not in ('fill','submit','apply') or not isinstance(applications, list) or not applications:
            raise Refused('REQUEST_SELECTION', 'Name the applications in this current request.')
        entries = {}
        for application in applications:
            if not isinstance(application, dict):
                raise Refused('REQUEST_SELECTION', 'Provide application ids and their exact displayed digests.')
            pid = slug(application.get('id'))
            if pid in entries:
                raise Refused('REQUEST_SELECTION', 'Name each application once.')
            expected = deepcopy(application)
            if intent == 'submit':
                actual = self.snapshot(workflow, pid)
                if any(expected.get(key) != actual[key] for key in ('fill_digest','review_digest','material_digest')):
                    raise Refused('STALE_REQUEST', 'The application changed since the user previewed it.')
                expected = actual
            elif intent == 'apply':
                if (not isinstance(expected.get('approved_content'), dict) or
                        not isinstance(expected.get('material_digest'), str)):
                    raise Refused('REQUEST_PREVIEW', 'One tap requires the exact proposed answers and consent terms preview.')
                if expected['material_digest'] != workflow.material_digest(workflow.record(pid)):
                    raise Refused('STALE_REQUEST', 'The proposed application material changed.')
            else:
                rec = workflow.record(pid)
                expected = {'id':pid, 'url':(rec.get('posting') or {}).get('apply_url') or rec.get('url')}
            entries[pid] = {'state':'pending', **expected}
        from workspace import company, company_identity, company_gate
        def identities():
            result=set()
            for pid in entries:
                rec=workflow.record(pid)
                key=company_identity(rec,company(self.root,rec))
                if isinstance(key,str) and key.strip():result.add(key)
            return result
        keys=identities()
        with ExitStack() as gates:
            for key in sorted(keys):gates.enter_context(company_gate(self.root,key))
            if identities()!=keys:
                raise Refused('STALE_REQUEST','Company ownership changed while requesting these applications.')
            gates.enter_context(locked(self.directory))
            latest = read_json(self.directory / 'latest.json', {})
            for pid in entries:
                prior_id = latest.get(pid)
                if prior_id:
                    prior = self.read(prior_id)
                    if prior.get('applications', {}).get(pid, {}).get('state') == 'claimed':
                        raise Refused('REQUEST_IN_PROGRESS', 'The current application attempt needs its outcome before another request.')
            request_id = uuid.uuid4().hex
            record = {'version':1, 'id':request_id, 'intent':intent, 'by':by,
                      'requested_at':now(), 'applications':entries}
            write_json(self._path(request_id), record)
            write_json(self.directory / 'latest.json', {**latest, **dict.fromkeys(entries, request_id)})
            return record

    def selection(self, request_id, pid, *, intent=None, state='pending'):
        record = self.read(request_id)
        entry = record.get('applications', {}).get(pid)
        latest = read_json(self.directory / 'latest.json', {})
        if (record.get('by') not in PERSON_BY or not entry or entry.get('state') != state or
                latest.get(pid) != request_id or (intent is not None and record.get('intent') != intent)):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'This request is no longer current for this application.')
        return record

    def _checked_snapshot(self, workflow, request_id, pid, *, state='pending'):
        record = self.selection(request_id, pid, state=state)
        if record.get('intent') not in ('submit','apply'):
            raise Refused('CURRENT_REQUEST_REQUIRED', 'A request to fill never authorizes submission.')
        entry = record['applications'][pid]
        actual = self.snapshot(workflow, pid)
        keys = ('fill_digest','review_digest','material_digest') if record['intent'] == 'submit' else ('approved_content','material_digest')
        if any(entry.get(key) != actual.get(key) for key in keys):
            raise Refused('STALE_REQUEST', 'The answers, review, material or consent terms differ from the user’s current request.')
        if state=='claimed' and entry.get('execution')!={key:actual[key] for key in ('fill_digest','review_digest','material_digest')}:
            raise Refused('STALE_REQUEST','The live application proof changed after this final action was claimed.')
        return record,actual

    def validate(self, workflow, request_id, pid, *, state='pending'):
        return self._checked_snapshot(workflow,request_id,pid,state=state)[0]

    def claim(self, workflow, request_id, pid, *, browser=None):
        with locked(self.directory):
            record,actual = self._checked_snapshot(workflow, request_id, pid)
            record['applications'][pid].update(state='claimed', claimed_at=now(),
                execution={key:actual[key] for key in ('fill_digest','review_digest','material_digest')})
            if browser is not None: record['applications'][pid]['browser']=deepcopy(browser)
            write_json(self._path(request_id), record)
            return record

    def begin_action(self, workflow, request_id, pid, *, browser):
        """Consume the claimed final action before crossing the browser boundary once."""
        with locked(self.directory):
            record=self.validate(workflow,request_id,pid,state='claimed')
            entry=record['applications'][pid]
            if entry.get('browser') != browser or entry.get('execution_started_at'):
                raise Refused('CURRENT_REQUEST_REQUIRED','The final browser action was consumed or its owned context changed.')
            entry['execution_started_at']=now()
            write_json(self._path(request_id),record)
            return record

    def finish(self, request_id, pid, *, state, reason=None, only_pending=False):
        if state not in ('completed','held','cancelled','uncertain'):
            raise Refused('REQUEST_STATE', 'Use an observed final request state.')
        with locked(self.directory):
            record = self.read(request_id)
            entry = record.get('applications', {}).get(pid)
            if not entry:
                raise Refused('REQUEST_SELECTION', 'This request did not name that application.')
            if only_pending and (entry.get('state')!='pending' or entry.get('claimed_at')):
                return record
            entry.update(state=state, finished_at=now())
            if reason:
                entry['reason'] = str(reason)
            write_json(self._path(request_id), record)
            return record
