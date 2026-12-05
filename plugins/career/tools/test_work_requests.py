"""The actual queue/workflow/ledger execute using external browser/agent fixtures only."""
if __package__:
    from . import environment
else:
    import environment

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from current_requests import CurrentRequests
from runtime import Refused, read_json, write_json
from test_workflow import Agents, Browser, Text, make_system, seed
from test_workflow import api, system
from worker_queue import WorkerQueue
from workflow import Workflow
import work_requests
from testing.company_cli import company_cli


@pytest.fixture
def search(tmp_path, monkeypatch):
    base = make_system(tmp_path)
    contexts = {}
    def factory(application):
        pid = application['id']
        if pid not in contexts:
            contexts[pid] = Workflow(tmp_path, posting_id=pid,
                browser=Browser(storage=tmp_path / '.private' / ('fixture-browser-' + pid + '.json')),
                agents=Agents(), text=Text())
        return contexts[pid]
    factory.agent_runner=company_cli(tmp_path,monkeypatch,workflow_factory=factory)
    return base, contexts, factory


def picked(search, pid='job-one'):
    _, _, factory = search
    workflow = factory({'id': pid})
    workflow.dispatch('pick', pid, decision='approved')
    return workflow


def prepared(search, pid='job-one', *, approve=True):
    workflow = picked(search, pid)
    workflow.dispatch('fill', pid)
    if approve:
        for box in workflow.review(pid)['boxes']:
            if box['state'] != 'approved': workflow.dispatch('box', pid, name=box['name'], decision='approve')
        workflow.dispatch('approve-submit', pid, fill_digest=CurrentRequests.snapshot(workflow, pid)['fill_digest'])
    return workflow


def issue(workflow, intent, pids=('job-one',)):
    requests = CurrentRequests(workflow.root)
    if intent == 'fill': entries = [dict(id=pid) for pid in pids]
    else:
        entries = [requests.snapshot(workflow, pid) for pid in pids]
        if intent == 'apply': entries = [{key:item[key] for key in ('id', 'approved_content', 'material_digest')} for item in entries]
    return requests.issue(workflow, entries, intent=intent, by='phone')['id']


def execute(search, request_id, **kwargs):
    base, _, factory = search
    return work_requests.execute(base.root, request_id, workflow_factory=factory,agent_runner=factory.agent_runner, **kwargs)


def test_fill_uses_real_queue_and_per_app_workflow_once_without_submission(search):
    workflow = picked(search)
    request_id = issue(workflow, 'fill')
    result = execute(search, request_id)
    assert result['request_id'] == request_id and result['state'] == 'completed', result
    assert result['applications'][0]['state'] == 'filled'
    assert workflow.browser.opened and not workflow.browser.clicks
    assert CurrentRequests(workflow.root).read(request_id)['applications']['job-one']['state'] == 'completed'
    opened = copy.deepcopy(workflow.browser.opened)
    assert execute(search, request_id) == result
    assert workflow.browser.opened == opened
    assert read_json(workflow.root / '.private/work-requests' / request_id / 'receipt.json') == result


def test_submit_consumes_same_opaque_request_and_confirms_exactly_once(search):
    workflow = prepared(search)
    request_id = issue(workflow, 'submit')
    result = execute(search, request_id)
    assert result['state'] == 'completed' and result['applications'][0]['state'] == 'submitted', result
    assert workflow.browser.clicks == ['Submit application']
    assert read_json(workflow.adir('job-one') / 'submit-intent.json')['current_request_id'] == request_id
    assert execute(search, request_id) == result and len(workflow.browser.clicks) == 1


def test_submit_restores_only_exact_approved_snapshot_when_no_active_form(search):
    workflow = prepared(search)
    request_id = issue(workflow, 'submit')
    before = CurrentRequests.snapshot(workflow, 'job-one')
    write_json(workflow.session_path(), {})
    result = execute(search, request_id)
    assert result['state'] == 'completed', result
    assert result['applications'][0]['state'] == 'submitted' and len(workflow.browser.opened) == 2
    assert CurrentRequests.snapshot(workflow, 'job-one') == before
    assert workflow.browser.clicks == ['Submit application']


def test_one_tap_fills_validates_exact_proposed_content_approves_and_submits(search):
    workflow = prepared(search, approve=False)
    # The proposal is based on a concrete filled form, without any submit approval.
    request_id = issue(workflow, 'apply')
    assert not workflow.record('job-one')['ruling'].get('submit_digest')
    result = execute(search, request_id)
    assert result['state'] == 'completed', result
    assert workflow.browser.clicks == ['Submit application']
    assert workflow.record('job-one')['ruling']['submit_approved_by'] == 'phone'


@pytest.mark.parametrize('change', ['material', 'review', 'superseded'])
def test_stale_submit_does_not_bind_restore_or_click(search, change):
    workflow = prepared(search)
    request_id = issue(workflow, 'submit')
    if change == 'material': (workflow.root / 'resume.txt').write_text('Changed fixture material')
    elif change == 'review':
        review = workflow.review('job-one'); review['note'] = 'Changed fixture review'
        write_json(workflow.adir('job-one') / 'review.json', review)
    else: issue(workflow, 'submit')
    write_json(workflow.session_path(), {})
    result = execute(search, request_id)
    assert result['state'] == 'held' and not workflow.browser.clicks
    assert len(workflow.browser.opened) == 1


@pytest.mark.parametrize('hold', ['new-question', 'reviewer', 'changed-answer'])
def test_one_tap_unknowns_and_new_review_flags_hold_instead_of_inventing_authority(search, hold):
    workflow = prepared(search, approve=False)
    request_id = issue(workflow, 'apply')
    if hold == 'new-question':
        import questions
        questions.add(workflow.question_paths(), topic='application', title='New context',
            question='Which new detail?', kind='text', posting_id='job-one')
    elif hold == 'reviewer':
        review = workflow.review('job-one')
        review['boxes'][0]['flags'].append(dict(source='reviewer', severity='warn', text='Fixture reviewer flag'))
        write_json(workflow.adir('job-one') / 'review.json', review)
    else:
        request = CurrentRequests(workflow.root).read(request_id)
        request['applications']['job-one']['approved_content']['rows'][0]['value'] = 'a-different-proposal@example.org'
        write_json(workflow.root / '.private/current-requests' / (request_id + '.json'), request)
    result = execute(search, request_id)
    assert result['state'] == 'held', result
    assert not workflow.browser.clicks and not workflow.record('job-one')['ruling'].get('submit_digest')


def test_uncertain_attempt_retains_receipt_and_never_replays_after_restart(search):
    workflow = prepared(search)
    request_id = issue(workflow, 'submit')
    workflow.browser.show_confirmation = False
    workflow.browser.persist()
    result = execute(search, request_id)
    assert result['state'] == 'uncertain', result
    assert len(workflow.browser.clicks) == 1
    assert CurrentRequests(workflow.root).read(request_id)['applications']['job-one']['state'] == 'uncertain'
    assert execute(search, request_id) == result and len(workflow.browser.clicks) == 1


def test_existing_claim_is_never_retried(search):
    workflow = prepared(search)
    request_id = issue(workflow, 'submit')
    CurrentRequests(workflow.root).claim(workflow, request_id, 'job-one')
    result = execute(search, request_id)
    assert result['state'] == 'uncertain' and not workflow.browser.clicks and len(workflow.browser.opened) == 1


def test_parallel_workers_use_distinct_contexts_and_one_bad_application_does_not_block_other(search):
    base, contexts, factory = search
    seed(base, 'job-two')
    rec = base.record('job-two'); rec.update(site='another-fixture-site',company='Another fixture company'); base.save(rec)
    first, second = picked(search), picked(search, 'job-two')
    first.browser.blocked = True
    request_id = issue(base, 'fill', ('job-one', 'job-two'))
    result = execute(search, request_id)
    assert result['state'] == 'partial', result
    assert [item['state'] for item in result['applications']] == ['held', 'filled']
    assert contexts['job-one'] is not contexts['job-two'] and not first.browser.clicks and not second.browser.clicks


def test_default_factory_is_real_per_app_workflow_with_only_external_adapters_replaced(search, monkeypatch):
    import workflow as module
    base, _, _ = search
    picked(search)
    request_id = issue(base, 'fill')
    browsers = []
    def browser(*args, **kwargs):
        instance = Browser(); browsers.append(instance); return instance
    monkeypatch.setattr(module, 'OpenCLIBrowser', browser)
    monkeypatch.setattr(module, 'Agents', lambda *args, **kwargs: Agents())
    fixture_destination = module.Text.destination
    class FixtureText(Text):
        def __init__(self, *args, **kwargs): super().__init__()
        destination = staticmethod(fixture_destination)
    monkeypatch.setattr(module, 'Text', FixtureText)
    result = work_requests.execute(base.root, request_id,agent_runner=company_cli(base.root,monkeypatch))
    assert result['state'] == 'completed', result
    assert browsers and all(not browser.clicks for browser in browsers)
    assert all(getattr(browser,'posting_id',None)=='job-one' for browser in browsers if browser.opened or browser.writes)
    assert sum(len(browser.opened) for browser in browsers)==1


def test_disabled_queue_does_not_fall_back_to_an_agent(search):
    workflow = picked(search)
    request_id = issue(workflow, 'fill')
    write_json(workflow.root / 'settings.json', {**read_json(workflow.root / 'settings.json'), 'roles': {'worker': {'enabled': False}}})
    result = execute(search, request_id)
    assert result['state'] == 'held' and result['error']['code'] == 'ROLE_DISABLED'
    assert not workflow.browser.opened


def test_concurrent_duplicate_execution_does_not_start_a_second_fill(search, monkeypatch):
    workflow = picked(search)
    request_id = issue(workflow, 'fill')
    started, finish = Event(), Event()
    original = workflow.browser.open
    def open_form(self, *args, **kwargs):
        started.set(); assert finish.wait(5)
        return original(*args, **kwargs)
    monkeypatch.setattr(Browser, 'open', open_form)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(execute, search, request_id)
        assert started.wait(5)
        try:
            with pytest.raises(Refused) as error: execute(search, request_id)
            assert error.value.code == 'BUSY'
        finally: finish.set()
        assert first.result()['state'] == 'completed'
    assert len(workflow.browser.opened) == 1


def test_interrupted_execution_is_inspection_only_on_next_call(search):
    workflow = picked(search)
    request_id = issue(workflow, 'fill')
    def interrupted(*args, **kwargs): raise KeyboardInterrupt()
    workflow.browser.open = interrupted
    with pytest.raises(KeyboardInterrupt): execute(search, request_id)
    result = execute(search, request_id)
    assert result['state'] == 'uncertain' and result['applications'][0]['error']['code'] == 'COMPANY_OUTCOME_UNCERTAIN'
    assert not workflow.browser.opened


def test_queue_constructor_seam_keeps_actual_worker_queue(search):
    workflow = picked(search)
    request_id = issue(workflow, 'fill')
    calls = []
    def queue(*args, **kwargs):
        calls.append(kwargs)
        return WorkerQueue(*args, **kwargs)
    assert execute(search, request_id, queue=queue)['state'] == 'completed'
    assert len(calls) == 1 and calls[0]['workflow_factory'] is search[2]


def test_parallel_fills_reach_browser_in_separate_contexts(search, monkeypatch):
    base, contexts, _ = search
    seed(base, 'job-two')
    rec = base.record('job-two'); rec.update(site='another-fixture-site',company='Another fixture company'); base.save(rec)
    picked(search); picked(search, 'job-two')
    request_id = issue(base, 'fill', ('job-one', 'job-two'))
    barrier = Barrier(2)
    original = Browser.open
    def open_form(self, *args, **kwargs):
        barrier.wait(5)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Browser, 'open', open_form)
    result = execute(search, request_id)
    assert result['state'] == 'completed', result
    assert all(item['state'] == 'filled' for item in result['applications'])
    assert contexts['job-one'].session_path() != contexts['job-two'].session_path()


def test_learning_observations_are_recorded_before_one_tap_approvals(search):
    workflow = picked(search)
    workflow.agents.flags = {'Why this role?': [dict(severity='warn', text='Fixture reviewer flag')]}
    request_id = issue(workflow, 'fill')
    result = execute(search, request_id)
    assert result['state'] == 'completed' and result['applications'][0]['needs_preview'], result
    learning = read_json(workflow.root / '.private/onboarding.json')['learning']
    assert learning == [dict(application_id='job-one', needed_new_answers=False, reviewer_flagged=True, filled=True)]
    assert result['applications'][0]['learning']['reviewer_flagged']
    assert 'review_mode' not in read_json(workflow.root / 'settings.json')


def test_clean_completed_fill_proactively_offers_one_tap_at_chosen_threshold(search):
    import onboarding
    workflow = picked(search)
    onboarding.set_learning_window(workflow.root, 1, requested_by_user=True)
    result = execute(search, issue(workflow, 'fill'))
    assert result['state'] == 'completed'
    assert result['applications'][0]['learning']['offer']['state'] == 'queued'
    event = json.loads(workflow.agents.messages[-1])
    assert event['kind'] == 'one-tap-offer' and event['current_request_id'] is None
    assert onboarding.plan(workflow.root)['review_mode'] == 'two_tap'
    assert not workflow.browser.clicks


def test_incomplete_step_does_not_count_as_a_clean_filled_application(search):
    import onboarding
    workflow = picked(search)
    before_messages = list(workflow.agents.messages)
    onboarding.set_learning_window(workflow.root, 1, requested_by_user=True)
    workflow.browser.control = None
    workflow.browser.persist()
    partial = execute(search, issue(workflow, 'fill'))
    assert partial['state'] == 'held' and partial['applications'][0]['error']['code'] == 'STEP_CONTROL'
    assert workflow.fill('job-one')['complete'] is False
    assert onboarding.plan(workflow.root)['clean_applications'] == 0
    assert workflow.agents.messages == before_messages
    workflow.browser.control = {'name':'Submit application', 'enabled':True}
    workflow.browser.persist()
    finished = execute(search, issue(workflow, 'fill'))
    assert finished['state'] == 'completed'
    assert onboarding.plan(workflow.root)['clean_applications'] == 1
    assert finished['applications'][0]['learning']['offer']['state'] == 'queued'


def test_early_entry_fact_question_remains_nonclean_after_phone_answer_and_refill(search, monkeypatch):
    import onboarding
    import questions
    import yaml
    workflow = picked(search)
    before_messages = list(workflow.agents.messages)
    onboarding.set_learning_window(workflow.root, 1, requested_by_user=True)
    profile = workflow.profile(); profile['work_history'] = [{'title':'Fixture title'}]
    (workflow.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    original = workflow.populate_entries
    def source_fact_hold(rec, page, prefix=None):
        if 'current' not in workflow.profile()['work_history'][0]:
            workflow.ask_entry_holds(rec, page, [dict(code='ADAPTER_ENTRY_FACT_REQUIRED',
                profile_key='work_history.0.current', type='checkbox',
                field={'name':'Current employment', 'type':'checkbox'})])
            raise Refused('ENTRY_PLAN_HOLD', 'Fixture resolver requires the current-employment fact')
        return original(rec, page, prefix)
    monkeypatch.setattr(workflow, 'populate_entries', source_fact_hold)
    held = execute(search, issue(workflow, 'fill'))
    assert held['state'] == 'held' and held['applications'][0]['error']['code'] == 'ENTRY_PLAN_HOLD'
    assert not workflow.fill('job-one') and not workflow.review('job-one').get('fill_digest')
    q = next(q for q in questions.list_q(workflow.question_paths()) if (q.get('applies_to') or {}).get('entry_fact'))
    answered = questions.answer(workflow.question_paths(), q['id'], 'No', by='phone')
    assert answered['applied'] and not answered.get('apply_error'), answered
    assert workflow.profile()['work_history'][0]['current'] is False
    finished = execute(search, issue(workflow, 'fill'))
    assert finished['state'] == 'completed'
    assert finished['applications'][0]['learning']['needed_new_answers'] is True
    assert onboarding.plan(workflow.root)['clean_applications'] == 0
    assert workflow.agents.messages == before_messages


def test_missing_answer_learning_survives_a_successful_refill(search):
    import questions
    workflow = picked(search)
    workflow.browser.fields.append(dict(name='New personal detail', type='text', required=True, value=''))
    first = execute(search, issue(workflow, 'fill'))
    assert first['state'] == 'held' and first['applications'][0]['error']['code'] == 'MISSING_FACT', first
    learning = read_json(workflow.root / '.private/onboarding.json')['learning']
    assert len(learning) == 1 and learning[0]['needed_new_answers']
    question = next(q for q in questions.list_q(workflow.question_paths())
                    if (q.get('applies_to') or {}).get('form_question') == 'New personal detail')
    questions.answer(workflow.question_paths(), question['id'], 'An exact saved answer', by='phone', apply_now=False)
    second = execute(search, issue(workflow, 'fill'))
    assert second['state'] == 'completed', second
    learning = read_json(workflow.root / '.private/onboarding.json')['learning']
    assert len(learning) == 1 and learning[0]['needed_new_answers']


def test_missing_selected_record_does_not_stop_other_selected_application(search):
    workflow = picked(search)
    seed(workflow, 'job-two')
    request_id = issue(workflow, 'fill', ('job-one', 'job-two'))
    (workflow.root / 'data/postings/job-two.json').unlink()
    result = execute(search, request_id)
    assert result['state'] == 'partial', result
    assert [item['state'] for item in result['applications']] == ['filled', 'held']


def test_corrupt_receipt_never_treats_an_executed_id_as_unused(search):
    workflow = picked(search)
    request_id = issue(workflow, 'fill')
    result = execute(search, request_id)
    path = workflow.root / '.private/work-requests' / request_id / 'receipt.json'
    path.write_text('{broken')
    with pytest.raises(Refused) as error: execute(search, request_id)
    assert error.value.code == 'WORK_REQUEST_RECEIPT' and len(workflow.browser.opened) == 1


def test_existing_attempt_is_never_reopened_even_with_pending_fill_request(search):
    workflow = picked(search)
    request_id = issue(workflow, 'fill')
    write_json(workflow.adir('job-one') / 'submit-intent.json', dict(attempted_at='fixture-attempt'))
    result = execute(search, request_id)
    assert result['state'] == 'uncertain' and not workflow.browser.opened and not workflow.browser.clicks


def test_wrong_workflow_context_is_refused_without_browser_work(search):
    base, contexts, factory = search
    picked(search); seed(base, 'job-two')
    wrong = factory({'id': 'job-two'})
    factory=lambda app:wrong
    result = work_requests.execute(base.root, issue(base, 'fill'), workflow_factory=factory,
                                  agent_runner=search[2].agent_runner.__class__(base.root,workflow_factory=factory))
    assert result['state'] == 'held' and result['applications'][0]['error']['code'] == 'APPLICATION_CONTEXT'
    assert not wrong.browser.opened and not wrong.browser.clicks


def test_dependency_error_text_is_not_copied_into_receipts(search, monkeypatch):
    workflow = picked(search)
    def fail(*args, **kwargs): raise OSError('SECRET_FIXTURE_PAGE_TEXT')
    monkeypatch.setattr(Browser, 'open', fail)
    result = execute(search, issue(workflow, 'fill'))
    assert result['state'] == 'held' and 'SECRET_FIXTURE_PAGE_TEXT' not in str(result)


@pytest.mark.parametrize('severity', ['warn', 'block'])
def test_user_can_disable_reviewer_flag_holds_without_broadening_exact_content(search, severity):
    workflow = prepared(search, approve=False)
    review = workflow.review('job-one')
    review['boxes'][0]['flags'].append(dict(source='reviewer', severity=severity, text='A fixture reviewer flag'))
    write_json(workflow.adir('job-one') / 'review.json', review)
    write_json(workflow.root / 'settings.json', {**read_json(workflow.root / 'settings.json'),
                                               'review_policy': {'reviewer_flags': False}})
    request_id = issue(workflow, 'apply')
    result = execute(search, request_id)
    assert result['state'] == 'completed', result
    assert workflow.browser.clicks == ['Submit application']
    assert result['applications'][0]['learning']['reviewer_flagged']


def test_disabling_reviewer_holds_does_not_authorize_changed_application_content(search):
    workflow = prepared(search, approve=False)
    write_json(workflow.root / 'settings.json', {**read_json(workflow.root / 'settings.json'),
                                               'review_policy': {'reviewer_flags': False}})
    request_id = issue(workflow, 'apply')
    request = CurrentRequests(workflow.root).read(request_id)
    request['applications']['job-one']['approved_content']['rows'][0]['value'] = 'unapproved-proposal@example.org'
    write_json(workflow.root / '.private/current-requests' / (request_id + '.json'), request)
    result = execute(search, request_id)
    assert result['state'] == 'held' and not workflow.browser.clicks


def test_http_today_request_executes_through_public_cli_and_real_queue(system, api, monkeypatch, capsys):
    import career
    import serve
    import workflow as module
    import integrations
    external=company_cli(system.root,monkeypatch)
    def dependency(argv,**kwargs):
        result=external(argv,text=True,capture_output=True)
        assert result.returncode==0
        return result.stdout
    monkeypatch.setattr(integrations,'run',dependency)
    accepted = []
    def delivery(event, payload, *, current_request_id):
        assert event == 'apply-request' and payload['ids'] == ['job-one']
        accepted.append(current_request_id)
        return dict(ok=True, state='queued')
    monkeypatch.setattr(serve.Handler, 'action_dispatcher', staticmethod(delivery))
    status, request = api('POST', '/today/apply', dict(ids=['job-one'], by='web'))
    assert status == 202 and request['request_id'] == accepted[0]
    browsers = []
    def browser(*args, **kwargs):
        instance = Browser(); browsers.append(instance); return instance
    monkeypatch.setattr(module, 'OpenCLIBrowser', browser)
    monkeypatch.setattr(module, 'Agents', lambda *args, **kwargs: Agents())
    fixture_destination = module.Text.destination
    class FixtureText(Text):
        def __init__(self, *args, **kwargs): super().__init__()
        destination = staticmethod(fixture_destination)
    monkeypatch.setattr(module, 'Text', FixtureText)
    argv = ['--home', str(system.root), 'work-request', request['request_id']]
    assert career.main(argv) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['request_id'] == request['request_id'] and result['state'] == 'completed'
    assert result['applications'][0]['state'] == 'filled'
    assert any(getattr(instance, 'posting_id', None) == 'job-one' and instance.opened for instance in browsers)
    assert all(not instance.clicks for instance in browsers)
    assert api('GET', '/postings/job-one')[1]['status'] == 'ready'
    assert career.main(argv) == 0 and json.loads(capsys.readouterr().out) == result
    assert sum(len(instance.opened) for instance in browsers) == 1
