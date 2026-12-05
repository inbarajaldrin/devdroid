"""Reviewer choices use production role selection and disposable workflow fixtures."""
if __package__:
    from . import environment
else:
    import environment

import json
import pytest

import integrations
from roles import RoleCatalog
from runtime import Refused, read_json, write_json
from test_workflow import system
from workflow import digest


def configure(system, *, role=None, policy=None):
    settings = read_json(system.root / 'settings.json')
    if role is not None:
        settings.setdefault('roles', {})['reviewer'] = role
    if policy is not None:
        settings['review_policy'] = policy
    write_json(system.root / 'settings.json', settings)


def fill(system):
    system.dispatch('pick', 'job-one', decision='approved')
    return system.dispatch('fill', 'job-one')


def reviewer_calls(system):
    return [context for role, context in system.agents.tasks if role == 'reviewer']


@pytest.mark.parametrize('role', [{'enabled': False}, {'count': 0}])
def test_disabled_reviewer_has_no_pass_or_fabricated_timestamp_or_missing_review_gate(system, role):
    configure(system, role=role, policy={'box_approval': False})
    assert not RoleCatalog(system.root).get('reviewer')['enabled']
    review = fill(system)
    assert reviewer_calls(system) == [] and review['agent_reviewed_at'] is None
    assert review['reviewer']['state'] == 'disabled' and review['reviewer']['passes'] == []
    assert review['fill_digest'] == digest(system.fill('job-one'))
    assert system.gate('job-one') == []
    # A reviewer artifact is not an immutable prerequisite when the role is off.
    (system.adir('job-one') / 'review.json').unlink()
    assert system.gate('job-one') == []
    assert not system.browser.clicks


@pytest.mark.parametrize('count,merged', [(1, False), (3, False), (2, True)])
def test_real_role_command_honors_model_effort_count_and_merged_target(system, monkeypatch, count, merged):
    chosen = dict(app='codex', model='fixture-critic', reasoning_effort='low', count=count)
    configure(system, role={'merged_into': 'critic'} if merged else chosen)
    if merged:
        RoleCatalog(system.root).save('critic', chosen, 'Fixture critic prompt')
    settings = read_json(system.root / 'settings.json')
    settings['agent_commands'] = {'codex': {'argv': ['fixture-agent', '{role}', '{model}', '{reasoning_effort}']}}
    write_json(system.root / 'settings.json', settings)
    fallback = system.agents.task
    def task(role, context):
        if role == 'reviewer':
            return integrations.Agents(settings, root=system.root).task(role, context)
        return fallback(role, context)
    monkeypatch.setattr(system.agents, 'task', task)
    commands = []
    def runner(argv, **kwargs):
        commands.append(argv)
        assert argv == ['fixture-agent', 'reviewer', 'fixture-critic', 'low']
        context = json.loads(kwargs['input'].rsplit('\n', 1)[-1])
        assert context['filled_form']['rows'] and context['filled_form']['steps'][0]['screenshot']
        return json.dumps({'flags': {'Why this role?': [{'severity': 'warn', 'text': f'Check pass {len(commands)}'}]},
                           'notes': [{'label': 'Evidence', 'text': 'Fixture evidence inspected'}]})
    monkeypatch.setattr(integrations, 'run', runner)
    review = fill(system)
    assert len(commands) == count and review['agent_reviewed_at']
    actor = review['reviewer']
    assert actor['role'] == ('critic' if merged else 'reviewer')
    assert actor['model'] == 'fixture-critic' and actor['reasoning_effort'] == 'low'
    assert actor['count'] == len(actor['passes']) == count
    assert [p['number'] for p in actor['passes']] == list(range(1, count + 1))
    box = next(b for b in review['boxes'] if b['name'] == 'Why this role?')
    assert len(box['flags']) == count and box['state'] == 'pending'
    assert any('reviewer warning' in reason for reason in system.gate('job-one'))
    assert not system.browser.clicks


def test_one_review_is_reused_when_drafted_text_is_unchanged(system):
    first = fill(system)
    second = system.dispatch('fill', 'job-one')
    assert len(reviewer_calls(system)) == 1
    assert first['reviewer']['passes'] == second['reviewer']['passes']
    assert second['reviewer']['state'] == 'reused'


@pytest.mark.parametrize('rereview,expected', [(True, 2), (False, 1)])
def test_changed_drafted_text_repeats_review_only_when_selected(system, rereview, expected):
    configure(system, policy={'rereview_drafted_text': rereview})
    fill(system)
    system.dispatch('box', 'job-one', name='Why this role?', decision='edit', value='A revised application answer from the person.', by='web')
    system.dispatch('fill', 'job-one')
    assert len(reviewer_calls(system)) == expected
    assert not system.browser.clicks


def test_user_can_review_every_refill(system):
    configure(system, policy={'rereview_on_refill': True})
    fill(system)
    system.dispatch('fill', 'job-one')
    assert len(reviewer_calls(system)) == 2


@pytest.mark.parametrize('flags_hold', [True, False])
def test_reviewer_flags_are_visible_and_hold_only_when_selected(system, flags_hold):
    configure(system, policy={'reviewer_flags': flags_hold, 'box_approval': False})
    system.agents.flags = {'Why this role?': [{'severity': 'block', 'text': 'Fixture concern'}]}
    review = fill(system)
    assert next(b for b in review['boxes'] if b['name'] == 'Why this role?')['flags']
    assert any('blocked box' in reason for reason in system.gate('job-one')) is flags_hold
    assert not system.browser.clicks


def test_box_approval_is_configurable_but_pending_edits_still_require_readback(system):
    configure(system, policy={'box_approval': False})
    review = fill(system)
    assert all(box['state'] == 'approved' for box in review['boxes'])
    assert system.gate('job-one') == []
    system.dispatch('box', 'job-one', name='Why this role?', decision='edit', value='A changed answer.', by='web')
    assert any('review or apply edit' in reason for reason in system.gate('job-one'))


@pytest.mark.parametrize('require', [True, False])
def test_missing_agent_review_is_a_configurable_gate_for_enabled_role(system, require):
    configure(system, policy={'require_reviewer': require, 'box_approval': False})
    fill(system)
    review = system.review('job-one'); review['agent_reviewed_at'] = None
    write_json(system.adir('job-one') / 'review.json', review)
    assert any('agent reviewer' in reason for reason in system.gate('job-one')) is require


@pytest.mark.parametrize('grounding', [True, False])
def test_optional_draft_grounding_note_hold_is_configurable(system, monkeypatch, grounding):
    configure(system, policy={'grounding': grounding})
    system.browser.fields[2]['required'] = False
    original = system.agents.task
    def task(role, context):
        if role == 'drafter':
            return {'value': 'An unsupported draft claim.', 'evidence': []}
        return original(role, context)
    monkeypatch.setattr(system.agents, 'task', task)
    review = fill(system)
    box = next(b for b in review['boxes'] if b['name'] == 'Why this role?')
    assert bool(box.get('draft_note')) is grounding
    assert (box['state'] == 'pending') is grounding
    if not grounding: assert box['value']=='An unsupported draft claim.'
    assert not system.browser.clicks


@pytest.mark.parametrize('policy', [None, [], {'reviewer_flags': 'false'}, {'rereview_on_refill': 0}])
def test_malformed_review_choices_refuse_without_approving_or_submitting(system, policy):
    settings = read_json(system.root / 'settings.json'); settings['review_policy'] = policy
    write_json(system.root / 'settings.json', settings)
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused) as error:
        system.dispatch('fill', 'job-one')
    assert error.value.code == 'REVIEW_POLICY'
    assert not system.record('job-one')['ruling'].get('submit_digest') and not system.browser.clicks


def test_disabling_reviewer_clears_existing_reviewer_only_gate_without_refill(system):
    system.browser.fields[2]['required'] = False
    settings = read_json(system.root / 'settings.json'); settings['review_min_words'] = 1000
    write_json(system.root / 'settings.json', settings)
    system.agents.flags = {'Email': [{'severity': 'warn', 'text': 'Review this address'}]}
    fill(system)
    assert any('reviewer warning' in reason for reason in system.gate('job-one'))
    configure(system, role={'enabled': False}, policy={'box_approval': False})
    assert system.gate('job-one') == []


def test_config_change_can_remove_old_reviewer_flag_hold_without_refill(system):
    configure(system, policy={'reviewer_flags': True})
    system.agents.flags = {'Email': [{'severity': 'warn', 'text': 'Fixture concern'}]}
    review = fill(system)
    # Confirm the independent long answer recommendation, leaving the short flagged box pending.
    system.dispatch('box', 'job-one', name='Why this role?', decision='approve', by='web')
    configure(system, policy={'reviewer_flags': False})
    assert system.gate('job-one') == []
    assert any(box['flags'] for box in system.review('job-one')['boxes'])


def test_config_change_removes_old_grounding_hold_without_refill(system, monkeypatch):
    system.browser.fields[2]['required'] = False
    original = system.agents.task
    def task(role, context):
        return {'value': 'An unsupported draft claim.', 'evidence': []} if role == 'drafter' else original(role, context)
    monkeypatch.setattr(system.agents, 'task', task)
    fill(system)
    assert any('review or apply edit' in reason for reason in system.gate('job-one'))
    configure(system, policy={'grounding': False})
    assert system.gate('job-one') == []


def test_new_flags_on_rereviewed_draft_are_not_cleared_as_stale(system):
    fill(system)
    system.dispatch('box', 'job-one', name='Why this role?', decision='edit', value='A revised application answer from the person.', by='web')
    system.agents.flags = {'Why this role?': [{'severity': 'block', 'text': 'A new reviewer finding'}]}
    review = system.dispatch('fill', 'job-one')
    box = next(b for b in review['boxes'] if b['name'] == 'Why this role?')
    assert len(reviewer_calls(system)) == 2
    assert any(flag['text'] == 'A new reviewer finding' for flag in box['flags'])
    assert any('blocked box' in reason for reason in system.gate('job-one'))


def test_role_count_change_is_applied_on_next_refill(system):
    fill(system)
    configure(system, role={'count': 2})
    review = system.dispatch('fill', 'job-one')
    assert len(reviewer_calls(system)) == 3
    assert review['reviewer']['count'] == len(review['reviewer']['passes']) == 2


def test_role_changes_during_passes_are_a_typed_refusal_not_a_completed_receipt(system, monkeypatch):
    original = system.agents.task
    def task(role, context):
        output = original(role, context)
        if role == 'reviewer':
            configure(system, role={'enabled': False})
        return output
    monkeypatch.setattr(system.agents, 'task', task)
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused) as error:
        system.dispatch('fill', 'job-one')
    assert error.value.code == 'REVIEW_OUTPUT'
    assert not system.review('job-one').get('agent_reviewed_at')
    assert not system.browser.clicks
