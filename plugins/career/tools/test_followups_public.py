"""Public HTTP/CLI followups with production roles and the public Google CLI."""
import environment
import http.client
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import pty
import subprocess
import sys
import threading

import pytest

import career
import integrations
import serve
from roles import RoleCatalog
from runtime import Refused, read_json, write_json
from test_followups import app, message, source, public_google, FIXTURES, event


TOKEN = 'isolated-followup-person-token'


@pytest.fixture
def boundaries(app, public_google, monkeypatch):
    """Only agent execution and the SSH holder are fixtures, never decision logic."""
    agent_receipts = app.root / 'agent-public.jsonl'
    write_json(app.root / 'settings.json', {'roles': {'drafter': {'merged_into': 'reply-agent'},
        'worker': {'app': 'fixture', 'model': 'chosen-assessment', 'reasoning_effort': 'high'}},
        'agent_commands': {'fixture': {'argv': [sys.executable, str(FIXTURES / 'agent.py'),
            '--model', '{model}', '--effort', '{reasoning_effort}', '--receipt', str(agent_receipts)]}}})
    RoleCatalog(app.root).save('reply-agent', {'app': 'fixture', 'model': 'chosen-reply',
        'reasoning_effort': 'high', 'count': 2}, 'Use only known facts and the explicit mail observation.')
    google_runner = app.runner
    def run(argv, **kwargs):
        if argv[:2] == [sys.executable, str(FIXTURES / 'agent.py')]:
            result = subprocess.run(argv, input=kwargs.get('input'), cwd=kwargs.get('cwd'),
                                    text=True, capture_output=True, timeout=10)
            assert result.returncode == 0, result.stderr
            return result.stdout
        return google_runner(argv, **kwargs)
    monkeypatch.setattr(integrations, 'run', run)
    return agent_receipts


@pytest.fixture(params=[serve.Handler, serve.LinkPageHandler], ids=['native-listener', 'web-proxy-listener'])
def http_api(request, app, monkeypatch):
    handler = type('FollowupsFixtureHandler', (request.param,), {
        'token': TOKEN, 'files_root': app.root,
        'store': serve.Store(app.root / 'data/postings', app.root / 'data/applications'),
        'log_message': lambda *args: None, 'deliver': False})
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    worker = threading.Thread(target=lambda: server.serve_forever(poll_interval=.01), daemon=True)
    worker.start()
    def call(method, path, body=None, *, authenticated=True):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        headers = {'Authorization': 'Bearer ' + TOKEN} if authenticated else {}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        connection.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        return response.status, json.loads(raw) if raw else None
    yield call
    server.shutdown()
    server.server_close()
    worker.join(2)


def reply_input(observation, content='Tuesday afternoon works for me.'):
    return {'observation': observation, 'sender': 'avery@example.invalid',
            'recipients': {'to': ['recruiter@example.invalid'], 'cc': [], 'bcc': []},
            'subject': 'Re: Interview availability', 'content': content, 'attachments': []}


def plan_request(plan, nonce, **extra):
    return {'plan_id': plan['id'], 'displayed_digest': plan['digest'], 'request_nonce': nonce, **extra}


def checked(api, method, path, body=None):
    status, result = api(method, path, body)
    assert status == 200, result
    return result


def test_actual_http_read_roles_preview_request_and_public_google_send(app, boundaries, public_google, http_api):
    observation = checked(http_api, 'POST', '/web/api/followups/read', {'account': 'fixture-mail', 'message_id': 'incoming-1'})
    assert len(public_google()) == 1
    draft = checked(http_api, 'POST', '/web/api/followups/draft', {'observation': observation, 'instructions': 'Reply with my availability'})
    assert len(draft['results']) == 2
    assert [json.loads(line)['model'] for line in boundaries.read_text().splitlines()] == ['chosen-reply'] * 2
    plan = checked(http_api, 'POST', '/web/api/followups/preview-reply', reply_input(observation, draft['results'][0]['value']))
    assert len(public_google()) == 1 and not (app.directory / 'requests').exists()
    assert checked(http_api, 'GET', '/web/api/followups/plans/' + plan['id']) == plan
    issued = checked(http_api, 'POST', '/web/api/followups/request', plan_request(plan, 'web-tap-1'))
    assert issued['by'] == 'web' and len(public_google()) == 1
    done = checked(http_api, 'POST', '/web/api/followups/requests/' + issued['id'] + '/execute', {})
    assert done['state'] == 'completed' and len(public_google()) == 2
    assert checked(http_api, 'POST', '/web/api/followups/request', plan_request(plan, 'web-tap-1')) == done
    status, _ = http_api('POST', '/web/api/followups/requests/' + issued['id'] + '/execute', {})
    assert status == 409 and len(public_google()) == 2
    assert checked(http_api, 'GET', '/api/followups/requests/' + issued['id']) == done
    assert not (app.root / '.private/current-requests').exists()


@pytest.mark.parametrize('method,path', [
    ('POST', '/web/api/followups/read'), ('POST', '/api/followups/draft'),
    ('POST', '/api/followups/request'), ('POST', '/web/api/followups/requests/' + 'a' * 32 + '/execute'),
    ('GET', '/api/followups/plans/' + 'a' * 64), ('GET', '/web/api/followups/requests/' + 'a' * 32),
    ('POST', '/web/api/followups/assessment')])
def test_http_auth_precedes_payload_models_and_services(app, public_google, http_api, method, path):
    status, _ = http_api(method, path, {'bad': 'payload'}, authenticated=False)
    assert status == 401 and public_google() == []
    assert not app.directory.exists()


@pytest.mark.parametrize('operation', ['read', 'draft', 'request', 'execute', 'assessment', 'create-calendar'])
def test_get_cannot_read_mail_run_models_or_dispatch(app, public_google, http_api, operation):
    assert http_api('GET', '/web/api/followups/' + operation)[0] == 404
    assert public_google() == [] and not app.directory.exists()


def test_mount_origin_and_person_json_cannot_mint_authority(app, source, public_google, http_api):
    plan = checked(http_api, 'POST', '/api/followups/preview-reply', reply_input(source))
    for mount, by in [('/web/api', 'agent'), ('/api', 'terminal-person'), ('/web/api', 'phone'), ('/api', 'web')]:
        status, result = http_api('POST', mount + '/followups/request', plan_request(plan, 'forged', by=by))
        assert status == 409 and result['code'] == 'CURRENT_REQUEST_REQUIRED'
    assert not (app.directory / 'requests').exists()
    issued = checked(http_api, 'POST', '/api/followups/request', plan_request(plan, 'native-tap'))
    assert issued['by'] == 'phone'
    cancelled = checked(http_api, 'POST', '/api/followups/requests/' + issued['id'] + '/cancel', {})
    assert cancelled['state'] == 'cancelled' and public_google() == []


def test_http_stale_digest_missing_nonce_and_unknown_arguments_refuse_without_io(app, source, public_google, http_api):
    plan = checked(http_api, 'POST', '/web/api/followups/preview-reply', reply_input(source))
    data = plan_request(plan, 'stale')
    data['displayed_digest'] = '0' * 64
    assert http_api('POST', '/web/api/followups/request', data)[0] == 409
    assert http_api('POST', '/web/api/followups/request', {'plan_id': plan['id'], 'displayed_digest': plan['digest']})[0] == 400
    assert http_api('POST', '/web/api/followups/preview-reply', dict(reply_input(source), runner='untrusted'))[0] == 400
    assert public_google() == [] and not (app.directory / 'requests').exists()


def test_http_explicit_record_and_uncertain_send_stay_separate(app, message, boundaries, public_google, http_api, monkeypatch):
    observation = checked(http_api, 'POST', '/api/followups/record', {'account': 'fixture-mail', 'message': message})
    plan = checked(http_api, 'POST', '/api/followups/preview-reply', reply_input(observation))
    issued = checked(http_api, 'POST', '/api/followups/request', plan_request(plan, 'uncertain-tap'))
    assert public_google() == []
    monkeypatch.setenv('FOLLOWUP_FIXTURE_MODE', 'lost-reply')
    assert http_api('POST', '/api/followups/requests/' + issued['id'] + '/execute', {})[0] == 409
    assert checked(http_api, 'GET', '/api/followups/requests/' + issued['id'])['state'] == 'uncertain'
    assert http_api('POST', '/api/followups/request', plan_request(plan, 'different-tap'))[0] == 409
    assert len(public_google()) == 1


def test_http_assessment_q6_hold_never_runs_agent(app, source, boundaries, public_google, http_api):
    status, result = http_api('POST', '/api/followups/assessment', {'observation': source,
        'request': 'Help take assessment', 'context': {'captcha': True}})
    assert status == 409 and result['code'] == 'HUMAN_ONLY'
    assert public_google() == [] and not boundaries.exists()
    assert not (app.directory / 'assessments').exists()


def test_http_versioned_mail_choice_configures_auto_private_calendar_without_preview_execution(app, source, boundaries, public_google, http_api):
    from test_calendar_configuration import selected, CHOICE
    view = selected(app.root)
    query = '?revision=' + str(view['revision']) + '&step=mail'
    proposed = checked(http_api, 'GET', '/web/api/onboarding/proposal' + query)
    assert proposed['settings']['followups']['calendar']['by'] == 'web'
    assert proposed['settings']['followups']['calendar']['mode'] == CHOICE['mode']
    assert public_google() == []
    checked(http_api, 'POST', '/web/api/onboarding/configure', {'revision': view['revision'],
        'steps': ['mail'], 'digest': proposed['digest'], 'by': 'web'})
    settings_change = next(row for row in proposed['changes'] if row['path'] == 'settings.json')
    assert hashlib.sha256((app.root / 'settings.json').read_bytes()).hexdigest() == settings_change['sha256']
    plan = checked(http_api, 'POST', '/web/api/followups/preview-calendar', {'observation': source,
        'account': 'fixture-mail', 'calendar_id': 'private-fixture', 'event': event(), 'send_updates': 'none'})
    assert public_google() == []
    done = checked(http_api, 'POST', '/web/api/followups/create-calendar', {'plan_id': plan['id']})
    assert done['authority']['kind'] == 'calendar-preference' and len(public_google()) == 1
    assert http_api('POST', '/web/api/followups/create-calendar', {'plan_id': plan['id']})[0] == 409
    assert len(public_google()) == 1


def test_http_calendar_proposal_records_actual_native_mount(app, http_api):
    from test_calendar_configuration import selected
    view = selected(app.root)
    proposed = checked(http_api, 'GET', '/api/onboarding/proposal?revision=' + str(view['revision']) + '&step=mail&by=agent')
    assert proposed['settings']['followups']['calendar']['by'] == 'phone'


def test_http_other_device_needs_actual_origin_and_fresh_calendar_proposal(app, http_api):
    from test_calendar_configuration import selected
    from test_onboarding_apply import snapshot
    view = selected(app.root)
    query = '?revision=' + str(view['revision']) + '&step=mail'
    web_proposal = checked(http_api, 'GET', '/web/api/onboarding/proposal' + query)
    body = {'revision': view['revision'], 'steps': ['mail'], 'digest': web_proposal['digest']}
    before = snapshot(app.root)
    status, result = http_api('POST', '/api/onboarding/configure', dict(body, by='web'))
    assert status == 409 and result['code'] == 'PERSON_APPROVAL' and snapshot(app.root) == before
    status, result = http_api('POST', '/api/onboarding/configure', dict(body, by='phone'))
    assert status == 409 and result['code'] == 'ONBOARDING_STALE' and snapshot(app.root) == before
    phone_proposal = checked(http_api, 'GET', '/api/onboarding/proposal' + query)
    body['digest'] = phone_proposal['digest']
    assert checked(http_api, 'POST', '/api/onboarding/configure', body)['ok']
    assert read_json(app.root / 'settings.json')['followups']['calendar']['by'] == 'phone'


@pytest.mark.parametrize('operation,extra', [('review-mode', {'mode': 'one_tap'}), ('learning-window', {'window': 4})])
def test_onboarding_personal_switch_rejects_contradiction_before_state_write(app, http_api, operation, extra):
    import onboarding
    from test_onboarding_apply import snapshot
    view = onboarding.plan(app.root)
    before = snapshot(app.root)
    status, result = http_api('POST', '/api/onboarding/' + operation,
                             {'revision': view['revision'], 'by': 'agent', **extra})
    assert status == 409 and result['code'] == 'PERSON_APPROVAL' and snapshot(app.root) == before


def test_http_calendar_offer_current_request_and_assessment_handoff(app, source, boundaries, public_google, http_api):
    plan = checked(http_api, 'POST', '/web/api/followups/preview-calendar', {'observation': source,
        'account': 'fixture-mail', 'calendar_id': 'private-fixture', 'event': event(), 'send_updates': 'none'})
    assert public_google() == []
    assert http_api('POST', '/web/api/followups/create-calendar', {'plan_id': plan['id']})[0] == 409
    issued = checked(http_api, 'POST', '/web/api/followups/request', plan_request(plan, 'calendar-tap'))
    done = checked(http_api, 'POST', '/api/followups/requests/' + issued['id'] + '/execute', {})
    assert done['state'] == 'completed' and public_google()[0]['service'] == 'calendar'
    helped = checked(http_api, 'POST', '/api/followups/assessment', {'observation': source,
        'request': 'Help take this requested assessment', 'context': {'question': 'Explain binary search'}})
    record = checked(http_api, 'GET', '/web/api/followups/assessments/' + helped['tool_handoff']['request_id'])
    assert record['by'] == 'phone' and helped['state'] == 'completed'
    assert [json.loads(line)['model'] for line in boundaries.read_text().splitlines()] == ['chosen-assessment']
    assert len(public_google()) == 1


def cli(app, tmp_path, operation, *, data=None, extra=(), personal=False):
    argv = [sys.executable, str(Path(career.__file__)), '--home', str(app.root), 'followups', operation, *extra]
    if data is not None:
        path = tmp_path / ('input-' + operation + '.json')
        write_json(path, data)
        argv += ['--input-file', str(path)]
    if personal:
        master, slave = pty.openpty()
        try:
            process = subprocess.Popen(argv, stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            os.write(master, b'yes\n')
            out, err = process.communicate(timeout=20)
        finally:
            os.close(master)
            os.close(slave)
        result = subprocess.CompletedProcess(argv, process.returncode, out, err)
    else:
        result = subprocess.run(argv, input='', text=True, capture_output=True, timeout=20)
    if result.returncode == 0:
        return json.loads(result.stdout[result.stdout.index('{'):])
    return result


def test_actual_cli_read_draft_preview_personal_request_then_agent_executes_id(app, boundaries, public_google, tmp_path):
    observation = cli(app, tmp_path, 'read', data={'account': 'fixture-mail', 'message_id': 'incoming-1'})
    draft = cli(app, tmp_path, 'draft', data={'observation': observation, 'instructions': 'Reply from known facts'})
    assert len(draft['results']) == 2
    plan = cli(app, tmp_path, 'preview-reply', data=reply_input(observation, draft['results'][0]['value']))
    assert len(public_google()) == 1 and not (app.directory / 'requests').exists()
    assert cli(app, tmp_path, 'plan', extra=[plan['id']]) == plan
    argv = [plan['id'], '--digest', plan['digest'], '--request-nonce', 'terminal-action']
    refused = cli(app, tmp_path, 'request', extra=argv)
    assert refused.returncode == 1 and json.loads(refused.stderr.splitlines()[-1])['code'] == 'CURRENT_REQUEST_REQUIRED'
    assert not (app.directory / 'requests').exists()
    issued = cli(app, tmp_path, 'request', extra=argv, personal=True)
    assert issued['by'] == 'terminal-person' and len(public_google()) == 1
    done = cli(app, tmp_path, 'execute', extra=[issued['id']])
    assert done['state'] == 'completed' and len(public_google()) == 2
    assert cli(app, tmp_path, 'status', extra=[issued['id']]) == done
    assert cli(app, tmp_path, 'request', extra=argv, personal=True) == done
    assert len(public_google()) == 2
    assert not (app.root / '.private/current-requests').exists()


def test_cli_json_cannot_claim_person_and_assessment_requires_tty(app, source, boundaries, public_google, tmp_path):
    data = {'observation': source, 'request': 'Help take the assessment', 'context': {'question': 'Binary search'}}
    refused = cli(app, tmp_path, 'assessment', data=dict(data, by='phone'))
    assert refused.returncode == 1 and 'CURRENT_REQUEST_REQUIRED' in refused.stderr
    refused = cli(app, tmp_path, 'assessment', data=data)
    assert refused.returncode == 1 and not (app.directory / 'assessments').exists()
    helped = cli(app, tmp_path, 'assessment', data=data, personal=True)
    record = cli(app, tmp_path, 'assessment-request', extra=[helped['tool_handoff']['request_id']])
    assert record['by'] == 'terminal-person' and public_google() == []


def test_actual_cli_record_calendar_preview_and_personal_cancel(app, message, public_google, tmp_path):
    observation = cli(app, tmp_path, 'record', data={'account': 'fixture-mail', 'message': message})
    plan = cli(app, tmp_path, 'preview-calendar', data={'observation': observation, 'account': 'fixture-mail',
        'calendar_id': 'private-fixture', 'event': event(), 'send_updates': 'none'})
    assert cli(app, tmp_path, 'create-calendar', extra=[plan['id']]).returncode == 1
    issued = cli(app, tmp_path, 'request', extra=[plan['id'], '--digest', plan['digest'],
        '--request-nonce', 'cancel-terminal-action'], personal=True)
    assert cli(app, tmp_path, 'cancel', extra=[issued['id']]).returncode == 1
    cancelled = cli(app, tmp_path, 'cancel', extra=[issued['id']], personal=True)
    assert cancelled['state'] == 'cancelled'
    assert cli(app, tmp_path, 'execute', extra=[issued['id']]).returncode == 1
    assert public_google() == []


def test_actual_cli_proposal_records_terminal_person_from_versioned_calendar_choice(app):
    from test_calendar_configuration import selected
    view = selected(app.root)
    result = subprocess.run([sys.executable, str(Path(career.__file__)), '--home', str(app.root),
        'onboarding', 'proposal', '--revision', str(view['revision']), '--steps', 'mail'],
        input='', text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['settings']['followups']['calendar']['by'] == 'terminal-person'
