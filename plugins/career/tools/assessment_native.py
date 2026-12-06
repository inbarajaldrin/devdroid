"""Typed native assessment evidence using the existing Followups request journal.

Browser ownership and journey observation come from the engine's guarded browser.
This module supplies no browser scripts, callback registration or posting records.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
import re
from urllib.parse import urlsplit

from runtime import PERSON_BY, Refused, company_url, locked, read_json, slug, write_json
from workflow import digest


def require(ok, code='ASSESSMENT_CONTRACT', message='Inspect the exact owned assessment evidence before continuing.'):
    if not ok:
        raise Refused(code, message)


def text(value):
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value


def hexid(value, size=32):
    return isinstance(value, str) and bool(re.fullmatch('[a-f0-9]{' + str(size) + '}', value))


class NativeAssessments:
    _target_binding_keys = ('company_key', 'company_revision', 'account', 'adapter_site', 'proof_site', 'url')

    def __init__(self, root, *, browser=None, reader=None):
        from followups import Followups
        self.followups = Followups(root, reader=reader)
        self.root, self.browser = self.followups.root, browser
        self.reader = reader

    def _read_json(self, path, default=None):
        return self.reader.json(path, default) if self.reader is not None else read_json(path, default)

    def _path(self, aid, name):
        require(hexid(aid), 'ASSESSMENT_ID')
        return self.followups._path('native-assessments', aid, name + '.json')

    def _source(self, aid):
        source = self.followups.read_assessment_source(aid)
        require(source['kind'] == 'native-assessment-assistance', 'ASSESSMENT_NATIVE_SOURCE_REQUIRED')
        return source

    def _binding(self, source, binding):
        keys = {'version', 'company_key', 'company_name', 'company_revision', 'account',
                'adapter_site', 'proof_site', 'url', 'context_digest'}
        require(isinstance(binding, dict) and keys <= set(binding) <= keys | {'owned_application_id'})
        require(type(binding['version']) is int and binding['version'] == 1 and
                all(text(binding[k]) for k in keys - {'version'}))
        require(binding['context_digest'] == digest(source['assessment']), 'ASSESSMENT_SOURCE_CHANGED')
        company_url(binding['url'])
        from site_adapters import identifier
        for key in ('adapter_site', 'proof_site'):
            identifier(binding[key])
        require(not binding['account'].startswith('-') and not any(c.isspace() for c in binding['account']))
        if binding.get('owned_application_id') is not None:
            pid = slug(binding['owned_application_id'])
            path = self.root / 'data/postings' / (pid + '.json')
            require(path.resolve().is_relative_to(self.root), 'ASSESSMENT_BINDING')
            rec = self._read_json(path)
            require(isinstance(rec, dict) and rec.get('id') == pid, 'ASSESSMENT_BINDING')
            from workspace import company, company_identity
            selected = company(self.root, rec, reader=self.reader)
            identity = company_identity(rec, selected)
            revision = digest({'company': identity, 'name': rec.get('company'),
                               'identity_revision': selected.get('identity_revision')})
            require((binding['company_key'], binding['company_name'], binding['company_revision']) ==
                    (identity, rec.get('company'), revision), 'ASSESSMENT_BINDING')
        return deepcopy(binding)

    def bind(self, assistance_request_id, binding, *, by):
        require(by in PERSON_BY, 'CURRENT_REQUEST_REQUIRED')
        source = self._source(assistance_request_id)
        binding = self._binding(source, binding)
        value = {'version': 1, 'id': source['id'], 'binding': binding, 'by': by,
                 'assistance_digest': source['digest'], 'source_version': source['source']['source_version']}
        value['binding_digest'] = digest(value)
        path = self._path(source['id'], 'binding')
        with locked(self.followups._path()):
            old = read_json(path)
            if old is not None:
                checked = self.read(source['id'])
                require(checked['binding'] == binding and checked['assistance_digest'] == source['digest'],
                        'ASSESSMENT_BINDING_CHANGED')
                return checked
            write_json(path, value)
        return deepcopy(value)

    def _bound_record(self, assessment_id, source):
        value = self._read_json(self._path(assessment_id, 'binding'))
        require(isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 1 and value.get('id') == assessment_id
                and value.get('by') in PERSON_BY and value.get('binding_digest') ==
                digest({k: v for k, v in value.items() if k != 'binding_digest'}), 'ASSESSMENT_BINDING')
        require(source['kind'] == 'native-assessment-assistance', 'ASSESSMENT_NATIVE_SOURCE_REQUIRED')
        require(value['assistance_digest'] == source['digest'] and
                value['source_version'] == source['source']['source_version'], 'ASSESSMENT_SOURCE_CHANGED')
        self._binding(source, value['binding'])
        return value

    def ownership(self, assessment_id):
        """Read exact historical membership, without asserting current source authority."""
        return self._bound_record(assessment_id, self.followups.read_assessment_record(assessment_id))

    def read(self, assessment_id):
        return self._bound_record(assessment_id, self._source(assessment_id))

    @staticmethod
    def target(record, action):
        binding = record['binding']
        return {'action': action, 'assessment_id': record['id'], 'binding_digest': record['binding_digest'],
                **{k: binding[k] for k in NativeAssessments._target_binding_keys}}

    def preview_fill(self, assessment_id):
        record = self.read(assessment_id)
        return self.followups.native_plan('fill-assessment', target=self.target(record, 'fill-assessment'),
            source=self._source(assessment_id)['source'], display=self._display(record, 'fill-assessment'))

    @staticmethod
    def _display(binding, action, snapshot=None):
        if action == 'fill-assessment':
            return {'binding': binding, 'intent': 'fill'}
        return {'binding': binding, 'answers': snapshot['rows'], 'steps': snapshot['steps'],
                'files': snapshot['files'], 'context_digest': snapshot['context_digest']}

    def fill(self, assessment_id):
        value = self._read_json(self._path(assessment_id, 'fill'))
        require(isinstance(value, dict) and value.get('id') == assessment_id and
                value.get('digest') == digest({k: v for k, v in value.items() if k != 'digest'}), 'ASSESSMENT_FILL_REQUIRED')
        return value

    def _facts(self):
        profile = self.root / 'profile.yml'
        if (self.reader.is_file(profile) if self.reader is not None else profile.is_file()):
            return self.followups.known_facts()
        from workflow import Workflow
        workflow = Workflow(self.root, reader=self.reader)
        writing = workflow.writing_path()
        return {'profile': None, 'answers': self._read_json(workflow.answer_path('saved.json'), {}),
                'earlier_answers': workflow.earlier_answers(),
                'writing': (self.reader.text(writing) if self.reader is not None else writing.read_text())
                    if (self.reader.is_file(writing) if self.reader is not None else writing.is_file()) else ''}

    def _owner(self, record):
        from integrations import OpenCLIBrowser
        require(isinstance(self.browser, OpenCLIBrowser), 'ASSESSMENT_BROWSER_OWNER_REQUIRED')
        state = self.browser.state or {}
        b = record['binding']
        expected = {'purpose': 'assessment', 'assessment_id': record['id'], 'binding_digest': record['binding_digest'],
                    'account': b['account'], 'site': b['proof_site'], 'origin': b['url']}
        require(Path(self.browser.root).resolve() == self.root and not state.get('posting_id') and
                not state.get('guest_probe') and all(state.get(k) == v for k, v in expected.items()),
                'ASSESSMENT_BROWSER_CHANGED')
        require(all(text(state.get(k)) for k in ('handle', 'tab', 'account', 'site', 'context')),
                'ASSESSMENT_BROWSER_CHANGED')
        private = self.browser._path(state['handle'])
        require(private.resolve().is_relative_to(self.root) and
                not any(p.is_symlink() for p in (private, *private.parents)) and self._read_json(private) == state,
                'ASSESSMENT_BROWSER_CHANGED')
        return {k: state[k] for k in ('handle', 'tab', 'account', 'site', 'context')}

    def _evidence(self, record):
        lease = self._owner(record)
        require(callable(getattr(self.browser, 'assessment_evidence', None)), 'ASSESSMENT_BROWSER_OWNER_REQUIRED')
        evidence = self.browser.assessment_evidence()
        require(isinstance(evidence, dict) and evidence.get('version') == 1 and
                evidence.get('assessment_id') == record['id'] and
                evidence.get('binding_digest') == record['binding_digest'] and
                evidence.get('context_digest') == record['binding']['context_digest'], 'ASSESSMENT_EVIDENCE')
        require(self._owner(record) == lease, 'ASSESSMENT_BROWSER_CHANGED')
        require(isinstance(evidence.get('current_page'), dict) and isinstance(evidence.get('steps'), list)
                and all(isinstance(step, dict) for step in evidence['steps']), 'ASSESSMENT_EVIDENCE')
        for page in [evidence['current_page'], *evidence['steps']]:
            self._page_errors(page)
        return deepcopy(evidence), lease

    def _files(self, files):
        require(isinstance(files, list), 'ASSESSMENT_FILE_CONTRACT_REQUIRED')
        for value in files:
            require(isinstance(value, dict) and all(text(value.get(k)) for k in ('path', 'name', 'sha256'))
                    and hexid(value['sha256'], 64), 'ASSESSMENT_FILE_CONTRACT_REQUIRED')
            path = self.root / value['path']
            path = self.reader._relative(path)[0] if self.reader is not None else path.resolve()
            require(path.is_relative_to(self.root) and path.is_file() and path.name == value['name']
                    and hashlib.sha256(self.reader.bytes(path) if self.reader is not None else path.read_bytes()).hexdigest() == value['sha256'], 'ASSESSMENT_FILES_CHANGED')

    @staticmethod
    def _page_errors(page):
        require(not page.get('errors'), 'FORM_ERRORS', 'Resolve the observed assessment provider errors before continuing.')

    def _page(self, page, record):
        require(isinstance(page, dict) and isinstance(page.get('fields'), list) and
                all(isinstance(field, dict) for field in page['fields']) and
                isinstance(page.get('safety_fields', []), list) and
                all(isinstance(field, dict) for field in page.get('safety_fields', [])), 'ASSESSMENT_EVIDENCE')
        self.browser._safe(page)
        self._page_errors(page)
        company_url(page.get('url', ''))
        require(urlsplit(page['url']).netloc == urlsplit(record['binding']['url']).netloc,
                'ASSESSMENT_BROWSER_CHANGED')
        # Use the existing native field/identity/compare contract, without an application record.
        from workflow import Workflow
        Workflow(self.root, browser=self.browser).page(page, page['url'], allow_empty=True)

    def _capture(self, assessment_id):
        record = self.read(assessment_id)
        evidence, lease = self._evidence(record)
        page = self.browser.read()
        self._page(page, record)
        require(page == evidence.get('current_page') and self._owner(record) == lease, 'ASSESSMENT_EVIDENCE_CHANGED')
        definition, steps = evidence.get('definition'), evidence.get('steps')
        require(isinstance(definition, dict) and text(definition.get('source_version')) and
                isinstance(definition.get('step_ids'), list) and definition['step_ids'] and
                all(text(v) for v in definition['step_ids']) and len(set(definition['step_ids'])) == len(definition['step_ids']),
                'ASSESSMENT_COVERAGE_REQUIRED')
        require(isinstance(steps, list) and all(isinstance(s, dict) for s in steps)
                and len(steps) == len(definition['step_ids']), 'ASSESSMENT_COVERAGE_REQUIRED')
        # Definitions/steps are engine observations, not a caller's expected page count.
        require(all(isinstance(s.get('step'), dict) for s in steps) and
                [s['step'].get('id') for s in steps] == definition['step_ids'] and steps[-1] == page,
                'ASSESSMENT_COVERAGE_REQUIRED')
        if len(steps) > 1:
            chain = evidence.get('navigation_receipts')
            require(isinstance(chain, list) and len(chain) == len(steps) - 1, 'ASSESSMENT_COVERAGE_REQUIRED')
            for index, receipt in enumerate(chain):
                control = steps[index].get('next_control')
                require(isinstance(receipt, dict) and receipt.get('from_step') == definition['step_ids'][index]
                        and receipt.get('to_step') == definition['step_ids'][index + 1]
                        and receipt.get('browser') == lease and receipt.get('observed') is True,
                        'ASSESSMENT_COVERAGE_REQUIRED')
                require(isinstance(control, dict) and control.get('enabled') is True and control.get('selector')
                        and control.get('non_submitting') is True and text(control.get('evidence'))
                        and receipt.get('control') == control, 'ASSESSMENT_COVERAGE_REQUIRED')
        files = evidence.get('files', [])
        self._files(files)
        rows, captured_steps = [], []
        for step in steps:
            self._page(step, record)
            seen, captured = set(), []
            for field in step['fields']:
                require(isinstance(field, dict) and text(field.get('name')) and field.get('selector') and
                        text(field.get('type')) and isinstance(field.get('write'), dict) and
                        isinstance(field.get('options', []), list) and field['name'] not in seen, 'ASSESSMENT_FIELD_CONTRACT')
                seen.add(field['name'])
                value = field.get('value')
                require(field.get('choice') is None or isinstance(field['choice'], dict), 'ASSESSMENT_FIELD_CONTRACT')
                require(isinstance(value, str) and not field.get('missing') and
                        (not field.get('required') or bool(value)) and
                        not (field.get('required') and field['type'] == 'checkbox' and value != 'Yes') and
                        not (field.get('choice') or {}).get('search'), 'ASSESSMENT_ANSWER_REQUIRED')
                require(not field.get('stored_file') and not field.get('saved_file'), 'ASSESSMENT_FILE_CONTRACT_REQUIRED')
                row = dict(deepcopy(field), options=deepcopy(field.get('options', [])), missing=False,
                           source='native assessment readback', step_id=(step.get('step') or {})['id'])
                if field['write'].get('command') == 'upload':
                    matches = [f for f in files if f.get('step_id') == row['step_id'] and f.get('field') == field['name']]
                    require(len(matches) == 1 and field.get('sha256') == matches[0]['sha256']
                            and value == matches[0]['name'], 'ASSESSMENT_FILE_CONTRACT_REQUIRED')
                    row.update(upload_name=value, upload_sha256=matches[0]['sha256'])
                captured.append(row)
            captured_steps.append({**deepcopy(step), 'rows': captured})
            rows.extend(captured)
        control = page.get('submit_control')
        require(isinstance(control, dict) and control.get('enabled') is True and text(control.get('name'))
                and control.get('selector') and not page.get('next_control') and not page.get('confirmation'),
                'ASSESSMENT_FINAL_CONTROL_REQUIRED')
        return {'version': 1, 'id': assessment_id, 'binding_digest': record['binding_digest'],
                'assistance_digest': record['assistance_digest'], 'context_digest': record['binding']['context_digest'],
                'definition': definition, 'steps': captured_steps, 'rows': rows, 'files': files,
                'facts_digest': digest(self._facts()), 'browser': lease, 'complete': True}

    def record_fill(self, assessment_id, fill_request_id):
        self.pending(fill_request_id, assessment_id, action='fill')
        value = self._capture(assessment_id)
        value['digest'] = digest(value)
        with locked(self.followups._path()):
            self.pending(fill_request_id, assessment_id, action='fill')
            write_json(self._path(assessment_id, 'fill'), value)
        return value

    def snapshot(self, assessment_id):
        binding, fill = self.read(assessment_id), self.fill(assessment_id)
        require(fill['binding_digest'] == binding['binding_digest'] and fill['facts_digest'] == digest(self._facts()),
                'ASSESSMENT_SNAPSHOT_CHANGED')
        require(isinstance(fill.get('steps'), list) and all(isinstance(s, dict) for s in fill['steps']),
                'ASSESSMENT_EVIDENCE')
        for step in fill['steps']:
            self._page_errors(step)
        if self.browser is not None:
            self._evidence(binding)
        self._files(fill['files'])
        return fill

    def preview_submit(self, assessment_id):
        binding, snapshot = self.read(assessment_id), self.snapshot(assessment_id)
        return self.followups.native_plan('submit-assessment', target=self.target(binding, 'submit-assessment'),
            source=self._source(assessment_id)['source'], evidence=snapshot,
            display=self._display(binding, 'submit-assessment', snapshot))

    def validate_plan(self, plan):
        record = self.read(plan['target'].get('assessment_id'))
        require(plan['target'] == self.target(record, plan['action']) and
                plan['source'] == self._source(record['id'])['source'], 'FOLLOWUP_STALE')
        snapshot = self.snapshot(record['id']) if plan['action'] == 'submit-assessment' else None
        require(plan.get('evidence') == snapshot and
                plan.get('display') == self._display(record, plan['action'], snapshot), 'ASSESSMENT_SNAPSHOT_CHANGED')

    @staticmethod
    def _request_envelope(record, plan, *, assessment_id, action):
        require(action in ('fill', 'submit'), 'CURRENT_REQUEST_REQUIRED')
        target = plan.get('target')
        require(record.get('by') in PERSON_BY and record.get('authority') == {'kind': 'current-user-request'}
                and record.get('plan_digest') == plan['digest']
                and record.get('target') == target and plan.get('action') == action + '-assessment'
                and isinstance(target, dict) and set(target) == {
                    'action','assessment_id','binding_digest', *NativeAssessments._target_binding_keys}
                and target.get('action') == plan['action'] and hexid(assessment_id)
                and target.get('assessment_id') == assessment_id and hexid(target.get('binding_digest'), 64)
                and all(text(target.get(k)) for k in NativeAssessments._target_binding_keys), 'CURRENT_REQUEST_REQUIRED')

    def _request_record(self, request_id, assessment_id, *, action):
        """Validate saved native membership without claiming current source authority."""
        record = self.followups.status(request_id)
        plan = self.followups.plan(record.get('plan_id'))
        self._request_envelope(record, plan, assessment_id=assessment_id, action=action)
        binding = self.ownership(assessment_id)
        require(plan['target'] == self.target(binding, plan['action'])
                and plan.get('source') == self.followups.read_assessment_record(assessment_id)['source'], 'FOLLOWUP_STALE')
        return record, plan, binding

    def pending(self, request_id, assessment_id, *, action, state='pending'):
        require(state in ('pending', 'claimed', 'dispatching'), 'CURRENT_REQUEST_REQUIRED')
        record, plan, _ = self._request_record(request_id, assessment_id, action=action)
        require(record.get('state') == state, 'CURRENT_REQUEST_REQUIRED')
        latest = self._read_json(self.followups._path('latest.json'), {})
        require(latest.get(self.followups._request_slot(plan)) == request_id, 'CURRENT_REQUEST_REQUIRED')
        self.validate_plan(plan)
        if action == 'submit' and state != 'pending':
            require(record.get('execution') == self.snapshot(assessment_id) and
                    record.get('intent', {}).get('request_id') == request_id and
                    record['intent'].get('attempted_at'), 'ASSESSMENT_SNAPSHOT_CHANGED')
        return record

    def claim(self, request_id, assessment_id, *, browser_lease):
        self.validate_live(assessment_id)
        return self.followups.claim_native(request_id, assessment_id, browser_lease=browser_lease)

    def begin_action(self, request_id, assessment_id, *, browser_lease):
        require(self._owner(self.read(assessment_id)) == browser_lease, 'ASSESSMENT_BROWSER_CHANGED')
        return self.followups.begin_native(request_id, assessment_id, browser_lease=browser_lease)

    def validate_live(self, assessment_id):
        captured = self._capture(assessment_id)
        captured['digest'] = digest(captured)
        require(captured == self.snapshot(assessment_id), 'ASSESSMENT_EVIDENCE_CHANGED')

    def context(self, request_id, assessment_id):
        binding, snapshot = self.read(assessment_id), self.snapshot(assessment_id)
        require(self._owner(binding) == snapshot['browser'], 'ASSESSMENT_BROWSER_CHANGED')
        return {'kind': 'assessment', 'assessment_id': assessment_id, 'current_request_id': request_id,
                'binding_digest': binding['binding_digest'], 'snapshot_digest': snapshot['digest'], 'browser': snapshot['browser']}

    def finalize(self, request_id, assessment_id, *, state, receipt):
        record = self.followups.status(request_id)
        require(record.get('target', {}).get('assessment_id') == assessment_id, 'CURRENT_REQUEST_REQUIRED')
        if record['state'] == state and record.get('receipt') == receipt:
            return record
        if state == 'completed' and record['target']['action'] == 'submit-assessment':
            self.pending(request_id, assessment_id, action='submit', state='dispatching')
            evidence, lease = self._evidence(self.read(assessment_id))
            page = self.browser.read()
            self._page(page, self.read(assessment_id))
            require(record.get('execution_started_at') and record['execution']['browser'] == lease
                    and page == evidence.get('current_page') and self._owner(self.read(assessment_id)) == lease
                    and receipt == evidence.get('final_receipt') and isinstance(receipt, dict)
                    and evidence.get('final_request_id') == request_id
                    and receipt.get('career_submit') is True and receipt.get('click_method') == 'guarded-dom'
                    and hexid(receipt.get('nonce'), 64) and page.get('confirmation') and not page.get('errors')
                    and urlsplit(page.get('url', '')).netloc == urlsplit(self.read(assessment_id)['binding']['url']).netloc,
                    'ASSESSMENT_OUTCOME_UNCERTAIN')
        elif state == 'completed':
            self.pending(request_id, assessment_id, action='fill')
            self.validate_live(assessment_id)
            snapshot = self.snapshot(assessment_id)
            require(receipt == {'assessment_id': assessment_id, 'snapshot_digest': snapshot['digest'],
                                'browser': snapshot['browser']}, 'ASSESSMENT_EVIDENCE_CHANGED')
        return self.followups.finish_native(request_id, assessment_id, state=state, receipt=receipt)


class AssessmentFinalCapability:
    def __init__(self, browser, context, *, dry_run):
        self.owner, self.context, self.dry_run = NativeAssessments(browser.root, browser=browser), context, dry_run
        self.aid, self.rid = context['assessment_id'], context['current_request_id']

    def _validate(self):
        self.owner.pending(self.rid, self.aid, action='submit', state='pending' if self.dry_run else 'claimed')

    def validate_context(self):
        self._validate()
        require(self.context == self.owner.context(self.rid, self.aid), 'ASSESSMENT_SNAPSHOT_CHANGED')

    def validate_approved(self, approved):
        saved = self.owner.snapshot(self.aid)['steps'][-1]
        require(approved == (saved['rows'], saved.get('prefix'), saved['url'], saved), 'ASSESSMENT_SNAPSHOT_CHANGED')

    def pre_execute(self, url):
        self._validate()
        require(url == self.owner.snapshot(self.aid)['steps'][-1]['url'], 'ASSESSMENT_BROWSER_CHANGED')
        self.owner.validate_live(self.aid)
        self._validate()

    def before_dispatch(self, browser_lease):
        self._validate()
        self.owner.validate_live(self.aid)
        if not self.dry_run:
            self.owner.begin_action(self.rid, self.aid, browser_lease=browser_lease)
