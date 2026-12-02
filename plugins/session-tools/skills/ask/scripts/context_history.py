"""Read the conversation the agent can see, without contacting either harness."""
import datetime
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from history_source import Reader, Unknown, version

MAX_HISTORY_BYTES = 8 * 1024 * 1024
MAX_SECONDS = 0.75
CACHE_VERSION = 8


def boundary(row):
    return row.get("type") == "compact_boundary" or (
        row.get("type") == "system" and row.get("subtype") == "compact_boundary")


def claude_context(rows, partial=False):
    if any(boundary(r) and not r.get('uuid') and not r.get('isSidechain') for r in rows):
        raise Unknown('compaction marker cannot be placed in the conversation')
    rows = [r for r in rows if not r.get('isSidechain')]
    if partial and any(r.get('type') in ('user', 'assistant') and not r.get('isMeta')
                       and (not isinstance(r.get('uuid'), str) or not r['uuid']) for r in rows):
        raise Unknown('unplaceable conversation row in bounded context')
    complete = True
    # Rewinds leave abandoned branches in the file. Follow the latest main chain.
    main = [r for r in rows if not r.get("isSidechain") and r.get("uuid")
            and ((r.get("type") in ("user", "assistant") and not r.get("isMeta"))
                 or boundary(r) or (r.get("type") == "attachment" and r.get("attachment", {}).get("type") == "queued_command"))]
    if main:
        # Progress/system records can bridge conversation parents without selecting its leaf.
        by_id = {r["uuid"]: r for r in rows if r.get("uuid")}
        if len(by_id) != sum(bool(r.get("uuid")) for r in rows):
            raise Unknown("ambiguous Claude message identity")
        chain, seen, row = [], set(), main[-1]
        while row:
            uid = row["uuid"]
            if uid in seen:
                raise ValueError("cyclic conversation")
            seen.add(uid)
            chain.append(row)
            if boundary(row):
                break
            if partial and ('parentUuid' not in row or row['parentUuid'] is not None and
                            (not isinstance(row['parentUuid'], str) or not row['parentUuid'])):
                raise Unknown('unplaceable parent in bounded context')
            parent = row.get("parentUuid")
            if parent and parent not in by_id:
                if partial and row is next(r for r in rows if r.get('uuid')):
                    complete = False
                    break
                raise Unknown("incomplete conversation")
            row = by_id.get(parent)
        rows = list(reversed(chain))
    elif partial:
        raise Unknown('bounded context lacks an active conversation leaf')
    start = max((i + 1 for i, r in enumerate(rows) if boundary(r)), default=0)
    active = rows[start:]
    messages = []
    for row in active:
        if row.get("isSidechain"):
            continue
        if row.get("type") in ("user", "assistant"):
            messages.append(row)
        elif row.get("type") == "attachment" and row.get("attachment", {}).get("type") == "queued_command":
            messages.append(row)
    return rows, messages, complete


def codex_context(rows):
    messages, turns, current = [], [], None
    for row in rows:
        payload = row.get("payload") or {}
        kind = row.get("type")
        if kind == "event_msg" and payload.get("type") in ("task_started", "turn_started"):
            turn = payload.get("turn_id")
            if not turn or (turn in turns and current != turn):
                raise Unknown("ambiguous turn boundary")
            current = turn
            if turn not in turns:
                turns.append(turn)
        elif kind == "turn_context" and payload.get("turn_id"):
            current = payload["turn_id"]
            if current not in turns:
                turns.append(current)
        elif kind == "compacted":
            messages = [(None, item) for item in payload.get("replacement_history") or []]
            turns, current = [], None
        elif kind == "response_item":
            turn = payload.get("turn_id") or current
            if turn and turn not in turns:
                turns.append(turn)
            messages.append((turn, payload))
        elif kind == "event_msg" and payload.get("type") == "thread_rolled_back":
            count = payload.get("num_turns")
            if type(count) is not int or count < 0 or count > len(turns):
                raise Unknown("rollback lacks complete turn boundaries")
            if count:
                if any(turn is None for turn, _ in messages):
                    raise Unknown("rollback cannot place retained history into known turns")
                removed = set(turns[-count:])
                messages = [(turn, item) for turn, item in messages if turn not in removed]
                del turns[-count:]
                current = None
    return [item for _, item in messages]


def text_content(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list) or len(value) != 1 or any(not isinstance(b, dict) or b.get("type") not in ("text", "input_text", "output_text") for b in value):
        return None
    return "".join(b["text"] for b in value)


def objects(value, check, depth=0):
    """Parse complete JSON values without interpreting message strings as further payloads."""
    check()
    if depth > 8:
        raise Unknown("excessive nested tool data")
    if isinstance(value, str):
        decoder, pos = json.JSONDecoder(), 0
        while (pos := value.find("{", pos)) >= 0:
            check()
            try:
                obj, size = decoder.raw_decode(value[pos:])
            except ValueError:
                pos += 1
                continue
            yield from objects(obj, check, depth + 1)
            pos += size
    elif isinstance(value, dict):
        yield value
        for key, item in value.items():
            if key not in ("message", "text") and isinstance(item, (str, dict, list)):
                yield from objects(item, check, depth + 1)
    elif isinstance(value, list):
        for item in value:
            yield from objects(item, check, depth + 1)


def input_strings(value, check, depth=0):
    """Native input is already decoded by the harness; never interpret shell/JSON inside it."""
    check()
    if depth > 8:
        raise Unknown("excessive nested tool input")
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from input_strings(item, check, depth + 1)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        return None
    return digest(value)


def evidence(messages, harness, check, probe):
    direct, calls, results = {}, {}, []
    text = probe.get('text')
    def call(call_id, value):
        if isinstance(call_id, str) and call_id:
            matches = isinstance(text, str) and bool(text) and any(text in s for s in input_strings(value, check))
            calls.setdefault(call_id, []).append(matches)
    for row in messages:
        check()
        if harness == "claude":
            msg = row.get("message", {})
            if row.get("type") == "assistant" and not row.get("isCompactSummary"):
                body = text_content(msg.get("content"))
                if body is not None:
                    hashed = digest(body)
                    direct[hashed] = direct.get(hashed, 0) + 1
            for block in msg.get("content", []) if isinstance(msg.get("content"), list) else []:
                if block.get("type") == "tool_use":
                    call(block.get("id"), block.get("input"))
                elif block.get("type") == "tool_result":
                    results.append((block.get("tool_use_id"), block.get("content")))
        else:
            if row.get("type") == "message" and row.get("role") == "assistant":
                body = text_content(row.get("content"))
                if body is not None:
                    hashed = digest(body)
                    direct[hashed] = direct.get(hashed, 0) + 1
            elif row.get("type") in ("function_call", "custom_tool_call"):
                value = row.get('input')
                if row['type'] == 'function_call':
                    # Codex's function arguments are a JSON string inside the rollout JSON.
                    # Custom tool input is literal text and has no such extra harness layer.
                    try:
                        value = json.loads(row.get('arguments', ''))
                    except (ValueError, TypeError):
                        value = None
                call(row.get('call_id'), value)
            elif row.get("type") in ("function_call_output", "custom_tool_call_output"):
                results.append((row.get('call_id'), row.get('output')))
    receipts = {}
    for call_id, output in results:
        check()
        inputs = calls.get(call_id, []) if isinstance(call_id, str) else []
        values = output if isinstance(output, list) else [output]
        ids = set()
        for value in values:
            # Claude can wrap tool stdout in text blocks; other nested message text is data.
            if isinstance(value, dict) and value.get('type') == 'text':
                value = value.get('text')
            ids.update(hashed for r in objects(value, check)
                       if r.get('ok') is True and (hashed := identity(r.get('id'))) is not None)
        for ident in ids:
            # Keep every result occurrence, including orphans and conflicting call IDs.
            receipts.setdefault(ident, []).append(len(inputs) == 1 and inputs[0])
    return {'messages':direct, 'receipts':receipts, 'toolText':digest(text) if isinstance(text, str) else None}


def cache_covers(index, probe):
    text, ident = probe.get('text'), identity(probe.get('messageId'))
    # Other bodies can reuse the assistant index or a definite receipt refusal. A
    # new body for one correlated result must be compared to the native input again.
    return (not isinstance(text, str) or probe.get('complete') is False or
            len(index['receipts'].get(ident, [])) != 1 or index['toolText'] == digest(text))


def contains(index, probe):
    # Only an entire assistant body or one receipt-correlated complete input is proof.
    if probe.get("complete") is False or not isinstance(probe.get("text"), str) or not probe['text']:
        return False
    hashed, ident = digest(probe["text"]), identity(probe.get("messageId"))
    matches = index["messages"].get(hashed, 0)
    receipts = index['receipts'].get(ident, [])
    if len(receipts) > 1:
        return False
    if receipts == [True] and index['toolText'] == hashed:
        matches += 1
    return matches == 1


def timestamp(row):
    text = row.get('timestamp')
    if not isinstance(text, str):
        raise ValueError('missing history timestamp')
    value = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('history timestamp lacks a timezone')
    return int(value.timestamp() * 1000)


def context_state(reader, rows, harness, meta=None):
    if harness == 'claude':
        try:
            active, messages, complete = claude_context(rows, reader.partial)
        except Unknown:
            if not reader.tail_prefix:
                raise
            rows = reader.expand_tail(rows)
            active, messages, complete = claude_context(rows, reader.partial)
        boundaries = [r for r in active if boundary(r)]
        complete = complete and (not reader.partial or bool(boundaries))
    else:
        if any('ordinal' in r for r in rows) and (any(type(r.get('ordinal')) is not int for r in rows) or
                any(a['ordinal'] >= b['ordinal'] for a, b in zip(rows, rows[1:]))):
            raise Unknown('ambiguous rollout ordinals')
        active, messages = rows, codex_context(rows)
        boundaries = [r for r in rows if r.get('type') == 'compacted']
        if not boundaries and ((meta or {}).get('history_base') or (meta or {}).get('forked_from_ordinal_exclusive') is not None):
            raise Unknown('unresolved inherited compaction history')
        complete = bool(boundaries) or not (reader.partial or (meta or {}).get('history_base') or (meta or {}).get('forked_from_ordinal_exclusive') is not None)
    at = 0 if complete else None
    for row in boundaries:
        try:
            at = timestamp(row)
        except (ValueError, KeyError, TypeError):
            at = None
    rollback = harness == 'codex' and any(r.get('type') == 'event_msg' and r.get('payload', {}).get('type') == 'thread_rolled_back' for r in rows)
    covered = None
    if not complete and not boundaries and not rollback:
        try:
            times = [timestamp(r) for r in active]
            if times and all(a <= b for a, b in zip(times, times[1:])):
                covered = times[0]
        except (ValueError, KeyError, TypeError):
            pass
    return messages, {'compactedAt':at, 'coveredFrom':covered, 'complete':complete, 'rollback':rollback}


def continuity(state, since=None):
    result = {'compactedAt':state['compactedAt']}
    if since is not None:
        at, covered = state['compactedAt'], state['coveredFrom']
        changed = None
        if not state['rollback']:
            if at is not None:
                changed = at > since
            elif covered is not None and covered < since:
                changed = False
        result.update(since=since, compactedSince=changed)
    return result


def quote_presence(index, probe, complete):
    present = contains(index, probe)
    if present or complete or probe.get('complete') is False or not probe.get('text'):
        return present
    if len(index['receipts'].get(identity(probe.get('messageId')), [])) > 1:
        return False
    return None


def inspect_history(session_id, harness="claude", probe=None, home=None, since=None):
    unknown = {"compactedAt": None, **({'since':since, 'compactedSince':None} if since is not None else {}), **({"quoteInContext": None} if probe is not None else {})}
    if since is not None and (type(since) is not int or since < 0):
        return unknown
    if not re.fullmatch(r"[A-Za-z0-9-]+", session_id or ""):
        return unknown
    home = Path(home or Path.home())
    root = home / ".claude" if harness == "claude" else Path(os.environ.get("CODEX_HOME") or home / ".codex")
    reader = Reader(root, MAX_HISTORY_BYTES, MAX_SECONDS)
    try:
        file = reader.selected(session_id, harness)
        if probe is None:
            return compaction_state(reader, file, harness, since)
        requested_identity = digest(json.dumps([session_id, str(root.resolve()), harness]))
        key = digest(json.dumps([CACHE_VERSION, requested_identity, str(file.resolve()), MAX_HISTORY_BYTES]))
        cache_dir = home / ".cache/devdroid/quote-context"
        cache_file = cache_dir / (key + ".json")
        try:
            if cache_file.stat().st_size > MAX_HISTORY_BYTES:
                raise Unknown("oversized history index")
            cached = json.loads(cache_file.read_text())
            dependencies = cached["dependencies"]
            if not isinstance(dependencies, dict) or not dependencies or len(dependencies) > 512:
                raise Unknown("invalid history index")
            stable = True
            for p, v in dependencies.items():
                reader.check()
                if version(Path(p)) != v:
                    stable = False
                    break
            identity_matches = cached.get('identity') == requested_identity and (not reader.authoritative or cached.get('selectedIdentity') == identity(session_id))
            if cached["version"] == CACHE_VERSION and stable and identity_matches and cache_covers(cached['index'], probe):
                reader.check()
                return {**continuity(cached['continuity'], since), 'quoteInContext':quote_presence(cached['index'], probe, cached['continuity']['complete'])}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        rows = reader.recent(file)
        messages, state = context_state(reader, rows, harness, reader.tail_meta)
        index = evidence(messages, harness, reader.check, probe)
        result = {**continuity(state, since), 'quoteInContext':quote_presence(index, probe, state['complete'])}
        if not reader.stable():
            return unknown
        try:
            cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            entries = list(cache_dir.glob("*.json"))
            if not cache_file.exists() and len(entries) >= 128:
                min(entries, key=lambda p:p.stat().st_mtime_ns).unlink()
            if len(entries) <= 128:
                # Persist body hashes and send identities by file revision, never message text.
                temporary = cache_file.with_suffix("." + str(os.getpid()) + ".tmp")
                with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as stream:
                    json.dump({"version":CACHE_VERSION, "identity":requested_identity,
                               "selectedIdentity":identity(getattr(reader,'selected_identity',None)),
                               "dependencies":{**reader.files, **reader.directories}, "continuity":state, "index":index}, stream)
                temporary.replace(cache_file)
        except OSError:
            pass
        reader.check()
        return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, sqlite3.Error):
        return unknown


def compaction_state(reader, file, harness, since=None):
    rows, start, meta = reader.tail(file, allow_partial=True)
    _, state = context_state(reader, rows, harness, meta)
    if state['rollback']:
        state['compactedAt'] = None
    if not reader.stable():
        raise Unknown('history changed during compaction inspection')
    return continuity(state, since)
