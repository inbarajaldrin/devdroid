"""Chat owner: the Claude Code session that a review copy's app chat reaches.

A review copy keeps websites, agents and sending paused. Its chat can still reach one person's session
(the lead running the review) the same way the harness chat did: `.private/chat-owners.json` names the
owner sessions, newest last, and a user message is posted once to the newest owner whose session is
still running, through that session's messaging socket (`~/.claude/sessions/<pid>.json`,
`messagingSocketPath`). The owner replies with `career.py chat --reply`, which adds the reply to the thread.

    python3 tools/chat_owner.py --home WORKSPACE register --session UUID [--name NAME]
    python3 tools/chat_owner.py --home WORKSPACE show
"""
import argparse
import json
import os
from pathlib import Path

from runtime import Refused, now, read_json, write_json

SESSIONS_DIR = Path(os.path.expanduser('~')) / '.claude' / 'sessions'


def _path(root):
    return Path(root) / '.private/chat-owners.json'


def owners(root):
    data = read_json(_path(root), {}) or {}
    return [o for o in data.get('owners') or [] if isinstance(o, dict) and isinstance(o.get('session'), str)]


def register(root, session, name=None):
    session = str(session or '').strip().lower()
    if len(session) != 36 or session.count('-') != 4:
        raise Refused('CHAT_OWNER', 'Name the owner by its Claude Code session id.')
    rest = [o for o in owners(root) if o['session'].lower() != session]
    write_json(_path(root), {'owners': rest + [{'session': session, 'name': name, 'registered_at': now()}]})
    return owners(root)


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def _sessions():
    for path in sorted(SESSIONS_DIR.glob('*.json')):
        try:
            yield json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue


def socket_for(session):
    """(socket path, '') for a running session, else (None, why)."""
    session = session.lower()
    for entry in _sessions():
        if str(entry.get('sessionId', '')).lower() == session and entry.get('messagingSocketPath'):
            if entry.get('pid') and not _alive(entry['pid']):
                return None, f'the session {entry.get("name") or session} is not running'
            return entry['messagingSocketPath'], ''
    return None, f'the session {session} is not running on this computer'


def target(root):
    """(owner, socket path, why): the newest registered owner that is running."""
    why = 'no chat owner is registered for this copy'
    for owner in reversed(owners(root)):
        sock, why = socket_for(owner['session'])
        if sock:
            return owner, sock, ''
    return None, None, why


def sockets(root):
    """Socket paths a review copy may connect to: only its running chat owners' inboxes."""
    found = set()
    for owner in owners(root):
        sock, _ = socket_for(owner['session'])
        if sock:
            found.add(os.path.realpath(sock))
    return found


def deliver(root, text):
    """Post one message to the owner's inbox. Returns the delivery receipt or raises Refused."""
    owner, sock, why = target(root)
    if not sock:
        raise Refused('CHAT_OWNER_OFFLINE', why)
    import socket as _socket
    payload = json.dumps({'type': 'user', 'message': {'role': 'user', 'content': text}}) + '\n'
    try:
        with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as client:
            client.settimeout(10)
            client.connect(sock)
            client.sendall(payload.encode('utf-8'))
    except OSError as error:
        raise Refused('CHAT_OWNER_OFFLINE', f'the session {owner.get("name") or owner["session"]} could not be reached ({error.strerror or error})') from error
    return {'to': owner['session'], 'name': owner.get('name'), 'via': 'session', 'at': now()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--home', type=Path, required=True)
    sub = parser.add_subparsers(dest='action', required=True)
    reg = sub.add_parser('register')
    reg.add_argument('--session', required=True)
    reg.add_argument('--name')
    sub.add_parser('show')
    args = parser.parse_args(argv)
    if args.action == 'register':
        register(args.home, args.session, args.name)
    owner, sock, why = target(args.home)
    print(json.dumps({'owners': owners(args.home), 'live': bool(sock), 'socket': sock, 'why': why}, indent=2))


if __name__ == '__main__':
    main()
