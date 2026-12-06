"""Component proof only: typed engine evidence, no native browser or service calls."""
import environment
from copy import deepcopy
import hashlib

import pytest

from assessment_native import NativeAssessments, AssessmentFinalCapability
from integrations import OpenCLIBrowser
from native_final import resolve_final, validate_final_context
from runtime import Refused, read_json, write_json
from test_followups import app, source, message
from workflow import digest


class EngineEvidence(OpenCLIBrowser):
    """An engine fixture, not an adapter callback or proof of live browser behavior."""
    def __init__(self, root, record):
        super().__init__({}, root=root)
        binding = record['binding']
        self.state = {'purpose': 'assessment', 'assessment_id': record['id'],
            'binding_digest': record['binding_digest'], 'handle': 'assessment-' + record['id'], 'tab': 'tab-one',
            'account': binding['account'], 'site': binding['proof_site'], 'context': 'fixture-context', 'origin': binding['url']}
        self.persist()
        self.page = {'url': binding['url'], 'identity_verified': True, 'step': {'id': 'question-one'}, 'heading': 'Assessment',
            'fields': [{'name': 'Explain binary search', 'selector': '#answer', 'type': 'textarea',
                'required': True, 'value': 'Repeatedly halve the sorted search interval.', 'options': [],
                'write': {'command': 'fill'}, 'compare': {'mode': 'exact'}}],
            'unreadable': [], 'errors': [], 'safety_fields': [], 'safety_controls': [],
            'submission_terms': 'Submit this exact answer',
            'submit_control': {'selector': '#finish', 'name': 'Finish assessment', 'enabled': True}}
        self.evidence = {'version': 1, 'assessment_id': record['id'], 'binding_digest': record['binding_digest'],
            'context_digest': binding['context_digest'],
            'definition': {'source_version': 'observed-definition-one', 'step_ids': ['question-one']}, 'files': []}
        self.steps = None

    def persist(self):
        write_json(self._path(self.state['handle']), self.state)

    def read(self, **kwargs):
        return deepcopy(self.page)

    def assessment_evidence(self):
        return dict(deepcopy(self.evidence), current_page=deepcopy(self.page),
                    steps=deepcopy(self.steps if self.steps is not None else [self.page]))


@pytest.fixture
def native(app, source):
    assistance = app.record_assessment(source, request='Help me take this assessment', by='phone',
        context={'version': 'observed-context-one', 'question': 'Explain binary search'})
    owner = NativeAssessments(app.root)
    binding = {'version': 1, 'company_key': 'explicit-company', 'company_name': 'Explicit Company',
        'company_revision': 'identity-one', 'account': 'browser-login', 'adapter_site': 'assessment-provider',
        'proof_site': 'assessment-proof', 'url': 'https://assessment.example.invalid/task',
        'context_digest': digest(assistance['assessment'])}
    record = owner.bind(assistance['id'], binding, by='phone')
    browser = EngineEvidence(app.root, record)
    owner = NativeAssessments(app.root, browser=browser)
    plan = owner.preview_fill(record['id'])
    fill_request = app.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='initial-person-action')
    return app, owner, browser, record, fill_request


def filled(native):
    app, owner, browser, record, fill_request = native
    return owner.record_fill(record['id'], fill_request['id'])


def final_request(native):
    app, owner, browser, record, _ = native
    filled(native)
    plan = owner.preview_submit(record['id'])
    request = app.request(plan['id'], by='web', displayed_digest=plan['digest'], request_nonce='fresh-final-person-action')
    return request


def test_native_initial_person_action_uses_existing_journal_and_no_posting(native):
    app, owner, _, record, request = native
    assert request['authority'] == {'kind': 'current-user-request'}
    assert request['target']['action'] == 'fill-assessment' and request['target']['assessment_id'] == record['id']
    assert app.status(request['id']) == request
    assert owner.pending(request['id'], record['id'], action='fill') == request
    assert app.assessment_request(record['id'])['kind'] == 'native-assessment-assistance'
    assert not (app.root / 'data/postings').exists()
    assert not (app.root / '.private/current-requests').exists()
    assert owner.bind(record['id'], record['binding'], by='web') == record


def test_facts_questions_and_refill_do_not_invalidate_fill_authority(native):
    app, owner, browser, record, request = native
    first = filled(native)
    (app.root / 'profile.yml').write_text('name: New confirmed answer\n')
    assert owner.pending(request['id'], record['id'], action='fill')['state'] == 'pending'
    assert app.assessment_request(record['id'])['id'] == record['id']
    with pytest.raises(Refused):
        owner.snapshot(record['id'])
    browser.page['fields'][0]['value'] = 'An updated reasoning answer without a CV quotation.'
    second = filled(native)
    assert second['digest'] != first['digest'] and second['complete'] is True
    assert owner.snapshot(record['id']) == second


def test_native_reasoning_needs_neither_profile_nor_resume(native):
    app, owner, _, record, _ = native
    (app.root / 'profile.yml').unlink()
    assert filled(native)['rows'][0]['value'].startswith('Repeatedly halve')
    assert owner.snapshot(record['id'])['complete'] is True


@pytest.mark.parametrize('change', ['field', 'safety', 'step', 'compare', 'options', 'choice', 'identity'])
def test_malformed_or_unverified_native_page_refuses_with_typed_error(native, change):
    _, owner, browser, record, request = native
    if change == 'field':browser.page['fields'] = [False]
    elif change == 'safety':browser.page['safety_fields'] = False
    elif change == 'step':browser.page['step'] = True
    elif change == 'identity':browser.page['identity_verified'] = False
    elif change == 'compare':browser.page['fields'][0]['compare'] = False
    elif change == 'options':browser.page['fields'][0]['options'] = [False]
    else:browser.page['fields'][0]['choice'] = False
    with pytest.raises(Refused):
        owner.record_fill(record['id'], request['id'])
    assert not owner._path(record['id'], 'fill').exists()


def test_observed_provider_errors_cannot_be_certified_complete(native):
    _, owner, browser, record, request = native
    errors = ['Answer was not accepted by the provider']
    browser.page['errors'] = errors
    with pytest.raises(Refused) as error:
        owner.record_fill(record['id'], request['id'])
    assert error.value.code == 'FORM_ERRORS' and browser.page['errors'] == errors
    assert not owner._path(record['id'], 'fill').exists()


def test_older_saved_evidence_with_provider_errors_cannot_be_previewed(native):
    _, owner, _, record, _ = native
    value = filled(native)
    value['steps'][0]['errors'] = ['An unresolved observed provider error']
    value['digest'] = digest({k: v for k, v in value.items() if k != 'digest'})
    write_json(owner._path(record['id'], 'fill'), value)
    for operation in (owner.snapshot, owner.preview_submit):
        with pytest.raises(Refused) as error:
            operation(record['id'])
        assert error.value.code == 'FORM_ERRORS'


@pytest.mark.parametrize('observed', ['current', 'earlier-step'])
def test_current_owner_errors_hold_an_older_valid_snapshot_and_preview(native, observed):
    _, owner, browser, record, _ = native
    filled(native)
    if observed == 'current':
        browser.page['errors'] = ['Current provider validation failed']
    else:
        step = deepcopy(browser.page)
        step['errors'] = ['A previously observed step failed provider validation']
        browser.steps = [step]
    for operation in (owner.snapshot, owner.preview_submit):
        with pytest.raises(Refused) as error:
            operation(record['id'])
        assert error.value.code == 'FORM_ERRORS'


def test_legacy_offline_record_keeps_its_facts_check_but_native_source_is_separate(app, source):
    from test_followups import Agent
    app.agents = Agent()
    write_json(app.root / 'settings.json', {'roles': {'worker': {'app': 'codex', 'model': 'fixture', 'reasoning_effort': 'high'}}})
    result = app.assessment(source, request='Help offline', by='phone', context={'question': 'Explain search'})
    rid = result['tool_handoff']['request_id']
    assert app.assessment_request(rid)['kind'] == 'assessment-assistance'
    (app.root / 'profile.yml').write_text('name: changed\n')
    with pytest.raises(Refused) as error:
        app.assessment_request(rid)
    assert error.value.code == 'FOLLOWUP_STALE'
    assert app.read_assessment_source(rid)['id'] == rid
    with pytest.raises(Refused) as error:
        NativeAssessments(app.root)._source(rid)
    assert error.value.code == 'ASSESSMENT_NATIVE_SOURCE_REQUIRED'


def test_current_final_person_request_is_required_after_complete_answer_preview(native):
    app, owner, browser, record, fill_request = native
    snapshot = filled(native)
    with pytest.raises(Refused):
        owner.claim(fill_request['id'], record['id'], browser_lease=snapshot['browser'])
    plan = owner.preview_submit(record['id'])
    assert not app.status(fill_request['id']).get('execution_started_at')
    for by in ('agent', 'standing-grant'):
        with pytest.raises(Refused):
            app.request(plan['id'], by=by, displayed_digest=plan['digest'], request_nonce='bad')
    request = app.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='final-tap')
    assert app.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='final-tap') == request
    claimed = owner.claim(request['id'], record['id'], browser_lease=snapshot['browser'])
    assert claimed['execution'] == snapshot and claimed['intent']['request_id'] == request['id']
    assert not claimed.get('execution_started_at')


def test_shared_capability_validates_actual_native_snapshot_and_consumes_once(native):
    app, owner, browser, record, _ = native
    request = final_request(native)
    context = owner.context(request['id'], record['id'])
    capability = resolve_final(browser, context, dry_run=True)
    assert type(capability) is AssessmentFinalCapability
    capability.validate_context()
    last = owner.fill(record['id'])['steps'][-1]
    approved = (last['rows'], last.get('prefix'), last['url'], last)
    capability.validate_approved(approved)
    capability.pre_execute(last['url'])
    capability.before_dispatch(context['browser'])
    assert app.status(request['id'])['state'] == 'pending'
    owner.claim(request['id'], record['id'], browser_lease=context['browser'])
    real = resolve_final(browser, context, dry_run=False)
    real.validate_context()
    real.pre_execute(last['url'])
    real.before_dispatch(context['browser'])
    assert app.status(request['id'])['state'] == 'dispatching'
    with pytest.raises(Refused):
        real.before_dispatch(context['browser'])
    with pytest.raises(Refused):
        app.request(app.plan(request['plan_id'])['id'], by='phone', displayed_digest=request['plan_digest'], request_nonce='another-final')


@pytest.mark.parametrize('change', ['answer', 'terms', 'options', 'definition', 'private-lease', 'context', 'profile'])
def test_changed_final_evidence_refuses_before_consumption(native, change):
    app, owner, browser, record, _ = native
    request = final_request(native)
    context = owner.context(request['id'], record['id'])
    owner.claim(request['id'], record['id'], browser_lease=context['browser'])
    if change == 'answer':browser.page['fields'][0]['value'] = 'Changed'
    elif change == 'terms':browser.page['submission_terms'] = 'Changed terms'
    elif change == 'options':browser.page['fields'][0]['options'] = ['New option']
    elif change == 'definition':browser.evidence['definition']['source_version'] = 'Changed definition'
    elif change == 'private-lease':
        path = browser._path(browser.state['handle'])
        saved = read_json(path); saved['tab'] = 'other'; write_json(path, saved)
    elif change == 'context':browser.state['context'] = 'other'; browser.persist()
    else:(app.root / 'profile.yml').write_text('name: changed\n')
    with pytest.raises(Refused):
        resolve_final(browser, context, dry_run=False).before_dispatch(context['browser'])
    assert not app.status(request['id']).get('execution_started_at')


@pytest.mark.parametrize('change', ['unknown', 'captcha', 'missing', 'new-step', 'wrong-source', 'stored-file', 'saved-file'])
def test_record_fill_never_accepts_missing_or_unaccounted_native_evidence(native, change):
    _, owner, browser, record, request = native
    if change == 'unknown':browser.page['unreadable'] = ['Unsupported native widget']
    elif change == 'captcha':browser.page['challenge'] = True
    elif change == 'missing':browser.page['fields'][0]['value'] = ''
    elif change == 'new-step':browser.evidence['definition']['step_ids'].append('unobserved-future-page')
    elif change == 'wrong-source':browser.evidence['context_digest'] = '0' * 64
    else:browser.page['fields'][0]['stored_file' if change == 'stored-file' else 'saved_file'] = {'unverified': True}
    with pytest.raises(Refused):
        owner.record_fill(record['id'], request['id'])
    assert not owner._path(record['id'], 'fill').exists()


def test_claimed_unknown_outcome_stays_in_same_followups_journal(native):
    app, owner, _, record, _ = native
    request = final_request(native)
    snapshot = owner.snapshot(record['id'])
    owner.claim(request['id'], record['id'], browser_lease=snapshot['browser'])
    owner.begin_action(request['id'], record['id'], browser_lease=snapshot['browser'])
    result = owner.finalize(request['id'], record['id'], state='uncertain', receipt={'code': 'lost reply'})
    assert result == app.status(request['id']) and result['state'] == 'uncertain'
    with pytest.raises(Refused):
        app.request(request['plan_id'], by='web', displayed_digest=request['plan_digest'], request_nonce='retry')


def test_definitive_hold_before_native_consumption_allows_fresh_person_request(native):
    app, owner, _, record, _ = native
    request = final_request(native)
    snapshot = owner.snapshot(record['id'])
    owner.claim(request['id'], record['id'], browser_lease=snapshot['browser'])
    held = owner.finalize(request['id'], record['id'], state='held', receipt={'code': 'PRE_DISPATCH_HOLD'})
    assert held['state'] == 'held' and not held.get('execution_started_at')
    fresh = app.request(request['plan_id'], by='phone', displayed_digest=request['plan_digest'], request_nonce='fresh-person-request')
    assert fresh['id'] != request['id'] and fresh['state'] == 'pending'


def test_completed_native_final_requires_owned_receipt_and_actual_confirmation(native):
    app, owner, browser, record, _ = native
    request = final_request(native)
    snapshot = owner.snapshot(record['id'])
    owner.claim(request['id'], record['id'], browser_lease=snapshot['browser'])
    owner.begin_action(request['id'], record['id'], browser_lease=snapshot['browser'])
    with pytest.raises(Refused):
        owner.finalize(request['id'], record['id'], state='completed', receipt={'done': True})
    receipt = {'career_submit': True, 'click_method': 'guarded-dom', 'nonce': 'a' * 64}
    browser.evidence.update(final_receipt=receipt, final_request_id=request['id'])
    browser.page.update(url=browser.state['origin'] + '/confirmation', fields=[], confirmation='Assessment received')
    done = owner.finalize(request['id'], record['id'], state='completed', receipt=receipt)
    assert done['state'] == 'completed'
    assert owner.finalize(request['id'], record['id'], state='completed', receipt=receipt) == done


def test_native_plans_cannot_enter_google_executor(native):
    app, _, _, _, request = native
    with pytest.raises(Refused) as error:
        app.execute(request['id'])
    assert error.value.code == 'ASSESSMENT_NATIVE_EXECUTOR_REQUIRED'


def test_shared_structural_validator_is_data_only_and_prefixes_are_routing_only(native):
    _, owner, browser, record, _ = native
    request = final_request(native)
    context = owner.context(request['id'], record['id'])
    assert validate_final_context(context) == 'assessment'
    with pytest.raises(Refused):
        validate_final_context(dict(context, current_request_id='assessment-submit:' + request['id']))
    with pytest.raises(Refused):
        validate_final_context(dict(context, grant=True))
    forged = dict(context, current_request_id='0' * 32)
    assert validate_final_context(forged) == 'assessment'
    with pytest.raises(Refused):
        resolve_final(browser, forged, dry_run=True).validate_context()


def test_source_version_drift_invalidates_even_fill_authority(native, message):
    app, owner, _, record, request = native
    message['snippet'] = 'Changed exact source'
    app.record_message('fixture-mail', message)
    with pytest.raises(Refused):
        owner.pending(request['id'], record['id'], action='fill')


def test_native_file_bytes_are_bound_after_recording(native):
    app, owner, browser, record, _ = native
    path = app.root / 'solution.txt'; path.write_text('Exact answer file')
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    field = {'name': 'Solution file', 'type': 'file', 'required': True, 'selector': '#file', 'value': path.name,
             'sha256': sha, 'write': {'command': 'upload'}, 'compare': {'mode': 'exact'}, 'options': []}
    browser.page['fields'].append(field)
    browser.evidence['files'] = [{'step_id': 'question-one', 'field': field['name'], 'path': path.name,
                                  'name': path.name, 'sha256': sha}]
    snapshot = filled(native)
    assert snapshot['rows'][-1]['upload_sha256'] == sha
    path.write_text('Changed file')
    with pytest.raises(Refused):owner.snapshot(record['id'])


def test_source_creation_never_needs_facts_or_runs_an_agent(app, source, monkeypatch):
    monkeypatch.setattr(app, 'known_facts', lambda: (_ for _ in ()).throw(AssertionError('No initial facts required')))
    record = app.record_assessment(source, request='Take this assessment', by='phone', context={'version': 'one'})
    assert record['kind'] == 'native-assessment-assistance' and 'facts_digest' not in record
    assert app.assessment_request(record['id']) == record


@pytest.mark.parametrize('action', ['fill', 'submit'])
def test_native_plan_cannot_hide_the_canonical_target_or_answers(native, action):
    app, owner, _, record, request = native
    if action == 'submit':
        filled(native)
        plan = owner.preview_submit(record['id'])
    else:
        plan = app.plan(request['plan_id'])
    misleading = {**plan['display'], 'answers': []}
    with pytest.raises(Refused):
        app.native_plan(plan['action'], target=plan['target'], source=plan['source'],
                        display=misleading, evidence=plan['evidence'])
    # Even an already persisted lower-level plan must pass the same canonical check.
    bad = app._persist_plan({k: v for k, v in {**plan, 'display': misleading}.items() if k not in ('id', 'digest')})
    with pytest.raises(Refused):
        app.request(bad['id'], by='phone', displayed_digest=bad['digest'], request_nonce='misleading-' + action)


def test_completed_fill_precedes_fresh_final_request_in_the_same_journal(native):
    app, owner, _, record, request = native
    snapshot = filled(native)
    receipt = {'assessment_id': record['id'], 'snapshot_digest': snapshot['digest'], 'browser': snapshot['browser']}
    assert owner.finalize(request['id'], record['id'], state='completed', receipt=receipt)['state'] == 'completed'
    plan = owner.preview_submit(record['id'])
    final = app.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='after-completed-fill')
    assert owner.pending(final['id'], record['id'], action='submit')['state'] == 'pending'


def second_native(native):
    app, owner, _, first, _ = native
    source = app.read_assessment_source(first['id'])['source']
    assistance = app.record_assessment(source, request='Continue this assessment', by='web',
        context={'version': 'new-observed-context', 'question': 'A revised question'})
    binding = {**first['binding'], 'company_revision': 'revised-identity', 'context_digest': digest(assistance['assessment'])}
    record = owner.bind(assistance['id'], binding, by='web')
    browser = EngineEvidence(app.root, record)
    second = NativeAssessments(app.root, browser=browser)
    return second, record


@pytest.mark.parametrize('state', ['dispatching', 'uncertain'])
@pytest.mark.parametrize('next_action', ['fill', 'submit'])
def test_native_resource_attempt_blocks_other_ids_actions_and_context_versions(native, state, next_action):
    app, owner, _, record, _ = native
    filled(native)
    second, second_record = second_native(native)
    plan = second.preview_fill(second_record['id'])
    request = app.request(plan['id'], by='web', displayed_digest=plan['digest'], request_nonce='second-fill')
    second.record_fill(second_record['id'], request['id'])
    # Both IDs now have real captured evidence; a pending next action may supersede a pending fill.
    plan = owner.preview_submit(record['id'])
    request = app.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='first-final')
    lease = owner.snapshot(record['id'])['browser']
    owner.claim(request['id'], record['id'], browser_lease=lease)
    owner.begin_action(request['id'], record['id'], browser_lease=lease)
    if state == 'uncertain':
        owner.finalize(request['id'], record['id'], state='uncertain', receipt={'code': 'LOST_REPLY'})
    next_plan = (second.preview_fill if next_action == 'fill' else second.preview_submit)(second_record['id'])
    assert next_plan['target'] != plan['target']
    assert app._request_slot(next_plan) == app._request_slot(plan)
    with pytest.raises(Refused) as error:
        app.request(next_plan['id'], by='web', displayed_digest=next_plan['digest'], request_nonce='new-aid-' + next_action)
    assert error.value.code == 'FOLLOWUP_ALREADY_ATTEMPTED'
    assert app.status(request['id'])['state'] == state


def test_native_resource_pending_selection_and_cancelled_next_action_are_exact(native):
    app, owner, _, record, first = native
    second, second_record = second_native(native)
    plan = second.preview_fill(second_record['id'])
    selected = app.request(plan['id'], by='web', displayed_digest=plan['digest'], request_nonce='selected-second')
    assert selected['target']['assessment_id'] != first['target']['assessment_id']
    with pytest.raises(Refused):owner.pending(first['id'], record['id'], action='fill')
    app.cancel(selected['id'], by='web')
    original = app.plan(first['plan_id'])
    fresh = app.request(original['id'], by='phone', displayed_digest=original['digest'], request_nonce='new-original')
    assert owner.pending(fresh['id'], record['id'], action='fill') == fresh


def test_non_native_followup_slots_retain_their_existing_exact_targets(app, source):
    from test_followups import preview, calendar
    reply, event = preview(app, source), calendar(app, source)
    requests = [app.request(p['id'], by='phone', displayed_digest=p['digest'], request_nonce='slot-' + p['action'])
                for p in (reply, event)]
    latest = read_json(app._path('latest.json'))
    for plan, request in zip((reply, event), requests):
        assert app._request_slot(plan) == digest(plan['target'])
        assert latest[digest(plan['target'])] == request['id']


def test_multi_page_capture_requires_actual_owned_nonfinal_navigation(native):
    _, owner, browser, record, request = native
    first = deepcopy(browser.page)
    first['submit_control'] = None
    first['next_control'] = {'name': 'Next', 'selector': '#next', 'enabled': True,
        'non_submitting': True, 'evidence': 'Observed non-final transition'}
    browser.page['step']['id'] = 'question-two'
    browser.steps = [first, deepcopy(browser.page)]
    browser.evidence['definition']['step_ids'] = ['question-one', 'question-two']
    with pytest.raises(Refused):owner.record_fill(record['id'], request['id'])
    browser.evidence['navigation_receipts'] = [{'from_step': 'question-one', 'to_step': 'question-two',
        'browser': owner._owner(record), 'observed': True, 'control': first['next_control']}]
    assert owner.record_fill(record['id'], request['id'])['complete'] is True
    browser.evidence['navigation_receipts'][0]['control'] = {'name': 'Unproven'}
    with pytest.raises(Refused):owner.record_fill(record['id'], request['id'])


def test_site_adapter_and_native_resolver_use_same_structural_validator(native, tmp_path, monkeypatch):
    import native_final
    from site_adapters import SiteAdapters
    app, owner, browser, record, _ = native
    request = final_request(native)
    context = owner.context(request['id'], record['id'])
    calls = []
    original = native_final.validate_final_context
    def checked(value):
        calls.append(value)
        return original(value)
    monkeypatch.setattr(native_final, 'validate_final_context', checked)
    api = SiteAdapters(tmp_path / 'empty-adapters')
    monkeypatch.setattr(api, 'describe', lambda *a, **k: {'login': 'assessment-proof', 'reader': None,
        'commands': {'submit': {'site': 'assessment-provider', 'name': 'submit', 'arguments': []}}})
    def guarded(request, *, context):
        resolve_final(browser, context, dry_run=True).validate_context()
        return {'validated': True}
    result = api.invoke('assessment-provider', 'submit', execute=guarded, context=context)
    assert result['result'] == {'validated': True} and calls == [context, context]
    with pytest.raises(Refused):
        api.invoke('assessment-provider', 'submit', execute=guarded, context=dict(context, grant=True))
