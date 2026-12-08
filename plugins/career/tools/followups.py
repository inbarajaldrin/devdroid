"""Explicit mail followups: data previews, configurable roles, one final Google call.

Application CurrentRequests deliberately stays application-specific. This journal
binds each followup to its own source version, displayed content and native command.
Callers must authenticate the person before passing PERSON_BY to request().
"""
from __future__ import annotations

import base64
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass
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
from runtime import PERSON_BY, Refused, RegularReader, assert_writable, locked, material_root, now, read_json, write_json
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


@dataclass(frozen=True)
class _NativeFillMutation:
    root: Path
    request_id: str
    assessment_id: str
    binding_digest: str
    field: str
    mutation_id: str


class Followups:
    def __init__(self, root, *, agents=None, runner=None, reader=None):
        self.root = material_root(Path(root))
        assert_writable(self.root)
        self.directory = self.root / '.private/followups'
        self.agents, self.runner = agents, runner
        self.reader = reader

    def _read_json(self, path, default=None, *, reader=None):
        selected = self.reader if reader is None else reader
        return selected.json(path, default) if selected is not None else read_json(path, default)

    def _path(self, *parts):
        path = self.directory.joinpath(*parts)
        _require(path.resolve().is_relative_to(self.root.resolve()), 'FOLLOWUP_PATH')
        for parent in (path, *path.parents):
            _require(not parent.is_symlink(), 'FOLLOWUP_PATH')
            if parent == self.root:
                break
        return path

    def _native_component(self):
        from assessment_native import NativeAssessments
        return NativeAssessments(self.root, reader=self.reader or RegularReader(self.root))

    @staticmethod
    def _fill_mutation(record, *, assessment_id, binding_digest):
        if 'fill_mutation' not in record:
            return None
        value = record['fill_mutation']
        _require(isinstance(value, dict) and {'version','id','assessment_id','binding_digest','field','state','started_at'} <= set(value)
                 and set(value) <= {'version','id','assessment_id','binding_digest','field','state','started_at','finished_at','error'}
                 and type(value['version']) is int and value['version'] == 1
                 and isinstance(value['id'], str) and bool(re.fullmatch('[a-f0-9]{32}', value['id']))
                 and value['assessment_id'] == assessment_id and value['binding_digest'] == binding_digest
                 and _text(value['field']) and _text(value['started_at'])
                 and value['state'] in ('running','verified','uncertain')
                 and (value['state'] == 'running' or _text(value.get('finished_at')))
                 and ('error' not in value or isinstance(value['error'], dict) and _text(value['error'].get('code'))),
                 'FOLLOWUP_OUTCOME_UNCERTAIN')
        return value

    def _native_fill_guard(self, plan):
        """Caller holds the Followups gate. Read the existing journal, never latest alone."""
        try:
            owner = self._native_component()
            local = owner.followups
            slot, observations = self._request_slot(plan), {}
            for path in local._path('requests').glob('*.json'):
                record = local.status(path.stem)
                saved = local.plan(record.get('plan_id'))
                _require(record.get('state') in ('pending','claimed','dispatching','completed','held','cancelled','uncertain'), 'FOLLOWUP_OUTCOME_UNCERTAIN')
                _require(record.get('target') == saved['target'] and record.get('plan_digest') == saved['digest'], 'FOLLOWUP_PLAN')
                if saved['action'] in ('send-reply','create-calendar-event'):
                    keys = {'action','account','source_account','message_id','thread_id'}
                    if saved['action'] == 'create-calendar-event':
                        keys.add('calendar_id')
                    _require(isinstance(saved['target'], dict) and set(saved['target']) == keys
                             and saved['target']['action'] == saved['action']
                             and all(_text(value) for value in saved['target'].values())
                             and 'fill_mutation' not in record, 'FOLLOWUP_OUTCOME_UNCERTAIN')
                    continue
                _require(saved['action'] in ('fill-assessment','submit-assessment'), 'FOLLOWUP_PLAN')
                action = saved['action'].split('-', 1)[0]
                aid = saved['target'].get('assessment_id')
                owner._request_envelope(record, saved, assessment_id=aid, action=action)
                mutation = self._fill_mutation(record, assessment_id=aid, binding_digest=saved['target']['binding_digest'])
                _require(mutation is None or action == 'fill', 'FOLLOWUP_OUTCOME_UNCERTAIN')
                resource = self._request_slot(saved)
                if resource != slot:
                    continue
                record, _, binding = owner._request_record(record['id'], aid, action=action)
                _require(record['state'] not in ('claimed','dispatching','uncertain')
                         and (mutation is None or action == 'fill' and mutation['state'] == 'verified'),
                         'FOLLOWUP_ALREADY_ATTEMPTED', 'Inspect the unresolved native action; do not repeat it.')
                key = (aid, binding['binding_digest'])
                if key not in observations:
                    observed = local._read_json(owner._path(aid, 'observations'))
                    if observed is not None:
                        _require(isinstance(observed, dict) and type(observed.get('version')) is int and observed['version'] == 1
                                 and observed.get('binding_digest') == binding['binding_digest']
                                 and observed.get('assessment_id', aid) == aid, 'FOLLOWUP_OUTCOME_UNCERTAIN')
                        io = observed.get('io')
                        _require('io' not in observed or isinstance(io, dict) and io.get('state') == 'verified',
                                 'FOLLOWUP_ALREADY_ATTEMPTED', 'The saved native mutation has no verified outcome.')
                    observations[key] = observed
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise Refused('FOLLOWUP_OUTCOME_UNCERTAIN', 'Inspect malformed native mutation history without replaying.') from None

    def begin_native_fill_mutation(self, request_id, assessment_id, *, binding_digest, field, observation):
        owner = self._native_component()
        with locked(self._path()):
            try:
                record = owner.pending(request_id, assessment_id, action='fill')
                plan = owner.followups.plan(record['plan_id'])
                self._native_fill_guard(plan)
                binding = owner.ownership(assessment_id)
                _require(binding['binding_digest'] == binding_digest and _text(field)
                         and isinstance(observation, dict) and type(observation.get('version')) is int and observation['version'] == 1
                         and observation.get('binding_digest') == binding_digest
                         and observation.get('assessment_id', assessment_id) == assessment_id,
                         'ASSESSMENT_BINDING')
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                raise Refused('FOLLOWUP_OUTCOME_UNCERTAIN', 'Inspect unreadable native admission evidence without dispatching.') from None
            marker = dict(version=1, id=uuid.uuid4().hex, assessment_id=assessment_id,
                binding_digest=binding_digest, field=field, state='running', started_at=now())
            record['fill_mutation'] = marker
            write_json(self._request_path(request_id), record)
            observation['io'] = dict(state='running', field=field)
            write_json(owner._path(assessment_id, 'observations'), observation)
            return _NativeFillMutation(self.root, request_id, assessment_id, binding_digest, field, marker['id'])

    def _native_fill_handle(self, mutation):
        _require(type(mutation) is _NativeFillMutation and mutation.root == self.root, 'CURRENT_REQUEST_REQUIRED')
        try:
            owner = self._native_component()
            record, plan, binding = owner._request_record(mutation.request_id, mutation.assessment_id, action='fill')
            marker = self._fill_mutation(record, assessment_id=binding['id'], binding_digest=binding['binding_digest'])
            _require(marker is not None and marker['id'] == mutation.mutation_id
                     and marker['field'] == mutation.field and marker['binding_digest'] == mutation.binding_digest,
                     'FOLLOWUP_OUTCOME_UNCERTAIN')
            return owner, record, plan, marker
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise Refused('FOLLOWUP_OUTCOME_UNCERTAIN', 'Inspect unreadable native mutation evidence without replaying.') from None

    def end_native_fill_mutation(self, mutation, *, observation):
        with locked(self._path()):
            owner, record, plan, marker = self._native_fill_handle(mutation)
            _require(record['state'] == 'pending' and marker['state'] == 'running', 'FOLLOWUP_OUTCOME_UNCERTAIN')
            owner.pending(mutation.request_id, mutation.assessment_id, action='fill')
            saved = owner.followups._read_json(owner._path(mutation.assessment_id, 'observations'))
            _require(isinstance(observation, dict) and saved == observation
                     and saved.get('io') == dict(state='running', field=mutation.field), 'FOLLOWUP_OUTCOME_UNCERTAIN')
            observation['io'] = dict(state='verified', field=mutation.field)
            write_json(owner._path(mutation.assessment_id, 'observations'), observation)
            record['fill_mutation'] = dict(marker, state='verified', finished_at=now())
            write_json(self._request_path(mutation.request_id), record)

    def uncertain_native_fill_mutation(self, mutation, *, error_code):
        with locked(self._path()):
            _require(_text(error_code), 'FOLLOWUP_OUTCOME_UNCERTAIN')
            _, record, _, marker = self._native_fill_handle(mutation)
            _require(marker['state'] in ('running','uncertain'), 'FOLLOWUP_OUTCOME_UNCERTAIN')
            if record['state'] == 'cancelled':
                record.setdefault('cancelled_at', record.get('finished_at'))
            record.update(state='uncertain', finished_at=now(),
                fill_mutation=dict(marker, state='uncertain', finished_at=now(), error={'code':error_code}))
            write_json(self._request_path(mutation.request_id), record)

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
        followups = read_json(self.root / 'settings.json', {}).get('followups') or {}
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

    def plan(self, plan_id, *, reader=None):
        _require(isinstance(plan_id, str) and re.fullmatch('[a-f0-9]{64}', plan_id), 'FOLLOWUP_PLAN')
        value = self._read_json(self._path('plans', plan_id + '.json'), reader=reader)
        _require(isinstance(value, dict) and value.get('id') == plan_id and value.get('digest') == plan_id
                 and digest({k: v for k, v in value.items() if k not in ('id', 'digest')}) == plan_id,
                 'FOLLOWUP_PLAN', 'The immutable followup preview changed.')
        return value

    def _validate(self, plan):
        if plan.get('action') in ('fill-assessment', 'submit-assessment'):
            self._native_component().validate_plan(plan)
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
        routing_reader = self.reader or RegularReader(self.root)
        plan = self.plan(plan_id, reader=routing_reader)
        native = plan['action'] in ('fill-assessment','submit-assessment')
        with ExitStack() as gates:
            if plan['action'] in ('fill-assessment', 'submit-assessment'):
                from workspace import company_gate
                gates.enter_context(company_gate(self.root, plan['target'].get('company_key')))
            gates.enter_context(locked(self._path()))
            # A company transition and a native request cannot both pass their
            # idle checks. The company gate always precedes the journal lock.
            _require(self.plan(plan_id, reader=routing_reader if native else None) == plan, 'FOLLOWUP_STALE')
            _require(displayed_digest == plan['digest'], 'FOLLOWUP_STALE')
            local = self._native_component().followups if native else self
            prior = local._read_json(self._request_path(request_id))
            if prior is not None:
                prior = local.status(request_id)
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
        native = plan['action'] in ('fill-assessment','submit-assessment')
        if native:
            self._native_fill_guard(plan)
        local = self._native_component().followups if native else self
        latest = local._read_json(self._path('latest.json'), {})
        slot = self._request_slot(plan)
        if latest.get(slot):
            prior = local.status(latest[slot])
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

    def status(self, request_id, *, reader=None):
        value = self._read_json(self._request_path(request_id), reader=reader)
        _require(isinstance(value, dict) and value.get('id') == request_id and value.get('version') == 1,
                 'CURRENT_REQUEST_REQUIRED')
        return value

    def cancel(self, request_id, *, by):
        _require(by in PERSON_BY, 'CURRENT_REQUEST_REQUIRED')
        with locked(self._path()):
            value = self.status(request_id, reader=self.reader or RegularReader(self.root))
            _require(value['state'] == 'pending', 'FOLLOWUP_ALREADY_ATTEMPTED')
            if value.get('target', {}).get('action') in ('fill-assessment','submit-assessment'):
                local = self._native_component().followups
                value = local.status(request_id)
                self._native_fill_guard(local.plan(value['plan_id']))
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
        with locked(self._path()):
            owner = self._native_component()
            record = owner.pending(request_id, assessment_id, action='submit')
            snapshot = owner.snapshot(assessment_id)
            _require(snapshot['browser'] == browser_lease, 'ASSESSMENT_BROWSER_CHANGED')
            record.update(state='claimed', claimed_at=now(), execution=snapshot,
                          intent={'request_id': request_id, 'attempted_at': now()})
            write_json(self._request_path(request_id), record)
            return record

    def begin_native(self, request_id, assessment_id, *, browser_lease):
        with locked(self._path()):
            owner = self._native_component()
            record = owner.pending(request_id, assessment_id, action='submit', state='claimed')
            _require(record['execution']['browser'] == browser_lease and not record.get('execution_started_at'),
                     'CURRENT_REQUEST_REQUIRED')
            record.update(state='dispatching', execution_started_at=now())
            write_json(self._request_path(request_id), record)
            return record

    def finish_native(self, request_id, assessment_id, *, state, receipt):
        _require(state in ('completed', 'held', 'cancelled', 'uncertain'), 'FOLLOWUP_STATE')
        with locked(self._path()):
            record = self.status(request_id, reader=self.reader or RegularReader(self.root))
            _require(record.get('target', {}).get('assessment_id') == assessment_id and
                     record['target']['action'] in ('fill-assessment', 'submit-assessment'), 'CURRENT_REQUEST_REQUIRED')
            if record['state'] == state and record.get('receipt') == receipt:
                return record
            fill = record['target']['action'] == 'fill-assessment'
            legacy_unknown = fill and record['state'] == 'cancelled' and state == 'uncertain'
            _require(record['state'] in ('pending', 'claimed', 'dispatching') or legacy_unknown, 'CURRENT_REQUEST_REQUIRED')
            if fill and state != 'uncertain':
                local = self._native_component().followups
                self._native_fill_guard(local.plan(record['plan_id']))
            if legacy_unknown:
                record.setdefault('cancelled_at', record.get('finished_at'))
            if record.get('execution_started_at'):
                _require(state in ('completed', 'uncertain'), 'FOLLOWUP_OUTCOME_UNCERTAIN')
            record.update(state=state, receipt=deepcopy(receipt), finished_at=now())
            write_json(self._request_path(request_id), record)
            return record


# ── offers: a recorded reply becomes something the person approves in Questions ──────────────
#
# The agent drafts; the person's approval in the app (or personally in a terminal) is the
# current request. Approving issues the exact followup request and nothing else: the
# coordinator then executes that one issued ID. Offers never send, create or take anything.

OFFER_KINDS = ('reply', 'calendar', 'assessment')
CALENDAR_CHOICES = ('Add to calendar', 'Not now')
ASSESSMENT_CHOICES = ('Let the agent take it', 'I will take it myself')


def assessments_preference(root):
    """The person's saved choice; absent means the agent never offers to take an assessment."""
    followups = read_json(Path(root) / 'settings.json', {}).get('followups') or {}
    value = followups.get('assessments') if isinstance(followups, dict) else None
    return (isinstance(value, dict) and value.get('agent_may_take') is True
            and value.get('by') in PERSON_BY and _text(value.get('confirmed_at')))


def _offer_paths(root):
    import questions
    return questions, questions.Paths.for_workspace(root)


def _company(root, posting_id):
    record = read_json(Path(root) / 'data/postings' / (posting_id + '.json'), {}) if isinstance(posting_id, str) else {}
    return record.get('company') or 'Reply'


def _short(text, limit):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def _open_offer(questions, paths, kind, key):
    # Open, or waiting on the agent after the person asked for a rewrite.
    for q in questions.list_q(paths):
        offer = (q.get('applies_to') or {}).get('followup') or {}
        if (offer.get('kind') == kind and offer.get('key') == key and
                (q.get('status') == 'open' or q.get('status') == 'answered' and q.get('needs_reading') and not q.get('applied'))):
            return q
    return None


def _when(value):
    """'Tue 15 Dec, 10:00' for a dateTime, 'Tue 15 Dec' for a date; the raw text when unreadable."""
    try:
        if 'T' in value:
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return f"{stamp:%a} {stamp.day} {stamp:%b}, {stamp:%H:%M}"
        stamp = datetime.fromisoformat(value)
        return f"{stamp:%a} {stamp.day} {stamp:%b}"
    except (TypeError, ValueError, AttributeError):
        return str(value or '')


def _post_offer(root, *, kind, key, posting_id, title, question, context, offer, question_kind='text',
                options=None, draft=None):
    """Add one open Questions item, or refresh the open one for the same source (a redraft)."""
    questions, paths = _offer_paths(root)
    offer = dict(offer, kind=kind, key=key, version=1)
    existing = _open_offer(questions, paths, kind, key)
    if existing is None:
        q = questions.add(paths, topic='application', title=_short(title, questions.MAX_TITLE),
                          question=_short(question, questions.MAX_QUESTION), kind=question_kind, options=options,
                          posting_id=posting_id, context=context, applies_to={'followup': offer}, by='agent')
    else:
        q = questions.reply(paths, existing['id'], text=_short(question, questions.MAX_QUESTION), kind=question_kind,
                            options=options, context=context, applies_to={'followup': offer}, by='agent')
    if draft is not None:
        with questions.locked(paths):
            q = questions.read_q(paths, q['id'])
            q['draft_answer'] = draft
            q.pop('needs_reading', None)
            questions.write_q(paths, q)
    return q


def _known_observation(followups, observation):
    source = followups._source(observation)
    return source, digest([source['account'], source['message_id']])


def offer_reply(root, observation, *, posting_id, sender, recipients, subject, draft, attachments=()):
    """Put the agent's drafted reply in Questions for the person to edit and approve."""
    followups = Followups(root)
    source, key = _known_observation(followups, observation)
    _require(_text(draft), 'FOLLOWUP_INPUT', 'Supply the drafted reply text.')
    # Previewing now proves the reply can thread and freezes nothing: approval previews again.
    followups.preview_reply(source, sender=sender, recipients=recipients, subject=subject,
                            content=draft, attachments=list(attachments))
    headers = source['headers']
    company = _company(followups.root, posting_id)
    offer = {'posting_id': posting_id, 'account': source['account'], 'message_id': source['message_id'],
             'source_version': source['source_version'], 'sender': sender, 'recipients': deepcopy(recipients),
             'subject': subject, 'attachments': list(attachments),
             'about': {'from': (headers.get('from') or [''])[0], 'subject': (headers.get('subject') or [''])[0]}}
    return _post_offer(root, kind='reply', key=key, posting_id=posting_id, draft=draft,
                       title=f"{company}: reply to {offer['about']['subject'] or 'their email'}",
                       question='Your reply to ' + (parseaddr(offer['about']['from'])[0] or parseaddr(offer['about']['from'])[1] or 'their email'),
                       context=None, offer=offer)


def offer_calendar(root, plan_id, *, posting_id):
    """Offer the previewed event, as the person's calendar choice says (offer, create or off)."""
    followups = Followups(root)
    plan = followups.plan(plan_id)
    _require(plan.get('action') == 'create-calendar-event', 'FOLLOWUP_PLAN')
    preference = followups._calendar_preference()
    if preference['mode'] == 'off':
        return {'offered': False, 'reason': 'The person turned calendar entries off.'}
    if preference['mode'] == 'create':
        try:
            followups._automatic_calendar(plan)
            return {'offered': False, 'reason': 'The person chose automatic private entries; use create-calendar.'}
        except Refused:
            pass  # Outside the automatic scope (attendees, notifications, another calendar): ask.
    event = plan['display']['event']
    start, end = event.get('start') or {}, event.get('end') or {}
    when = _when(start.get('dateTime') or start.get('date'))
    if end.get('dateTime') and start.get('dateTime') and end['dateTime'][:10] == start['dateTime'][:10]:
        when += ' to ' + _when(end['dateTime']).rsplit(', ', 1)[-1]
    zone = start.get('timeZone')
    lines = [event.get('summary'), when + (f' ({zone})' if zone else ''),
             event.get('location'), 'Calendar: ' + plan['display']['calendar_id'],
             'Invites sent: ' + {'none': 'none', 'all': 'everyone on the event', 'externalOnly': 'guests outside your organisation'}[plan['display']['send_updates']]]
    offer = {'posting_id': posting_id, 'plan_id': plan['id'], 'plan_digest': plan['digest'],
             'account': plan['source']['account'], 'message_id': plan['source']['message_id']}
    company = _company(followups.root, posting_id)
    return _post_offer(root, kind='calendar', key=plan['id'], posting_id=posting_id,
                       title=f"{company}: add to calendar?", question=f"Add {event.get('summary')} to your calendar?",
                       context='\n'.join(line for line in lines if line), offer=offer,
                       question_kind='choice', options=list(CALENDAR_CHOICES))


def offer_assessment(root, observation, *, posting_id, context):
    """Offer "let the agent take it" only when the person chose to allow that."""
    followups = Followups(root)
    if not assessments_preference(followups.root):
        return {'offered': False, 'reason': 'The person has not chosen to let the agent take assessments.'}
    source, key = _known_observation(followups, observation)
    _assessment_input('Take this assessment for me', 'web', context)
    headers = source['headers']
    company = _company(followups.root, posting_id)
    offer = {'posting_id': posting_id, 'account': source['account'], 'message_id': source['message_id'],
             'source_version': source['source_version'], 'assessment': deepcopy(context)}
    subject = (headers.get('subject') or [''])[0]
    return _post_offer(root, kind='assessment', key=key, posting_id=posting_id,
                       title=f"{company}: assessment", question=f"{company} sent an assessment. Who takes it?",
                       context='\n'.join(x for x in (subject and 'Email: ' + subject, context.get('summary')) if x),
                       offer=offer, question_kind='choice', options=list(ASSESSMENT_CHOICES))


def approve_offer(root, q, by):
    """The person's answer in Questions is the current request for this one offer.

    Records `q['followup']` with what was issued; the caller notifies the coordinator.
    """
    _require(by in PERSON_BY, 'CURRENT_REQUEST_REQUIRED', 'Approve this in the app or personally in a terminal.')
    offer = (q.get('applies_to') or {}).get('followup') or {}
    _require(offer.get('version') == 1 and offer.get('kind') in OFFER_KINDS, 'FOLLOWUP_INPUT')
    followups = Followups(root)
    answer = q.get('answer') or ''
    # One answer event is one person action; a later re-answer is a fresh action.
    nonce = f"question {q['id']} answer {len(q.get('events') or [])} at {q.get('answered_at')}"
    if offer['kind'] == 'reply':
        observation = followups._read_json(followups._path('observations', offer['key'] + '.json'))
        _require(isinstance(observation, dict) and observation.get('source_version') == offer['source_version'],
                 'FOLLOWUP_STALE', 'The email changed after the draft; ask your agent to draft again.')
        plan = followups.preview_reply(observation, sender=offer['sender'], recipients=offer['recipients'],
                                       subject=offer['subject'], content=answer, attachments=offer.get('attachments', []))
        request = followups.request(plan['id'], by=by, displayed_digest=plan['digest'], request_nonce=nonce)
        q['followup'] = {'kind': 'reply', 'plan_id': plan['id'], 'request_id': request['id'], 'state': request['state']}
        return 'Reply approved. Your agent sends exactly this text.'
    if offer['kind'] == 'calendar':
        if answer != CALENDAR_CHOICES[0]:
            q['followup'] = {'kind': 'calendar', 'state': 'declined'}
            return 'Calendar entry not added'
        plan = followups.plan(offer['plan_id'])
        request = followups.request(plan['id'], by=by, displayed_digest=offer['plan_digest'], request_nonce=nonce)
        q['followup'] = {'kind': 'calendar', 'plan_id': plan['id'], 'request_id': request['id'], 'state': request['state']}
        return 'Calendar entry approved. Your agent adds it.'
    if answer != ASSESSMENT_CHOICES[0]:
        q['followup'] = {'kind': 'assessment', 'state': 'yours'}
        return 'Kept for you to take'
    _require(assessments_preference(followups.root), 'FOLLOWUP_PREFERENCE',
             'Letting the agent take assessments is turned off.')
    observation = followups._read_json(followups._path('observations', offer['key'] + '.json'))
    record = followups.record_assessment(observation, request='Take this assessment for me', by=by,
                                         context=offer['assessment'])
    q['followup'] = {'kind': 'assessment', 'assessment_id': record['id'], 'state': 'requested'}
    return 'Your agent takes this assessment.'


def deliver_approval(root, q, dispatcher=None):
    """Tell the coordinator once about an approved offer. Delivery is news, never authority."""
    receipt = q.get('followup') or {}
    if not (receipt.get('request_id') or receipt.get('assessment_id')):
        return None
    payload = {'question_id': q['id'], 'posting_id': q.get('posting_id'), **receipt}
    try:
        dispatch = dispatcher or Orchestrator(root).event
        # current_request_id names application work requests only; the followup ID travels in the payload.
        return dispatch('followup-' + receipt['kind'], payload, current_request_id=None)
    except (Refused, OSError) as error:
        return {'ok': False, 'state': 'delivery_failed', 'error': {
            'code': error.code if isinstance(error, Refused) else 'COORDINATOR_DELIVERY',
            'message': 'Your agent was not told yet. The request is saved; ask your agent to send it.'}}
