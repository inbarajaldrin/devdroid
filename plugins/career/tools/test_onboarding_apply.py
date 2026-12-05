"""Interview choices reach real role/settings/scheduler readers only on explicit apply."""
import environment
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest
import yaml

import onboarding
import onboarding_apply as apply
from daily_run import configuration
from roles import RoleCatalog
from runtime import CODE, Refused, read_json, write_json
from schedule import due, tick
from test_onboarding import values
from test_existing_workspace import harness


def snapshot(root):
    return {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()}


def interview(root, *, until=None, upfront=True, pdf=False):
    root.mkdir(exist_ok=True)
    source = root.parent / ('input.pdf' if pdf else 'input.txt')
    source.write_bytes(b'%PDF fixture\x00\xff' if pdf else b'Confirmed CV material\n')
    view = onboarding.plan(root)
    while view['next_step'] != until:
        step = view['next_step']
        assert step is not None
        answer = values(step, all_upfront=upfront)
        if step == 'intake_resume':
            answer['resume'] = str(source)
        elif step == 'review_policy':
            answer['roles']['worker']['count'] = answer['workers']
        elif step == 'tour_offer':
            answer['choice'] = 'skip'
        elif step == 'daily_run':
            answer['schedule']['stages'] = {'gather':True, 'intake':True, 'filter':True, 'curate':True, 'remind':True}
        elif step == 'profile':
            answer['facts']['standard_answers'] = {'Start date':'2027-01-01'}
        view = onboarding.answer(root, step, answer, expected_revision=view['revision'])
    return view


def test_interview_preview_then_explicit_apply_reaches_actual_catalog_and_scheduler(tmp_path):
    root = tmp_path / 'career'
    root.mkdir()
    write_json(root / 'settings.json', {'custom':{'keep':True}, 'daily_run':{'retry_seconds':123},
                    'roles':{'fact-checker':{'enabled':False}}, 'mail':{'query':'label:careers', 'max_pages':3}})
    (root / 'profile.yml').write_text('contact:\n  email: fixture@example.org\nlocation:\n  city: Preserve\n')
    (root / 'companies.yml').write_text('companies:\n- name: Keep\n  notes: Personal metadata\n')
    (root / 'writing.md').write_text('Personal notes outside the onboarding section.\n')
    (root / 'rulings.md').write_text('Existing dated history.\n')
    (root / 'roles').mkdir()
    worker = root / 'roles/worker.md'
    worker.write_text('---\napp: old\nmodel: old\nreasoning_effort: old\ncount: 99\ncustom: keep\n---\nPersonal worker prompt.\n')
    (root / 'roles/curator.md').write_text('Personal curator prompt without front matter.\n')
    curator_before = (root / 'roles/curator.md').read_bytes()
    before = snapshot(root)
    view = interview(root)
    assert view['status'] == 'complete'
    assert all((root / name).read_bytes() == data for name,data in before.items())
    before = snapshot(root)
    proposed = apply.proposal(root, expected_revision=view['revision'])
    assert snapshot(root) == before and proposed['changes']
    assert not proposed['submission_authority'] and not proposed['services_started']
    result = apply.configure(root, expected_revision=view['revision'], by='web', expected_digest=proposed['digest'])
    assert result['ok'] and not result['pending']
    settings = read_json(root / 'settings.json')
    assert settings['intake_channels']['forwarded']['enabled'] is True
    assert settings['custom'] == {'keep':True} and settings['roles']['fact-checker'] == {'enabled':False}
    assert settings['resume_mode'] == 'per-application'
    assert settings['resume_strategy']['instructions'] == 'Preserve sourced claims.'
    assert Path(settings['resume']).is_relative_to(root / 'resume')
    assert Path(settings['resume']).read_text() == 'Confirmed CV material\n'
    assert settings['notifications'] == 'Disabled' and settings['phone']['choice'] == 'later'
    assert settings['mail'] == {'enabled':False, 'query':'label:careers', 'max_pages':3}
    catalog = RoleCatalog(root)
    assert read_json(root / '.private/role-defaults.json') == catalog.default_digests()
    for name, chosen in view['role_choices'].items():
        actual = catalog.get(name)
        assert actual['app'] == chosen['app'] and actual['model'] == chosen['model']
        assert actual['reasoning_effort'] == chosen['reasoning_effort'] and actual['count'] == chosen['count']
        assert actual['complete']
    assert catalog.get('worker')['per_site'] == 2 and catalog.get('worker')['custom'] == 'keep'
    assert catalog.get('worker')['prompt'] == 'Personal worker prompt.\n'
    assert not catalog.get('reviewer')['enabled']
    assert (root / 'roles/curator.md').read_bytes() == curator_before
    profile = yaml.safe_load((root / 'profile.yml').read_text())
    assert profile['contact']['email'] == 'fixture@example.org'
    assert profile['location'] == {'city':'Preserve', 'country':'Kenya'} and profile['work_permission'] is None
    assert profile['standard_answers']['Start date'] == '2027-01-01'
    assert (root / 'writing.md').read_text().startswith('Personal notes outside')
    assert 'Use my own phrasing.' in (root / 'writing.md').read_text()
    assert (root / 'rulings.md').read_text().startswith('Existing dated history.')
    assert yaml.safe_load((root / 'companies.yml').read_text())['companies'][0]['notes'] == 'Personal metadata'
    for name in ('saved', 'labels', 'earlier'):
        assert (root / 'answers' / (name + '.json')).is_file()
    config = configuration(root)
    assert (config['interval_seconds'], config['at'], config['timezone'], config['retry_seconds'], config['target']) == (86400, '09:00', 'Africa/Nairobi', 123, 5)
    instant = datetime(2027, 1, 1, 6, tzinfo=timezone.utc)
    assert not due(config, None, instant.replace(hour=5)) and due(config, None, instant)
    calls = []
    outcome = tick(root, instant=instant, daily=lambda home, **kw:calls.append((home,kw)) or {'ok':True},
                   mail_poll=lambda *a,**k:pytest.fail('mail disabled'), run=lambda *a,**k:pytest.fail('no process'))
    assert len(calls) == 1 and outcome['daily']['completed_at'] == instant.isoformat()
    assert not (root / 'tools').exists() and not (root / '.private/services').exists()


def test_partial_apply_before_tour_leaves_unanswered_execution_choices_incomplete(tmp_path):
    root = tmp_path / 'career'
    view = interview(root, until='tour_offer', upfront=False)
    result = apply.configure(root, expected_revision=view['revision'], by='terminal-person')
    assert 'profile' in result['applied_steps'] and 'review_policy' not in result['applied_steps']
    settings = read_json(root / 'settings.json')
    assert 'daily_run' not in settings and 'mail' not in settings and 'roles' not in settings
    for role in RoleCatalog(root).catalog()['roles']:
        assert role['missing'] == ['app', 'model', 'reasoning_effort']
    assert onboarding.plan(root) == view


def test_apply_retry_is_idempotent_and_never_overwrites_later_choices(tmp_path):
    root = tmp_path / 'career'
    view = interview(root)
    proposed = apply.proposal(root, expected_revision=view['revision'])
    first = apply.configure(root, expected_revision=view['revision'], by='web', expected_digest=proposed['digest'])
    settings = read_json(root / 'settings.json')
    settings['daily_run']['enabled'] = False
    settings['roles']['worker']['model'] = 'later-personal-choice'
    write_json(root / 'settings.json', settings)
    before = snapshot(root)
    again = apply.configure(root, expected_revision=view['revision'], by='phone', expected_digest=proposed['digest'])
    assert not again['applied_steps'] and again['receipt'] == first['receipt'] and snapshot(root) == before
    view = onboarding.set_learning_window(root, 4, requested_by_user=True, expected_revision=view['revision'])
    result = apply.configure(root, expected_revision=view['revision'], by='web')
    assert result['applied_steps'] == ['learning_window']
    current = read_json(root / 'settings.json')
    assert current['learning_window'] == 4 and current['daily_run']['enabled'] is False
    assert current['roles']['worker']['model'] == 'later-personal-choice'


@pytest.mark.parametrize('by', ['agent', 'chat', None, 'page'])
def test_only_explicit_personal_apply_is_accepted(tmp_path, by):
    before = snapshot(tmp_path)
    with pytest.raises(Refused) as caught:
        apply.configure(tmp_path, expected_revision=0, by=by)
    assert caught.value.code == 'PERSON_APPROVAL' and snapshot(tmp_path) == before


def test_stale_revision_runtime_and_resume_bytes_refuse_before_configuration_writes(tmp_path):
    root = tmp_path / 'career'
    view = interview(root)
    before = snapshot(root)
    with pytest.raises(Refused, match='changed'):
        apply.configure(root, expected_revision=view['revision'] - 1, by='web')
    assert snapshot(root) == before
    proposal = apply.proposal(root, expected_revision=view['revision'])
    write_json(root / 'settings.json', {'later':'keep'})
    before = snapshot(root)
    with pytest.raises(Refused):
        apply.configure(root, expected_revision=view['revision'], by='web', expected_digest=proposal['digest'])
    assert snapshot(root) == before
    proposal = apply.proposal(root, expected_revision=view['revision'])
    (tmp_path / 'input.txt').write_text('Later corrected CV')
    with pytest.raises(Refused):
        apply.configure(root, expected_revision=view['revision'], by='web', expected_digest=proposal['digest'])
    assert not (root / 'profile.yml').exists()


def test_pdf_is_copied_without_pretending_it_is_extracted_material(tmp_path):
    root = tmp_path / 'career'
    view = interview(root, until='intake_roles', pdf=True)
    result = apply.configure(root, expected_revision=view['revision'], by='web')
    settings = read_json(root / 'settings.json')
    assert 'resume' not in settings and Path(settings['resume_pdf']).read_bytes() == b'%PDF fixture\x00\xff'
    assert [p['code'] for p in result['pending']] == ['RESUME_TEXT_REQUIRED']
    assert not (root / 'data/postings').exists()


def test_selected_subset_does_not_apply_unselected_roles_or_read_resume(tmp_path):
    root = tmp_path / 'career'
    view = interview(root)
    (tmp_path / 'input.txt').unlink()
    result = apply.configure(root, expected_revision=view['revision'], by='web', steps=['profile'])
    assert result['applied_steps'] == ['profile'] and not (root / 'resume').exists()
    assert 'roles' not in read_json(root / 'settings.json')
    assert not RoleCatalog(root).get('worker')['complete']


def test_explicit_review_mode_does_not_create_application_authority(tmp_path):
    view = onboarding.set_review_mode(tmp_path, 'one_tap', requested_by_user=True, expected_revision=0)
    result = apply.configure(tmp_path, expected_revision=view['revision'], by='web')
    assert read_json(tmp_path / 'settings.json')['review_mode'] == 'one_tap'
    assert not result['submission_authority']
    assert not (tmp_path / '.private/current-requests.json').exists()


def test_configuration_failure_restores_files_and_retains_new_bytes(tmp_path, monkeypatch):
    root = tmp_path / 'career'
    view = interview(root)
    write_json(root / 'settings.json', {'later':'keep'})
    (root / 'writing.md').write_text('Keep personal voice')
    (root / 'rulings.md').write_text('Keep history')
    before = snapshot(root)
    real_write = apply._write
    failed = []
    def write(path, data):
        if path == root / 'settings.json' and not failed:
            failed.append(True)
            raise OSError('fixture interruption')
        real_write(path, data)
    monkeypatch.setattr(apply, '_write', write)
    with pytest.raises(Refused) as error:
        apply.configure(root, expected_revision=view['revision'], by='web')
    assert error.value.code == 'ONBOARDING_APPLY'
    for name,data in before.items():
        assert (root / name).read_bytes() == data
    assert not (root / 'profile.yml').exists()
    receipt = next(root.glob('.private/onboarding-apply/*/receipt.json'))
    assert read_json(receipt)['status'] == 'rolled_back'
    assert (receipt.parent / 'retained-new/profile.yml').is_file()


@pytest.mark.parametrize('target', ['settings.json', 'roles/worker.md', 'resume'])
def test_linked_configuration_paths_never_write_outside_home(tmp_path, target):
    root = tmp_path / 'career'
    view = interview(root)
    outside = tmp_path / 'outside'
    outside.mkdir()
    file = outside / 'keep'
    file.write_text('{}')
    path = root / target
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(outside if target == 'resume' else file, target_is_directory=target == 'resume')
    with pytest.raises(Refused):
        apply.configure(root, expected_revision=view['revision'], by='web')
    assert file.read_text() == '{}' and sorted(p.name for p in outside.iterdir()) == ['keep']


def test_pending_attempt_holds_new_configuration(tmp_path):
    root = tmp_path / 'career'
    view = interview(root)
    write_json(root / '.private/onboarding-apply/interrupted/receipt.json', {'status':'started'})
    with pytest.raises(Refused) as caught:
        apply.configure(root, expected_revision=view['revision'], by='web')
    assert caught.value.code == 'ONBOARDING_RECOVERY'


@pytest.mark.parametrize('steps', ['profile', ['missing'], ['profile', 'profile'], [{}]])
def test_invalid_step_selection_is_typed_and_does_not_apply(tmp_path, steps):
    root = tmp_path / 'career'
    view = interview(root)
    with pytest.raises(Refused):
        apply.configure(root, expected_revision=view['revision'], by='web', steps=steps)
    assert not (root / 'settings.json').exists()


@pytest.mark.parametrize('strategy', [*onboarding.CV_STRATEGIES, 'My own named CV workflow'])
def test_cv_strategy_is_the_actual_explicit_choice_without_policy_substitution(tmp_path, strategy):
    root = tmp_path / 'career'
    view = interview(root, until='cv_curation')
    view = onboarding.answer(root, 'cv_curation', {'strategy':strategy, 'instructions':'Keep my exact source.'},
                             expected_revision=view['revision'])
    result = apply.configure(root, expected_revision=view['revision'], by='web', steps=['cv_curation'])
    settings = read_json(root / 'settings.json')
    assert settings['resume_mode'] == strategy
    assert settings['resume_strategy'] == {'strategy':strategy, 'instructions':'Keep my exact source.'}
    assert not result['services_started'] and not (root / '.venv').exists()


def test_canonical_answer_banks_and_legacy_fallback_are_preserved(tmp_path):
    root = tmp_path / 'career'
    view = interview(root, until='intake_roles')
    write_json(root / 'answers/saved.json', {'personal':{'value':'Keep canonical', 'scope':'person'}})
    write_json(root / 'data/answers.json', {'old':{'value':'Old copy'}})
    write_json(root / 'field-rules.json', {'Authorization':{'scope':'country', 'meaning':'authorized to work'}})
    write_json(root / 'data/earlier_answers.json', {'entries':[{'question':'Why?', 'answer':'Approved wording'}]})
    apply.configure(root, expected_revision=view['revision'], by='web')
    assert read_json(root / 'answers/saved.json') == {'personal':{'value':'Keep canonical', 'scope':'person'}}
    assert read_json(root / 'answers/labels.json') == read_json(root / 'field-rules.json')
    assert read_json(root / 'answers/earlier.json') == read_json(root / 'data/earlier_answers.json')
    assert read_json(root / 'data/answers.json') == {'old':{'value':'Old copy'}}


def test_latest_explicit_tour_role_choices_win_without_changing_prompt_overrides(tmp_path):
    root = tmp_path / 'career'
    view = interview(root, until='tour_offer')
    view = onboarding.answer(root, 'tour_offer', {'choice':'try'}, expected_revision=view['revision'])
    selected = values('tour_job')
    selected['roles']['worker'].update(model='late-model', count=9)
    view = onboarding.answer(root, 'tour_job', selected, expected_revision=view['revision'])
    apply.configure(root, expected_revision=view['revision'], by='web')
    actual = RoleCatalog(root).get('worker', require_ready=True)
    assert actual['model'] == 'late-model' and actual['count'] == 9
    assert read_json(root / 'settings.json')['workers'] == 9


def test_read_only_harness_refuses_before_runtime_or_application_state_changes(harness):
    before = snapshot(harness)
    with pytest.raises(Refused) as error:
        apply.configure(harness, expected_revision=0, by='web')
    assert error.value.code == 'WORKSPACE_READ_ONLY' and snapshot(harness) == before


def test_invalid_scheduler_choice_and_incomplete_role_do_not_partially_apply(tmp_path):
    root = tmp_path / 'career'
    view = interview(root, until='daily_run')
    view = onboarding.answer(root, 'daily_run', {'schedule':{'enabled':True, 'frequency':'daily', 'time':'25:00', 'timezone':'UTC'}},
                             expected_revision=view['revision'])
    before = snapshot(root)
    with pytest.raises(Refused):
        apply.configure(root, expected_revision=view['revision'], by='web')
    assert snapshot(root) == before
    state = read_json(root / '.private/onboarding.json')
    state['answers']['review_policy']['roles']['worker']['model'] = ''
    write_json(root / '.private/onboarding.json', state)
    with pytest.raises(Refused) as error:
        apply.configure(root, expected_revision=view['revision'], by='web', steps=['profile'])
    assert error.value.code == 'ONBOARDING_STATE' and not (root / 'profile.yml').exists()
