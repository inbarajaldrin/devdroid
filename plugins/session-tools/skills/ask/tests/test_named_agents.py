"""Persistent agents use the public /ask entrance, with fake CLIs and app-server only."""
if __package__:
    from . import environment
else:
    import environment
import io
import json
import subprocess
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from test_ask import ask, codex

SID = '11111111-1111-4111-8111-11111111beef'


def test_claude_start_names_a_background_session_and_acknowledges_its_inbox(tmp_path):
    prompt = tmp_path / 'prompt'
    prompt.write_text('literal `$HOME`\n$(input)')
    metadata, typed = tmp_path/'metadata', tmp_path/'outcome'
    row = {'sessionId': SID, 'name': 'worker', 'messagingSocketPath': '/fake/inbox'}
    with patch('sys.argv', ['ask.py', '--start', '--name', 'worker', '--cwd', str(tmp_path),
                            '--raw', '--prompt-file', str(prompt), '--metadata', str(metadata),
                            '--outcome', str(typed), '--permission-mode', 'plan', '--allowed-tools', 'Read']), \
         patch.object(ask.uuid, 'uuid4', return_value=SID), \
         patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='backgrounded · 11111111 (idle)', stderr='')) as launch, \
         patch.object(ask, 'session_inbox', return_value=row), \
         patch.object(ask, 'native_self_identity', return_value=None), \
         patch.object(ask, 'direct_socket_send', return_value=(True, 'accepted')) as send, \
         patch.dict(ask.os.environ, {'CLAUDE_CODE_SESSION_ID': 'parent'}), redirect_stdout(io.StringIO()):
        ask.main()
    argv = launch.call_args.args[0]
    assert argv == ['claude', '--bg', '--session-id', SID, '--name', 'worker',
                    '--permission-mode', 'plan', '--allowedTools', 'Read']
    assert 'CLAUDE_CODE_SESSION_ID' not in launch.call_args.kwargs['env']
    assert launch.call_args.kwargs['stdin'] == subprocess.DEVNULL
    send.assert_called_once_with('/fake/inbox', prompt.read_text())
    assert json.loads(metadata.read_text()) == {'sessionId': SID, 'name': 'worker', 'status': 'accepted'}
    assert json.loads(typed.read_text())['kind'] == 'accepted'


def test_claude_launch_or_inbox_failure_never_claims_acceptance(tmp_path):
    for code, inbox, acknowledged in [(17, None, False), (0, None, False), (0, {'messagingSocketPath':'/fake'}, False)]:
        typed = tmp_path/'outcome'
        with patch('sys.argv', ['ask.py', '--start', '--name', 'worker', '--raw', '--message', 'input',
                                '--startup-timeout', '0.001', '--outcome', str(typed)]), \
             patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=code, stdout='', stderr='fixture failure')), \
             patch.object(ask, 'session_inbox', return_value=inbox), \
             patch.object(ask, 'native_self_identity', return_value=None), \
             patch.object(ask, 'direct_socket_send', return_value=(acknowledged, 'fixture failure')) as send:
            with pytest.raises(SystemExit):
                ask.main()
        outcome = json.loads(typed.read_text())
        assert outcome['kind'] == ('unknown' if inbox else 'not-delivered')
        assert send.call_count == int(bool(inbox))


class Server:
    def __init__(self, root, fail_name=False):
        self.socket_path = root/'fake.sock'
        self.calls = []
        self.fail_name = fail_name

    def request(self, method, params):
        self.calls.append((method, params))
        if method == 'thread/list':
            return {'data':[{'id':SID, 'name':'previous', 'cwd':'/work/folder', 'status':{'type':'idle'}}]}
        if method == 'thread/start':
            return {'thread':{'id':SID}}
        if method == 'thread/name/set':
            if self.fail_name:
                raise codex.RequestError(method, {'code':-32600, 'message':'cannot save name'})
            return {}
        if method == 'turn/start':
            return {'turn':{'id':'turn', 'status':'inProgress'}}
        raise AssertionError(method)

    def close(self):
        pass


def test_claude_start_without_a_name_saves_no_name(tmp_path):
    row = {'sessionId': SID, 'messagingSocketPath': '/fake/inbox'}
    with patch('sys.argv', ['ask.py', '--start', '--cwd', str(tmp_path), '--raw', '--message', 'input',
                            '--metadata', str(tmp_path/'metadata')]), \
         patch.object(ask.uuid, 'uuid4', return_value=SID), \
         patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='backgrounded · 11111111 (idle)', stderr='')) as launch, \
         patch.object(ask, 'session_inbox', return_value=row), \
         patch.object(ask, 'native_self_identity', return_value=None), \
         patch.object(ask, 'direct_socket_send', return_value=(True, 'accepted')), redirect_stdout(io.StringIO()):
        ask.main()
    assert '--name' not in launch.call_args.args[0]
    assert json.loads((tmp_path/'metadata').read_text())['name'] is None


def invoke_codex(tmp_path, flags, fail_name=False):
    server = Server(tmp_path, fail_name)
    output = io.StringIO()
    def backend(argv, **kwargs):
        assert argv[1] == str(ask.codex_helper_path())
        with patch('sys.argv', argv[1:]):
            codex.main()
        return SimpleNamespace(returncode=0)
    with ExitStack() as stack:
        stack.enter_context(patch('sys.argv', ['ask.py', '--codex', '--raw', *flags]))
        stack.enter_context(patch.object(ask, 'ensure_codex_daemon'))
        stack.enter_context(patch.object(ask.subprocess, 'run', side_effect=backend))
        stack.enter_context(patch.object(codex, 'connect_app_server', return_value=server))
        stack.enter_context(patch.object(codex, 'daemon_identity', return_value={}))
        stack.enter_context(patch.object(codex.socket, 'socket', side_effect=AssertionError('real socket forbidden')))
        stack.enter_context(redirect_stdout(output))
        with pytest.raises(SystemExit) as stop:
            ask.main()
        assert stop.value.code == 0
    return server, output.getvalue()


def test_codex_start_names_the_thread_before_any_work_and_preserves_receipts(tmp_path):
    metadata, typed = tmp_path/'metadata', tmp_path/'outcome'
    server, _ = invoke_codex(tmp_path, ['--start', '--name', 'worker', '--message', 'literal `$HOME`',
                                       '--no-wait', '--metadata', str(metadata), '--outcome', str(typed),
                                       '--sandbox', 'read-only', '--approval-policy', 'on-request'])
    assert [m for m, _ in server.calls] == ['thread/list','thread/start','thread/name/set','turn/start']
    assert server.calls[2][1] == {'threadId':SID, 'name':'worker'}
    assert server.calls[1][1]['sandbox'] == 'read-only'
    assert server.calls[3][1]['input'] == [{'type':'text','text':'literal `$HOME`'}]
    assert json.loads(metadata.read_text())['threadId'] == SID

    assert json.loads(typed.read_text())['kind'] == 'accepted'


def test_codex_name_failure_retains_id_and_never_submits_work(tmp_path):
    metadata = tmp_path/'metadata'
    with pytest.raises(codex.RequestError, match='cannot save name'):
        invoke_codex(tmp_path, ['--start','--name','worker','--message','input','--metadata',str(metadata)], fail_name=True)
    assert json.loads(metadata.read_text())['threadId'] == SID


@pytest.mark.parametrize('flags, expected', [
    (['--inspect'], {'threadId':SID,'name':'previous','cwd':'/work/folder','status':'idle','compactedAt':None}),
    (['--rename','worker'], {'threadId':SID,'name':'worker','previous':'previous'}),
])
def test_codex_inspect_and_rename_use_the_same_target_without_a_turn(tmp_path, flags, expected):
    server, output = invoke_codex(tmp_path, ['--session',SID,'--exact',*flags])
    assert json.loads(output) == expected
    assert not any(m in ('turn/start','thread/start','thread/resume') for m, _ in server.calls)


@pytest.mark.parametrize('codex_flag', [[], ['--codex']])
@pytest.mark.parametrize('flags', [['--name','worker'], ['--start','--name',' '], ['--start','--name','two\nlines'], ['--start','--session',SID]])
def test_invalid_start_arguments_refuse_before_any_harness_access(codex_flag, flags):
    with patch('sys.argv', ['ask.py',*codex_flag,*flags,'--message','input']), \
         patch.object(ask.subprocess, 'run', side_effect=AssertionError('real CLI forbidden')), \
         patch.object(ask, 'ensure_codex_daemon', side_effect=AssertionError('real daemon forbidden')):
        with pytest.raises(SystemExit):
            ask.main()


def test_claude_start_uses_the_launchers_actual_id_without_starting_a_copy(tmp_path):
    actual = '22222222-2222-4222-8222-222222222222'
    row = {'sessionId':actual,'name':'worker','messagingSocketPath':'/fake/inbox'}
    metadata = tmp_path/'metadata'
    with patch('sys.argv', ['ask.py','--start','--name','worker','--raw','--message','input','--metadata',str(metadata)]), \
         patch.object(ask.uuid, 'uuid4', return_value=SID), \
         patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=0,stdout='backgrounded · 22222222 (idle)',stderr='')) as launch, \
         patch.object(ask, 'native_roster', return_value=[row]), \
         patch.object(ask, 'session_inbox', side_effect=lambda sid: row if sid==actual else None), \
         patch.object(ask, 'direct_socket_send', return_value=(True,'accepted')) as send, redirect_stdout(io.StringIO()):
        ask.main()
    assert json.loads(metadata.read_text())['sessionId'] == actual
    assert launch.call_count == 1
    send.assert_called_once_with('/fake/inbox','input')


def test_one_shot_retains_its_explicit_session_id():
    with patch('sys.argv', ['ask.py','--start','--one-shot','--session',SID,'--message','input']), \
         patch.object(ask, 'claude_worker') as worker:
        ask.main()
    assert worker.call_args.args[0].session == SID


@pytest.mark.parametrize('ensure', [[], ['--ensure']])
def test_exact_unnamed_session_delivers_by_uuid_without_starting_another_agent(ensure):
    row = {'sessionId':SID,'name':None,'cwd':'/work/project','messagingSocketPath':'/fake/unnamed'}
    with patch('sys.argv', ['ask.py','--exact','--session',SID,'--raw','--message','input',*ensure]), \
         patch.object(ask,'native_roster',return_value=[row]), \
         patch.object(ask,'session_continuation',return_value=row), \
         patch.object(ask,'session_inbox',return_value=row), \
         patch.object(ask,'_local_session_files',return_value=[row]), \
         patch.object(ask,'moved_away',return_value=None), \
         patch.object(ask,'native_self_identity',return_value=None), \
         patch.object(ask,'persistent_claude_worker') as start, \
         patch.object(ask,'direct_socket_send',return_value=(True,'accepted')) as send:
        ask.main()
    start.assert_not_called()
    send.assert_called_once_with('/fake/unnamed','input')


def test_missing_exact_uuid_never_reopens_a_session_named_with_that_uuid():
    other = {'sessionId':'22222222-2222-4222-8222-222222222222','name':SID,'cwd':'/work/other','messagingSocketPath':'/fake/other'}
    def reopen_missing(args, session_id, record):
        assert session_id == SID, 'the name collision must never select the other UUID'
        raise SystemExit('ERROR: exact session unavailable')
    with patch('sys.argv',['ask.py','--exact','--ensure','--session',SID,'--raw','--message','input']), \
         patch.object(ask,'native_roster',return_value=[other]), \
         patch.object(ask,'session_continuation',return_value=None), \
         patch.object(ask,'_local_session_files',return_value=[]), \
         patch.object(ask,'moved_away',return_value=None), \
         patch.object(ask,'session_inbox',return_value=None), \
         patch.object(ask,'_pid_alive',return_value=False), \
         patch.object(ask,'reopen_session',side_effect=reopen_missing) as reopen, \
         patch.object(ask,'native_self_identity',return_value=None), \
         patch.object(ask,'direct_socket_send',return_value=(True,'accepted')) as send:
        with pytest.raises(SystemExit,match='exact session unavailable'):
            ask.main()
    assert reopen.call_args.args[1] == SID
    send.assert_not_called()


def test_codex_start_without_a_name_saves_no_name(tmp_path):
    server, _ = invoke_codex(tmp_path, ['--start', '--message', 'input', '--no-wait',
                                       '--metadata', str(tmp_path/'metadata')])
    assert 'thread/name/set' not in [m for m, _ in server.calls]
