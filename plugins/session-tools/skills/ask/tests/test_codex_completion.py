"""Real /ask entry points and detached children; only agent services are faked."""
if __package__:
    from . import environment
else:
    import environment
import io
import json
import os
import select
import signal
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from test_ask import ask, codex

SID = '00000000-0000-4000-8000-000000000001'
CALLER = '00000000-0000-4000-8000-000000000002'
TURN = 'turn-one'


def event(method, **params):
    return {'method': method, 'params': {'threadId': SID, 'turnId': TURN, **params}}


def completed(status='completed', reason=None, reply='final reply'):
    return event('turn/completed', turn={'id': TURN, 'status': status,
                 'error': {'message': reason} if reason else None,
                 'items': [{'type': 'agentMessage', 'text': reply}]})


@pytest.fixture
def agents(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(('CLAUDE_CODE_', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'ASK_')):
            monkeypatch.delenv(key)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', CALLER)
    read_fd, write_fd = os.pipe()
    children, calls = [], []
    clock = SimpleNamespace(now=0)
    notices = tmp_path / 'notices.jsonl'
    requests = tmp_path / 'requests.jsonl'
    state = SimpleNamespace(status='idle', turn=None, name=None, pending=[], next_turn=TURN, immediate=None)
    row = {'sessionId': CALLER, 'name': 'coordinator', 'messagingSocketPath': '/fake/inbox'}
    monkeypatch.setattr(ask, 'native_roster', lambda host=None: [row])
    monkeypatch.setattr(ask, '_local_session_files', lambda: [row])
    monkeypatch.setattr(ask, 'ensure_codex_daemon', lambda: None)
    monkeypatch.setattr(codex, 'daemon_identity', lambda client: {})
    if hasattr(codex, 'turn_watch'):
        monkeypatch.setattr(codex.turn_watch, 'time', SimpleNamespace(
            monotonic=lambda: clock.now, time=lambda: 0, sleep=time.sleep))

    def inbox(sock, text, **kwargs):
        with notices.open('a') as stream:
            stream.write(json.dumps(text) + '\n')
        return True, 'fixture inbox'
    monkeypatch.setattr(ask, 'direct_socket_send', inbox)

    class Client:
        socket_path = tmp_path / 'fake.sock'
        def __init__(self):
            self.fd = os.dup(read_fd)
            self.sock = SimpleNamespace(settimeout=lambda timeout: None)
            self.pending = list(state.pending)
        def request(self, method, params):
            calls.append((method, params))
            with requests.open('a') as stream:
                stream.write(json.dumps([method, params]) + '\n')
            thread = {'id': SID, 'name': state.name, 'cwd': '/project/devdroid', 'status': {'type': state.status}}
            caller_thread = {'id': CALLER, 'name': 'coordinator', 'status': {'type': 'idle'}}
            if method == 'thread/list': return {'data': [thread, caller_thread]}
            if method in ('thread/start', 'thread/resume'):
                return {'thread': caller_thread if params.get('threadId') == CALLER else thread}
            if method == 'thread/name/set':
                state.name = params['name']
                return {}
            if method == 'turn/start':
                if params['threadId'] == CALLER:
                    inbox('/fake/codex', params['input'][0]['text'])
                    return {'turn': {'id': 'caller-turn', 'status': 'inProgress'}}
                state.status = 'active'
                state.turn = state.immediate or {'id': state.next_turn, 'status': 'inProgress'}
                return {'turn': state.turn}
            if method == 'thread/turns/list':
                turn = dict(state.turn) if state.turn else None
                if turn and params.get('itemsView') != 'full':
                    turn['items'] = []  # summary and notLoaded views omit the full answer
                return {'data': [turn] if turn else []}
            if method == 'turn/steer': return {'turnId': TURN}
            raise AssertionError(method)
        def poll_event(self, timeout):
            if self.pending: return self.pending.pop(0)
            if not select.select([self.fd], [], [], timeout)[0]: return None
            line = b''
            while not line.endswith(b'\n'):
                chunk = os.read(self.fd, 1)
                if not chunk: raise AssertionError('fake event pipe closed')
                line += chunk
            value = json.loads(line)
            clock.now = value.pop('_at', clock.now)
            if value.pop('_disconnect', False):
                state.turn = value.pop('_history')
                state.status = 'idle'
                raise codex.ProtocolError('fixture WebSocket disconnected')
            ack = value.pop('_ack', None)
            if ack: (tmp_path / ack).touch()
            return value or None
        def events(self):
            while True:
                value = self.poll_event(5)
                if value is not None: yield value
        def close(self):
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
    monkeypatch.setattr(codex, 'connect_app_server', lambda *a, **kw: Client())

    real_fork = os.fork
    def fork():
        pid = real_fork()
        if pid: children.append(pid)
        return pid
    monkeypatch.setattr(os, 'fork', fork)

    def cli(argv):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', [str(ask.SKILL_DIR / 'scripts/ask.py'), *argv]), \
             redirect_stdout(output), redirect_stderr(errors):
            try:
                ask.main()
            except SystemExit as error:
                assert error.code == 0
        return output.getvalue(), errors.getvalue()

    def process(argv, **kwargs):
        # Both helpers and callback delivery enter their production CLI parsers.
        target = Path(argv[1]).name
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', argv[1:]), \
             patch.dict(os.environ, kwargs.get('env', os.environ), clear=True), \
             redirect_stdout(output), redirect_stderr(errors):
            try:
                if target == 'send_to_codex_session.py': codex.main()
                elif target == 'ask.py': ask.main()
                else: raise AssertionError(f'not a fixture service: {argv}')
            except SystemExit as error:
                assert error.code == 0
        if not kwargs.get('capture_output'):
            print(output.getvalue(), end='')
            print(errors.getvalue(), end='', file=sys.stderr)
        return subprocess.CompletedProcess(argv, 0, output.getvalue(), errors.getvalue())
    monkeypatch.setattr(subprocess, 'run', process)

    def send(value, at=None):
        if at is not None: value = dict(value, _at=at)
        os.write(write_fd, (json.dumps(value) + '\n').encode())

    def synchronize(at):
        marker = 'ack-' + str(at)
        send({'_ack': marker}, at=at)
        deadline = time.monotonic() + 5
        while not (tmp_path / marker).exists():
            assert time.monotonic() < deadline
            select.select([], [], [], 0.01)

    def received(count):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            messages = [json.loads(line) for line in notices.read_text().splitlines()] if notices.exists() else []
            if len(messages) >= count: return messages
            # Wait for a checked condition, bounded to keep failures readable.
            select.select([], [], [], 0.01)
        logs = '\n'.join(p.read_text() for p in tmp_path.rglob('watch.log'))
        pytest.fail(f'missing notice {count}; watcher logs: {logs}')

    def reaped():
        for pid in list(children):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                found, status = os.waitpid(pid, os.WNOHANG)
                if found:
                    children.remove(pid)
                    assert status == 0
                    break
                select.select([], [], [], 0.01)
            else: pytest.fail('detached watcher did not exit')

    fixture = SimpleNamespace(cli=cli, send=send, received=received, reaped=reaped,
                              state=state, calls=calls, notices=notices, children=children,
                              output=tmp_path / 'reply.txt', requests=requests, synchronize=synchronize)
    yield fixture
    for pid in children:
        os.kill(pid, signal.SIGTERM)  # only children created by this fixture
        os.waitpid(pid, 0)
    for path in tmp_path.rglob('record.json'):
        record = json.loads(path.read_text())
        if record.get('state') == 'watching' and record.get('watcherPid'):
            try: os.kill(record['watcherPid'], signal.SIGTERM)
            except ProcessLookupError: pass
    os.close(read_fd)
    os.close(write_fd)


def launch(agents, *extra):
    return agents.cli(['--codex', '--start', '--name', 'career-update', '--message', 'work', '--no-wait', *extra])


def test_no_wait_start_and_send_report_once_and_steers_share_the_watcher(agents):
    launch(agents, '--output', str(agents.output))
    assert not agents.notices.exists()  # acceptance precedes completion
    assert len(agents.children) == 1
    agents.cli(['--codex', '--session', SID, '--steer', '--message', 'more', '--no-wait'])
    assert len(agents.children) == 1
    agents.send(event('item/completed', item={'type': 'agentMessage', 'text': 'commentary'}))
    agents.send(completed(reply='x' * 4200))
    message, = agents.received(1)
    assert message.startswith('[codex career-update] finished\n\n' + 'x' * 4000)
    full_path = message.split('full reply: ')[1].rstrip(']')
    assert Path(full_path).read_text() == 'x' * 4200
    assert agents.output.read_text() == 'x' * 4200
    agents.reaped()
    # A later body of work on the saved worker gets its own watcher and notice.
    agents.state.status = 'idle'
    agents.state.next_turn = 'turn-two'
    agents.cli(['--codex', '--session', SID, '--message', 'next', '--no-wait'])
    assert len(agents.children) == 1
    final = completed()
    final['params']['turnId'] = final['params']['turn']['id'] = 'turn-two'
    agents.send(final)
    assert agents.received(2) == [message, '[codex career-update] finished\n\nfinal reply']
    agents.reaped()


def test_retry_outage_reports_once_after_two_minutes_then_finishes(agents):
    launch(agents)
    retry = event('error', willRetry=True, error={'message': 'Reconnecting... stream disconnected',
                  'codexErrorInfo': {'responseStreamDisconnected': {'httpStatusCode': 503}}})
    agents.send({}, at=500)  # quiet work alone is not an outage
    agents.synchronize(500)
    assert not agents.notices.exists()
    agents.send(retry, at=500)
    agents.send(retry, at=619)
    agents.synchronize(619)
    assert not agents.notices.exists()
    # The fake clock crosses the threshold while there are no new error events.
    agents.send({}, at=620)
    warning, = agents.received(1)
    assert warning == "[codex career-update] can't reach the model (retrying since " + datetime.fromtimestamp(0).strftime('%H:%M') + ')'
    agents.send(retry, at=900)
    agents.send(completed(), at=901)
    assert agents.received(2) == [warning, '[codex career-update] finished\n\nfinal reply']
    agents.reaped()


@pytest.mark.parametrize('caller,disabled', [(True, True), (False, False)])
def test_silent_calls_still_record_the_final_reply(agents, monkeypatch, caller, disabled):
    if not caller: monkeypatch.delenv('CLAUDE_CODE_SESSION_ID')
    launch(agents, '--output', str(agents.output), *(['--no-notify'] if disabled else []))
    agents.send(completed())
    agents.reaped()
    assert agents.output.read_text() == 'final reply'
    assert not agents.notices.exists()


def test_named_codex_worker_signs_its_ask_messages_with_its_name(agents, monkeypatch):
    launch(agents)
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID')
    monkeypatch.setenv('CODEX_THREAD_ID', SID)
    agents.cli(['--session', 'coordinator', '--message', 'here is my answer'])
    message, = agents.received(1)
    assert "from 'career-update'" in message
    assert f'/ask --codex --session {SID} --exact' in message
    agents.send(completed())
    agents.reaped()


@pytest.mark.parametrize('status,reason', [('failed', 'quota exceeded'), ('failed', 'Unauthorized'),
                                        ('failed', 'model error'), ('interrupted', 'interrupted by the user')])
def test_turn_failure_notifies_with_the_reason(agents, status, reason):
    launch(agents)
    agents.send(completed(status, reason))
    notice, = agents.received(1)
    assert notice.startswith('[codex career-update] failed: ')
    assert reason in notice
    agents.reaped()


def test_await_attaches_without_input_and_records_the_final_reply(agents):
    agents.state.status = 'active'
    agents.state.turn = {'id': TURN, 'status': 'inProgress'}
    agents.state.pending = [completed()]
    output, _ = agents.cli(['--await', '--session', SID, '--output', str(agents.output)])
    assert output.strip() == 'final reply'
    assert agents.output.read_text() == 'final reply'
    assert not any(method.startswith('turn/') for method, _ in agents.calls)
    assert not agents.children


def test_detached_watcher_survives_the_dispatching_process_exiting(agents):
    pid = os.fork()
    if pid == 0:
        try:
            launch(agents)
        except BaseException:
            os._exit(1)
        os._exit(0)
    agents.reaped()  # the process that called /ask has exited
    agents.send(completed())
    assert agents.received(1) == ['[codex career-update] finished\n\nfinal reply']


@pytest.mark.parametrize('inherited_claude', [False, True])
@pytest.mark.parametrize('sender_flags', [[], ['--from', 'codex-coordinator']])
def test_codex_caller_receives_completion_through_ask_without_a_notice_loop(agents, monkeypatch, inherited_claude, sender_flags):
    if inherited_claude:
        starter = '00000000-0000-4000-8000-000000000003'
        monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', starter)
        monkeypatch.setattr(ask, 'native_roster', lambda host=None: [
            {'sessionId': starter, 'name': 'daemon-starter', 'messagingSocketPath': '/fake/stale-inbox'}])
    else:
        monkeypatch.delenv('CLAUDE_CODE_SESSION_ID')
    monkeypatch.setenv('CODEX_THREAD_ID', CALLER)
    codex.turn_watch.save_name(CALLER, 'codex-coordinator')
    launch(agents, *sender_flags)
    submitted = [params for method, params in agents.calls if method == 'turn/start']
    agents.send(completed())
    assert agents.received(1) == ['[codex career-update] finished\n\nfinal reply']
    agents.reaped()
    calls = [json.loads(line) for line in agents.requests.read_text().splitlines()]
    assert sum(method == 'turn/start' and params['threadId'] == CALLER for method, params in calls) == 1
    assert 'From thread: codex-coordinator\n' in submitted[0]['input'][0]['text']


def test_direct_codex_transport_uses_the_calling_threads_saved_name(agents, monkeypatch):
    monkeypatch.setenv('CODEX_THREAD_ID', CALLER)
    codex.turn_watch.save_name(CALLER, 'codex-coordinator')
    with patch.object(sys, 'argv', ['send_to_codex_session.py', '--start', '--message', 'work', '--no-wait']):
        codex.main()
    submitted = [params for method, params in agents.calls if method == 'turn/start']
    assert 'From thread: codex-coordinator\n' in submitted[0]['input'][0]['text']


def test_a_thread_named_before_ask_recorded_names_signs_with_codexs_own_name(agents, monkeypatch, tmp_path):
    # career-update was named by Codex before /ask kept names, and signed as "an external process".
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    (tmp_path / 'session_index.jsonl').write_text(
        json.dumps({'id': CALLER, 'thread_name': 'old-name'}) + '\n'
        + json.dumps({'id': 'another-thread', 'thread_name': 'not-this-one'}) + '\n'
        + json.dumps({'id': CALLER, 'thread_name': 'codex-coordinator'}) + '\n', encoding='utf-8')
    assert codex.turn_watch.saved_name(CALLER) == 'codex-coordinator'
    assert codex.turn_watch.saved_name('unknown-thread') == 'unknown-thread'


def test_already_completed_await_recovers_the_full_answer_from_history(agents):
    agents.state.turn = completed(reply='saved answer')['params']['turn']
    output, _ = agents.cli(['--await', '--session', SID])
    assert output.strip() == 'saved answer'


def test_failure_returned_at_admission_also_notifies(agents):
    agents.state.immediate = completed('failed', 'quota exceeded')['params']['turn']
    with pytest.raises(codex.ProtocolError):
        launch(agents)
    assert agents.received(1) == ['[codex career-update] failed: quota exceeded']
    agents.reaped()


def test_watcher_recovers_completion_after_losing_its_socket(agents):
    launch(agents)
    agents.send({'_disconnect': True, '_history': completed(reply='recovered reply')['params']['turn']}, at=900)
    assert agents.received(1) == ['[codex career-update] finished\n\nrecovered reply']
    agents.reaped()
    calls = [json.loads(line) for line in agents.requests.read_text().splitlines()]
    assert sum(method == 'turn/start' for method, _ in calls) == 1
