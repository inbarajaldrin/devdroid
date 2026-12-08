"""Requested proposals use the core value engine, actual tap and actual queue with fake external IO."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from current_requests import CurrentRequests
from proposals import PlanningBrowser, propose
from runtime import Refused, read_json, write_json
from test_workflow import Agents, Browser, Text, seed, system
from workflow import Workflow, digest
import tap_actions
import work_requests
from testing.company_cli import company_cli


def observed(system):
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    seed(system, 'fresh')
    return system.fill('job-one')


def options(system, **updates):
    settings = read_json(system.root / 'settings.json'); settings.update(updates)
    write_json(system.root / 'settings.json', settings)


def test_produces_concrete_plan_from_observed_schema_without_live_actions_or_fake_verification(system):
    template = observed(system)
    before = deepcopy(vars(system.browser))
    result = propose(system, 'fresh')
    assert result['state'] == 'proposed', (result.get('code'), result.get('reason'))
    assert result['source_template']['id'] == 'job-one' and not result['live_verified']
    assert result['source_template']['fill_digest'] == digest(template)
    assert result['material_digest'] == system.material_digest(system.record('fresh'))
    assert all(row['verified'] is False and row['status'] == 'planned' for row in result['rows'])
    assert result['approved_content']['complete'] is True
    assert result['approved_content']['rows'][0]['value'] == 'person@example.org'
    assert vars(system.browser) == before
    assert system.record('fresh')['status'] == 'new'
    assert not system.fill('fresh') and system.review('fresh') == {'boxes': []}
    assert not system.active_state('fresh')
    assert read_json(system.adir('fresh') / 'plan.json') == result
    upload = result['uploads'][0]
    raw = (system.root / 'data' / upload['file']).read_bytes()
    assert raw == (system.root / 'resume.pdf').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == upload['sha256']


@pytest.mark.parametrize('wizard', [False, True])
def test_actual_today_tap_queue_workflow_and_ledger_consume_production_proposal(system, wizard, monkeypatch):
    from test_steps import Steps
    if wizard:
        system.browser = Steps()
    observed(system)
    options(system, review_mode='one_tap', one_tap_drafts='reviewer')
    proposal = propose(system, 'fresh')
    assert proposal['state'] == 'proposed', proposal
    shown = tap_actions.preview(system, ['fresh'])
    assert shown['items'][0]['approved_content'] == proposal['approved_content']
    delivered = []
    def dispatch(event, payload, *, current_request_id):
        delivered.append(current_request_id)
        return {'ok': True, 'state': 'queued'}
    action = tap_actions.today(system, ['fresh'], seen=shown['seen'], dispatcher=dispatch)
    assert action['mode'] == 'one_tap' and CurrentRequests(system.root).read(action['request_id'])['intent'] == 'apply'
    actual = Workflow(system.root, posting_id='fresh', browser=Steps() if wizard else Browser(), agents=Agents(), text=Text())
    factory=lambda application:actual
    result = work_requests.execute(system.root, action['request_id'], workflow_factory=factory,
        agent_runner=company_cli(system.root,monkeypatch,workflow_factory=factory))
    assert result['state'] == 'completed', result
    assert actual.browser.clicks == ['Submit application']
    assert actual.record('fresh')['status'] == 'applied'
    assert actual.approval_content(actual.fill('fresh')) == proposal['approved_content']
    assert CurrentRequests(system.root).read(action['request_id'])['applications']['fresh']['state'] == 'completed'
    assert delivered == [action['request_id']]


@pytest.mark.parametrize('change', ['field', 'terms', 'material'])
def test_new_question_terms_or_material_after_tap_hold_without_a_click(system, change, monkeypatch):
    observed(system); options(system, review_mode='one_tap', one_tap_drafts='reviewer')
    proposal = propose(system, 'fresh'); assert proposal['state'] == 'proposed', proposal
    shown = tap_actions.preview(system, ['fresh'])
    action = tap_actions.today(system, ['fresh'], seen=shown['seen'], dispatcher=lambda *a, **k: {'ok': True, 'state': 'queued'})
    browser = Browser()
    if change == 'field':
        browser.fields.append({'name': 'New question without a saved answer', 'type': 'text', 'required': True, 'value': ''})
    elif change == 'terms':
        original = browser.read
        def read():
            return {**original(), 'submission_terms': 'Different actual application terms'}
        browser.read = read
    else:
        (system.root / 'resume.txt').write_text('Changed current fixture resume material.')
    actual = Workflow(system.root, posting_id='fresh', browser=browser, agents=Agents(), text=Text())
    factory=lambda application:actual
    result = work_requests.execute(system.root, action['request_id'], workflow_factory=factory,
        agent_runner=company_cli(system.root,monkeypatch,workflow_factory=factory))
    assert result['state'] == 'held', result
    assert not browser.clicks and not actual.record('fresh').get('submission')
    assert CurrentRequests(system.root).read(action['request_id'])['applications']['fresh']['state'] == 'held'


def test_missing_template_is_explicit_needs_preview_and_today_falls_back(system):
    options(system, review_mode='one_tap', one_tap_drafts='reviewer')
    result = propose(system, 'job-one')
    assert result['state'] == 'needs_preview' and result['code'] == 'PROPOSAL_TEMPLATE'
    assert result['approved_content'] is None and not system.browser.opened
    shown = tap_actions.preview(system, ['job-one'])
    assert shown['items'][0]['approved_content'] is None
    assert not (system.root / '.private/current-requests').exists()


def test_unknown_fact_returns_q8_questions_without_any_question_delivery(system):
    observed(system)
    profile = yaml.safe_load((system.root / 'profile.yml').read_text())
    profile['standard_answers'].pop('Start date')
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    messages = deepcopy(system.text.messages)
    result = propose(system, 'fresh')
    assert result['state'] == 'needs_preview' and result['code'] == 'MISSING_FACT', result
    assert result['approved_content'] is None
    assert any(q['name'] == 'Start date' for q in result['questions'])
    assert system.text.messages == messages
    assert not list((system.root / 'data/questions').glob('*.json'))


def test_planning_browser_refuses_visits_and_submission():
    browser = PlanningBrowser({'fields': []})
    assert browser.read()['identity_verified'] is False
    with pytest.raises(Refused): browser.open('https://fixture.example.org')
    with pytest.raises(Refused): browser.submit('Submit application')


@pytest.mark.parametrize('change', ['company', 'adapter', 'site', 'layer'])
def test_automatic_template_selection_requires_same_observed_company_adapter_and_site(system, change):
    observed(system)
    rec = system.record('fresh')
    if change == 'adapter':
        from site_adapters import OPENCLI_VERSION
        directory = Path.home() / '.opencli/clis/different'
        directory.mkdir(parents=True)
        write_json(directory / 'career.json', dict(version=1, opencli=OPENCLI_VERSION, site='different',
            platform=dict(version=1, commands={}), companies={}, applications={}))
    rec[{'company': 'company', 'adapter': 'adapter', 'site': 'site', 'layer': 'adapter_company'}[change]] = 'different'
    system.save(rec)
    implicit = propose(system, 'fresh')
    assert implicit['state'] == 'needs_preview' and implicit['code'] == 'PROPOSAL_TEMPLATE'
    explicit = propose(system, 'fresh', template_id='job-one')
    assert explicit['state'] == 'proposed' and explicit['source_template']['explicit'] is True, (explicit.get('code'), explicit.get('reason'))
    assert not explicit['live_verified']


@pytest.mark.parametrize('change', ['incomplete', 'unverified', 'missing', 'terms', 'steps', 'proof', 'disabled'])
def test_incomplete_or_unverified_templates_are_never_promoted_to_proposals(system, change):
    observed(system)
    fill = system.fill('job-one')
    if change == 'incomplete': fill['complete'] = False
    elif change == 'unverified': fill['rows'][0]['verified'] = False
    elif change == 'missing': fill['rows'][0]['missing'] = True
    elif change == 'terms': fill.pop('submission_terms')
    elif change == 'steps': fill['steps'] = []
    elif change == 'proof': fill['proof_site'] = 'not-the-observed-site'
    else: fill['submit_control']['enabled'] = False
    write_json(system.adir('job-one') / 'form_fill.json', fill)
    result = propose(system, 'fresh', template_id='job-one')
    assert result['state'] == 'needs_preview' and result['approved_content'] is None, result


def test_current_profile_and_saved_personal_answers_replace_template_values(system):
    observed(system)
    profile = yaml.safe_load((system.root / 'profile.yml').read_text())
    profile['contact']['email'] = 'current-person@example.invalid'
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    row = next(row for row in system.fill('job-one')['rows'] if row['name'] == 'Start date')
    system.remember_answer('fresh', 'Start date', '2030-03-04', 'web', row, personal=True)
    result = propose(system, 'fresh')
    assert result['state'] == 'proposed', (result.get('code'), result.get('reason'))
    values = {row['name']: row['value'] for row in result['approved_content']['rows']}
    assert values['Email'] == 'current-person@example.invalid' and values['Start date'] == '2030-03-04'
    assert system.fill('job-one')['rows'][0]['value'] == 'person@example.org'


def test_production_drafter_and_classifier_receive_current_facts_role_and_earlier_wording(system, monkeypatch):
    import integrations
    from test_workflow import MATERIAL
    observed(system)
    system.dispatch('box', 'job-one', name='Why this role?', decision='approve', by='web')
    profile = yaml.safe_load((system.root / 'profile.yml').read_text())
    profile['contact']['email'] = 'current-person@example.invalid'
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    labels = read_json(system.answer_path('labels.json')); labels.pop('Email')
    write_json(system.answer_path('labels.json', write=True), labels)
    options(system, roles={'drafter': {'app': 'codex', 'model': 'fixture-proposal-model', 'reasoning_effort': 'high'},
                          'worker': {'app': 'codex', 'model': 'fixture-classifier-model', 'reasoning_effort': 'medium', 'count': 1}},
            agent_commands={'codex': {'argv': ['fixture-agent', '{role}', '{model}', '{reasoning_effort}']}})
    prompts = system.root / 'prompts'; prompts.mkdir(exist_ok=True)
    (prompts / 'classifier.md').write_text('Fixture classifier prompt')
    classifier = system.agents
    system.agents = integrations.Agents(read_json(system.root / 'settings.json'), root=system.root)
    calls = []
    def runner(argv, **kwargs):
        context = json.loads(kwargs['input'].rsplit('\n', 1)[-1]); role = argv[1]; calls.append(role)
        assert argv[2:] == (['fixture-classifier-model', 'medium'] if role == 'classifier' else ['fixture-proposal-model', 'high'])
        assert context['profile']['contact']['email'] == 'current-person@example.invalid'
        assert context['posting']['id'] == 'fresh' and context['earlier_answers'][0]['status'] == 'approved'
        if role == 'classifier':
            return json.dumps(classifier.task(role, context))
        assert role == 'drafter'
        return json.dumps({'value': MATERIAL.strip(), 'evidence': [MATERIAL.strip()]})
    monkeypatch.setattr(integrations, 'run', runner)
    before = len(system.browser.writes)
    result = propose(system, 'fresh')
    assert result['state'] == 'proposed', (result.get('code'), result.get('reason'))
    assert calls == ['classifier', 'drafter']
    assert len(system.browser.writes) == before
    assert read_json(system.answer_path('labels.json'))['Email']['profile_key'] == 'contact.email'


def test_unknown_drafter_model_is_needs_preview_without_a_provider_fallback(system):
    import integrations
    observed(system)
    system.agents = integrations.Agents(read_json(system.root / 'settings.json'), root=system.root)
    result = propose(system, 'fresh')
    assert result['state'] == 'needs_preview' and result['code'] == 'ROLE_INCOMPLETE'
    assert result['approved_content'] is None


def test_profile_changes_during_planning_invalidate_content(system, monkeypatch):
    observed(system)
    original = system.agents.task
    def task(role, context):
        result = original(role, context)
        if role == 'drafter':
            profile = yaml.safe_load((system.root / 'profile.yml').read_text())
            profile['contact']['email'] = 'changed-during-plan@example.invalid'
            (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
        return result
    monkeypatch.setattr(system.agents, 'task', task)
    result = propose(system, 'fresh')
    assert result['state'] == 'needs_preview' and result['approved_content'] is None
    assert result['code'] == 'MATERIAL_CHANGED'


def test_reserved_or_credential_fields_in_template_require_live_preview_without_reusing_manual_completion(system):
    observed(system)
    fill = system.fill('job-one')
    fill['rows'][0].update(name='Password', type='password', human_completed=True)
    fill['steps'][0]['rows'][0].update(name='Password', type='password', human_completed=True)
    write_json(system.adir('job-one') / 'form_fill.json', fill)
    result = propose(system, 'fresh', template_id='job-one')
    assert result['state'] == 'needs_preview' and result['code'] == 'SENSITIVE_FIELD'
    assert result['approved_content'] is None and not result['rows']


def test_upload_preview_cannot_escape_application_through_a_symlink(system, tmp_path):
    observed(system)
    outside = tmp_path / 'outside-preview'; outside.mkdir()
    destination = system.adir('fresh'); destination.mkdir(parents=True)
    (destination / 'uploads').symlink_to(outside, target_is_directory=True)
    result = propose(system, 'fresh')
    assert result['state'] == 'needs_preview' and result['code'] == 'WORKSPACE_PATH'
    assert not list(outside.iterdir()) and result['approved_content'] is None


def test_refresh_failure_invalidates_a_previous_concrete_plan(system):
    observed(system)
    assert propose(system, 'fresh')['state'] == 'proposed'
    profile = yaml.safe_load((system.root / 'profile.yml').read_text()); profile['standard_answers'].pop('Start date')
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    result = propose(system, 'fresh')
    assert result['state'] == 'needs_preview' and result['approved_content'] is None
    assert tap_actions.preview(system, ['fresh'])['items'][0]['approved_content'] is None


def test_new_known_question_answered_from_the_profile_is_sent_on_one_tap(system, monkeypatch):
    from test_workflow import field_contract
    observed(system)
    profile = yaml.safe_load((system.root / 'profile.yml').read_text())
    profile['standard_answers']['New known question'] = 'A current confirmed answer'
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    field = field_contract({'name': 'New known question', 'type': 'text', 'required': True, 'value': ''})
    system.classify(field, system.material(system.record('fresh')))
    options(system, review_mode='one_tap', one_tap_drafts='reviewer')
    proposal = propose(system, 'fresh'); assert proposal['state'] == 'proposed', proposal
    shown = tap_actions.preview(system, ['fresh'])
    action = tap_actions.today(system, ['fresh'], seen=shown['seen'], dispatcher=lambda *a, **k: {'ok': True, 'state': 'queued'})
    browser = Browser(); browser.fields.append(field)
    actual = Workflow(system.root, posting_id='fresh', browser=browser, agents=Agents(), text=Text())
    factory=lambda application:actual
    result = work_requests.execute(system.root, action['request_id'], workflow_factory=factory,
        agent_runner=company_cli(system.root,monkeypatch,workflow_factory=factory))
    # The plan is a guide; the reviewed fill, answered from the profile, is what is sent.
    assert result['state'] == 'completed', result
    assert result['applications'][0]['learning']['needed_new_answers'] is False
    assert len(browser.clicks) == 1 and actual.fill('fresh')['complete'] is True


def test_public_command_is_requested_only_and_returns_needs_preview_without_a_template(system, capsys):
    import proposals
    assert proposals.main(['--home', str(system.root), 'job-one']) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt['state'] == 'needs_preview' and receipt['code'] == 'PROPOSAL_TEMPLATE'
    assert not (system.root / '.private/current-requests').exists()


def test_multi_step_schema_and_exact_control_contract_are_proposed_without_navigation(system):
    from test_steps import Steps
    system.browser = Steps()
    observed(system)
    result = propose(system, 'fresh')
    assert result['state'] == 'proposed', (result.get('code'), result.get('reason'))
    content = result['approved_content']
    assert [step['id'] for step in content['steps']] == ['contact', 'replies', 'review']
    assert content['steps'][0]['next_control'] == system.fill('job-one')['steps'][0]['next_control']
    assert content['steps'][-1]['submit_control'] == system.fill('job-one')['submit_control']
    assert [row['name'] for row in content['rows']] == [row['name'] for row in system.fill('job-one')['rows']]
    assert all('/fresh/' in step['url'] for step in content['steps'])
    assert not system.active_state('fresh')
