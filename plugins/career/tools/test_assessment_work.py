"""Request routing and owner/source/answer contracts without native browser IO."""
import environment
from copy import deepcopy
import hashlib
import json

import pytest

from assessment_native import NativeAssessments
from assessment_work import AssessmentBrowserOwner, validate_answers
from company_work import CompanyWork
from integrations import Agents
from runtime import Refused, read_json, write_json
from test_followups import app, source, message
from test_assessment_native import native, filled
from test_company_work import company, dispatch
from test_company_workers import CLI, configured
from test_work_requests import search, picked
from worker_queue import WorkerQueue, company_reservations
from work_request_store import WorkRequestStore, route_native_request
from workflow import digest


def refuses(code, callback):
    with pytest.raises(Refused) as error:
        callback()
    assert error.value.code == code


def test_native_route_is_readonly_actual_plan_action_and_no_posting_ledger(native):
    followups, owner, browser, binding, request = native
    before = {p.relative_to(followups.root): p.read_bytes() for p in followups.root.rglob('*') if p.is_file()}
    routed = route_native_request(followups.root, request['id'])
    assert routed == 'assessment-fill:' + request['id']
    store = WorkRequestStore(followups.root)
    assert store.selection(routed, binding['id'], intent='fill')['id'] == routed
    assert store.owned(routed, binding['id'], 'fill') == dict(id=binding['id'],
        company_key='explicit-company', company_revision='identity-one', site='assessment-provider')
    assert store.execution_directory(routed).name == 'assessment-fill-' + request['id']
    assert {p.relative_to(followups.root): p.read_bytes() for p in followups.root.rglob('*') if p.is_file()} == before
    assert not (followups.root / 'data/postings').exists()
    assert not (followups.root / '.private/current-requests').exists()
    refuses('CURRENT_REQUEST_REQUIRED', lambda: store.read('assessment-submit:' + request['id']))


@pytest.mark.parametrize('routed', ['assessment-other:' + 'a' * 32, 'assessment-fill:../escape', 'assessment-fill:' + 'A' * 32])
def test_unknown_or_unsafe_request_routing_refuses(app, routed):
    refuses('CURRENT_REQUEST_REQUIRED', lambda: WorkRequestStore(app.root).read(routed))


def test_owner_membership_can_read_after_completed_fill_without_reopening_authority(native):
    followups, owner, browser, binding, request = native
    snapshot = filled(native)
    routed = route_native_request(followups.root, request['id'])
    receipt = dict(assessment_id=binding['id'], snapshot_digest=snapshot['digest'], browser=snapshot['browser'])
    owner.finalize(request['id'], binding['id'], state='completed', receipt=receipt)
    store = WorkRequestStore(followups.root)
    assert store.owned(routed, binding['id'], 'fill')['company_key'] == binding['binding']['company_key']
    refuses('CURRENT_REQUEST_REQUIRED', lambda: store.selection(routed, binding['id'], intent='fill'))


@pytest.mark.parametrize('bad', [True, None, {}, {'version': 1, 'step_id': 'actual', 'values': {}, 'complete': True},
    {'version': 1, 'step_id': 'actual', 'values': {'Question': {'js': 'write'}}}])
def test_answer_data_has_no_selectors_callbacks_or_complete_flag(bad):
    refuses('ASSESSMENT_ANSWERS', lambda: validate_answers(bad))


def test_application_answer_payload_refuses_before_owner_or_native_io(company, search, monkeypatch):
    workflow = picked(search); broker, cli = company
    _, did = dispatch(company, workflow)
    monkeypatch.setattr(broker, 'owner', lambda *args: pytest.fail('App answer payload reached owner/IO.'))
    refuses('COMPANY_TOOL', lambda: broker.engine(did,
        assessment_answers={'version': 1, 'step_id': 'actual', 'values': {'Question': 'value'}}))
    assert not workflow.browser.opened and len(cli.calls) == 1


def test_submit_answer_payload_refuses_before_owner_io(native, monkeypatch):
    followups, owner, browser, binding, request = native
    filled(native)
    plan = owner.preview_submit(binding['id'])
    final = followups.request(plan['id'], by='web', displayed_digest=plan['digest'], request_nonce='person-final')
    routed = route_native_request(followups.root, final['id'])
    settings = read_json(followups.root / 'settings.json'); settings.update(configured())
    write_json(followups.root / 'settings.json', settings)
    ask = followups.root / 'fake-ask.py'; ask.write_text('# Boundary only.\n')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    cli = CLI('codex')
    import subprocess
    def runner(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout=cli(argv), stderr='')
    broker = CompanyWork(followups.root, agents=Agents(settings, root=followups.root, message_runner=runner))
    records = []
    queue = WorkerQueue(followups.root, action_callback=lambda context, row, **kwargs:
        records.append(broker.dispatch(row, current_request_id=routed, action='submit')))
    assert queue.run([broker.owned(routed, binding['id'], 'submit')], action='submit', current_request_id=routed)['ok']
    monkeypatch.setattr(broker, 'owner', lambda *args: pytest.fail('Submit answer payload reached IO.'))
    refuses('COMPANY_TOOL', lambda: broker.engine(records[0]['scope']['dispatch_id'],
        assessment_answers={'version': 1, 'step_id': 'actual', 'values': {'Question': 'value'}}))
    assert company_reservations(followups.root)[0]['state'] == 'active'


@pytest.fixture
def source_definition(app, source):
    raw = json.dumps(dict(version=1, source_version='task-source-v1', step_ids=['reasoning'],
                         reasoning_fields={'reasoning': ['Explain binary search']}), separators=(',', ':'))
    raw_hash = hashlib.sha256(raw.encode()).hexdigest()
    context = dict(source_version='task-source-v1', definition_sha256=raw_hash)
    assistance = app.record_assessment(source, request='Help reason about this task', by='phone', context=context)
    owner = NativeAssessments(app.root)
    record = owner.bind(assistance['id'], dict(version=1, company_key='explicit-company', company_name='Explicit Company',
        company_revision='identity-one', account='browser-login', adapter_site='assessment-provider',
        proof_site='assessment-proof', url='https://assessment.example.invalid/task', context_digest=digest(context)), by='phone')
    declaration = dict(version=1, source_version='task-source-v1', step_ids=['reasoning'], raw=raw, raw_sha256=raw_hash,
                       context_digest=digest(context))
    return owner, record, declaration


@pytest.mark.parametrize('change', ['missing', 'raw-hash', 'context', 'version', 'steps', 'partial'])
def test_definition_cannot_be_invented_from_final_button_or_answer_data(source_definition, monkeypatch, change):
    native, binding, declared = source_definition
    owner = AssessmentBrowserOwner(native.root, binding['id'])
    monkeypatch.setattr(owner, 'knowledge', lambda: {'reader': {'sha256': 'a' * 64}})
    page = dict(step={'id': 'reasoning'}, assessment_definition=deepcopy(declared), submit_control={'name': 'Finish'})
    assert owner.definition(page)[0]['step_ids'] == ['reasoning']
    if change == 'missing': page.pop('assessment_definition')
    elif change == 'raw-hash': page['assessment_definition']['raw_sha256'] = 'b' * 64
    elif change == 'context': page['assessment_definition']['context_digest'] = 'b' * 64
    elif change == 'version': page['assessment_definition']['source_version'] = 'future-version'
    elif change == 'steps': page['assessment_definition']['step_ids'] = ['invented']
    else: page['next_control'] = {'name': 'Next', 'non_submitting': True}
    with pytest.raises(Refused): owner.definition(page)


def test_cancelled_native_request_retains_readonly_ownership_without_execution_authority(native):
    followups, owner, browser, binding, request = native
    routed = route_native_request(followups.root, request['id'])
    followups.cancel(request['id'], by='phone')
    store = WorkRequestStore(followups.root)
    assert store.owned(routed, binding['id'], 'fill')['id'] == binding['id']
    assert store.execution_entry(routed, binding['id'])['state'] == 'cancelled'
    refuses('CURRENT_REQUEST_REQUIRED', lambda: store.selection(routed, binding['id'], intent='fill'))


@pytest.mark.parametrize('change', ['private', 'symlink', 'aid', 'purpose', 'account'])
def test_closed_owner_reuses_component_exact_private_lease_validation(native, change):
    followups, owner, browser, binding, request = native
    owned = AssessmentBrowserOwner(followups.root, binding['id'])
    owned.check(browser)
    path = browser._path(browser.state['handle'])
    if change == 'private':
        saved = read_json(path); saved['tab'] = 'foreign'; write_json(path, saved)
    elif change == 'symlink':
        target = followups.root / 'foreign.json'; target.write_bytes(path.read_bytes())
        path.unlink(); path.symlink_to(target)
    elif change == 'aid': browser.state['assessment_id'] = 'b' * 32
    elif change == 'purpose': browser.state['purpose'] = 'application'
    else: browser.state['account'] = 'foreign'
    refuses('ASSESSMENT_BROWSER_CHANGED', lambda: owned.check(browser))


def test_unknown_personal_assessment_fact_uses_existing_questions_without_posting(source_definition):
    from assessment_work import AssessmentWork
    from integrations import OpenCLIBrowser
    native, binding, declared = source_definition
    owner = AssessmentWork(native.root, binding['id'], browser=OpenCLIBrowser({}, root=native.root))
    owner._question({'name': 'Your age'}, 'reasoning')
    owner._question({'name': 'Your age'}, 'reasoning')
    records = [read_json(path) for path in (native.root / 'data/questions').glob('*.json')]
    assert len(records) == 1 and records[0]['status'] == 'open'
    assert records[0]['applies_to'] == dict(assessment_id=binding['id'], assessment_field='Your age', step_id='reasoning')
    assert not (native.root / 'data/postings').exists()


def test_actual_projection_preserves_existing_person_cancellation(native):
    followups, owner, browser, binding, request = native
    routed = route_native_request(followups.root, request['id'])
    cancelled = followups.cancel(request['id'], by='phone')
    projected = WorkRequestStore(followups.root).project(routed, binding['id'],
        dict(id=binding['id'], state='held', error={'code':'CURRENT_REQUEST_REQUIRED'}), browser=browser)
    assert projected == cancelled == followups.status(request['id'])
    assert not owner._path(binding['id'], 'fill').exists()


@pytest.mark.parametrize('change', ['multiple', 'unknown-workflow', 'reasoning-string', 'duplicate-reasoning'])
def test_matching_source_still_needs_supported_complete_definition(app, source, monkeypatch, change):
    raw = dict(version=1, source_version='observed-source', step_ids=['reasoning'],
               reasoning_fields={'reasoning':['Explain binary search']})
    if change == 'multiple': raw['step_ids'].append('unobserved-page')
    elif change == 'unknown-workflow': raw['expected_files'] = ['not-observed.txt']
    elif change == 'reasoning-string': raw['reasoning_fields']['reasoning'] = 'Explain binary search'
    else: raw['reasoning_fields']['reasoning'] *= 2
    raw = json.dumps(raw, separators=(',', ':'))
    context = dict(source_version='observed-source', definition_sha256=hashlib.sha256(raw.encode()).hexdigest())
    assistance = app.record_assessment(source, request='Help with this task', by='phone', context=context)
    native = NativeAssessments(app.root)
    record = native.bind(assistance['id'], dict(version=1, company_key='explicit-company', company_name='Explicit Company',
        company_revision='one', account='synthetic', adapter_site='fixture', proof_site='fixture',
        url='https://fixture.example.invalid/assessment', context_digest=digest(context)), by='phone')
    owner = AssessmentBrowserOwner(app.root, record['id'])
    monkeypatch.setattr(owner, 'knowledge', lambda: {'reader': {'sha256': 'a' * 64}})
    page = dict(step={'id':'reasoning'}, assessment_definition=dict(version=1, raw=raw,
        raw_sha256=context['definition_sha256'], source_version='observed-source',
        context_digest=digest(context), step_ids=json.loads(raw)['step_ids']))
    refuses('ASSESSMENT_COVERAGE_REQUIRED', lambda: owner.definition(page))
