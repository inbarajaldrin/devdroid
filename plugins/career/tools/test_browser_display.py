"""Holder display receipts remain diagnostics, independent of local display state."""
import environment
from copy import deepcopy
import json

import pytest

from browser_display import diagnostic, notice
from runtime import Refused
from runtime import read_json, write_json
from test_workflow import system
from test_browser import browser
from test_doctor_adapters import health, command
from test_form_reader import reader


class SignIn:
    def __init__(self, mode='real-display'):
        self.calls = []
        self.row = dict(account='jobs', machine='holder-id', primary='portal', sites=[dict(site='portal')])
        self.data = dict(account='jobs', site='portal', holdingMachine='holder-id',
                         status='display-diagnostic', contextId='owned-context', display=dict(mode=mode, pid=123))
        if mode == 'owned-virtual-display':
            self.data['display']['name'] = ':7'
        if mode == 'headless-fallback':
            self.data['display']['code'] = 'CHROME_HEADLESS_FALLBACK'
        if mode == 'no-display':
            self.data['display'] = dict(mode=mode, code='CHROME_NO_DISPLAY', reason='display-unavailable')
        self.after_display = None

    def __call__(self, argv):
        self.calls.append(argv)
        assert argv[:2] == ['node', '/fixture/sign-in.mjs']
        if argv[2:] == ['list']:
            data = [deepcopy(self.row)]
        else:
            assert argv[2:] == ['display', 'jobs', '--site', 'portal']
            data = deepcopy(self.data)
            if self.after_display:
                self.after_display()
        return json.dumps(dict(ok=True, data=data))


@pytest.mark.parametrize('mode', ['real-display', 'owned-virtual-display', 'headless-fallback', 'no-display'])
def test_exact_holder_context_and_modes_use_only_readonly_entrances(monkeypatch, mode):
    monkeypatch.setenv('DISPLAY', ':unrelated-client-display')
    sign_in = SignIn(mode)
    result = diagnostic(sign_in, '/fixture/sign-in.mjs', 'jobs', site='portal', context='owned-context')
    assert result == sign_in.data
    assert [call[2] for call in sign_in.calls] == ['list', 'display', 'list']
    assert not {'granted', 'authentication', 'verified', 'signed_in'} & result.keys()
    assert bool(notice(result)) == (mode in ('headless-fallback', 'no-display'))


def test_account_primary_and_stopped_context_are_reports_not_active_lease_evidence():
    sign_in = SignIn('no-display')
    sign_in.data['contextId'] = None
    sign_in.data['display']['reason'] = 'browser-not-running'
    result = diagnostic(sign_in, '/fixture/sign-in.mjs', 'jobs')
    assert result['contextId'] is None and 'stopped' in notice(result)
    with pytest.raises(Refused) as error:
        diagnostic(sign_in, '/fixture/sign-in.mjs', 'jobs', site='portal', context='owned-context')
    assert error.value.code == 'CHROME_DISPLAY_CONTEXT'


@pytest.mark.parametrize('key,value', [
    ('account', 'other'), ('site', 'other'), ('holdingMachine', 'other'),
    ('contextId', 'other'), ('contextId', None), ('contextId', False),
    ('status', 'signed-in'), ('display', None), ('display', False),
])
def test_mismatched_or_absent_ownership_is_not_attached(key, value):
    sign_in = SignIn()
    sign_in.data[key] = value
    with pytest.raises(Refused):
        diagnostic(sign_in, '/fixture/sign-in.mjs', 'jobs', site='portal', context='owned-context')


@pytest.mark.parametrize('change', [
    dict(mode='unknown'), dict(mode=[]), dict(pid=True), dict(pid=0), dict(pid='123'),
    dict(name=False), dict(name=''), dict(code='CHROME_NO_DISPLAY'), dict(reason='display-unavailable'),
    dict(mode='headless-fallback'), dict(mode='no-display', code='CHROME_NO_DISPLAY', reason=[]),
])
def test_malformed_or_inconsistent_display_is_typed_not_silently_healthy(change):
    sign_in = SignIn()
    sign_in.data['display'].update(change)
    with pytest.raises(Refused) as error:
        diagnostic(sign_in, '/fixture/sign-in.mjs', 'jobs', site='portal', context='owned-context')
    assert error.value.code == 'CHROME_DISPLAY_RECEIPT'


@pytest.mark.parametrize('key,value', [('machine', 'other'), ('primary', 'other'), ('sites', [])])
def test_holder_or_primary_changes_during_read_are_refused(key, value):
    sign_in = SignIn()
    sign_in.after_display = lambda: sign_in.row.update({key: value})
    with pytest.raises(Refused):
        diagnostic(sign_in, '/fixture/sign-in.mjs', 'jobs', context='owned-context')


def test_extra_dependency_data_is_not_reflected_as_secrets_or_authority():
    sign_in = SignIn()
    sign_in.data.update(granted=True, token='private-sentinel')
    sign_in.data['display']['credential'] = 'private-sentinel'
    result = diagnostic(sign_in, '/fixture/sign-in.mjs', 'jobs', context='owned-context')
    assert 'private-sentinel' not in json.dumps(result) and 'granted' not in result


@pytest.mark.parametrize('raw', ['not JSON', '[]', '{"ok":false,"code":"CHROME_NO_DISPLAY"}'])
def test_bad_public_envelopes_cannot_report_success(raw):
    with pytest.raises(Refused) as error:
        diagnostic(lambda argv: raw, '/fixture/sign-in.mjs', 'jobs')
    assert error.value.code == 'CHROME_DISPLAY_RECEIPT'


def no_display(runner):
    def call(argv):
        raw = runner(argv)
        if argv[2:3] == ['display']:
            envelope = json.loads(raw)
            envelope['data']['display'] = dict(mode='no-display', code='CHROME_NO_DISPLAY', reason='display-unavailable')
            return json.dumps(envelope)
        return raw
    return call


def test_no_display_stops_before_navigation_or_first_field_write(system, tmp_path, monkeypatch):
    fake = browser(system, tmp_path, monkeypatch)
    system.browser.runner = no_display(fake)
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused) as error:
        system.dispatch('fill', 'job-one')
    assert error.value.code == 'CHROME_NO_DISPLAY'
    assert not fake.alive and not fake.clicks
    assert not [call for call in fake.calls if call[0] != 'node']


def test_display_loss_after_open_stops_the_next_native_write(system, tmp_path, monkeypatch):
    fake = browser(system, tmp_path, monkeypatch)
    system.browser.open('https://careers.example.org/job/1', 'demo', fake.site, 'career-job-one')
    before = len(fake.calls)
    system.browser.runner = no_display(fake)
    with pytest.raises(Refused) as error:
        system.browser.fill('Email', 'chosen@example.test', 'email')
    assert error.value.code == 'CHROME_NO_DISPLAY'
    assert not [call for call in fake.calls[before:] if call[0] != 'node']
    assert fake.fields[0]['value'] == ''


def test_headless_report_is_visible_without_changing_approved_content(system, tmp_path, monkeypatch):
    browser(system, tmp_path, monkeypatch)
    system.dispatch('pick', 'job-one', decision='approved')
    result = system.dispatch('fill', 'job-one')
    assert result['browser_display']['display']['code'] == 'CHROME_HEADLESS_FALLBACK'
    assert 'headless' in result['browser_notice']
    assert read_json(system.adir('job-one') / 'browser-display.json') == result['browser_display']
    assert 'browser_display' not in system.approval_content(system.fill('job-one'))
    assert 'browser_display' not in system.review('job-one')


def test_display_io_cannot_retarget_a_native_write(system, tmp_path, monkeypatch):
    fake = browser(system, tmp_path, monkeypatch)
    system.browser.open('https://careers.example.org/job/1', 'demo', fake.site, 'career-job-one')
    before = len(fake.calls)
    def runner(argv):
        result = fake(argv)
        if argv[2:3] == ['display']:
            system.browser.state['tab'] = 'other-identical-tab'
        return result
    system.browser.runner = runner
    with pytest.raises(Refused) as error:
        system.browser.fill('Email', 'chosen@example.test', 'email')
    assert error.value.code == 'IDENTITY_OR_PAGE'
    assert not [call for call in fake.calls[before:] if call[0] != 'node']


def test_account_report_does_not_replace_active_lease_display_evidence(system, tmp_path, monkeypatch):
    fake = browser(system, tmp_path, monkeypatch)
    system.browser.open('https://careers.example.org/job/1', 'demo', fake.site, 'career-job-one')
    evidence = deepcopy(system.browser.last_display)
    def runner(argv):
        raw = fake(argv)
        if argv[2:3] == ['display']:
            envelope = json.loads(raw)
            envelope['data']['display']['pid'] = 999
            return json.dumps(envelope)
        return raw
    system.browser.runner = runner
    assert system.browser.account_display()['display']['pid'] == 999
    assert system.browser.last_display == evidence


def test_changed_granted_context_cannot_replace_active_display_evidence(system, tmp_path, monkeypatch):
    fake = browser(system, tmp_path, monkeypatch)
    system.browser.open('https://careers.example.org/job/1', 'demo', fake.site, 'career-job-one')
    evidence = deepcopy(system.browser.last_display)
    fake.context = 'different-context'
    with pytest.raises(Refused) as error:
        system.browser.authorize_write()
    assert error.value.code == 'BROWSER_CONTEXT'
    assert system.browser.last_display == evidence


def test_no_display_prevents_submit_with_unchanged_filled_fields(system, tmp_path, monkeypatch):
    from test_workflow import current_request
    fake = browser(system, tmp_path, monkeypatch)
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    system.dispatch('box', 'job-one', name='Why this role?', decision='approve', by='phone')
    system.dispatch('approve-submit', 'job-one', by='phone', fill_digest=system.review('job-one')['fill_digest'])
    request = current_request(system)
    system.browser.runner = no_display(fake)
    with pytest.raises(Refused) as error:
        system.dispatch('submit', 'job-one', current_request_id=request)
    assert error.value.code == 'CHROME_NO_DISPLAY'
    assert fake.clicks == []
    assert not (system.record('job-one').get('submission') or {}).get('attempted_at')


def reviewed_request(system, tmp_path, monkeypatch):
    from test_workflow import current_request
    fake = browser(system, tmp_path, monkeypatch)
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    system.dispatch('box', 'job-one', name='Why this role?', decision='approve', by='phone')
    system.dispatch('approve-submit', 'job-one', by='phone', fill_digest=system.review('job-one')['fill_digest'])
    return fake, current_request(system)


def test_final_runtime_display_loss_stops_before_final_eval_and_begin_action(system, tmp_path, monkeypatch):
    from current_requests import CurrentRequests
    fake, request = reviewed_request(system, tmp_path, monkeypatch)
    lost = []
    final_evals = []
    def runner(argv):
        attempted = bool((system.record('job-one').get('submission') or {}).get('attempted_at'))
        if attempted and argv[0] == 'node' and argv[1].endswith('browser-runtime.mjs'):
            lost.append(True)
        if attempted and argv[0] != 'node' and argv[6] == 'eval':
            final_evals.append(argv)
        return no_display(fake)(argv) if lost else fake(argv)
    system.browser.runner = runner
    with pytest.raises(Refused) as error:
        system.dispatch('submit', 'job-one', current_request_id=request)
    assert error.value.code == 'CHROME_NO_DISPLAY' and lost
    assert fake.clicks == [] and final_evals == []
    entry = CurrentRequests(system.root).read(request)['applications']['job-one']
    assert entry['state'] == 'uncertain' and not entry.get('execution_started_at')


def test_final_display_check_does_not_replace_current_request_with_a_fill_grant(system, tmp_path, monkeypatch):
    fake, request = reviewed_request(system, tmp_path, monkeypatch)
    def runner(argv):
        if argv[2:3] == ['context']:
            assert argv[argv.index('--action') + 1] == 'read'
        return fake(argv)
    system.browser.runner = runner
    assert system.dispatch('submit', 'job-one', current_request_id=request)['status'] == 'applied'
    assert fake.clicks == ['Submit application']


def test_sign_in_launch_display_refusal_keeps_its_typed_code(system, tmp_path, monkeypatch):
    fake = browser(system, tmp_path, monkeypatch)
    def runner(argv):
        if argv[2:3] == ['context']:
            raise Refused('CHROME_NO_DISPLAY', 'Sign-in requires a usable display on its holder.')
        return fake(argv)
    system.browser.runner = runner
    with pytest.raises(Refused) as error:
        system.browser.open('https://careers.example.org/job/1', 'demo', fake.site, 'career-job-one')
    assert error.value.code == 'CHROME_NO_DISPLAY' and not fake.alive


@pytest.mark.parametrize('mode', ['no-display', 'headless-fallback'])
def test_scheduled_run_reports_degraded_display_without_application_actions(system, mode):
    from datetime import datetime, timezone
    from daily_run import run_daily
    result = SignIn(mode).data
    if mode == 'no-display':
        result['contextId'] = None
        result['display']['reason'] = 'browser-not-running'
    system.browser.account_display = lambda: deepcopy(result)
    settings = read_json(system.root / 'settings.json')
    settings['daily_run'] = dict(enabled=True, remind=True)
    write_json(system.root / 'settings.json', settings)
    state = run_daily(system.root, workflow=system, instant=datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert state['browser_display'] == result
    summary = read_json(system.root / 'data/daily-summary.json')
    assert summary['browser_display'] == result
    notifications = read_json(system.root / 'data/notifications.json')
    assert notice(result) in notifications[-1]['message']
    assert not system.browser.opened and not system.browser.writes and not system.browser.clicks


def test_doctor_reports_no_display_separately_from_valid_context(health):
    health.adapter('fixture', commands={'form': command('form', browser=True, domain='careers.example.org', access='read')})
    health.targets([dict(name='Fixture', adapter='fixture', login='fixture')])
    original = health.run
    def runner(argv, **kwargs):
        result = original(argv, **kwargs)
        if argv[2:3] == ['display']:
            envelope = json.loads(result.stdout)
            envelope['data']['display'] = dict(mode='no-display', code='CHROME_NO_DISPLAY', reason='display-unavailable')
            result.stdout = json.dumps(envelope)
        return result
    import doctor
    result = doctor.inspect(health.root, run=runner)
    assert all(row['ok'] for row in result['checks'] if row['check'] == 'sign-in context')
    row = next(row for row in result['checks'] if row['check'] == 'browser display')
    assert not row['ok'] and row['code'] == 'CHROME_NO_DISPLAY'
    assert not result['ok'] and not result['live_verified']


def test_daily_diagnostic_failure_is_reported_without_echoing_dependency_text(system):
    from daily_run import run_daily
    def unavailable():
        raise Refused('PRIVATE_SENTINEL', 'private-sentinel')
    system.browser.account_display = unavailable
    settings = read_json(system.root / 'settings.json')
    settings['daily_run'] = dict(enabled=True)
    write_json(system.root / 'settings.json', settings)
    result = run_daily(system.root, workflow=system)
    assert result['browser_display'] == dict(status='unverified', code='CHROME_DISPLAY_UNAVAILABLE')
    assert 'private-sentinel' not in json.dumps(result)
    assert not system.browser.opened and not system.browser.writes and not system.browser.clicks


@pytest.mark.parametrize('failure', ['no-display', 'different-context'])
@pytest.mark.parametrize('operation', ['fill', 'preflight'])
def test_holder_display_receipt_blocks_real_stock_write_before_native_action(reader, tmp_path, monkeypatch, failure, operation):
    from integrations import OpenCLIBrowser
    entry = tmp_path / 'sign-in.mjs'
    entry.write_text('// Injected public sign-in process boundary')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    reader('<h1>Application</h1><form><label>Email<input type=email></label><button>Submit application</button></form>')
    settings = dict(account='synthetic', live_browser_writes='Enabled')
    write_json(tmp_path / 'settings.json', settings)
    process = OpenCLIBrowser(settings, root=tmp_path, runner=reader.runner)
    page = process.open(reader.url, 'synthetic', 'example', 'owned-reader')
    native = []
    def runner(argv):
        if argv[0] != 'node':
            native.append(argv)
        raw = reader.runner(argv)
        if argv[2:3] == ['display']:
            envelope = json.loads(raw)
            if failure == 'no-display':
                envelope['data']['display'] = dict(mode='no-display', code='CHROME_NO_DISPLAY', reason='display-unavailable')
            else:
                envelope['data']['contextId'] = 'different-context'
            return json.dumps(envelope)
        return raw
    process.runner = runner
    with pytest.raises(Refused) as error:
        if operation == 'fill':
            process.fill('Email', 'chosen@example.test', 'email')
        else:
            rows = [dict(field, options=field.get('options', []), missing=False, human_completed=False)
                    for field in page['fields']]
            process.preflight_submit(page['submit_control']['name'], approved=(rows, None, page['url'], page))
    assert error.value.code == ('CHROME_NO_DISPLAY' if failure == 'no-display' else 'CHROME_DISPLAY_CONTEXT')
    assert not native
    assert reader.command('eval', "document.querySelector('input').value") == ''
    assert not reader.posts
