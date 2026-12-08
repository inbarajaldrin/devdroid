"""Scheduled work curates Today and reads mail; application actions require a user event."""
if __package__:
    from . import environment
else:
    import environment
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

import daily_run
import mail
from daily_run import STAGES, run_daily
from runtime import Refused, read_json, write_json
from schedule import cadence, due, tick
from test_workflow import ready, seed, system

AT = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)


def enable(system, **config):
    settings = read_json(system.root / 'settings.json')
    settings['daily_run'] = dict(enabled=True, **config)
    settings.setdefault('roles', {})['run-agent'] = {'enabled': False}
    write_json(system.root / 'settings.json', settings)


def test_disabled_daily_has_no_writes_or_callbacks(system):
    before = sorted(str(path.relative_to(system.root)) for path in system.root.rglob('*'))
    assert run_daily(system.root, workflow=system, steps={'prepare': lambda *args: pytest.fail('disabled')})['enabled'] is False
    assert sorted(str(path.relative_to(system.root)) for path in system.root.rglob('*')) == before


def test_fixed_order_and_public_callbacks(system):
    enable(system, target=2, **{name: True for name in STAGES})
    seen = []
    def adapter(name):
        def step(workflow, config):
            assert workflow is system and config['target'] == 2
            seen.append(name)
            return {'ok': True}
        return step
    result = run_daily(system.root, workflow=system, steps={name: adapter(name) for name in reversed(STAGES)}, instant=AT)
    assert seen == list(STAGES)
    assert result['completed_at'] == AT.isoformat()
    assert all(row['state'] == 'completed' for row in result['steps'])


@pytest.mark.parametrize('approved', [False, True])
def test_legacy_prepare_submit_true_never_act_on_applications(system, approved):
    if approved:
        ready(system)
    else:
        system.dispatch('pick', 'job-one', decision='approved')
    rec = system.record('job-one')
    fill, review = system.fill('job-one'), system.review('job-one')
    counts = (len(system.browser.opened), len(system.browser.writes), len(system.browser.clicks))
    tasks = list(system.agents.tasks)
    enable(system, prepare=True, submit=True)
    run_daily(system.root, workflow=system, instant=AT)
    run_daily(system.root, workflow=system, instant=AT + timedelta(days=1))
    assert (len(system.browser.opened), len(system.browser.writes), len(system.browser.clicks)) == counts
    assert system.agents.tasks == tasks and system.record('job-one') == rec
    assert system.fill('job-one') == fill and system.review('job-one') == review
    assert 'prepare' not in daily_run.adapters() and 'submit' not in daily_run.adapters()


def test_application_stages_cannot_be_injected(system):
    enable(system)
    with pytest.raises(Refused, match='fixed daily stages'):
        run_daily(system.root, workflow=system, steps={'submit': lambda *args: pytest.fail('submit')})


@pytest.mark.parametrize('target', ['missing', -1, True, 1.2, '10'])
def test_target_is_explicit_choice_without_restrictive_default(system, target):
    config = {'curate': True}
    if target != 'missing':
        config['target'] = target
    enable(system, **config)
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system)
    assert error.value.code == 'DAILY_TARGET'


@pytest.mark.parametrize('target,expected', [(None, 4), (1000, 4), (2, 2), (0, 0)])
def test_filter_and_curation_respect_only_user_target(system, monkeypatch, target, expected):
    for pid in ('two', 'three', 'four', 'closed', 'duplicate', 'already'):
        seed(system, pid)
        rec = system.record(pid); rec['url'] = f'https://fixture.example.org/{pid}'; system.save(rec)
    rec = system.record('closed'); rec['status'] = 'closed'; system.save(rec)
    rec = system.record('duplicate'); rec['url'] = system.record('job-one')['url'] + '?utm_source=test'; system.save(rec)
    rec = system.record('already'); rec['submission'] = {'attempted_at': AT.isoformat()}; system.save(rec)
    calls = []
    def role(workflow, config, stage, candidates, output_contract):
        calls.append(stage)
        if stage == 'filter':
            result = {'ids': [row['id'] for row in candidates]}
        else:
            result = {'items': [{'id': row['id'], 'summary': 'Known summary', 'company_info': 'Known company'} for row in reversed(candidates)]}
        return {'state': 'completed', 'results': [result]}
    monkeypatch.setattr(daily_run, 'run_role', role)
    enable(system, filter=True, curate=True, target=target)
    result = run_daily(system.root, workflow=system, instant=AT)
    shown = read_json(system.root / 'data/today.json')
    assert len(shown['items']) == expected and shown['target'] == target
    assert [row['rank'] for row in shown['items']] == list(range(1, expected + 1))
    assert calls == ['filter', 'curate']
    assert {row['id'] for row in shown['items']} <= set(read_json(system.root / 'data/daily-candidates.json')['ids'])
    assert not system.browser.opened and not system.browser.writes and not system.browser.clicks


def test_failed_stage_keeps_prior_completion_and_stops_later_stages(system):
    enable(system)
    run_daily(system.root, workflow=system, instant=AT)
    enable(system, gather=True, intake=True)
    def failure(*args):
        raise Refused('FIXTURE_FAILURE', 'Unavailable')
    with pytest.raises(Refused):
        run_daily(system.root, workflow=system, instant=AT + timedelta(days=1), steps={
            'gather': failure, 'intake': lambda *args: pytest.fail('must stop')})
    saved = read_json(system.root / 'data/daily-run.json')
    assert saved['completed_at'] == AT.isoformat() and saved['error']['stage'] == 'gather'


@pytest.mark.parametrize('result', [{'ok': False}, {'error': 'Unavailable'}, {'failed': ['input']}])
def test_failed_receipt_never_completes_stage(system, result):
    enable(system, mail=True)
    with pytest.raises(Refused):
        run_daily(system.root, workflow=system, steps={'mail': lambda *args: result}, instant=AT)
    assert 'completed_at' not in read_json(system.root / 'data/daily-run.json')


def test_queue_is_idempotent_and_intake_retry_preserves_checkpoint(system, monkeypatch):
    import intake
    intake.configure(system, 'forwarded', enabled=True, quota=0)
    for end in ('one', 'two'):
        row = daily_run.enqueue(system.root, f'https://fixture.example.org/{end}')
        assert daily_run.enqueue(system.root, row['url']) == row
    calls = []
    def fetch(url):
        calls.append(url)
        return {'url': url, 'status': 404 if url.endswith('two') else 200}
    monkeypatch.setattr(intake, 'check_link', fetch)
    enable(system, intake=True)
    with pytest.raises(Refused):
        run_daily(system.root, workflow=system, instant=AT)
    assert [r['state'] for r in read_json(system.root / 'data/forwarded-links.json')] == ['completed', 'failed']
    monkeypatch.setattr(intake, 'check_link', lambda url: calls.append(url) or {'url': url, 'status': 200})
    run_daily(system.root, workflow=system, instant=AT + timedelta(hours=1))
    assert calls.count('https://fixture.example.org/one') == 1
    assert calls.count('https://fixture.example.org/two') == 2
    assert intake.status(system)['channels']['forwarded']['accepted_today'] == 2


def test_mail_requires_explicit_enabled_read_only_route(system):
    enable(system, mail=True)
    # Check mail switched off: the run reads no mail and does not fail on it.
    state = run_daily(system.root, workflow=system, instant=AT)
    assert next(row for row in state['steps'] if row['name'] == 'mail')['result'] == {'state': 'disabled', 'events': []}


def test_partial_mail_is_a_durable_failed_stage(system, monkeypatch):
    settings = read_json(system.root / 'settings.json'); settings['mail'] = {'enabled': True}; write_json(system.root / 'settings.json', settings)
    enable(system, mail=True)
    monkeypatch.setattr(mail, 'poll', lambda *a, **k: {'state': 'more', 'cursor': 'next'})
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'MAIL_INCOMPLETE'


def test_scheduler_run_and_mail_cadences_are_independent(system):
    enable(system, interval_seconds=7200)
    settings = read_json(system.root / 'settings.json'); settings['mail'] = {'enabled': True, 'interval_seconds': 1800}; write_json(system.root / 'settings.json', settings)
    days, mails = [], []
    def day(root, **kwargs):
        days.append(kwargs['instant']); return {}
    def poll(root, **kwargs):
        mails.append(kwargs['instant']); return {'state': 'complete'}
    for minutes in (0, 29, 30, 60, 120):
        tick(system.root, daily=day, mail_poll=poll, instant=AT + timedelta(minutes=minutes))
    assert days == [AT, AT + timedelta(hours=2)]
    assert mails == [AT, AT + timedelta(minutes=30), AT + timedelta(hours=1), AT + timedelta(hours=2)]


def test_scheduler_failure_retries_at_user_interval_and_preserves_completion(system):
    enable(system, interval_seconds=7200, retry_seconds=120)
    tick(system.root, daily=lambda *a, **k: {}, instant=AT)
    def failure(*a, **k):
        raise Refused('DAY_FAILURE', 'Unavailable')
    with pytest.raises(Refused):
        tick(system.root, daily=failure, instant=AT + timedelta(hours=2))
    assert read_json(system.root / 'data/schedule.json')['daily']['completed_at'] == AT.isoformat()
    tick(system.root, daily=lambda *a, **k: pytest.fail('too soon'), instant=AT + timedelta(hours=2, seconds=119))
    tick(system.root, daily=lambda *a, **k: {}, instant=AT + timedelta(hours=2, seconds=120))
    assert not read_json(system.root / 'data/schedule.json')['daily'].get('failed_at')


def test_daily_time_and_dst_use_local_calendar_days():
    config = {'at': '09:00', 'timezone': 'America/Phoenix'}
    assert not due(config, None, AT)
    later = AT.replace(hour=16)
    assert due(config, None, later) and not due(config, later.isoformat(), later + timedelta(hours=1))
    # Spring DST: 09:00 in New York is only 23 hours after the prior day's slot.
    config['timezone'] = 'America/New_York'
    last = datetime(2027, 3, 13, 14, tzinfo=timezone.utc)
    assert due(config, last.isoformat(), datetime(2027, 3, 14, 13, tzinfo=timezone.utc))


@pytest.mark.parametrize('config', [{'interval_seconds': 0}, {'interval_seconds': True}, {'retry_seconds': -1}, {'at': '25:00'}, {'timezone': 'unknown'}, {'at': '09:00', 'interval_seconds': 3600}])
def test_invalid_cadence_refuses(config):
    with pytest.raises(Refused):
        cadence(config)


def test_one_summary_per_day_prioritizes_mail_and_retains_uncertain_notification(system):
    write_json(system.root / '.private/mail.json', {'seen': [], 'events': [
        {'message_id': name, 'subject': subject, 'at': AT.isoformat()} for name, subject in
        [('view', 'Your application was viewed'), ('reject', 'Unfortunately, other candidates'),
         ('question', 'Response required'), ('test', 'Online assessment'), ('call', 'Interview invitation')]]})
    write_json(system.root / 'data/today.json', {'items': [{'id': 'job-one'}]})
    enable(system, remind=True, interval_seconds=3600)
    run_daily(system.root, workflow=system, instant=AT)
    saved = read_json(system.root / 'data/daily-summary.json')
    assert [e['category'] for e in saved['mail']] == ['interview', 'assessment', 'needs_answer', 'rejection', 'viewed']
    notifications = read_json(system.root / 'data/notifications.json')
    run_daily(system.root, workflow=system, instant=AT + timedelta(hours=1))
    assert read_json(system.root / 'data/notifications.json') == notifications


def test_cli_and_scheduler_use_production_runner_without_application_actions(system, capsys, monkeypatch):
    import workflow
    enable(system, prepare=True, submit=True)
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    assert daily_run.main(['--home', str(system.root), 'run']) == 0
    assert json.loads(capsys.readouterr().out)['completed_at']
    assert tick(system.root, instant=AT)['daily']['completed_at'] == AT.isoformat()
    assert not system.browser.opened and not system.browser.clicks


@pytest.fixture
def selected_harness(tmp_path, monkeypatch):
    import runtime
    from test_existing_workspace import harness as harness_fixture
    root = harness_fixture.__wrapped__(tmp_path)
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', tmp_path / 'private/writers.json')
    return root


@pytest.mark.parametrize('material_input', [False, True], ids=['Career-root', 'harness-root'])
def test_enqueue_and_scheduled_intake_share_normalized_native_state(selected_harness, tmp_path, monkeypatch, capsys, material_input):
    import intake
    root = selected_harness
    material = tmp_path / 'standard-home'
    material.mkdir()
    alias = material / '..' / material.name
    selected, alternate = (material, alias) if material_input else (alias, material)
    settings = dict(scheduled_scans='Disabled', daily_run=dict(enabled=True, gather=True, intake=True,
                    scan=False, mail=False, prepare=False, submit=False),
                    intake_channels={'forwarded': {'enabled': True, 'quota': None}}, roles={'run-agent': {'enabled': False}})
    write_json(material / 'settings.json', settings)
    settings_bytes = (material / 'settings.json').read_bytes()
    monkeypatch.setattr(intake, 'check_link', lambda url: dict(url=url, status=200))
    assert daily_run.main(['--home', str(selected), 'enqueue', 'https://fixture.example.org/root-alias']) == 0
    capsys.readouterr()
    row = daily_run.enqueue(alternate, 'https://fixture.example.org/root-alias')
    assert len(read_json(material / 'data/forwarded-links.json')) == 1
    state = tick(selected, instant=AT)
    assert state['daily']['completed_at'] == AT.isoformat()
    assert tick(alternate, instant=AT + timedelta(hours=1)) == state
    assert read_json(material / 'data/forwarded-links.json')[0]['id'] == row['id']
    assert read_json(material / 'data/forwarded-links.json')[0]['state'] == 'completed'
    assert read_json(material / 'data/daily-run.json')['completed_at'] == AT.isoformat()
    assert len(read_json(material / 'data/intake.json')) == 1
    assert (material / '.forwarded-links/.workflow.lock').is_file()
    assert (material / '.schedule/.workflow.lock').is_file()
    assert (material / 'settings.json').read_bytes() == settings_bytes
    assert all(not (root / name).exists() for name in ('data', 'settings.json', '.forwarded-links', '.schedule', '.daily-run'))


@pytest.mark.parametrize('material_input', [False, True], ids=['Career-root', 'harness-root'])
def test_standalone_scan_uses_plugin_code_and_normalized_native_retry_state(selected_harness, tmp_path, material_input):
    from runtime import CODE
    root = selected_harness
    material = tmp_path / 'standard-home'
    material.mkdir()
    alias = material / '..' / material.name
    selected, alternate = (material, alias) if material_input else (alias, material)
    write_json(material / 'settings.json', {'scheduled_scans': 'Enabled'})
    settings_bytes = (material / 'settings.json').read_bytes()
    calls = []
    def run(argv, **kwargs):
        assert argv == ['node', str(CODE / 'tools/scan.mjs')]
        assert kwargs['cwd'] == material and kwargs['env']['CAREER_HOME'] == str(material)
        assert kwargs['check'] is False and kwargs['timeout'] == 300
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1 if len(calls) == 1 else 0)
    with pytest.raises(Refused) as error:
        tick(selected, run=run, instant=AT)
    assert error.value.code == 'SCAN_FAILED'
    state = read_json(material / 'data/schedule.json')
    assert state['jobs']['failed_at'] == AT.isoformat() and not state['jobs'].get('completed_at')
    tick(alternate, run=run, instant=AT + timedelta(minutes=59))
    assert len(calls) == 1
    tick(alternate, run=run, instant=AT + timedelta(hours=1))
    state = read_json(material / 'data/schedule.json')
    assert state['jobs']['completed_at'] == (AT + timedelta(hours=1)).isoformat()
    assert not state['jobs'].get('failed_at') and len(calls) == 2
    assert (material / 'settings.json').read_bytes() == settings_bytes
    assert all(not (root / name).exists() for name in ('data', 'settings.json', '.schedule', 'tools'))


@pytest.mark.parametrize('material_input', [False, True], ids=['Career-root', 'harness-root'])
def test_queue_and_scheduler_normalization_preserves_harness_read_only_guard(selected_harness, material_input):
    from test_existing_workspace import snapshot
    root = selected_harness
    selected = root / 'harness' if material_input else root
    before = snapshot(root)
    for action in (lambda: daily_run.enqueue(selected, 'https://fixture.example.org/link'),
                   lambda: tick(selected, instant=AT)):
        with pytest.raises(Refused) as error:
            action()
        assert error.value.code == 'WORKSPACE_READ_ONLY'
    assert snapshot(root) == before
    assert all(not (root / name).exists() for name in ('data', 'settings.json', '.forwarded-links', '.schedule'))


def test_selected_daily_time_catches_up_a_missed_slot_before_next_slot():
    config = {'at': '09:00', 'timezone': 'UTC'}
    previous = datetime(2027, 1, 1, 9, tzinfo=timezone.utc)
    wake = datetime(2027, 1, 3, 8, tzinfo=timezone.utc)
    assert due(config, previous.isoformat(), wake)
    assert not due(config, wake.isoformat(), wake + timedelta(minutes=30))


def test_curation_rechecks_candidates_after_concurrent_application_change(system, monkeypatch):
    enable(system, filter=True, curate=True, target=None)
    def role(workflow, config, stage, candidates, output_contract):
        if stage == 'filter':
            result = {'ids': ['job-one']}
        else:
            rec = workflow.record('job-one'); rec['submission'] = {'attempted_at': AT.isoformat()}; workflow.save(rec)
            result = {'items': [{'id': 'job-one', 'summary': 'Known summary', 'company_info': 'Known company'}]}
        return {'state': 'completed', 'results': [result]}
    monkeypatch.setattr(daily_run, 'run_role', role)
    run_daily(system.root, workflow=system, instant=AT)
    today = read_json(system.root / 'data/today.json')
    assert today['items'] == [] and today['excluded'][0]['id'] == 'job-one'
    assert not system.browser.opened and not system.browser.clicks


def test_uncertain_summary_publication_is_visible_and_never_replayed(system, monkeypatch):
    enable(system, remind=True)
    calls = []
    def failed(*args, **kwargs):
        calls.append(args); raise Refused('FIXTURE_FAILURE', 'Publication uncertain')
    monkeypatch.setattr(system, 'receipt', failed)
    with pytest.raises(Refused):
        run_daily(system.root, workflow=system, instant=AT)
    assert read_json(system.root / 'data/daily-summary.json')['state'] == 'attempting'
    run_daily(system.root, workflow=system, instant=AT + timedelta(hours=1))
    assert len(calls) == 1 and read_json(system.root / 'data/daily-summary.json')['state'] == 'attempting'


def test_harness_click_receipt_excludes_application_and_all_url_aliases(system):
    from test_workflow import seed
    rec = system.record('job-one'); rec['submission'] = {'clicked_at': AT.isoformat()}; system.save(rec)
    seed(system, 'alias')
    alias = system.record('alias'); alias['url'] = rec['url'] + '?utm_source=fixture'; system.save(alias)
    ids, excluded = daily_run.eligible_postings(system)
    assert ids == [] and {row['id'] for row in excluded} == {'job-one', 'alias'}


@pytest.mark.parametrize('count,merged', [(1, False), (2, False), (1, True)])
def test_production_discovery_filter_and_curate_use_configured_role_command(system, monkeypatch, count, merged):
    import integrations
    import intake
    settings = read_json(system.root / 'settings.json')
    chosen = dict(app='codex', model='fixture-run-model', reasoning_effort='high', count=count)
    settings.update(daily_run=dict(enabled=True, gather=True, intake=True, filter=True, curate=True, target=10),
        roles={'run-agent': {'merged_into': 'curator'} if merged else chosen, 'curator': chosen},
        agent_commands={'codex': {'argv': ['fixture-agent', '{role}', '{model}', '{reasoning_effort}']}})
    write_json(system.root / 'settings.json', settings)
    intake.configure(system, 'search', enabled=True, quota=0)
    monkeypatch.setattr(intake, 'check_link', lambda url: {'url': url, 'status': 200})
    calls = []
    def runner(argv, **kwargs):
        assert argv == ['fixture-agent', 'run-agent', 'fixture-run-model', 'high']
        context = json.loads(kwargs['input'].rsplit('\n', 1)[-1])
        calls.append(context['stage'])
        assert context['target'] == 10 and 'candidates' in context
        if context['stage'] == 'gather':
            return json.dumps({'links': [{'url': 'https://fixture.example.org/new', 'channel': 'search'}]})
        if context['stage'] == 'filter':
            return json.dumps({'ids': [row['id'] for row in context['candidates']]})
        return json.dumps({'items': [{'id': row['id'], 'summary': 'Known role summary', 'company_info': 'Known company'} for row in context['candidates']]})
    monkeypatch.setattr(integrations, 'run', runner)
    run_daily(system.root, workflow=system, instant=AT)
    assert calls == ['gather'] * count + ['filter'] * count + ['curate'] * count
    shown = read_json(system.root / 'data/today.json')
    assert len(shown['items']) == 2 and [row['rank'] for row in shown['items']] == [1, 2]
    import tap_actions
    assert [row['id']for row in tap_actions.preview(system)['items']]==[row['id']for row in shown['items']]
    public=system.dispatch('batch')
    assert public['open']==2
    assert [row['why']for row in public['items']]==['Known role summary','Known role summary']
    assert all(system.record(row['id'])['company_info']=='Known company'for row in shown['items'])
    assert all(not system.record(row['id']).get('ruling')for row in shown['items'])
    assert len(read_json(system.root / 'data/intake.json')) == 1
    assert not system.browser.opened and not system.browser.writes and not system.browser.clicks
    assert not system.agents.tasks  # Only production role command execution was injected.


@pytest.mark.parametrize('role', [{'enabled': False}, {'count': 0}])
def test_disabled_discovery_role_keeps_code_filter_and_existing_today(system, monkeypatch, role):
    import integrations
    settings = read_json(system.root / 'settings.json')
    settings.update(daily_run=dict(enabled=True, gather=True, filter=True, curate=True, target=None), roles={'run-agent': role})
    write_json(system.root / 'settings.json', settings)
    original = {'items': [{'id': 'job-one', 'summary': 'Earlier known summary'}]}
    write_json(system.root / 'data/today.json', original)
    monkeypatch.setattr(integrations, 'run', lambda *a, **k: pytest.fail('disabled role dependency'))
    run_daily(system.root, workflow=system, instant=AT)
    assert read_json(system.root / 'data/daily-candidates.json')['ids'] == ['job-one']
    assert read_json(system.root / 'data/today.json') == original


@pytest.mark.parametrize('missing', ['model', 'reasoning_effort'])
def test_incomplete_run_agent_never_substitutes_a_default_or_starts_a_command(system, monkeypatch, missing):
    import integrations
    selected = dict(app='codex', model='fixture-model', reasoning_effort='high'); selected.pop(missing)
    settings = read_json(system.root / 'settings.json')
    settings.update(daily_run={'enabled': True, 'gather': True}, roles={'run-agent': selected})
    write_json(system.root / 'settings.json', settings)
    monkeypatch.setattr(integrations, 'run', lambda *a, **k: pytest.fail('incomplete role dependency'))
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'ROLE_INCOMPLETE'
    assert not system.browser.opened and not system.browser.clicks
