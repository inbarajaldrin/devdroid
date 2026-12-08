"""Claude session reopen state shared by /ask and session transfer callers."""
import json
import re
import time
import uuid as uuid_mod
from datetime import datetime, timezone

# Resumed sessions drop caller identity markers; user settings pass through.
SESSION_MARKERS = ("ASK_ASSIGNMENT_FILE", "CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
                   "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
                   "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH",
                   "CLAUDE_PID", "CLAUDE_PLUGIN_DATA", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
                   "CODEX_COMPANION_SESSION_ID", "CMUX_SURFACE_ID",
                   "TEXT_TARGET")

def _ms(timestamp):
    try:
        return int(datetime.strptime(timestamp[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
                   .timestamp() * 1000)
    except (TypeError, ValueError):
        return int(time.time() * 1000)


def session_crons(records):
    """The session's scheduled jobs now, or None when it never had any: the newest carry record Claude
    wrote, then every CronCreate and CronDelete after it. A one-time job whose prompt already arrived
    has fired and is gone. Jobs keep their creation time, so Claude's expiry still applies."""
    carry_at = max((i for i, r in enumerate(records) if r.get("type") == "attachment"
                    and isinstance(r.get("attachment"), dict) and r["attachment"].get("type") == "session_cron_carry"),
                   default=None)
    jobs, seen = {}, carry_at is not None
    if seen:
        jobs = {task["id"]: dict(task) for task in records[carry_at]["attachment"].get("tasks") or [] if task.get("id")}
    calls = {}
    for i, record in enumerate(records[(carry_at or -1) + 1:], start=(carry_at or -1) + 1):
        content = (record.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") in ("CronCreate", "CronDelete"):
                calls[block.get("id")] = (block["name"], block.get("input") or {}, record.get("timestamp"))
                seen = True
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in calls and not block.get("is_error"):
                name, args, timestamp = calls.pop(block["tool_use_id"])
                text = json.dumps(block.get("content"))
                if name == "CronCreate":
                    found = re.search(r"job ([0-9a-f]{6,})", text)
                    if found:
                        jobs[found.group(1)] = {"id": found.group(1), "cron": args.get("cron"),
                                                "prompt": args.get("prompt", ""), "createdAt": _ms(timestamp),
                                                "recurring": args.get("recurring", True) is not False, "_at": i}
                else:
                    jobs.pop(args.get("id"), None)
    if not seen:
        return None
    for job_id, job in list(jobs.items()):  # a one-time job that has fired
        if not job.get("recurring", True):
            after = records[job.get("_at", carry_at or 0) + 1:]
            if any(r.get("type") == "user" and job["prompt"][:200] in json.dumps((r.get("message") or {}).get("content"))
                   for r in after):
                jobs.pop(job_id)
    return [{k: v for k, v in job.items() if k != "_at"} for job in jobs.values()]


def carry_record(records, session_id):
    """A session_cron_carry record naming the session's jobs now, attached to its newest message, or
    None when it never had jobs. Claude restores a resumed session's jobs from the newest such record,
    so a stale one would bring back deleted jobs and drop new ones."""
    crons = session_crons(records)
    if crons is None:
        return None
    leaf = next((r for r in reversed(records) if r.get("uuid") and not r.get("isSidechain")), None)
    base = next((r for r in reversed(records) if r.get("cwd")), {})
    if not leaf:
        return None
    return {"parentUuid": leaf["uuid"], "isSidechain": False,
            "attachment": {"type": "session_cron_carry", "tasks": crons},
            "type": "attachment", "uuid": str(uuid_mod.uuid4()),
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "userType": "external", "entrypoint": "cli", "cwd": base.get("cwd"), "sessionId": session_id,
            "version": base.get("version")}


