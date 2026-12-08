"""Detached, per-turn observation and delivery through /ask."""
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from session_registry import atomic_json


def save_name(thread_id, name):
    directory = Path.home() / '.devdroid/ask/codex-names'
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / (hashlib.sha256(thread_id.encode()).hexdigest() + '.json')
    atomic_json(path, {'name': name})


def saved_name(thread_id):
    path = Path.home() / '.devdroid/ask/codex-names' / (hashlib.sha256(thread_id.encode()).hexdigest() + '.json')
    try:
        return json.loads(path.read_text())['name']
    except (OSError, ValueError, KeyError):
        pass
    # A thread named before /ask kept its own record still has the name Codex recorded for it.
    index = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'session_index.jsonl'
    name = None
    try:
        with index.open(encoding='utf-8') as lines:
            for line in lines:
                if thread_id not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get('id') == thread_id and row.get('thread_name'):
                    name = row['thread_name']
    except OSError:
        pass
    return name or thread_id


@contextmanager
def record_lock(directory):
    with (directory / 'record.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def deliver(caller, text, directory):
    prompt = directory / 'notice.txt'
    prompt.write_text(text, encoding='utf-8')
    prompt.chmod(0o600)
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / 'ask.py'),
               '--session', caller['session'], '--raw', '--no-notify', '--prompt-file', str(prompt)]
    if caller.get('codex'):
        command += ['--codex', '--auto', '--no-wait', '--exact']
    if caller.get('host'):
        command += ['--host', caller['host']]
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('CLAUDE_CODE_', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'ASK_ASSIGNMENT_FILE'))}
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f'notice delivery failed: {result.stderr.strip()}')


class Reachability:
    """Only Codex's retry errors start the clock; ordinary silence means nothing."""
    def __init__(self, notify, clock=None, wall=None):
        self.notify, self.clock, self.wall = notify, clock or time.monotonic, wall or time.time
        self.since = None
        self.at = None
        self.count = 0
        self.sent = False

    def __call__(self, event):
        if event:
            method, params = event.get('method'), event.get('params') or {}
            error = params.get('error') or {}
            info = error.get('codexErrorInfo') or {}
            connection_error = (isinstance(info, dict) and any(key in info for key in (
                'responseStreamDisconnected', 'responseStreamConnectionFailed', 'httpConnectionFailed')))
            connection_error |= bool(re.search(r'reconnect|stream.*disconnect|error sending request|connection (?:failed|reset)',
                                                error.get('message', ''), re.I))
            if method == 'error' and params.get('willRetry') and connection_error:
                if self.since is None:
                    self.since, self.at = self.clock(), self.wall()
                self.count += 1
            elif (method in ('item/agentMessage/delta', 'item/reasoning/textDelta', 'item/reasoning/summaryTextDelta') or
                  method == 'item/completed' and (params.get('item') or {}).get('type') in ('agentMessage', 'reasoning')):
                # Output from the model proves it was reachable again.
                self.since, self.at, self.count = None, None, 0
        if not self.sent and self.count >= 2 and self.clock() - self.since >= 120:
            self.sent = True
            self.notify("can't reach the model (retrying since " + datetime.fromtimestamp(self.at).strftime('%H:%M') + ')')


def watch(client, transport, directory, thread_id, turn_id, initial=None):
    def notice(suffix):
        with record_lock(directory):
            record = json.loads((directory / 'record.json').read_text())
        if record.get('caller'):
            try:
                deliver(record['caller'], f"[codex {record['name']}] {suffix}", directory)
            except (OSError, RuntimeError) as error:
                print(f'ERROR: {error}', file=sys.stderr, flush=True)

    reachability = Reachability(notice)
    while True:
        try:
            reply = transport.wait_for_turn(client, thread_id, turn_id, 0,
                                            observer=reachability, initial=initial)
            failure = None
            break
        except transport.TurnError as error:
            reply, failure = '', error.error.get('message') or error.status
            break
        except (OSError, transport.ProtocolError, ValueError) as error:
            # Losing our socket says nothing about model reachability or turn outcome.
            print(f'watch connection lost: {error}', file=sys.stderr, flush=True)
            client.close()
            while True:
                resumed = None
                try:
                    resumed = transport.connect_app_server(client.socket_path, 5, repair=False)
                    resumed.request('thread/resume', {'threadId': thread_id, 'excludeTurns': True})
                    initial = transport.read_turn(resumed, thread_id, turn_id)
                    client = resumed
                    break
                except (OSError, transport.ProtocolError, ValueError) as error:
                    if resumed is not None:
                        resumed.close()
                    print(f'watch reconnect failed: {error}', file=sys.stderr, flush=True)
                    time.sleep(5)
    with record_lock(directory):
        record = json.loads((directory / 'record.json').read_text())
        full = directory / 'reply.txt'
        full.write_text(reply, encoding='utf-8')
        full.chmod(0o600)
        for output in record['outputs']:
            try:
                Path(output).write_text(reply, encoding='utf-8')
            except OSError as error:
                print(f'ERROR: recording reply at {output}: {error}', file=sys.stderr, flush=True)
                record.setdefault('outputErrors', []).append(str(error))
        record.update(state='failed' if failure else 'finished', reply=str(full), failure=failure)
        atomic_json(directory / 'record.json', record)
    if failure:
        notice('failed: ' + failure)
    else:
        text = reply if len(reply) <= 4000 else reply[:4000] + f'\n[… full reply: {full}]'
        notice('finished' + ('\n\n' + text if text else ''))
    client.close()


def detach(client, transport, args, thread_id, turn_id, name, initial=None):
    caller = None if getattr(args, 'no_notify', False) else getattr(args, 'notify_target', None)
    output_path = getattr(args, 'output', None)
    if not caller and not output_path:
        return
    key = hashlib.sha256((thread_id + '/' + turn_id).encode()).hexdigest()
    directory = Path.home() / '.devdroid/ask/turns' / key
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with record_lock(directory):
        path = directory / 'record.json'
        record = json.loads(path.read_text()) if path.exists() else {
            'threadId': thread_id, 'turnId': turn_id, 'name': name,
            'caller': caller, 'outputs': [], 'state': 'watching'}
        if caller and not record.get('caller') and record['state'] == 'watching':
            record['caller'] = caller
        if output_path:
            output = str(Path(output_path).resolve())
            if output not in record['outputs']:
                record['outputs'].append(output)
            if record['state'] != 'watching':
                Path(output).write_text(Path(record['reply']).read_text(), encoding='utf-8')
        atomic_json(path, record)
        if record['state'] != 'watching':
            return
        lock = (directory / 'watch.lock').open('a')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            return
        if initial is None:
            try:
                client.request('thread/resume', {'threadId': thread_id, 'excludeTurns': True})
                initial = transport.read_turn(client, thread_id, turn_id)
            except BaseException:
                lock.close()
                raise
        sys.stdout.flush()
        sys.stderr.flush()
        try:
            pid = os.fork()
        except BaseException:
            lock.close()
            raise
        if pid:
            record['watcherPid'] = pid
            atomic_json(path, record)
            lock.close()  # the child retains the lock and the subscribed WebSocket
            client.handed_off = True
            return
        # Do not retain the registration lock inherited from the parent.
        # It must be released before the watcher reads or updates its record.
    try:
        os.setsid()
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        with open(os.devnull, 'rb') as stdin, (directory / 'watch.log').open('a') as log:
            os.dup2(stdin.fileno(), 0)
            os.dup2(log.fileno(), 1)
            os.dup2(log.fileno(), 2)
        watch(client, transport, directory, thread_id, turn_id, initial)
    except BaseException as error:
        print(f'ERROR: turn watcher: {error}', file=sys.stderr, flush=True)
    finally:
        lock.close()
        os._exit(0)
