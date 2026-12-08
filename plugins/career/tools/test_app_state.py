"""Saved preferences stay explicit, current and separate from application authority."""
import environment
import json

import pytest

import app_state
from runtime import Refused, read_json, write_json
from test_workflow import system, api


def test_paired_mount_exposes_info_but_not_private_settings(system, api):
    settings = read_json(system.root / 'settings.json')
    write_json(system.root / 'settings.json', {**settings, 'api_token': 'private-test-value'})
    assert api('GET', '/app-state', token='wrong')[0] == 401
    status, data = api('GET', '/app-state')
    assert status == 200 and data['profile']['contact']['email'] == 'person@example.org'
    assert 'private-test-value' not in json.dumps(data)
    assert system.browser.clicks == []


def test_saved_target_and_mode_preserve_stages_and_never_issue_requests(system, api):
    settings = read_json(system.root / 'settings.json')
    write_json(system.root / 'settings.json', {**settings, 'daily_run': {'enabled': False, 'filter': True}})
    shown = api('GET', '/app-state')[1]
    status, saved = api('POST', '/app-state', dict(revision=shown['revision'], section='applying',
        values=dict(daily_target=12, review_mode='one_tap', learning_window=7, workers=2)))
    assert status == 200 and saved['settings']['review_mode'] == 'one_tap'
    assert saved['settings']['daily_run'] == dict(enabled=False, filter=True, target=12)
    assert not (system.root / '.private/current-requests').exists()
    assert not system.browser.clicks and not system.agents.messages


def test_saved_learning_controls_change_the_existing_learning_offer(system, api):
    import onboarding
    for index in range(2):
        onboarding.record_learning(system.root, str(index), needed_new_answers=False, reviewer_flagged=False)
    before = read_json(system.root / '.private/onboarding.json')
    shown = api('GET', '/app-state')[1]
    status, saved = api('POST', '/app-state', dict(revision=shown['revision'], section='applying',
        values=dict(review_mode='two_tap', learning_window=2)))
    assert status == 200 and saved['settings']['learning_window'] == 2
    plan = onboarding.plan(system.root)
    assert plan['learning_window'] == 2 and plan['offer_one_tap'] is True
    after = read_json(system.root / '.private/onboarding.json')
    assert after['learning'] == before['learning'] and after['answers'] == before['answers']
    assert after['review_mode_requested'] and after['learning_window_requested']
    status, saved = api('POST', '/app-state', dict(revision=saved['revision'], section='applying',
        values=dict(review_mode='one_tap')))
    assert status == 200 and onboarding.plan(system.root)['review_mode'] == 'one_tap'
    assert not onboarding.plan(system.root)['offer_one_tap']
    assert not system.browser.clicks and not system.agents.messages
    assert not (system.root / '.private/current-requests').exists()


def test_newer_setup_preferences_refuse_a_stale_screen_save(system, api):
    import onboarding
    shown = api('GET', '/app-state')[1]
    onboarding.set_learning_window(system.root, 3, requested_by_user=True)
    before = (system.root / 'settings.json').read_bytes()
    status, held = api('POST', '/app-state', dict(revision=shown['revision'], section='applying',
        values=dict(learning_window=4, daily_target=12)))
    assert status == 409 and held['code'] == 'APP_SETTINGS_CHANGED'
    assert (system.root / 'settings.json').read_bytes() == before
    assert onboarding.plan(system.root)['learning_window'] == 3


def test_learning_state_write_failure_does_not_leave_a_saved_settings_mirror(system, monkeypatch):
    import onboarding
    shown = app_state.snapshot(system.root)
    settings = (system.root / 'settings.json').read_bytes()
    def failed_write(*args):
        raise OSError('Synthetic local write failure')
    monkeypatch.setattr(onboarding, 'write_json', failed_write)
    with pytest.raises(OSError, match='Synthetic local write failure'):
        app_state.save(system.root, dict(revision=shown['revision'], section='applying',
            values=dict(review_mode='one_tap', learning_window=2)))
    assert (system.root / 'settings.json').read_bytes() == settings
    assert not (system.root / '.private/onboarding.json').exists()


def test_stale_personal_edit_keeps_newer_facts(system, api):
    shown = api('GET', '/app-state')[1]
    profile = system.root / 'profile.yml'
    profile.write_text('contact:\n  email: newer@example.org\n')
    status, held = api('POST', '/app-state', dict(revision=shown['revision'], section='personal', values={'profile': shown['profile']}))
    assert status == 409 and held['code'] == 'APP_SETTINGS_CHANGED'
    assert 'newer@example.org' in profile.read_text()


def test_personal_date_displays_as_text_and_retains_its_saved_type(system, api):
    import yaml
    from datetime import date
    path = system.root / 'profile.yml'
    path.write_text('contact:\n  email: person@example.org\n  birth_date: 2000-01-02\n')
    shown = api('GET', '/app-state')[1]
    assert shown['profile']['contact']['birth_date'] == '2000-01-02'
    shown['profile']['contact']['email'] = 'new@example.org'
    assert api('POST', '/app-state', dict(revision=shown['revision'], section='personal', values={'profile': shown['profile']}))[0] == 200
    assert yaml.safe_load(path.read_text())['contact']['birth_date'] == date(2000, 1, 2)


def test_reply_views_use_only_uniquely_matched_saved_mail_and_never_change_status(system):
    import presentation
    rec = system.record('job-one')
    rec.update(status='applied', submission={'confirmed_at': '2026-12-01T12:00:00+00:00'})
    system.save(rec)
    original = (system.root / 'data/postings/job-one.json').read_bytes()
    events = [dict(outcome=outcome, candidates=candidates, category=category, subject=subject, at='2026-12-02T12:00:00+00:00')
              for outcome, candidates, category, subject in [('matched', ['job-one'], 'viewed', 'Viewed'),
                  ('ambiguous', ['job-one', 'other'], 'interview', 'Ambiguous'), ('matched', ['other'], 'interview', 'Other')]]
    write_json(system.root / '.private/mail.json', dict(cursor=None, seen=[], events=events))
    shown = presentation.posting(system, rec)['application']
    assert shown['viewed'] and not shown['has_reply'] and shown['state'] == 'submitted'
    assert [event['subject'] for event in shown['mail']] == ['Viewed']
    events.append(dict(outcome='matched', candidates=['job-one'], category='interview', subject='Invitation', at='2026-12-03T12:00:00+00:00'))
    write_json(system.root / '.private/mail.json', dict(cursor=None, seen=[], events=events))
    shown = presentation.posting(system, rec)['application']
    assert shown['has_reply'] and shown['state'] == 'submitted' and shown['mail'][0]['subject'] == 'Invitation'
    assert (system.root / 'data/postings/job-one.json').read_bytes() == original


def test_unconfirmed_send_is_not_projected_as_a_sent_application(system):
    import presentation
    rec = system.record('job-one')
    rec.update(status='submission_unconfirmed', submission={'attempted_at': '2026-12-01T12:00:00+00:00'})
    shown = presentation.posting(system, rec)['application']
    assert shown['state'] == 'unconfirmed' and shown['sent'] is False
    rec.update(status='applied', applied_at='2026-12-01', submission={})
    shown = presentation.posting(system, rec)['application']
    assert shown['sent'] and shown['submitted_at'] == '2026-12-01'


@pytest.mark.parametrize('section,values', [('applying', {'workers': True}), ('applying', {'daily_target': 0}),
    ('applying', {'account': 'other'}), ('schedule', {'mail': {'enabled': 'yes'}}),
    ('schedule', {'daily_run': {'stages': ['submit']}}), ('preferences', {'target_roles': ['']}),
    ('personal', {'profile': []})])
def test_invalid_settings_never_change_saved_files(system, section, values):
    shown = app_state.snapshot(system.root)
    before = {name: (system.root / name).read_bytes() for name in ('profile.yml', 'settings.json')}
    with pytest.raises(Refused):
        app_state.save(system.root, dict(revision=shown['revision'], section=section, values=values))
    assert all((system.root / name).read_bytes() == value for name, value in before.items())


def test_cadence_update_preserves_account_and_stages(system, api):
    settings = read_json(system.root / 'settings.json')
    write_json(system.root / 'settings.json', {**settings, 'mail': {'account': 'kept', 'query': 'kept-query', 'enabled': False}})
    shown = api('GET', '/app-state')[1]
    status, saved = api('POST', '/app-state', dict(revision=shown['revision'], section='schedule',
        values={'mail': dict(interval_seconds=14400, enabled=True, timezone='UTC', at=None)}))
    assert status == 200 and saved['settings']['mail']['account'] == 'kept'
    assert saved['settings']['mail']['query'] == 'kept-query'


def test_note_only_text_question_is_never_written_as_a_form_answer(system, api):
    import questions
    paths = system.question_paths()
    q = questions.add(paths, topic='profile', title='Email', question='Which email?', kind='text', applies_to={'profile_key': 'contact.email'})
    before = (system.root / 'profile.yml').read_bytes()
    status, saved = api('POST', f'/questions/{q["id"]}/answer', dict(note='Which address did I use last time?', note_only=True, by='web'))
    assert status == 200 and saved['answer'] is None and saved['needs_reading']
    assert (system.root / 'profile.yml').read_bytes() == before
    assert api('POST', f'/questions/{q["id"]}/answer', dict(answer='bad@example.org', note='Please check', note_only=True))[0] == 400
    assert (system.root / 'profile.yml').read_bytes() == before


def test_summary_choice_does_not_disable_other_notifications(system, api):
    shown = api('GET', '/app-state')[1]
    status, saved = api('POST', '/app-state', dict(revision=shown['revision'], section='schedule', values={'summary_on_whatsapp': False}))
    assert status == 200 and saved['settings']['notifications'] == 'Enabled'
    before = len(system.text.messages)
    assert system.receipt('Summary remains in the app', kind='daily-summary')['state'] == 'disabled'
    assert len(system.text.messages) == before
    assert system.receipt('Ordinary update', kind='notice')['state'] == 'sent'
    assert len(system.text.messages) == before + 1


def test_explicit_summary_choice_enables_only_that_whatsapp_kind(system, api):
    settings = read_json(system.root / 'settings.json')
    write_json(system.root / 'settings.json', {**settings, 'notifications': 'Disabled'})
    shown = api('GET', '/app-state')[1]
    status, saved = api('POST', '/app-state', dict(revision=shown['revision'], section='schedule', values={'summary_on_whatsapp': True}))
    assert status == 200 and saved['settings']['notifications'] == 'Disabled'
    assert system.receipt('Requested summary', kind='daily-summary')['state'] == 'sent'
    assert system.receipt('Other updates remain off', kind='notice')['state'] == 'disabled'


def test_saved_summary_and_mail_observations_change_the_shared_refresh_stamp(system, api):
    before = api('GET', '/stamp')[1]['stamp']
    write_json(system.root / 'data/daily-summary.json', {'at': '2026-12-01T12:00:00Z', 'today': {'items': []}})
    summary = api('GET', '/stamp')[1]['stamp']
    assert summary != before
    write_json(system.root / '.private/mail.json', dict(cursor=None, seen=[], events=[]))
    assert api('GET', '/stamp')[1]['stamp'] != summary


def test_signin_inventory_and_open_use_only_the_selected_registered_login(system, monkeypatch):
    import integrations
    monkeypatch.setattr(integrations, 'script', lambda *args: '/fixture/sign-in.mjs')
    calls = []
    def public(argv):
        calls.append(argv)
        if argv[-1] == 'list':
            return json.dumps(dict(ok=True, data=[{'account': 'other', 'sites': [{'site': 'other-site'}]},
                {'account': 'demo', 'sites': [{'site': 'fixture-site', 'identityRecorded': True, 'secret': 'not-for-ui'}],
                 'permissions': [{'site': 'fixture-site', 'action': 'fill', 'resource': 'https://example.org/apply', 'userWords': 'Ask first'}]}]))
        assert argv == ['node', '/fixture/sign-in.mjs', 'open', 'demo', '--site', 'fixture-site']
        return json.dumps(dict(ok=True, data={'status': 'waiting-for-user'}))
    shown = app_state.signins(system.root, runner=public)
    assert shown['account'] == 'demo' and shown['sites'] == [{'site': 'fixture-site', 'identityRecorded': True}]
    assert 'not-for-ui' not in json.dumps(shown)
    assert app_state.open_signin(system.root, {'site': 'fixture-site'}, runner=public)['opened'] is True
    with pytest.raises(Refused): app_state.open_signin(system.root, {'site': 'other-site'}, runner=public)
    assert sum('open' in call for call in calls) == 1
    assert system.browser.clicks == []
