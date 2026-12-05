"""Read-only Gmail reply observations through sign-in's public Google route."""
import json
import re
from pathlib import Path

from integrations import run, script
from runtime import PERSON_BY, Refused, assert_writable, locked, now, read_json, write_json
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


def _config(root):
    config = read_json(root / 'settings.json', {}).get('mail', {})
    if not isinstance(config, dict):
        raise Refused('MAIL_CONFIG', 'Mail settings must be an object.')
    account, query, limit = config.get('account'), config.get('query', 'in:inbox'), config.get('max_pages', 10)
    if (not isinstance(account, str) or not account.strip() or account.startswith('-')
            or not isinstance(query, str) or not query.strip() or type(limit) is not int or not 1 <= limit <= 100):
        raise Refused('MAIL_CONFIG', 'Choose an explicit sign-in account, Gmail query and 1-100 page limit.')
    return dict(account=account, query=query), limit


def _state(path, default):
    try:
        state = read_json(path, default)
        if (not isinstance(state, dict) or not isinstance(state.get('seen'), list)
                or any(not isinstance(mid, str) for mid in state['seen'])
                or not isinstance(state.get('events'), list) or any(not isinstance(e, dict) for e in state['events'])
                or not isinstance(state.get('archives', []), list)
                or any(not isinstance(a, dict) for a in state.get('archives', []))
                or not isinstance(state.get('seen_by_account', {}), dict)):
            raise ValueError()
        for account, ids in state.get('seen_by_account', {}).items():
            if not isinstance(account, str) or not isinstance(ids, list) or any(not isinstance(mid, str) for mid in ids):
                raise ValueError()
        known = state.get('config')
        if known is not None and (not isinstance(known, dict) or not isinstance(known.get('account'), str)
                or not isinstance(known.get('query'), str) or digest([known['account'], known['query']]) != state.get('contract')):
            raise ValueError()
        return state
    except (ValueError, TypeError) as error:
        raise Refused('MAIL_STATE', 'The saved mail state is unreadable; preserve it for review.') from error


def _seen_by_account(state):
    scoped = {account: list(ids) for account, ids in state.get('seen_by_account', {}).items()}
    known = state.get('config')
    if known:
        scoped.setdefault(known['account'], []).extend(state.get('seen', []))
    for event in state.get('events', []):
        account, mid = event.get('account'), event.get('message_id')
        if isinstance(account, str) and isinstance(mid, str):
            scoped.setdefault(account, []).append(mid)
    return {account: list(dict.fromkeys(ids)) for account, ids in scoped.items()}


def accept_config(root, *, old_contract, account, query, by):
    """Personally adopt the displayed mailbox/query; archive its prior cursor without reading Google."""
    if by not in PERSON_BY:
        raise Refused('PERSON_APPROVAL', 'The person must accept the displayed mail configuration.')
    root = Path(root).resolve()
    assert_writable(root)
    with locked(root, blocking=False), locked(root / '.mail', blocking=False):
        requested, _ = _config(root)
        if requested != dict(account=account, query=query):
            raise Refused('MAIL_CONFIG_CHANGED', 'Mail settings changed after review. Review the current account and query again.')
        path = root / 'data/mail.json'
        state = _state(path, dict(contract=None, cursor=None, seen=[], events=[]))
        if state.get('contract') != old_contract:
            raise Refused('MAIL_CONTRACT_MISMATCH', 'The previous mail contract changed. Read mail status and choose again.')
        scoped = _seen_by_account(state)
        archived = {key: state.get(key) for key in ('contract', 'config', 'cursor', 'seen', 'last_polled_at', 'error', 'reviewed_at', 'reviewed_by')}
        archived.update(archived_at=now(), accepted_by=by)
        archives = list(state.get('archives', []))
        archives.append(archived)
        state.update(contract=digest([account, query]), config=requested, cursor=None,
                     seen=list(scoped.get(account, [])), seen_by_account=scoped, archives=archives,
                     reviewed_at=now(), reviewed_by=by, last_polled_at=None, error=None)
        write_json(path, state)
        return state


def poll(root, *, runner=None):
    root = Path(root).resolve()
    assert_writable(root)
    config = read_json(root / 'settings.json', {}).get('mail', {})
    if not isinstance(config, dict):
        raise Refused('MAIL_CONFIG', 'Mail settings must be an object.')
    if config.get('enabled') is not True:
        return dict(state='disabled', events=[])
    selected, limit = _config(root)
    account, query = selected['account'], selected['query']
    runner = runner or run
    contract = digest([account, query])
    with locked(root, blocking=False), locked(root / '.mail', blocking=False):
        path = root / 'data/mail.json'
        state = _state(path, dict(contract=contract, config=selected, cursor=None, seen=[], events=[], seen_by_account={}))
        if state.get('contract') != contract:
            raise Refused('MAIL_CONFIG_CHANGED', 'Review mail status and personally accept-config before changing account or query.')
        if state.get('config') is None:
            state.setdefault('archives', []).append(dict(contract=state['contract'], config=None,
                cursor=state.get('cursor'), seen=list(state['seen']), error=state.get('error'),
                last_polled_at=state.get('last_polled_at'), reason='legacy metadata unknown', archived_at=now()))
            state['config'] = selected
        scoped = _seen_by_account(state)
        scoped.setdefault(account, []).extend(state['seen'])
        state['seen_by_account'] = {key:list(dict.fromkeys(ids)) for key, ids in scoped.items()}
        state['seen'] = list(state['seen_by_account'][account])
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
                    state['seen_by_account'].setdefault(account, []).append(mid)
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
    return _state(Path(root) / 'data/mail.json', dict(cursor=None, seen=[], events=[]))
