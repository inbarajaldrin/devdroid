#!/usr/bin/env python3
"""Move a Claude Code session to another machine over ssh, and bring it back.

The session keeps its id on both machines. `out` sends the transcript (with its
cwd remapped), its sidecars and, when asked, the workspace folder, then starts
the session there as a Claude background session. `back` appends the lines the remote added to the
local transcript and pulls sidecars and workspace. Every file either direction
replaces is first copied into a backup folder; nothing is deleted.
"""

import argparse
import copy
import functools
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fork-session" / "scripts"))
from claude_fork import CLAUDE_DIR, project_key, read_records, sidecars, source_path  # noqa: E402

LEDGER = Path.home() / ".devdroid" / "move-session"
REMOTE_LEDGER = ".devdroid/move-session"  # relative to the remote home
# Platform-built folders: rebuilt on the target, never carried either way.
EXCLUDES = [".venv", "venv", "node_modules", "__pycache__", "*.pyc", ".pytest_cache", ".DS_Store"]
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
MAC_ONLY_TOOLS = ("mcp__claude-in-chrome", "mcp__plugin_fusion", "mcp__computer-use", "mcp__plugin_kicad")
MAC_ONLY_COMMANDS = ("xcodebuild", "osascript", "open -a", "pbcopy", "pbpaste", "hdiutil",
                     "security find-", "/Applications/", "mdfind", "bgshot.py", "mediahub-ctl")
# Same code answers "is this session open?" locally and over ssh.
RUNNING_PY = r'''
import glob, json, os, sys
for f in glob.glob(os.path.expanduser("~/.claude/sessions/*.json")):
    try:
        d = json.load(open(f))
    except FileNotFoundError:
        continue
    except Exception:
        print(json.dumps({"status": "unknown", "uncertain": f}))  # fail closed
        break
    if d.get("sessionId") == sys.argv[1]:
        try:
            os.kill(int(d["pid"]), 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            pass  # alive, owned by someone else
        except (KeyError, ValueError):
            print(json.dumps({"status": "unknown", "uncertain": f}))
            break
        print(json.dumps({"pid": d["pid"], "status": d.get("status"), "name": d.get("name"), "kind": d.get("kind")}))
        break
'''


# A process started by a Claude session carries these; a session resumed with them believes it is
# that session's child and runs without saving its transcript (seen 2026-11-24). Settings the user
# applies to every session (effort, output limits) are not in this list and pass through.
SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
                   "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
                   "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH",
                   "CLAUDE_PID", "CLAUDE_PLUGIN_DATA", "CODEX_COMPANION_SESSION_ID", "CMUX_SURFACE_ID",
                   "TEXT_TARGET")


def clean_env(**extra):
    """This process's environment without another session's markers."""
    env = {k: v for k, v in os.environ.items() if k not in SESSION_MARKERS}
    env.update(extra)
    return env


def resume_command(session_id, cwd, claude_args):
    """The shell line that resumes a session as itself: markers unset first, so a terminal that
    inherited them still saves the transcript; `unset` keeps the user's `claude` alias working."""
    return "unset {}; cd {} && claude --resume {} {}".format(
        " ".join(SESSION_MARKERS), shlex.quote(cwd), session_id, " ".join(claude_args)).strip()


class Refused(Exception):
    """A precondition or transfer failed; the message says whether anything changed."""


# ---------- transport ----------

def ssh(host, command, check=True, timeout=120, input=None):
    done = subprocess.run(["ssh", "-o", "BatchMode=yes", host, command], input=input,
                          capture_output=True, text=True, timeout=timeout)
    if check and done.returncode:
        raise Refused("ssh {} failed ({}): {}".format(host, done.returncode, done.stderr.strip()))
    return done.stdout


@functools.lru_cache(maxsize=None)
def rsync_binary():
    """An rsync 3.2.3+ here (macOS's /usr/bin/rsync is openrsync, which lacks --mkpath and more)."""
    for candidate in (shutil.which("rsync"), "/opt/homebrew/bin/rsync", "/usr/local/bin/rsync"):
        if candidate and os.path.exists(candidate):
            out = subprocess.run([candidate, "--version"], capture_output=True, text=True).stdout
            found = re.search(r"rsync\s+version (\d+)\.(\d+)\.(\d+)", out)
            if found and tuple(map(int, found.groups())) >= (3, 2, 3):
                return candidate
    raise Refused("needs rsync 3.2.3 or newer on this machine (brew install rsync); nothing changed")


def rsync(*args):
    done = subprocess.run([rsync_binary(), "-a", "--checksum", "--itemize-changes", *args], capture_output=True, text=True)
    if done.returncode:
        raise Refused("rsync failed ({}): {}".format(done.returncode, done.stderr.strip()))
    return [line for line in done.stdout.splitlines() if line and not line.startswith(".d")]


def running(session_id, host=None):
    if host:
        out = ssh(host, "python3 -c {} {}".format(shlex.quote(RUNNING_PY), session_id))
    else:
        out = subprocess.run([sys.executable, "-c", RUNNING_PY, session_id],
                             capture_output=True, text=True, check=True).stdout
    return json.loads(out) if out.strip() else None


# ---------- transcript ----------

def remap(records, src, dst):
    """Rewrite each record's cwd from the src prefix to dst. Message text stays as written."""
    out = copy.deepcopy(records)
    for record in out:
        cwd = record.get("cwd")
        if cwd and (cwd == src or cwd.startswith(src + "/")):
            record["cwd"] = dst + cwd[len(src):]
    return out


def extension(base, longer):
    """Records `longer` adds after `base`; refuses unless base is an exact prefix."""
    for i, record in enumerate(base):
        if i >= len(longer) or longer[i] != record:
            raise Refused("transcripts diverge at line {} (local {} lines, remote {}): the session "
                          "was continued on both machines".format(i + 1, len(base), len(longer)))
    return longer[len(base):]


def graft(local, remote):
    """Both sides continued after a shared start: the remote turns go first, then the local ones,
    whose first records are re-linked from the shared start onto the last remote message."""
    k = 0
    while k < min(len(local), len(remote)) and local[k] == remote[k]:
        k += 1
    remote_tail, local_tail = remote[k:], copy.deepcopy(local[k:])
    if not remote_tail:
        return k, [], local_tail
    leaf = next((r["uuid"] for r in reversed(remote_tail) if r.get("uuid") and not r.get("isSidechain")), None)
    if not leaf:
        raise Refused("the remote turns have no message to attach the local ones to")
    own = {r["uuid"] for r in local_tail if r.get("uuid")}
    for record in local_tail:
        parent = record.get("parentUuid")
        if parent and parent not in own and not record.get("isSidechain"):
            record["parentUuid"] = leaf
    return k, remote_tail, local_tail


def dump(records):
    return "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records)


def first_cwd(records):
    cwd = next((r["cwd"] for r in records if r.get("cwd")), None)
    if not cwd or not cwd.startswith("/"):
        raise Refused("transcript has no absolute cwd")
    return cwd


def last_of(records, kind, key):
    return next((r[key] for r in reversed(records) if r.get("type") == kind and r.get(key)), None)


def permission_args(records):
    mode = last_of(records, "permission-mode", "permissionMode")
    if mode == "bypassPermissions":
        return ["--dangerously-skip-permissions"]
    return ["--permission-mode", mode] if mode and mode != "default" else []


def title(records, session_id):
    text = last_of(records, "custom-title", "customTitle") or last_of(records, "ai-title", "aiTitle") or ""
    slug = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()[:32].rstrip("-")
    return session_id[:8] + ("-" + slug if slug else "")


def session_name(session_id, records):
    """The name `claude agents` last showed for the session: its registry entry, else its transcript.

    A derived name (folder-xx) exists only in the registry, so it is what a move must carry."""
    rows = []
    for path in (CLAUDE_DIR / "sessions").glob("*.json"):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if row.get("sessionId") == session_id and row.get("name"):
            rows.append((row.get("updatedAt") or 0, row["name"]))
    if rows:
        return max(rows)[1]
    try:
        job = json.loads((CLAUDE_DIR / "jobs" / session_id[:8] / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        job = {}
    return job.get("name") or last_of(records, "agent-name", "agentName")


def carry_name(records, session_id, name=None):
    """Records to send: the transcript plus, when needed, the name a resume there should take.

    Claude names a resumed session from its last agent-name record (tested 2026-11-20)."""
    name = name or session_name(session_id, records)
    out = list(records)
    if name and last_of(records, "agent-name", "agentName") != name:
        out.append({"type": "agent-name", "agentName": name, "sessionId": session_id})
    return name, out


def tool_uses(records):
    for record in records:
        if record.get("isSidechain"):
            continue
        for block in (record.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield block.get("name") or "", block.get("input") or {}


# ---------- workspace ----------

def git_root(path):
    done = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def tree_size(root):
    files = size = 0
    for here, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not any(fnmatch(d, pat) for pat in EXCLUDES)]
        for name in names:
            if not any(fnmatch(name, pat) for pat in EXCLUDES):
                try:
                    size += os.lstat(os.path.join(here, name)).st_size
                    files += 1
                except OSError:
                    pass
    return files, size


def inside(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


def excludes():
    return ["--exclude=" + pattern for pattern in EXCLUDES]


# ---------- ledger ----------

def ledger_path(session_id):
    return LEDGER / session_id / "record.json"


def load_record(session_id):
    path = ledger_path(session_id)
    return json.loads(path.read_text()) if path.exists() else None


def save_record(record):
    path = ledger_path(record["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n")
    tmp.replace(path)


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ---------- verbs ----------

def plan(source):
    path = source_path(source)
    records = read_records(path)
    sid, cwd = path.stem, first_cwd(records)
    writes, reads, mac_only = set(), set(), []
    shell = 0
    for name, args in tool_uses(records):
        shell += name == "Bash"
        target = args.get("file_path") or args.get("notebook_path")
        if target:
            (writes if name in WRITE_TOOLS else reads).add(target)
        elif name in ("Grep", "Glob") and args.get("path"):
            reads.add(args["path"])
        if name.startswith(MAC_ONLY_TOOLS):
            mac_only.append(name)
        command = args.get("command") or ""
        mac_only += ["Bash: " + marker for marker in MAC_ONLY_COMMANDS if marker in command]
    root = git_root(cwd) if os.path.isdir(cwd) else None
    base = root or cwd
    # Shell commands can write anywhere and cannot be parsed for it reliably, so
    # they count as possible workspace edits; the deciding agent weighs the reason.
    wrote = any(inside(w, base) for w in writes)
    workspace = base if wrote or shell else None
    report = {
        "suggestion_reason": ("file edits inside" if wrote else "{} shell commands ran".format(shell)
                              if shell else "no edits or shell commands"),
        "shell_commands": shell,
        "id": sid, "title": title(records, sid), "name": session_name(sid, records), "cwd": cwd, "git_root": root,
        "transcript_lines": len(records), "transcript_bytes": path.stat().st_size,
        "running": running(sid), "record": load_record(sid),
        "job_folder": str(CLAUDE_DIR / "jobs" / sid[:8]) if (CLAUDE_DIR / "jobs" / sid[:8]).is_dir() else None,
        "writes_inside": sorted(w for w in writes if inside(w, base)),
        "writes_outside": sorted(w for w in writes if not inside(w, base)),
        "reads_outside": sorted(r for r in reads if not inside(r, base)),
        "mac_only": sorted(set(mac_only)),
        "suggested_workspace": workspace,
    }
    if workspace:
        report["workspace_files"], report["workspace_bytes"] = tree_size(workspace)
    return report


def move_sidecars(path, session_id):
    """Everything beside the transcript that travels with a session: fork-session's sidecars plus,
    for a background session, its job folder, which a background resume reads for its saved options."""
    yield from sidecars(path, session_id)
    yield "jobs", CLAUDE_DIR / "jobs" / session_id[:8]


def sidecar_at(home, kind, session_id, default):
    """Where a sidecar of this kind lives under another machine's home."""
    if kind == "projects_subdir":
        return default
    return Path(home) / ".claude" / kind / (session_id[:8] if kind == "jobs" else session_id)


def remap_paths(value, mapping):
    """Every string in a JSON value with a path prefix in mapping rewritten; longest prefix first."""
    if isinstance(value, str):
        for src, dst in sorted(mapping, key=lambda pair: -len(pair[0])):
            if value == src or value.startswith(src + "/"):
                return dst + value[len(src):]
        return value
    if isinstance(value, dict):
        return {k: remap_paths(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [remap_paths(v, mapping) for v in value]
    return value


def job_mapping(record, outbound=True):
    """Path prefixes a background session's job state carries, from one home to the other."""
    pairs = [(record["local_transcript"], record["remote_transcript"]),
             (record["local_cwd"], record["remote_cwd"]),
             (str(Path.home()), record["remote_home"])]
    return pairs if outbound else [(dst, src) for src, dst in pairs]


REMAP_JOB_PY = r"""
import json, os, sys
path, mapping = sys.argv[1], json.load(sys.stdin)
if not os.path.isfile(path):
    sys.exit(0)
def fix(v):
    if isinstance(v, str):
        for src, dst in sorted(mapping, key=lambda p: -len(p[0])):
            if v == src or v.startswith(src + "/"):
                return dst + v[len(src):]
        return v
    if isinstance(v, dict): return {k: fix(x) for k, x in v.items()}
    if isinstance(v, list): return [fix(x) for x in v]
    return v
state = json.load(open(path))
fixed = fix(state)
if fixed != state:
    tmp = path + ".move-session.tmp"
    with open(tmp, "w") as f: json.dump(fixed, f, indent=2)
    os.chmod(tmp, os.stat(path).st_mode & 0o777)
    os.replace(tmp, path)
    print("job state remapped")
else:
    print("job state already local")
"""


def remap_remote_job(record):
    """A background session's job state on the host names this machine's paths until remapped there, in place."""
    path = "{}/.claude/jobs/{}/state.json".format(record["remote_home"], record["id"][:8])
    return ssh(record["host"], "python3 -c {} {}".format(shlex.quote(REMAP_JOB_PY), shlex.quote(path)),
               input=json.dumps(job_mapping(record))).strip()


def remap_local_job(record):
    path = CLAUDE_DIR / "jobs" / record["id"][:8] / "state.json"
    if not path.is_file():
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    fixed = remap_paths(state, job_mapping(record, outbound=False))
    if fixed != state:
        tmp = path.with_suffix(".move-session.tmp")
        tmp.write_text(json.dumps(fixed, indent=2), encoding="utf-8")
        tmp.chmod(path.stat().st_mode & 0o777)
        os.replace(str(tmp), str(path))
        return "job state remapped"
    return "job state already local"


# Claude reports `shell` for a session between turns that still has a background command running;
# only `idle` has none. Both mean no turn is in progress. A move stops the process, and with it any
# background command, so the result says when that happened.
BETWEEN_TURNS = ("idle", "shell")


def viewers(session_id, host=None):
    """How many `claude attach <id8>` processes show this session: someone is still in it.

    A viewer that attached through `claude agents` instead does not show up here."""
    command = "pgrep -f {} | wc -l".format(shlex.quote("^(\\S*/)?claude attach {}( |$)".format(session_id[:8])))
    if host:
        out = ssh(host, command, check=False)
    else:
        out = subprocess.run(["sh", "-c", command], capture_output=True, text=True).stdout
    try:
        return int(out.strip() or 0)
    except ValueError:
        return 0


def wait_left(session_id, limit, host=None, tell=None):
    """Block until the owner has left the session: it is between turns and no viewer is attached,
    seen twice, or it has closed. This is what /exit produces, for a terminal or a background session."""
    where = " on " + host if host else ""
    deadline, seen, told = time.monotonic() + limit, 0, False
    while True:
        try:
            state = running(session_id, host)
            attached = viewers(session_id, host) if state else 0
        except (Refused, subprocess.TimeoutExpired) as error:
            # A dropped connection says nothing about the session: keep waiting until the deadline.
            if time.monotonic() > deadline:
                raise Refused("could not reach {} for {}s ({}); nothing moved".format(host, limit, error))
            seen = 0
            time.sleep(10)
            continue
        if not state:
            return None
        left = state.get("status") in BETWEEN_TURNS and not attached
        seen = seen + 1 if left else 0
        if seen >= 2:
            return state
        if not told and tell and not left:
            tell("{} is waiting for you to leave it{} ({}): type /exit in it. It moves as soon as it is "
                 "between turns with no one attached.".format(session_id[:8], where,
                 "{} viewer(s) attached".format(attached) if attached else "a turn is in progress"))
            told = True
        if time.monotonic() > deadline:
            raise Refused("session {}{} was not left within {}s ({}); nothing moved".format(
                session_id[:8], where, limit, "still attached" if attached else "still " + str(state.get("status"))))
        time.sleep(3)


def stop_here(session_id, wait=30):
    """Close a background session on this machine with `claude stop`, only between turns."""
    state = running(session_id)
    if not state:
        return
    if state.get("kind") != "bg":
        raise Refused("session {} is open here in a terminal; exit it (/exit) first".format(session_id[:8]))
    if state.get("status") not in BETWEEN_TURNS:
        raise Refused("session {} is {} here; let it finish first".format(session_id[:8], state.get("status")))
    done = subprocess.run(["claude", "stop", session_id[:8]], capture_output=True, text=True)
    if done.returncode:
        raise Refused("claude stop failed: {}".format((done.stderr or done.stdout).strip()))
    deadline = time.monotonic() + wait
    while running(session_id):
        if time.monotonic() > deadline:
            raise Refused("session still open here {}s after claude stop".format(wait))
        time.sleep(1)


def wait_closed(session_id, limit, tell=None):
    """Block until the owner has left the session here: how a session moves itself.

    A terminal session closes on /exit. A background session only detaches on /exit, so once it is
    between turns with no one attached it is stopped here; the result says so."""
    state = wait_left(session_id, limit, tell=tell)
    if state and state.get("kind") == "bg":
        stop_here(session_id)
        return {"stopped_here": True, "background_commands_stopped": state.get("status") == "shell"}
    deadline = time.monotonic() + limit
    while running(session_id):
        if time.monotonic() > deadline:
            raise Refused("session {} still open after {}s; nothing moved".format(session_id[:8], limit))
        time.sleep(2)
    return {}


def remote_facts(host):
    """Remote home and tools; refuses before any transfer when a required one is missing."""
    out = ssh(host, 'printf "%s\\n" "$HOME"; for t in rsync python3; do printf "%s=%s\\n" $t '
                    '"$(command -v $t)"; done; printf "claude=%s\\n" "$(bash -lc "command -v claude")"')
    lines = out.splitlines()
    tools = dict(line.split("=", 1) for line in lines[1:] if "=" in line)
    missing = [t for t in ("rsync", "python3", "claude") if not tools.get(t)]
    version = ssh(host, "rsync --version | head -1", check=False)
    found = re.search(r"version (\d+)\.(\d+)\.(\d+)", version)
    if tools.get("rsync") and not (found and tuple(map(int, found.groups())) >= (3, 2, 3)):
        missing.append("rsync 3.2.3+ (has {})".format(version.strip()))
    if missing:
        raise Refused("{} lacks {}; nothing moved".format(host, ", ".join(missing)))
    return lines[0]


def move_out(source, host, workspace=None, to_dir=None, start=True, after_exit=0, window=True, stop=False):
    path = source_path(source)
    sid = path.stem
    left = {}
    notice_for(sid)
    if after_exit:
        name_before = session_name(sid, [])
        left = wait_closed(sid, after_exit, tell=notify)
    else:
        name_before = None
    name_before = name_before or session_name(sid, [])  # the registry entry goes with the process
    if stop:
        stop_here(sid)
    if running(sid):
        raise Refused("session {} is open on this machine; exit it (/exit) first".format(sid[:8]))
    previous = load_record(sid)
    if previous and previous["state"] == "away":
        raise Refused("session is already on {} since {}".format(previous["host"], previous["moved_at"]))
    if previous and previous["state"] == "sending" and previous["host"] != host:
        raise Refused("a move to {} is unfinished; rerun it to that host".format(previous["host"]))
    resuming = previous if previous and previous["state"] == "sending" else None
    records = read_records(path)
    cwd = first_cwd(records)
    name = title(records, sid)
    home = remote_facts(host)
    if running(sid, host):
        raise Refused("session is open on {}; exit it there first; nothing moved".format(host))
    # A repeat trip to the same host returns to the same place, even if the default name changed.
    last = previous if previous and previous["host"] == host else {}
    if workspace:
        local_root = str(Path(workspace).expanduser().resolve())
        resolved_cwd = str(Path(cwd).resolve())
        if not inside(resolved_cwd, local_root):
            raise Refused("session cwd {} is not inside workspace {}".format(cwd, local_root))
        local_home = str(Path.home())
        same = (last.get("workspace") or {}).get("local") == local_root
        remote_root = to_dir or (last["workspace"]["remote"] if same else
                                 home + local_root[len(local_home):] if inside(local_root, local_home)
                                 else home + "/moved-sessions/" + name)
        remote_cwd = remote_root + resolved_cwd[len(local_root):]
        if not (previous and previous.get("workspace", {}).get("remote") == remote_root):
            taken = ssh(host, "test -d {0} && ls -A {0} | head -1".format(shlex.quote(remote_root)), check=False)
            if taken.strip():
                raise Refused("{}:{} already exists and is not empty; pass --to-dir".format(host, remote_root))
    else:
        local_root = remote_root = None
        remote_cwd = to_dir or (last["remote_cwd"] if last and not last.get("workspace")
                                else home + "/moved-sessions/" + name)
    remote_project = "{}/.claude/projects/{}".format(home, project_key(remote_cwd))
    trip = LEDGER / sid / ("out-" + stamp())
    trip.mkdir(parents=True)

    # A stale copy from an earlier trip may be extended, never replaced by something else.
    existing = ssh(host, "ls {}/.claude/projects/*/{}.jsonl 2>/dev/null".format(home, sid), check=False).split()
    if existing:
        if existing != [remote_project + "/" + sid + ".jsonl"]:
            raise Refused("{} already holds this session at {}".format(host, ", ".join(existing)))
        rsync("{}:{}".format(host, existing[0]), str(trip / "remote-before.jsonl"))
        extension(remap(read_records(trip / "remote-before.jsonl"), remote_cwd, cwd), records)

    record = {"id": sid, "title": name, "state": "sending", "host": host, "moved_at": stamp(),
              "local_transcript": str(path), "local_cwd": cwd, "local_lines": len(records),
              "remote_transcript": "{}/{}.jsonl".format(remote_project, sid), "remote_cwd": remote_cwd,
              "remote_home": home, "workspace": {"local": local_root, "remote": remote_root} if local_root else {},
              "claude_args": permission_args(records),
              "trips": (previous or {}).get("trips", []) + [trip.name]}
    if resuming and (resuming["remote_cwd"], resuming["workspace"]) != (remote_cwd, record["workspace"]):
        raise Refused("an unfinished move went to {}; rerun it with the same --workspace/--to-dir"
                      .format(resuming["remote_cwd"]))
    # Recorded before the first remote change, so a failed send can be finished by rerunning it.
    save_record(record)

    def backup(kind):
        return "--backup-dir={}/{}/{}/replaced-{}/{}".format(home, REMOTE_LEDGER, sid, trip.name, kind)

    ssh(host, "mkdir -p {} {}".format(shlex.quote(remote_project), shlex.quote(remote_cwd)))
    sent = {}
    if local_root:
        sent["workspace"] = len(rsync("--backup", backup("workspace"), *excludes(), local_root + "/",
                                      "{}:{}/".format(host, remote_root)))
    remote_sidecars = move_sidecars(Path(remote_project) / (sid + ".jsonl"), sid)
    for (kind, src), (_, dst) in zip(move_sidecars(path, sid), remote_sidecars):
        if src.exists():
            dst = sidecar_at(home, kind, sid, dst)
            sent[kind] = len(rsync("--mkpath", "--backup", backup(kind), str(src) + "/",
                                   "{}:{}/".format(host, dst)))
    staged = trip / (sid + ".jsonl")
    record["name"], outgoing = carry_name(remap(records, cwd, remote_cwd), sid, name_before)
    staged.write_text(dump(outgoing), encoding="utf-8")
    staged.chmod(0o600)
    rsync("--backup", backup("transcript"), str(staged), "{}:{}/".format(host, remote_project))
    if running(sid) or len(read_records(path)) != len(records):
        raise Refused("session was opened here during the move; the remote copy is behind. "
                      "Exit it and rerun the same command")

    record.update(state="away", sent=sent, home=home_note(record))
    save_record(record)
    remote_cmd = "cd {} && claude --resume {} {}".format(shlex.quote(remote_cwd), sid,
                                                         " ".join(record["claude_args"])).strip()
    record["resume"] = "ssh -t {} {}".format(host, shlex.quote(remote_cmd))
    if not start:
        record["started"] = "not started"
    else:
        try:
            record["started"] = start_remote(record)
            if window:
                record["window"] = open_window(record)
        except Refused as error:
            record["started"] = "moved, but starting it failed: {}".format(error)
    notice_for(sid, host=host, name=record.get("name"))
    opened = record["started"].startswith("attach:") or record["started"].startswith("already open")
    notify("{} is on {} now, in {}.{}".format(
        sid[:8], host, remote_cwd,
        " Swipe-reply to reach it there." if opened else " It is not running there yet: " + record["started"]))
    return record


TRUST_PY = r"""
import json, os, shutil, sys
path, folder, backup = os.path.expanduser("~/.claude.json"), sys.argv[1], sys.argv[2]
data = json.load(open(path))
entry = data.setdefault("projects", {}).setdefault(folder, {})
if entry.get("hasTrustDialogAccepted"):
    print("already trusted")
    sys.exit(0)
os.makedirs(os.path.dirname(backup), exist_ok=True)
shutil.copy2(path, backup)
entry["hasTrustDialogAccepted"] = True
tmp = path + ".move-session.tmp"
with open(tmp, "w") as stream:
    json.dump(data, stream, indent=2)
os.chmod(tmp, os.stat(path).st_mode & 0o777)
os.replace(tmp, path)
print("trusted; previous ~/.claude.json kept at " + backup)
"""


def trusted_here(folder):
    """Whether Claude on this machine trusts the folder or a folder above it."""
    try:
        projects = json.loads((Path.home() / ".claude.json").read_text()).get("projects", {})
    except (OSError, ValueError):
        return False
    path = Path(folder)
    return any(projects.get(str(p), {}).get("hasTrustDialogAccepted") for p in [path] + list(path.parents))


def carry_trust(record):
    """Trust the remote folder only when the user already trusts its source folder here."""
    source = (record["workspace"] or {}).get("local") or record["local_cwd"]
    if not trusted_here(source):
        raise Refused("{} is not trusted on this machine, so its copy is not trusted on {} either; "
                      "run `claude` once in {} there and accept the prompt, then `start`"
                      .format(source, record["host"], record["remote_cwd"]))
    backup = "{}/{}/{}/claude.json.before-trust-{}".format(record["remote_home"], REMOTE_LEDGER,
                                                          record["id"], stamp())
    return ssh(record["host"], "python3 -c {} {} {}".format(
        shlex.quote(TRUST_PY), shlex.quote(record["remote_cwd"]), shlex.quote(backup))).strip()


# Opens a terminal on the remote user's desktop, borrowing the display settings of their desktop shell.
WINDOW_PY = r"""
import os, shutil, subprocess, sys
shells = {"plasmashell", "gnome-shell", "xfce4-session", "cinnamon", "mate-session", "lxqt-session",
          "kwin_x11", "kwin_wayland", "budgie-wm"}
env = None
for pid in os.listdir("/proc"):
    try:
        if not pid.isdigit() or os.stat("/proc/" + pid).st_uid != os.getuid():
            continue
        if open("/proc/%s/comm" % pid).read().strip() not in shells:
            continue
        raw = open("/proc/%s/environ" % pid, "rb").read().split(b"\0")
    except OSError:
        continue
    env = dict(x.decode(errors="replace").split("=", 1) for x in raw if b"=" in x)
    break
if not env or not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
    print("no desktop session is logged in there")
    sys.exit(0)
keys = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR",
        "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")
run = dict(os.environ, **{k: env[k] for k in keys if k in env})
desktop = run.get("XDG_CURRENT_DESKTOP", "").upper()
own = ["konsole"] if "KDE" in desktop else ["gnome-terminal", "ptyxis"] if "GNOME" in desktop else []
term = next((t for t in own + ["x-terminal-emulator", "konsole", "gnome-terminal", "xfce4-terminal", "xterm"]
             if shutil.which(t)), None)
if not term:
    print("no terminal program there")
    sys.exit(0)
command = ["bash", "-lc", sys.argv[1]]
argv = [term, "--"] + command if term in ("gnome-terminal", "ptyxis") else [term, "-e"] + command
subprocess.Popen(argv, env=run, cwd=os.path.expanduser("~"), stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
print("opened {} on {}".format(term, run.get("DISPLAY") or run.get("WAYLAND_DISPLAY")))
"""


def open_window(record):
    """A terminal on the remote desktop attached to the session; closing it only detaches."""
    inner = ('claude attach {0}; code=$?; [ $code -eq 0 ] && exit 0; '
             'read -p "claude attach {0} ended (exit $code: detached, stopped or moved). Press Enter to close."'
             ).format(record["id"][:8])
    return ssh(record["host"], "python3 -c {} {}".format(shlex.quote(WINDOW_PY), shlex.quote(inner))).strip()


def remote_claude(host, cwd, *args, timeout=120):
    return ssh(host, "cd {} && bash -lc {}".format(
        shlex.quote(cwd), shlex.quote(" ".join(["claude"] + [shlex.quote(a) for a in args]))), timeout=timeout)


# The session a notice is about: set as soon as a verb knows it, moved with the session.
NOTICE_FOR = {}


def text_host():
    """This machine's name in /text, the host a notice's return address names for a session here."""
    try:
        return json.loads((Path.home() / ".devdroid" / "text" / "config.json").read_text())["host"]
    except (OSError, ValueError, KeyError):
        return os.uname().nodename


def notice_for(session_id, host=None, name=None):
    """Point notices at this session on this machine (host None) or on a host: a swipe-reply reaches it."""
    NOTICE_FOR.update(id=session_id, host=host or text_host(),
                      name=name or NOTICE_FOR.get("name") or session_name(session_id, []) or session_id[:8])


def notify(text):
    """Tell the owner on WhatsApp through /text when it is installed here; a move never depends on it.

    The notice is stamped as the session it is about, at the machine it runs on now, so a swipe-reply
    reaches that session; the session that started the move may be gone."""
    script = Path.home() / ".devdroid" / "text" / "runtime" / "scripts" / "text.cjs"
    if not script.is_file() or os.environ.get("MOVE_SESSION_QUIET"):
        return False
    argv = ["node", str(script), "send", "me", "move-session: " + text]
    if NOTICE_FOR.get("id"):
        argv += ["--uuid", NOTICE_FOR["id"], "--agent", "claude", "--target-host", NOTICE_FOR["host"],
                 "--as", NOTICE_FOR["name"]]
    env = {k: v for k, v in os.environ.items() if k != "TEXT_TARGET"}
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=env)
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def home_note(record):
    """Tell the moved session, on its host, how to ask this machine to bring it home."""
    try:
        me = json.loads(subprocess.run(["tailscale", "status", "--self", "--json"], capture_output=True,
                                       text=True, timeout=10).stdout)["Self"]["DNSName"].split(".")[0]  # MagicDNS short name, as ssh configs know it
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        me = os.uname().nodename
    here = "{}@{}".format(getpass.getuser(), me)
    remote_cmd = " ".join(shlex.quote(a) for a in ["python3", str(Path(__file__).resolve()), "back", record["id"],
                                                     "--stop", "--after-idle", "86400"])
    note = {"id": record["id"], "home": here, "back": "ssh {} {}".format(here, shlex.quote(remote_cmd))}
    path = "{}/{}/{}/home.json".format(record["remote_home"], REMOTE_LEDGER, record["id"])
    ssh(record["host"], "mkdir -p {} && cat > {}".format(shlex.quote(str(Path(path).parent)), shlex.quote(path)),
        input=json.dumps(note, indent=2) + "\n")
    return note


def start_remote(record):
    """Reopen it as a Claude background session there: `claude agents` lists it, `claude attach` opens it."""
    host, sid = record["host"], record["id"]
    if running(sid, host):
        return "already open on {}".format(host)
    record["trust"] = carry_trust(record)
    record["job_state"] = remap_remote_job(record)
    args = ["--bg", "--resume", sid]
    # A session that already ran in the background there keeps its saved options; flags would start a copy.
    if not ssh(host, "test -d ~/.claude/jobs/{} && echo yes".format(sid[:8]), check=False).strip():
        args += record["claude_args"]
    out = remote_claude(host, record["remote_cwd"], *args)
    started = re.search(r"backgrounded \S+ ([0-9a-f]{8})", out)
    if started and started[1] != sid[:8]:
        remote_claude(host, record["remote_cwd"], "stop", started[1])
        raise Refused("resuming started a copy ({}), which was stopped".format(started[1]))
    deadline = time.monotonic() + 30
    while not running(sid, host):
        if time.monotonic() > deadline:
            raise Refused("claude --bg returned but the session is not open: {}".format(out.strip()[-300:]))
        time.sleep(1)
    pin_name(host, sid, record.get("name"))
    return "attach: ssh -t {} {}".format(host, shlex.quote("bash -lc 'claude attach {}'".format(sid[:8])))


# Run on the host: mark the carried name as the person's own, in the background job state and the live
# registry, as /rename does. Without this, Claude treats a name it read back from the transcript as its
# own guess and replaces it with a generated one.
PIN_NAME = r"""
import json, pathlib, sys
sid, name = sys.argv[1], sys.argv[2]
home = pathlib.Path.home() / ".claude"
files = [home / "jobs" / sid[:8] / "state.json"] + sorted((home / "sessions").glob("*.json"))
for path in files:
    try:
        row = json.loads(path.read_text())
    except (OSError, ValueError):
        continue
    if row.get("sessionId") == sid:
        row.update(name=name, nameSource="user")
        path.write_text(json.dumps(row))
"""


def pin_name(host, sid, name):
    """Keep the session's name after the move, so Claude does not replace it with a generated one."""
    if name:
        ssh(host, "python3 - {} {}".format(shlex.quote(sid), shlex.quote(name)), check=False, input=PIN_NAME)


def stop_remote(record, wait=30):
    """Close the remote session with `claude stop`, only between turns. Says whether background
    commands were running, since stopping the session stops them."""
    host, sid = record["host"], record["id"]
    state = running(sid, host)
    if not state:
        return None
    if state.get("status") not in BETWEEN_TURNS:
        raise Refused("session is {} on {}; let it finish first".format(state.get("status"), host))
    remote_claude(host, record["remote_cwd"], "stop", sid[:8])
    deadline = time.monotonic() + wait
    while running(sid, host):
        if time.monotonic() > deadline:
            raise Refused("session still open on {} {}s after claude stop; exit it there".format(host, wait))
        time.sleep(1)
    return {"stopped_on": host, "background_commands_stopped": state.get("status") == "shell"}


def commit_transcript(local, text):
    """Replace the local transcript with text atomically; the caller keeps the old bytes."""
    tmp = local.with_name("." + local.name + ".move-session.tmp")
    with tmp.open("x", encoding="utf-8") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.chmod(local.stat().st_mode & 0o777)
    os.replace(str(tmp), str(local))


def open_home_window(record):
    """A terminal on this machine's desktop with the session resumed in it."""
    if not os.path.isdir(record["local_cwd"]):
        return "not opened: {} no longer exists here; resume from another folder".format(record["local_cwd"])
    command = resume_command(record["id"], record["local_cwd"], record["claude_args"])
    if sys.platform == "darwin":
        script = ('on run argv\ntell application "Terminal"\ndo script (item 1 of argv)\nactivate\n'
                  'end tell\nend run')
        done = subprocess.run(["osascript", "-", command], input=script, capture_output=True, text=True,
                              env=clean_env())
        return "opened Terminal" if done.returncode == 0 else "Terminal failed: " + done.stderr.strip()
    done = subprocess.run([sys.executable, "-c", WINDOW_PY, command], capture_output=True, text=True,
                          env=clean_env())
    return done.stdout.strip() or done.stderr.strip()


def move_back(session_id, stop=False, keep_both=False, window=True, after_exit=0, after_idle=0):
    rsync_binary()
    record = load_record(session_id)
    if not record or record["state"] != "away":
        raise Refused("no move record says {} is away".format(session_id))
    host, sid = record["host"], record["id"]
    notice_for(sid, host=host, name=record.get("name"))
    if after_exit:
        wait_closed(sid, after_exit, tell=notify)
    if running(sid):
        raise Refused("session is open on this machine too; exit it here first")
    if after_idle:
        wait_left(sid, after_idle, host=host, tell=notify)
    stopped = None
    if stop or after_idle:
        stopped = stop_remote(record)
    elif running(sid, host):
        raise Refused("session is still open on {}; exit it there or pass --stop".format(host))
    trip = LEDGER / sid / ("back-" + stamp())
    trip.mkdir(parents=True)
    local = Path(record["local_transcript"])
    before = local.read_text(encoding="utf-8")
    (trip / "local-before.jsonl").write_text(before, encoding="utf-8")  # kept: the transcript as it was
    rsync("{}:{}".format(host, record["remote_transcript"]), str(trip / "remote.jsonl"))
    local_records = read_records(local)
    remote_records = remap(read_records(trip / "remote.jsonl"), record["remote_cwd"], record["local_cwd"])
    try:
        tail = extension(local_records, remote_records)
        text = before + ("" if not before or before.endswith("\n") else "\n") + dump(tail)
        merged = {"appended": len(tail)}
    except Refused as diverged:
        if not keep_both:
            raise Refused("{}. Nothing changed; --keep-both puts the remote turns first and this "
                          "machine's after them".format(diverged))
        k, remote_tail, local_tail = graft(local_records, remote_records)
        lines = before.splitlines(keepends=True)
        if len(lines) != len(local_records):
            raise Refused("local transcript lines do not match its records; nothing changed")
        shared = "".join(lines[:k])
        text = shared + ("" if not shared or shared.endswith("\n") else "\n") + dump(remote_tail) + dump(local_tail)
        merged = {"shared": k, "remote_turn_lines": len(remote_tail), "local_turn_lines": len(local_tail)}
    pulled = {}
    if record["workspace"]:
        pulled["workspace"] = rsync("--backup", "--backup-dir=" + str(trip / "replaced" / "workspace"),
                                    *excludes(), "{}:{}/".format(host, record["workspace"]["remote"]),
                                    record["workspace"]["local"] + "/")
    remote_sidecars = move_sidecars(Path(record["remote_transcript"]), sid)
    for (kind, dst), (_, src) in zip(move_sidecars(local, sid), remote_sidecars):
        src = sidecar_at(record["remote_home"], kind, sid, src)
        if ssh(host, "test -d {} && echo yes".format(shlex.quote(str(src))), check=False).strip():
            pulled[kind] = rsync("--mkpath", "--backup", "--backup-dir=" + str(trip / "replaced" / kind),
                                 "{}:{}/".format(host, src), str(dst) + "/")
    if "jobs" in pulled:
        pulled["jobs_state"] = remap_local_job(record)
    # Files are home; the transcript goes last, only if neither side touched it meanwhile.
    if running(sid) or running(sid, host) or local.read_text(encoding="utf-8") != before:
        raise Refused("session was opened during the return; files were pulled (replaced copies in {}), "
                      "transcript unchanged. Exit it and rerun back".format(trip))
    commit_transcript(local, text)
    record.update(state="home", returned_at=stamp(), merged=merged, trips=record["trips"] + [trip.name])
    save_record(record)
    result = {"id": sid, "merged": merged, "backups": str(trip),
              "pulled": {k: (len(v) if isinstance(v, list) else v) for k, v in pulled.items()},
              "workspace_changes": pulled.get("workspace", [])[:40],
              "resume": "cd {} && claude --resume {}".format(shlex.quote(record["local_cwd"]), sid)}
    if stopped:
        result["stopped"] = stopped
    if window:
        result["window"] = open_home_window(record)
    notice_for(sid)
    notify("{} is home from {} ({}).{}{}".format(
        sid[:8], host, ", ".join("{} {}".format(v, k.replace("_", " ")) for k, v in merged.items()),
        " " + result["window"].capitalize() + "." if result.get("window") else "",
        " Background commands it had running there were stopped." if (stopped or {}).get("background_commands_stopped") else ""))
    return result


def start_away(session_id, window=True):
    record = load_record(session_id)
    if not record or record["state"] != "away":
        raise Refused("no move record says {} is away".format(session_id))
    started = start_remote(record)
    save_record(record)
    return {"id": record["id"], "started": started, "trust": record.get("trust"), "job_state": record.get("job_state"),
            "window": open_window(record) if window else None}


def check(session_id):
    """Load the moved session on the remote in a throwaway fork and ask about its start."""
    record = load_record(session_id)
    if not record or record["state"] != "away":
        raise Refused("no move record says {} is away".format(session_id))
    ask = "Without using tools, quote the first eight words of the first message I sent in this conversation."
    answer = ssh(record["host"], "cd {} && bash -lc {}".format(
        shlex.quote(record["remote_cwd"]), shlex.quote("claude -p --resume {} --fork-session "
                                                       "--no-session-persistence {}".format(
                                                           record["id"], shlex.quote(ask)))), timeout=600)
    first = next((r for r in read_records(Path(record["local_transcript"]))
                  if r.get("type") == "user" and not r.get("isMeta")), {})
    content = (first.get("message") or {}).get("content")
    text = content if isinstance(content, str) else " ".join(
        b.get("text", "") for b in content or [] if isinstance(b, dict))
    return {"remote_answer": answer.strip(), "local_first_message": " ".join(text.split()[:12])}


def report_refusal(error):
    """A detached waiter has no one reading its stdout: a refusal also goes to the owner."""
    if os.environ.get("MOVE_SESSION_WAITER"):
        notify("gave up, nothing moved: {}".format(error))


def detach_waiter(session_id, verb):
    """Rerun this command in its own process session, so it outlives the session it waits for."""
    log = LEDGER / session_id / (verb + "-waiter.log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as stream:
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve())] + sys.argv[1:],
                                 env=clean_env(MOVE_SESSION_WAITER="1"), stdin=subprocess.DEVNULL,
                                 stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    return {"waiting": session_id, "verb": verb, "waiter_pid": child.pid, "log": str(log)}


def resolve(arg):
    """A full id, a transcript path, or a prefix matching exactly one session."""
    if arg.endswith(".jsonl"):
        return Path(arg).stem
    ids = {p.parent.name for p in LEDGER.glob(arg + "*/record.json")}
    ids |= {p.stem for p in (CLAUDE_DIR / "projects").glob("*/" + arg + "*.jsonl")}
    if arg in ids:
        return arg
    if len(ids) != 1:
        raise Refused("{} matches {} sessions; give more of the id".format(arg, len(ids)))
    return ids.pop()


def status():
    rows = []
    for path in sorted(LEDGER.glob("*/record.json")):
        r = json.loads(path.read_text())
        rows.append({"id": r["id"][:8], "title": r["title"], "state": r["state"], "host": r["host"],
                     "workspace": bool(r["workspace"]), "since": r.get("returned_at") or r["moved_at"]})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("plan", help="Report what moving this session would need; changes nothing")
    p.add_argument("session")
    p = sub.add_parser("out", help="Send the session (and optionally its workspace) to a host")
    p.add_argument("session")
    p.add_argument("--host", required=True)
    p.add_argument("--workspace", help="Local folder to carry with it; must contain the session cwd")
    p.add_argument("--to-dir", help="Remote folder for the workspace (or the cwd, without one)")
    p.add_argument("--no-start", action="store_true", help="Do not reopen it in the background on the host")
    p.add_argument("--no-window", action="store_true", help="Do not open a terminal on the host's desktop")
    p.add_argument("--after-exit", type=int, default=0, metavar="SECONDS",
                   help="Wait up to SECONDS for the session to close here, then move it (terminal sessions)")
    p.add_argument("--stop", action="store_true",
                   help="Close a background session here first (claude stop) if it is idle")
    p = sub.add_parser("start", help="Reopen an away session in the background on its host")
    p.add_argument("session")
    p.add_argument("--no-window", action="store_true", help="Do not open a terminal on the host's desktop")
    p = sub.add_parser("back", help="Bring an away session home: append new turns, pull files")
    p.add_argument("session")
    p.add_argument("--stop", action="store_true", help="Close the remote session first (claude stop) if it is idle")
    p.add_argument("--keep-both", action="store_true",
                   help="If it was continued here too, put the remote turns first and this machine's after them")
    p.add_argument("--no-window", action="store_true", help="Do not open a Terminal here with the session resumed")
    p.add_argument("--after-exit", type=int, default=0, metavar="SECONDS",
                   help="Detach; wait up to SECONDS for the session to close on this machine, then bring it home")
    p.add_argument("--after-idle", type=int, default=0, metavar="SECONDS",
                   help="Detach; wait up to SECONDS for the remote session to go idle, then bring it home "
                        "(how a moved session asks to go home)")
    p = sub.add_parser("check", help="Prove the away session loads on the host (one model call)")
    p.add_argument("session")
    sub.add_parser("status", help="List moved sessions")
    args = parser.parse_args()
    sid = resolve(args.session) if getattr(args, "session", None) else None
    waits = getattr(args, "after_exit", 0) or getattr(args, "after_idle", 0)
    if waits and not os.environ.get("MOVE_SESSION_WAITER"):
        result = detach_waiter(sid, args.verb)
    elif args.verb == "plan":
        result = plan(sid)
    elif args.verb == "out":
        result = move_out(sid, args.host, args.workspace, args.to_dir, not args.no_start, args.after_exit,
                          not args.no_window, args.stop)
    elif args.verb == "start":
        result = start_away(sid, not args.no_window)
    elif args.verb == "back":
        result = move_back(sid, args.stop, args.keep_both, not args.no_window, args.after_exit, args.after_idle)
    elif args.verb == "check":
        result = check(sid)
    else:
        result = status()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (Refused, ValueError, OSError, subprocess.TimeoutExpired) as error:
        print("REFUSED: {}".format(error), file=sys.stderr)
        report_refusal(error)
        sys.exit(1)
