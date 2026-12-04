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
import hashlib
import uuid as uuid_mod
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fork-session" / "scripts"))
from claude_fork import CLAUDE_DIR, fork_session, sidecars, source_path  # noqa: E402
# What a session is on disk, shared with fork-session.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import claude_session  # noqa: E402
from claude_session import (WORKTREE_KEYS, dump, map_path, merge_memory, project_key, project_memory,  # noqa: E402,F401
                            read_records, remap, remap_paths, subagent_worktrees)

LEDGER = Path.home() / ".devdroid" / "move-session"
REMOTE_LEDGER = ".devdroid/move-session"  # relative to the remote home
# Platform-built folders: rebuilt on the target, never carried either way.
EXCLUDES = [".venv", "venv", "node_modules", "__pycache__", "*.pyc", ".pytest_cache", ".DS_Store"]
# Git worktrees contain machine-local absolute paths, so exclude them from raw rsync copies.
# carry_worktrees transfers them through git when their repository travels. Exclusions are anchored
# at the workspace root.
PATH_EXCLUDES = ["/.claude/worktrees/", "/.git/worktrees/"]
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


# /ask owns session reopen state; transfer callers depend on that public helper.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ask" / "scripts"))
from session_reopen import SESSION_MARKERS, carry_record, session_crons
from session_registry import machines, publish_location, location_payload, WRITE_LOCATION_PY
import session_registry


def clean_env(**extra):
    """This process's environment without another session's markers."""
    env = {k: v for k, v in os.environ.items() if k not in SESSION_MARKERS}
    env.update(extra)
    return env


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

def extension(base, longer):
    """Records `longer` adds after `base`; refuses unless base is an exact prefix."""
    for i, record in enumerate(base):
        if i >= len(longer) or longer[i] != record:
            raise Refused("transcripts diverge at line {} (local {} lines, remote {}): the session "
                          "was continued on both machines".format(i + 1, len(base), len(longer)))
    return longer[len(base):]


def first_time(records):
    return min((r["timestamp"] for r in records if r.get("timestamp")), default="")


def graft(local, remote):
    """Both sides continued after a shared start. The block that began earlier goes first and the
    later one is re-linked onto its last message, so a resumed session wakes on its newest turns.
    Returns (shared count, first block, second block, which side came first)."""
    k = 0
    while k < min(len(local), len(remote)) and local[k] == remote[k]:
        k += 1
    remote_tail, local_tail = copy.deepcopy(remote[k:]), copy.deepcopy(local[k:])
    if not remote_tail:
        return k, [], local_tail, "remote"
    if not local_tail:
        return k, remote_tail, [], "remote"
    local_first = bool(first_time(local_tail)) and first_time(local_tail) < first_time(remote_tail)
    first, second = (local_tail, remote_tail) if local_first else (remote_tail, local_tail)
    leaf = next((r["uuid"] for r in reversed(first) if r.get("uuid") and not r.get("isSidechain")), None)
    if not leaf:
        raise Refused("the earlier turns have no message to attach the later ones to")
    own = {r["uuid"] for r in second if r.get("uuid")}
    for record in second:
        parent = record.get("parentUuid")
        if parent and parent not in own and not record.get("isSidechain"):
            record["parentUuid"] = leaf
    return k, first, second, "local" if local_first else "remote"


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def shared_prefix(local, remote):
    k = 0
    while k < min(len(local), len(remote)) and local[k] == remote[k]:
        k += 1
    return k


def first_cwd(records):
    cwd = next((r["cwd"] for r in records if r.get("cwd")), None)
    if not cwd or not cwd.startswith("/"):
        raise Refused("transcript has no absolute cwd")
    return cwd


def last_of(records, kind, key):
    return next((r[key] for r in reversed(records) if r.get("type") == kind and r.get(key)), None)


def session_model(records):
    """The model the session last answered with. A restart must name it: Claude takes a resumed
    session's model from its active chain, and once compaction has cut the model record out of that
    chain it falls back to a default."""
    for record in reversed(records):
        model = (record.get("message") or {}).get("model") if record.get("type") == "assistant" else None
        if isinstance(model, str) and model.startswith("claude-"):
            return model
    return None


def start_flags(record, records=None):
    """Everything a start names, so nothing is left to Claude's defaults: permission, model, name."""
    model = record.get("model") or (session_model(records) if records else None)
    flags = list(record.get("claude_args") or [])
    if model:
        flags += ["--model", model]
    if record.get("name"):
        flags += ["--name", record["name"]]
    return flags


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

    Claude names a resumed session from its last agent-name record."""
    name = name or session_name(session_id, records)
    out = list(records)
    if name and last_of(records, "agent-name", "agentName") != name:
        out.append({"type": "agent-name", "agentName": name, "sessionId": session_id})
    return name, out


APPEND_PY = r"""
import glob, os, sys
lines = sys.stdin.read()
paths = glob.glob(os.path.expanduser("~/.claude/projects/*/" + sys.argv[1] + ".jsonl"))
if len(paths) != 1:
    sys.exit("transcript not found once: %d" % len(paths))
with open(paths[0], "a", encoding="utf-8") as f:
    f.write(lines)
print("appended")
"""


def carry_crons(record, host=None, records=None):
    """Before a start: write the session's jobs as they are now into its transcript there, so the start
    restores exactly those. Returns how many jobs, or None when it never had any. records, when given,
    are that transcript as just sent, saving a download."""
    sid = record["id"]
    if records is not None:
        pass
    elif host:
        text = at(host, ["bash", "-lc", "cat ~/.claude/projects/*/{}.jsonl".format(sid)], timeout=300)[1]
        records = [json.loads(l) for l in text.splitlines() if l.strip().startswith("{")]
    else:
        records = read_records(Path(record["local_transcript"]))
    carry = carry_record(records, sid)
    if carry is None:
        return None
    line = json.dumps(carry, ensure_ascii=False, separators=(",", ":")) + "\n"
    if host:
        ssh(host, "python3 -c {} {}".format(shlex.quote(APPEND_PY), sid), input=line)
    else:
        with open(record["local_transcript"], "a", encoding="utf-8") as stream:
            stream.write(line)
    return len(carry["attachment"]["tasks"])


def tool_uses(records, sidechains=False):
    """(tool name, input) for each tool call; a subagent's own transcript is all sidechain records."""
    for record in records:
        if record.get("isSidechain") and not sidechains:
            continue
        for block in (record.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield block.get("name") or "", block.get("input") or {}


# ---------- services the session leaves behind ----------
# A move often means the machine is about to go off. Anything the session started there that outlives
# it (an agent, a container, a funnel, a deployed route to it) goes down with that machine, so it is
# found in the transcript, checked live on that machine, and settled before the session leaves.

def _expand(token, command):
    """A $VAR token resolved from a VAR=value assignment earlier in the same command."""
    if not token.startswith("$"):
        return token
    found = re.search(r"\b{}=(\"[^\"]*\"|'[^']*'|[^\s;&|]+)".format(re.escape(token[1:].strip("{}"))), command)
    return found.group(1).strip("\"'") if found else None


def service_claims(records):
    """What the session started (blocks leaving while live) or only restarted (reported), by its commands."""
    claims = {}
    def add(kind, name, started, evidence):
        key = (kind, name)
        if key not in claims or (started and not claims[key]["started"]):
            claims[key] = {"kind": kind, "name": name, "started": started, "evidence": evidence[:160]}
    for name, args in tool_uses(records):
        if name != "Bash":
            continue
        command = args.get("command") or ""
        for line in command.splitlines():
            # the launchd domain is often written gui/$(id -u), with a space inside
            domain = r"(?:gui|user)/(?:\$\(id -u\)|\$UID|\d+)"
            for m in re.finditer(r"launchctl\s+(?:bootstrap\s+" + domain + r"|load(?:\s+-w)?)\s+(\S+)", line):
                plist = _expand(m.group(1).strip("\"'"), command)
                if plist and plist.endswith(".plist"):
                    add("launchd", os.path.basename(plist)[:-len(".plist")], True, line)
            for m in re.finditer(r"launchctl\s+kickstart\s+(?:-k\s+)?" + domain + r"/([\w.-]+)", line):
                add("launchd", m.group(1), False, line)
            for m in re.finditer(r"systemctl\s+--user\s+(enable|start|restart)(?:\s+--now)?\s+([\w@.-]+)", line):
                add("systemd", m.group(2), m.group(1) != "restart", line)
            if re.search(r"docker\s+run\b", line) and re.search(r"\s(-d|--detach)\b", line):
                m = re.search(r"--name[ =]([\w.-]+)", line)
                if m:
                    add("docker", m.group(1), True, line)
            for m in re.finditer(r"tailscale\s+(funnel|serve)\s+(?:--bg\s+)?--(?:https|http|tcp)[ =]?(\d+)", line):
                add("tailscale", "{} :{}".format(m.group(1), m.group(2)), True, line)
            if re.search(r"wrangler\s+(deploy|publish)\b", line):
                folder = re.search(r"\bcd\s+(\S+)\s*&&", line)
                add("cloudflare", "worker deployed from " + (folder.group(1) if folder else "?"), True, line)
            if re.search(r"(^|[;&|]\s*)crontab\s+(?!-l\b)", line):
                add("cron", "crontab", True, line)
            for m in re.finditer(r"\b(?:nohup|setsid)\s+([^&>|;\n]+)", line):
                add("process", m.group(1).strip()[:60], True, line)
    return list(claims.values())


# Runs on the machine the session is leaving: which of its services are still there, right now.
SERVICES_PY = r"""
import glob, json, os, socket, subprocess, sys
claims = json.load(sys.stdin)
def out(*argv):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        return done.returncode, done.stdout + done.stderr
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
cache = {}
def once(key, *argv):
    if key not in cache:
        cache[key] = out(*argv)
    return cache[key]
for c in claims:
    kind, name, live = c["kind"], c["name"], None
    if kind == "launchd":
        # listed with a PID means running; "-" is loaded but not running
        code, text = once("launchd", "launchctl", "list")
        rows = [l.split("\t") for l in text.splitlines()]
        live = None if code is None else any(r[-1] == name and r[0].strip().isdigit() for r in rows if len(r) == 3)
    elif kind == "systemd":
        code, text = out("systemctl", "--user", "is-active", name)
        live = None if code is None else text.strip() == "active"
    elif kind == "docker":
        # no docker, or a docker daemon that is not running, runs no containers
        code, text = once("docker", "docker", "ps", "--format", "{{.Names}}")
        live = False if code is None or "Cannot connect to the Docker daemon" in text else (
            None if code else name in text.split())
    elif kind == "tailscale":
        mode, port = name.split(" :")
        code, text = out("tailscale", mode, "status")
        live = None if code is None else (":" + port) in text
    elif kind == "cloudflare":
        # a worker whose config names this machine's address routes its traffic here
        folder = os.path.expanduser(name.split("worker deployed from ", 1)[-1])
        code, status = once("tailscale", "tailscale", "status", "--self", "--json")
        names = {socket.gethostname().split(".")[0].lower()}
        try:
            names.add(json.loads(status)["Self"]["DNSName"].rstrip(".").lower())
        except (ValueError, KeyError, TypeError):
            pass
        config = ""
        for f in glob.glob(os.path.join(folder, "wrangler.*")):
            try:
                config += open(f).read().lower()
            except OSError:
                pass
        if config and any(n and n in config for n in names):
            live, c["depends_on_this_machine"] = True, True
        elif ".ts.net" in config:
            live = False  # it routes to another machine's address
        else:
            live = None
    elif kind == "cron":
        code, text = out("crontab", "-l")
        live = None if code is None else any(l.strip() and not l.lstrip().startswith("#") for l in text.splitlines())
    elif kind == "process":
        code, text = once("ps", "ps", "-axo", "command")
        live = None if code is None else any(name in l for l in text.splitlines())
    c["live"] = live
print(json.dumps(claims))
"""


def host_services(records, host=None):
    """The session's services on this machine (host None) or on a host, each marked live True/False, or
    None when it cannot be checked here (a Cloudflare route). Gone ones are dropped."""
    claims = service_claims(records)
    if not claims:
        return []
    payload = json.dumps(claims)
    if host:
        text = ssh(host, "python3 -c {}".format(shlex.quote(SERVICES_PY)), input=payload, check=False)
    else:
        text = subprocess.run([sys.executable, "-c", SERVICES_PY], input=payload, capture_output=True, text=True,
                              timeout=120).stdout
    try:
        checked = json.loads(text)
    except ValueError:
        checked = [dict(c, live=None) for c in claims]
    return [c for c in checked if c["live"] is not False]


def settle_services(records, host=None, leaving=False, accept_down=()):
    """What leaving would take down. With leaving, refuses while a service the session started is still
    there and not accepted down by name: move it or hand it over first."""
    services = host_services(records, host)
    blocking = [s for s in services if s["started"] and s["name"] not in accept_down]
    if leaving and blocking:
        raise Refused("this session started services that still run {}: {}. Move or hand each over first, "
                      "or name it with --accept-down to let it go down; nothing moved".format(
                          "on " + host if host else "here",
                          "; ".join("{} {} ({})".format(s["kind"], s["name"], "running" if s["live"] else "unknown")
                                    for s in blocking)))
    return services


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
    return ["--exclude=" + pattern for pattern in EXCLUDES + PATH_EXCLUDES]


# ---------- git workspaces ----------
# Once both sides have the repo, it travels through git: copying .git over the other side replaces
# that side's branches with these and drops commits made there.

def at(host, argv, check=False, input=None, timeout=300):
    """Run argv here (host None) or on a host; (exit code, stdout, stderr)."""
    if host:
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", host, " ".join(shlex.quote(a) for a in argv)],
                              capture_output=True, text=True, input=input, timeout=timeout)
    else:
        done = subprocess.run(argv, capture_output=True, text=True, input=input, timeout=timeout)
    if check and done.returncode:
        raise Refused("{} failed{}: {}".format(" ".join(argv[:3]), " on " + host if host else "",
                                               (done.stderr or done.stdout).strip()[-300:]))
    return done.returncode, done.stdout, done.stderr


def is_repo(root, host=None):
    """Whether root is the top of a git checkout here or on a host."""
    # An empty prefix means root is the checkout's top directory. Git resolves path aliases,
    # including macOS /var and /private/var.
    code, out, _ = at(host, ["git", "-C", root, "rev-parse", "--show-prefix"])
    return code == 0 and out.strip() == ""


def git(root, host, *args, check=True):
    return at(host, ["git", "-C", root, *args], check=check)


def git_sync(src, dst, name, trip, backup_dir, transport=None, extra_excludes=(), follow_worktree=False):
    """Bring a git workspace from src to dst, each (host or None, root): commits through git into
    dst's refs/remotes/<name>/*, the checked-out branch fast-forwarded only when dst has not moved on,
    src's uncommitted edits as a patch, and untracked or ignored files copied without .git or tracked
    files. Nothing on dst is lost: a diverged branch stays and the result says what to merge."""
    (src_host, src_root), (dst_host, dst_root) = src, dst
    result = {}
    branch = git(src_root, src_host, "rev-parse", "--abbrev-ref", "HEAD")[1].strip()
    src_head = git(src_root, src_host, "rev-parse", "HEAD")[1].strip()
    refspec = "+refs/heads/*:refs/remotes/{}/*".format(name)
    specs = [refspec] + (["+HEAD:refs/remotes/{}/detached-HEAD".format(name)] if branch == "HEAD" else [])
    if dst_host and transport == "bundle":
        bundle = trip / ("sync-" + uuid_mod.uuid4().hex + ".bundle")
        git(src_root, None, "bundle", "create", str(bundle), "--branches", "HEAD")
        remote_bundle = backup_dir.removeprefix("--backup-dir=").rstrip("/") + "/" + bundle.name
        rsync("--mkpath", str(bundle), "{}:{}".format(dst_host, remote_bundle))
        git(dst_root, dst_host, "fetch", "--quiet", remote_bundle, *specs)
    elif dst_host:  # out: push from here into the host's remote-tracking refs, never its own branches
        git(src_root, None, "push", "--quiet", "{}:{}".format(dst_host, dst_root), *specs)
    else:         # back: fetch from the host into ours
        git(dst_root, None, "fetch", "--quiet", "{}:{}".format(src_host, src_root), *specs)
    here_branch = git(dst_root, dst_host, "rev-parse", "--abbrev-ref", "HEAD")[1].strip()
    dst_head = git(dst_root, dst_host, "rev-parse", "HEAD")[1].strip()
    ref = "refs/remotes/{}/{}".format(name, "detached-HEAD" if branch == "HEAD" else branch)
    if here_branch != branch and not follow_worktree:
        result["commits"] = "on {} there and {} here; its commits are in {}".format(branch, here_branch, ref)
    elif dst_head == src_head:
        result["commits"] = "same commit"
    elif git(dst_root, dst_host, "merge-base", "--is-ancestor", dst_head, src_head, check=False)[0] == 0:
        code, _, err = git(dst_root, dst_host, "merge", "--ff-only", "--quiet", ref, check=False)
        result["commits"] = "fast-forwarded to {}".format(src_head[:8]) if code == 0 else \
            "not fast-forwarded ({}); its commits are in {}".format(err.strip()[-160:], ref)
    elif git(dst_root, dst_host, "merge-base", "--is-ancestor", src_head, dst_head, check=False)[0] == 0:
        result["commits"] = "already ahead of it"
    else:
        result["commits"] = "both sides committed: {} is left as it was; merge {} to combine".format(branch, ref)
    # Uncommitted edits travel as a patch, applied only onto the same commit in a clean tree.
    patch = git(src_root, src_host, "diff", "HEAD", "--binary")[1]
    if patch.strip():
        kept = trip / "uncommitted-{}.patch".format(name)
        kept.write_text(patch, encoding="utf-8")
        same = git(dst_root, dst_host, "rev-parse", "HEAD")[1].strip() == src_head
        clean = git(dst_root, dst_host, "diff", "HEAD", "--quiet", check=False)[0] == 0
        applied = same and clean and at(dst_host, ["git", "-C", dst_root, "apply", "--binary", "-"],
                                        input=patch)[0] == 0
        result["uncommitted"] = "applied" if applied else "kept at {} (not applied: {})".format(
            kept, "different commit" if not same else "changes here" if not clean else "did not apply")
    # Untracked and ignored files: everything but .git and what git tracks.
    tracked = git(src_root, src_host, "ls-files")[1].splitlines()
    exclude_file = trip / "tracked-{}.txt".format(name)
    exclude_file.write_text("".join("/" + re.sub(r"([\[\]*?\\])", r"\\\1", f) + "\n" for f in tracked),
                            encoding="utf-8")
    source = "{}:{}/".format(src_host, src_root) if src_host else src_root + "/"
    target = "{}:{}/".format(dst_host, dst_root) if dst_host else dst_root + "/"
    # /.git without a slash: in a worktree .git is a file naming this machine's repo, never copied.
    result["files"] = rsync("--backup", backup_dir, *excludes(), "--exclude=/.git",
                            *["--exclude=" + pattern for pattern in extra_excludes],
                            "--exclude-from=" + str(exclude_file), source, target)
    return result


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
    tmp.chmod(0o600)
    tmp.replace(path)
    publish_location(record["id"], record.get("host", "") if record["state"] == "away" else "",
                     record.get("kind", record.get("provider", "claude")),
                     "ready" if record["state"] in {"away", "home"} else "moving")
    machines(add=[record["host"]] if record.get("host") else [])


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ---------- verbs ----------

# `ssh [options] [user@]host`: options that take a value are skipped with it, so the host is the word after.
SSH_TARGET = re.compile(r"(?:^|[\s;&|(`])ssh(?:\s+-[46AaCfGgKkMNnqsTtVvXxYy]+|\s+-[BbcDEeFIiJLlmOoPpQRSWw]\s*[^\s-]\S*)*"
                        r"\s+(?:[\w.-]+@)?([A-Za-z][\w.-]*)(?:\s+['\"]?(?:cd\s+([^\s;&|'\"]+))?)?")


def ssh_work(commands):
    """{host: {"commands": n, "folders": {folder: n}}} for shell commands that ran on another machine over
    ssh, with the folders they cd'd into there."""
    hosts = {}
    for command in commands:
        seen = set()
        for match in SSH_TARGET.finditer(command):
            host, folder = match.group(1), match.group(2)
            entry = hosts.setdefault(host, {"commands": 0, "folders": {}})
            if host not in seen:
                entry["commands"] += 1
                seen.add(host)
            if folder:
                entry["folders"][folder] = entry["folders"].get(folder, 0) + 1
    return hosts


LEADING_CD = re.compile(r"""^\s*cd\s+(?:"([^"]+)"|'([^']+)'|([^\s;&|]+))""")
SCRATCH = ("/private/tmp/", "/tmp/", str(Path.home() / ".claude") + "/")


def local_shell_places(commands, base):
    """(commands that worked in the session's folder, {other folder: commands}) for shell commands run on
    this machine, by the folder each one starts by cd-ing into. Scratch and Claude's own folders are left out."""
    in_base, elsewhere = 0, {}
    for command in commands:
        match = LEADING_CD.match(command)
        folder = next((g for g in match.groups() if g), None) if match else None
        folder = os.path.expanduser(folder) if folder else None
        if not folder or (base and inside(folder, base)):
            in_base += 1
        elif not folder.startswith(SCRATCH) and folder.startswith("/"):
            root = git_root(folder) if os.path.isdir(folder) else None
            elsewhere[root or folder] = elsewhere.get(root or folder, 0) + 1
    return in_base, elsewhere


def write_clusters(writes, base):
    """Files written outside the session's folder, grouped by the repo they are in (else their folder),
    most written first: the folders the work actually needed."""
    clusters = {}
    for target in writes:
        if (base and inside(target, base)) or target.startswith(SCRATCH):
            continue
        folder = str(Path(target).parent)
        while folder != "/" and not os.path.isdir(folder):
            folder = str(Path(folder).parent)
        root = git_root(folder) if folder != "/" else None
        key = root or folder
        clusters[key] = clusters.get(key, 0) + 1
    return [{"folder": k, "writes": n, "exists": os.path.isdir(k)}
            for k, n in sorted(clusters.items(), key=lambda kv: -kv[1]) if k != "/"]


# Commands the session started in the background run as its child processes (Claude runs each tool
# command through a shell that sources ~/.claude/shell-snapshots/...). They end when the session is
# stopped for a move; only ones started with setsid/nohup outlive it (host_services lists those).
LIVE_COMMANDS_PY = r"""
import glob, json, os, subprocess, sys
pid = None
for f in glob.glob(os.path.expanduser("~/.claude/sessions/*.json")):
    try:
        row = json.load(open(f))
        if row.get("sessionId") == sys.argv[1]:
            os.kill(int(row["pid"]), 0)
            pid = int(row["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        continue
rows = {}
if pid:
    for line in subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,args="], capture_output=True, text=True).stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit():
            rows[int(parts[0])] = (int(parts[1]), parts[2], parts[3])
children = {}
for child, (parent, _, _) in rows.items():
    children.setdefault(parent, []).append(child)
# The command that is asking (and everything beside it in its shell) is not one to report.
caller, mine = int(sys.argv[2]) if len(sys.argv) > 2 else 0, set()
while caller in rows and caller not in mine:
    mine.add(caller)
    caller = rows[caller][0]
found, stack = [], [(pid, False)] if pid else []
while stack:
    node, in_tool = stack.pop()
    for child in children.get(node, []):
        if child in mine:
            continue
        args = rows[child][2]
        tool = in_tool or "shell-snapshots" in args
        if tool and "shell-snapshots" not in args:
            found.append({"pid": child, "running_for": rows[child][1], "command": args[:200]})
        stack.append((child, tool))
print(json.dumps(found))
"""


def live_commands(session_id, host=None):
    """Commands the session started that are still running as its children: they stop with it."""
    argv = ["python3", "-c", LIVE_COMMANDS_PY, session_id, "0" if host else str(os.getpid())]
    if host:
        out = ssh(host, " ".join(shlex.quote(a) for a in argv), check=False)
    else:
        out = subprocess.run([sys.executable] + argv[1:], capture_output=True, text=True).stdout
    try:
        return json.loads(out or "[]")
    except ValueError:
        return []


def repo_state(root):
    """A repo's branch, uncommitted and untracked counts, and its worktrees with theirs: what git can and
    cannot carry (uncommitted edits travel as a patch, untracked files are copied)."""
    def count(path):
        lines = git(path, None, "status", "--porcelain", "--untracked-files=normal", check=False)[1].splitlines()
        return sum(1 for l in lines if not l.startswith("??")), sum(1 for l in lines if l.startswith("??"))
    modified, untracked = count(root)
    trees = []
    for block in git(root, None, "worktree", "list", "--porcelain", check=False)[1].split("\n\n"):
        path = next((l[len("worktree "):] for l in block.splitlines() if l.startswith("worktree ")), None)
        if path and os.path.realpath(path) != os.path.realpath(root) and os.path.isdir(path):
            m, u = count(path)
            trees.append({"path": path, "modified": m, "untracked": u})
    return {"root": root, "branch": git(root, None, "rev-parse", "--abbrev-ref", "HEAD", check=False)[1].strip(),
            "modified": modified, "untracked": untracked, "worktrees": trees}


def tracked_bytes(root):
    """Bytes in files git tracks (the part git carries cheaply)."""
    total = 0
    for name in git(root, None, "ls-files", "-z", check=False)[1].split("\0"):
        try:
            total += os.lstat(os.path.join(root, name)).st_size if name else 0
        except OSError:
            continue
    return total


def plan(source, context=None):
    """Analyze session work. Other transcript adapters supply normalized tools in context."""
    path = Path(context["path"]) if context else source_path(source)
    records = context["records"] if context else read_records(path)
    sid, cwd = (context["id"], context["cwd"]) if context else (path.stem, first_cwd(records))
    writes, reads, mac_only, commands = set(), set(), [], []
    shell = 0
    # A session's own work often ran in its subagents, whose tool calls are in their own transcripts.
    worked = list(tool_uses(records))
    if not context:
        for transcript in sorted((path.parent / sid / "subagents").glob("agent-*.jsonl")):
            worked += tool_uses(read_records(transcript), sidechains=True)
    for name, args in worked:
        shell += name == "Bash"
        if name == "Bash":
            commands.append(args.get("command") or "")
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
    # Shell commands can write anywhere and cannot be parsed for it reliably, so they count as possible
    # workspace edits, except those that ran on another machine over ssh; the deciding agent weighs it.
    remote = ssh_work(commands)
    local_shell, shell_elsewhere = local_shell_places([c for c in commands if not SSH_TARGET.search(c)], base)
    worktree_agents = context.get("worktrees", []) if context else subagent_worktrees(path.parent / sid / "subagents")
    wrote = any(inside(w, base) for w in writes)
    in_worktree = any(inside(wt, base) and os.path.isdir(wt) for _, _, wt in worktree_agents)
    workspace = base if wrote or local_shell or in_worktree else None
    clusters = write_clusters(writes, base)
    for folder, n in shell_elsewhere.items():  # folders it ran commands in count as places it worked too
        hit = next((c for c in clusters if c["folder"] == folder), None)
        if hit:
            hit["shell"] = n
        elif n >= 3 and os.path.isdir(folder):
            clusters.append({"folder": folder, "writes": 0, "shell": n, "exists": True})
    clusters.sort(key=lambda c: -(c["writes"] * 3 + c.get("shell", 0)))
    top = max(remote.items(), key=lambda kv: kv[1]["commands"], default=(None, {"commands": 0}))
    proposal = {"workspace": workspace, "carry": [c["folder"] for c in clusters
                                                  if c["exists"] and (c["writes"] or c.get("shell", 0) >= 10)][:5]}
    if top[0] and top[1]["commands"] >= max(5, local_shell) and not wrote:
        # Most of its work ran on that machine already: move the conversation only, into the folder it used.
        folders = sorted(top[1]["folders"].items(), key=lambda kv: -kv[1])
        proposal = {"workspace": None, "host": top[0], "cwd": folders[0][0] if folders else None,
                    "carry": proposal["carry"],
                    "why": "{} shell commands ran on {} over ssh, {} here in {}, and no file was edited "
                           "there".format(top[1]["commands"], top[0], local_shell, base)}
    elif clusters and sum(c["writes"] for c in clusters) > sum(1 for w in writes if inside(w, base)):
        proposal["why"] = "more files were written outside {} than inside it".format(base)
    report = {
        "suggestion_reason": ("file edits inside" if wrote else "subagents worked in worktrees of it" if in_worktree
                              else "{} shell commands ran here".format(local_shell)
                              if local_shell else "no edits here; shell work ran over ssh" if shell
                              else "no edits or shell commands"),
        "shell_commands": shell,
        "id": sid, "title": context.get("title") if context else title(records, sid),
        "name": context.get("name") if context else session_name(sid, records), "cwd": cwd, "git_root": root,
        "transcript_lines": len(records), "transcript_bytes": path.stat().st_size,
        "running": context.get("running") if context else running(sid), "record": load_record(sid),
        "job_folder": None if context else str(CLAUDE_DIR / "jobs" / sid[:8]) if (CLAUDE_DIR / "jobs" / sid[:8]).is_dir() else None,
        "writes_inside": sorted(w for w in writes if inside(w, base)),
        "writes_outside": sorted(w for w in writes if not inside(w, base)),
        "reads_outside": sorted(r for r in reads if not inside(r, base)),
        "mac_only": sorted(set(mac_only)),
        "host_services": host_services(records),
        "suggested_workspace": workspace,
        # Subagent transcripts travel with the session. One that ran in a worktree resumes only where its
        # worktree is: it travels when its repo does (the workspace or a --carry folder).
        "subagents": context.get("subagents", 0) if context else len(list((path.parent / sid / "subagents").glob("agent-*.jsonl"))),
        "subagent_worktrees": [{"agent": agent, "worktree": wt, "exists": os.path.isdir(wt),
                                "travels_with_workspace": bool(workspace) and inside(wt, workspace)}
                               for _, agent, wt in worktree_agents],
        "ssh_work": {h: dict(v, folders=dict(sorted(v["folders"].items(), key=lambda kv: -kv[1])[:5]))
                     for h, v in sorted(remote.items(), key=lambda kv: -kv[1]["commands"])[:5]},
        "write_clusters": clusters[:10],
        # A starting point for out: --cwd for proposal.cwd, --carry for each carry folder.
        "proposal": proposal,
    }
    if workspace:
        report["workspace_files"], report["workspace_bytes"] = tree_size(workspace)
    # What git carries and what it cannot, per repo the move might take (workspace, carry candidates).
    roots = [r for r in dict.fromkeys([workspace] + list(proposal.get("carry") or [])) if r and is_repo(r)]
    report["repos"] = [repo_state(r) for r in roots]
    if workspace and workspace in roots:
        report["workspace_tracked_bytes"] = tracked_bytes(workspace)
        report["workspace_untracked_bytes"] = max(0, report["workspace_bytes"] - report["workspace_tracked_bytes"])
        # Scripts naming this machine's home folder break on a host whose user differs.
        named = git(workspace, None, "grep", "-l", "-I", "-F", str(Path.home()) + "/", check=False)[1].splitlines()
        report["files_naming_this_home"] = {"home": str(Path.home()), "count": len(named), "first": named[:10]}
    if not context:
        report["live_commands"] = live_commands(sid)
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


def viewer_pattern(session_id, kind="claude"):
    return ("^([^ ]*/)?codex .*resume {}( |$)".format(session_id) if kind == "codex" else
            "^([^ ]*/)?claude attach {}( |$)".format(session_id[:8]))


def viewers(session_id, host=None, kind="claude"):
    """How many `claude attach <id8>` processes show this session: someone is still in it.

    A viewer that attached through `claude agents` instead does not show up here."""
    # Use POSIX ERE: macOS pgrep does not support \S.
    command = "pgrep -f {} | wc -l".format(shlex.quote(viewer_pattern(session_id, kind)))
    if host:
        out = ssh(host, command, check=False)
    else:
        out = subprocess.run(["sh", "-c", command], capture_output=True, text=True).stdout
    try:
        return int(out.strip() or 0)
    except ValueError:
        return 0


def wait_left(session_id, limit, host=None, tell=None, state_reader=None, viewer_reader=None, between=None):
    """Block until the user has left the session: it is between turns and no viewer is attached,
    seen twice, or it has closed. This is what /exit produces, for a terminal or a background session."""
    where = " on " + host if host else ""
    deadline, seen, told = time.monotonic() + limit, 0, False
    while True:
        try:
            state = (state_reader or running)(session_id, host)
            attached = (viewer_reader or viewers)(session_id, host) if state else 0
        except (Refused, subprocess.TimeoutExpired) as error:
            # A dropped connection says nothing about the session: keep waiting until the deadline.
            if time.monotonic() > deadline:
                raise Refused("could not reach {} for {}s ({}); nothing moved".format(host, limit, error))
            seen = 0
            time.sleep(10)
            continue
        if not state:
            return None
        left = (between or between_turns)(state, session_id, host) and not attached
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


# ---------- subagents still working ----------
# While a background subagent works, the session reports `shell`, the same as between turns with a
# background command, so a move would stop it and cut the subagent off mid-step. A subagent runs inside
# its session's process, so one is still working while its .meta.json has no "finished", its transcript
# was written since that process started (it may sit quiet through one long command), and its last
# message is not a finished reply: a background subagent stays alive and idle after answering.

RUNNING_SUBAGENTS_PY = r"""
import glob, json, os, sys, time
sid = sys.argv[1]
started = None
for f in glob.glob(os.path.expanduser("~/.claude/sessions/*.json")):
    try:
        row = json.load(open(f))
        if row.get("sessionId") == sid:
            os.kill(int(row["pid"]), 0)
            started = (row.get("startedAt") or 0) / 1000
    except (OSError, ValueError, KeyError, TypeError):
        continue
found = []
for meta in glob.glob(os.path.expanduser("~/.claude/projects/*/" + sid + "/subagents/agent-*.meta.json")):
    if started is None:
        break  # no process: nothing of it is running
    try:
        data = json.load(open(meta))
    except (OSError, ValueError):
        continue
    transcript = meta[:-len(".meta.json")] + ".jsonl"
    if data.get("finished") or not os.path.exists(transcript) or os.path.getmtime(transcript) < started:
        continue
    with open(transcript, "rb") as stream:
        skip = max(0, os.path.getsize(transcript) - 262144)
        stream.seek(skip)
        tail = stream.read().decode("utf-8", "replace").splitlines()[1 if skip else 0:]  # a cut first line
    last = None
    for line in reversed(tail):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("type") in ("user", "assistant"):
            last = record
            break
    if last and last["type"] == "assistant" and not any(
            isinstance(b, dict) and b.get("type") == "tool_use" for b in (last.get("message") or {}).get("content") or []):
        continue  # answered and idle
    found.append({"agent": os.path.basename(meta)[len("agent-"):-len(".meta.json")], "name": data.get("name"),
                  "description": data.get("description"), "quiet_s": int(time.time() - os.path.getmtime(transcript))})
print(json.dumps(found))
"""
SUBAGENT_MODES = ("wait", "pause", "stop")


def running_subagents(session_id, host=None):
    """This session's subagents still working, here or on a host."""
    argv = ["python3", "-c", RUNNING_SUBAGENTS_PY, session_id]
    if host:
        out = ssh(host, " ".join(shlex.quote(a) for a in argv), check=False)
    else:
        out = subprocess.run([sys.executable] + argv[1:], capture_output=True, text=True).stdout
    try:
        return json.loads(out or "[]")
    except ValueError:
        return []


def subagent_label(found):
    return ", ".join("{} ({})".format(a.get("name") or a["agent"][:12], (a.get("description") or "")[:40])
                     for a in found)


PAUSE_MESSAGE = """move-session: the user is moving this session{where}. These subagents of yours are still working: {agents}.
The user chose to pause them so they can be continued after the move. Use SendMessage to tell each one:
"Stop at the next safe point: finish or undo the step you are on, then end, replying with where you are and what is left."
Start no new work yourself, and end your turn once they have replied. After the move you (or the user) continue each
one with SendMessage; their transcripts move with this session."""


def pause_subagents(session_id, found, host=None, destination=None):
    """Ask the session to have its working subagents stop at a safe point (through /ask)."""
    ask = Path(__file__).resolve().parents[2] / "ask" / "scripts" / "ask.py"
    body = PAUSE_MESSAGE.format(where=" to " + destination if destination else "", agents=subagent_label(found))
    argv = [sys.executable, str(ask), "--session", session_id, "--exact", "--raw", "--message", body]
    if host:
        argv += ["--host", host]
    done = subprocess.run(argv, capture_output=True, text=True, env=clean_env(), timeout=180)
    if done.returncode:
        raise Refused("could not ask {} to pause its subagents: {}".format(
            session_id[:8], (done.stderr or done.stdout).strip()[-200:]))


def hold_for_subagents(session_id, mode, host=None, limit=0, tell=None, destination=None,
                       agents=None, pause_request=None):
    """Before a session is stopped: what to do with subagents still working. wait: refuse now, or with a
    limit wait for them to finish; pause: ask the session to have them stop at a safe point, then wait;
    stop: go ahead, and say which were cut off. Returns what happened, for the result."""
    find = agents or running_subagents
    found = find(session_id, host)
    if not found:
        return {}
    if mode == "stop":
        return {"subagents_cut_off": [a["agent"] for a in found]}
    where = " on " + host if host else ""
    if mode == "pause":
        (pause_request or pause_subagents)(session_id, found, host, destination)
        limit = max(limit, 900)
    elif not limit:
        raise Refused("{} has subagents still working{}: {}. Nothing moved. Wait for them, or choose "
                      "--subagents pause (they stop at a safe point and are continued after the move) or "
                      "--subagents stop (cut off now)".format(session_id[:8], where, subagent_label(found)))
    if tell:
        tell("{} is waiting for its subagents to {}{}: {}. It moves when they are done.".format(
            session_id[:8], "pause" if mode == "pause" else "finish", where, subagent_label(found)))
    deadline = time.monotonic() + limit
    while found:
        if time.monotonic() > deadline:
            raise Refused("subagents of {} still working{} after {}s: {}; nothing moved".format(
                session_id[:8], where, int(limit), subagent_label(found)))
        time.sleep(10)
        found = find(session_id, host)
    return {"subagents_" + ("paused" if mode == "pause" else "waited_for"): True}


REPLIED_PY = r"""
import glob, json, os, sys
paths = sorted(glob.glob(os.path.expanduser("~/.claude/projects/*/" + sys.argv[1] + ".jsonl")), key=os.path.getmtime)
last = None
if paths:
    with open(paths[-1], "rb") as stream:
        skip = max(0, os.path.getsize(paths[-1]) - 262144)
        stream.seek(skip)
        for line in reversed(stream.read().decode("utf-8", "replace").splitlines()[1 if skip else 0:]):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("type") in ("user", "assistant") and not record.get("isSidechain"):
                last = record
                break
blocks = ((last or {}).get("message") or {}).get("content") or []
print(bool(last) and last["type"] == "assistant" and not any(
    isinstance(b, dict) and b.get("type") == "tool_use" for b in blocks if isinstance(blocks, list)))
"""


def between_turns(state, session_id, host=None):
    """No turn of the session's own is in progress. Claude reports `busy` while a background subagent
    works even after the session itself has replied, so busy counts as between turns
    when its own last message is a finished reply and its subagents are what is working; every stop
    checks those subagents first (hold_for_subagents)."""
    status = (state or {}).get("status")
    if status in BETWEEN_TURNS:
        return True
    if status != "busy" or not running_subagents(session_id, host):
        return False
    argv = ["python3", "-c", REPLIED_PY, session_id]
    if host:
        out = ssh(host, " ".join(shlex.quote(a) for a in argv), check=False)
    else:
        out = subprocess.run([sys.executable] + argv[1:], capture_output=True, text=True).stdout
    return out.strip() == "True"


def stop_here(session_id, wait=30):
    """Close a background session on this machine with `claude stop`, only between turns."""
    state = running(session_id)
    if not state:
        return
    if state.get("kind") != "bg":
        raise Refused("session {} is open here in a terminal; exit it (/exit) first".format(session_id[:8]))
    if not between_turns(state, session_id):
        raise Refused("session {} is {} here; let it finish first".format(session_id[:8], state.get("status")))
    done = subprocess.run(["claude", "stop", session_id[:8]], capture_output=True, text=True)
    if done.returncode:
        raise Refused("claude stop failed: {}".format((done.stderr or done.stdout).strip()))
    deadline = time.monotonic() + wait
    while running(session_id):
        if time.monotonic() > deadline:
            raise Refused("session still open here {}s after claude stop".format(wait))
        time.sleep(1)


def wait_closed(session_id, limit, tell=None, subagents="wait", destination=None):
    """Block until the user has left the session here: how a session moves itself.

    A terminal session closes on /exit. A background session only detaches on /exit, so once it is
    between turns with no one attached it is stopped here; the result says so."""
    state = wait_left(session_id, limit, tell=tell)
    if state and state.get("kind") == "bg":
        held = hold_for_subagents(session_id, subagents, limit=limit, tell=tell, destination=destination)
        if held and not held.get("subagents_cut_off"):
            state = wait_left(session_id, limit, tell=tell) or state  # it answered them; let that turn end
        stop_here(session_id)
        return dict(held, stopped_here=True, background_commands_stopped=state.get("status") == "shell")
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
    # A session there can do nothing unless Claude is signed in there.
    status = ssh(host, "bash -lc 'claude auth status'", check=False)
    try:
        signed_in = json.loads(status).get("loggedIn")
    except ValueError:
        signed_in = None
    if signed_in is False:
        raise Refused("Claude is not signed in on {0}: a session there could not answer. Run /login in claude "
                      "on {0} (or `claude auth login`); nothing moved".format(host))
    return lines[0]


BYPASS_ACCEPTED_PY = r"""
import json, os
try:
    print(bool(json.load(open(os.path.expanduser("~/.claude/settings.json"))).get("skipDangerousModePermissionPrompt")))
except (OSError, ValueError):
    print(False)
"""


def check_mode_allowed(host, claude_args):
    """A session in bypass-permissions mode can only run in the background on a machine where the user has
    accepted that mode there once (Claude records it as skipDangerousModePermissionPrompt). Refuses
    before anything moves; accepting it is the user’s choice."""
    if "--dangerously-skip-permissions" not in claude_args:
        return
    accepted = ssh(host, "python3 -c {}".format(shlex.quote(BYPASS_ACCEPTED_PY)), check=False).strip()
    if accepted != "True":
        raise Refused("this session runs in bypass-permissions mode, which {0} has not accepted: Claude would "
                      "refuse to start it there. Run `claude --dangerously-skip-permissions` once on {0} and "
                      "accept, or ask the user; nothing moved".format(host))


AUTO_MEMORY_OFF_PY = r"""
import json, os
off = os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY", "")
for name in ("settings.json", "settings.local.json"):
    try:
        settings = json.load(open(os.path.expanduser("~/.claude/" + name)))
    except (OSError, ValueError):
        continue
    off = str((settings.get("env") or {}).get("CLAUDE_CODE_DISABLE_AUTO_MEMORY", off))
    if settings.get("autoMemoryEnabled") is False:
        off = "1"
print(off.strip().lower() in ("1", "true", "yes"))
"""


def auto_memory_off(host=None):
    """Whether Claude's auto memory is switched off on this machine or a host (its settings)."""
    if host:
        out = ssh(host, "python3 -c {}".format(shlex.quote(AUTO_MEMORY_OFF_PY)), check=False)
    else:
        out = subprocess.run([sys.executable, "-c", AUTO_MEMORY_OFF_PY], capture_output=True, text=True).stdout
    return out.strip() == "True"


def send_folder(local_root, host, remote_root, trip, backup_dir):
    """One folder to the host: git-safe when both sides are repos, else a copy (the first trip of a repo
    is a clone, .git included). Replaced files there are kept in backup_dir."""
    if is_repo(local_root) and is_repo(remote_root, host):
        synced = git_sync((None, local_root), (host, remote_root), text_host(), trip, backup_dir)
        return dict(synced, files=len(synced["files"]))
    return len(rsync("--mkpath", "--backup", backup_dir, *excludes(), local_root + "/",
                     "{}:{}/".format(host, remote_root)))


def fetch_folder(host, remote_root, local_root, trip, backup_dir):
    """One folder home, the same way: (changed files, git report or None), or (a reason, None) when the
    folder is gone on either side and nothing could be brought."""
    if not ssh(host, "test -d {} && echo yes".format(shlex.quote(remote_root)), check=False).strip():
        return "not pulled: {}:{} no longer exists".format(host, remote_root), None
    if not os.path.isdir(local_root):
        return "not pulled: {} no longer exists".format(local_root), None
    if is_repo(local_root) and is_repo(remote_root, host):
        synced = git_sync((host, remote_root), (None, local_root), host, trip, backup_dir)
        return synced.pop("files"), synced
    return rsync("--backup", backup_dir, *excludes(), "{}:{}/".format(host, remote_root), local_root + "/"), None


# ---------- subagent worktrees ----------
# A subagent started with `isolation: worktree` works in a git worktree (usually <repo>/.claude/worktrees/
# agent-<id>), named by its .meta.json. Claude cannot resume it without that folder ("its worktree no
# longer exists"), and copying a worktree breaks it (.git/worktrees names this machine's paths), so it
# travels through git: its commit pushed, `git worktree add` there, then the usual git_sync.



def ensure_worktree(host, repo, worktree, branch, commit):
    """A worktree of repo at this path, on branch (made from commit when the branch is not there yet),
    here or on a host. Returns what happened."""
    if is_repo(worktree, host):
        return "there"
    git(repo, host, "worktree", "prune", check=False)
    code, out, _ = at(host, ["sh", "-c", 'test -d "$1" && ls -A "$1" | head -1', "_", worktree])
    if out.strip():
        return "not made: {} is in the way".format(worktree)
    if branch and branch != "HEAD":
        has = git(repo, host, "show-ref", "--verify", "--quiet", "refs/heads/" + branch, check=False)[0] == 0
        args = ["worktree", "add", worktree, branch] if has else ["worktree", "add", "-b", branch, worktree, commit]
    else:
        args = ["worktree", "add", "--detach", worktree, commit]
    code, _, err = git(repo, host, *args, check=False)
    if code and branch and branch != "HEAD":  # the branch is checked out elsewhere there: work detached
        code, _, err = git(repo, host, "worktree", "add", "--detach", worktree, commit, check=False)
    return "made" if code == 0 else "not made: " + err.strip()[-200:]


def carry_worktrees(subagents_dir, pairs, src_host, dst_host, name, trip, backup_dir,
                    agents=None, transport=None, fallback_root=None, extra_excludes=()):
    """Every subagent worktree of the session from one side to the other: (report, meta mapping).
    pairs maps folders on the source side to the other side (workspace and carried folders)."""
    report, mapping = {}, []
    for _, agent, src_wt in (subagent_worktrees(subagents_dir) if agents is None else agents):
        if not is_repo(src_wt, src_host):
            continue  # removed (Claude removes a worktree left without changes): nothing to carry
        common = git(src_wt, src_host, "rev-parse", "--path-format=absolute", "--git-common-dir")[1].strip()
        src_repo = str(Path(common).parent)
        dst_repo, dst_wt = map_path(src_repo, pairs), map_path(src_wt, pairs)
        if dst_repo and not dst_wt and fallback_root:
            dst_wt = dst_repo + "/" + fallback_root.strip("/") + "/" + agent
        if not dst_repo or not dst_wt or not is_repo(dst_repo, dst_host):
            report[agent] = "stays: its repo {} did not travel".format(src_repo)
            continue
        branch = git(src_wt, src_host, "rev-parse", "--abbrev-ref", "HEAD")[1].strip()
        commit = git(src_wt, src_host, "rev-parse", "HEAD")[1].strip()
        ref = "+HEAD:refs/remotes/{}/worktree-{}".format(name, agent)
        if dst_host and transport == "bundle":
            bundle = trip / ("worktree-" + agent + ".bundle")
            git(src_wt, None, "bundle", "create", str(bundle), "HEAD")
            remote_bundle = backup_dir.removeprefix("--backup-dir=") + "/" + bundle.name
            rsync("--mkpath", str(bundle), "{}:{}".format(dst_host, remote_bundle))
            git(dst_repo, dst_host, "fetch", "--quiet", remote_bundle, ref)
        elif dst_host:  # out: its commit into the host's repo, under a remote-tracking ref
            git(src_wt, None, "push", "--quiet", "{}:{}".format(dst_host, dst_repo), ref)
        else:         # back: fetched into ours
            git(dst_repo, None, "fetch", "--quiet", "{}:{}".format(src_host, src_wt), ref)
        made = ensure_worktree(dst_host, dst_repo, dst_wt, branch, commit)
        if made.startswith("not made"):
            report[agent] = made
            continue
        synced = git_sync((src_host, src_wt), (dst_host, dst_wt), name, trip, backup_dir + "-" + agent,
                          **({"transport": transport} if transport else {}),
                          **({"extra_excludes": extra_excludes} if extra_excludes else {}),
                          **({"follow_worktree": True} if agents is not None else {}))
        report[agent] = dict(synced, files=len(synced["files"]), worktree=made)
        mapping.append((src_wt, dst_wt))
    return report, mapping


REMAP_METAS_PY = r"""
import glob, json, sys
mapping, changed = json.load(sys.stdin), 0
def fix(v):
    for src, dst in sorted(mapping, key=lambda p: -len(p[0])):
        if v == src or v.startswith(src + "/"):
            return dst + v[len(src):]
    return v
for path in glob.glob(sys.argv[1] + "/agent-*.meta.json"):
    data = json.load(open(path))
    fixed = dict(data, **{k: fix(data[k]) for k in ("worktreePath", "inheritedWorktreePath") if data.get(k)})
    if fixed != data:
        json.dump(fixed, open(path, "w"))
        changed += 1
print(changed)
"""


def remap_metas(subagents_dir, mapping, host=None):
    """Point the subagents' .meta.json worktree paths at the other side's folders (here or on a host)."""
    if not mapping:
        return 0
    if host:
        out = ssh(host, "python3 -c {} {}".format(shlex.quote(REMAP_METAS_PY), shlex.quote(str(subagents_dir))),
                  input=json.dumps(mapping), check=False)
        return int(out.strip() or 0) if out.strip().isdigit() else 0
    return claude_session.remap_metas(subagents_dir, mapping)


def relocate(source, new_cwd, stop=False, start=None, subagents="wait", from_dir=None):
    """The same session, same id, moved to another folder on this machine: its transcript goes to the new
    folder's project (cwd paths rewritten), with its own folder (subagent transcripts), job folder paths
    and subagent worktree paths that moved with it, and the old project's memory merged into the new one.
    The old transcript is kept in the ledger, never deleted. A background session is restarted there."""
    path = source_path(source)
    sid = path.stem
    record = load_record(sid)
    if record and record.get("state") not in (None, "home"):
        raise Refused("session is {} on {}; bring it back before relocating it".format(record["state"], record["host"]))
    records = read_records(path)
    old = from_dir or first_cwd(records)
    new = str(Path(new_cwd).expanduser().resolve())
    if not os.path.isdir(new):
        raise Refused("{} does not exist; make it (or move the repo there) first; nothing moved".format(new))
    target_dir = CLAUDE_DIR / "projects" / project_key(new)
    if target_dir == path.parent:
        raise Refused("{} is already the session's folder".format(new))
    target = target_dir / (sid + ".jsonl")
    if target.exists():
        raise Refused("{} already has a transcript for this session; nothing moved".format(target_dir))
    state = running(sid)
    was_background = bool(state) and state.get("kind") == "bg"
    result = {"id": sid, "from": old, "to": new}
    if state:
        if not was_background:
            raise Refused("session {} is open here in a terminal; exit it (/exit) first".format(sid[:8]))
        if not stop:
            raise Refused("session {} is running in the background; pass --stop to stop it for the "
                          "relocation (it is restarted in the new folder)".format(sid[:8]))
        result.update(hold_for_subagents(sid, subagents, tell=notify))
        stop_here(sid)
    trip = LEDGER / sid / ("relocate-" + stamp())
    trip.mkdir(parents=True)
    # The new transcript first, checked, before anything of the old one moves.
    moved = remap(records, old, new)
    target_dir.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as stream:
        stream.write(dump(moved))
    target.chmod(path.stat().st_mode & 0o777)
    if len(read_records(target)) != len(records):
        raise Refused("the new transcript did not read back whole; the old one is untouched at {}".format(path))
    own = path.parent / sid
    if own.is_dir():
        shutil.move(str(own), str(target_dir / sid))
        result["own_folder"] = "moved"
    # Subagent worktrees that moved with the folder (a repo consolidated there): point their metas at it.
    mapping = []
    for _, agent, wt in subagent_worktrees(target_dir / sid / "subagents"):
        there = map_path(wt, [(old, new)])
        if there and not os.path.isdir(wt) and os.path.isdir(there):
            mapping.append((wt, there))
    if mapping:
        result["subagent_worktrees_repointed"] = claude_session.remap_metas(target_dir / sid / "subagents", mapping)
    result["memory_files"] = len(merge_memory(project_memory(path), project_memory(target), trip / "memory-replaced"))
    job_state = CLAUDE_DIR / "jobs" / sid[:8] / "state.json"
    if job_state.is_file():
        shutil.copy2(str(job_state), str(trip / "job-state-before.json"))
        fixed = remap_paths(json.loads(job_state.read_text(encoding="utf-8")), [(str(path), str(target)), (old, new)])
        job_state.write_text(json.dumps(fixed, indent=2), encoding="utf-8")
    # The old transcript, whole, goes to the ledger: one transcript per id keeps --resume unambiguous.
    shutil.move(str(path), str(trip / ("original-" + path.name)))
    result["old_transcript_kept_at"] = str(trip / ("original-" + path.name))
    if record:
        record.update(local_transcript=str(target), local_cwd=new)
        save_record(record)
    if (was_background if start is None else start):
        start_here(dict(record or {}, id=sid, local_cwd=new, local_transcript=str(target),
                        claude_args=permission_args(moved), model=session_model(moved),
                        name=session_name(sid, moved)))
        result["started"] = "claude attach {}".format(sid[:8])
    result["resume"] = "cd {} && claude --resume {}".format(shlex.quote(new), sid)
    return result


def worktrees(source, bring=False):
    """Where each worktree subagent of a session can be resumed. With bring, for a session that is home,
    the worktrees still on the host it came back from (moves before worktrees travelled) are brought
    here and their metas pointed here."""
    path = source_path(source)
    sid, record = path.stem, load_record(path.stem)
    subagents = path.parent / sid / "subagents"
    host = record["host"] if record else None
    pairs = []
    if record:
        pairs = ([(record["workspace"]["remote"], record["workspace"]["local"])] if record["workspace"] else []) + \
            [(c["remote"], c["local"]) for c in record.get("carried") or []]
    rows = []
    for _, agent, wt in subagent_worktrees(subagents):
        here_path = map_path(wt, pairs) or wt
        rows.append({"agent": agent, "worktree": wt, "here": is_repo(here_path),
                     "on_" + host if host else "elsewhere": bool(host) and is_repo(wt, host)})
    report = {"id": sid, "host": host, "state": record and record["state"], "subagent_worktrees": rows}
    if bring:
        if not record or record["state"] != "home":
            raise Refused("bring is for a session that is home; an away one brings them with back")
        trip = LEDGER / sid / ("worktrees-" + stamp())
        trip.mkdir(parents=True)
        report["brought"], mapping = carry_worktrees(subagents, pairs, host, None, host, trip,
                                                     "--backup-dir=" + str(trip / "replaced" / "worktree"))
        report["metas_remapped"] = remap_metas(subagents, mapping)
    return report


def carry_pairs(carry, home):
    """--carry LOCAL[:REMOTE] values as [{"local", "remote"}]. Without a remote folder it lands at the same
    place under the host's home (or ~/moved-sessions/<name> when it is not under this home)."""
    pairs, local_home = [], str(Path.home())
    for value in carry or ():
        local, _, remote = value.partition(":")
        local = str(Path(local).expanduser().resolve())
        if not os.path.isdir(local):
            raise Refused("--carry {}: no such folder here; nothing moved".format(local))
        if not remote:
            remote = home + local[len(local_home):] if inside(local, local_home) \
                else home + "/moved-sessions/" + Path(local).name
        elif remote == "~" or remote.startswith("~/"):
            remote = home + remote[1:]
        elif not remote.startswith("/"):
            remote = home + "/" + remote
        pairs.append({"local": local, "remote": remote.rstrip("/")})
    return pairs


def move_out(source, host, workspace=None, to_dir=None, start=True, after_exit=0, window=True, stop=False,
             remote_window=False, leaving=False, accept_down=(), carry=(), subagents="wait"):
    path = source_path(source)
    sid = path.stem
    # Settled before anything moves or waits: leaving takes down what the session left running here.
    services = settle_services(read_records(path), leaving=leaving, accept_down=accept_down)
    left = {}
    notice_for(sid)
    # Where it is shown here now, read while it is still open: the return lands there.
    try:
        origin = cmux_place(sid)
    except (Refused, ValueError, OSError, subprocess.TimeoutExpired):
        origin = None
    if after_exit:
        name_before = session_name(sid, [])
        left = wait_closed(sid, after_exit, tell=notify, subagents=subagents, destination=host)
        # It may have started something while the user was still in it.
        services = settle_services(read_records(path), leaving=leaving, accept_down=accept_down)
    else:
        name_before = None
    name_before = name_before or session_name(sid, [])  # the registry entry goes with the process
    if stop:
        ending = live_commands(sid)
        if ending:
            left["commands_stopped"] = [c["command"] for c in ending]
        held = hold_for_subagents(sid, subagents, tell=notify, destination=host)
        left.update(held)
        if held and not held.get("subagents_cut_off"):
            wait_left(sid, 900, tell=notify)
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
    if to_dir:  # a folder on the host: ~ is its home there, and a relative path is under that home
        to_dir = home + to_dir[1:] if to_dir == "~" or to_dir.startswith("~/") else \
            to_dir if to_dir.startswith("/") else home + "/" + to_dir
        to_dir = to_dir.rstrip("/") or "/"
    if start:
        check_mode_allowed(host, permission_args(records))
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
    carried = carry_pairs(carry, home)
    if any(c["local"] == local_root for c in carried):
        raise Refused("{} is already the workspace; carry other folders".format(local_root))
    remote_project = "{}/.claude/projects/{}".format(home, project_key(remote_cwd))
    trip = LEDGER / sid / ("out-" + stamp())
    trip.mkdir(parents=True)

    # A stale copy from an earlier trip may be extended, never replaced by something else.
    existing = ssh(host, "ls {}/.claude/projects/*/{}.jsonl 2>/dev/null".format(home, sid), check=False).split()
    if existing:
        if existing != [remote_project + "/" + sid + ".jsonl"]:
            raise Refused("{} already holds this session at {}".format(host, ", ".join(existing)))
        rsync("{}:{}".format(host, existing[0]), str(trip / "remote-before.jsonl"))
        # A copy that back already brought home in full (after --keep-both or --branch it is no longer a
        # prefix of this one) may be replaced; anything else there must be a prefix of this transcript.
        if file_sha(trip / "remote-before.jsonl") != (previous or {}).get("remote_seen_sha"):
            extension(remap(read_records(trip / "remote-before.jsonl"), remote_cwd, cwd), records)

    record = {"id": sid, "title": name, "state": "sending", "host": host, "moved_at": stamp(),
              "local_transcript": str(path), "local_cwd": cwd, "local_lines": len(records),
              "remote_transcript": "{}/{}.jsonl".format(remote_project, sid), "remote_cwd": remote_cwd,
              "remote_home": home, "workspace": {"local": local_root, "remote": remote_root} if local_root else {},
              "claude_args": permission_args(records), "model": session_model(records),
              "carried": carried,
              "trips": (previous or {}).get("trips", []) + [trip.name]}
    if resuming and (resuming["remote_cwd"], resuming["workspace"], resuming.get("carried") or []) != \
            (remote_cwd, record["workspace"], carried):
        raise Refused("an unfinished move went to {}; rerun it with the same --workspace/--to-dir/--carry"
                      .format(resuming["remote_cwd"]))
    # Recorded before the first remote change, so a failed send can be finished by rerunning it.
    save_record(record)

    def backup(kind):
        return "--backup-dir={}/{}/{}/replaced-{}/{}".format(home, REMOTE_LEDGER, sid, trip.name, kind)

    ssh(host, "mkdir -p {} {}".format(shlex.quote(remote_project), shlex.quote(remote_cwd)))
    sent = {}
    if local_root:
        sent["workspace"] = send_folder(local_root, host, remote_root, trip, backup("workspace"))
    for n, pair in enumerate(carried):
        sent.setdefault("carried", {})[pair["local"]] = send_folder(pair["local"], host, pair["remote"], trip,
                                                                    backup("carried-{}".format(n)))
    remote_sidecars = move_sidecars(Path(remote_project) / (sid + ".jsonl"), sid)
    for (kind, src), (_, dst) in zip(move_sidecars(path, sid), remote_sidecars):
        if src.exists():
            dst = sidecar_at(home, kind, sid, dst)
            sent[kind] = len(rsync("--mkpath", "--backup", backup(kind), str(src) + "/",
                                   "{}:{}/".format(host, dst)))
    # The project's memory (~/.claude/projects/<folder key>/memory: MEMORY.md and its topic files) belongs
    # to the folder, not the session, so it is not a sidecar; a session in a new folder there would
    # start without it. It is merged into the destination folder's memory: nothing there is removed,
    # and a file it replaces is kept in the trip's backups.
    memory = path.parent / "memory"
    if memory.is_dir():
        sent["memory"] = len(rsync("--mkpath", "--backup", backup("memory"), str(memory) + "/",
                                   "{}:{}/memory/".format(host, remote_project)))
        if auto_memory_off(host) and not auto_memory_off():
            sent["memory_warning"] = ("auto memory is off on {0} (CLAUDE_CODE_DISABLE_AUTO_MEMORY in its "
                                      "~/.claude/settings.json): the memory files are there, but the session will "
                                      "not load or update them on {0}".format(host))
    pairs = ([(local_root, remote_root)] if local_root else []) + [(c["local"], c["remote"]) for c in carried]
    local_subagents = path.parent / sid / "subagents"
    if subagent_worktrees(local_subagents):
        report, mapping = carry_worktrees(local_subagents, pairs, None, host, text_host(), trip,
                                          backup("worktree"))
        sent["subagent_worktrees"] = report
        remap_metas(Path(remote_project) / sid / "subagents", mapping, host)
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
            record["started"] = start_remote(record, outgoing)
            if window and cmux_bin():
                try:
                    record["window"] = land_in_cmux_there(record)
                except Refused as error:
                    record["window"] = "cmux tab not opened: {}".format(error)
            if (window and not cmux_bin()) or remote_window:
                record["remote_window"] = open_window(record)
        except Refused as error:
            record["started"] = "moved, but starting it failed: {}".format(error)
    record["cmux"] = origin
    if origin:
        record["origin_tab_closed"] = cmux_close_if_idle(origin)
    try:
        record["chats"] = retarget_chats(sid, host)
    except (Refused, ValueError, OSError, subprocess.TimeoutExpired) as error:
        record["chats"] = "not moved: {}".format(error)
    record["left_running_here"] = services
    record["accepted_down"] = sorted(accept_down)
    save_record(record)
    where = text_name(host)  # the name /text knows it by; an ssh alias here may mean nothing there
    notice_for(sid, host=where, name=record.get("name"))
    opened = record["started"].startswith("attach:") or record["started"].startswith("already open")
    notify("{}{} moved from {} to {}, folder {}.{}".format(
        record.get("name") or "", " ({})".format(sid[:8]), text_host(), where, remote_cwd,
        " Its chats follow it; swipe-reply to reach it there." if opened
        else " It is not running there yet: " + record["started"]))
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


def open_window(record, attach=None):
    """A terminal on the remote desktop attached to the session; closing it only detaches."""
    inner = ('claude attach {0}; code=$?; [ $code -eq 0 ] && exit 0; '
             'read -p "claude attach {0} ended (exit $code: detached, stopped or moved). Press Enter to close."'
             ).format(record["id"][:8])
    if attach:
        inner = attach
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


def notice_for(session_id, host=None, name=None, kind="claude"):
    """Point notices at this session on this machine (host None) or on a host: a swipe-reply reaches it,
    so the host is written as /text knows it, not as an ssh alias of this machine."""
    NOTICE_FOR.update(id=session_id, host=text_name(host) if host else text_host(), kind=kind,
                      name=name or NOTICE_FOR.get("name") or session_name(session_id, []) or session_id[:8])


def notify(text):
    """Tell the user on WhatsApp through /text when it is installed here; a move never depends on it.

    The notice is stamped as the session it is about, at the machine it runs on now, so a swipe-reply
    reaches that session; the session that started the move may be gone."""
    script = Path.home() / ".devdroid" / "text" / "runtime" / "scripts" / "text.cjs"
    if not script.is_file() or os.environ.get("MOVE_SESSION_QUIET"):
        return False
    argv = ["node", str(script), "send", "me", "move-session: " + text]
    if NOTICE_FOR.get("id"):
        argv += ["--uuid", NOTICE_FOR["id"], "--agent", NOTICE_FOR.get("kind", "claude"), "--target-host", NOTICE_FOR["host"],
                 "--as", NOTICE_FOR["name"]]
    env = {k: v for k, v in os.environ.items() if k != "TEXT_TARGET"}
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=env)
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---------- /text routes ----------
# A WhatsApp chat answered by a session names the machine that session runs on. A move changes that
# machine, so the chat's route moves with it; otherwise messages reach a stale copy on the machine it
# left, or wait while that machine is off.

TEXT_HOME = Path.home() / ".devdroid" / "text"


def text_config():
    try:
        return json.loads((TEXT_HOME / "config.json").read_text())
    except (OSError, ValueError):
        return None


def text_request(payload, account=None):
    """One /text request, answered by the home engine: it owns the rules and tells the user of changes."""
    config = text_config()
    if not config:
        raise Refused("/text is not set up here")
    script = ".devdroid/text/runtime/scripts/text.cjs" if not account else \
        ".devdroid/text/accounts/{}/runtime/scripts/text.cjs".format(account)
    home = config.get("homeHost")
    if home and home != config.get("host"):
        out = ssh(home, "bash -lc {}".format(shlex.quote("node ~/" + script + " request")), input=json.dumps(payload))
    else:
        out = subprocess.run(["node", str(Path.home() / script), "request"], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=120, env=clean_env()).stdout
    return json.loads(out)


def text_accounts():
    accounts = [None]
    if (TEXT_HOME / "accounts").is_dir():
        accounts += sorted(p.name for p in (TEXT_HOME / "accounts").iterdir() if p.is_dir())
    return accounts


CANONICAL_HOST_PY = r"""
import json, os, subprocess
try:
    print(json.load(open(os.path.expanduser("~/.devdroid/text/config.json")))["host"])
except (OSError, ValueError, KeyError):
    try:
        out = subprocess.run(["tailscale", "status", "--self", "--json"], capture_output=True, text=True).stdout
        print(json.loads(out)["Self"]["DNSName"].split(".")[0])
    except (OSError, ValueError, KeyError):
        print("")
"""


@functools.lru_cache(maxsize=None)
def canonical_host(host):
    """The machine's own name in /text (its ~/.devdroid/text/config.json host), else its Tailscale name.
    A move is given an ssh alias of where it runs (the cell PC calls dual-a4500 `dual`), and a chat
    route written with that alias is unreachable from the /text engine on another machine."""
    if not host:
        return host
    name = ssh(host, "python3 -c {}".format(shlex.quote(CANONICAL_HOST_PY)), check=False)
    name = name.strip() if isinstance(name, str) else ""
    return name if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) else host


def text_name(host):
    """host as /text knows it: unchanged when it is one of /text's machines, else looked up there."""
    config = text_config()
    if not host or not config or host in set(config.get("machines") or []) | {config.get("host")}:
        return host  # without /text no route or notice reads it
    return canonical_host(host)


def retarget_chats(session_id, host_now, kind=None):
    """Point every /text chat answered by this session at the machine it runs on now, on every account.
    Returns what changed per account, or a skip note without /text."""
    if not text_config() or not (TEXT_HOME / "runtime/scripts/text.cjs").is_file():
        return {"skipped": "/text is not installed here; chat routes were not changed"}
    host_now = text_name(host_now)  # an ssh alias becomes the name /text knows that machine by
    results = {}
    for account in text_accounts():
        label = account or "main"
        try:
            bundle = text_request({"cmd": "rules-get"}, account).get("bundle") or {}
        except (Refused, ValueError, OSError, subprocess.TimeoutExpired) as error:
            results[label] = "rules not read: {}".format(error)
            continue
        changed = []
        for rule in bundle.get("rules", []):
            targets = [rule.get("target") or {}] + list((rule.get("named") or {}).values())
            for target in targets:
                if target.get("kind") == "live" and target.get("id") == session_id and target.get("host") != host_now \
                        and (kind is None or target.get("agent", "claude") == kind):
                    target["host"] = host_now
                    chat_label = rule.get("label") or rule.get("chat")
                    if chat_label not in changed:
                        changed.append(chat_label)
        if not changed:
            continue
        try:
            answer = text_request({"cmd": "rules-set", "bundle": bundle}, account)
        except (Refused, ValueError, OSError, subprocess.TimeoutExpired) as error:
            results[label] = {"chats": changed, "error": str(error)}
            continue
        results[label] = {"chats": changed, "to": host_now,
                          "applied": bool(answer.get("applied") or answer.get("unchanged")),
                          "waiting_for_owner": bool(answer.get("ok") and not answer.get("applied") and not answer.get("unchanged")),
                          **({"error": answer.get("error")} if not answer.get("ok") else {})}
    return results


RETURNED_PY = r"""
import json, os, sys
path = os.path.expanduser(sys.argv[1])
try:
    note = json.load(open(path))
except (OSError, ValueError):
    sys.exit(0)
note["returned"] = True
tmp = path + ".tmp"
json.dump(note, open(tmp, "w"), indent=2)
os.chmod(tmp, 0o600)
os.replace(tmp, path)
print("marked returned")
"""


def mark_returned(record):
    """On the machine a session left: say it went home, so /ask there forwards instead of reopening a copy."""
    publish_remote_location(record, (record.get("home_note") or record.get("home") or {}).get("home_host") or text_host())
    path = "~/{}/{}/home.json".format(REMOTE_LEDGER, record["id"])
    return ssh(record["host"], "python3 -c {} {}".format(shlex.quote(RETURNED_PY), shlex.quote(path)),
               check=False).strip() or "no note there"


def routes(session_id):
    """Repair a session's routes from its move record: chats to where it runs, and the note it left."""
    record = load_record(session_id)
    if not record:
        raise Refused("no move record for {}".format(session_id))
    if record.get("kind") == "codex" and record["state"] not in {"away", "home"}:
        raise Refused("Codex transfer is unfinished; routes have not been changed")
    config = text_config() or {}
    here = config.get("host") or text_host()
    result = {"id": record["id"], "state": record["state"]}
    options = {"kind": "codex"} if record.get("kind") == "codex" else {}
    if options:
        actions = {"chats": lambda: retarget_chats(record["id"], record["host"] if record["state"] == "away" else here, **options),
                   "home_note" if record["state"] == "away" else "note_on_" + record["host"]:
                       lambda: home_note(record) if record["state"] == "away" else mark_returned(record)}
        for key, action in actions.items():
            try:
                result[key] = action()
            except (Refused, OSError, ValueError, subprocess.SubprocessError) as error:
                result[key] = {"error": str(error)}
        return result
    if record["state"] == "away":
        result["chats"] = retarget_chats(record["id"], record["host"], **options)
        if record.get("kind") == "codex":
            result["home_note"] = home_note(record)
    else:
        result["chats"] = retarget_chats(record["id"], here, **options)
        result["note_on_" + record["host"]] = mark_returned(record)
    return result


def home_note(record):
    """Tell the moved session, on its host, how to ask this machine to bring it home."""
    try:
        me = json.loads(subprocess.run(["tailscale", "status", "--self", "--json"], capture_output=True,
                                       text=True, timeout=10).stdout)["Self"]["DNSName"].split(".")[0]  # MagicDNS short name, as ssh configs know it
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        me = os.uname().nodename
    here = "{}@{}".format(getpass.getuser(), me)
    kind = record.get("kind", record.get("provider", "claude"))
    argv = ["python3", str(Path(__file__).resolve())] + (["--codex"] if kind == "codex" else [])
    remote_cmd = " ".join(shlex.quote(a) for a in argv + ["back", record["id"], "--stop", "--after-idle", "86400"])
    if kind == "codex":
        remote_cmd = "bash -lc " + shlex.quote(remote_cmd)
    origin = machines().get("localHost") or me
    machines(local_host=origin)
    note = {"id": record["id"], "kind": kind, "home": here, "home_host": origin,
            "back": "ssh {} {}".format(here, shlex.quote(remote_cmd))}
    path = "{}/{}/{}/home.json".format(record["remote_home"], REMOTE_LEDGER, record["id"])
    ssh(record["host"], "umask 077; mkdir -p {} && cat > {} && chmod 600 {}".format(
        shlex.quote(str(Path(path).parent)), shlex.quote(path), shlex.quote(path)),
        input=json.dumps(note, indent=2) + "\n")
    publish_remote_location(record, "", origin=origin)
    return note


def publish_remote_location(record, host_now, origin=None):
    """Publish on the visited machine before a continuation can reopen a stale transcript."""
    payload = location_payload(host_now, record.get("kind", record.get("provider", "claude")))
    known_hosts = [host for host in (host_now, origin) if host]
    command = "python3 -c {} {} {} {}".format(shlex.quote(WRITE_LOCATION_PY), shlex.quote(record["id"]),
                                             shlex.quote(json.dumps(payload)), shlex.quote(json.dumps(known_hosts)))
    ssh(record["host"], command, input=Path(session_registry.__file__).read_text(encoding="utf-8"))


def start_remote(record, records=None):
    """Reopen it as a Claude background session there: `claude agents` lists it, `claude attach` opens it."""
    host, sid = record["host"], record["id"]
    if running(sid, host):
        return "already open on {}".format(host)
    record["trust"] = carry_trust(record)
    record["job_state"] = remap_remote_job(record)
    # Resuming a background job that has a saved state with any flag starts a copy under a new id, so
    # the saved state is set aside (kept in the move records) and the start names everything itself.
    aside = "{}/{}/{}/job-state-{}.json".format(record["remote_home"], REMOTE_LEDGER, sid, stamp())
    ssh(host, "f=~/.claude/jobs/{}/state.json; [ -f \"$f\" ] && mkdir -p {} && mv \"$f\" {}; true".format(
        sid[:8], shlex.quote(str(Path(aside).parent)), shlex.quote(aside)), check=False)
    record["crons"] = carry_crons(record, host, records)
    args = ["--bg", "--resume", sid] + start_flags(record)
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
    if not between_turns(state, sid, host):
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


# ---------- cmux ----------
# On a machine running cmux, a session is shown in a cmux tab: one running `claude attach <id8>` for a
# background session. A host's tab goes in that host's persistent `cmux ssh` workspace, which outlives
# the Mac's connection. Without cmux, the desktop windows below are used instead.

CMUX_APP_BIN = "/Applications/cmux.app/Contents/Resources/bin/cmux"
SHELLS = {"login", "zsh", "-zsh", "bash", "-bash", "sh", "-sh", "fish", "-fish"}


@functools.lru_cache(maxsize=None)
def cmux_bin():
    """The cmux CLI when cmux runs on this machine and answers; None otherwise."""
    for candidate in (shutil.which("cmux"), CMUX_APP_BIN):
        if candidate and os.path.exists(candidate):
            try:
                done = subprocess.run([candidate, "workspace", "list", "--json"], capture_output=True,
                                      text=True, timeout=15, env=clean_env(CMUX_QUIET="1"))
            except (OSError, subprocess.TimeoutExpired):
                return None
            return candidate if done.returncode == 0 else None
    return None


def cmux(*args, timeout=30):
    binary = cmux_bin()
    if not binary:
        raise Refused("cmux is not running on this machine")
    done = subprocess.run([binary, *args], capture_output=True, text=True, timeout=timeout,
                          env=clean_env(CMUX_QUIET="1"))
    if done.returncode:
        raise Refused("cmux {} failed: {}".format(args[0], (done.stderr or done.stdout).strip()[-300:]))
    return done.stdout


def cmux_layout():
    """Every workspace: ref, title, remote destination when it is a `cmux ssh` workspace, and its tabs."""
    remote = {w.get("ref"): (w.get("remote") or {}) for w in json.loads(cmux("workspace", "list", "--json"))
              .get("workspaces", [])}
    layout = []
    for window in json.loads(cmux("tree", "--all", "--json")).get("windows", []):
        for ws in window.get("workspaces", []):
            tabs = [s for pane in ws.get("panes", []) for s in pane.get("surfaces", [])]
            info = remote.get(ws["ref"], {})
            layout.append({"ref": ws["ref"], "title": ws.get("title"),
                           "host": info.get("destination"), "connected": bool(info.get("connected")),
                           "tabs": [{"ref": s["ref"], "tty": s.get("tty")} for s in tabs]})
    return layout


def local_ttys(session_id, kind="claude"):
    """Terminals showing this session here: its own process's, and every `claude attach` to it."""
    state = running(session_id) if kind == "claude" else None
    pids = [int(state["pid"])] if state and state.get("pid") else []
    found = subprocess.run(["pgrep", "-f", viewer_pattern(session_id, kind)],
                           capture_output=True, text=True).stdout
    pids += [int(pid) for pid in found.split()]
    ttys = set()
    for pid in pids:
        tty = subprocess.run(["ps", "-o", "tty=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if tty and tty not in ("?", "??"):
            ttys.add(tty)
    return ttys


def cmux_place(session_id, kind="claude"):
    """The cmux workspace and tab that show this session here, or None."""
    if not cmux_bin():
        return None
    ttys = local_ttys(session_id) if kind == "claude" else local_ttys(session_id, kind)
    for ws in cmux_layout():
        for tab in ws["tabs"]:
            if tab["tty"] and tab["tty"] in ttys:
                return {"workspace": ws["title"], "workspace_ref": ws["ref"], "tab": tab["ref"], "tty": tab["tty"]}
    return None


def cmux_tabs(workspace_ref):
    return [tab["ref"] for ws in cmux_layout() if ws["ref"] == workspace_ref for tab in ws["tabs"]]


def cmux_type(tab, command, wait=20):
    """Type a command into a tab once its shell has drawn a prompt."""
    deadline = time.monotonic() + wait
    while not cmux("read-screen", "--surface", tab, "--lines", "5").strip():
        if time.monotonic() > deadline:
            raise Refused("cmux tab {} showed no prompt within {}s".format(tab, wait))
        time.sleep(1)
    cmux("send", "--surface", tab, command)
    cmux("send-key", "--surface", tab, "enter")


def cmux_new_tab(workspace_ref, command, wait=30):
    """Open a tab in a workspace and run a command in it. A tab in a `cmux ssh` workspace is created on
    the host a moment later and cmux returns no id for it, so the new tab is found by comparison."""
    before = set(cmux_tabs(workspace_ref))
    cmux("new-surface", "--workspace", workspace_ref, "--focus", "false")
    deadline = time.monotonic() + wait
    while True:
        new = [ref for ref in cmux_tabs(workspace_ref) if ref not in before]
        if new:
            break
        if time.monotonic() > deadline:
            raise Refused("cmux opened no tab in {} within {}s".format(workspace_ref, wait))
        time.sleep(1)
    cmux_type(new[0], command)
    return new[0]


def cmux_host_workspace(host, wait=150):
    """The connected `cmux ssh` workspace for a host, opened if there is none. A first connection can
    take over a minute: cmux uploads its helper to the host."""
    def find():
        return next((ws for ws in cmux_layout() if ws["host"] == host and ws["connected"]), None)
    ws = find()
    if ws:
        return ws
    cmux("ssh", host, "--name", host, "--no-focus", timeout=wait)
    deadline = time.monotonic() + wait
    while True:
        ws = find()
        if ws:
            return ws
        if time.monotonic() > deadline:
            raise Refused("cmux ssh {} did not connect within {}s".format(host, wait))
        time.sleep(3)


def cmux_close_surface(tab, workspace=None):
    """Close a known tab on cmux versions that also require its workspace."""
    try:
        return cmux("close-surface", "--surface", tab)
    except Refused as error:
        if "requires --workspace or --window" not in str(error):
            raise
        workspace = workspace or next((ws["ref"] for ws in cmux_layout()
                                       if any(item["ref"] == tab for item in ws["tabs"])), None)
        if not workspace:
            raise Refused("cmux tab's workspace could not be found: " + tab) from error
        return cmux("close-surface", "--workspace", workspace, "--surface", tab)


def cmux_close_if_idle(place, wait=20):
    """Close a tab that showed the session here once only a shell is left in it. `claude attach` lingers
    a few seconds after its session stops, so the tab is given that long to go idle."""
    if not place or not place.get("tty"):
        return False
    deadline = time.monotonic() + wait
    while True:
        names = subprocess.run(["ps", "-t", place["tty"], "-o", "comm="], capture_output=True, text=True).stdout.split()
        if all(os.path.basename(name) in SHELLS for name in names):
            break
        if time.monotonic() > deadline:
            return False
        time.sleep(1)
    # cmux keeps a workspace's last tab open; the workspace goes instead, and the return recreates it
    # under the same title.
    only = [tab for tab in cmux_tabs(place["workspace_ref"])] == [place["tab"]]
    try:
        if only:
            cmux("close-workspace", "--workspace", place["workspace_ref"])
        else:
            cmux_close_surface(place["tab"], place["workspace_ref"])
        return True
    except Refused:
        return False


def start_here(record, wait=30):
    """Reopen the session as a background session on this machine, as itself: `claude agents` lists it."""
    sid = record["id"]
    if running(sid):
        return
    # As on the host: a saved job state makes any flag start a copy, so it is set aside, kept.
    state = CLAUDE_DIR / "jobs" / sid[:8] / "state.json"
    if state.is_file():
        aside = LEDGER / sid / "job-state-{}.json".format(stamp())
        aside.parent.mkdir(parents=True, exist_ok=True)
        os.replace(str(state), str(aside))
    record["crons"] = carry_crons(record)
    args = ["claude", "--bg", "--resume", sid] + start_flags(record)
    done = subprocess.run(args, cwd=record["local_cwd"], capture_output=True, text=True, timeout=120, env=clean_env())
    started = re.search(r"backgrounded \S+ ([0-9a-f]{8})", done.stdout + done.stderr)
    if started and started[1] != sid[:8]:
        subprocess.run(["claude", "stop", started[1]], capture_output=True, text=True, env=clean_env())
        raise Refused("resuming started a copy ({}), which was stopped".format(started[1]))
    deadline = time.monotonic() + wait
    while not running(sid):
        if time.monotonic() > deadline:
            raise Refused("claude --bg returned but the session is not open: {}".format(
                (done.stdout + done.stderr).strip()[-300:]))
        time.sleep(1)


def land_in_cmux_here(record, attach=None, start=True):
    """Open the home command in its original workspace, recreating it when needed.

    By default start a Claude background session; start=False lets the supplied
    command own the process, including a dedicated Codex TUI.
    """
    if start:
        start_here(record)
    attach = attach or "claude attach {}".format(record["id"][:8])
    left_from = (record.get("cmux") or {}).get("workspace")
    ws = next((w for w in cmux_layout() if not w["host"] and left_from and w["title"] == left_from), None)
    if ws:
        tab = cmux_new_tab(ws["ref"], attach)
        return "cmux tab {} in workspace {}".format(tab, ws["title"])
    name = left_from or record.get("name") or record["id"][:8]
    made = cmux("new-workspace", "--name", name, "--cwd", record["local_cwd"], "--command", attach, "--focus", "false")
    found = re.search(r"workspace:\d+", made)
    return "cmux workspace {} ({})".format(name, found.group(0) if found else "new")


def land_in_cmux_there(record, attach=None):
    """Away: a tab in the host's `cmux ssh` workspace attached to the session running there."""
    ws = cmux_host_workspace(record["host"])
    tab = cmux_new_tab(ws["ref"], attach or "claude attach {}".format(record["id"][:8]))
    record["cmux_remote_tab"] = tab
    record["cmux_remote_workspace"] = ws["ref"]
    return "cmux tab {} in workspace {}".format(tab, ws["title"])


def open_home_window(record, attach=None):
    """Open a home terminal with the supplied command or a Claude background attachment."""
    if not os.path.isdir(record["local_cwd"]):
        return "not opened: {} no longer exists here".format(record["local_cwd"])
    command = "cd {} && claude attach {}".format(shlex.quote(record["local_cwd"]), record["id"][:8])
    if attach:
        command = attach
    if sys.platform == "darwin":
        script = ('on run argv\ntell application "Terminal"\ndo script (item 1 of argv)\nactivate\n'
                  'end tell\nend run')
        done = subprocess.run(["osascript", "-", command], input=script, capture_output=True, text=True,
                              env=clean_env())
        return "opened Terminal" if done.returncode == 0 else "Terminal failed: " + done.stderr.strip()
    done = subprocess.run([sys.executable, "-c", WINDOW_PY, command], capture_output=True, text=True,
                          env=clean_env())
    return done.stdout.strip() or done.stderr.strip()


def fork_other_side(local, local_records, remote_records, merged, record, trip):
    """The side that does not keep the session's id, as its own session from the shared point: with
    --branch there, this machine's turns (the transcript as it is now); with --branch here, the host's
    (the shared start plus its turns). Its subagent transcripts and sidecars are copied like a fork's."""
    sid = record["id"]
    if merged["branch"] == "there":
        source = local
    else:
        staged = trip / "branch"
        staged.mkdir(exist_ok=True)
        source = staged / (sid + ".jsonl")
        source.write_text(dump(local_records[:merged["shared"]] + remote_records[merged["shared"]:]), encoding="utf-8")
    try:
        forked = fork_session(source, target_cwd=record["local_cwd"] if source != local else None,
                              label="move-branch-" + merged["branch"])
    except (ValueError, OSError) as error:
        raise Refused("could not fork the {} side: {}; files were pulled, transcript unchanged".format(
            "local" if merged["branch"] == "there" else "remote", error))
    subagents = local.parent / sid
    copy_to = Path(forked["path"]).parent / forked["id"]
    if source != local and subagents.is_dir() and not copy_to.exists():
        shutil.copytree(str(subagents), str(copy_to))
    return {"id": forked["id"], "side": "here" if merged["branch"] == "there" else record["host"],
            "resume": forked["resume"]}


def move_back(session_id, stop=False, keep_both=False, window=True, after_exit=0, after_idle=0,
              leaving=False, accept_down=(), start=True, subagents="wait", branch=None):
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
    # What it started on the host while away, checked there and settled before it is stopped there.
    seen = LEDGER / sid / "services-{}.jsonl".format(stamp())
    rsync("{}:{}".format(host, record["remote_transcript"]), str(seen))
    left_there = settle_services(read_records(seen)[record.get("local_lines", 0):], host=host,
                                 leaving=leaving, accept_down=accept_down)
    stopped = None
    if stop or after_idle:
        held = hold_for_subagents(sid, subagents, host=host, limit=after_idle, tell=notify, destination="home")
        if held and not held.get("subagents_cut_off"):
            wait_left(sid, max(after_idle, 900), host=host, tell=notify)
        stopped = stop_remote(record)
        if stopped is not None:
            stopped.update(held)
        if record.get("cmux_remote_tab") and cmux_bin():
            try:
                cmux_close_surface(record["cmux_remote_tab"], record.get("cmux_remote_workspace"))
            except Refused:
                pass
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
    newline = "" if not before or before.endswith("\n") else "\n"
    try:
        tail, diverged = extension(local_records, remote_records), None
    except Refused as error:
        diverged = error
    if not diverged:
        text, merged = before + newline + dump(tail), {"appended": len(tail)}
    elif branch:
        # Both continued from a shared point: one side keeps the session's id, the other becomes its own
        # session forked from that point (fork-session, after the files are home), so both can be resumed.
        # Nothing is removed from the transcript: with "there", the host's turns are added after this
        # machine's as a second branch from the shared point, and the session resumes on them.
        k = shared_prefix(local_records, remote_records)
        remote_tail = remote_records[k:]
        text = before + newline + dump(remote_tail) if branch == "there" else before
        merged = {"shared": k, "branch": branch, "remote_turn_lines": len(remote_tail),
                  "local_turn_lines": len(local_records) - k}
    elif keep_both:
        k, first, second, earlier = graft(local_records, remote_records)
        lines = before.splitlines(keepends=True)
        if len(lines) != len(local_records):
            raise Refused("local transcript lines do not match its records; nothing changed")
        shared = "".join(lines[:k])
        text = shared + ("" if not shared or shared.endswith("\n") else "\n") + dump(first) + dump(second)
        local_n, remote_n = (len(first), len(second)) if earlier == "local" else (len(second), len(first))
        merged = {"shared": k, "remote_turn_lines": remote_n, "local_turn_lines": local_n, "earlier_first": earlier}
    else:
        raise Refused("{}. Nothing changed; --branch there|here keeps both as two sessions from the shared "
                      "point, --keep-both joins them one after the other".format(diverged))
    pulled = {}
    if record["workspace"]:
        local_root, remote_root = record["workspace"]["local"], record["workspace"]["remote"]
        replaced = "--backup-dir=" + str(trip / "replaced" / "workspace")
        # A folder gone on either side brings no files; the conversation still comes home.
        pulled["workspace"], synced = fetch_folder(host, remote_root, local_root, trip, replaced)
        if synced:
            pulled["git"] = synced
    for n, pair in enumerate(record.get("carried") or []):
        files, synced = fetch_folder(host, pair["remote"], pair["local"], trip,
                                     "--backup-dir=" + str(trip / "replaced" / "carried-{}".format(n)))
        pulled.setdefault("carried", {})[pair["local"]] = dict(synced or {}, files=(
            len(files) if isinstance(files, list) else files))
    remote_sidecars = move_sidecars(Path(record["remote_transcript"]), sid)
    for (kind, dst), (_, src) in zip(move_sidecars(local, sid), remote_sidecars):
        src = sidecar_at(record["remote_home"], kind, sid, src)
        if ssh(host, "test -d {} && echo yes".format(shlex.quote(str(src))), check=False).strip():
            pulled[kind] = rsync("--mkpath", "--backup", "--backup-dir=" + str(trip / "replaced" / kind),
                                 "{}:{}/".format(host, src), str(dst) + "/")
    if "jobs" in pulled:
        pulled["jobs_state"] = remap_local_job(record)
    remote_memory = str(Path(record["remote_transcript"]).parent / "memory")
    if ssh(host, "test -d {} && echo yes".format(shlex.quote(remote_memory)), check=False).strip():
        pulled["memory"] = rsync("--mkpath", "--backup", "--backup-dir=" + str(trip / "replaced" / "memory"),
                                 "{}:{}/".format(host, remote_memory), str(local.parent / "memory") + "/")
    local_subagents = local.parent / sid / "subagents"
    if subagent_worktrees(local_subagents):  # the pulled metas name the host's worktree paths
        pairs = ([(record["workspace"]["remote"], record["workspace"]["local"])] if record["workspace"] else []) + \
            [(c["remote"], c["local"]) for c in record.get("carried") or []]
        report, mapping = carry_worktrees(local_subagents, pairs, host, None, host, trip,
                                          "--backup-dir=" + str(trip / "replaced" / "worktree"))
        pulled["subagent_worktrees"] = report
        remap_metas(local_subagents, mapping)
    # Files are home; the transcript goes last, only if neither side touched it meanwhile.
    if running(sid) or running(sid, host) or local.read_text(encoding="utf-8") != before:
        raise Refused("session was opened during the return; files were pulled (replaced copies in {}), "
                      "transcript unchanged. Exit it and rerun back".format(trip))
    if merged.get("branch"):
        merged["forked"] = fork_other_side(local, local_records, remote_records, merged, record, trip)
    commit_transcript(local, text)
    # The newest answer, from either machine, sets the model it comes back on.
    record.update(state="home", returned_at=stamp(), merged=merged, trips=record["trips"] + [trip.name],
                  model=session_model(read_records(local)) or record.get("model"),
                  remote_seen_sha=file_sha(trip / "remote.jsonl"))
    save_record(record)
    result = {"id": sid, "merged": merged, "backups": str(trip),
              "pulled": {k: (len(v) if isinstance(v, list) else v) for k, v in pulled.items()},
              "workspace_changes": (pulled.get("workspace") if isinstance(pulled.get("workspace"), list) else [])[:40],
              "resume": "cd {} && claude --resume {}".format(shlex.quote(record["local_cwd"]), sid)}
    if stopped:
        result["stopped"] = stopped
    result["left_running_on_" + host] = left_there
    try:
        result["chats"] = retarget_chats(sid, (text_config() or {}).get("host") or text_host())
    except (Refused, ValueError, OSError, subprocess.TimeoutExpired) as error:
        result["chats"] = "not moved: {}".format(error)
    result["note_on_" + host] = mark_returned(record)
    # Home it runs in the background, as it did away; the window is only where it is shown.
    if start:
        try:
            start_here(record)
            result["started"] = "running here in the background"
        except Refused as error:
            result["started"] = "not started: {}".format(error)
        result["model"], result["crons"] = record.get("model"), record.get("crons")
        save_record(record)
    if window and start and result["started"].startswith("running"):
        if cmux_bin():
            try:
                result["window"] = land_in_cmux_here(record)
            except Refused as error:
                result["window"] = "cmux tab not opened: {}; it is in claude agents here".format(error)
        else:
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
    if not record.get("model"):  # records from before the model was carried
        record["model"] = session_model(read_records(Path(record["local_transcript"])))
    started = start_remote(record)
    shown = None
    if window:
        shown = land_in_cmux_there(record) if cmux_bin() else open_window(record)
    save_record(record)
    return {"id": record["id"], "started": started, "trust": record.get("trust"), "job_state": record.get("job_state"),
            "window": shown}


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
    """A detached waiter has no one reading its stdout: a refusal also goes to the user."""
    if os.environ.get("MOVE_SESSION_WAITER"):
        message = "move stopped: {}".format(error)
        sid = os.environ.get("MOVE_SESSION_WAITER_SESSION")
        try:
            record = load_record(sid) if sid else None
        except (OSError, ValueError):
            record = None
        if record:
            returning = os.environ.get("MOVE_SESSION_WAITER_VERB") == "back"
            side = "local" if returning else "remote"
            workspace = record.get("workspace")
            pairs = ([workspace] if isinstance(workspace, dict) else [])
            pairs += (record.get("folders") or []) + (record.get("carried") or [])
            paths = [pair[side] for pair in pairs if pair.get(side)]
            paths += [record.get(side + "_transcript") or record.get(side + "_cwd")]
            destinations = list(dict.fromkeys(path for path in paths if path))
            if not returning:
                destinations = ["{}:{}".format(record["host"], path) for path in destinations]
            if destinations:
                message += " Files may have been copied to {}.".format(", ".join(destinations))
        notify(message)


def detach_waiter(session_id, verb, argv=None):
    """Rerun this command in its own process session, so it outlives the session it waits for."""
    log = LEDGER / session_id / (verb + "-waiter.log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as stream:
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve())] + (sys.argv[1:] if argv is None else argv),
                                 env=clean_env(MOVE_SESSION_WAITER="1", MOVE_SESSION_WAITER_SESSION=session_id,
                                               MOVE_SESSION_WAITER_VERB=verb), stdin=subprocess.DEVNULL,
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
        try:
            r = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        # Codex UUIDv7 threads created within a minute can share the first eight characters.
        rows.append({"id": str(r.get("id", path.parent.name)) if r.get("kind") == "codex" else str(r.get("id", path.parent.name))[:8], "kind": r.get("kind", "claude"),
                     "title": r.get("title"), "state": r.get("state"), "host": r.get("host"),
                     "workspace": bool(r.get("workspace") or r.get("folders")),
                     "since": r.get("returned_at") or r.get("moved_at")})
    return rows


def codex_main(argv):
    """`move_session.py --codex <verb> ...`: the same verbs for a Codex thread (codex_move.py)."""
    import sqlite3
    import codex_move
    try:
        codex_move.main(argv)
    except (codex_move.Refused, OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
        print("REFUSED: {}".format(error), file=sys.stderr, flush=True)
        report_refusal(error)
        sys.exit(1)


def main():
    # --claude (the default) and --codex pick the kind of session, anywhere on the line.
    kinds = {"--claude", "--codex"} & set(sys.argv[1:])
    if len(kinds) > 1:
        sys.exit("REFUSED: pass --claude or --codex, not both")
    argv = [a for a in sys.argv[1:] if a not in kinds]
    if kinds == {"--codex"}:
        return codex_main(argv)
    sys.argv[1:] = argv
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("plan", help="Report what moving this session would need; changes nothing")
    p.add_argument("session")
    p = sub.add_parser("out", help="Send the session (and optionally its workspace) to a host")
    p.add_argument("session")
    p.add_argument("--host", required=True)
    p.add_argument("--workspace", help="Local folder to carry with it; must contain the session cwd")
    p.add_argument("--to-dir", help="Remote folder for the workspace (or the cwd, without one)")
    p.add_argument("--cwd", metavar="REMOTE_DIR",
                   help="Without --workspace: the folder the session works in there, existing or created "
                        "(e.g. a checkout already on the host, when the work was done there over ssh)")
    p.add_argument("--carry", action="append", default=[], metavar="LOCAL[:REMOTE]",
                   help="Another folder to take along and bring back, apart from the session's cwd (repeatable); "
                        "REMOTE defaults to the same place under the host's home")
    p.add_argument("--no-start", action="store_true", help="Do not reopen it in the background on the host")
    p.add_argument("--no-window", action="store_true",
                   help="Do not show it: no cmux tab here (or desktop window on the host without cmux)")
    p.add_argument("--remote-window", action="store_true",
                   help="Also open a terminal on the host's desktop (a viewer there holds up the return)")
    p.add_argument("--after-exit", type=int, default=0, metavar="SECONDS",
                   help="Wait up to SECONDS for the session to close here, then move it (terminal sessions)")
    p.add_argument("--stop", action="store_true",
                   help="Close a background session here first (claude stop) if it is idle")
    p.add_argument("--leaving", action="store_true",
                   help="This machine is going offline: refuse while a service the session started still runs here")
    p.add_argument("--accept-down", action="append", default=[], metavar="NAME",
                   help="With --leaving: let this service go down with the machine (repeatable)")
    p.add_argument("--subagents", choices=SUBAGENT_MODES, default="wait",
                   help="Subagents still working: wait for them (default; refuses without a waiter), pause them "
                        "at a safe point to continue after the move, or stop them now")
    p = sub.add_parser("start", help="Reopen an away session in the background on its host")
    p.add_argument("session")
    p.add_argument("--no-window", action="store_true", help="Do not open a terminal on the host's desktop")
    p = sub.add_parser("back", help="Bring an away session home: append new turns, pull files")
    p.add_argument("session")
    p.add_argument("--stop", action="store_true", help="Close the remote session first (claude stop) if it is idle")
    p.add_argument("--no-start", action="store_true", help="Leave it closed here; a message reopens it")
    p.add_argument("--keep-both", action="store_true",
                   help="If it was continued here too, join the shared start, the block of turns that began earlier, then the later block")
    p.add_argument("--branch", choices=("there", "here"),
                   help="If it was continued here too: keep both as two sessions from the shared point; the "
                        "session's id continues the host's turns (there) or this machine's (here), and the other "
                        "side becomes a forked session")
    p.add_argument("--no-window", action="store_true", help="Do not show it here: no cmux tab (or Terminal window without cmux)")
    p.add_argument("--leaving", action="store_true",
                   help="The host is going offline: refuse while a service the session started there still runs")
    p.add_argument("--accept-down", action="append", default=[], metavar="NAME",
                   help="With --leaving: let this service go down with the host (repeatable)")
    p.add_argument("--subagents", choices=SUBAGENT_MODES, default="wait",
                   help="Subagents still working there: wait, pause at a safe point, or stop them now")
    p.add_argument("--after-exit", type=int, default=0, metavar="SECONDS",
                   help="Detach; wait up to SECONDS for the session to close on this machine, then bring it home")
    p.add_argument("--after-idle", type=int, default=0, metavar="SECONDS",
                   help="Detach; wait up to SECONDS for the remote session to go idle, then bring it home "
                        "(how a moved session asks to go home)")
    p = sub.add_parser("routes", help="Point its /text chats at where it runs, and repair the note it left")
    p.add_argument("session")
    p = sub.add_parser("relocate", help="Move the session to another folder on this machine, keeping its id")
    p.add_argument("session")
    p.add_argument("--cwd", required=True, metavar="DIR", help="The folder it works in from now on (must exist)")
    p.add_argument("--from", dest="from_dir", metavar="DIR",
                   help="The folder prefix that moved (default: the session's launch folder)")
    p.add_argument("--stop", action="store_true", help="Stop it here first if it runs in the background")
    p.add_argument("--no-start", action="store_true", help="Leave it closed afterwards")
    p.add_argument("--subagents", choices=SUBAGENT_MODES, default="wait",
                   help="Subagents still working: wait for them, pause them, or stop them")
    p = sub.add_parser("worktrees", help="Where its worktree subagents can be resumed; --bring repairs a past move")
    p.add_argument("session")
    p.add_argument("--bring", action="store_true",
                   help="For a session that is home: bring its subagent worktrees here from the host")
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
        if args.cwd and (args.workspace or args.to_dir):
            raise Refused("--cwd is the session's folder there when no workspace travels; with --workspace, "
                          "--to-dir places it")
        result = move_out(sid, args.host, args.workspace, args.to_dir or args.cwd, not args.no_start, args.after_exit,
                          not args.no_window, args.stop, args.remote_window, args.leaving, tuple(args.accept_down),
                          tuple(args.carry), args.subagents)
    elif args.verb == "start":
        result = start_away(sid, not args.no_window)
    elif args.verb == "back":
        result = move_back(sid, args.stop, args.keep_both, not args.no_window, args.after_exit, args.after_idle,
                           args.leaving, tuple(args.accept_down), not args.no_start, args.subagents, args.branch)
    elif args.verb == "routes":
        result = routes(sid)
    elif args.verb == "check":
        result = check(sid)
    elif args.verb == "relocate":
        result = relocate(sid, args.cwd, args.stop, False if args.no_start else None, args.subagents, args.from_dir)
    elif args.verb == "worktrees":
        result = worktrees(sid, args.bring)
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
