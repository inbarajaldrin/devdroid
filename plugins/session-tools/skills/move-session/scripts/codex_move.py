#!/usr/bin/env python3
"""Move a saved Codex rollout over SSH, keeping its thread ID and append-only history.

Integration: dispatch `move_session.py --codex <args>` to main(args), or invoke this
script directly. Verbs: plan ID; out ID --host HOST [--workspace DIR --to-dir DIR |
--cwd DIR] [--carry LOCAL[:REMOTE]] [--no-start]; start ID [--prompt-file FILE];
check ID [--prompt-file FILE]; back ID [--no-start]; status.

The native app-server resumes by ID and rebuilds its own indexes from the rollout.
No auth, config, history.jsonl, SQLite database, or shell environment is imported.
Structured cwd/root paths travel; conversation text and encrypted content stay
byte-for-byte values. Referenced local image assets travel separately. Dynamic
client tools, attached threads and spawned agents require their owning runtime and
are refused. No terminal UI or WhatsApp routing is claimed by this adapter.

Both native writer locks are held throughout a transfer. An open thread, including
an idle daemon thread, is refused. Starts run a continuation turn in the managed
daemon, with thread_unload_delay_secs=0 so an unattended thread unloads after its
turn. Exit attached clients before back; this script never stops a shared daemon.
All rollout writes are exclusive creation or checked append, with backups first.
Requires Codex 0.172.0+ and the same OpenAI account on both machines. Unattended
starts require approval_policy=never; --no-start preserves interactive policies
for a later native Codex attachment. Pending goals and queued inputs are refused.
"""

import argparse
import base64
import contextlib
import fcntl
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import move_session as move

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fork-session/scripts"))
import codex_fork

Refused = move.Refused
CODEX_HOME = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def records(data):
    if data and not data.endswith(b"\n"):
        raise Refused("incomplete final rollout line; nothing appended")
    try:
        rows = [json.loads(line) for line in data.splitlines()]
    except (ValueError, UnicodeError) as error:
        raise Refused("invalid rollout JSON: {}".format(error)) from error
    if not rows or rows[0].get("type") != "session_meta":
        raise Refused("rollout must begin with session_meta")
    return rows


def encode(rows):
    return move.dump(rows).encode("utf-8")


def remap(rows, mapping):
    # Tool outputs, instructions, messages and encrypted reasoning are history.
    def structural(value):
        if isinstance(value, dict):
            return {key: move.remap_paths(item, mapping) if key in {
                "cwd", "working_directory", "runtime_workspace_roots", "workspace_roots",
                "writable_roots", "readable_roots", "path", "root", "roots"
            } else structural(item) for key, item in value.items()}
        if isinstance(value, list):
            return [structural(item) for item in value]
        return value

    result = []
    for row in rows:
        if row.get("type") in {"session_meta", "turn_context", "world_state"}:
            row = structural(row)
        elif row.get("type") == "response_item":
            row = json.loads(json.dumps(row))
            payload = row.get("payload") or {}
            if payload.get("type") == "message":
                for part in payload.get("content") or []:
                    for key in ("image_url", "image_path", "path"):
                        if isinstance(part.get(key), str):
                            value = part[key]
                            prefix = "file://" if value.startswith("file://") else ""
                            part[key] = prefix + move.remap_paths(value[len(prefix):], mapping)
        result.append(row)
    return result


class Store:
    """Codex filesystem operations, also executed unchanged by the SSH guard."""

    def __init__(self, home, sid):
        self.home, self.sid = Path(home), str(uuid.UUID(sid))
        self.lock = None

    def __enter__(self):
        directory = self.home / "thread-writer-locks"
        directory.mkdir(parents=True, exist_ok=True)
        # Native cleanup unlinks stale lock files under exclusive home coordination.
        # Coordinate opening the inode, then retain only this thread's writer lock.
        with (directory / ".coordination.lock").open("a") as coordination:
            try:
                fcntl.flock(coordination, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise Refused("Codex writer-lock maintenance is busy; nothing moved") from error
            self.lock = (directory / (self.sid + ".lock")).open("a")
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                self.lock.close()
                raise Refused("Codex thread {} is open; exit its clients and wait for it to unload; nothing moved"
                              .format(self.sid)) from error
        return self

    def __exit__(self, *args):
        if self.lock:
            self.lock.close()

    def path(self):
        matches = []
        for directory in ("sessions", "archived_sessions"):
            matches.extend((self.home / directory).rglob("*-" + self.sid + ".jsonl"))
        if len(matches) > 1:
            raise Refused("multiple rollouts for {}: {}".format(self.sid, matches))
        return matches[0] if matches else None

    def snapshot(self):
        self.runtime_state()
        path = self.path()
        return {"path": str(path) if path else None,
                "data": base64.b64encode(path.read_bytes() if path else b"").decode()}

    def runtime_state(self):
        for database in self.home.glob("state_*.sqlite"):
            db = sqlite3.connect("file:{}?mode=ro".format(database), uri=True)
            try:
                tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
                for table, column in (("thread_dynamic_tools", "thread_id"), ("thread_attachments", "thread_id"),
                                      ("thread_spawn_edges", "parent_thread_id"), ("thread_spawn_edges", "child_thread_id")):
                    if table in tables and db.execute("select 1 from {} where {}=? limit 1".format(table, column),
                                                     (self.sid,)).fetchone():
                        raise Refused("thread has {} runtime state; moving it is not supported; nothing moved".format(table))
                if "threads" in tables:
                    columns = {row[1] for row in db.execute("pragma table_info(threads)")}
                    if "attached_thread_parent_id" in columns and db.execute(
                        "select 1 from threads where id=? and attached_thread_parent_id is not null", (self.sid,)).fetchone():
                        raise Refused("attached thread requires its owning runtime; nothing moved")
            finally:
                db.close()
        for pattern, table, condition in (("goals_*.sqlite", "thread_goals", " and status != 'complete'"),
                                          ("queue_*.sqlite", "queued_items", "")):
            for database in self.home.glob(pattern):
                db = sqlite3.connect("file:{}?mode=ro".format(database), uri=True)
                try:
                    exists = db.execute("select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone()
                    if exists and db.execute("select 1 from {} where thread_id=?{} limit 1".format(table, condition),
                                             (self.sid,)).fetchone():
                        raise Refused("thread has pending {} runtime state; nothing moved".format(table))
                finally:
                    db.close()

    def destination(self, path):
        path = Path(path)
        # A caller can only install this UUID under the active sessions directory.
        if not path.resolve().is_relative_to((self.home / "sessions").resolve()):
            raise Refused("destination rollout is outside active sessions")
        if not path.name.endswith("-" + self.sid + ".jsonl"):
            raise Refused("destination filename has a different thread ID")
        if path.is_symlink():
            raise Refused("rollout path is a symlink")
        existing = self.path()
        if existing and existing != path:
            raise Refused("thread already has a rollout at {}".format(existing))
        return path

    def write_tail(self, path, tail):
        if tail:
            path.parent.mkdir(parents=True, exist_ok=True)
            mode = os.O_WRONLY | (os.O_APPEND if path.exists() else os.O_CREAT | os.O_EXCL)
            fd = os.open(path, mode, 0o600)
            with os.fdopen(fd, "ab") as stream:
                stream.write(tail)
                stream.flush()
                os.fsync(stream.fileno())

    def prepare(self, path, expected, tail, backup):
        path = self.destination(path)
        before = path.read_bytes() if path.exists() else b""
        if hashlib.sha256(before).hexdigest() != expected:
            raise Refused("rollout changed since snapshot; nothing appended")
        if before and not before.endswith(b"\n"):
            raise Refused("incomplete final rollout line; nothing appended")
        tail = base64.b64decode(tail, validate=True)
        if tail and not tail.endswith(b"\n"):
            raise Refused("append must end with a newline")
        backup = Path(backup)
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.parent.chmod(0o700)
        with backup.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(before)
            stream.flush()
            os.fsync(stream.fileno())
        # Publish intent before the first rollout byte. A crash halfway through a
        # JSON line is repaired only by appending the remaining intended bytes.
        with Path(str(backup) + ".intent.json").open("x") as stream:
            json.dump({"path": str(path), "expected": expected, "tail": base64.b64encode(tail).decode()}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        return {"path": str(path), "appended_bytes": len(tail), "backup": str(backup)}

    def append(self, path, expected, tail, backup):
        result = self.prepare(path, expected, tail, backup)
        self.write_tail(Path(result["path"]), base64.b64decode(tail, validate=True))
        return result

    def recover(self, backup):
        intent = Path(str(backup) + ".intent.json")
        if not intent.exists():
            return {"recovered_bytes": 0}
        journal = json.loads(intent.read_text())
        path = self.destination(journal["path"])
        base = Path(backup).read_bytes()
        if hashlib.sha256(base).hexdigest() != journal["expected"]:
            raise Refused("append journal backup is inconsistent; nothing appended")
        intended = base + base64.b64decode(journal["tail"], validate=True)
        current = path.read_bytes() if path.exists() else b""
        if not intended.startswith(current) or len(current) < len(base):
            raise Refused("rollout differs from the interrupted append's intent; nothing appended")
        tail = intended[len(current):]
        if tail and current != base:
            kept = Path(str(backup) + ".recovery-" + uuid.uuid4().hex)
            with kept.open("xb") as stream:
                stream.write(current)
        self.write_tail(path, tail)
        return {"recovered_bytes": len(tail), "intended_sha256": hashlib.sha256(intended).hexdigest()}


def login_command(argv):
    return "bash -lc " + shlex.quote(shlex.join([str(arg) for arg in argv]))


def facts(host=None):
    """Read-only capability/auth check; no session bytes are sent."""
    program = r'''
import json, os, pathlib, shutil, subprocess
tools = {name: shutil.which(name) for name in ('codex', 'python3', 'rsync')}
def run(args):
    p = subprocess.run(args, capture_output=True, text=True)
    return {'code': p.returncode, 'text': (p.stdout + p.stderr).strip()}
print(json.dumps({'home': str(pathlib.Path.home()),
 'codex_home': str(pathlib.Path(os.environ.get('CODEX_HOME', str(pathlib.Path.home()/'.codex'))).expanduser()),
 'tools': tools, 'version': run([tools['codex'], '--version']) if tools['codex'] else None,
 'auth': run([tools['codex'], 'login', 'status']) if tools['codex'] else None,
 'rsync': run([tools['rsync'], '--version']) if tools['rsync'] else None}))
'''
    if host:
        raw = move.ssh(host, login_command(["python3", "-c", program]))
    else:
        raw = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=True).stdout
    result = json.loads(raw)
    missing = [name for name, path in result["tools"].items() if not path]
    if missing:
        raise Refused("{} lacks {}; nothing moved".format(host or "home", ", ".join(missing)))
    if result["auth"]["code"] != 0 or "Logged in" not in result["auth"]["text"]:
        raise Refused("Codex is not signed in on {}; run codex login there; nothing moved".format(host or "home"))
    version = re.search(r"(\d+)\.(\d+)\.(\d+)", result["version"]["text"])
    if not version or tuple(map(int, version.groups())) < (0, 172, 0):
        raise Refused("Codex 0.172.0+ with native writer locks is required; nothing moved")
    version = re.search(r"version (\d+)\.(\d+)\.(\d+)", result["rsync"]["text"])
    # On the Mac the shared helper locates Homebrew rsync even when PATH finds openrsync.
    if host and (not version or tuple(map(int, version.groups())) < (3, 2, 3)):
        raise Refused("{} needs rsync 3.2.3+; nothing moved".format(host))
    return result


class RemoteStore:
    """Keep the destination's native writer lock over one observed SSH connection."""

    def __init__(self, host, home, sid):
        self.host, self.home, self.sid = host, home, sid

    def __enter__(self):
        program = "\n".join([
            "import base64,fcntl,hashlib,json,os,sqlite3,sys,uuid",
            "from pathlib import Path", "Refused=RuntimeError", inspect.getsource(Store),
            "try:", " with Store(sys.argv[1],sys.argv[2]) as store:",
            "  print(json.dumps({'ready':True}),flush=True)",
            "  for line in sys.stdin:", "   request=json.loads(line)",
            "   if request['op']=='release': break",
            "   try:",
            "    result=getattr(store,request['op'])(**request.get('args',{}))",
            "    print(json.dumps({'result':result}),flush=True)",
            "   except Exception as error: print(json.dumps({'error':str(error)}),flush=True)",
            "except Exception as error: print(json.dumps({'error':str(error)}),flush=True)",
        ])
        self.process = subprocess.Popen(["ssh", "-o", "BatchMode=yes", self.host,
            login_command(["python3", "-u", "-c", program, self.home, self.sid])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.response()
        except Exception:
            self.__exit__()
            raise
        return self

    def response(self):
        # SSH connection loss is a refusal, never an empty snapshot.
        import select
        if not select.select([self.process.stdout], [], [], 60)[0]:
            raise Refused("SSH writer guard did not answer within 60s")
        line = self.process.stdout.readline()
        if not line:
            raise Refused("SSH writer guard exited: " + self.process.stderr.read()[-500:])
        result = json.loads(line)
        if "error" in result:
            raise Refused(result["error"])
        return result.get("result")

    def call(self, op, **args):
        self.process.stdin.write(json.dumps({"op": op, "args": args}) + "\n")
        self.process.stdin.flush()
        return self.response()

    def snapshot(self):
        return self.call("snapshot")

    def append(self, **args):
        return self.call("append", **args)

    def recover(self, **args):
        return self.call("recover", **args)

    def __exit__(self, *args):
        if getattr(self, "process", None):
            self.process.stdin.close()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=10)
            self.process.stdout.close()
            self.process.stderr.close()


def snapshot_bytes(snapshot):
    return base64.b64decode(snapshot["data"], validate=True)


def resolve(query):
    matches = []
    for directory in ("sessions", "archived_sessions"):
        for path in (CODEX_HOME / directory).rglob("*.jsonl"):
            sid = path.stem[-36:]
            if sid.startswith(query):
                matches.append((sid, path))
    if len(matches) != 1:
        raise Refused("expected one Codex rollout for {!r}, found {}; use its UUID".format(query, len(matches)))
    sid, path = matches[0]
    if "archived_sessions" in path.parts:
        raise Refused("unarchive this thread in Codex before moving it")
    return str(uuid.UUID(sid)), path


def settings(rows):
    meta = rows[0]["payload"]
    turn = next((row["payload"] for row in reversed(rows) if row.get("type") == "turn_context"), {})
    source = meta.get("source")
    if meta.get("dynamic_tools") or meta.get("parent_thread_id") or meta.get("attached_to_thread_id") or (
            isinstance(source, dict) and "subagent" in source):
        raise Refused("client dynamic tools or attached/subagent thread require their owning runtime")
    policy = turn.get("sandbox_policy") or {}
    sandbox = policy.get("type", "read-only")
    if sandbox not in {"read-only", "workspace-write", "danger-full-access"}:
        raise Refused("cannot reproduce this thread's sandbox policy: " + sandbox)
    result = {"sandbox": sandbox, "approvalPolicy": turn.get("approval_policy", "never"),
              "config": {"thread_unload_delay_secs": 0}}
    if turn.get("approvals_reviewer"):
        result["approvalsReviewer"] = turn["approvals_reviewer"]
    for source, dest in ((turn.get("model"), "model"), (meta.get("model_provider"), "modelProvider")):
        if source:
            result[dest] = source
    if turn.get("effort"):
        result["config"]["model_reasoning_effort"] = turn["effort"]
    if sandbox == "workspace-write":
        result["config"]["sandbox_workspace_write"] = {key: value for key, value in policy.items() if key != "type"}
    return result


def check_runtime(sid):
    """Runtime-only state cannot be recreated by copying shared databases."""
    Store(CODEX_HOME, sid).runtime_state()


def asset_paths(rows):
    paths = set()
    for row in rows:
        payload = row.get("payload") or {}
        if row.get("type") == "response_item" and payload.get("type") == "message":
            for part in payload.get("content") or []:
                for key in ("image_url", "image_path", "path"):
                    value = part.get(key)
                    if isinstance(value, str):
                        value = value.removeprefix("file://")
                        if value.startswith("/"):
                            paths.add(value)
    return sorted(paths)


def plan(query):
    sid, path = resolve(query)
    data = path.read_bytes()
    rows = records(data)
    check_runtime(sid)
    meta = rows[0]["payload"]
    if meta.get("id") != sid:
        raise Refused("session_meta and filename disagree about the thread ID")
    return {"id": sid, "kind": "codex", "provider": "codex", "title": "Codex " + sid[:8],
            "local_transcript": str(path),
            "local_cwd": next((row["payload"]["cwd"] for row in reversed(rows)
                               if row.get("type") == "turn_context" and row["payload"].get("cwd")), meta["cwd"]),
            "lines": len(rows), "source_sha256": digest(data), "resume": settings(rows), "assets": asset_paths(rows),
            "owner": {"user": meta.get("creator_user_id"), "account": meta.get("creator_account_id")}
                if meta.get("account_scoped") else None,
            "not_carried": ["auth/config", "shell snapshots", "global databases/history", "terminal UI", "WhatsApp routes"]}


def remote_path(value, home):
    if value == "~" or value.startswith("~/"):
        value = home + value[1:]
    if not value.startswith("/"):
        value = home + "/" + value
    return os.path.normpath(value)


def folder_pair(local, remote, home):
    local = str(Path(local).expanduser().resolve())
    if not Path(local).is_dir():
        raise Refused("no such folder: " + local)
    for forbidden in (CODEX_HOME / "sessions", CODEX_HOME / "archived_sessions", Path.home() / ".claude/projects"):
        if move.inside(local, str(forbidden.resolve())) or move.inside(str(forbidden.resolve()), local):
            raise Refused("workspace/carry cannot contain session storage: " + local)
    target = remote_path(remote, home) if remote else home + (local[len(str(Path.home())):]
        if move.inside(local, str(Path.home())) else "/moved-sessions/" + Path(local).name)
    return {"local": local, "remote": target}


def validate_remote_folders(host, pairs, remote, cwd):
    protected = [remote["codex_home"] + "/sessions", remote["codex_home"] + "/archived_sessions",
                 remote["home"] + "/.claude/projects"]
    paths = [cwd] + [pair["remote"] for pair in pairs] + protected
    _, raw, _ = move.at(host, ["python3", "-c",
        "import json,os,sys; print(json.dumps([os.path.realpath(p) for p in json.loads(sys.argv[1])]))",
        json.dumps(paths)], check=True)
    canonical = json.loads(raw)
    if len(canonical) != len(paths):
        raise Refused("could not resolve destination folders")
    for number, target in enumerate(canonical[:len(pairs) + 1]):
        if any(move.inside(target, path) or (number > 0 and move.inside(path, target))
               for path in canonical[-len(protected):]):
            raise Refused("destination folder resolves into session storage; nothing moved")
    for pair, target in zip(pairs, canonical[1:]):
        pair["remote"] = target
    return canonical[0]


def validate_return_folders(record):
    # Saved paths can acquire symlinks while a session is away. Resolve them again
    # before rsync can replace any files, including on a retry of back.
    for pair in record["folders"]:
        if Path(pair["local"]).is_dir():
            folder_pair(pair["local"], pair["remote"], record["remote_home"])
    remote = {"home": record["remote_home"], "codex_home": record["remote_codex_home"]}
    validate_remote_folders(record["host"], record["folders"], remote, record["remote_cwd"])


def sync_folder(pair, host, trip, backup, outbound=True):
    local, remote = pair["local"], pair["remote"]
    if not outbound and (not Path(local).is_dir() or move.at(host, ["test", "-d", remote])[0] != 0):
        return {"files": "not pulled: workspace no longer exists on one side"}
    local_repo, remote_repo = move.is_repo(local), move.is_repo(remote, host)
    if local_repo and outbound and move.git(local, None, "symbolic-ref", "--quiet", "HEAD", check=False)[0]:
        raise Refused("detached workspace HEAD: create a branch before moving it")
    if outbound and local_repo and not remote_repo:
        # A new repository travels as git objects, never as a copied .git directory.
        code, contents, _ = move.at(host, ["python3", "-c",
            "import os,sys; p=sys.argv[1]; print(bool(os.path.exists(p) and os.listdir(p)))", remote], check=True)
        if contents.strip() != "False":
            raise Refused("destination exists and is not a git checkout: " + remote)
        bundle = trip / ("repo-" + uuid.uuid4().hex + ".bundle")
        move.git(local, None, "bundle", "create", str(bundle), "--branches", "HEAD")
        remote_bundle = str(Path(backup).parent / bundle.name)
        move.rsync("--mkpath", str(bundle), "{}:{}".format(host, remote_bundle))
        move.at(host, ["git", "clone", "--quiet", "--origin", move.text_host(), remote_bundle, remote], check=True)
        remote_repo = True
    if local_repo != remote_repo:
        raise Refused("both workspace sides must be repositories, or both ordinary folders")
    if local_repo:
        src, dst = ((None, local), (host, remote)) if outbound else ((host, remote), (None, local))
        return move.git_sync(src, dst, move.text_host() if outbound else host, trip, "--backup-dir=" + backup)
    source, destination = (local + "/", "{}:{}/".format(host, remote)) if outbound else (
        "{}:{}/".format(host, remote), local + "/")
    return move.rsync("--mkpath", "--backup", "--backup-dir=" + backup, *move.excludes(),
                      "--exclude=.git", source, destination)


@contextlib.contextmanager
def ledger_lock(sid):
    directory = move.LEDGER / sid
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    with (directory / "codex-move.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Refused("another move operation owns this thread") from error
        yield


def trip_dir(sid, verb):
    path = move.LEDGER / sid / (verb + "-" + move.stamp() + "-" + uuid.uuid4().hex[:8])
    path.mkdir(parents=True)
    return path


def load(query):
    candidates = [path for path in move.LEDGER.glob(query + "*/record.json")]
    if len(candidates) != 1:
        raise Refused("expected one move ledger for " + query)
    record = json.loads(candidates[0].read_text())
    if record.get("provider") != "codex":
        raise Refused("this ledger belongs to a different session provider")
    return record


def preflight_runtime(info, host):
    if info["resume"].get("modelProvider", "openai") != "openai":
        raise Refused("provider-specific configuration is not portable through this adapter; nothing moved")
    if info.get("owner"):
        account = app_request(host, "account/read", {"refreshToken": False})
        actual = {"user": account.get("userId"),
                  "account": (account.get("workspaceRouting") or {}).get("chatgptAccountId")}
        if actual != info["owner"]:
            raise Refused("destination Codex account differs from this account-scoped rollout; nothing moved")
    model = info["resume"].get("model")
    if model and info["resume"].get("modelProvider", "openai") == "openai":
        models = app_request(host, "model/list", {"includeHidden": True})
        available = {entry.get("model") for entry in models.get("data", [])}
        if model not in available:
            raise Refused("destination does not advertise this thread's model {}; nothing moved".format(model))


def move_out(query, host, workspace=None, to_dir=None, cwd=None, carry=(), start=True, prompt=None):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", host):
        raise Refused("use a plain SSH hostname or alias")
    if cwd and (workspace or to_dir):
        raise Refused("--cwd cannot be combined with --workspace/--to-dir")
    info = plan(query)
    sid = info["id"]
    with ledger_lock(sid):
        previous = move.load_record(sid)
        if previous and (previous.get("provider") != "codex" or previous["state"] not in {"home", "sending"}):
            raise Refused("thread already has an unfinished/away move; use back or status")
        remote = facts(host)
        move.rsync_binary()
        preflight_runtime(info, host)
        if start and info["resume"]["approvalPolicy"] != "never":
            raise Refused("unattended continuation needs approval_policy=never; use --no-start and attach with Codex")
        root = folder_pair(workspace, to_dir, remote["home"]) if workspace else None
        resolved_cwd = str(Path(info["local_cwd"]).resolve())
        if root and not move.inside(resolved_cwd, root["local"]):
            raise Refused("workspace must contain the thread cwd")
        remote_cwd = (root["remote"] + resolved_cwd[len(root["local"]):]) if root else remote_path(
            cwd or to_dir or "~/moved-sessions/" + sid[:8], remote["home"])
        pairs = ([root] if root else []) + [folder_pair(*value.partition(":")[::2], remote["home"]) for value in carry]
        for pair in pairs:
            for forbidden in (remote["codex_home"] + "/sessions", remote["codex_home"] + "/archived_sessions",
                              remote["home"] + "/.claude/projects"):
                if move.inside(pair["remote"], forbidden) or move.inside(forbidden, pair["remote"]):
                    raise Refused("destination workspace cannot contain session storage")
        remote_cwd = validate_remote_folders(host, pairs, remote, remote_cwd)
        mapping = [(info["local_cwd"], remote_cwd)] + [(pair["local"], pair["remote"]) for pair in pairs]
        trip = trip_dir(sid, "out")
        remote_trip = remote["home"] + "/.devdroid/move-session/" + sid + "/" + trip.name
        with Store(CODEX_HOME, sid) as local, RemoteStore(host, remote["codex_home"], sid) as target:
            if previous and previous["state"] == "sending":
                if any(previous.get(key) != value for key, value in
                       (("host", host), ("remote_cwd", remote_cwd), ("folders", pairs))):
                    raise Refused("unfinished send: rerun with the same host and folders")
                target.recover(backup=previous["remote_trip"] + "/remote-before.jsonl")
            before = snapshot_bytes(local.snapshot())
            if digest(before) != info["source_sha256"]:
                raise Refused("source changed since plan; rerun out after it closes; nothing moved")
            rows = records(before)
            settings(rows)
            assets = []
            for asset in asset_paths(rows):
                path = Path(asset)
                if not path.is_file():
                    raise Refused("referenced image asset is missing: " + asset)
                known = next((a["remote"] for a in (previous or {}).get("assets", [])
                              if a["local"] == asset and (previous or {}).get("host") == host), None)
                destination = known or (remote["home"] + "/.devdroid/move-session/" + sid +
                    "/assets/" + digest(path.read_bytes())[:16] + "-" + path.name)
                mapping.append((asset, destination))
                assets.append({"local": asset, "remote": destination})
            sent = remap(rows, mapping)
            there = target.snapshot()
            old_remote = snapshot_bytes(there)
            tail = move.extension(records(old_remote), sent) if old_remote else sent
            remote_rollout = there["path"] or str(Path(remote["codex_home"]) / "sessions" /
                Path(info["local_transcript"]).relative_to(CODEX_HOME / "sessions"))
            record = {**info, "state": "sending", "host": host, "remote_home": remote["home"],
                "workspace": root or {},
                "remote_codex_home": remote["codex_home"], "remote_cwd": remote_cwd,
                "remote_transcript": remote_rollout, "mapping": mapping, "folders": pairs,
                "assets": assets, "trip": str(trip), "remote_trip": remote_trip,
                "resume": move.remap_paths(info["resume"], mapping), "moved_at": move.stamp(),
                "trips": (previous or {}).get("trips", []) + [trip.name]}
            if previous and previous["state"] == "sending":
                if any(previous.get(key) != record.get(key) for key in ("host", "remote_cwd", "folders")):
                    raise Refused("unfinished send: rerun with the same host and folders")
            (trip / "local-before.jsonl").write_bytes(before)
            (trip / "sent.jsonl").write_bytes(encode(sent))
            (trip / "remote-before.jsonl").write_bytes(old_remote)
            move.save_record(record)
            move.at(host, ["mkdir", "-p", remote_cwd, remote_trip], check=True)
            changes = []
            for number, pair in enumerate(pairs):
                changes.append(sync_folder(pair, host, trip, remote_trip + "/replaced/folder-" + str(number)))
            for asset in assets:
                move.rsync("--mkpath", "--backup", "--backup-dir=" + remote_trip + "/replaced/assets",
                           asset["local"], "{}:{}".format(host, asset["remote"]))
            # Recheck our source just before destination append; the native locks prevent resumes.
            if snapshot_bytes(local.snapshot()) != before:
                raise Refused("source rollout changed; send refused before transcript append")
            target.append(path=remote_rollout, expected=digest(old_remote), tail=base64.b64encode(encode(tail)).decode(),
                          backup=remote_trip + "/remote-before.jsonl")
            record.update(state="away", folder_changes=changes)
            move.save_record(record)
        if start:
            record["started"] = start_thread(record, prompt=prompt)
            move.save_record(record)
    return record


def app_request(host, operation, params, wait=False, text=None, background_dir=None):
    # Use the existing protocol implementation on both machines, without installing a second daemon.
    source = Path(codex_fork.__file__).read_text()
    program = r'''
import json,sys,time
from pathlib import Path
request=json.load(sys.stdin)
scope={'__name__':'codex_move_protocol'}
exec(compile(request['source'],'codex_fork.py','exec'),scope)
c=scope['connect_app_server']()
try:
 result=c.request(request['operation'],request['params'])
 if request.get('text') is not None:
  thread=result['thread']
  if thread['id'] != request['params']['threadId']: raise RuntimeError('resume changed thread ID')
  turn=c.request('turn/start',{'threadId':thread['id'],'input':[{'type':'text','text':request['text']}]})['turn']
  result={'threadId':thread['id'],'turnId':turn['id'],'status':turn['status']}
  if request.get('receipt'): Path(request['receipt']).write_text(json.dumps(result))
  if request.get('wait'):
   deadline=time.monotonic()+(365*24*3600 if request.get('receipt') else 600)
   while True:
    message=c.receive(deadline)
    if 'id' in message and 'method' in message:
     raise RuntimeError('interactive request '+message['method']+' requires native Codex attachment; continuation stopped')
    if message.get('method')=='turn/completed' and message.get('params',{}).get('turn',{}).get('id')==turn['id']:
     done=message['params']['turn'];result.update(status=done['status'],turn=done)
     if done['status']!='completed': raise RuntimeError(json.dumps(done.get('error') or done))
     break
  c.request('thread/unsubscribe',{'threadId':thread['id']})
 print(json.dumps(result))
finally:c.close()
'''
    data = json.dumps({"source": source, "operation": operation, "params": params, "wait": wait, "text": text})
    if text is not None and not wait:
        if not background_dir:
            raise Refused("background continuation needs an observer directory")
        # The observer owns the subscription until turn/completed. Disconnecting the
        # last subscriber with unload_delay=0 would otherwise interrupt the turn.
        launcher = r'''
import json,pathlib,subprocess,sys,time
packet=json.load(sys.stdin)
directory=pathlib.Path(packet['directory']); directory.mkdir(parents=True,mode=0o700)
receipt=directory/'started.json'; output=directory/'completed.json'; log=directory/'stderr.log'
request=packet['request'];request.update(wait=True,receipt=str(receipt))
input_path=directory/'request.json';input_path.write_text(json.dumps(request));input_path.chmod(0o600)
with input_path.open() as inp, output.open('x') as out, log.open('x') as err:
 child=subprocess.Popen([sys.executable,'-c',packet['program']],stdin=inp,stdout=out,stderr=err,start_new_session=True)
deadline=time.monotonic()+30
while not receipt.exists():
 if child.poll() is not None: raise RuntimeError('Codex observer exited before start: '+log.read_text()[-1500:])
 if time.monotonic()>deadline: raise RuntimeError('Codex observer startup unconfirmed; inspect '+str(directory))
 time.sleep(0.05)
result=json.loads(receipt.read_text());result.update(observerPid=child.pid,observerDirectory=str(directory),completionFile=str(output))
print(json.dumps(result))
'''
        packet = json.dumps({"directory": background_dir, "request": json.loads(data), "program": program})
        if host:
            return json.loads(move.ssh(host, login_command(["python3", "-c", launcher]), input=packet))
        done = subprocess.run([sys.executable, "-c", launcher], input=packet, capture_output=True, text=True,
                              timeout=60, env=move.clean_env())
        if done.returncode:
            raise Refused("Codex observer: " + done.stderr[-1500:])
        return json.loads(done.stdout)
    if host:
        raw = move.ssh(host, login_command(["python3", "-c", program]), input=data, timeout=660 if wait else 120)
    else:
        done = subprocess.run([sys.executable, "-c", program], input=data, capture_output=True, text=True,
                              timeout=660 if wait else 120, env=move.clean_env())
        if done.returncode:
            raise Refused("Codex app-server: " + done.stderr[-1500:])
        raw = done.stdout
    return json.loads(raw)


def start_thread(record, prompt=None, wait=False):
    away = record["state"] == "away"
    if record["state"] not in {"away", "home"}:
        raise Refused("finish the transfer before starting the thread")
    host = record["host"] if away else None
    facts(host)
    # Refuse joining an existing thread: a resume override must not change a live client's settings.
    guard = RemoteStore(host, record["remote_codex_home"], record["id"]) if away else Store(CODEX_HOME, record["id"])
    with guard as store:
        rows = records(snapshot_bytes(store.snapshot()))
        params = settings(rows)
        cwd = next((row["payload"]["cwd"] for row in reversed(rows)
                    if row.get("type") == "turn_context" and row["payload"].get("cwd")), rows[0]["payload"]["cwd"])
    if params["approvalPolicy"] != "never":
        raise Refused("unattended continuation needs approval_policy=never; attach this thread with Codex instead")
    preflight_runtime({**record, "resume": params}, host)
    params.update(threadId=record["id"], cwd=cwd, excludeTurns=True)
    text = prompt if prompt is not None else (
        "This session has moved to {}. Continue the user's latest unfinished task using the existing conversation. "
        "If it is already complete or needs user input, state that briefly and wait.".format(host or "its home machine"))
    observer = (record["remote_home"] if away else str(Path.home())) + "/.devdroid/move-session/" + record["id"]
    observer += "/start-" + uuid.uuid4().hex
    result = app_request(host, "thread/resume", params, wait=wait, text=text, background_dir=observer)
    result["attach"] = "codex --remote unix:// resume " + record["id"]
    result["host"] = host or "home"
    return result


def move_back(query, start=True, prompt=None):
    initial = load(query)
    sid = initial["id"]
    with ledger_lock(sid):
        record = load(sid)
        if record["state"] != "away":
            raise Refused("thread is not away")
        facts()
        facts(record["host"])
        preflight_runtime(record, None)
        old_trip = Path(record["trip"])
        baseline = (old_trip / "local-before.jsonl").read_bytes()
        sent = records((old_trip / "sent.jsonl").read_bytes())
        trip = trip_dir(sid, "back")
        with Store(CODEX_HOME, sid) as local, RemoteStore(record["host"], record["remote_codex_home"], sid) as remote:
            recovered_intent = {}
            if record.get("returning") and record.get("pending_append_backup"):
                recovered_intent = local.recover(record["pending_append_backup"])
            here, there = local.snapshot(), remote.snapshot()
            before, remote_bytes = snapshot_bytes(here), snapshot_bytes(there)
            if not there["path"] or there["path"] != record["remote_transcript"]:
                raise Refused("remote rollout disappeared or moved; nothing appended")
            remote_tail = move.extension(sent, records(remote_bytes))
            incoming = []
            mapping = list(record["mapping"])
            for asset in asset_paths(remote_tail):
                if any(asset == destination and Path(source).is_file() for source, destination in mapping):
                    continue
                destination = str(move.LEDGER / sid / "assets" /
                    ("from-host-" + digest(asset.encode())[:16] + "-" + Path(asset).name))
                mapping = [(source, target) for source, target in mapping if target != asset]
                mapping.append((destination, asset))
                incoming.append({"local": destination, "remote": asset})
            tail = encode(remap(remote_tail, [(dst, src) for src, dst in mapping]))
            # A retry after a completed append can finish the ledger without duplicating turns.
            recovered = record.get("returning") and digest(before) == recovered_intent.get("intended_sha256") \
                and (baseline + tail).startswith(before)
            if before != baseline and not recovered:
                raise Refused("local rollout continued or changed while away; both copies are kept; fork one side")
            (trip / "local-before.jsonl").write_bytes(before)
            (trip / "remote-before.jsonl").write_bytes(remote_bytes)
            record["returning"] = True
            record["mapping"] = mapping
            record["assets"].extend(incoming)
            move.save_record(record)
            validate_return_folders(record)
            changes = []
            for number, pair in enumerate(record["folders"]):
                changes.append(sync_folder(pair, record["host"], trip, str(trip / "replaced" / str(number)), False))
            # Also fetch assets from a previous interrupted return before completing its append.
            for asset in record["assets"]:
                if "/assets/from-host-" in asset["local"]:
                    move.rsync("--mkpath", "--backup", "--backup-dir=" + str(trip / "replaced/assets"),
                               "{}:{}".format(record["host"], asset["remote"]), asset["local"])
            if snapshot_bytes(remote.snapshot()) != remote_bytes:
                raise Refused("remote rollout changed; nothing appended")
            result = local.prepare(path=record["local_transcript"], expected=digest(before),
                tail=base64.b64encode((baseline + tail)[len(before):] if recovered else tail).decode(),
                backup=str(trip / "append-before.jsonl"))
            # Keep the previous completed journal authoritative until the next
            # journal exists. A workspace failure must not discard retry evidence.
            record["pending_append_backup"] = result["backup"]
            move.save_record(record)
            local.recover(result["backup"])
            record.update(state="home", returned_at=move.stamp(), returned_lines=len(remote_tail),
                          back_trip=str(trip), append=result, folder_changes=changes, returning=False)
            record["trips"].append(trip.name)
            move.save_record(record)
        if start:
            record["started"] = start_thread(record, prompt=prompt)
            move.save_record(record)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="verb", required=True)
    sub.add_parser("status")
    sub.add_parser("plan").add_argument("session")
    out = sub.add_parser("out")
    out.add_argument("session")
    out.add_argument("--host", required=True)
    out.add_argument("--workspace")
    out.add_argument("--to-dir")
    out.add_argument("--cwd")
    out.add_argument("--carry", action="append", default=[])
    out.add_argument("--no-start", action="store_true")
    out.add_argument("--prompt-file")
    for verb in ("back", "start", "check"):
        item = sub.add_parser(verb)
        item.add_argument("session")
        item.add_argument("--prompt-file")
        if verb == "back":
            item.add_argument("--no-start", action="store_true")
    args = parser.parse_args(argv)
    prompt = Path(args.prompt_file).read_text() if getattr(args, "prompt_file", None) else None
    if args.verb == "status":
        result = [json.loads(path.read_text()) for path in move.LEDGER.glob("*/record.json")]
        result = [row for row in result if row.get("provider") == "codex"]
    elif args.verb == "plan":
        result = plan(args.session)
    elif args.verb == "out":
        result = move_out(args.session, args.host, args.workspace, args.to_dir, args.cwd, args.carry,
                          not args.no_start, prompt)
    elif args.verb == "back":
        result = move_back(args.session, not args.no_start, prompt)
    else:
        record = load(args.session)
        with ledger_lock(record["id"]):
            record = load(record["id"])
            result = start_thread(record, prompt, wait=args.verb == "check")
            record["started" if args.verb == "start" else "checked"] = result
            move.save_record(record)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result


if __name__ == "__main__":
    try:
        main()
    except (Refused, OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
        print("REFUSED: {}".format(error), file=sys.stderr)
        sys.exit(1)
