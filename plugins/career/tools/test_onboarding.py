"""Exercise the public interview in disposable homes without models or services."""
if __package__:
    from . import environment
else:
    import environment

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

import onboarding as flow
from runtime import CODE, Refused


def roles(*, alias=False):
    return {name: {'app': 'codex' if index % 2 else 'claude', 'model': 'fixture-model',
                   'effort' if alias else 'reasoning_effort': 'fixture-effort',
                   'count': 0 if name == 'reviewer' else 1, 'confirmed': True}
            for index, name in enumerate(flow.ROLE_NAMES)}


def values(step, *, all_upfront=False):
    return {
        'intake_resume': {'resume': 'resume/original.pdf', 'update_resume': True,
                          'convert_latex': False, 'all_upfront': all_upfront},
        'intake_roles': {'roles': ['Engineering']},
        'intake_companies': {'companies': []},
        'cv_curation': {'strategy': 'per-application', 'instructions': 'Preserve sourced claims.'},
        'profile': {'facts': {'location': {'country': 'Kenya'}, 'work_permission': None}},
        'voice_claims': {'instructions': 'Use my own phrasing.'},
        'targets': {'targets': {'locations': ['Nairobi']}},
        'tour_offer': {'choice': 'try'},
        'tour_job': {'job': 'Find one from my targets', 'roles': roles(alias=True)},
        'tour_result': {'outcome': 'submitted', 'application_id': 'fixture-application'},
        'continue_setup': {'continue': True},
        'sources': {'sources': ['Forwarded links']},
        'volume': {'daily_target': 5},
        'review_policy': {'learning_window': 3, 'workers': 7, 'same_site_workers': 2,
                          'review': {'enabled': False}, 'roles': roles()},
        'notifications': {'preferences': {'enabled': False}},
        'daily_run': {'schedule': {'enabled': True, 'frequency': 'daily', 'time': '09:00', 'timezone': 'Africa/Nairobi'}},
        'mail': {'preferences': {'enabled': False}},
        'phone': {'choice': 'later'},
    }[step]


def advance(home, until, **options):
    result = flow.plan(home)
    while result['next_step'] != until:
        assert result['next_step'] is not None
        result = flow.answer(home, result['next_step'], values(result['next_step'], **options),
                             expected_revision=result['revision'])
    return result


def test_resume_tour_full_flow_and_separate_config(tmp_path):
    assert flow.plan(tmp_path)['review_mode'] == 'two_tap'
    assert flow.plan(tmp_path)['learning_window'] == 10
    assert not list(tmp_path.iterdir())  # planning creates nothing
    (tmp_path / 'settings.json').write_text('{"keep":"my settings"}')
    plan = advance(tmp_path, 'tour_offer')
    assert list(plan['saved_answers']) == [
        'intake_resume', 'intake_roles', 'intake_companies',
        'cv_curation', 'profile', 'voice_claims', 'targets']
    plan = flow.answer(tmp_path, 'tour_offer', {'choice': 'try'})
    assert plan['tour']['client'] == 'web' and plan['next_step'] == 'tour_job'
    plan = flow.answer(tmp_path, 'tour_job', values('tour_job'))
    assert plan['next_step'] == 'tour_result'
    assert all('reasoning_effort' in role and 'effort' not in role for role in plan['role_choices'].values())
    plan = flow.answer(tmp_path, 'tour_result', values('tour_result'))
    assert plan['next_step'] == 'continue_setup'
    plan = flow.answer(tmp_path, 'continue_setup', {'continue': False})
    assert flow.plan(tmp_path) == plan and plan['status'] == 'paused'
    plan = flow.answer(tmp_path, 'continue_setup', {'continue': True})
    assert plan['next_step'] == 'sources'
    plan = advance(tmp_path, None)
    assert plan['status'] == 'complete' and plan['learning_window'] == 3
    assert plan['role_choices']['reviewer']['count'] == 0
    assert plan['submission_authority'] is False
    assert json.loads((tmp_path / 'settings.json').read_text()) == {'keep': 'my settings'}
    assert not (tmp_path / 'data').exists()


def test_all_upfront_retains_eleven_steps_in_order(tmp_path):
    result = advance(tmp_path, 'tour_offer', all_upfront=True)
    saved = list(result['saved_answers'])
    assert saved[3:] == [step for step, _ in flow.STEPS]
    result = flow.answer(tmp_path, 'tour_offer', {'choice': 'skip'})
    assert result['status'] == 'complete'
    assert 'continue_setup' not in result['saved_answers']


@pytest.mark.parametrize('choice', ['later', 'skip'])
def test_declining_tour_still_offers_remaining_setup(tmp_path, choice):
    advance(tmp_path, 'tour_offer')
    result = flow.answer(tmp_path, 'tour_offer', {'choice': choice})
    assert result['next_step'] == 'continue_setup'


def test_stale_parallel_answers_do_not_replace_resume_choice(tmp_path):
    def attempt(name):
        answer = values('intake_resume') | {'resume': name}
        try:
            return flow.answer(tmp_path, 'intake_resume', answer, expected_revision=0)
        except Refused as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(attempt, ['first.pdf', 'second.pdf']))
    assert sum(isinstance(result, dict) for result in outcomes) == 1
    assert 'ONBOARDING_STALE' in outcomes
    result = flow.plan(tmp_path)
    assert result['revision'] == 1 and result['next_step'] == 'intake_roles'


@pytest.mark.parametrize('mutate', [
    lambda v: v.pop('convert_latex'), lambda v: v.update(update_resume='yes'),
    lambda v: v.update(extra=True), lambda v: v.update(resume=' '),
])
def test_invalid_answers_never_advance(tmp_path, mutate):
    answer = values('intake_resume')
    mutate(answer)
    with pytest.raises(Refused, match='answer|Answer|Invalid'):
        flow.answer(tmp_path, 'intake_resume', answer)
    assert flow.plan(tmp_path)['revision'] == 0
    with pytest.raises(Refused) as caught:
        flow.answer(tmp_path, 'sources', values('sources'))
    assert caught.value.code == 'ONBOARDING_ORDER'


@pytest.mark.parametrize('mutate', [
    lambda v: v['roles'].pop('curator'),
    lambda v: v['roles']['worker'].update(confirmed=False),
    lambda v: v['roles']['drafter'].update(model=''),
    lambda v: v['roles']['coordinator'].update(effort=''),
    lambda v: v['roles']['reviewer'].update(count=True),
    lambda v: v['roles']['worker'].update(reasoning_effort='conflict'),
])
def test_each_role_requires_explicit_confirmed_model_and_effort(tmp_path, mutate):
    advance(tmp_path, 'tour_job')
    answer = values('tour_job')
    mutate(answer)
    with pytest.raises(Refused) as caught:
        flow.answer(tmp_path, 'tour_job', answer)
    assert caught.value.code == 'ONBOARDING_ROLES'
    assert flow.plan(tmp_path)['next_step'] == 'tour_job'


def test_learning_uses_unique_consecutive_fills_and_never_switches_automatically(tmp_path):
    # The default is 10 actual learned applications, irrespective of elapsed time.
    for index in range(10):
        result = flow.record_learning(tmp_path, str(index), needed_new_answers=False, reviewer_flagged=False)
    assert result['offer_one_tap'] and result['review_mode'] == 'two_tap'
    result = flow.record_learning(tmp_path, '9', needed_new_answers=False, reviewer_flagged=True)
    assert not result['offer_one_tap'] and result['clean_applications'] == 0
    result = flow.record_learning(tmp_path, '9', needed_new_answers=False, reviewer_flagged=False)
    assert result['clean_applications'] == 0  # A corrected flag still taught the agent something.
    flow.record_learning(tmp_path, 'new-question', needed_new_answers=True, reviewer_flagged=False)
    result = flow.record_learning(tmp_path, 'new-question', needed_new_answers=False, reviewer_flagged=False)
    assert result['clean_applications'] == 0  # Re-filling after an answer cannot erase it.
    for index in range(9):
        result = flow.record_learning(tmp_path, 'next-' + str(index), needed_new_answers=False, reviewer_flagged=False)
    assert not result['offer_one_tap']
    result = flow.record_learning(tmp_path, 'next-9', needed_new_answers=False, reviewer_flagged=False)
    assert result['offer_one_tap']
    assert not (tmp_path / 'data').exists()


def test_configurable_learning_and_explicit_early_switch(tmp_path):
    advance(tmp_path, 'notifications', all_upfront=True)
    for index in range(3):
        result = flow.record_learning(tmp_path, str(index), needed_new_answers=False, reviewer_flagged=False)
    assert result['offer_one_tap'] and result['learning_window'] == 3
    other = tmp_path / 'early'
    for request in (False, 'yes', None):
        with pytest.raises(Refused):
            flow.set_review_mode(other, 'one_tap', requested_by_user=request)
    result = flow.set_review_mode(other, 'one_tap', requested_by_user=True)
    assert result['review_mode'] == 'one_tap' and not result['submission_authority']
    assert not result['offer_one_tap']
    assert flow.set_review_mode(other, 'two_tap', requested_by_user=True)['review_mode'] == 'two_tap'


def test_learning_window_can_change_after_setup_preserving_observations(tmp_path):
    advance(tmp_path, None, all_upfront=True)
    for index in range(2):
        flow.record_learning(tmp_path, str(index), needed_new_answers=False, reviewer_flagged=False)
    result = flow.set_learning_window(tmp_path, 2, requested_by_user=True)
    assert result['offer_one_tap'] and result['clean_applications'] == 2
    result = flow.set_learning_window(tmp_path, 5, requested_by_user=True)
    assert not result['offer_one_tap'] and result['clean_applications'] == 2
    for value in (True, 0, -1, '10'):
        with pytest.raises(Refused):
            flow.set_learning_window(tmp_path, value, requested_by_user=True)
    with pytest.raises(Refused):
        flow.set_learning_window(tmp_path, 3, requested_by_user=False)
    with pytest.raises(Refused) as caught:
        flow.set_learning_window(tmp_path, 3, requested_by_user=True, expected_revision=0)
    assert caught.value.code == 'ONBOARDING_STALE'


@pytest.mark.parametrize('content', ['{', 'null', '[]', '{"version":99}', '{"version":1}'])
def test_invalid_state_refuses_instead_of_resetting(tmp_path, content):
    private = tmp_path / '.private'
    private.mkdir()
    (private / 'onboarding.json').write_text(content)
    with pytest.raises(Refused) as caught:
        flow.plan(tmp_path)
    assert caught.value.code == 'ONBOARDING_STATE'
    assert (private / 'onboarding.json').read_text() == content


def test_private_state_cannot_escape_home(tmp_path):
    root = tmp_path / 'workspace'
    root.mkdir()
    outside = tmp_path / 'elsewhere'
    outside.mkdir()
    (root / '.private').symlink_to(outside, target_is_directory=True)
    with pytest.raises(Refused) as caught:
        flow.answer(root, 'intake_resume', values('intake_resume'))
    assert caught.value.code == 'ONBOARDING_PATH'
    assert not list(outside.iterdir())


def test_cli_uses_same_persistent_entrance(tmp_path):
    answers = tmp_path / 'answers.json'
    answers.write_text(json.dumps(values('intake_resume')))
    command = [sys.executable, str(CODE / 'tools/onboarding.py'), '--home', str(tmp_path / 'career')]
    result = subprocess.run(command + ['answer', 'intake_resume', '--answers-file', str(answers), '--revision', '0'],
                            text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    saved = json.loads(result.stdout)
    result = subprocess.run(command + ['plan'], text=True, capture_output=True)
    assert result.returncode == 0 and json.loads(result.stdout) == saved
    result = subprocess.run(command + ['answer', 'intake_resume', '--answers-file', str(answers), '--revision', '0'],
                            text=True, capture_output=True)
    assert result.returncode == 1 and json.loads(result.stdout)['code'] == 'ONBOARDING_STALE'
