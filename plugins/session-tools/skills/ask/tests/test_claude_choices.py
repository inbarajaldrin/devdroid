"""Explicit Claude model and effort choices reach only fixture launches."""
if __package__:
    from . import environment
else:
    import environment

import io
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from test_ask import ask
from test_named_agents import SID


@pytest.mark.parametrize('one_shot', [False, True])
def test_first_start_passes_exact_model_and_reasoning_effort(tmp_path, one_shot):
    argv = ['ask.py', '--start', '--name', 'jobs-coordinator', '--cwd', str(tmp_path), '--raw',
            '--message', 'fixture event', '--model', 'fixture-model', '--effort', 'high']
    if one_shot:
        del argv[2:4]
        argv.append('--one-shot')
    with patch('sys.argv', argv), \
         patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='', stderr='')) as launch, \
         patch.object(ask, 'session_inbox', return_value={'sessionId': SID, 'messagingSocketPath': '/fixture'}), \
         patch.object(ask, 'direct_socket_send', return_value=(True, 'accepted')), \
         patch.object(ask, 'native_self_identity', return_value=None), redirect_stdout(io.StringIO()):
        ask.main()
    command = launch.call_args.args[0]
    assert command[command.index('--model') + 1] == 'fixture-model'
    assert command[command.index('--effort') + 1] == 'high'


@pytest.mark.parametrize('model,effort,expected', [
    ('fixture-chosen', 'max', 'fixture-chosen'),
    (None, None, 'fixture-saved'),
])
def test_reopen_prefers_explicit_model_and_passes_effort(tmp_path, model, effort, expected):
    args = SimpleNamespace(cwd=str(tmp_path), model=model, effort=effort, permission_mode=None, allowed_tools=[])
    row = {'sessionId': SID, 'name': 'jobs-coordinator', 'cwd': str(tmp_path)}
    opened = {**row, 'messagingSocketPath': '/fixture'}
    with patch.object(ask, 'moved_away', return_value=None), \
         patch.object(ask, 'session_last_settings', return_value=(str(tmp_path), 'plan', 'fixture-saved')), \
         patch.object(ask, 'session_process_running', return_value=False), \
         patch.object(ask, 'session_inbox', side_effect=[None, opened]), \
         patch.object(ask, 'set_job_state_aside', return_value='jobs-coordinator'), \
         patch.object(ask, 'carry_crons'), \
         patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='', stderr='')) as launch:
        assert ask.reopen_session(args, SID, row) == opened
    command = launch.call_args.args[0]
    assert command[command.index('--model') + 1] == expected
    assert command[command.index('--name') + 1] == 'jobs-coordinator'
    assert command[command.index('--resume') + 1] == SID
    assert ('--effort' in command) is bool(effort)
    if effort:
        assert command[command.index('--effort') + 1] == effort
