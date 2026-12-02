"""Read the conversation the agent can see, without contacting either harness."""
import datetime
import hashlib
import json
import os
import re
import shlex
import sqlite3
from pathlib import Path
from history_source import Reader, Unknown, version

MAX_HISTORY_BYTES = 8 * 1024 * 1024
MAX_SECONDS = 0.75
CACHE_VERSION = 6


def boundary(row):
    return row.get("type") == "compact_boundary" or (
        row.get("type") == "system" and row.get("subtype") == "compact_boundary")


def claude_context(rows):
    if any(boundary(r) and not r.get('uuid') and not r.get('isSidechain') for r in rows):
        raise Unknown('compaction marker cannot be placed in the conversation')
    rows = [r for r in rows if not r.get('isSidechain')]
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
            parent = row.get("parentUuid")
            if parent and parent not in by_id:
                raise ValueError("incomplete conversation")
            row = by_id.get(parent)
        rows = list(reversed(chain))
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
    return rows, messages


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


def send_payloads(value, check, depth=0):
    check()
    if depth > 8:
        raise Unknown("excessive nested tool input")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return
    if not isinstance(value, dict):
        return
    if value.get("cmd") in ("send", "respond") and isinstance(value.get("message"), str):
        yield value
        return
    for key in ("cmd", "command"):
        command = value.get(key)
        if not isinstance(command, str) or '\n' not in command:
            continue
        first, rest = command.split('\n', 1)
        heredoc = re.search(r"<<(['\"])([A-Za-z_][A-Za-z_0-9]*)\1\s*$", first)
        if not heredoc:
            continue
        argv = shlex.split(first[:heredoc.start()])
        lines = rest.splitlines()
        if len(argv) < 4 or Path(argv[0]).name != 'node' or Path(argv[1]).name != 'text.cjs' or argv[2] not in ('respond','send','request') or argv[3] != '--stdin':
            continue
        flags = argv[4:]
        if flags and not (len(flags) == 2 and flags[0] == '--account' and re.fullmatch(r'[A-Za-z0-9_-]+', flags[1])):
            continue
        if not lines or lines[-1] != heredoc.group(2):
            continue
        try:
            obj = json.loads('\n'.join(lines[:-1]))
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get('message'), str) and obj.get('cmd', 'respond') in ('send','respond'):
            yield obj
    for key in ("input", "arguments"):
        if key in value:
            yield from send_payloads(value[key], check, depth + 1)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        return None
    return digest(value)


def evidence(messages, harness, check):
    direct, calls, results = {}, [], {}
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
                    calls.append((block.get("id"), block.get("input")))
                elif block.get("type") == "tool_result":
                    results[block.get("tool_use_id")] = block.get("content")
        else:
            if row.get("type") == "message" and row.get("role") == "assistant":
                body = text_content(row.get("content"))
                if body is not None:
                    hashed = digest(body)
                    direct[hashed] = direct.get(hashed, 0) + 1
            elif row.get("type") in ("function_call", "custom_tool_call"):
                calls.append((row.get("call_id"), row.get("arguments", row.get("input"))))
            elif row.get("type") in ("function_call_output", "custom_tool_call_output"):
                results[row.get("call_id")] = row.get("output")
    sends = []
    for call_id, value in calls:
        payloads = list(send_payloads(value, check))
        receipts = list(objects(results.get(call_id), check)) if call_id else []
        ids = [hashed for r in receipts if r.get("ok") is True and (hashed := identity(r.get('id'))) is not None]
        for obj in payloads:
            sends.append({"body":digest(obj["message"]), "deliveryId":identity(obj.get("deliveryId")),
                          "messageIds":ids if len(payloads) == 1 else []})
    return {"messages":direct, "sends":sends}


def contains(index, probe):
    # No substring, receipt-only, partial-body, or ambiguous match proves visibility.
    if probe.get("complete") is False or not isinstance(probe.get("text"), str):
        return False
    hashed, ident, delivery = digest(probe["text"]), identity(probe.get("messageId")), identity(probe.get("deliveryId"))
    matches = index["messages"].get(hashed, 0)
    for item in index["sends"]:
        if item["body"] == hashed and ((delivery and item["deliveryId"] == delivery) or
                                      (ident and ident in item["messageIds"])):
            matches += 1
    return matches == 1


def inspect_history(session_id, harness="claude", probe=None, home=None):
    unknown = {"compactedAt": None, **({"quoteInContext": None} if probe is not None else {})}
    if not re.fullmatch(r"[A-Za-z0-9-]+", session_id or ""):
        return unknown
    home = Path(home or Path.home())
    root = home / ".claude" if harness == "claude" else Path(os.environ.get("CODEX_HOME") or home / ".codex")
    reader = Reader(root, MAX_HISTORY_BYTES, MAX_SECONDS)
    try:
        file = reader.selected(session_id, harness)
        if probe is None:
            return compaction_state(reader, file, harness)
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
            if cached["version"] == CACHE_VERSION and stable and identity_matches:
                reader.check()
                return {"compactedAt":cached["compactedAt"], "quoteInContext":contains(cached["index"], probe)}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        rows = reader.recent(file)
        if harness == "claude":
            rows, messages = claude_context(rows)
            boundaries = [r for r in rows if boundary(r)]
        else:
            messages = codex_context(rows)
            boundaries = [r for r in rows if r.get("type") == "compacted"]
        at = 0
        for row in boundaries:
            if row.get("timestamp"):
                at = int(datetime.datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp() * 1000)
            else:
                at = None
        index = evidence(messages, harness, reader.check)
        result = {"compactedAt": at, "quoteInContext": contains(index, probe)}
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
                               "dependencies":{**reader.files, **reader.directories}, "compactedAt":at, "index":index}, stream)
                temporary.replace(cache_file)
        except OSError:
            pass
        reader.check()
        return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, sqlite3.Error):
        return unknown


def compaction_state(reader, file, harness):
    rows, start, meta = reader.tail(file)
    if harness == 'claude':
        rows, _ = claude_context(rows)
        boundaries = [r for r in rows if boundary(r)]
    else:
        if any(r.get('type') == 'event_msg' and r.get('payload', {}).get('type') == 'thread_rolled_back' for r in rows):
            raise Unknown('rollback makes tail compaction uncertain')
        boundaries = [r for r in rows if r.get('type') == 'compacted']
    if boundaries:
        timestamp = boundaries[-1].get('timestamp')
        if not timestamp:
            raise Unknown('compaction timestamp is missing')
        at = int(datetime.datetime.fromisoformat(timestamp.replace('Z','+00:00')).timestamp()*1000)
    elif start or meta.get('history_base') or meta.get('forked_from_ordinal_exclusive') is not None:
        raise Unknown('tail cannot exclude an earlier compaction')
    else:
        at = 0
    if not reader.stable():
        raise Unknown('history changed during compaction inspection')
    return {'compactedAt':at}
