"""Read-only Gmail reply observations through sign-in's public Google route."""
import json
import re
from pathlib import Path

from integrations import run, script
from runtime import Refused, assert_writable, locked, now, read_json, write_json
from workflow import digest


def _read(account, method, params, runner):
    entry = script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs', '.devdroid/browser/runtime/scripts/sign-in.mjs')
    argv = ['node', entry, 'google', 'read', account, '--service', 'gmail', '--',
            'users', 'messages', method, '--params', json.dumps(params)]
    try:
        receipt = json.loads(runner(argv, timeout=30))
        wrapped = receipt['data'] if receipt.get('ok') is True else None
        if not isinstance(wrapped, dict) or wrapped.get('trust') != 'untrusted' or not isinstance(wrapped.get('data'), dict):
            raise ValueError()
        return wrapped['data']
    except (KeyError, TypeError, ValueError) as error:
        raise Refused('MAIL_PROTOCOL', 'Sign-in returned no verified read-only Google payload.') from error


def _match(message, records, account):
    headers = {}
    for header in message.get('payload', {}).get('headers', []):
        name, value = header.get('name'), header.get('value')
        if isinstance(name, str) and isinstance(value, str):
            headers.setdefault(name.lower(), []).append(value)
    get = lambda name: ' '.join(headers.get(name, []))
    references = set(re.findall(r'<[^<>\s]+>', get('references') + ' ' + get('in-reply-to')))
    candidates = []
    if not any(label in ('SENT', 'DRAFT') for label in message.get('labelIds', [])) and get('from'):
        for rec in records:
            known = (rec.get('submission') or {}).get('mail') or {}
            if known.get('account') != account:
                continue
            # These identifiers are saved from a known application, never public identity evidence.
            if (known.get('thread_id') and known['thread_id'] == message.get('threadId')) or references.intersection(known.get('message_ids', [])):
                candidates.append(rec['id'])
    outcome = 'matched' if len(candidates) == 1 else 'ambiguous' if candidates else 'uncertain'
    return dict(message_id=message['id'], thread_id=message.get('threadId'), outcome=outcome,
                candidates=candidates, subject=get('subject'), sender=get('from'), date=get('date'),
                untrusted=True)


def poll(root, *, runner=None):
    root = Path(root).resolve()
    assert_writable(root)
    config = read_json(root / 'settings.json', {}).get('mail', {})
    if config.get('enabled') is not True:
        return dict(state='disabled', events=[])
    account, query, limit = config.get('account'), config.get('query', 'in:inbox'), config.get('max_pages', 10)
    if (not isinstance(account, str) or not account.strip() or account.startswith('-')
            or not isinstance(query, str) or not query.strip() or type(limit) is not int or not 1 <= limit <= 100):
        raise Refused('MAIL_CONFIG', 'Choose an explicit sign-in account, Gmail query and 1-100 page limit.')
    runner = runner or run
    contract = digest([account, query])
    with locked(root, blocking=False), locked(root / '.mail', blocking=False):
        path = root / 'data/mail.json'
        state = read_json(path, dict(contract=contract, cursor=None, seen=[], events=[]))
        if state.get('contract') != contract:
            raise Refused('MAIL_CONFIG_CHANGED', 'Review the saved mail cursor before changing account or query.')
        records = [read_json(p) for p in sorted((root / 'data/postings').glob('*.json'))]
        records = [r for r in records if (r.get('submission') or {}).get('attempted_at')]
        observed = []
        try:
            for _ in range(limit):
                params = dict(userId='me', q=query, maxResults=100)
                if state.get('cursor'):
                    params['pageToken'] = state['cursor']
                page = _read(account, 'list', params, runner)
                if not isinstance(page.get('messages', []), list):
                    raise Refused('MAIL_PROTOCOL', 'Gmail returned no message list.')
                for item in page.get('messages', []):
                    mid = item.get('id') if isinstance(item, dict) else None
                    if not isinstance(mid, str) or not mid:
                        raise Refused('MAIL_PROTOCOL', 'Gmail returned a message without an id.')
                    if mid in state['seen']:
                        continue
                    message = _read(account, 'get', dict(userId='me', id=mid, format='metadata',
                        metadataHeaders=['From', 'Subject', 'Date', 'References', 'In-Reply-To']), runner)
                    if message.get('id') != mid:
                        raise Refused('MAIL_PROTOCOL', 'The fetched message identity changed.')
                    event = dict(_match(message, records, account), at=now(), account=account)
                    state['events'].append(event)
                    state['seen'].append(mid)
                    observed.append(event)
                    write_json(path, state)
                cursor = page.get('nextPageToken')
                if cursor is not None and (not isinstance(cursor, str) or not cursor or cursor == state.get('cursor')):
                    raise Refused('MAIL_PROTOCOL', 'Gmail returned an invalid or repeated page cursor.')
                state.update(cursor=cursor, last_polled_at=now(), error=None)
                write_json(path, state)
                if cursor is None:
                    return dict(state='complete', events=observed, cursor=None)
            return dict(state='more', events=observed, cursor=state['cursor'])
        except Refused as error:
            state['error'] = dict(code=error.code, at=now())
            write_json(path, state)
            raise


def status(root):
    return read_json(Path(root) / 'data/mail.json', dict(cursor=None, seen=[], events=[]))
