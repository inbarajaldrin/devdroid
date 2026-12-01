"""Read the conversation the agent can see, without contacting either harness."""
import datetime
import json
import os
import re
from pathlib import Path


def boundary(row):
    return row.get("type") == "compact_boundary" or (
        row.get("type") == "system" and row.get("subtype") == "compact_boundary")


def content(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        return None
    return [block.get("text") if block.get("type") in ("text", "input_text", "output_text") else
            block.get("input") if block.get("type") == "tool_use" else
            content(block.get("content")) if block.get("type") == "tool_result" else None
            for block in value if isinstance(block, dict)]


def claude_context(rows):
    # Rewinds leave abandoned branches in the file. Follow the latest main chain.
    main = [r for r in rows if not r.get("isSidechain") and r.get("uuid")
            and ((r.get("type") in ("user", "assistant") and not r.get("isMeta"))
                 or boundary(r) or (r.get("type") == "attachment" and r.get("attachment", {}).get("type") == "queued_command"))]
    if main:
        # Progress/system records can bridge conversation parents without selecting its leaf.
        by_id = {r["uuid"]: r for r in rows if r.get("uuid")}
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
            messages.append(content(row.get("message", {}).get("content")))
        elif row.get("type") == "attachment" and row.get("attachment", {}).get("type") == "queued_command":
            messages.append(content(row["attachment"].get("prompt")))
    return rows, messages


def codex_context(rows):
    messages = []
    for row in rows:
        payload = row.get("payload") or {}
        if row.get("type") == "compacted":
            messages = list(payload.get("replacement_history") or [])
        elif row.get("type") == "response_item":
            messages.append(payload)
        elif row.get("type") == "event_msg" and payload.get("type") == "thread_rolled_back":
            count = payload.get("num_turns", 0)
            for _ in range(count):
                start = next((i for i in range(len(messages) - 1, -1, -1)
                              if messages[i].get("type") == "message" and messages[i].get("role") == "user"), 0)
                del messages[start:]
    # Event duplicates and session metadata are not model context.
    return [{k: content(item[k]) if k == "content" else item[k]
             for k in ("content", "arguments", "input", "output") if k in item}
            for item in messages]


def strings(value, depth=0):
    if isinstance(value, str):
        yield value
        if depth < 8 and value.lstrip().startswith(('{', '[', '"')):
            try:
                yield from strings(json.loads(value), depth + 1)
            except ValueError:
                pass
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v, depth)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v, depth)


def contains(messages, probe):
    # An incoming delivery handle alone does not prove its answer is still visible.
    # A receipt or summary mentioning an id cannot substitute for a known full body.
    # Bodyless sends can still be identified by their sent message id.
    ident, text = probe.get("messageId"), probe.get("text")
    for value in strings(messages):
        if not text and ident and re.search(r"(?<![\w-])" + re.escape(ident) + r"(?![\w-])", value):
            return True
        if text and (text in value or json.dumps(text, ensure_ascii=False)[1:-1] in value
                     or json.dumps(text, ensure_ascii=True)[1:-1] in value):
            return True
    return False


def inspect_history(session_id, harness="claude", probe=None, home=None):
    """Unknown history is null; only a readable current conversation can prove visibility."""
    unknown = {"compactedAt": None, **({"quoteInContext": None} if probe is not None else {})}
    if not re.fullmatch(r"[A-Za-z0-9-]+", session_id or ""):
        return unknown
    home = Path(home or Path.home())
    try:
        if harness == "claude":
            files = list((home / ".claude/projects").glob("*/" + session_id + ".jsonl"))
        else:
            root = Path(os.environ.get("CODEX_HOME") or home / ".codex")
            files = [p for folder in ("sessions", "archived_sessions")
                     for p in (root / folder).rglob("*-" + session_id + ".jsonl")]
        if not files:
            return unknown
        file = max(files, key=lambda p: p.stat().st_mtime_ns)
        rows = []
        lines = file.read_text(encoding="utf-8").splitlines()
        for line in lines:
            if not line.strip():
                continue
            # An incomplete tail may itself be a compaction; never prove visibility from a stale prefix.
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("invalid history record")
            rows.append(row)
        if not rows:
            return unknown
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
        return {"compactedAt": at, **({"quoteInContext": contains(messages, probe)} if probe is not None else {})}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return unknown
