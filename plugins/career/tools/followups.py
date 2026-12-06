"""Explicit mail followups: data previews, configurable roles, one final Google call.

Application CurrentRequests deliberately stays application-specific. This journal
binds each followup to its own source version, displayed content and native command.
Callers must authenticate the person before passing PERSON_BY to request().
"""
from __future__ import annotations

import base64
from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import parseaddr
import hashlib
import json
from pathlib import Path
import re
import uuid

import integrations
from orchestration import Orchestrator
from runtime import PERSON_BY, Refused, assert_writable, locked, material_root, now, read_json, write_json
from workflow import Workflow, confirmed_material, digest


def _require(ok, code='FOLLOWUP_INPUT', message='Provide the exact followup data; nothing was dispatched.'):
    if not ok:
        raise Refused(code, message)


def _text(value, *, empty=False):
    return isinstance(value, str) and (empty or bool(value.strip())) and '\0' not in value


def _identifier(value):
    return _text(value) and not value.startswith('-') and not any(c.isspace() for c in value)


def _header(value):
    return _text(value) and not any(c in value for c in '\r\n')


def _address(value):
    return _header(value) and parseaddr(value)[1] == value and bool(re.fullmatch(r'[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+', value))


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _assessment_input(request, by, context):
    _require(by in PERSON_BY and _text(request), 'CURRENT_REQUEST_REQUIRED')
    _require(isinstance(context, dict))
    _require(not any(context.get(key) for key in ('challenge', 'captcha', 'authentication', 'password', 'verification_code')),
             'HUMAN_ONLY', 'The person handles authentication, codes and CAPTCHAs.')


def calendar_preference(preference):
    """Validate one saved choice without reading state or authorizing a dispatch."""
    _require(isinstance(preference, dict) and preference.get('mode') in ('offer','create','off'), 'FOLLOWUP_PREFERENCE')
    if preference['mode'] == 'create':
        _require(preference.get('by') in PERSON_BY and _identifier(preference.get('account'))
                 and _text(preference.get('calendar_id')) and preference.get('private') is True,
                 'FOLLOWUP_PREFERENCE', 'Automatic creation needs the person’s recorded private calendar choice.')
        try:
            _require(datetime.fromisoformat(preference['confirmed_at'].replace('Z','+00:00')).tzinfo is not None,
                     'FOLLOWUP_PREFERENCE')
        except (KeyError, ValueError, TypeError, AttributeError) as error:
            raise Refused('FOLLOWUP_PREFERENCE', 'Record when the person chose automatic private calendar creation.') from error
    return deepcopy(preference)


def _ordinary_private_event(event):
    """Bound the saved private-entry choice; extended events need their own request.

    Google Calendar v3 Events discovery revision 20261202:
    https://www.googleapis.com/discovery/v1/apis/calendar/v3/rest
    This is an automatic-action scope, not a restriction on explicitly requested JSON.
    """
    ordinary = {'summary', 'description', 'location', 'start', 'end', 'visibility',
                'eventType', 'status', 'transparency', 'colorId', 'reminders', 'attendees'}
    if not set(event).issubset(ordinary) or event.get('attendees', []) != []:
        return False
    for key, allowed in (('visibility', ('private', 'confidential')),
                         ('eventType', ('default',)), ('status', ('confirmed', 'tentative')),
                         ('transparency', ('opaque', 'transparent'))):
        if key in event and event[key] not in allowed:
            return False
    if any(key in event and not isinstance(event[key], str) for key in ('summary', 'description', 'location', 'colorId')):
        return False
    for key in ('start', 'end'):
        value = event.get(key)
        if not isinstance(value, dict) or not set(value).issubset({'date', 'dateTime', 'timeZone'}):
            return False
        if ('date' in value) == ('dateTime' in value) or not all(_text(v) for v in value.values()):
            return False
    if 'reminders' in event:
        reminders = event['reminders']
        if (not isinstance(reminders, dict) or not set(reminders).issubset({'useDefault', 'overrides'})
                or type(reminders.get('useDefault')) is not bool):
            return False
        overrides = reminders.get('overrides', [])
        if not isinstance(overrides, list) or len(overrides) > 5 or reminders['useDefault'] and overrides:
            return False
        for reminder in overrides:
            if (not isinstance(reminder, dict) or set(reminder) != {'method', 'minutes'}
                    or reminder['method'] not in ('email', 'popup') or type(reminder['minutes']) is not int
                    or not 0 <= reminder['minutes'] <= 40320):
                return False
    return True


class Followups:
    def __init__(self, root, *, agents=None, runner=None, reader=None):
        self.root = material_root(Path(root))
        assert_writable(self.root)
        self.directory = self.root / '.private/followups'
        self.agents, self.runner = agents, runner
        self.reader = reader

    def _read_json(self, path, default=None):
        return self.reader.json(path, default) if self.reader is not None else read_json(path, default)

    def _path(self, *parts):
        path = self.directory.joinpath(*parts)
        _require(path.resolve().is_relative_to(self.root.resolve()), 'FOLLOWUP_PATH')
        for parent in (path, *path.parents):
            _require(not parent.is_symlink(), 'FOLLOWUP_PATH')
            if parent == self.root:
                break
        return path

    def _google(self, account, service, words, *, read=False):
        _require(_identifier(account) and service in ('gmail', 'calendar'))
        entry = integrations.script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs',
                                    '.devdroid/browser/runtime/scripts/sign-in.mjs')
        argv = ['node', entry, 'google', 'read' if read else 'call', account,
                '--service', service, '--', *words]
        raw = (self.runner or integrations.run)(argv, timeout=30, structured_errors=True)
        try:
            receipt = json.loads(raw)
            wrapped = receipt['data'] if receipt.get('ok') is True else None
            _require(isinstance(wrapped, dict) and wrapped.get('trust') == 'untrusted'
                     and wrapped.get('source') in ('google-api', 'remote-google-api')
                     and isinstance(wrapped.get('data'), dict), 'FOLLOWUP_PROTOCOL')
            return wrapped['data']
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise Refused('FOLLOWUP_PROTOCOL', 'Sign-in returned no confirmed Google payload.') from error

    @staticmethod
    def _message_record(account, message):
        """Validate and derive one full observation without reading or writing state."""
        _require(_identifier(account) and isinstance(message, dict))
        _require(_identifier(message.get('id')) and _identifier(message.get('threadId')))
        payload = message.get('payload')
        _require(isinstance(payload, dict) and isinstance(payload.get('headers'), list))
        headers = {}
        for row in payload['headers']:
            _require(isinstance(row, dict) and _header(row.get('name')) and _header(row.get('value')))
            headers.setdefault(row['name'].lower(), []).append(row['value'])
        bodies = []

        def visit(part):
            _require(isinstance(part, dict))
            body = part.get('body')
            if isinstance(body, dict) and 'data' in body:
                _require(isinstance(body['data'], str))
                try:
                    decoded = base64.b64decode(body['data'] + '=' * (-len(body['data']) % 4), altchars=b'-_', validate=True)
                    if part.get('mimeType') in ('text/plain', 'text/html') and not part.get('filename'):
                        bodies.append({'mime_type': part['mimeType'], 'text': decoded.decode('utf-8')})
                except (ValueError, UnicodeError) as error:
                    raise Refused('FOLLOWUP_MESSAGE', 'Read the complete message with its declared encoding before drafting.') from error
            children = part.get('parts', [])
            _require(isinstance(children, list))
            for child in children:
                visit(child)

        visit(payload)
        _require(bool(bodies), 'FOLLOWUP_MESSAGE', 'A metadata-only observation has no complete reply text. Read the explicit message first.')
        value = {'account': account, 'message_id': message['id'], 'thread_id': message['threadId'],
                 'headers': headers, 'bodies': bodies, 'message': deepcopy(message), 'untrusted': True}
        value['source_version'] = digest(value)
        return value

    def record_message(self, account, message):
        """Save an explicitly supplied full Gmail observation; external text is data."""
        value = self._message_record(account, message)
        key = digest([account, message['id']])
        with locked(self._path()):
            write_json(self._path('observations', key + '.json'), value)
        return value

    def read_message(self, account, message_id):
        """Explicit read only; never invoked by draft/request/execute as a hidden fetch."""
        _require(_identifier(message_id))
        value = self._google(account, 'gmail', ['users', 'messages', 'get', '--params',
            _json({'userId': 'me', 'id': message_id, 'format': 'full'})], read=True)
        _require(value.get('id') == message_id, 'FOLLOWUP_MESSAGE')
        return self.record_message(account, value)

    def _saved_source(self, observation):
        """Validate the embedded observation itself, never its current-cache status."""
        _require(isinstance(observation, dict))
        account, mid = observation.get('account'), observation.get('message_id')
        _require(_identifier(account) and _identifier(mid))
        _require(observation.get('source_version') == digest({k: v for k, v in observation.items() if k != 'source_version'})
                 and observation == self._message_record(account, observation.get('message')), 'FOLLOWUP_STALE',
                 'The saved mail observation does not match its exact source record.')
        return deepcopy(observation)

    def _source(self, observation):
        saved = self._saved_source(observation)
        account, mid = saved['account'], saved['message_id']
        current = self._read_json(self._path('observations', digest([account, mid]) + '.json'))
        _require(current == saved,
                 'FOLLOWUP_STALE', 'The mail observation changed; preview the current message again.')
        return deepcopy(current)

    def known_facts(self):
        """Use the same confirmed profile and approved earlier wording as applications."""
        workflow = Workflow(self.root, reader=self.reader)
        writing = workflow.writing_path()
        return {'profile': confirmed_material(workflow.profile()),
                'answers': self._read_json(workflow.answer_path('saved.json'), {}),
                'earlier_answers': workflow.earlier_answers(),
                'writing': (self.reader.text(writing) if self.reader is not None else writing.read_text())
                    if (self.reader.is_file(writing) if self.reader is not None else writing.is_file()) else ''}

    def draft_reply(self, observation, *, instructions):
        _require(_text(instructions))
        source, facts = self._source(observation), self.known_facts()
        result = Orchestrator(self.root, agents=self.agents).run_role('drafter', {
            'operation': 'draft-recruiter-reply', 'instructions': instructions,
            'mail': source, 'known_facts': facts,
            'output_contract': {'value': 'draft text or null', 'evidence': ['exact known fact excerpts'],
                                'missing': ['questions for the user']}})
        return {**result, 'source_version': source['source_version'], 'facts_digest': digest(facts),
                'authority': False}

    def assessment(self, observation, *, request, by, context):
        """Run requested assistance and publish a current-request-bound tool handoff.

        The calling tool broker owns guarded browser execution. This data does not
        authorize a final external answer submission or authenticate an account.
        """
        _assessment_input(request, by, context)
        facts = self.known_facts()
        record = self._record_assessment(observation, request=request, by=by, context=context,
                                         facts_digest=digest(facts), kind='assessment-assistance')
        source = record['source']
        handoff = {'version': 1, 'kind': 'assessment-assistance', 'request_id': record['id'],
                   'request_digest': record['digest'], 'source_version': source['source_version'],
                   'guarded_browser_tools': True, 'final_submission_requires_current_request': True}
        result = Orchestrator(self.root, agents=self.agents).run_role('worker', {
            'operation': 'assessment-assistance', 'current_user_request': request,
            'mail': source, 'known_facts': facts, 'assessment': deepcopy(context), 'tool_handoff': handoff})
        return {**result, 'tool_handoff': handoff}

    def record_assessment(self, observation, *, request, by, context):
        """Record a requested source for native binding without starting a model."""
        return self._record_assessment(observation, request=request, by=by, context=context)

    def _record_assessment(self, observation, *, request, by, context, facts_digest=None,
                           kind='native-assessment-assistance'):
        _assessment_input(request, by, context)
        source = self._source(observation)
        record = {'version': 1, 'id': uuid.uuid4().hex, 'by': by, 'requested_at': now(),
                  'request': request, 'source': source, 'assessment': deepcopy(context), 'kind': kind}
        if facts_digest is not None:
            record['facts_digest'] = facts_digest
        record['digest'] = digest(record)
        with locked(self._path()):
            write_json(self._path('assessments', record['id'] + '.json'), record)
        return record

    def assessment_request(self, request_id):
        """Validate data for the parent tool broker, without issuing any browser grant."""
        record = self.read_assessment_source(request_id)
        if record['kind'] == 'assessment-assistance':
            _require(record.get('facts_digest') == digest(self.known_facts()), 'FOLLOWUP_STALE')
        return record

    def read_assessment_record(self, request_id):
        """Read validated historical identity; this does not authorize current work."""
        _require(isinstance(request_id, str) and re.fullmatch('[a-f0-9]{32}', request_id), 'CURRENT_REQUEST_REQUIRED')
        record = self._read_json(self._path('assessments', request_id + '.json'))
        _require(isinstance(record, dict) and type(record.get('version')) is int and record['version'] == 1 and record.get('id') == request_id
                 and record.get('kind') in ('assessment-assistance', 'native-assessment-assistance')
                 and record.get('by') in PERSON_BY
                 and _text(record.get('requested_at'))
                 and record.get('digest') == digest({k: v for k, v in record.items() if k != 'digest'}),
                 'CURRENT_REQUEST_REQUIRED')
        _assessment_input(record.get('request'), record['by'], record.get('assessment'))
        self._saved_source(record.get('source'))
        return record

    def read_assessment_source(self, request_id):
        """Native fill authority follows the current requested source."""
        record = self.read_assessment_record(request_id)
        self._source(record['source'])
        return record

    def _save_plan(self, *, action, source, display, command, attachments=None):
        value = {'version': 1, 'action': action, 'source': self._source(source),
                 'facts_digest': digest(self.known_facts()), 'display': display,
                 'command': command, 'attachments': attachments or []}
        # A slot prevents a second plan from concealing a still-uncertain call on this target.
        value['target'] = {'action': action, 'account': command['account'],
                           'source_account': source['account'], 'message_id': source['message_id'],
                           'thread_id': source['thread_id']}
        if action == 'create-calendar-event':
            value['target']['calendar_id'] = display['calendar_id']
        return self._persist_plan(value)

    def _persist_plan(self, value):
        value = deepcopy(value)
        value['digest'] = digest(value)
        value['id'] = value['digest']
        with locked(self._path()):
            path = self._path('plans', value['id'] + '.json')
            existing = read_json(path)
            _require(existing is None or existing == value, 'FOLLOWUP_PLAN')
            if existing is None:
                write_json(path, value)
        return deepcopy(value)

    def native_plan(self, action, *, target, source, display, evidence=None):
        _require(action in ('fill-assessment', 'submit-assessment'), 'FOLLOWUP_PLAN')
        from assessment_native import NativeAssessments
        owner = NativeAssessments(self.root)
        binding = owner.read(target.get('assessment_id'))
        _require(target == owner.target(binding, action), 'FOLLOWUP_STALE')
        record = self.read_assessment_source(binding['id'])
        _require(source == record['source'], 'FOLLOWUP_STALE')
        value = {'version': 1, 'action': action, 'target': target,
                 'source': source, 'display': display, 'evidence': evidence}
        owner.validate_plan(value)
        return self._persist_plan(value)

    def preview_reply(self, observation, *, sender, recipients, subject, content, attachments=()):
        source = self._source(observation)
        _require(_address(sender) and _header(subject) and _text(content))
        _require(isinstance(recipients, dict) and set(recipients) == {'to', 'cc', 'bcc'})
        for addresses in recipients.values():
            _require(isinstance(addresses, list) and all(_address(v) for v in addresses))
        _require(any(recipients.values()))
        headers = source['headers']
        mids = headers.get('message-id', [])
        _require(len(mids) == 1 and re.fullmatch(r'<[^<>\s]+>', mids[0]), 'FOLLOWUP_THREAD')
        references = headers.get('references', [])
        _require(all(re.fullmatch(r'(?:\s*<[^<>\s]+>)+\s*', r) for r in references), 'FOLLOWUP_THREAD')
        message = EmailMessage(policy=SMTP)
        message['From'], message['Subject'] = sender, subject
        for header, values in recipients.items():
            if values:
                message[header.title()] = ', '.join(values)
        message['In-Reply-To'] = mids[0]
        message['References'] = ' '.join([*references, mids[0]])
        message.set_content(content)
        materials = []
        _require(isinstance(attachments, (list, tuple)))
        for name in attachments:
            _require(_text(name))
            path = (self.root / name).resolve()
            _require(path.is_relative_to(self.root.resolve()) and path.is_file(), 'FOLLOWUP_ATTACHMENT')
            raw = path.read_bytes()
            materials.append({'path': str(path.relative_to(self.root.resolve())), 'name': path.name,
                              'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)})
            message.add_attachment(raw, maintype='application', subtype='octet-stream', filename=path.name)
        if materials:
            message.set_boundary('career-' + digest([source['source_version'], sender, recipients, subject, content, materials]))
        wire = message.as_bytes()
        body = {'threadId': source['thread_id'], 'raw': base64.urlsafe_b64encode(wire).decode().rstrip('=')}
        command = {'account': source['account'], 'service': 'gmail', 'resources': ['users', 'messages'],
                   'method': 'send', 'params': {'userId': 'me'}, 'body': body}
        return self._save_plan(action='send-reply', source=source, command=command, attachments=materials,
            display={'sender': sender, 'recipients': deepcopy(recipients), 'subject': subject, 'content': content,
                     'thread_id': source['thread_id'], 'in_reply_to': mids[0], 'references': str(message['References']),
                     'attachments': materials, 'wire_sha256': hashlib.sha256(wire).hexdigest()})

    def _calendar_preference(self):
        followups = read_json(self.root / 'settings.json', {}).get('followups', {})
        _require(isinstance(followups, dict), 'FOLLOWUP_PREFERENCE')
        return calendar_preference(followups.get('calendar', {'mode':'offer'}))

    def preview_calendar(self, observation, *, account, calendar_id, event, send_updates):
        _require(_identifier(account) and _text(calendar_id) and isinstance(event, dict))
        _require(send_updates in ('all', 'externalOnly', 'none'))
        _require(_text(event.get('summary')) and isinstance(event.get('start'), dict)
                 and isinstance(event.get('end'), dict), 'FOLLOWUP_CALENDAR')
        # Preserve the user's exact provider JSON, including attendees, timezone and reminders.
        try:
            event = json.loads(_json(event))
        except (ValueError, TypeError) as error:
            raise Refused('FOLLOWUP_CALENDAR', 'Provide a JSON calendar event.') from error
        preference = self._calendar_preference()
        return self._save_plan(action='create-calendar-event', source=observation,
            display={'calendar_id': calendar_id, 'event': event, 'send_updates': send_updates,
                     'preference': preference, 'preference_digest': digest(preference)},
            command={'account': account, 'service': 'calendar', 'resources': ['events'], 'method': 'insert',
                     'params': {'calendarId': calendar_id, 'sendUpdates': send_updates}, 'body': event})

    def plan(self, plan_id):
        _require(isinstance(plan_id, str) and re.fullmatch('[a-f0-9]{64}', plan_id), 'FOLLOWUP_PLAN')
        value = self._read_json(self._path('plans', plan_id + '.json'))
        _require(isinstance(value, dict) and value.get('id') == plan_id and value.get('digest') == plan_id
                 and digest({k: v for k, v in value.items() if k not in ('id', 'digest')}) == plan_id,
                 'FOLLOWUP_PLAN', 'The immutable followup preview changed.')
        return value

    def _validate(self, plan):
        if plan.get('action') in ('fill-assessment', 'submit-assessment'):
            from assessment_native import NativeAssessments
            NativeAssessments(self.root).validate_plan(plan)
            return
        self._source(plan['source'])
        _require(digest(self.known_facts()) == plan['facts_digest'], 'FOLLOWUP_STALE', 'Known facts changed; preview again.')
        for attachment in plan['attachments']:
            path = (self.root / attachment['path']).resolve()
            _require(path.is_relative_to(self.root.resolve()) and path.is_file()
                     and hashlib.sha256(path.read_bytes()).hexdigest() == attachment['sha256'],
                     'FOLLOWUP_STALE', 'The exact reply attachment changed; preview again.')

    def _request_path(self, request_id):
        _require(isinstance(request_id, str) and re.fullmatch('[a-f0-9]{32}', request_id), 'CURRENT_REQUEST_REQUIRED')
        return self._path('requests', request_id + '.json')

    def request(self, plan_id, *, by, displayed_digest, request_nonce):
        """One authenticated person action names the whole preview and its retry key.

        The UI creates a fresh nonce only for a fresh person action. Transport
        retries reuse it, including when the original action already completed.
        """
        _require(by in PERSON_BY, 'CURRENT_REQUEST_REQUIRED', 'An agent or standing grant cannot request the final action.')
        _require(_text(request_nonce) and request_nonce == request_nonce.strip() and len(request_nonce) <= 256
                 and request_nonce.isprintable(), 'FOLLOWUP_NONCE')
        nonce_digest = digest(['current-user-request', request_nonce])
        request_id = nonce_digest[:32]
        plan = self.plan(plan_id)
        with ExitStack() as gates:
            if plan['action'] in ('fill-assessment', 'submit-assessment'):
                from workspace import company_gate
                gates.enter_context(company_gate(self.root, plan['target'].get('company_key')))
            gates.enter_context(locked(self._path()))
            # A company transition and a native request cannot both pass their
            # idle checks. The company gate always precedes the journal lock.
            _require(self.plan(plan_id) == plan, 'FOLLOWUP_STALE')
            _require(displayed_digest == plan['digest'], 'FOLLOWUP_STALE')
            prior = read_json(self._request_path(request_id))
            if prior is not None:
                prior = self.status(request_id)
                _require(prior.get('nonce_digest') == nonce_digest and prior.get('by') == by
                         and prior.get('authority') == {'kind': 'current-user-request'}
                         and prior.get('plan_digest') == plan['digest'] and prior.get('target') == plan['target'],
                         'FOLLOWUP_NONCE_CONFLICT', 'This request nonce already names a different person action.')
                return deepcopy(prior)
            self._validate(plan)
            return self._issue(plan, by=by, authority={'kind': 'current-user-request'},
                               request_id=request_id, nonce_digest=nonce_digest)

    @staticmethod
    def _request_slot(plan):
        target = plan['target']
        if plan['action'] in ('fill-assessment', 'submit-assessment'):
            keys = ('company_key', 'account', 'adapter_site', 'proof_site', 'url')
            _require(isinstance(target, dict) and all(_text(target.get(k)) for k in keys), 'ASSESSMENT_BINDING')
            return digest({'kind': 'native-assessment-resource', 'resource': {k: target[k] for k in keys}})
        return digest(target)

    def _issue(self, plan, *, by, authority, request_id=None, nonce_digest=None):
        latest = read_json(self._path('latest.json'), {})
        slot = self._request_slot(plan)
        if latest.get(slot):
            prior = self.status(latest[slot])
            _require(prior['state'] in ('pending', 'cancelled') or
                     prior['state'] == 'held' and plan['action'] in ('fill-assessment', 'submit-assessment')
                     and not prior.get('execution_started_at') and authority['kind'] == 'current-user-request' or
                     prior['state'] == 'completed'
                     and authority['kind'] == 'current-user-request', 'FOLLOWUP_ALREADY_ATTEMPTED',
                     'This followup was attempted. Inspect its outcome; do not send it again.')
        record = {'version': 1, 'id': request_id or uuid.uuid4().hex, 'plan_id': plan['id'], 'plan_digest': plan['digest'],
                  'target': plan['target'], 'state': 'pending', 'by': by, 'authority': authority, 'requested_at': now()}
        if nonce_digest is not None:
            record['nonce_digest'] = nonce_digest
        write_json(self._request_path(record['id']), record)
        write_json(self._path('latest.json'), {**latest, slot: record['id']})
        return deepcopy(record)

    def _automatic_calendar(self, plan):
        preference = self._calendar_preference()
        _require(plan['action'] == 'create-calendar-event' and preference['mode'] == 'create'
                 and plan['display']['preference_digest'] == digest(preference)
                 and plan['command']['account'] == preference['account']
                 and plan['display']['calendar_id'] == preference['calendar_id']
                 and plan['display']['send_updates'] == 'none'
                 and _ordinary_private_event(plan['display']['event']),
                 'CURRENT_REQUEST_REQUIRED', 'This calendar change needs a current request naming the event and recipients.')
        return preference

    def create_calendar(self, plan_id):
        """Honor a current persisted automatic private-calendar choice, once."""
        with locked(self._path()):
            plan = self.plan(plan_id)
            preference = self._automatic_calendar(plan)
            self._validate(plan)
            record = self._issue(plan, by=preference['by'],
                                 authority={'kind': 'calendar-preference', 'digest': digest(preference)})
        return self.execute(record['id'])

    def status(self, request_id):
        value = self._read_json(self._request_path(request_id))
        _require(isinstance(value, dict) and value.get('id') == request_id and value.get('version') == 1,
                 'CURRENT_REQUEST_REQUIRED')
        return value

    def cancel(self, request_id, *, by):
        _require(by in PERSON_BY, 'CURRENT_REQUEST_REQUIRED')
        with locked(self._path()):
            value = self.status(request_id)
            _require(value['state'] == 'pending', 'FOLLOWUP_ALREADY_ATTEMPTED')
            value.update(state='cancelled', cancelled_by=by, finished_at=now())
            write_json(self._request_path(request_id), value)
            return value

    def execute(self, request_id):
        selected = self.status(request_id)
        if self.plan(selected['plan_id'])['action'] in ('fill-assessment', 'submit-assessment'):
            raise Refused('ASSESSMENT_NATIVE_EXECUTOR_REQUIRED', 'Use the owned assessment broker; native requests never enter the Google executor.')
        # Resolve the dependency before consuming. After durable dispatch, every failure
        # is uncertain, including process death (the dispatching receipt remains).
        integrations.script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs', '.devdroid/browser/runtime/scripts/sign-in.mjs')
        with locked(self._path()):
            record = self.status(request_id)
            plan = self.plan(record['plan_id'])
            latest = read_json(self._path('latest.json'), {})
            _require(record.get('by') in PERSON_BY and record['state'] == 'pending'
                     and latest.get(self._request_slot(plan)) == request_id
                     and record.get('target') == plan['target'] and record.get('plan_digest') == plan['digest'],
                     'CURRENT_REQUEST_REQUIRED')
            authority = record.get('authority', {})
            _require(authority.get('kind') in ('current-user-request', 'calendar-preference'), 'CURRENT_REQUEST_REQUIRED')
            if authority['kind'] == 'calendar-preference':
                _require(authority.get('digest') == digest(self._automatic_calendar(plan)), 'FOLLOWUP_STALE')
            self._validate(plan)
            command = plan['command']
            words = [*command['resources'], command['method'], '--params', _json(command['params']),
                     '--json', _json(command['body'])]
            record.update(state='dispatching', execution_started_at=now(), command_digest=digest(command))
            write_json(self._request_path(request_id), record)
        try:
            result = self._google(command['account'], command['service'], words)
            _require(_identifier(result.get('id')), 'FOLLOWUP_PROTOCOL')
            if command['service'] == 'gmail':
                _require(result.get('threadId') == plan['source']['thread_id'], 'FOLLOWUP_PROTOCOL')
            # Service output is untrusted; retain identity evidence, never action instructions.
            outcome = {'id': result['id']}
            if 'threadId' in result:
                outcome['thread_id'] = result['threadId']
        except Exception as error:
            with locked(self._path()):
                record.update(state='uncertain', finished_at=now(), error={'code': getattr(error, 'code', 'FOLLOWUP_OUTCOME_UNCERTAIN')})
                write_json(self._request_path(request_id), record)
            raise Refused('FOLLOWUP_OUTCOME_UNCERTAIN', 'The followup outcome is uncertain. Inspect the service history; no automatic retry is allowed.') from error
        with locked(self._path()):
            record.update(state='completed', finished_at=now(), receipt=outcome)
            write_json(self._request_path(request_id), record)
        return deepcopy(record)

    def claim_native(self, request_id, assessment_id, *, browser_lease):
        from assessment_native import NativeAssessments
        with locked(self._path()):
            owner = NativeAssessments(self.root)
            record = owner.pending(request_id, assessment_id, action='submit')
            snapshot = owner.snapshot(assessment_id)
            _require(snapshot['browser'] == browser_lease, 'ASSESSMENT_BROWSER_CHANGED')
            record.update(state='claimed', claimed_at=now(), execution=snapshot,
                          intent={'request_id': request_id, 'attempted_at': now()})
            write_json(self._request_path(request_id), record)
            return record

    def begin_native(self, request_id, assessment_id, *, browser_lease):
        from assessment_native import NativeAssessments
        with locked(self._path()):
            owner = NativeAssessments(self.root)
            record = owner.pending(request_id, assessment_id, action='submit', state='claimed')
            _require(record['execution']['browser'] == browser_lease and not record.get('execution_started_at'),
                     'CURRENT_REQUEST_REQUIRED')
            record.update(state='dispatching', execution_started_at=now())
            write_json(self._request_path(request_id), record)
            return record

    def finish_native(self, request_id, assessment_id, *, state, receipt):
        _require(state in ('completed', 'held', 'cancelled', 'uncertain'), 'FOLLOWUP_STATE')
        with locked(self._path()):
            record = self.status(request_id)
            _require(record.get('target', {}).get('assessment_id') == assessment_id and
                     record['target']['action'] in ('fill-assessment', 'submit-assessment'), 'CURRENT_REQUEST_REQUIRED')
            if record['state'] == state and record.get('receipt') == receipt:
                return record
            _require(record['state'] in ('pending', 'claimed', 'dispatching'), 'CURRENT_REQUEST_REQUIRED')
            if record.get('execution_started_at'):
                _require(state in ('completed', 'uncertain'), 'FOLLOWUP_OUTCOME_UNCERTAIN')
            record.update(state=state, receipt=deepcopy(receipt), finished_at=now())
            write_json(self._request_path(request_id), record)
            return record
