"""Fixed daily stages use the real workflow guards, without services or live sites."""
if __package__:
    from . import environment
else:
    import environment
from datetime import datetime, timedelta, timezone
import subprocess

import pytest

import daily_run
from daily_run import STAGES, run_daily
from runtime import Refused, read_json, write_json
from schedule import tick
from test_workflow import ready, seed, system

AT = datetime(2027, 1, 1, tzinfo=timezone.utc)


def enable(system, **config):
    settings = read_json(system.root / 'settings.json')
    settings['daily_run'] = dict(enabled=True, **config)
    write_json(system.root / 'settings.json', settings)


def test_disabled_daily_has_no_workspace_writes_or_callbacks(system):
    before = sorted(str(path.relative_to(system.root)) for path in system.root.rglob('*'))
    assert run_daily(system.root, workflow=system, steps={'prepare': lambda *args: pytest.fail('disabled')})['enabled'] is False
    assert sorted(str(path.relative_to(system.root)) for path in system.root.rglob('*')) == before


def test_fixed_stage_order_and_explicit_optional_settings(system):
    enable(system, **{name: True for name in STAGES})
    seen = []
    def adapter(name):
        def step(workflow, config):
            assert workflow is system
            seen.append(name)
            return {'ok': True}
        return step
    result = run_daily(system.root, workflow=system, steps={name: adapter(name) for name in reversed(STAGES)}, instant=AT)
    assert seen == list(STAGES)
    assert result['completed_at'] == AT.isoformat()
    assert [row['state'] for row in result['steps']] == ['completed'] * len(STAGES)


def test_daily_fills_and_reviews_but_never_approves_or_drops_flags(system):
    system.agents.flags = {'Why this role?': [{'severity': 'warn', 'text': 'Check this claim.'}]}
    system.dispatch('pick', 'job-one', decision='approved')
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    assert [row['state'] for row in result['steps'][:4]] == ['disabled'] * 4
    assert system.record('job-one')['status'] == 'ready'
    assert not system.record('job-one')['ruling'].get('submit_digest')
    assert not system.browser.clicks
    assert system.review('job-one')['agent_reviewed_at']
    daily = read_json(system.root / 'data/daily-list.json')
    flags = [flag['text'] for box in daily['items'][0]['review']['boxes'] for flag in box['flags']]
    assert 'Check this claim.' in flags


def test_daily_submits_only_existing_personal_exact_digest_approval(system):
    ready(system)
    original_review = system.review('job-one')
    original_fill = system.fill('job-one')
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    assert system.record('job-one')['status'] == 'applied'
    assert result['steps'][-1]['result']['submitted'] == ['job-one']
    assert system.review('job-one') == original_review and system.fill('job-one') == original_fill
    run_daily(system.root, workflow=system, instant=AT + timedelta(days=1))
    assert len(system.browser.clicks) == 1


def test_personal_digest_approval_does_not_clear_reviewer_warning_hold(system):
    ready(system)
    review = system.review('job-one')
    review['boxes'][2]['flags'].append({'severity':'warn', 'text':'This claim needs evidence.'})
    write_json(system.adir('job-one')/'review.json', review)
    assert any('warning' in reason for reason in system.gate('job-one'))
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    assert not system.browser.clicks
    reasons = result['steps'][-1]['result']['waiting'][0]['reasons']
    assert any('flagged' in reason.lower() for reason in reasons)
    assert system.review('job-one')['boxes'][2]['flags']


@pytest.mark.parametrize('change', ['agent', 'digest', 'material', 'comment', 'duplicate'])
def test_existing_approval_cannot_bypass_current_guards(system, change):
    ready(system)
    rec = system.record('job-one')
    if change == 'agent':
        rec['ruling']['submit_approved_by'] = 'agent'; system.save(rec)
    elif change == 'digest':
        rec['ruling']['submit_digest'] = 'stale'; system.save(rec)
    elif change == 'material':
        (system.root / 'resume.txt').write_text('Material was changed after personal approval.')
    elif change == 'comment':
        write_json(system.root / 'data/chat.json', [{'from': 'user', 'posting_id': 'job-one', 'text': 'Please revise.'}])
    elif change == 'duplicate':
        seed(system, 'alias')
        other = system.record('alias'); other.update(url=rec['url'], submission={'attempted_at': AT.isoformat()}); system.save(other)
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    assert not system.browser.clicks
    assert result['steps'][-1]['result']['waiting']


def test_applications_are_prepared_sequentially_with_one_active_slot(system):
    system.dispatch('pick', 'job-one', decision='approved')
    seed(system, 'job-two'); system.dispatch('pick', 'job-two', decision='approved')
    enable(system)
    run_daily(system.root, workflow=system, instant=AT)
    assert len(system.browser.opened) == 2 and system.browser.closed == 1
    assert read_json(system.root / 'data/active.json')['posting_id'] == 'job-two'
    assert system.record('job-two')['status'] == 'ready'
    assert len(read_json(system.root / 'data/daily-list.json')['items']) == 2


def test_uncertain_submit_remains_visible_and_is_never_repeated(system):
    ready(system)
    system.browser.show_confirmation = False
    enable(system)
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'SUBMISSION_UNCONFIRMED'
    state = read_json(system.root / 'data/daily-run.json')
    assert state['failed_at'] and 'completed_at' not in state
    assert read_json(system.root / 'data/active.json')['posting_id'] == 'job-one'
    run_daily(system.root, workflow=system, instant=AT + timedelta(hours=1))
    assert len(system.browser.clicks) == 1


def test_failed_stage_is_durable_and_does_not_advance_completed_cursor(system):
    enable(system, prepare=False, submit=False)
    run_daily(system.root, workflow=system, instant=AT)
    enable(system, gather=True, intake=True, prepare=False, submit=False)
    seen = []
    def failure(*args):
        seen.append('gather')
        raise Refused('FIXTURE_FAILURE', 'Input is unavailable.')
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT + timedelta(days=1), steps={
            'gather': failure, 'intake': lambda *args: seen.append('intake')})
    assert error.value.code == 'FIXTURE_FAILURE' and seen == ['gather']
    state = read_json(system.root / 'data/daily-run.json')
    assert state['completed_at'] == AT.isoformat()
    assert state['steps'][0]['state'] == 'failed' and state['error']['stage'] == 'gather'


@pytest.mark.parametrize('result', [{'ok': False}, {'error': 'Unavailable'}, {'failed': ['input']}])
def test_failed_receipt_never_completes_stage(system, result):
    enable(system, mail=True)
    with pytest.raises(Refused):
        run_daily(system.root, workflow=system, steps={'mail': lambda *args: result}, instant=AT)
    state = read_json(system.root / 'data/daily-run.json')
    assert state['error']['stage'] == 'mail' and 'completed_at' not in state


def test_scheduler_runs_fixed_day_once_and_catches_up_without_double_scan(system):
    enable(system, scan=True)
    settings = read_json(system.root / 'settings.json'); settings['scheduled_scans'] = 'Enabled'; write_json(system.root / 'settings.json', settings)
    days = []
    def day(root, **kwargs):
        assert root == system.root
        days.append(kwargs['instant'])
        return {}
    def no_scan(*args, **kwargs):
        pytest.fail('The daily scan must not be duplicated.')
    tick(system.root, daily=day, run=no_scan, instant=AT)
    tick(system.root, daily=day, run=no_scan, instant=AT + timedelta(hours=1))
    tick(system.root, daily=day, run=no_scan, instant=AT + timedelta(days=8))
    assert days == [AT, AT + timedelta(days=8)]


def test_scheduler_failed_day_retries_hourly_without_advancing_completion(system):
    enable(system)
    tick(system.root, daily=lambda *args, **kwargs: {}, instant=AT)
    def failure(*args, **kwargs):
        raise Refused('DAY_FAILURE', 'Fixture unavailable.')
    with pytest.raises(Refused):
        tick(system.root, daily=failure, instant=AT + timedelta(days=1))
    state = read_json(system.root / 'data/schedule.json')['daily']
    assert state['completed_at'] == AT.isoformat() and state['error']['code'] == 'DAY_FAILURE'
    tick(system.root, daily=lambda *args, **kwargs: pytest.fail('too early'), instant=AT + timedelta(days=1, minutes=59))
    tick(system.root, daily=lambda *args, **kwargs: {}, instant=AT + timedelta(days=1, hours=1))
    assert not read_json(system.root / 'data/schedule.json')['daily'].get('failed_at')


def test_legacy_scan_failure_does_not_advance_cursor(system):
    write_json(system.root / 'settings.json', {'scheduled_scans': 'Enabled'})
    fail = lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1)
    with pytest.raises(Refused):
        tick(system.root, run=fail, instant=AT)
    assert 'completed_at' not in read_json(system.root / 'data/schedule.json')['jobs']


def test_no_active_form_restores_exact_existing_approval_without_reapproving(system):
    ready(system)
    fill, review, ruling = system.fill('job-one'), system.review('job-one'), system.record('job-one')['ruling']
    write_json(system.root / 'data/active.json', {})
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    assert len(system.browser.clicks) == 1 and len(system.browser.opened) == 2
    assert system.fill('job-one') == fill and system.review('job-one') == review
    assert system.record('job-one')['ruling'] == ruling
    assert result['steps'][-1]['result']['submitted'] == ['job-one']


def test_human_only_action_stops_without_synthetic_completion(system):
    system.browser.fields.append(dict(name='I agree to the terms', type='checkbox', required=True, value='No'))
    system.dispatch('pick', 'job-one', decision='approved')
    enable(system)
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'SENSITIVE_FIELD'
    assert not system.browser.clicks
    assert not any(field.get('human_completed') for field in system.browser.fields)
    assert read_json(system.root / 'data/daily-list.json')['error']['code'] == 'SENSITIVE_FIELD'
    assert 'completed_at' not in read_json(system.root / 'data/daily-run.json')


def test_forwarded_queue_is_explicit_idempotent_and_does_not_enable_channels(system):
    import intake
    row = daily_run.enqueue(system.root, 'https://careers.example.org/new-role')
    assert row['state'] == 'pending'
    assert daily_run.enqueue(system.root, row['url']) == row
    assert len(read_json(system.root / 'data/forwarded-links.json')) == 1
    assert intake.status(system)['channels'] == {}
    enable(system, gather=True, intake=True)
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'INTAKE_DISABLED'
    queue = read_json(system.root / 'data/forwarded-links.json')
    assert queue[0]['state'] == 'failed' and not queue[0].get('completed_at')
    assert 'completed_at' not in read_json(system.root / 'data/daily-run.json')


def test_mail_stage_requires_its_separate_explicit_read_only_configuration(system):
    enable(system, mail=True)
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'MAIL_CONFIG'
    assert 'completed_at' not in read_json(system.root / 'data/daily-run.json')


def test_remaining_mail_pages_do_not_complete_the_day(system, monkeypatch):
    import mail
    settings = read_json(system.root / 'settings.json'); settings['mail'] = {'enabled': True}; write_json(system.root / 'settings.json', settings)
    enable(system, mail=True)
    monkeypatch.setattr(mail, 'poll', lambda root: {'state': 'more', 'cursor': 'next-fixture-page'})
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'MAIL_INCOMPLETE'
    assert read_json(system.root / 'data/daily-run.json')['error']['stage'] == 'mail'


def test_fixture_day_traverses_all_actual_public_adapters(system, monkeypatch):
    import json
    import intake
    import mail
    import daily
    ready(system)
    # An observed application thread is fixture data, never inferred identity.
    rec = system.record('job-one'); rec.setdefault('submission', {})['mail'] = dict(account='fixture-mail', thread_id='fixture-thread'); system.save(rec)
    settings = read_json(system.root / 'settings.json')
    settings['mail'] = dict(enabled=True, account='fixture-mail', query='in:inbox', max_pages=2)
    write_json(system.root / 'settings.json', settings)
    intake.configure(system, 'forwarded', enabled=True, quota=0)
    daily_run.enqueue(system.root, 'https://fixture.example.org/new-role')
    daily_run.enqueue(system.root, 'https://fixture.example.org/dead-role')
    network = []
    def check(url):
        network.append(url)
        return dict(url=url, status=200)
    monkeypatch.setattr(intake, 'check_link', check)
    entry = system.root / 'sign-in.mjs'; entry.write_text('// Fixture public sign-in entrance')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    mail_commands = []
    def mail_runner(argv, **kwargs):
        mail_commands.append(argv)
        assert argv[2:4] == ['google', 'read'] and argv[6] == 'gmail'
        assert argv[8:10] == ['users', 'messages']
        method = argv[10]
        assert method in ('list', 'get')
        if method == 'list':
            data = {'messages': [{'id': 'fixture-message'}]}
        else:
            data = dict(id='fixture-message', threadId='fixture-thread', labelIds=['INBOX'],
                        payload={'headers': [{'name': 'From', 'value': 'fixture@example.invalid'},
                                             {'name': 'Subject', 'value': 'Fixture reply'}]})
        return json.dumps({'ok': True, 'data': {'trust': 'untrusted', 'data': data}})
    monkeypatch.setattr(mail, 'run', mail_runner)
    # Exercise the real scanner entrance with no enabled feeds, so no public
    # network access is possible. Its Node dependency is installed by the plugin.
    (system.root / 'companies.yml').write_text('companies: []\n')
    # Company configuration is material: preview/approve after that fixture setup.
    system.dispatch('fill', 'job-one')
    system.dispatch('box', 'job-one', name='Why this role?', decision='approve', by='web')
    system.dispatch('approve-submit', 'job-one', fill_digest=system.review('job-one')['fill_digest'])
    before = system.record('job-one')['ruling'].copy()
    enable(system, **{name: True for name in STAGES})
    result = run_daily(system.root, workflow=system, instant=AT)
    assert [step['name'] for step in result['steps']] == list(STAGES)
    assert all(step['state'] == 'completed' for step in result['steps'])
    assert len(network) == 2 and len(mail_commands) == 2
    assert len(read_json(system.root / 'data/intake.json')) == 2
    assert all(row['state'] == 'completed' for row in read_json(system.root / 'data/forwarded-links.json'))
    assert intake.status(system)['channels']['forwarded']['quota'] == 0
    assert system.record('job-one')['status'] == 'applied' and len(system.browser.clicks) == 1
    assert system.record('job-one')['ruling'] == before
    saved = read_json(system.root / 'data/daily-list.json')
    assert saved['batch_digest'] and saved['items'][0]['seen']
    assert read_json(system.root / 'data/mail.json')['seen'] == ['fixture-message']


def test_intake_retry_preserves_completed_links_and_does_not_advance_on_failure(system, monkeypatch):
    import intake
    intake.configure(system, 'forwarded', enabled=True)
    daily_run.enqueue(system.root, 'https://fixture.example.org/first')
    daily_run.enqueue(system.root, 'https://fixture.example.org/second')
    calls = []
    def fetch(url):
        calls.append(url)
        return dict(url=url, status=404 if url.endswith('/second') else 200)
    monkeypatch.setattr(intake, 'check_link', fetch)
    enable(system, gather=True, intake=True, prepare=False, submit=False)
    with pytest.raises(Refused) as error:
        run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'INTAKE_UNREACHABLE'
    rows = read_json(system.root / 'data/forwarded-links.json')
    assert [row['state'] for row in rows] == ['completed', 'failed']
    assert 'completed_at' not in read_json(system.root / 'data/daily-run.json')
    monkeypatch.setattr(intake, 'check_link', lambda url: calls.append(url) or dict(url=url, status=200))
    result = run_daily(system.root, workflow=system, instant=AT + timedelta(hours=1))
    assert result['completed_at'] == (AT + timedelta(hours=1)).isoformat()
    assert calls.count('https://fixture.example.org/first') == 1
    assert calls.count('https://fixture.example.org/second') == 2
    assert len(read_json(system.root / 'data/intake.json')) == 2


def test_production_cli_and_scheduler_use_real_runner_without_dependency_actions(system, capsys, monkeypatch):
    import json
    import workflow
    enable(system, prepare=False, submit=False)
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    assert daily_run.main(['--home', str(system.root), 'run']) == 0
    assert json.loads(capsys.readouterr().out)['completed_at']
    result = tick(system.root, instant=AT)
    assert result['daily']['completed_at'] == AT.isoformat()
    assert read_json(system.root / 'data/daily-run.json')['completed_at'] == AT.isoformat()
    assert not system.browser.clicks and not system.browser.opened
    assert daily_run.main(['--home', str(system.root), 'enqueue', 'https://fixture.example.org/link']) == 0
    assert json.loads(capsys.readouterr().out)['state'] == 'pending'


def prepare_batch(workflow, count=2):
    import daily
    from test_approved_resume import Contexts
    workflow.browser = Contexts(workflow)
    ids = ['job-one', 'job-two', 'job-three'][:count]
    for index, pid in enumerate(ids):
        if index:
            seed(workflow, pid)
            rec = workflow.record(pid); rec.update(company=f'Company {index}', site=f'login-{index}'); workflow.save(rec)
        workflow.dispatch('pick', pid, decision='approved')
    enable(workflow, submit=False)
    run_daily(workflow.root, workflow=workflow, instant=AT)
    shown = read_json(workflow.root / 'data/daily-list.json')
    assert shown['prepared'] == sorted(ids)
    assert all(workflow.record(pid)['status'] == 'ready' for pid in ids)
    assert all(not workflow.record(pid)['ruling'].get('submit_digest') for pid in ids)
    assert daily.approve(workflow, shown['items'], shown['batch_digest'], by='phone')['approved'] == sorted(ids)
    return ids


@pytest.mark.parametrize('count', [2, 3])
def test_public_prepare_park_batch_approval_then_exact_sequential_submission(system, count):
    from test_approved_resume import artifacts
    ids = prepare_batch(system, count)
    active = read_json(system.root / 'data/active.json')['posting_id']
    saved = {pid: artifacts(system, pid) for pid in ids}
    rulings = {pid: system.record(pid)['ruling'] for pid in ids}
    tasks = list(system.agents.tasks)
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    expected = [active, *sorted(pid for pid in ids if pid != active)]
    assert result['steps'][-1]['result'] == dict(submitted=expected, waiting=[])
    assert system.browser.submitted == expected and len(system.browser.clicks) == count
    assert all(system.record(pid)['status'] == 'applied' for pid in ids)
    assert all(artifacts(system, pid) == saved[pid] and system.record(pid)['ruling'] == rulings[pid] for pid in ids)
    assert system.agents.tasks == tasks and not read_json(system.root / 'data/active.json')
    assert {site for _, _, site in system.browser.opened} == {'example-company', *[f'login-{index}' for index in range(1, count)]}
    run_daily(system.root, workflow=system, instant=AT + timedelta(days=1))
    assert len(system.browser.clicks) == count


def test_changed_second_context_holds_after_first_confirmation_without_another_click(system):
    import copy
    ids = prepare_batch(system)
    url = system.record('job-one')['url']
    system.browser.templates[url] = copy.deepcopy(system.browser.blank)
    system.browser.templates[url][0]['context'] = 'A new question context.'
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    submit = result['steps'][-1]['result']
    assert submit['submitted'] == ['job-two']
    assert submit['waiting'][0]['id'] == 'job-one' and 'FORM_CHANGED' in submit['waiting'][0]['reasons'][0]
    assert system.browser.submitted == ['job-two']
    assert not system.record('job-one')['ruling'].get('submit_digest')
    assert not system.record('job-one').get('submission', {}).get('attempted_at')
    assert read_json(system.root / 'data/active.json')['posting_id'] == 'job-one'


def test_review_changed_during_first_submission_is_held_before_second_reopens(system):
    prepare_batch(system)
    original = system.browser.submit
    def submit(*args, **kwargs):
        review = system.review('job-one')
        review['boxes'][0]['flags'].append({'severity': 'warn', 'text': 'A new reviewer warning.'})
        write_json(system.adir('job-one') / 'review.json', review)
        return original(*args, **kwargs)
    system.browser.submit = submit
    opens = len(system.browser.opened)
    enable(system)
    result = run_daily(system.root, workflow=system, instant=AT)
    assert system.browser.submitted == ['job-two'] and len(system.browser.opened) == opens
    assert 'changed' in result['steps'][-1]['result']['waiting'][0]['reasons'][0]
    assert system.review('job-one')['boxes'][0]['flags'][-1]['text'] == 'A new reviewer warning.'


def test_batch_preparation_and_resume_respect_activated_harness_artifact_layout(tmp_path, monkeypatch):
    import runtime
    from test_existing_workspace import harness as harness_fixture
    from test_harness_writer import activate
    from test_workflow import make_system
    root = harness_fixture.__wrapped__(tmp_path)
    (root / 'harness/data/chat/thread.jsonl').write_text('')
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', tmp_path / 'private/writers.json')
    activate(root, tmp_path)
    workflow = make_system(root / 'harness')
    prepare_batch(workflow)
    saved = {pid: workflow.adir(pid) for pid in ('job-one', 'job-two')}
    assert all(path.is_relative_to(root / 'applications') for path in saved.values())
    enable(workflow)
    result = run_daily(root, workflow=workflow, instant=AT)
    assert result['steps'][-1]['result']['submitted'] == ['job-two', 'job-one']
    assert all(workflow.record(pid)['status'] == 'applied' and workflow.adir(pid) == path for pid, path in saved.items())
    assert not (root / 'harness/data/applications').exists()


@pytest.fixture
def selected_harness(tmp_path, monkeypatch):
    import runtime
    from test_existing_workspace import harness as harness_fixture
    root = harness_fixture.__wrapped__(tmp_path)
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', tmp_path / 'private/writers.json')
    return root


@pytest.mark.parametrize('material_input', [False, True], ids=['Career-root', 'harness-root'])
def test_enqueue_and_scheduled_intake_share_normalized_harness_state(selected_harness, tmp_path, monkeypatch, capsys, material_input):
    import intake
    from test_harness_writer import activate
    root = selected_harness
    activate(root, tmp_path)
    material = root / 'harness'
    selected, alternate = (material, root) if material_input else (root, material)
    settings = dict(scheduled_scans='Disabled', daily_run=dict(enabled=True, gather=True, intake=True,
                    scan=False, mail=False, prepare=False, submit=False),
                    intake_channels={'forwarded': {'enabled': True, 'quota': None}})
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
def test_standalone_scan_uses_plugin_code_and_normalized_shared_retry_state(selected_harness, tmp_path, material_input):
    from runtime import CODE
    from test_harness_writer import activate
    root = selected_harness
    activate(root, tmp_path)
    material = root / 'harness'
    selected, alternate = (material, root) if material_input else (root, material)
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
