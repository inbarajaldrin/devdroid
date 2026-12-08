"""Read-only Gmail reply observations through sign-in's public Google route."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from integrations import run, script
from runtime import Refused, assert_writable, locked, material_root, now, read_json, write_json
from workflow import digest


CATEGORIES = ('interview', 'assessment', 'needs_answer', 'rejection', 'viewed', 'update', 'confirmation')
# What a reply asks of the person: these lead the summary and Home's Latest (Q20).
NEEDS_YOU = ('interview', 'assessment', 'needs_answer')
# The mail watcher's own classes, carried on imported records as replies[].class.
WATCHER_CLASSES = {'Interview': 'interview', 'Assessment': 'assessment', 'Offer': 'needs_answer',
                   'Rejected': 'rejection', 'Confirmation': 'confirmation'}


def category(subject):
    """Subject-only triage is a hint, never authority or a change in application status."""
    for name, pattern in (
        ('rejection', r'\b(unfortunately|not (?:be )?(?:moving|proceeding)|unsuccessful|rejected|other candidates)\b'),
        ('interview', r'\b(interview|schedule (?:a |your )?(?:call|meeting)|availability)\b'),
        ('assessment', r'\b(assessment|coding (?:test|challenge)|take.home|online test)\b'),
        ('needs_answer', r'\b(action required|response (?:needed|required)|please (?:reply|respond|confirm|provide|send)|questions?|(?:can|could) you|(?:job )?offer|need(?:s)? (?:an? |your )?(?:answer|response))\b'),
        ('viewed', r'\b(viewed|application (?:was )?(?:seen|reviewed))\b'),
        ('confirmation', r'\b(application (?:was |has been )?(?:sent|received|submitted)|thank you for (?:applying|your application)|we (?:have )?received your application)\b'),
    ):
        if re.search(pattern, subject, re.I):
            return name
    return 'update'


def watcher_category(reply):
    """Category of one imported watcher reply; an unknown or 'Update' class falls back to its subject."""
    selected = WATCHER_CLASSES.get(reply.get('class'))
    return selected or category(str(reply.get('subject') or ''))


def _path(root):
    private = root / '.private/mail.json'
    return private if private.exists() else root / 'data/mail.json'


def summary(root, *, since=None):
    try:
        start = _timestamp(since) if since else None
        events = [dict(event, category=event.get('category') or category(event.get('subject', '')))
                  for event in status(root)['events']
                  if start is None or event.get('at') and _timestamp(event['at']) > start]
    except (ValueError, TypeError) as error:
        raise Refused('MAIL_STATE', 'An observation timestamp is invalid; preserve it for review.') from error
    return sorted(events, key=lambda event: CATEGORIES.index(event['category']) if event['category'] in CATEGORIES else len(CATEGORIES))


def import_watcher(root, watcher_path, *, account, query=None):
    """Import a read-only watcher snapshot into the destination, preserving its exact position.

    The harness watcher has announced IDs and last_ok, not a Gmail page token.
    Its whole record stays as evidence; polling starts at last_ok and skips those IDs.
    Repeating the same import is safe; a different source cannot overwrite progress.
    """
    root = material_root(root)
    assert_writable(root)
    if not isinstance(account, str) or not account.strip() or account.startswith('-'):
        raise Refused('MAIL_CONFIG', 'Choose the existing sign-in account for the watcher import.')
    if query is None:
        config = read_json(root / 'settings.json', {}).get('mail', {})
        if not isinstance(config, dict):
            raise Refused('MAIL_CONFIG', 'Mail settings must be an object.')
        query = config.get('query', '-in:sent -in:drafts')
    if not isinstance(query, str) or not query.strip():
        raise Refused('MAIL_CONFIG', 'Choose a Gmail query for the imported watcher.')
    try:
        original = read_json(watcher_path)
        if (not isinstance(original, dict) or not isinstance(original.get('announced'), dict)
                or any(not isinstance(mid, str) or not mid or not isinstance(value, dict)
                       for mid, value in original['announced'].items())):
            raise ValueError()
        for key in ('last_ok', 'last_run'):
            if original.get(key) is not None:
                _timestamp(original[key])
    except (OSError, ValueError, TypeError) as error:
        raise Refused('MAIL_IMPORT', 'The watcher record is invalid; no destination progress was replaced.') from error
    fingerprint = digest([account, query, original])
    with locked(root, blocking=False), locked(root / '.mail', blocking=False):
        current = status(root)
        if current.get('watcher_import') == fingerprint:
            return current
        if _path(root).exists():
            raise Refused('MAIL_IMPORT_CONFLICT', 'Mail state already exists; preserve it before importing another watcher.')
        ids = list(original['announced'])
        state = dict(contract=digest([account, query]), config=dict(account=account, query=query),
                     cursor=None, seen=ids, seen_by_account={account: ids}, events=[],
                     watcher_import=fingerprint, watcher=original, watcher_account=account,
                     window_start=original.get('last_ok'),
                     last_polled_at=original.get('last_run'), last_completed_at=original.get('last_ok'))
        write_json(root / '.private/mail.json', state)
        return state


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError('Timestamp must be a string')
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Timezone required')
    return stamp


def _oldest_open(records):
    dates = []
    for rec in records:
        if rec.get('status') in ('closed', 'rejected', 'offer', 'skipped', 'variant'):
            continue
        submission = rec.get('submission') or {}
        # Harness records also use applied_at; dates are user data, not a fixed lookback cap.
        value = submission.get('attempted_at') or submission.get('clicked_at') or submission.get('confirmed_at') or rec.get('applied_at')
        if value is None:
            continue
        try:
            stamp = _timestamp(value if 'T' in value else value + 'T00:00:00+00:00')
        except (ValueError, TypeError, AttributeError) as error:
            raise Refused('MAIL_APPLICATION_DATE', 'An open application has an invalid date; correct it before mail read-back.') from error
        dates.append(stamp)
    return min(dates).isoformat() if dates else None


def _read(account, method, params, runner):
    entry = script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs', '.devdroid/browser/runtime/scripts/sign-in.mjs')
    argv = ['node', entry, 'google', 'read', account, '--service', 'gmail', '--',
            'users', 'messages', method, '--params', json.dumps(params)]
    try:
        receipt = json.loads(runner(argv, timeout=30))
        if not isinstance(receipt, dict):
            raise ValueError()
        wrapped = receipt['data'] if receipt.get('ok') is True else None
        if not isinstance(wrapped, dict) or wrapped.get('trust') != 'untrusted' or not isinstance(wrapped.get('data'), dict):
            raise ValueError()
        return wrapped['data']
    except (KeyError, TypeError, ValueError) as error:
        raise Refused('MAIL_PROTOCOL', 'Sign-in returned no verified read-only Google payload.') from error


def _match(message, records, account, *, watcher_account=None):
    payload, labels, snippet = message.get('payload', {}), message.get('labelIds', []), message.get('snippet', '')
    if (not isinstance(payload, dict) or not isinstance(payload.get('headers', []), list)
            or any(not isinstance(header, dict) for header in payload.get('headers', []))
            or not isinstance(labels, list) or any(not isinstance(label, str) for label in labels)
            or not isinstance(snippet, str)):
        raise Refused('MAIL_PROTOCOL', 'Gmail returned malformed message metadata; progress was not advanced.')
    headers = {}
    for header in payload.get('headers', []):
        name, value = header.get('name'), header.get('value')
        if isinstance(name, str) and isinstance(value, str):
            headers.setdefault(name.lower(), []).append(value)
    get = lambda name: ' '.join(headers.get(name, []))
    references = set(re.findall(r'<[^<>\s]+>', get('references') + ' ' + get('in-reply-to')))
    candidates = []
    if not any(label in ('SENT', 'DRAFT') for label in labels) and get('from'):
        for rec in records:
            known = (rec.get('submission') or {}).get('mail') or {}
            threads, message_ids = set(), set()
            if known.get('account') == account:
                if known.get('thread_id'):
                    threads.add(known['thread_id'])
                message_ids.update(known.get('message_ids', []))
            # Harness replies contain exact Gmail thread IDs. Only the explicitly
            # imported watcher account may use that account-less legacy evidence.
            if watcher_account == account:
                threads.update(reply['thread_id'] for reply in rec.get('replies', [])
                               if isinstance(reply, dict) and isinstance(reply.get('thread_id'), str))
            # These identifiers are saved from a known application, never public identity evidence.
            if message.get('threadId') in threads or references.intersection(message_ids):
                candidates.append(rec['id'])
    outcome = 'matched' if len(candidates) == 1 else 'ambiguous' if candidates else 'uncertain'
    return dict(message_id=message['id'], thread_id=message.get('threadId'), outcome=outcome,
                candidates=candidates, subject=get('subject'), sender=get('from'), date=get('date'),
                category=category(get('subject') + ' ' + snippet), untrusted=True)


def _config(root):
    config = read_json(root / 'settings.json', {}).get('mail', {})
    if not isinstance(config, dict):
        raise Refused('MAIL_CONFIG', 'Mail settings must be an object.')
    account, query, limit = config.get('account'), config.get('query', '-in:sent -in:drafts'), config.get('max_pages', 10)
    from schedule import cadence
    cadence(config)
    immediate = config.get('immediate_categories', [])
    if not isinstance(immediate, list) or any(name not in CATEGORIES for name in immediate):
        raise Refused('MAIL_CONFIG', 'Choose immediate mail categories explicitly.')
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
        if state.get('cursor') is not None and (not isinstance(state['cursor'], str) or not state['cursor']):
            raise ValueError()
        for key in ('window_start', 'attempted_at', 'last_polled_at', 'last_completed_at'):
            if state.get(key) is not None:
                _timestamp(state[key])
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
    """Adopt the displayed mailbox/query with its exact prior contract and audit source."""
    if not isinstance(by, str) or not by.strip():
        raise Refused('MAIL_CONFIG', 'Record who requested this configuration change.')
    root = material_root(root)
    assert_writable(root)
    with locked(root, blocking=False), locked(root / '.mail', blocking=False):
        requested, _ = _config(root)
        if requested != dict(account=account, query=query):
            raise Refused('MAIL_CONFIG_CHANGED', 'Mail settings changed after review. Review the current account and query again.')
        path = root / '.private/mail.json'
        state = _state(_path(root), dict(contract=None, cursor=None, seen=[], events=[]))
        if state.get('contract') != old_contract:
            raise Refused('MAIL_CONTRACT_MISMATCH', 'The previous mail contract changed. Read mail status and choose again.')
        scoped = _seen_by_account(state)
        archived = {key: state.get(key) for key in ('contract', 'config', 'cursor', 'seen', 'window_start', 'attempted_at', 'last_polled_at', 'last_completed_at', 'error', 'reviewed_at', 'reviewed_by')}
        archived.update(archived_at=now(), accepted_by=by)
        archives = list(state.get('archives', []))
        archives.append(archived)
        state.update(contract=digest([account, query]), config=requested, cursor=None,
                     seen=list(scoped.get(account, [])), seen_by_account=scoped, archives=archives,
                     reviewed_at=now(), reviewed_by=by, attempted_at=None, last_polled_at=None, last_completed_at=None,
                     window_start=None, error=None)
        write_json(path, state)
        return state


def poll(root, *, runner=None, instant=None, notifier=None):
    root = material_root(root)
    instant = instant or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        raise Refused('SCHEDULE_TIME', 'Use a timezone-aware mail instant.')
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
        path = root / '.private/mail.json'
        state = _state(_path(root), dict(contract=contract, config=selected, cursor=None, seen=[], events=[], seen_by_account={}))
        if state.get('contract') != contract:
            raise Refused('MAIL_CONFIG_CHANGED', 'Review mail status and accept-config before changing account or query.')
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
        if not state.get('window_start') and not state.get('cursor'):
            state['window_start'] = state.get('last_completed_at') or _oldest_open(records)
        query = selected['query']
        if state.get('window_start'):
            query = f"({query}) after:{int(_timestamp(state['window_start']).timestamp()) - 1}"
        records = [r for r in records if any((r.get('submission') or {}).get(key)
                   for key in ('attempted_at', 'clicked_at', 'confirmed_at')) or r.get('applied_at')]
        state['attempted_at'] = instant.isoformat()
        write_json(path, state)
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
                    event = dict(_match(message, records, account, watcher_account=state.get('watcher_account')),
                                 at=instant.isoformat(), account=account)
                    state['events'].append(event)
                    state['seen'].append(mid)
                    state['seen_by_account'].setdefault(account, []).append(mid)
                    observed.append(event)
                    write_json(path, state)
                    if event['category'] in config.get('immediate_categories', []):
                        event['notification'] = dict(state='attempting')
                        write_json(path, state)
                        if notifier is None:
                            from workflow import Workflow
                            notifier = Workflow(root).receipt
                        event['notification'] = notifier(f"{event['category']}: {event['subject']}", kind='mail')
                        write_json(path, state)
                cursor = page.get('nextPageToken')
                if cursor is not None and (not isinstance(cursor, str) or not cursor or cursor == state.get('cursor')):
                    raise Refused('MAIL_PROTOCOL', 'Gmail returned an invalid or repeated page cursor.')
                state.update(cursor=cursor, last_polled_at=instant.isoformat(), error=None)
                if cursor is None:
                    state.update(last_completed_at=instant.isoformat(), window_start=instant.isoformat())
                write_json(path, state)
                if cursor is None:
                    return dict(state='complete', events=observed, cursor=None)
            return dict(state='more', events=observed, cursor=state['cursor'])
        except Refused as error:
            state['error'] = dict(code=error.code, at=now())
            write_json(path, state)
            raise


def status(root):
    return _state(_path(material_root(root)), dict(cursor=None, seen=[], events=[]))
