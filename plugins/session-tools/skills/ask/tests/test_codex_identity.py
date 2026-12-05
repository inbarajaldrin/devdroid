"""Inherited Claude markers cannot impersonate a Codex caller."""
if __package__:
    from . import environment
else:
    import environment
import json
import os
import sys
import time
from unittest.mock import patch

import shlex

import pytest
from test_ask import ask, codex


def write_program(path, body):
    """A fake program for a test: a /bin/sh entrance, since a #! line cannot hold a Python path with spaces."""
    source = path.with_name(path.name + '-body.py')
    source.write_text(body)
    path.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' ' + shlex.quote(str(source)) + ' "$@"\n')

THREAD = '00000000-0000-4000-8000-000000000010'
CLAUDE = '00000000-0000-4000-8000-000000000020'


@pytest.fixture
def inherited_caller(monkeypatch):
    for key in list(os.environ):
        if key.startswith(('CLAUDE_CODE_', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'ASK_')):
            monkeypatch.delenv(key)
    monkeypatch.setenv('CODEX_THREAD_ID', THREAD)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', CLAUDE)
    monkeypatch.setenv('CLAUDE_CODE_MESSAGING_SOCKET', '/fixture/stale-inbox')
    monkeypatch.setenv('CLAUDE_CODE_MESSAGING_TOKEN', 'stale-token')
    monkeypatch.setenv('CLAUDE_CODE_FUTURE_MARKER', 'inherited')
    codex.turn_watch.save_name(THREAD, 'worker')


def test_codex_whoami_and_claude_reply_address_ignore_inherited_session(inherited_caller, monkeypatch, capsys):
    # A shared display name must not select the inherited session's private socket.
    monkeypatch.setattr(ask, 'native_roster', lambda **kw: [
        {'sessionId': CLAUDE, 'name': 'worker', 'messagingSocketPath': '/fixture/recipient-inbox'}])
    with patch.object(sys, 'argv', ['ask.py', '--whoami']):
        ask.main()
    assert capsys.readouterr().out.strip() == 'worker'
    with patch.object(sys, 'argv', ['ask.py', '--session', CLAUDE, '--exact', '--message', 'hello']), \
         patch.object(ask, 'direct_socket_send', return_value=(True, 'fixture')) as send:
        ask.main()
    assert send.call_args.args == ('/fixture/recipient-inbox',
        f"[inter-agent message from 'worker' — reply with /ask --codex --session {THREAD} --exact]\n\nhello")
    assert not send.call_args.kwargs.get('token')


def test_codex_self_cannot_target_inherited_claude_session(inherited_caller, monkeypatch):
    monkeypatch.setattr(ask, 'native_roster', lambda **kw: [
        {'sessionId': CLAUDE, 'name': 'stale-coordinator', 'messagingSocketPath': '/fixture/stale-inbox'}])
    with patch.object(sys, 'argv', ['ask.py', '--self', '--message', 'hello']), \
         patch.object(ask, 'direct_socket_send', return_value=(True, 'fixture')) as send:
        with pytest.raises(SystemExit):
            ask.main()
    send.assert_not_called()


@pytest.mark.parametrize('launch', ['wrapper-start', 'transport-start', 'transport-restart'])
def test_codex_launch_strips_all_claude_markers(inherited_caller, tmp_path, monkeypatch, launch):
    captured = tmp_path / 'environment.json'
    binary = tmp_path / 'bin' / 'codex'
    binary.parent.mkdir()
    write_program(binary, ''
        'import json, os\n'
        'from pathlib import Path\n'
        'observed = {k: v for k, v in os.environ.items() if k.startswith("CLAUDE_CODE_") '
        'or k in ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "ASK_ASSIGNMENT_FILE", '
        '"TEXT_TARGET", "FIXTURE_ENV_OUTPUT", "PATH")}\n'
        'Path(os.environ["FIXTURE_ENV_OUTPUT"]).write_text(json.dumps(observed))\n')
    binary.chmod(0o755)
    monkeypatch.setenv('PATH', str(binary.parent) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('FIXTURE_ENV_OUTPUT', str(captured))
    monkeypatch.setenv('CLAUDECODE', '1')
    monkeypatch.setenv('ASK_ASSIGNMENT_FILE', str(tmp_path / 'assignment.json'))
    monkeypatch.setenv('TEXT_TARGET', 'stale-caller')
    if launch == 'wrapper-start':
        with patch.object(ask, '_codex_socket_alive', side_effect=[False, True]):
            ask.ensure_codex_daemon()
    else:
        monkeypatch.setattr(codex, 'resolve_codex_binary', lambda: str(binary))
        (codex.start_daemon if launch == 'transport-start' else codex.restart_daemon)()
    child = json.loads(captured.read_text())
    assert child == {'FIXTURE_ENV_OUTPUT': str(captured), 'PATH': os.environ['PATH']}
    assert os.environ['CLAUDE_CODE_SESSION_ID'] == CLAUDE


@pytest.mark.parametrize('mode', ['foreground', 'background', 'observed', 'persistent', 'reopen', 'relay'])
def test_claude_launched_by_codex_uses_its_own_identity(inherited_caller, tmp_path, monkeypatch, mode):
    captured = tmp_path / 'worker.json'
    script = ask.SKILL_DIR / 'scripts' / 'ask.py'
    binary = tmp_path / 'bin' / 'claude'
    binary.parent.mkdir()
    row = {'sessionId': CLAUDE, 'name': 'claude-worker', 'messagingSocketPath': '/fixture/worker-inbox'}
    write_program(binary, '' + '''
import json, os, subprocess, sys
from pathlib import Path
row = json.loads(os.environ['FIXTURE_WORKER_ROW'])
if sys.argv[1:] == ['agents', '--json']:
    print(json.dumps([row]))
    sys.exit(0)
inherited = {k: os.environ[k] for k in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID') if k in os.environ}
os.environ['CLAUDE_CODE_SESSION_ID'] = row['sessionId']
identity = subprocess.run([sys.executable, os.environ['FIXTURE_ASK'], '--whoami'], capture_output=True, text=True)
output = Path(os.environ['FIXTURE_WORKER_OUTPUT'])
temporary = output.with_suffix('.tmp')
temporary.write_text(json.dumps({'inherited': inherited, 'identity': identity.stdout.strip()}))
temporary.replace(output)
print(json.dumps({'type': 'result', 'session_id': row['sessionId']}))
''')
    binary.chmod(0o755)
    monkeypatch.setenv('PATH', str(binary.parent) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('CODEX_SESSION_ID', THREAD)
    monkeypatch.setenv('FIXTURE_WORKER_ROW', json.dumps(row))
    monkeypatch.setenv('FIXTURE_WORKER_OUTPUT', str(captured))
    monkeypatch.setenv('FIXTURE_ASK', str(script))
    monkeypatch.setattr(ask, 'native_roster', lambda **kw: [row])
    monkeypatch.setattr(ask, 'session_inbox', lambda sid: row if captured.exists() else None)
    monkeypatch.setattr(ask, 'session_last_settings', lambda sid: (str(tmp_path), None, None))
    monkeypatch.setattr(ask, 'session_process_running', lambda sid: False)
    monkeypatch.setattr(ask.uuid, 'uuid4', lambda: ask.uuid.UUID(CLAUDE))
    monkeypatch.setattr(ask, 'direct_socket_send', lambda *a, **kw: (True, 'fixture'))
    receipt = tmp_path / 'receipt.json'
    if mode == 'relay':
        ask.native_relay_send('peer', 'hello')
    else:
        flags = ['--start', '--one-shot']
        if mode == 'persistent':
            flags = ['--start']
        elif mode == 'reopen':
            flags = ['--session', CLAUDE, '--exact', '--ensure']
        elif mode in ('background', 'observed'):
            flags += ['--no-wait', '--output', str(tmp_path / 'output')]
            if mode == 'observed':
                flags += ['--worker-receipt', str(receipt)]
        with patch.object(sys, 'argv', ['ask.py', *flags, '--raw', '--message', 'work']):
            ask.main()
    deadline = time.monotonic() + 5
    while not captured.exists() or receipt.exists() and json.loads(receipt.read_text())['kind'] == 'started':
        assert time.monotonic() < deadline, 'fixture worker did not finish'
        time.sleep(0.01)
    assert json.loads(captured.read_text()) == {'inherited': {}, 'identity': 'claude-worker'}
