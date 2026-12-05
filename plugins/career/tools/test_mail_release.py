"""Read-only watcher import, backfill and summaries use disposable fixture accounts."""
if __package__:
    from . import environment
else:
    import environment
import json
from datetime import datetime, timedelta, timezone

import pytest

import daily_run
import mail
from runtime import Refused, read_json, write_json
from schedule import tick
from test_workflow import system
from workflow import digest

AT = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
ACCOUNT = 'fixture-mail'
QUERY = '-in:sent -in:drafts'


def setup_mail(system, monkeypatch, **options):
    entry = system.root / 'fixture-sign-in.mjs'
    entry.write_text('// public route fixture')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    settings = read_json(system.root / 'settings.json')
    settings['mail'] = dict(enabled=True, account=ACCOUNT, query=QUERY, **options)
    write_json(system.root / 'settings.json', settings)


def envelope(data):
    return json.dumps({'ok': True, 'data': {'trust': 'untrusted', 'data': data}})


def message(mid, subject='Interview invitation'):
    return {'id': mid, 'threadId': 'known-thread', 'labelIds': ['INBOX'], 'payload': {'headers': [
        {'name': 'From', 'value': 'fixture@example.invalid'}, {'name': 'Subject', 'value': subject}]}}


def source_record(tmp_path):
    source = tmp_path / 'old-harness/gmail-watch-state.json'
    original = dict(announced={'handled-one': {'at': '2026-12-01T00:00:00Z', 'class': 'Assessment',
        'company': 'Fixture company', 'records': ['job-one'], 'question': 'fixture-question', 'notified': True}},
        last_ok='2026-12-03T04:05:06Z', last_run='2026-12-03T04:06:07Z',
        auth_alert={'qid': 'fixture-auth-question', 'at': '2026-12-02T00:00:00Z'}, extension={'keep': [1, 2]})
    write_json(source, original)
    return source, original


def test_watcher_import_keeps_entire_record_and_resumes_exact_position(system, tmp_path, monkeypatch):
    setup_mail(system, monkeypatch, max_pages=1)
    source, original = source_record(tmp_path)
    before = source.read_bytes()
    state = mail.import_watcher(system.root, source, account=ACCOUNT)
    assert state['watcher'] == original and source.read_bytes() == before
    assert state['seen'] == ['handled-one'] and state['seen_by_account'] == {ACCOUNT: ['handled-one']}
    assert state['cursor'] is None and state['window_start'] == original['last_ok']
    assert state['last_completed_at'] == original['last_ok'] and state['last_polled_at'] == original['last_run']
    assert (system.root / '.private/mail.json').stat().st_mode & 0o777 == 0o600
    assert not (system.root / 'data/mail.json').exists()
    calls = []
    def first(argv, **kwargs):
        assert argv[2:4] == ['google', 'read'] and argv[6] == 'gmail' and argv[10] in ('list', 'get')
        params = json.loads(argv[-1]); calls.append((argv[10], params))
        if argv[10] == 'list':
            assert params['q'] == f'({QUERY}) after:1796270705'
            assert 'pageToken' not in params
            return envelope({'messages': [{'id': 'handled-one'}, {'id': 'new-one'}], 'nextPageToken': 'page-two'})
        assert params['id'] == 'new-one' and params['format'] == 'metadata'
        return envelope(message('new-one'))
    assert mail.poll(system.root, runner=first, instant=AT)['state'] == 'more'
    resumed = mail.import_watcher(system.root, source, account=ACCOUNT)
    assert resumed['cursor'] == 'page-two' and resumed['seen'] == ['handled-one', 'new-one']
    def finish(argv, **kwargs):
        params = json.loads(argv[-1]); calls.append((argv[10], params))
        if argv[10] == 'list':
            assert params['pageToken'] == 'page-two' and params['q'] == calls[0][1]['q']
            return envelope({'messages': [{'id': 'new-one'}, {'id': 'new-two'}]})
        assert params['id'] == 'new-two'
        return envelope(message('new-two', 'Your application was viewed'))
    assert mail.poll(system.root, runner=finish, instant=AT + timedelta(minutes=1))['state'] == 'complete'
    state = mail.status(system.root)
    assert state['watcher'] == original and source.read_bytes() == before
    assert state['seen'] == ['handled-one', 'new-one', 'new-two']
    assert state['window_start'] == state['last_completed_at'] == (AT + timedelta(minutes=1)).isoformat()
    assert state['cursor'] is None
    assert [row['category'] for row in mail.summary(system.root)] == ['interview', 'viewed']


def test_import_never_replaces_an_existing_or_different_cursor(system, tmp_path):
    source, original = source_record(tmp_path)
    state = mail.import_watcher(system.root, source, account=ACCOUNT)
    path = system.root / '.private/mail.json'; before = path.read_bytes()
    original['last_ok'] = '2026-12-04T00:00:00Z'; write_json(source, original)
    with pytest.raises(Refused) as error:
        mail.import_watcher(system.root, source, account=ACCOUNT)
    assert error.value.code == 'MAIL_IMPORT_CONFLICT' and path.read_bytes() == before


@pytest.mark.parametrize('record', [None, {}, {'announced': []}, {'announced': {'id': None}}, {'announced': {}, 'last_ok': 'not a date'}])
def test_invalid_watcher_preserves_source_without_destination_progress(system, tmp_path, record):
    source = tmp_path / 'watcher.json'; write_json(source, record)
    before = source.read_bytes()
    with pytest.raises(Refused) as error:
        mail.import_watcher(system.root, source, account=ACCOUNT)
    assert error.value.code == 'MAIL_IMPORT' and source.read_bytes() == before
    assert not (system.root / '.private/mail.json').exists()


def test_new_user_reads_back_to_oldest_open_application_without_fixed_lookback(system, monkeypatch):
    setup_mail(system, monkeypatch)
    rec = system.record('job-one'); rec['submission'] = {'attempted_at': '2025-01-02T03:04:05+00:00'}; system.save(rec)
    write_json(system.root / 'data/postings/closed.json', {'id': 'closed', 'status': 'closed', 'applied_at': '2020-01-01'})
    calls = []
    def runner(argv, **kwargs):
        calls.append(json.loads(argv[-1])); return envelope({})
    mail.poll(system.root, runner=runner, instant=AT)
    earliest = int(datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc).timestamp()) - 1
    assert calls[0]['q'] == f'({QUERY}) after:{earliest}'
    assert mail.status(system.root)['last_completed_at'] == AT.isoformat()
    mail.poll(system.root, runner=runner, instant=AT + timedelta(days=1))
    assert calls[1]['q'] == f'({QUERY}) after:{int(AT.timestamp()) - 1}'


def test_legacy_page_cursor_migrates_privately_without_changing_query_or_source(system, monkeypatch):
    setup_mail(system, monkeypatch)
    old = dict(contract=digest([ACCOUNT, QUERY]), config={'account': ACCOUNT, 'query': QUERY},
        cursor='legacy-page', seen=['handled'], events=[], extension={'keep': True})
    source = system.root / 'data/mail.json'; write_json(source, old); before = source.read_bytes()
    assert mail.status(system.root) == old and not (system.root / '.private/mail.json').exists()
    def runner(argv, **kwargs):
        params = json.loads(argv[-1]); assert params['pageToken'] == 'legacy-page' and params['q'] == QUERY
        return envelope({'messages': [{'id': 'handled'}]})
    mail.poll(system.root, runner=runner, instant=AT)
    state = mail.status(system.root)
    assert state['cursor'] is None and state['extension'] == old['extension']
    assert state['seen'] == ['handled'] and source.read_bytes() == before
    assert state['last_completed_at'] == AT.isoformat()


def test_cursor_survives_partial_message_failure_with_same_window(system, monkeypatch):
    setup_mail(system, monkeypatch, max_pages=1)
    rec = system.record('job-one'); rec['applied_at'] = '2026-01-01'; system.save(rec)
    queries = []
    def failed(argv, **kwargs):
        params = json.loads(argv[-1])
        if argv[10] == 'list':
            queries.append(params['q'])
            return envelope({'messages': [{'id': 'first'}, {'id': 'second'}]})
        if params['id'] == 'second':
            raise Refused('FIXTURE_FAILURE', 'Mail unavailable')
        return envelope(message('first'))
    with pytest.raises(Refused):
        mail.poll(system.root, runner=failed, instant=AT)
    assert mail.status(system.root)['seen'] == ['first']
    assert not mail.status(system.root).get('last_completed_at')
    def resumed(argv, **kwargs):
        params = json.loads(argv[-1])
        if argv[10] == 'list':
            assert params['q'] == queries[0]
            return envelope({'messages': [{'id': 'first'}, {'id': 'second'}]})
        assert params['id'] == 'second'; return envelope(message('second'))
    mail.poll(system.root, runner=resumed, instant=AT + timedelta(hours=1))
    assert mail.status(system.root)['seen'] == ['first', 'second']


def test_immediate_pings_are_user_selected_and_durable_without_resend(system, monkeypatch):
    setup_mail(system, monkeypatch, immediate_categories=['assessment'])
    notices = []
    def notify(text, **kwargs):
        notices.append((text, kwargs)); return {'state': 'unconfirmed'}
    def runner(argv, **kwargs):
        if argv[10] == 'list':
            return envelope({'messages': [{'id': 'test'}, {'id': 'view'}]})
        mid = json.loads(argv[-1])['id']; return envelope(message(mid, 'Online assessment' if mid == 'test' else 'Application viewed'))
    mail.poll(system.root, runner=runner, instant=AT, notifier=notify)
    mail.poll(system.root, runner=runner, instant=AT + timedelta(minutes=1), notifier=notify)
    assert len(notices) == 1 and notices[0][1] == {'kind': 'mail'}
    assert mail.status(system.root)['events'][0]['notification'] == {'state': 'unconfirmed'}
    assert 'notification' not in mail.status(system.root)['events'][1]


def test_import_to_scheduler_to_summary_e2e_has_no_real_dependencies(system, tmp_path, monkeypatch):
    setup_mail(system, monkeypatch, interval_seconds=86400)
    source, original = source_record(tmp_path)
    mail.import_watcher(system.root, source, account=ACCOUNT)
    settings = read_json(system.root / 'settings.json')
    settings['daily_run'] = dict(enabled=True, mail=True, remind=True, prepare=True, submit=True, interval_seconds=3600)
    write_json(system.root / 'settings.json', settings)
    import workflow
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        return envelope({'messages': [{'id': 'handled-one'}, {'id': 'reply'}]}) if argv[10] == 'list' else envelope(message('reply', 'Online assessment'))
    monkeypatch.setattr(mail, 'run', runner)
    tick(system.root, instant=AT)
    summary = read_json(system.root / 'data/daily-summary.json')
    assert [e['message_id'] for e in summary['mail']] == ['reply']
    assert summary['mail'][0]['category'] == 'assessment' and len(calls) == 2
    tick(system.root, instant=AT + timedelta(hours=1))
    assert len(calls) == 2 and read_json(system.root / 'data/daily-summary.json') == summary
    tick(system.root, instant=AT + timedelta(days=1))
    assert len(calls) == 3 and read_json(system.root / 'data/daily-summary.json')['mail'] == []
    assert not system.browser.opened and not system.browser.writes and not system.browser.clicks
    assert mail.status(system.root)['watcher'] == original


def test_daily_and_independent_mail_never_poll_twice_on_a_partial_wake(system, monkeypatch):
    setup_mail(system, monkeypatch, max_pages=1)
    settings = read_json(system.root / 'settings.json'); settings['daily_run'] = {'enabled': True, 'mail': True}; write_json(system.root / 'settings.json', settings)
    import workflow
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        return envelope({'messages': [], 'nextPageToken': 'page-two'})
    monkeypatch.setattr(mail, 'run', runner)
    with pytest.raises(Refused):
        tick(system.root, instant=AT)
    assert len(calls) == 1
    tick(system.root, instant=AT + timedelta(minutes=59))
    assert len(calls) == 1


def test_fast_daily_run_obeys_mail_retry_after_midpage_failure(system, monkeypatch):
    setup_mail(system, monkeypatch, retry_seconds=600)
    settings = read_json(system.root / 'settings.json'); settings['daily_run'] = {'enabled': True, 'mail': True}; write_json(system.root / 'settings.json', settings)
    calls = []
    def failed(argv, **kwargs):
        calls.append(argv)
        raise Refused('FIXTURE_FAILURE', 'Mail unavailable')
    monkeypatch.setattr(mail, 'run', failed)
    with pytest.raises(Refused):
        daily_run.run_daily(system.root, workflow=system, instant=AT)
    result = daily_run.run_daily(system.root, workflow=system, instant=AT + timedelta(minutes=5))
    assert next(row for row in result['steps'] if row['name'] == 'mail')['result']['state'] == 'not_due'
    assert len(calls) == 1


def test_summary_compares_actual_instants_across_timezones(system):
    write_json(system.root / '.private/mail.json', {'seen': [], 'events': [
        {'subject': 'Interview', 'at': '2027-01-01T07:00:01-05:00'},
        {'subject': 'Earlier', 'at': '2027-01-01T16:59:59+05:00'}]})
    assert [e['subject'] for e in mail.summary(system.root, since='2027-01-01T12:00:00Z')] == ['Interview']


@pytest.mark.parametrize('payload', [[], {'payload': None}, {'payload': {'headers': [None]}}, {'labelIds': 'INBOX'}, {'snippet': 12}])
def test_malformed_google_payload_is_typed_and_preserves_dedup_position(system, monkeypatch, payload):
    setup_mail(system, monkeypatch)
    def runner(argv, **kwargs):
        if argv[10] == 'list':
            return '[]' if payload == [] else envelope({'messages': [{'id': 'bad'}]})
        return envelope(dict(id='bad', **payload))
    with pytest.raises(Refused) as error:
        mail.poll(system.root, runner=runner, instant=AT)
    assert error.value.code == 'MAIL_PROTOCOL'
    state = mail.status(system.root)
    assert state['seen'] == [] and state['cursor'] is None and not state.get('last_completed_at')


def test_imported_harness_confirmation_and_reply_threads_keep_matching_account_scope(system, tmp_path, monkeypatch):
    setup_mail(system, monkeypatch)
    source, original = source_record(tmp_path)
    original.pop('last_ok'); write_json(source, original)
    mail.import_watcher(system.root, source, account=ACCOUNT)
    rec = system.record('job-one')
    rec['submission'] = {'clicked_at': '2026-09-01T12:00:00Z', 'confirmed_at': '2026-09-01T12:01:00Z'}
    rec['replies'] = [{'gmail_id': 'earlier-id', 'thread_id': 'known-thread', 'date': '2026-10-01', 'class': 'Update'}]
    system.save(rec)
    def runner(argv, **kwargs):
        if argv[10] == 'list':
            params = json.loads(argv[-1])
            assert params['q'] == f'({QUERY}) after:{int(datetime(2026, 9, 1, 12, tzinfo=timezone.utc).timestamp()) - 1}'
            return envelope({'messages': [{'id': 'fresh'}]})
        return envelope(message('fresh'))
    result = mail.poll(system.root, runner=runner, instant=AT)
    assert result['events'][0]['outcome'] == 'matched' and result['events'][0]['candidates'] == ['job-one']
    assert mail.status(system.root)['watcher_account'] == ACCOUNT
    assert mail._match(message('fresh'), [rec], 'other-account', watcher_account=ACCOUNT)['outcome'] == 'uncertain'


def test_independent_mail_precedes_summary_when_daily_mail_stage_is_off(system, monkeypatch):
    setup_mail(system, monkeypatch)
    settings = read_json(system.root / 'settings.json'); settings['daily_run'] = {'enabled': True, 'mail': False, 'remind': True}; write_json(system.root / 'settings.json', settings)
    import workflow
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    monkeypatch.setattr(mail, 'run', lambda argv, **kwargs: envelope({'messages': [{'id': 'fresh'}]}) if argv[10] == 'list' else envelope(message('fresh')))
    tick(system.root, instant=AT)
    assert [event['message_id'] for event in read_json(system.root / 'data/daily-summary.json')['mail']] == ['fresh']


@pytest.mark.parametrize('text', ['Recruiter has two questions', 'Could you confirm the start date?', 'Please provide your start date', 'Your job offer'])
def test_recruiter_questions_and_offers_surface_as_needing_answer(text):
    # These are untrusted triage hints; no reply or application mutation follows.
    assert mail.category(text) == 'needs_answer'
