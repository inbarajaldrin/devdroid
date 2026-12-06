"""Engine-owned single-page assessment IO; authority remains in NativeAssessments."""
from copy import copy, deepcopy
import hashlib
import json
from pathlib import Path

from assessment_native import NativeAssessments, require
from runtime import Refused, locked, read_json, write_json
from workflow import Workflow, digest


def validate_answers(value):
    require(isinstance(value, dict) and set(value) == {'version', 'step_id', 'values'}
            and type(value['version']) is int and value['version'] == 1
            and isinstance(value['step_id'], str) and bool(value['step_id'].strip())
            and isinstance(value['values'], dict)
            and all(isinstance(k, str) and k.strip() and isinstance(v, str)
                    for k, v in value['values'].items()), 'ASSESSMENT_ANSWERS')
    return deepcopy(value)


def assessment_definition(page, *, context, binding, knowledge):
    declared = page.get('assessment_definition')
    require(isinstance(declared, dict) and set(declared) == {
        'version', 'context_digest', 'source_version', 'step_ids', 'raw', 'raw_sha256'},
        'ASSESSMENT_COVERAGE_REQUIRED')
    require(type(declared['version']) is int and declared['version'] == 1
            and isinstance(declared['raw'], str), 'ASSESSMENT_COVERAGE_REQUIRED')
    actual = hashlib.sha256(declared['raw'].encode()).hexdigest()
    require(declared['raw_sha256'] == actual and context.get('definition_sha256') == actual
            and declared['context_digest'] == binding['context_digest']
            and isinstance(declared['source_version'], str) and bool(declared['source_version'].strip())
            and declared['source_version'] == context.get('source_version'), 'ASSESSMENT_SOURCE_CHANGED')
    try:
        source = json.loads(declared['raw'])
    except ValueError as error:
        raise Refused('ASSESSMENT_COVERAGE_REQUIRED', 'Read the source-declared assessment definition.') from error
    require(isinstance(source, dict)
            and {'version', 'source_version', 'step_ids'} <= set(source) <= {
                'version', 'source_version', 'step_ids', 'reasoning_fields'}
            and type(source.get('version')) is int and source['version'] == 1
            and source.get('source_version') == declared['source_version']
            and isinstance(source.get('step_ids'), list) and source['step_ids'] == declared['step_ids']
            and len(source['step_ids']) == 1 and isinstance(source['step_ids'][0], str)
            and bool(source['step_ids'][0].strip()) and isinstance(page.get('step'), dict)
            and source['step_ids'] == [page['step'].get('id')]
            and not page.get('next_control'), 'ASSESSMENT_COVERAGE_REQUIRED')
    reasoning = source.get('reasoning_fields', {})
    require(isinstance(reasoning, dict) and set(reasoning) <= set(source['step_ids'])
            and all(isinstance(names, list) and all(isinstance(name, str) and name.strip() for name in names)
                    and len(names) == len(set(names)) for names in reasoning.values()), 'ASSESSMENT_COVERAGE_REQUIRED')
    require(knowledge.get('reader'), 'ASSESSMENT_COVERAGE_REQUIRED')
    definition = dict(source_version=digest(dict(raw_sha256=actual,
        source_version=declared['source_version'], context_digest=declared['context_digest'],
        reader_sha256=knowledge['reader']['sha256'])), step_ids=deepcopy(source['step_ids']))
    return definition, source


def assessment_knowledge(binding, *, reader=None):
    from site_adapters import SiteAdapters
    adapters = SiteAdapters()
    if reader is not None:
        require(reader.root == adapters.root.resolve(), 'ASSESSMENT_SOURCE_CHANGED')
        adapters = SiteAdapters(root=reader.root, reader=reader)
    knowledge = adapters.describe(binding['adapter_site'])
    require(not knowledge.get('stored_file_binding'), 'ASSESSMENT_FILE_CONTRACT_REQUIRED')
    return knowledge


class AssessmentBrowserOwner:
    """Closed metadata/lease adapter used by the existing OpenCLIBrowser paths."""
    def __init__(self, root, assessment_id):
        self.root, self.target_id = Path(root).resolve(), assessment_id
        self.native = NativeAssessments(self.root)
        self.record = self.native.read(assessment_id)
        self.binding = self.record['binding']

    def check(self, browser, *, state=None):
        state = browser.state if state is None else state
        expected = dict(purpose='assessment', assessment_id=self.target_id,
            binding_digest=self.record['binding_digest'], account=self.binding['account'],
            site=self.binding['proof_site'], origin=self.binding['url'])
        require(Path(browser.root).resolve() == self.root and isinstance(state, dict)
                and not state.get('posting_id') and not getattr(browser, 'posting_id', None)
                and not state.get('guest_probe') and all(state.get(k) == v for k, v in expected.items()),
                'ASSESSMENT_BROWSER_CHANGED')
        if state.get('tab'):
            view = copy(browser)
            view.state = state
            NativeAssessments(self.root, browser=view)._owner(self.record)

    def knowledge(self):
        return assessment_knowledge(self.binding)

    def path(self):
        return self.native._path(self.target_id, 'observations')

    def definition(self, page):
        return assessment_definition(page,
            context=self.native.followups.read_assessment_source(self.target_id)['assessment'],
            binding=self.binding, knowledge=self.knowledge())

    def evidence(self, browser):
        self.check(browser)
        observed = read_json(self.path(), {})
        require(isinstance(observed, dict) and observed.get('binding_digest') == self.record['binding_digest'],
                'ASSESSMENT_EVIDENCE')
        page = browser.read()
        if not observed.get('final_receipt'):
            definition, source = self.definition(page)
            require(definition == observed.get('definition'), 'ASSESSMENT_SOURCE_CHANGED')
            steps = [deepcopy(page)]
        else:
            steps = deepcopy(observed['steps'])
        self.check(browser)
        result = dict(version=1, assessment_id=self.target_id, binding_digest=self.record['binding_digest'],
            context_digest=self.binding['context_digest'], definition=deepcopy(observed['definition']),
            steps=steps, current_page=page, files=[], navigation_receipts=[])
        if observed.get('final_receipt'):
            result.update(final_receipt=deepcopy(observed['final_receipt']),
                          final_request_id=observed['final_request_id'])
        return result


class AssessmentWork:
    kind = 'assessment'

    def __init__(self, root, assessment_id, *, browser=None):
        from integrations import OpenCLIBrowser
        self.root, self.target_id = Path(root).resolve(), assessment_id
        self.owner = AssessmentBrowserOwner(self.root, assessment_id)
        self.browser = browser or OpenCLIBrowser(read_json(self.root / 'settings.json', {}), root=self.root)
        require(isinstance(self.browser, OpenCLIBrowser), 'ASSESSMENT_BROWSER_OWNER_REQUIRED')
        self.native = NativeAssessments(self.root, browser=self.browser)
        self.uncertain = False

    def attach(self):
        handle = 'assessment-' + self.owner.record['binding_digest'][:48]
        path = self.browser._path(handle)
        if path.exists():
            self.bind_existing()
        else:
            self.browser.open_assessment(self.target_id, handle)

    def bind_existing(self):
        """Reattach recorded evidence without creating or navigating a browser."""
        handle = 'assessment-' + self.owner.record['binding_digest'][:48]
        self.browser.bind_assessment(self.target_id, handle)

    def observe(self, pid):
        require(pid == self.target_id, 'ASSESSMENT_ID')
        self.attach()
        return self.browser.observe()

    def task_context(self):
        """Read the current source-defined answer contract, without readiness authority."""
        self.owner.check(self.browser)
        page = self.browser.read()
        definition, source = self.owner.definition(page)
        self.owner.check(self.browser)
        return dict(step_id=page['step']['id'], definition=definition,
                    reasoning_fields=deepcopy(source.get('reasoning_fields', {}).get(page['step']['id'], [])))

    def _question(self, field, step):
        import questions
        helper = Workflow(self.root)
        target = dict(assessment_id=self.target_id, assessment_field=field['name'], step_id=step)
        if not any(q.get('applies_to') == target and q.get('status') == 'open'
                   for q in questions.list_q(helper.question_paths())):
            questions.add(helper.question_paths(), topic='other', title=field['name'][:60],
                question='Confirm the personal fact for this assessment field.', applies_to=target)

    def _write(self, field, value, observed, *, request_id):
        browser = self.browser
        handle = None
        def trace(argv, *, stage, result=None):
            nonlocal handle
            if stage != 'dispatch' or len(argv) <= 6:
                return
            from root_actions import _ACTION
            mutation = argv[6] in ('fill', 'type', 'click', 'check', 'uncheck', 'select', 'upload', 'keys')
            mutation = mutation or (argv[6] == 'eval' and len(argv) > 7
                                    and isinstance(argv[7], str) and _ACTION in argv[7])
            if mutation:
                if handle is None:
                    handle = self.native.followups.begin_native_fill_mutation(request_id, self.target_id,
                        binding_digest=self.owner.record['binding_digest'], field=field['name'], observation=observed)
                self.uncertain = True
        view, lease = browser._lease_view(trace)
        runner = browser.runner
        browser.runner = view.runner
        try:
            browser.fill(field['name'], value, field['type'])
            if handle is not None:
                # Raw stdout is not an ACK. The shared writer has now parsed its
                # protocol and accepted actual readback for the whole operation.
                self.native.followups.end_native_fill_mutation(handle, observation=observed)
                self.uncertain = False
        except Exception as error:
            if handle is not None:
                self.native.followups.uncertain_native_fill_mutation(handle,
                    error_code=error.code if isinstance(error, Refused) else 'NATIVE_FILL_OUTCOME_UNCERTAIN')
            raise
        finally:
            browser.runner = runner

    def perform(self, action, request_id, *, answers=None, cancel_event):
        from work_request_store import _native_id
        selected, raw = _native_id(request_id)
        require(selected == action, 'CURRENT_REQUEST_REQUIRED')
        if action == 'submit' and self.browser.state is None:
            # Validate local person/source/snapshot authority before attaching
            # the recorded tab; a final request cannot create a replacement.
            NativeAssessments(self.root).pending(raw, self.target_id, action=action)
            self.bind_existing()
        self.native.pending(raw, self.target_id, action=action)
        self.attach()
        if action == 'submit':
            return self._submit(raw, cancel_event)
        require(action == 'fill', 'ASSESSMENT_ACTION')
        return self._fill(raw, answers, cancel_event)

    def _fill(self, raw, answers, cancel_event):
        # Preserve unresolved history before replacing any native observation.
        with locked(self.native.followups._path()):
            request = self.native.pending(raw, self.target_id, action='fill')
            self.native.followups._native_fill_guard(self.native.followups.plan(request['plan_id']))
        page = self.browser.read()
        definition, source = self.owner.definition(page)
        self.browser._safe(page)
        require(not page.get('errors'), 'FORM_ERRORS')
        require(not any(f.get('write', {}).get('command') == 'upload' or f.get('saved_file') for f in page['fields']),
                'ASSESSMENT_FILE_CONTRACT_REQUIRED')
        answers = validate_answers(answers)
        require(answers['step_id'] == page['step']['id'], 'ASSESSMENT_ANSWERS')
        fields = {field['name']: field for field in page['fields']}
        require(len(fields) == len(page['fields']) and set(answers['values']) <= set(fields), 'ASSESSMENT_FIELD_CONTRACT')
        reasoning = source.get('reasoning_fields', {}).get(page['step']['id'], [])
        from answer_fields import profile_value
        facts = self.native._facts()
        rules = read_json(Workflow(self.root).answer_path('labels.json'), {})
        for name, field in fields.items():
            value = answers['values'].get(name, field.get('value', ''))
            if name not in reasoning:
                key = (rules.get(name) or {}).get('profile_key')
                confirmed = profile_value(facts.get('profile') or {}, key) if isinstance(key, str) else None
                if confirmed is None or value != confirmed:
                    self._question(field, page['step']['id'])
                    raise Refused('ASSESSMENT_ANSWER_REQUIRED', 'Confirm the unknown personal assessment fact in Questions.')
            require(isinstance(value, str) and (not field.get('required') or value), 'ASSESSMENT_ANSWER_REQUIRED')
        observed = dict(version=1, assessment_id=self.target_id, binding_digest=self.owner.record['binding_digest'],
                        definition=definition, steps=[page], files=[], navigation_receipts=[])
        write_json(self.owner.path(), observed)
        for name, value in answers['values'].items():
            if cancel_event.is_set():
                raise Refused('WORK_REQUEST_CANCELLED', 'Assessment filling was cancelled before its next action.')
            self.native.pending(raw, self.target_id, action='fill')
            if fields[name].get('value') != value:
                self._write(fields[name], value, observed, request_id=raw)
        current = self.browser.read()
        require(self.owner.definition(current)[0] == definition, 'ASSESSMENT_SOURCE_CHANGED')
        observed['steps'] = [current]
        write_json(self.owner.path(), observed)
        snapshot = self.native.record_fill(self.target_id, raw)
        receipt = dict(assessment_id=self.target_id, snapshot_digest=snapshot['digest'], browser=snapshot['browser'])
        return dict(state='filled', native_receipt=receipt, needs_preview=True)

    def _submit(self, raw, cancel_event):
        self.native.validate_live(self.target_id)
        snapshot = self.native.snapshot(self.target_id)
        last = snapshot['steps'][-1]
        approved = (last['rows'], last.get('prefix'), last['url'], last)
        context = self.native.context(raw, self.target_id)
        self.browser.preflight_submit(last['submit_control']['name'], approved, context=context)
        if cancel_event.is_set():
            raise Refused('WORK_REQUEST_CANCELLED', 'Assessment final was cancelled before claim.')
        self.native.claim(raw, self.target_id, browser_lease=context['browser'])
        receipt = self.browser.submit(last['submit_control']['name'], approved, context=context)
        observed = read_json(self.owner.path())
        observed.update(final_request_id=raw, final_receipt=receipt)
        write_json(self.owner.path(), observed)
        self.browser.await_confirmation()
        self.native.finalize(raw, self.target_id, state='completed', receipt=receipt)
        return dict(state='submitted', native_receipt=receipt)
