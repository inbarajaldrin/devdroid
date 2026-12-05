"""Workspace-wide chat read receipts; fetching messages never marks them read."""
import hashlib
import json
import re

from runtime import PERSON_BY, Refused, locked, now, read_json, write_json

HASH = re.compile(r'[a-f0-9]{64}')
MAX_SEQUENCE = 2 ** 53 - 1
CONTENT = ('n', 'from', 'text', 'at', 'by', 'posting_id', 'field_name')


def _hash(value):
    try:
        data = json.dumps(value, sort_keys=True, ensure_ascii=False,
                          separators=(',', ':'), allow_nan=False).encode()
    except (ValueError, TypeError) as error:
        raise Refused('CHAT_MESSAGES', 'Chat messages must contain finite JSON data.') from error
    return hashlib.sha256(data).hexdigest()


def _path(workflow):
    path = workflow.root / '.private/chat-read.json'
    if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(workflow.root.resolve()):
        raise Refused('CHAT_READ_STATE', 'Chat read state must stay inside its workspace.')
    return path


def _record(workflow):
    try:
        state = read_json(_path(workflow))
    except (OSError, ValueError) as error:
        raise Refused('CHAT_READ_STATE', 'Preserve and repair the unread-state file.') from error
    if state is None:
        if _path(workflow).exists():
            raise Refused('CHAT_READ_STATE', 'Chat read state must be an object.')
        return dict(version=1, through=0, revision=0, anchor=None)
    if (not isinstance(state, dict) or type(state.get('version')) is not int or state['version'] != 1 or
            type(state.get('through')) is not int or not 0 <= state['through'] <= MAX_SEQUENCE or
            type(state.get('revision')) is not int or not 0 <= state['revision'] <= MAX_SEQUENCE or
            (state['through'] == 0 and state.get('anchor') is not None) or
            (state['through'] > 0 and (not isinstance(state.get('anchor'), str) or not HASH.fullmatch(state['anchor'])))):
        raise Refused('CHAT_READ_STATE', 'Preserve and repair the unread-state file.')
    return state


def _messages(workflow):
    rows = workflow.messages()
    if (not isinstance(rows, list) or any(not isinstance(row, dict) or
            type(row.get('n')) is not int or not 1 <= row['n'] <= MAX_SEQUENCE or
            not isinstance(row.get('text'), str) for row in rows) or
            len({row['n'] for row in rows}) != len(rows)):
        raise Refused('CHAT_MESSAGES', 'Chat messages need unique, exact sequence numbers and text.')
    return sorted(rows, key=lambda row: row['n'])


def _token(rows, through):
    return _hash([{key: row.get(key) for key in CONTENT} for row in rows
                  if row.get('from') == 'agent' and row['n'] <= through])


def _view(rows, state):
    agents = [row['n'] for row in rows if row.get('from') == 'agent']
    valid = not state['through'] or (state['through'] in agents and
                                     state['anchor'] == _token(rows, state['through']))
    through = state['through'] if valid else 0
    target = max(agents, default=0)
    return dict(read_through=through, read_revision=state['revision'],
                unread=sum(n > through for n in agents), read_stale=not valid,
                read_target=dict(through=target, seen=_token(rows, target)))


def page(workflow, *, since=0, known=None):
    if type(since) is not int or not 0 <= since <= MAX_SEQUENCE:
        raise Refused('CHAT_SEQUENCE', 'since must be an exact nonnegative message number.')
    if known is not None and (not isinstance(known, str) or not HASH.fullmatch(known)):
        raise Refused('CHAT_SEQUENCE', 'Use the thread token returned with the preceding page.')
    # Read the cursor first: a newer acknowledgement must never be applied to
    # an older message snapshot that predates the acknowledged message.
    state = _record(workflow)
    rows = _messages(workflow)
    view = _view(rows, state)
    last = max((row['n'] for row in rows), default=0)
    reset = view['read_stale'] or since > last or (known is not None and
                known != _hash([row for row in rows if row['n'] <= since]))
    return dict(messages=rows if reset else [row for row in rows if row['n'] > since],
                last=last, thread_token=_hash(rows), reset=reset, **view)


def mark(workflow, *, through, seen, by='web'):
    if (type(through) is not int or not 0 <= through <= MAX_SEQUENCE or
            not isinstance(seen, str) or not HASH.fullmatch(seen) or by not in PERSON_BY):
        raise Refused('CHAT_READ', 'A displayed message number, its seen token and a personal client are required.')
    with locked(workflow.root, blocking=False):
        state = _record(workflow)
        rows = _messages(workflow)
        if through and not any(row['n'] == through and row.get('from') == 'agent' for row in rows):
            raise Refused('CHAT_READ', 'Only an observed agent reply can advance the read cursor.')
        if seen != _token(rows, through):
            raise Refused('CHAT_CHANGED', 'The displayed conversation changed; reload it before marking it read.')
        view = _view(rows, state)
        if through > view['read_through']:
            if state['revision'] == MAX_SEQUENCE:
                raise Refused('CHAT_READ_STATE', 'The read-state revision cannot advance; preserve it for repair.')
            state = dict(state, through=through, revision=state['revision'] + 1,
                         anchor=seen, updated_at=now(), by=by)
            write_json(_path(workflow), state)
            view = _view(rows, state)
        return dict(ok=True, **{key: view[key] for key in ('read_through', 'read_revision', 'unread')})
