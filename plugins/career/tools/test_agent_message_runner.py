"""Inject only the stock /ask subprocess boundary, retaining real receipt handling."""
if __package__:
    from . import environment
else:
    import environment

import subprocess
from pathlib import Path

import pytest

import integrations
from integrations import Agents
from runtime import Refused, read_json, write_json
from test_company_workers import CLI, Harness, configured


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_subprocess_message_runner_drives_real_company_dispatch_and_session_reuse(tmp_path, monkeypatch, app):
    h = Harness(tmp_path, monkeypatch, app)
    cli, calls = CLI(app), []
    def runner(argv, **kwargs):
        assert kwargs == {'text': True, 'capture_output': True}
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, cli(argv), '')
    def forbidden(*args, **kwargs):
        raise AssertionError('The injected /ask boundary must not call the global dependency runner.')
    monkeypatch.setattr(integrations, 'run', forbidden)
    h.workers.agents = Agents(h.settings, tmp_path, message_runner=runner)
    first = h.dispatch()
    assert first['state'] == 'queued' and first['transport']['acceptance']['kind'] == 'accepted'
    h.finish(first)
    second = h.dispatch('role-b')
    assert second['state'] == 'queued' and len(calls) == 2
    assert cli.calls[0]['session'] == cli.calls[1]['session']
    assert '--start' in calls[0] and '--start' not in calls[1] and '--exact' in calls[1]
    assert read_json(h.workers._file('agents', first['scope']['company_key']))['session'] == cli.calls[0]['session']


def test_runner_nonzero_keeps_known_session_and_unknown_ack_without_replay(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    cli, calls = CLI('codex', 'ack_lost'), []
    def runner(argv, **kwargs):
        calls.append(argv)
        try:
            cli(argv)
        except Refused:
            pass
        return subprocess.CompletedProcess(argv, 1, '', 'private fixture diagnostics')
    h.workers.agents = Agents(h.settings, root=tmp_path, message_runner=runner)
    first = h.dispatch()
    assert first['state'] == 'uncertain'
    assert read_json(h.workers._file('companies', first['scope']['company_key']))['session'] == cli.calls[0]['session']
    assert h.dispatch() == first and len(calls) == 1
    assert 'private fixture diagnostics' not in str(first)


def test_message_runner_does_not_replace_task_transport(tmp_path, monkeypatch):
    settings = configured('claude')
    settings['agent_commands'] = {'claude': {'argv': ['claude', '-p', '--model', '{model}']}}
    calls = []
    def task_runner(argv, **kwargs):
        calls.append(argv)
        return '{}'
    def forbidden(*args, **kwargs):
        raise AssertionError('Task transport must not use message_runner.')
    monkeypatch.setattr(integrations, 'run', task_runner)
    assert Agents(settings, root=tmp_path, message_runner=forbidden).task('worker', {}) == {}
    assert len(calls) == 1 and calls[0][0] == 'claude'


def test_legacy_message_receipt_stays_two_keys_with_subprocess_runner(tmp_path, monkeypatch):
    settings = {'roles': {'coordinator': dict(app='codex', model='explicit-model', reasoning_effort='high')}}
    ask = tmp_path / 'ask.py'
    ask.write_text('# Fixture only, never launched.')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        assert argv[0] == 'python3' and '--codex' in argv
        assert Path(argv[argv.index('--prompt-file') + 1]).is_file()
        write_json(argv[argv.index('--metadata') + 1], {'threadId': '01a24804-0000-7000-8000-000000000001'})
        write_json(argv[argv.index('--outcome') + 1], {'version': 1, 'kind': 'accepted', 'code': 'TURN_ACCEPTED'})
        return subprocess.CompletedProcess(argv, 0, '', '')
    assert Agents(settings, root=tmp_path, message_runner=runner).message('fixture') == {'ok': True, 'state': 'queued'}
    assert len(calls) == 1
