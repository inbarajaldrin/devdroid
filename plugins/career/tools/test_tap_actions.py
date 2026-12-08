"""Tap/CLI entrances use the real request ledger with isolated coordinator delivery."""
if __package__:
    from . import environment
else:
    import environment

import json
from pathlib import Path

import pytest

import career
from current_requests import CurrentRequests
import daily
import integrations
from runtime import Refused, read_json, write_json
import serve
import tap_actions
from test_daily import filled
from test_workflow import api, seed, system


class Dispatch:
    def __init__(self, workflow, *, accepted=True):
        self.workflow, self.accepted, self.calls = workflow, accepted, []

    def __call__(self, event, payload, *, current_request_id):
        request = CurrentRequests(self.workflow.root).read(current_request_id)
        assert payload['ids'] == list(request['applications'])
        assert payload['intent'] == request['intent']
        if request['intent'] == 'submit':
            for pid in payload['ids']:
                CurrentRequests(self.workflow.root).validate(self.workflow, current_request_id, pid)
        else:
            assert all(self.workflow.record(pid)['status'] == 'approved' for pid in payload['ids'])
        self.calls.append((event, payload, current_request_id))
        return dict(ok=self.accepted, state='queued' if self.accepted else 'delivery_failed')


def settings(system, **values):
    write_json(system.root / 'settings.json', {**read_json(system.root / 'settings.json'), **values})


def test_today_picks_only_named_applications_and_immediately_dispatches_fill_request(system):
    seed(system, 'job-two'); seed(system, 'job-three')
    dispatch = Dispatch(system)
    result = tap_actions.today(system, ['job-one', 'job-two'], by='phone', dispatcher=dispatch)
    request = CurrentRequests(system.root).read(result['request_id'])
    assert result['state'] == 'queued' and result['mode'] == 'two_tap'
    assert request['intent'] == 'fill' and request['by'] == 'phone'
    assert list(request['applications']) == ['job-one', 'job-two']
    assert system.record('job-three')['status'] == 'new'
    assert len(dispatch.calls) == 1 and dispatch.calls[0][0] == 'apply-request'
    assert not system.browser.opened and not system.browser.clicks
    with pytest.raises(Refused): CurrentRequests(system.root).validate(system, result['request_id'], 'job-one')


@pytest.mark.parametrize('ids', [None, [], ['job-one', 'job-one'], ['job-one', 'missing']])
def test_invalid_selection_never_dispatches_or_partially_picks(system, ids):
    dispatch = Dispatch(system)
    with pytest.raises(Refused): tap_actions.today(system, ids, dispatcher=dispatch)
    assert system.record('job-one')['status'] == 'new' and not dispatch.calls
    assert not (system.root / '.private/current-requests').exists()


@pytest.mark.parametrize('action', ['today', 'daily', 'single'])
def test_agent_cannot_mint_a_current_request(system, action):
    dispatch = Dispatch(system)
    with pytest.raises(Refused) as error:
        if action == 'today': tap_actions.today(system, ['job-one'], by='agent', dispatcher=dispatch)
        elif action == 'daily': tap_actions.submit(system, [], None, by='agent', dispatcher=dispatch)
        else: tap_actions.single(system, 'job-one', 'anything', by='agent', dispatcher=dispatch)
    assert error.value.code == 'CURRENT_REQUEST_REQUIRED' and not dispatch.calls


@pytest.mark.parametrize('seen,plan', [(None, False), (None, True), ('current', False)])
def test_one_tap_needs_the_tap_screen_token_not_an_answer_plan(system, seen, plan):
    settings(system, review_mode='one_tap')
    if plan: write_json(system.adir('job-one') / 'plan.json', {'approved_content': {}, 'material_digest': 'missing'})
    shown = tap_actions.preview(system, ['job-one'])
    result = tap_actions.today(system, ['job-one'], seen=shown['seen'] if seen else None, dispatcher=Dispatch(system))
    assert result['state'] == 'queued' and result['mode'] == ('one_tap' if seen else 'two_tap')
    request = CurrentRequests(system.root).read(result['request_id'])
    assert request['intent'] == ('apply' if seen else 'fill')
    # Nothing is bound at the tap: the filled and reviewed form is bound later.
    assert not request['applications']['job-one'].get('fill_digest')


def plan(system):
    rec = system.record('job-one')
    content = system.approval_content(dict(url=rec['url'], complete=True,
        rows=[dict(name='Email', type='email', value='person@example.org')], submission_terms='Shown terms'))
    write_json(system.adir('job-one') / 'plan.json', dict(approved_content=content,
        material_digest=system.material_digest(rec)))
    return content


def test_one_tap_with_a_displayed_plan_still_binds_nothing_at_the_tap(system):
    settings(system, review_mode='one_tap')
    content = plan(system)
    shown = tap_actions.preview(system, ['job-one'])
    assert shown['items'][0]['approved_content'] == content
    result = tap_actions.today(system, ['job-one'], seen=shown['seen'], dispatcher=Dispatch(system))
    request = CurrentRequests(system.root).read(result['request_id'])
    # A shown plan is a guide only; the request is bound to the reviewed fill later.
    assert request['intent'] == 'apply' and 'approved_content' not in request['applications']['job-one']
    assert result['mode'] == 'one_tap' and result['state'] == 'queued'


@pytest.mark.parametrize('change', ['plan', 'material', 'mode'])
def test_changed_today_preview_refuses_without_dispatch(system, change):
    settings(system, review_mode='one_tap'); plan(system)
    shown = tap_actions.preview(system, ['job-one'])
    if change == 'plan':
        saved = read_json(system.adir('job-one') / 'plan.json')
        saved['approved_content']['rows'][0]['value'] = 'different@example.org'
        write_json(system.adir('job-one') / 'plan.json', saved)
    elif change == 'material': (system.root / 'resume.txt').write_text('Changed fixture resume')
    else: settings(system, review_mode='two_tap')
    dispatch = Dispatch(system)
    with pytest.raises(Refused) as error: tap_actions.today(system, ['job-one'], seen=shown['seen'], dispatcher=dispatch)
    assert error.value.code == 'STALE_APPROVAL' and not dispatch.calls
    assert system.record('job-one')['status'] == 'new'


def test_daily_current_submit_issues_exact_postdecision_snapshots_and_dispatches(system):
    filled(system); seed(system, 'job-two'); filled(system, 'job-two')
    shown = daily.preview(system, ['job-one', 'job-two'])
    dispatch = Dispatch(system)
    result = daily.submit(system, [dict(id=item['id'], seen=item['seen']) for item in shown['items']],
                          shown['batch_digest'], dispatcher=dispatch)
    request = CurrentRequests(system.root).read(result['request_id'])
    assert request['intent'] == 'submit' and dispatch.calls[0][0] == 'submit-request'
    assert all(entry['state'] == 'pending' for entry in request['applications'].values())
    assert not system.browser.clicks


def test_stale_daily_preview_never_creates_request_or_dispatches(system):
    filled(system)
    shown = daily.preview(system, ['job-one'])
    (system.root / 'resume.txt').write_text('Changed fixture material')
    dispatch = Dispatch(system)
    with pytest.raises(Refused) as error:
        tap_actions.submit(system, [dict(id='job-one', seen=shown['items'][0]['seen'])], shown['batch_digest'], dispatcher=dispatch)
    assert error.value.code == 'STALE_APPROVAL' and not dispatch.calls
    assert not (system.root / '.private/current-requests').exists()


@pytest.mark.parametrize('field', ['fill_digest', 'seen'])
def test_single_preview_staleness_is_checked_before_decisions(system, field):
    filled(system)
    doc = system.preview('job-one')
    kwargs = dict(fill_digest=doc['fill_digest'], seen=doc.get('seen'))
    kwargs[field] = 'stale'
    dispatch = Dispatch(system)
    with pytest.raises(Refused) as error: tap_actions.single(system, 'job-one', dispatcher=dispatch, **kwargs)
    assert error.value.code == 'STALE_APPROVAL' and not dispatch.calls


def test_delivery_failure_holds_request_and_never_automatically_retries(system):
    dispatch = Dispatch(system, accepted=False)
    result = tap_actions.today(system, ['job-one'], dispatcher=dispatch)
    assert result['state'] == 'delivery_failed' and len(dispatch.calls) == 1
    request = CurrentRequests(system.root).read(result['request_id'])
    assert request['applications']['job-one']['state'] == 'held'


@pytest.mark.parametrize('error', [Refused('OFFLINE', 'Fixture transport refused'), OSError('Fixture connection failed')])
def test_delivery_exception_leaves_a_held_request_receipt(system, error):
    calls = []
    def dispatch(*args, **kwargs):
        calls.append(kwargs['current_request_id'])
        raise error
    result = tap_actions.today(system, ['job-one'], dispatcher=dispatch)
    assert len(calls) == 1 and result['state'] == 'delivery_failed'
    assert CurrentRequests(system.root).read(calls[0])['applications']['job-one']['state'] == 'held'


def test_failed_pick_cancels_every_entry_before_coordinator_delivery(system, monkeypatch):
    seed(system, 'job-two')
    original = system.dispatch
    def pick(action, pid, **kwargs):
        if pid == 'job-two': raise Refused('BUSY', 'Fixture application busy')
        return original(action, pid, **kwargs)
    monkeypatch.setattr(system, 'dispatch', pick)
    dispatch = Dispatch(system)
    with pytest.raises(Refused): tap_actions.today(system, ['job-one', 'job-two'], dispatcher=dispatch)
    latest = read_json(system.root / '.private/current-requests/latest.json')
    request = CurrentRequests(system.root).read(latest['job-one'])
    assert all(entry['state'] == 'cancelled' for entry in request['applications'].values())
    assert not dispatch.calls


@pytest.mark.parametrize('choice,code', [({'enabled': False}, 'ROLE_DISABLED'), ({}, 'ROLE_INCOMPLETE')])
def test_no_silent_provider_when_coordinator_disabled_or_incomplete(system, choice, code):
    settings(system, roles={'coordinator': choice})
    with pytest.raises(Refused) as error: tap_actions.today(system, ['job-one'])
    assert error.value.code == code
    assert system.record('job-one')['status'] == 'new'
    assert not (system.root / '.private/current-requests').exists()
    assert tap_actions.today(system, ['job-one'], dispatcher=Dispatch(system))['state'] == 'queued'


def test_default_dispatch_uses_real_orchestrator_and_named_agent_transport(system, tmp_path, monkeypatch):
    settings(system, roles={'coordinator': {'app': 'codex', 'model': 'fixture-model', 'reasoning_effort': 'high'}},
             coordinator='fixture-tap-coordinator')
    ask = tmp_path / 'ask.py'; ask.write_text('# fixture transport')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        prompt = Path(argv[argv.index('--prompt-file') + 1]).read_text()
        assert 'apply-request' in prompt and 'current_request_id' in prompt
        assert argv[argv.index('--name') + 1] == 'fixture-tap-coordinator'
        write_json(argv[argv.index('--metadata') + 1], {'threadId': 'fixture-thread'})
        write_json(argv[argv.index('--outcome') + 1], {'version': 1, 'kind': 'accepted'})
        return ''
    monkeypatch.setattr(integrations, 'run', run)
    result = tap_actions.today(system, ['job-one'])
    assert result['state'] == 'queued' and len(calls) == 1
    assert read_json(system.root / '.private/coordinator.json')['session'] == 'fixture-thread'


def test_http_today_is_authenticated_and_rulings_do_not_dispatch(system, api, monkeypatch):
    dispatch = Dispatch(system)
    monkeypatch.setattr(serve.Handler, 'action_dispatcher', dispatch)
    assert api('GET', '/today?ids=job-one', token='wrong')[0] == 401
    shown = api('GET', '/today?ids=job-one')[1]
    assert api('POST', '/today/apply', {'ids':['job-one']}, token='wrong')[0] == 401
    assert api('POST', '/postings/job-one/ruling', {'decision':'approved', 'by':'web'})[0] == 200
    assert not dispatch.calls and not (system.root / '.private/current-requests').exists()
    # Pick changed the preview, so the earlier token must be refused.
    assert api('POST', '/today/apply', {'ids':['job-one'], 'seen':shown['seen']})[0] == 409
    status, result = api('POST', '/today/apply', {'ids':['job-one'], 'by':'phone'})
    assert status == 202 and result['state'] == 'queued'
    assert CurrentRequests(system.root).read(result['request_id'])['by'] == 'phone'


@pytest.mark.parametrize('route', ['daily', 'single'])
def test_http_current_submit_routes_dispatch_matching_exact_request(system, api, monkeypatch, route):
    filled(system)
    dispatch = Dispatch(system); monkeypatch.setattr(serve.Handler, 'action_dispatcher', dispatch)
    if route == 'daily':
        shown = api('GET', '/daily?ids=job-one')[1]
        payload = dict(items=[dict(id='job-one', seen=shown['items'][0]['seen'])], batch_digest=shown['batch_digest'], by='phone')
        path = '/daily/submit'
    else:
        shown = api('GET', '/postings/job-one/preview')[1]
        payload = dict(fill_digest=shown['fill_digest'], seen=shown.get('seen'), by='phone')
        path = '/postings/job-one/approve-submit'
    assert api('POST', path, payload, token='wrong')[0] == 401
    status, result = api('POST', path, payload)
    assert status == 202 and result['state'] == 'queued'
    assert len(dispatch.calls) == 1 and dispatch.calls[0][0] == 'submit-request'


def test_cli_submit_requires_person_tty_then_uses_same_current_request(system, monkeypatch, capsys):
    filled(system)
    import workflow
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    monkeypatch.setattr('sys.stdin.isatty', lambda: False)
    dispatch = Dispatch(system)
    with pytest.raises(Refused) as error: career.main(['--home', str(system.root), 'submit', 'job-one'], action_dispatcher=dispatch)
    assert error.value.code == 'CURRENT_REQUEST_REQUIRED' and not dispatch.calls
    capsys.readouterr()
    monkeypatch.setattr('sys.stdin.isatty', lambda: True)
    monkeypatch.setattr('builtins.input', lambda prompt: 'yes')
    assert career.main(['--home', str(system.root), 'submit', 'job-one'], action_dispatcher=dispatch) == 0
    assert len(dispatch.calls) == 1
    assert CurrentRequests(system.root).read(dispatch.calls[0][2])['by'] == 'terminal-person'
    assert not system.browser.clicks


def test_cli_daily_submit_uses_displayed_preview_and_person_current_request(system, tmp_path, monkeypatch, capsys):
    filled(system)
    shown = daily.preview(system, ['job-one'])
    path = tmp_path / 'shown.json'; write_json(path, shown)
    import workflow
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    monkeypatch.setattr('sys.stdin.isatty', lambda: True)
    def confirm(prompt):
        assert 'job-one' in capsys.readouterr().out
        return 'yes'
    monkeypatch.setattr('builtins.input', confirm)
    dispatch = Dispatch(system)
    assert career.main(['--home', str(system.root), 'daily', 'submit', '--preview-file', str(path)],
                       action_dispatcher=dispatch) == 0
    assert dispatch.calls[0][0] == 'submit-request'
    request = CurrentRequests(system.root).read(dispatch.calls[0][2])
    assert request['by'] == 'terminal-person' and request['intent'] == 'submit'
