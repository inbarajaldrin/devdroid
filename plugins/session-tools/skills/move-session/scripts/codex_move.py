#!/usr/bin/env python3
"""Move a saved Codex rollout over SSH, keeping its thread ID and append-only history.

Integration: dispatch `move_session.py --codex <args>` to main(args), or invoke this
script directly. Verbs: plan ID; out ID --host HOST [--workspace DIR --to-dir DIR |
--cwd DIR] [--carry LOCAL[:REMOTE]] [--no-start]; start ID [--prompt-file FILE];
check ID [--prompt-file FILE]; back ID [--branch there|here | --keep-both];
routes ID; worktrees ID [--bring]; status. out/back accept --stop,
--after-exit, --subagents wait|pause|stop, --leaving and --accept-down.
back also accepts --after-idle. --no-window suppresses the cmux/terminal view.

The native app-server resumes by ID and rebuilds its own indexes from the rollout.
No auth, config, history.jsonl, SQLite database, or shell environment is imported.
Structured cwd/root paths travel; conversation text and encrypted content stay
byte-for-byte values. Referenced local image assets and native spawned child
threads travel separately. Native history references are flattened in transmitted
copies. Dynamic client tools and attached threads still require their owning runtime.

Both native writer locks are held throughout a transfer. An open thread, including
an idle daemon thread, is refused. Headless starts run a continuation turn in the managed
daemon, with thread_unload_delay_secs=0 so an unattended thread unloads after its
turn. Home windows run a dedicated Codex TUI with --no-daemon. Exit attached
clients before back; this script never stops a shared daemon.
All rollout writes are exclusive creation or checked append, with backups first.
Native branch selection creates an immutable revision and retains its old file.
Chat routes, notices, home notes and cmux views use the shared Claude helpers.
Requires Codex 0.172.0+ and an OpenAI login on both machines. Unattended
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
import time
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


def cwd_of(rows):
    return next((row["payload"]["cwd"] for row in reversed(rows)
                 if row.get("type") == "turn_context" and row["payload"].get("cwd")), rows[0]["payload"]["cwd"])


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
        for database in self.home.glob("state_*.sqlite"):
            db = sqlite3.connect("file:{}?mode=ro".format(database), uri=True)
            try:
                columns = {row[1] for row in db.execute("pragma table_info(threads)")}
                if {"id", "rollout_path"} <= columns:
                    row = db.execute("select rollout_path from threads where id=?", (self.sid,)).fetchone()
                    if row and Path(row[0]).is_file():
                        return Path(row[0])
            finally:
                db.close()
        matches = []
        for directory in ("sessions", "archived_sessions"):
            matches.extend((self.home / directory).rglob("*-" + self.sid + ".jsonl"))
        if len(matches) > 1:
            raise Refused("multiple rollouts for {}: {}".format(self.sid, matches))
        return matches[0] if matches else None

    def export(self, snapshot=None):
        """Flatten immutable history references in a transmitted copy, leaving originals intact."""
        snap = self.snapshot() if snapshot is None else snapshot
        if not snap["path"]:
            return snap
        references = []
        visiting = set()
        def read(path, cutoff=None):
            key = (str(path), cutoff)
            if key in visiting:
                raise Refused("cyclic Codex history reference")
            visiting.add(key)
            data = base64.b64decode(snap["data"]) if str(path) == snap["path"] else path.read_bytes()
            if data and not data.endswith(b"\n"):
                if cutoff is None:
                    raise Refused("incomplete inherited rollout")
                data = data[:data.rfind(b"\n") + 1]
            rows = [json.loads(line) for line in data.splitlines()]
            if cutoff is not None and max((row.get("ordinal", -1) for row in rows), default=-1) < cutoff - 1:
                raise Refused("inherited rollout has not reached its declared cutoff")
            meta = rows[0]["payload"]
            base = meta.get("history_base")
            inherited = []
            if base:
                reference = base.get("rollout_id") or base["thread_id"]
                paths = [path for directory in ("sessions", "archived_sessions")
                         for path in (self.home / directory).rglob("*" + reference + ".jsonl")]
                if len(paths) != 1:
                    raise Refused("missing or ambiguous inherited rollout " + reference)
                references.append({"path": str(paths[0]), "end_ordinal_exclusive": base["end_ordinal_exclusive"]})
                inherited = read(paths[0], base["end_ordinal_exclusive"])
            combined = inherited + rows
            if cutoff is not None:
                combined = [row for row in combined if row.get("ordinal", 0) < cutoff]
            visiting.remove(key)
            return combined
        raw = base64.b64decode(snap["data"])
        if not raw:
            raise Refused("empty rollout; wait for native session metadata before moving")
        header = json.loads(raw.splitlines()[0])
        if not header["payload"].get("history_base"):
            return dict(snap, portable_data=snap["data"], references=[])
        rows = read(Path(snap["path"]))
        header["payload"].pop("history_base", None)
        header["payload"].pop("forked_from_ordinal_exclusive", None)
        rows = [header] + [row for row in rows if row.get("type") != "session_meta"]
        for ordinal, row in enumerate(rows):
            row["ordinal"] = ordinal
        portable = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode()
        return dict(snap, portable_data=base64.b64encode(portable).decode(), references=references)

    def analysis(self):
        """Only complete records for service analysis while a native turn writes.

        Transfer export stays strict. A tool call is persisted before execution,
        so ignoring a partially written output cannot hide its service claim.
        """
        snap = self.snapshot()
        data = base64.b64decode(snap["data"])
        if data and not data.endswith(b"\n"):
            data = data[:data.rfind(b"\n") + 1]
            snap["data"] = base64.b64encode(data).decode()
        return self.export(snapshot=snap)

    def family(self):
        edges = {}
        for database in self.home.glob("state_*.sqlite"):
            db = sqlite3.connect("file:{}?mode=ro".format(database), uri=True)
            try:
                tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
                if "thread_spawn_edges" in tables:
                    columns = {row[1] for row in db.execute("pragma table_info(thread_spawn_edges)")}
                    status_column = "status" if "status" in columns else "'open'"
                    pending = [self.sid]
                    while pending:
                        parent = pending.pop()
                        for child, status in db.execute("select child_thread_id,{} from thread_spawn_edges where parent_thread_id=?".format(status_column), (parent,)):
                            if child not in edges and child != self.sid:
                                edges[child] = {"id": child, "parent": parent, "status": status}
                                pending.append(child)
            finally:
                db.close()
        return list(edges.values())

    def info(self):
        for database in self.home.glob("state_*.sqlite"):
            db = sqlite3.connect("file:{}?mode=ro".format(database), uri=True)
            try:
                columns = {row[1] for row in db.execute("pragma table_info(threads)")}
                names = [name for name in ("id", "name", "title", "cwd", "model", "reasoning_effort") if name in columns]
                if "id" in names:
                    row = db.execute("select {} from threads where id=?".format(",".join(names)), (self.sid,)).fetchone()
                    if row:
                        return dict(zip(names, row))
            finally:
                db.close()
        return {}

    def snapshot(self):
        self.runtime_state()
        path = self.path()
        data = path.read_bytes() if path else b""
        if data:
            try:
                header = json.loads(data.splitlines()[0])
            except ValueError as error:
                raise Refused("invalid rollout header; nothing changed") from error
            if header.get("type") != "session_meta" or header.get("payload", {}).get("id") != self.sid:
                raise Refused("rollout metadata does not match this thread UUID; nothing changed")
        return {"path": str(path) if path else None,
                "data": base64.b64encode(data).decode()}

    def runtime_state(self):
        for database in self.home.glob("state_*.sqlite"):
            db = sqlite3.connect("file:{}?mode=ro".format(database), uri=True)
            try:
                tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
                for table, column in (("thread_dynamic_tools", "thread_id"), ("thread_attachments", "thread_id")):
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
        if not (path.name.endswith("-" + self.sid + ".jsonl") or ("-" + self.sid + "_") in path.name):
            raise Refused("destination filename has a different thread ID")
        if path.is_symlink():
            raise Refused("rollout path is a symlink")
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise Refused("rollout must be a regular file with one link")
        existing = self.path()
        if existing and existing != path:
            raise Refused("thread already has a rollout at {}".format(existing))
        return path

    def write_tail(self, path, tail):
        if tail:
            import stat
            path.parent.mkdir(parents=True, exist_ok=True)
            mode = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW
            if self._write_absent:
                mode |= os.O_CREAT | os.O_EXCL
            fd = os.open(path, mode, 0o600)
            with os.fdopen(fd, "r+b") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise Refused("rollout must be a regular file with one link")
                current = stream.read()
                if current != self._write_before:
                    raise Refused("rollout changed at append commit; nothing appended")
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
        self.recover(backup)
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
        if intended:
            try:
                header = json.loads(intended.splitlines()[0])
            except ValueError as error:
                raise Refused("append intent has an invalid rollout header") from error
            if header.get("type") != "session_meta" or header.get("payload", {}).get("id") != self.sid:
                raise Refused("append intent metadata does not match this thread UUID")
        absent = not path.exists()
        current = path.read_bytes() if path.exists() else b""
        if not intended.startswith(current) or len(current) < len(base):
            raise Refused("rollout differs from the interrupted append's intent; nothing appended")
        tail = intended[len(current):]
        if tail and current != base:
            kept = Path(str(backup) + ".recovery-" + uuid.uuid4().hex)
            with kept.open("xb") as stream:
                stream.write(current)
        self._write_before, self._write_absent = current, absent
        self.write_tail(path, tail)
        return {"recovered_bytes": len(tail), "intended_sha256": hashlib.sha256(intended).hexdigest()}

    def stage_prefix(self, path, data, expected, backup):
        """Create an exclusive physical revision for native resume(path), never replace a rollout."""
        self.runtime_state()
        path, backup = Path(path), Path(backup)
        intent = Path(str(backup) + ".selection.json")
        selected = base64.b64decode(data, validate=True)
        if intent.exists():
            journal = json.loads(intent.read_text())
            if journal["path"] != str(path) or journal["data"] != data or journal["expected"] != expected:
                raise Refused("prefix selection differs from its saved intent")
            original = Path(journal["original_path"])
            before = backup.read_bytes()
            if original.read_bytes() != before:
                raise Refused("original rollout continued while preparing its prefix; all copies retained")
        else:
            snapshot = self.snapshot()
            original = Path(snapshot["path"])
            before = base64.b64decode(snapshot["data"])
            if path.exists():
                raise Refused("prefix revision already exists without its intent")
        if hashlib.sha256(before).hexdigest() != expected or not selected or not selected.endswith(b"\n") or not before.startswith(selected):
            raise Refused("selected history is not the verified original prefix")
        header = json.loads(selected.splitlines()[0])
        if header.get("type") != "session_meta" or header.get("payload", {}).get("id") != self.sid:
            raise Refused("prefix metadata has a different thread UUID")
        if not original.resolve().is_relative_to((self.home / "sessions").resolve()) or path.parent.resolve() != original.parent.resolve():
            raise Refused("prefix revision must be beside its original active rollout")
        revision = str(uuid.UUID(path.stem.rsplit("_", 1)[-1]))
        name = original.name.split("-" + self.sid, 1)[0] + "-" + self.sid + "_" + revision + ".jsonl"
        if path.name != name or path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise Refused("invalid physical prefix revision")
        if not intent.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.parent.chmod(0o700)
            with backup.open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(before); stream.flush(); os.fsync(stream.fileno())
            with intent.open("x") as stream:
                json.dump({"path": str(path), "original_path": str(original), "expected": expected, "data": data}, stream)
                stream.flush(); os.fsync(stream.fileno())
        absent = not path.exists()
        current = path.read_bytes() if not absent else b""
        if not selected.startswith(current) and not current.startswith(selected):
            raise Refused("staged prefix differs from its intent; nothing appended")
        self._write_before, self._write_absent = current, absent
        self.write_tail(path, selected[len(current):])
        return {"path": str(path), "backup": str(backup)}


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

    def export(self, snapshot=None):
        return self.call("export", **({"snapshot": snapshot} if snapshot is not None else {}))

    def family(self):
        return self.call("family")

    def info(self):
        return self.call("info")

    def append(self, **args):
        return self.call("append", **args)

    def recover(self, **args):
        return self.call("recover", **args)

    def stage_prefix(self, **args):
        return self.call("stage_prefix", **args)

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
    try:
        sid = str(uuid.UUID(query))
    except ValueError:
        sid = None
    if sid:
        path = Store(CODEX_HOME, sid).path()
        if path:
            if "archived_sessions" in path.parts:
                raise Refused("unarchive this thread in Codex before moving it")
            return sid, path
    matches = {}
    for directory in ("sessions", "archived_sessions"):
        for path in (CODEX_HOME / directory).rglob("*.jsonl"):
            if query not in path.name:
                continue
            try:
                with path.open() as stream:
                    sid = json.loads(stream.readline())["payload"]["id"]
            except (OSError, ValueError, KeyError):
                continue
            if sid.startswith(query):
                matches[sid] = path
    if len(matches) != 1:
        raise Refused("expected one Codex rollout for {!r}, found {}; use its UUID".format(query, len(matches)))
    sid, path = next(iter(matches.items()))
    path = Store(CODEX_HOME, sid).path() or path
    if "archived_sessions" in path.parts:
        raise Refused("unarchive this thread in Codex before moving it")
    return str(uuid.UUID(sid)), path


def settings(rows, child=False):
    meta = rows[0]["payload"]
    turn = next((row["payload"] for row in reversed(rows) if row.get("type") == "turn_context"), {})
    source = meta.get("source")
    if meta.get("dynamic_tools") or (not child and (meta.get("parent_thread_id") or meta.get("attached_to_thread_id") or (
            isinstance(source, dict) and "subagent" in source))):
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
    for database in CODEX_HOME.glob("state_*.sqlite"):
        with contextlib.closing(sqlite3.connect("file:{}?mode=ro".format(database), uri=True)) as db:
            if db.execute("select 1 from sqlite_master where name='thread_spawn_edges'").fetchone():
                parent = db.execute("select parent_thread_id from thread_spawn_edges where child_thread_id=?", (sid,)).fetchone()
                if parent:
                    raise Refused("subagent runtime belongs to parent {}; move that parent".format(parent[0]))


def readonly_store(sid, host=None, operation="family"):
    if not host:
        return getattr(Store(CODEX_HOME, sid), operation)()
    program = "import base64,fcntl,hashlib,json,os,sqlite3,sys,uuid\nfrom pathlib import Path\nRefused=RuntimeError\n"
    program += inspect.getsource(Store)
    program += "\nhome=Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex'))).expanduser()\n"
    program += "print(json.dumps(getattr(Store(home,sys.argv[1]),sys.argv[2])()))\n"
    return json.loads(move.ssh(host, login_command(["python3", "-c", program, sid, operation])))


def native_tools(rows):
    """Adapt native tool records to the shared work/service analyzer's tool schema."""
    normalized = []
    current_cwd = rows[0].get("payload", {}).get("cwd", "") if rows else ""
    for row in rows:
        payload = row.get("payload") or {}
        if row.get("type") == "turn_context" and payload.get("cwd"):
            current_cwd = payload["cwd"]
        if row.get("type") != "response_item":
            continue
        name = payload.get("name", "").split(".")[-1]
        raw = payload.get("arguments") or payload.get("input") or ""
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            args = {}
        uses = []
        if name in {"exec_command", "shell_command", "shell", "Bash"}:
            command = (args or {}).get("cmd") or (args or {}).get("command") or ""
            if isinstance(command, list):
                command = shlex.join(command)
            directory = (args or {}).get("workdir") or (args or {}).get("cwd") or current_cwd
            if directory and command:
                command = "cd {} && {}".format(shlex.quote(directory), command)
            uses.append(("Bash", {"command": command, "cwd": (args or {}).get("workdir")}))
        elif name == "apply_patch":
            patch = raw if isinstance(raw, str) else (args or {}).get("patch", "")
            uses.extend(("Write", {"file_path": os.path.normpath(match if match.startswith("/") else str(Path(current_cwd) / match))})
                        for match in re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", patch, re.M))
        elif name in {"exec", "js"} and isinstance(raw, str):
            literal = r'(\"(?:[^\"\\]|\\.)*\"|\'(?:[^\'\\]|\\.)*\')'
            for match in re.finditer(r'\b(?:cmd|command)\s*:\s*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')', raw):
                try:
                    import ast
                    uses.append(("Bash", {"command": ast.literal_eval(match.group(1))}))
                except (ValueError, SyntaxError):
                    pass
            for match in re.finditer(r'\bapply_patch\s*\(\s*' + literal, raw):
                try:
                    import ast
                    patch = ast.literal_eval(match.group(1))
                    uses.extend(("Write", {"file_path": os.path.normpath(
                        path if path.startswith("/") else str(Path(current_cwd) / path))})
                        for path in re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", patch, re.M))
                except (ValueError, SyntaxError):
                    pass
        elif isinstance(args, dict):
            uses.append((payload.get("name", name), args))
        for tool, arguments in uses:
            normalized.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": tool, "input": arguments}]}})
    return normalized


def service_tools(sid, host=None):
    tools = []
    for thread_id in [sid] + [child["id"] for child in readonly_store(sid, host)]:
        snap = readonly_store(thread_id, host, "analysis")
        tools += native_tools(records(base64.b64decode(snap.get("portable_data", snap["data"]))))
    return tools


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
    exported = Store(CODEX_HOME, sid).export()
    rows = records(base64.b64decode(exported.get("portable_data", exported["data"])))
    check_runtime(sid)
    meta = rows[0]["payload"]
    if meta.get("id") != sid:
        raise Refused("session_meta and filename disagree about the thread ID")
    info = Store(CODEX_HOME, sid).info()
    title = info.get("name") or info.get("title") or "Codex " + sid[:8]
    children = Store(CODEX_HOME, sid).family()
    tools = native_tools(rows)
    worktrees = []
    for child in children:
        snap = Store(CODEX_HOME, child["id"]).export()
        if snap.get("path"):
            child_rows = records(base64.b64decode(snap.get("portable_data", snap["data"])))
            tools += native_tools(child_rows)
            child_cwd = cwd_of(child_rows)
            top = move.git_root(child_cwd) if Path(child_cwd).is_dir() else None
            if top and (Path(top) / ".git").is_file():
                worktrees.append((None, child["id"], top))
    previous = move.load_record(sid) or {}
    child_ids = {child["id"] for child in children}
    for item in previous.get("worktrees", []):
        entry = (None, item["id"], item["local"])
        if item["id"] in child_ids and (Path(item["local"]) / ".git").is_file() and entry not in worktrees:
            worktrees.append(entry)
    cwd = next((row["payload"]["cwd"] for row in reversed(rows)
                if row.get("type") == "turn_context" and row["payload"].get("cwd")), meta["cwd"])
    analyzed = move.plan(sid, context={"path": str(path), "id": sid, "cwd": cwd, "records": tools,
        "title": title, "name": info.get("name"), "subagents": len(children), "worktrees": worktrees})
    return {**analyzed, "id": sid, "kind": "codex", "provider": "codex", "title": title, "name": info.get("name"),
            "local_transcript": str(path),
            "local_cwd": next((row["payload"]["cwd"] for row in reversed(rows)
                               if row.get("type") == "turn_context" and row["payload"].get("cwd")), meta["cwd"]),
            "lines": len(rows), "source_sha256": digest(data), "resume": settings(rows), "assets": asset_paths(rows),
            "owner": {"user": meta.get("creator_user_id"), "account": meta.get("creator_account_id")}
                if meta.get("account_scoped") else None,
            "history_references": exported.get("references", []), "children": children,
            "not_carried": ["auth/config", "shell snapshots", "global databases/history"]}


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
    source_worktree = (Path(local) / ".git").is_file() or (not outbound and move.at(host, ["test", "-f", remote + "/.git"])[0] == 0)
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
        move.at(host, ["git", "clone", "--no-checkout", "--quiet", "--origin", move.text_host(), remote_bundle, remote], check=True)
        branch = move.git(local, None, "rev-parse", "--abbrev-ref", "HEAD")[1].strip()
        checkout = ["--detach", move.git(local, None, "rev-parse", "HEAD")[1].strip()] if branch == "HEAD" else [branch]
        move.git(remote, host, "checkout", "--quiet", *checkout)
        remote_repo = True
    if local_repo != remote_repo:
        raise Refused("both workspace sides must be repositories, or both ordinary folders")
    if local_repo:
        src, dst = ((None, local), (host, remote)) if outbound else ((host, remote), (None, local))
        result = move.git_sync(src, dst, move.text_host() if outbound else host, trip, "--backup-dir=" + backup,
                              transport="bundle", extra_excludes=(".git", "/.codex/worktrees/", *pair.get("exclude_local" if outbound else "exclude_remote", [])))
        if source_worktree:
            if move.git(src[1], src[0], "rev-parse", "HEAD")[1].strip() != move.git(dst[1], dst[0], "rev-parse", "HEAD")[1].strip() or \
                    result.get("uncommitted", "applied") != "applied":
                raise Refused("standalone worktree commits/edits need merging before move: " + json.dumps(result))
        return result
    source, destination = (local + "/", "{}:{}/".format(host, remote)) if outbound else (
        "{}:{}/".format(host, remote), local + "/")
    return move.rsync("--mkpath", "--backup", "--backup-dir=" + backup, *move.excludes(),
                      "--exclude=.git", "--exclude=/.codex/worktrees/",
                      *["--exclude=" + pattern for pattern in pair.get("exclude_local" if outbound else "exclude_remote", [])], source, destination)


def plan_worktrees(info, pairs, mapping):
    agents = [(None, row["agent"], row["worktree"]) for row in info.get("subagent_worktrees", [])]
    top = move.git_root(info["local_cwd"]) if Path(info["local_cwd"]).is_dir() else None
    if top and (Path(top) / ".git").is_file():
        agents.append((None, info["id"], top))
    planned = []
    roots = [(pair["local"], pair["remote"]) for pair in pairs]
    for _, agent, path in agents:
        if any(pair["local"] == path for pair in pairs):
            planned.append({"id": agent, "local": path, "remote": move.map_path(path, roots), "mode": "workspace checkout"})
            continue
        common = move.git(path, None, "rev-parse", "--path-format=absolute", "--git-common-dir")[1].strip()
        repo = str(Path(common).parent)
        target_repo = move.map_path(repo, roots)
        if not target_repo:
            raise Refused("subagent worktree needs its repository carried with --workspace/--carry: " + repo)
        target = move.map_path(path, roots) or target_repo + "/.codex/worktrees/" + agent
        mapping.append((path, target))
        planned.append({"id": agent, "local": path, "remote": target, "repo_local": repo,
                        "repo_remote": target_repo, "mode": "linked"})
        for pair in pairs:
            for side in ("local", "remote"):
                value = path if side == "local" else target
                if move.inside(value, pair[side]) and value != pair[side]:
                    pair.setdefault("exclude_" + side, []).append("/" + value[len(pair[side]):].strip("/") + "/")
    return planned


def carry_worktrees(record, trip, outbound=True):
    linked = [item for item in record.get("worktrees", []) if item["mode"] == "linked"]
    if not linked:
        return {item["id"]: item["mode"] for item in record.get("worktrees", [])}
    pairs = [(pair["local"], pair["remote"]) for pair in record["folders"]]
    pairs += [(item["local"], item["remote"]) for item in linked]
    if not outbound:
        pairs = [(right, left) for left, right in pairs]
    src, dst = (None, record["host"]) if outbound else (record["host"], None)
    agents = [(None, item["id"], item["local"] if outbound else item["remote"]) for item in linked]
    backup = record["remote_trip"] + "/replaced/worktrees" if outbound else str(trip / "replaced/worktrees")
    report, _ = move.carry_worktrees(None, pairs, src, dst, move.text_host() if outbound else record["host"], trip,
        "--backup-dir=" + backup, agents=agents, transport="bundle", extra_excludes=(".git", "/.codex/worktrees/"))
    if any(isinstance(result, str) and result.startswith(("stays", "not made")) for result in report.values()):
        raise Refused("worktree could not travel: " + json.dumps(report))
    for item in linked:
        source = item["local"] if outbound else item["remote"]
        target = item["remote"] if outbound else item["local"]
        if move.git(source, src, "rev-parse", "HEAD")[1].strip() != move.git(target, dst, "rev-parse", "HEAD")[1].strip():
            raise Refused("worktree commits need merging before this thread can move: " + json.dumps(report))
        result = report.get(item["id"], {})
        if isinstance(result, dict) and result.get("uncommitted", "applied") != "applied":
            raise Refused("worktree edits were saved but could not be applied: " + json.dumps(report))
    return report


def discover_return_worktrees(record):
    """Include children/worktrees created after leaving, before any home append."""
    host = record["host"]
    known = {item["id"] for item in record.get("worktrees", [])}
    reverse = [(pair["remote"], pair["local"]) for pair in record["folders"]]
    for child in readonly_store(record["id"], host):
        if child["id"] in known:
            continue
        snap = readonly_store(child["id"], host, "export")
        rows = records(base64.b64decode(snap.get("portable_data", snap["data"])))
        cwd = cwd_of(rows)
        code, top, _ = move.git(cwd, host, "rev-parse", "--show-toplevel", check=False)
        top = top.strip()
        if code or move.at(host, ["test", "-f", top + "/.git"])[0]:
            continue
        common = move.git(top, host, "rev-parse", "--path-format=absolute", "--git-common-dir")[1].strip()
        repo = str(Path(common).parent)
        local_repo = move.map_path(repo, reverse)
        if not local_repo:
            raise Refused("host child worktree needs its repository carried before back: " + repo)
        local = move.map_path(top, reverse) or local_repo + "/.codex/worktrees/" + child["id"]
        record["mapping"].append((local, top))
        record.setdefault("worktrees", []).append({"id": child["id"], "local": local, "remote": top,
            "repo_local": local_repo, "repo_remote": repo, "mode": "linked"})
        for pair in record["folders"]:
            for side, value in (("local", local), ("remote", top)):
                if move.inside(value, pair[side]) and value != pair[side]:
                    pair.setdefault("exclude_" + side, []).append("/" + value[len(pair[side]):].strip("/") + "/")


def worktrees(query, bring=False):
    record = load(query)
    result = {"id": record["id"], "state": record["state"], "worktrees": record.get("worktrees", [])}
    if bring:
        if record["state"] != "home":
            raise Refused("worktrees --bring is for a session that is home")
        with ledger_lock(record["id"]):
            trip = trip_dir(record["id"], "worktrees")
            validate_return_folders(record)
            result["brought"] = carry_worktrees(record, trip, False)
            result["backups"] = str(trip)
    return result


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
    warnings = []
    if info["resume"].get("modelProvider", "openai") != "openai":
        raise Refused("provider-specific configuration is not portable through this adapter; nothing moved")
    if info.get("owner"):
        account = app_request(host, "account/read", {"refreshToken": False})
        actual = {"user": account.get("userId"),
                  "account": (account.get("workspaceRouting") or {}).get("chatgptAccountId")}
        if actual != info["owner"]:
            warnings.append("Destination uses a different ChatGPT account; its model access and usage limits apply.")
    model = info["resume"].get("model")
    if model and info["resume"].get("modelProvider", "openai") == "openai":
        models = app_request(host, "model/list", {"includeHidden": True})
        available = {entry.get("model") for entry in models.get("data", [])}
        if model not in available:
            raise Refused("destination does not advertise this thread's model {}; nothing moved".format(model))
    return warnings


def running(sid, host=None):
    thread = app_request(host, "thread/read", {"threadId": sid, "includeTurns": False})["thread"]
    status = (thread.get("status") or {}).get("type")
    if status == "notLoaded":
        try:
            if host:
                home = facts(host)["codex_home"]
                with RemoteStore(host, home, sid):
                    return None
            with Store(CODEX_HOME, sid):
                return None
        except Refused:
            status = "unknown"
    return {"status": "busy" if status == "active" else status, "kind": "bg"}


def active_children(sid, host=None):
    found = []
    for child in readonly_store(sid, host):
        state = running(child["id"], host)
        if state and state["status"] not in {"idle"}:
            found.append({"agent": child["id"], "name": child["id"][:8], "description": state["status"]})
    return found


def control_parent(sid, prompt, host=None):
    state = running(sid, host)
    if state and state["status"] == "busy":
        raise Refused("parent started working again; wait for that turn to finish before move control")
    snap = readonly_store(sid, host, "export")
    rows = records(base64.b64decode(snap.get("portable_data", snap["data"])))
    params = settings(rows)
    params.update(threadId=sid, cwd=rows[0]["payload"]["cwd"], excludeTurns=True)
    home = facts(host)["home"] if host else str(Path.home())
    return app_request(host, "thread/resume", params, text=prompt,
        background_dir=home + "/.devdroid/move-session/" + sid + "/control-" + uuid.uuid4().hex)


def pause_children(sid, found, host=None, destination=None):
    ids = ", ".join(agent["agent"] for agent in found)
    return control_parent(sid, "move-session: the user chose a safe pause before moving to {}. "
        "Use your native agent messaging tool to ask these ORIGINAL children to stop at the next safe point, "
        "finish or undo the current step, and report where they stopped: {}. Wait for their replies, then use "
        "close_agent on those same IDs. Do not spawn replacements or start other work. End this turn when they are closed."
        .format(destination or "the other machine", ids), host)


def wait_left(sid, limit, host=None):
    return move.wait_left(sid, limit, host, tell=move.notify, state_reader=running,
        viewer_reader=lambda session, machine: move.viewers(session, machine, kind="codex"),
        between=lambda state, session, machine: state.get("status") == "idle")


def prepare_leaving(sid, host=None, stop=False, wait=0, subagents="wait", destination=None):
    deadline = time.monotonic() + wait if wait else None
    def remaining(default):
        if deadline is None:
            return default
        left = deadline - time.monotonic()
        if left <= 0:
            raise Refused("move wait deadline expired; nothing sent")
        return left
    children = readonly_store(sid, host)
    state = running(sid, host)
    if state and not (stop or wait):
        raise Refused("Codex thread is open{}; exit it or pass --stop/--after-exit".format(" on " + host if host else ""))
    if state and state["status"] != "idle" and not wait:
        raise Refused("Codex is still working; --stop only leaves between turns")
    if state and wait and (state["status"] != "idle" or move.viewers(sid, host, kind="codex")):
        wait_left(sid, remaining(0), host)
    elif state and not wait and move.viewers(sid, host, kind="codex"):
        raise Refused("Codex has an attached client; exit it before moving")
    def children_state(session, machine):
        remaining(0)
        return active_children(session, machine)
    held = move.hold_for_subagents(sid, subagents, host=host, limit=wait, tell=move.notify,
        destination=destination, agents=children_state, pause_request=pause_children)
    controlled = bool(held.get("subagents_paused"))
    if children:
        loaded = [child["id"] for child in children if running(child["id"], host)]
        if loaded and not held.get("subagents_paused"):
            control_parent(sid, "move-session: the user is moving this parent and its children. Use the native "
                "close_agent tool on these ORIGINAL child IDs now: {}. {} Do not spawn replacements, edit files, "
                "or do other work; end this turn once they are closed.".format(
                    ", ".join(loaded), "The user explicitly chose to cut off their current work." if subagents == "stop"
                    else "They have finished their turns; preserve their saved history for resume_agent after the move."), host)
            controlled = True
        children_deadline = time.monotonic() + remaining(180)
        while any(running(child["id"], host) for child in children):
            if time.monotonic() >= children_deadline:
                raise Refused("native children did not close before the move; nothing sent")
            time.sleep(1)
    if wait or controlled:
        wait_left(sid, remaining(180), host)
    state = running(sid, host)
    if state:
        if state["status"] != "idle" or move.viewers(sid, host, kind="codex"):
            raise Refused("Codex is still working or attached; exit its clients before moving")
        unload_deadline = time.monotonic() + remaining(75)
        told = False
        while running(sid, host):
            if not told:
                move.notify(sid[:8] + " is between turns; waiting for Codex to release its native writer lock.")
                told = True
            if time.monotonic() >= unload_deadline:
                raise Refused("Codex kept this idle thread subscribed. Exit its native clients; there is no per-thread stop RPC.")
            time.sleep(1)
    return held


def reordinal(rows, after):
    start = max((row.get("ordinal", -1) for row in after), default=-1) + 1
    result = json.loads(json.dumps(rows))
    for ordinal, row in enumerate(result, start):
        if "ordinal" in row or any("ordinal" in previous for previous in after):
            row["ordinal"] = ordinal
    return result


def history_body(rows):
    return [{key: value for key, value in row.items() if key != "ordinal"} for row in rows
            if row.get("type") != "session_meta" and not (row.get("type") == "event_msg" and
                (row.get("payload") or {}).get("type") == "thread_settings_applied")]


def portable_path(path, source_home, destination_home, sid):
    relative = Path(path).relative_to(Path(source_home) / "sessions")
    name = relative.name.split("-" + sid, 1)[0] + "-" + sid + ".jsonl"
    return str(Path(destination_home) / "sessions" / relative.parent / name)


def continuation(base, proposed):
    """Compare actual history across native immutable revisions, retaining the receiver's bytes."""
    try:
        return move.extension(base, proposed)
    except Refused:
        def body(rows):
            found = []
            for index, row in enumerate(rows):
                if row.get("type") == "session_meta" or (row.get("type") == "event_msg" and
                        (row.get("payload") or {}).get("type") == "thread_settings_applied"):
                    continue
                found.append((index, {key: value for key, value in row.items() if key != "ordinal"}))
            return found
        old, new = body(base), body(proposed)
        move.extension([row for _, row in old], [row for _, row in new])
        index = new[len(old) - 1][0] + 1 if old else 1
        return reordinal(proposed[index:], base)


def family_out(local, host, remote, trip, remote_trip, mapping, previous, locks):
    manifests, operations = [], []
    for child in local.family():
        sid = child["id"]
        source = locks.enter_context(Store(CODEX_HOME, sid))
        target = locks.enter_context(RemoteStore(host, remote["codex_home"], sid))
        old = next((row for row in (previous or {}).get("family", []) if row["id"] == sid), None)
        if old and previous.get("state") == "sending":
            target.recover(backup=old["remote_backup"])
        snap = source.export()
        before = snapshot_bytes(snap)
        rows = records(base64.b64decode(snap.get("portable_data", snap["data"])))
        resume = settings(rows, child=True)
        preflight_runtime({"resume": resume}, host)
        sent = remap(rows, mapping)
        there = target.snapshot()
        old_remote = snapshot_bytes(there)
        comparable = records(base64.b64decode(target.export()["portable_data"])) if old_remote else []
        logical_tail = continuation(comparable, sent) if old_remote else sent
        portable_sent = comparable + logical_tail
        tail = reordinal(logical_tail, records(old_remote)) if old_remote else sent
        sent = records(old_remote) + tail if old_remote else tail
        for asset in asset_paths(rows):
            if not any(asset == source_path for source_path, _ in mapping):
                raise Refused("carry this child's referenced image before moving: " + asset)
        path = there["path"] or portable_path(snap["path"], CODEX_HOME, remote["codex_home"], sid)
        directory = trip / "family" / sid
        directory.mkdir(parents=True)
        (directory / "local-before.jsonl").write_bytes(before)
        (directory / "sent.jsonl").write_bytes(old_remote + encode(tail))
        (directory / "sent-portable.jsonl").write_bytes(encode(portable_sent))
        (directory / "remote-before.jsonl").write_bytes(old_remote)
        backup = remote_trip + "/family/" + sid + "/remote-before.jsonl"
        manifests.append({**child, "local_transcript": snap["path"], "remote_transcript": path,
            "trip": str(directory), "remote_backup": backup, "name": source.info().get("name")})
        operations.append((target, {"path": path, "expected": digest(old_remote),
            "tail": base64.b64encode(encode(tail)).decode(), "backup": backup}))
    if {row["id"] for row in local.family()} != {row["id"] for row in manifests}:
        raise Refused("the subagent tree changed during transfer preparation; nothing sent")
    return manifests, operations


def family_back(record, remote, trip, locks):
    manifests = {row["id"]: row for row in record.get("family", [])}
    for child in remote.family():
        manifests.setdefault(child["id"], child)
    operations, reports = [], []
    for sid, manifest in manifests.items():
        source = locks.enter_context(RemoteStore(record["host"], record["remote_codex_home"], sid))
        target = locks.enter_context(Store(CODEX_HOME, sid))
        recovered = {}
        if record.get("family_pending", {}).get(sid):
            recovered = target.recover(record["family_pending"][sid])
        there, here = source.snapshot(), target.snapshot()
        remote_bytes, before = snapshot_bytes(there), snapshot_bytes(here)
        if not remote_bytes:
            raise Refused("child rollout missing on host: " + sid)
        if record.get("return_choice") == "here" and not before:
            continue  # host-only children belong to the preserved host fork
        if manifest.get("trip"):
            baseline = (Path(manifest["trip"]) / "local-before.jsonl").read_bytes()
            delta = returned_tail(source, Path(manifest["trip"]), remote_bytes)
        else:
            baseline = b""
            exported = source.export()
            delta = records(base64.b64decode(exported.get("portable_data", exported["data"])))
        merge = record.get("child_merges", {}).get(sid, {}).get("merge_plan")
        if merge:
            baseline = Path(merge["baseline"]).read_bytes()
            if merge["mode"] == "here":
                delta = []
        if record.get("return_choice") == "here":
            delta = []
        tail = remap(delta, [(dst, src) for src, dst in record["mapping"]])
        tail = reordinal(tail, records(baseline)) if baseline else tail
        intended = baseline + encode(tail)
        if before != baseline and not (digest(before) == recovered.get("intended_sha256") and intended.startswith(before)):
            raise Refused("child continued locally while away: " + sid)
        path = here["path"] or portable_path(there["path"], record["remote_codex_home"], CODEX_HOME, sid)
        directory = trip / "family" / sid
        directory.mkdir(parents=True)
        (directory / "remote-before.jsonl").write_bytes(remote_bytes)
        backup = str(directory / "local-before.jsonl")
        operation = target.prepare(path=path, expected=digest(before),
            tail=base64.b64encode(intended[len(before):]).decode(), backup=backup)
        operations.append((target, operation))
        reports.append({"id": sid, "appended": len(tail), "local_transcript": path,
                        "name": (target if record.get("return_choice") == "here" else source).info().get("name")})
    return reports, operations


def route_move(record):
    away = record["state"] == "away"
    move.notice_for(record["id"], record["host"] if away else None, record.get("name") or record["title"], kind="codex")
    try:
        record["chats"] = move.retarget_chats(record["id"], record["host"] if away else move.text_host(), kind="codex")
        record.pop("routing_error", None)
    except (Refused, OSError, ValueError, subprocess.SubprocessError) as error:
        record["routing_error"] = str(error)
    try:
        record["home_note" if away else "returned_note"] = move.home_note(record) if away else move.mark_returned(record)
        record.pop("home_note_error", None)
    except (Refused, OSError, ValueError, subprocess.SubprocessError) as error:
        record["home_note_error"] = str(error)
    move.save_record(record)


def after_move(record, window=True, routing=True):
    away = record["state"] == "away"
    record.pop("window", None)
    if routing:
        route_move(record)
    if window and record.get("started"):
        attach = record["started"].get("launch") or "cd {} && codex --remote unix:// resume {}".format(
            shlex.quote(record["remote_cwd"] if away else record["local_cwd"]), record["id"])
        if away and record.get("remote_window"):
            record["window"] = move.open_window(record, attach=attach)
        elif move.cmux_bin():
            try:
                record["window"] = move.land_in_cmux_there(record, attach=attach) if away else \
                    move.land_in_cmux_here(record, attach=attach, start=False)
            except Refused as error:
                record["window"] = str(error)
        else:
            record["window"] = move.open_window(record, attach=attach) if away else move.open_home_window(record, attach=attach)
    if away and record.get("cmux"):
        record["origin_tab_closed"] = move.cmux_close_if_idle(record["cmux"])
    if not away and record.get("cmux_remote_tab") and move.cmux_bin():
        try:
            move.cmux_close_surface(record["cmux_remote_tab"], record.get("cmux_remote_workspace"))
            record["remote_tab_closed"] = True
        except Refused as error:
            record["remote_tab_closed"] = False
            record["remote_tab_error"] = str(error)
    move.save_record(record)
    move.notify(record["id"][:8] + (" is on " + record["host"] if away else " is home from " + record["host"]))


def restore_child_names(record):
    host = record["host"] if record["state"] == "away" else None
    children = record.get("family", []) if host else record.get("family_returned", [])
    for child in children:
        if child.get("name"):
            app_request(host, "thread/read", {"threadId": child["id"], "includeTurns": False})
            app_request(host, "thread/name/set", {"threadId": child["id"], "name": child["name"]})


def finish_move(record, start, prompt, window):
    record.pop("started", None)
    try:
        # A continuation can read home.json on its very first tool call.
        route_move(record)
        if start:
            finish_family_fork(record)
        restore_child_names(record)
        if start:
            record["started"] = start_thread(record, prompt=prompt, standalone=window and record["state"] == "home")
        record.pop("start_error", None)
    except Exception as error:
        record["start_error"] = str(error)
        raise
    finally:
        after_move(record, window=window and start and bool(record.get("started")), routing=False)


def returned_tail(source, trip, physical):
    portable = trip / "sent-portable.jsonl"
    if portable.exists():
        exported = source.export()
        rows = records(base64.b64decode(exported.get("portable_data", exported["data"])))
        return continuation(records(portable.read_bytes()), rows)
    # Older ledgers predate portable baselines. Exact physical extensions are
    # still safe; changed native revisions need a new move with a saved baseline.
    return move.extension(records((trip / "sent.jsonl").read_bytes()), records(physical))


def move_out(query, host, workspace=None, to_dir=None, cwd=None, carry=(), start=True, prompt=None,
             stop=False, after_exit=0, window=True, leaving=False, accept_down=(), subagents="wait", remote_window=False):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", host):
        raise Refused("use a plain SSH hostname or alias")
    if cwd and (workspace or to_dir):
        raise Refused("--cwd cannot be combined with --workspace/--to-dir")
    sid, _ = resolve(query)
    move.notice_for(sid, name=Store(CODEX_HOME, sid).info().get("name") or sid[:8], kind="codex")
    origin = move.cmux_place(sid, kind="codex")
    exit_deadline = time.monotonic() + after_exit if after_exit else None
    if after_exit:
        wait_left(sid, after_exit)
    services = move.settle_services(service_tools(sid), leaving=leaving, accept_down=accept_down)
    wait = exit_deadline - time.monotonic() if exit_deadline is not None else 0
    if exit_deadline is not None and wait <= 0:
        raise Refused("move exit wait deadline expired; nothing sent")
    held = prepare_leaving(sid, stop=stop, wait=wait, subagents=subagents, destination=host)
    services = move.settle_services(service_tools(sid), leaving=leaving, accept_down=accept_down)
    info = plan(query)
    sid = info["id"]
    with ledger_lock(sid):
        previous = move.load_record(sid)
        if previous and (previous.get("provider") != "codex" or previous["state"] not in {"home", "sending"}):
            raise Refused("thread already has an unfinished/away move; use back or status")
        remote = facts(host)
        move.rsync_binary()
        info["warnings"] = preflight_runtime(info, host) or []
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
        worktree_plan = plan_worktrees(info, pairs, mapping)
        align_returned_destination(previous, host)
        for child in (previous or {}).get("child_merges", {}).values():
            align_returned_destination(child, host, persist=lambda _: move.save_record(previous))
        trip = trip_dir(sid, "out")
        remote_trip = remote["home"] + "/.devdroid/move-session/" + sid + "/" + trip.name
        with Store(CODEX_HOME, sid) as local, RemoteStore(host, remote["codex_home"], sid) as target, contextlib.ExitStack() as family_locks:
            if previous and previous["state"] == "sending":
                if any(previous.get(key) != value for key, value in
                       (("host", host), ("remote_cwd", remote_cwd), ("folders", pairs))):
                    raise Refused("unfinished send: rerun with the same host and folders")
                target.recover(backup=previous["remote_trip"] + "/remote-before.jsonl")
            before = snapshot_bytes(local.snapshot())
            if digest(before) != info["source_sha256"]:
                raise Refused("source changed since plan; rerun out after it closes; nothing moved")
            exported = local.export()
            rows = records(base64.b64decode(exported.get("portable_data", exported["data"])))
            settings(rows)
            assets = []
            all_rows = list(rows)
            for child in local.family():
                child_export = Store(CODEX_HOME, child["id"]).export()
                all_rows += records(base64.b64decode(child_export.get("portable_data", child_export["data"])))
            for asset in asset_paths(all_rows):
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
            if old_remote:
                target_export = target.export()
                comparable = records(base64.b64decode(target_export.get("portable_data", target_export["data"])))
                logical_tail = continuation(comparable, sent)
                portable_sent = comparable + logical_tail
                tail = reordinal(logical_tail, records(old_remote))
            else:
                tail = sent
                portable_sent = sent
            sent = records(old_remote) + tail if old_remote else tail
            family, child_operations = family_out(local, host, remote, trip, remote_trip, mapping, previous, family_locks)
            remote_rollout = there["path"] or portable_path(info["local_transcript"], CODEX_HOME, remote["codex_home"], sid)
            record = {**{key: value for key, value in info.items() if key != "record"},
                "state": "sending", "host": host, "remote_home": remote["home"],
                "workspace": root or {},
                "remote_codex_home": remote["codex_home"], "remote_cwd": remote_cwd,
                "remote_transcript": remote_rollout, "mapping": mapping, "folders": pairs,
                "assets": assets, "trip": str(trip), "remote_trip": remote_trip,
                "family": family, "cmux": origin, "left_running_here": services, **held,
                "family_branch": ((previous or {}).get("family_branch") or {})
                    if not ((previous or {}).get("family_branch") or {}).get("ready", True) else {},
                "family_branch_inherited": bool((previous or {}).get("family_branch") and
                    not (previous or {})["family_branch"].get("ready")),
                "pending_families": (previous or {}).get("pending_families", []),
                "remote_window": remote_window,
                "worktrees": worktree_plan,
                "resume": move.remap_paths(info["resume"], mapping), "moved_at": move.stamp(),
                "returned_at": None,
                "trips": (previous or {}).get("trips", []) + [trip.name]}
            if previous and previous["state"] == "sending":
                if any(previous.get(key) != record.get(key) for key in ("host", "remote_cwd", "folders")):
                    raise Refused("unfinished send: rerun with the same host and folders")
            (trip / "local-before.jsonl").write_bytes(before)
            (trip / "sent.jsonl").write_bytes(old_remote + encode(tail))
            (trip / "sent-portable.jsonl").write_bytes(encode(portable_sent))
            (trip / "remote-before.jsonl").write_bytes(old_remote)
            move.save_record(record)
            move.at(host, ["mkdir", "-p", remote_cwd, remote_trip], check=True)
            changes = []
            for number, pair in enumerate(pairs):
                changes.append(sync_folder(pair, host, trip, remote_trip + "/replaced/folder-" + str(number)))
            record["subagent_worktrees"] = carry_worktrees(record, trip)
            for asset in assets:
                move.rsync("--mkpath", "--backup", "--backup-dir=" + remote_trip + "/replaced/assets",
                           asset["local"], "{}:{}".format(host, asset["remote"]))
            # Recheck our source just before destination append; the native locks prevent resumes.
            if snapshot_bytes(local.snapshot()) != before:
                raise Refused("source rollout changed; send refused before transcript append")
            for child_target, operation in child_operations:
                child_target.append(**operation)
            target.append(path=remote_rollout, expected=digest(old_remote), tail=base64.b64encode(encode(tail)).decode(),
                          backup=remote_trip + "/remote-before.jsonl")
            record.update(state="away", folder_changes=changes)
            move.save_record(record)
        finish_move(record, start, prompt, window)
    return record


def app_request(host, operation, params, wait=False, text=None, background_dir=None, name=None, resume_params=None):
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
 if request['operation']=='thread/revert':
  c.request('thread/resume',request.get('resume_params') or {'threadId':request['params']['threadId'],'excludeTurns':True,'config':{'thread_unload_delay_secs':0}})
 result=c.request(request['operation'],request['params'])
 if request.get('name') and result.get('thread'):
  c.request('thread/name/set',{'threadId':result['thread']['id'],'name':request['name']})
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
 elif request['operation'] in ('thread/fork','thread/revert','thread/resume') and result.get('thread'):
  c.request('thread/unsubscribe',{'threadId':result['thread']['id']})
 print(json.dumps(result))
finally:c.close()
'''
    data = json.dumps({"source": source, "operation": operation, "params": params, "wait": wait, "text": text,
                       "name": name, "resume_params": resume_params})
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


def standalone_command(record, params):
    """Invocation settings belong to this TUI, never to the shared service."""
    config = {"sandbox_mode": params["sandbox"], "approval_policy": params["approvalPolicy"],
              **params["config"]}
    for field, key in (("model", "model"), ("modelProvider", "model_provider"),
                       ("approvalsReviewer", "approvals_reviewer")):
        if field in params:
            config[key] = params[field]
    args = ["codex", "--no-daemon", "resume", record["id"], "--cd", params["cwd"]]
    def add_config(values, prefix=""):
        for key, value in values.items():
            name = prefix + key
            if isinstance(value, dict):
                add_config(value, name + ".")
            else:
                # JSON encodes these native scalars and arrays as valid TOML values.
                args.extend(["-c", name + "=" + json.dumps(value, ensure_ascii=False)])
    add_config(config)
    return "cd {} && {}".format(shlex.quote(params["cwd"]), shlex.join(args))


def start_thread(record, prompt=None, wait=False, standalone=False):
    away = record["state"] == "away"
    if record["state"] not in {"away", "home"}:
        raise Refused("finish the transfer before starting the thread")
    host = record["host"] if away else None
    facts(host)
    # Refuse joining an existing thread: a resume override must not change a live client's settings.
    guard = RemoteStore(host, record["remote_codex_home"], record["id"]) if away else Store(CODEX_HOME, record["id"])
    with guard as store:
        exported = store.export()
        rows = records(base64.b64decode(exported.get("portable_data", exported["data"])))
        params = settings(rows)
        cwd = next((row["payload"]["cwd"] for row in reversed(rows)
                    if row.get("type") == "turn_context" and row["payload"].get("cwd")), rows[0]["payload"]["cwd"])
    if params["approvalPolicy"] != "never":
        raise Refused("unattended continuation needs approval_policy=never; attach this thread with Codex instead")
    warnings = preflight_runtime({**record, "resume": params}, host) or []
    params.update(threadId=record["id"], cwd=cwd, excludeTurns=True)
    text = prompt if prompt is not None else (
        "This session has moved to {}. Continue the user's latest unfinished task using the existing conversation. "
        "If it is already complete or needs user input, state that briefly and wait.".format(host or "its home machine"))
    if record.get("worktrees"):
        locations = {item["id"]: item["remote"] if away else item["local"] for item in record["worktrees"] if item["id"] != record["id"]}
        if locations:
            text += ("\nmove-session environment: carried worktrees for original child IDs are " + json.dumps(locations) +
                     ". Native resume_agent can inherit the parent's cwd. When continuing those children, give each "
                     "its worktree path explicitly and have it use that directory for its commands and edits. "
                     "Do not replace the child or recreate the worktree.")
    if standalone:
        if away or wait:
            raise Refused("a dedicated home window cannot run a remote or observed check")
        # A thread has one native writer: the window owns the continuation instead
        # of racing a headless turn in a daemon with different invocation features.
        if record.get("name"):
            app_request(None, "thread/read", {"threadId": record["id"], "includeTurns": False})
            app_request(None, "thread/name/set", {"threadId": record["id"], "name": record["name"]})
        command = standalone_command(record, params)
        return {"threadId": record["id"], "status": "launchRequested", "host": "home",
                "name": record.get("name"), "model": params.get("model"),
                "effort": params["config"].get("model_reasoning_effort"), "warnings": warnings,
                "attach": command, "launch": command + " -- " + shlex.quote(text)}
    observer = (record["remote_home"] if away else str(Path.home())) + "/.devdroid/move-session/" + record["id"]
    observer += "/start-" + uuid.uuid4().hex
    result = app_request(host, "thread/resume", params, wait=wait, text=text, background_dir=observer, name=record.get("name"))
    result["name"], result["model"], result["effort"] = record.get("name"), params.get("model"), params.get("config", {}).get("model_reasoning_effort")
    result["attach"] = "codex --remote unix:// resume " + record["id"]
    result["host"] = host or "home"
    result["warnings"] = warnings
    return result


def select_prefix_copy(record, data, expected, journal, host=None, persist=None):
    """Select a new prefix file through native resume(path), preserving the old file."""
    save = persist or move.save_record
    sid = record["id"]
    home = record["remote_codex_home"] if host else str(CODEX_HOME)
    if not journal.get("path"):
        current = readonly_store(sid, host, "snapshot")
        old = Path(current["path"])
        name = old.name.split("-" + sid, 1)[0] + "-" + sid + "_" + str(uuid.uuid4()) + ".jsonl"
        directory = (record.get("remote_home") or facts(host)["home"]) + "/" + move.REMOTE_LEDGER + "/" + sid + "/select-" + uuid.uuid4().hex if host else str(trip_dir(sid, "select"))
        journal.update(path=str(old.with_name(name)), backup=directory + "/original.jsonl",
                       selected_sha=digest(data), expected=expected)
        save(record)
    if journal["selected_sha"] != digest(data) or journal["expected"] != expected:
        raise Refused("unfinished prefix selection must keep its saved shared point")
    guard = RemoteStore(host, home, sid) if host else Store(CODEX_HOME, sid)
    with guard as store:
        store.stage_prefix(path=journal["path"], data=base64.b64encode(data).decode(), expected=expected, backup=journal["backup"])
    params = settings(records(data), child=bool(record.get("parent_move")))
    params.update(threadId=sid, path=journal["path"], cwd=cwd_of(records(data)), excludeTurns=True)
    native = app_request(host, "thread/resume", params)
    if native["thread"]["id"] != sid or native["thread"]["path"] != journal["path"]:
        raise Refused("native path selection did not keep the expected thread and revision; all copies retained")
    deadline = time.monotonic() + 90
    while True:
        try:
            guard = RemoteStore(host, home, sid) if host else Store(CODEX_HOME, sid)
            with guard as store:
                selected = store.export()
            return selected
        except Refused:
            if time.monotonic() >= deadline:
                raise Refused("selected native prefix is still open; exit its clients before continuing")
            time.sleep(1)


def align_returned_destination(record, host, persist=None):
    """Select the verified shared history before extending a previously split host.

    Native immutable revisions retain every old file. Both comparisons use
    expanded history, including when the physical leaf contains only references.
    """
    if not record or record.get("state") != "home" or record.get("host") != host or \
            record.get("merged", {}).get("mode") not in {"here", "keep-both"}:
        return
    sid = record["id"]
    saved = (Path(record["back_trip"]) / "remote-before.jsonl").read_bytes()
    sent = (Path(record["trip"]) / "sent.jsonl").read_bytes()
    with RemoteStore(host, record["remote_codex_home"], sid) as source:
        snap = source.export()
        def expanded(data, name):
            exported = source.export(snapshot={"path": record.get("remote_trip", record["remote_codex_home"]) + "/" + name,
                                               "data": base64.b64encode(data).decode()})
            return records(base64.b64decode(exported["portable_data"]))
        shared = expanded(sent, "shared-before.jsonl")
        saved_rows = expanded(saved, "returned-before.jsonl")
    delta = continuation(shared, saved_rows)
    if history_body(shared) == history_body(saved_rows):
        return
    first = next((row for row in delta if row.get("type") == "event_msg" and
                  row.get("payload", {}).get("type") == "task_started"), None)
    paginated = shared[0]["payload"].get("history_mode") == "paginated"
    if paginated and not first:
        raise Refused("host continuation has no native cut point; its files are retained")
    current = records(base64.b64decode(snap["portable_data"]))
    if history_body(current) != history_body(shared):
        if snapshot_bytes(snap) != saved:
            raise Refused("host continued after branch return; its history is preserved; fork that continuation first")
        if not paginated:
            select_prefix_copy(record, sent, digest(saved), record.setdefault("alignment_prefix", {}), host=host, persist=persist)
        else:
            params = settings(current, child=bool(record.get("parent_move")))
            params.update(threadId=sid, cwd=cwd_of(current), excludeTurns=True)
            app_request(host, "thread/revert", {"threadId": sid, "beforeTurnId": first["payload"]["turn_id"]},
                        resume_params=params)
    deadline = time.monotonic() + 90
    while True:
        try:
            with RemoteStore(host, record["remote_codex_home"], sid) as source:
                selected = source.export()
            break
        except Refused:
            if time.monotonic() >= deadline:
                raise Refused("native host revision is still open; exit its clients before sending")
            time.sleep(1)
    if history_body(records(base64.b64decode(selected["portable_data"]))) != history_body(shared):
        raise Refused("host native revision did not select exactly the shared history; all files retained")
    record["destination_aligned"] = selected["path"]
    (persist or move.save_record)(record)


def fork_branch(record, side, trip):
    host = record["host"] if side == "there" else None
    native = app_request(host, "thread/fork", {"threadId": record["id"], "excludeTurns": True,
        "config": {"thread_unload_delay_secs": 0}}, name="move-branch-" + side + "-" + trip.name)
    thread = native["thread"]
    sid = thread["id"]
    if sid == record["id"]:
        raise Refused("native fork did not create a different thread ID")
    if host:
        deadline = time.monotonic() + 20
        while True:
            try:
                with RemoteStore(host, record["remote_codex_home"], sid) as source:
                    snap = source.export()
                break
            except Refused:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.1)
        rows = records(base64.b64decode(snap.get("portable_data", snap["data"])))
        rows = remap(rows, [(dst, src) for src, dst in record["mapping"]])
        path = Path(portable_path(snap["path"], record["remote_codex_home"], CODEX_HOME, sid))
        with Store(CODEX_HOME, sid) as target:
            current = target.snapshot()
            if snapshot_bytes(current):
                raise Refused("native fork UUID already exists here")
            target.append(str(path), digest(b""), base64.b64encode(encode(rows)).decode(), str(trip / "fork-before.jsonl"))
    else:
        path = Path(thread["path"])
    return {"id": sid, "side": side, "path": str(path),
            "resume": "cd {} && codex --remote unix:// resume {}".format(shlex.quote(record["local_cwd"]), sid)}


def prepare_divergence(record, branch, keep_both, persist=None):
    save = persist or move.save_record
    requested = branch or ("keep-both" if keep_both else None)
    stored = record.get("merge_plan") or record.get("merge_pending")
    if requested and stored and stored["mode"] != requested:
        raise Refused("unfinished branch return must keep its original choice: " + stored["mode"])
    if record.get("merge_plan") or not (branch or keep_both):
        return
    sid = record["id"]
    baseline = (Path(record["trip"]) / "local-before.jsonl").read_bytes()
    with Store(CODEX_HOME, sid) as local, RemoteStore(record["host"], record["remote_codex_home"], sid) as remote:
        here, there = local.snapshot(), remote.snapshot()
        before = snapshot_bytes(here)
        if before == baseline and not record.get("merge_pending"):
            return
        remote_data = snapshot_bytes(there)
    pending = record.get("merge_pending")
    if not pending:
        if not before.startswith(baseline):
            raise Refused("local history was replaced while away; choose a native fork before moving it")
        trip = trip_dir(sid, "branch")
        (trip / "local-before.jsonl").write_bytes(before)
        (trip / "remote-before.jsonl").write_bytes(remote_data)
        local_tail = records(before)[len(records(baseline)):]
        first = next((row for row in local_tail if row.get("type") == "event_msg" and
            row.get("payload", {}).get("type") == "task_started"), None)
        paginated = records(baseline)[0]["payload"].get("history_mode") == "paginated"
        if branch == "there" and paginated and not first:
            raise Refused("local divergence has no native turn cut point; both histories are retained")
        if branch == "there" and paginated and first.get("ordinal") is None:
            raise Refused("paginated divergence is missing a native ordinal cut point; both histories retained")
        pending = {"mode": branch or "keep-both", "trip": str(trip), "original_path": here["path"],
            "selection_kind": "revert" if paginated else "copy", "before_sha": digest(before),
            "remote_sha": digest(remote_data), "before_turn": (first or {}).get("payload", {}).get("turn_id"),
            "cutoff": (first or {}).get("ordinal")}
        record["merge_pending"] = pending
        save(record)
    trip = Path(pending["trip"])
    mode = pending["mode"]
    if branch and branch != mode:
        raise Refused("an unfinished branch return must use the same --branch choice")
    if digest(remote_data) != pending["remote_sha"]:
        raise Refused("host continued during branch preparation; the saved copies and forks are retained")
    if mode in {"there", "here"} and not pending.get("forked"):
        pending["forked"] = fork_branch(record, "here" if mode == "there" else "there", trip)
        save(record)
    if mode == "there":
        if pending.get("selection_kind") == "copy":
            new = select_prefix_copy(record, baseline, pending.get("before_sha") or digest((trip / "local-before.jsonl").read_bytes()),
                                     pending.setdefault("selection", {}), persist=save)
        else:
            current = Store(CODEX_HOME, sid).path()
            if str(current) == pending["original_path"]:
                original_bytes = Path(current).read_bytes()
                params = settings(records(original_bytes), child=bool(record.get("parent_move")))
                params.update(threadId=sid, excludeTurns=True, cwd=record["local_cwd"])
                result = app_request(None, "thread/revert", {"threadId": sid, "beforeTurnId": pending["before_turn"]},
                                     resume_params=params)
                if not Path(current).read_bytes().startswith(original_bytes):
                    raise Refused("native revert changed the old rollout; its backup is retained at " + str(trip))
                current = Path(result["thread"]["path"])
            deadline = time.monotonic() + (90 if record.get("parent_move") else 20)
            while True:
                try:
                    with Store(CODEX_HOME, sid) as store:
                        new = store.snapshot()
                    break
                except Refused:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.1)
            header = records(snapshot_bytes(new))[0]["payload"]
            if header.get("history_base", {}).get("end_ordinal_exclusive") != pending["cutoff"]:
                raise Refused("native revert selected an unexpected shared point; copies retained")
        original = Store(CODEX_HOME, sid).export(snapshot={"path": str(trip / "shared.jsonl"),
            "data": base64.b64encode(baseline).decode()})
        selected = Store(CODEX_HOME, sid).export(snapshot=new)
        if history_body(records(base64.b64decode(original["portable_data"]))) != \
                history_body(records(base64.b64decode(selected["portable_data"]))):
            raise Refused("native revert did not select exactly the shared history; old files and forks retained")
        record["local_transcript"] = new["path"]
        before = snapshot_bytes(new)
    else:
        before = Path(record["local_transcript"]).read_bytes()
    (trip / "merge-baseline.jsonl").write_bytes(before)
    record["merge_plan"] = {"mode": mode, "baseline": str(trip / "merge-baseline.jsonl"),
        "forked": pending.get("forked"), "earlier_first": "local" if mode == "keep-both" else None}
    save(record)


def prepare_child_divergence(record, branch, keep_both):
    """Resolve each child's own continuation with the parent's selected mode."""
    changed = []
    requested = branch or ("keep-both" if keep_both else None)
    for child in record.get("child_merges", {}).values():
        stored = child.get("merge_plan") or child.get("merge_pending")
        if requested and stored and stored["mode"] != requested:
            raise Refused("unfinished child return must keep its original choice: " + stored["mode"])
    for manifest in record.get("family", []):
        baseline = (Path(manifest["trip"]) / "local-before.jsonl").read_bytes()
        sid = manifest["id"]
        if record.get("returning") and sid in record.get("family_pending", {}):
            continue  # family_back verifies and completes its durable append intent
        before = snapshot_bytes(Store(CODEX_HOME, sid).snapshot())
        if before != baseline or sid in record.get("child_merges", {}):
            if not (branch or keep_both):
                raise Refused("child continued locally while away: " + sid + "; choose --branch or --keep-both")
            if not before.startswith(baseline) and sid not in record.get("child_merges", {}):
                raise Refused("child history was replaced locally; preserve its native fork before returning: " + sid)
            if branch == "there" and sid not in record.get("child_merges", {}) and not any(row.get("type") == "event_msg" and
                    row.get("payload", {}).get("type") == "task_started" for row in records(before)[len(records(baseline)):]):
                raise Refused("child divergence has no native turn cut point: " + sid)
            changed.append(manifest)
    for manifest in changed:
        sid = manifest["id"]
        children = record.setdefault("child_merges", {})
        child = children.setdefault(sid, {**{key: record[key] for key in (
            "host", "remote_codex_home", "mapping", "local_cwd", "remote_cwd")},
            **manifest, "parent_move": record["id"], "state": "away"})
        def persist(value):
            children[sid] = value
            move.save_record(record)
        prepare_divergence(child, branch, keep_both, persist=persist)


def prepare_family_fork(record, branch):
    if not branch:
        return
    previous = record.get("family_branch") or {}
    if previous and record.get("family_branch_inherited"):
        record.setdefault("pending_families", []).append(previous)
        record["family_branch_inherited"] = False
        record["family_branch"] = {}
        previous = {}
    aliases = {sid: child["merge_plan"]["forked"]["id"] for sid, child in record.get("child_merges", {}).items()
               if child.get("merge_plan", {}).get("forked")}
    family_by_id = {child["id"]: child for child in record.get("family", [])}
    family_by_id.update({child["id"]: child for child in readonly_store(record["id"], None if branch == "there" else record["host"])})
    family = list(family_by_id.values())
    aliases.update(previous.get("children", {}))
    # Fork unchanged children too: later work under either parent must never
    # continue a child belonging to the other branch.
    for child in family:
        if child["id"] in aliases:
            continue
        forked = fork_branch({**record, "id": child["id"]}, "here" if branch == "there" else "there",
                             trip_dir(record["id"], "child-branch-" + child["id"][:8]))
        aliases[child["id"]] = forked["id"]
        record["family_branch"] = {**previous, "children": dict(aliases)}
        move.save_record(record)
    if not aliases:
        return
    parent = record.get("merge_plan", {}).get("forked") or previous.get("parent")
    if not parent:
        parent = fork_branch(record, "here" if branch == "there" else "there", trip_dir(record["id"], "family-branch"))
    parents = {aliases[child["id"]]: aliases.get(child["parent"], parent["id"]) for child in family}
    worktrees = {aliases[item["id"]]: item["local"] for item in record.get("worktrees", []) if item["id"] in aliases}
    record["family_branch"] = {"parent": parent, "children": aliases, "parents": parents,
                              "worktrees": worktrees, "ready": previous.get("ready", False)}
    move.save_record(record)


def finish_family_fork(record, family=None):
    if family is None:
        for pending in record.get("pending_families", []):
            finish_family_fork(record, pending)
        family = record.get("family_branch")
    if not family or family.get("ready"):
        return
    sid = family["parent"]["id"]
    with Store(CODEX_HOME, sid) as store:
        snap = store.export()
    rows = records(base64.b64decode(snap["portable_data"]))
    params = settings(rows)
    params.update(threadId=sid, cwd=cwd_of(rows), excludeTurns=True)
    prompt = ("move-session branch context: this fork owns these forked children, mapping old child ID to its "
              "NEW branch child ID: " + json.dumps(family["children"]) +
              ". Always use the NEW IDs in this fork; old IDs belong to the other continuation. "
              "The exact native parent for each NEW child ID is " + json.dumps(family.get("parents", {})) +
              ". Their carried worktree directories are " + json.dumps(family.get("worktrees", {})) +
              ". Preserve that hierarchy: use native resume_agent only on YOUR DIRECT fork children, "
              "then send_input giving each the complete alias/parent maps above and asking it to recursively "
              "initialize its own direct fork children the same way, report its saved checkpoint briefly, "
              "and end. Wait for replies, then close_agent your DIRECT fork children. Do not spawn "
              "replacements, edit files or do other work. End after confirming the fork family is usable.")
    family["confirmation"] = app_request(None, "thread/resume", params, text=prompt, wait=True)
    actual = {child["id"]: child["parent"] for child in Store(CODEX_HOME, sid).family()}
    expected = family.get("parents") or {child: sid for child in family["children"].values()}
    if any(actual.get(child) != parent for child, parent in expected.items()):
        raise Refused("native fork did not establish its child relationships; inspect family_branch confirmation")
    family["ready"] = True
    move.save_record(record)


def preflight_return(record, start):
    ids = {record["id"]} | {child["id"] for child in record.get("family", [])} | \
        {child["id"] for child in readonly_store(record["id"], record["host"])}
    warnings = []
    for sid in sorted(ids):
        snap = readonly_store(sid, record["host"], "export")
        rows = records(base64.b64decode(snap.get("portable_data", snap["data"])))
        params = settings(rows, child=sid != record["id"])
        meta = rows[0]["payload"]
        owner = {"user": meta.get("creator_user_id"), "account": meta.get("creator_account_id")} if meta.get("account_scoped") else None
        result = preflight_runtime({**record, "resume": params, "owner": owner}, None)
        if result:
            warnings.append({"id": sid, "warnings": result})
        if start and sid == record["id"] and params["approvalPolicy"] != "never":
            raise Refused("unattended continuation needs approval_policy=never; use --no-start and attach; nothing returned")
    return warnings


def move_back(query, start=True, prompt=None, stop=False, after_exit=0, after_idle=0,
              window=True, leaving=False, accept_down=(), subagents="wait", branch=None, keep_both=False):
    initial = load(query)
    sid = initial["id"]
    move.notice_for(sid, initial["host"], initial.get("name") or initial["title"], kind="codex")
    prepare_leaving(sid, wait=after_exit, subagents=subagents, destination=initial["host"])
    services = move.settle_services(service_tools(sid, initial["host"]), host=initial["host"], leaving=leaving, accept_down=accept_down)
    held = prepare_leaving(sid, host=initial["host"], stop=stop or bool(after_idle), wait=after_idle,
                           subagents=subagents, destination="home")
    services = move.settle_services(service_tools(sid, initial["host"]), host=initial["host"], leaving=leaving, accept_down=accept_down)
    with ledger_lock(sid):
        record = load(sid)
        if record["state"] != "away":
            raise Refused("thread is not away")
        facts()
        facts(record["host"])
        record["return_warnings"] = preflight_return(record, start)
        discover_return_worktrees(record)
        requested = branch or ("keep-both" if keep_both else None)
        if requested and record.get("return_choice") and record["return_choice"] != requested:
            raise Refused("unfinished return must keep its original choice: " + record["return_choice"])
        record["return_choice"] = requested or record.get("return_choice") or \
            (record.get("merge_plan") or record.get("merge_pending") or {}).get("mode")
        selected_branch = record["return_choice"] if record["return_choice"] in {"here", "there"} else None
        prepare_child_divergence(record, selected_branch, record["return_choice"] == "keep-both")
        prepare_divergence(record, selected_branch, record["return_choice"] == "keep-both")
        prepare_family_fork(record, selected_branch)
        old_trip = Path(record["trip"])
        baseline = Path(record["merge_plan"]["baseline"]).read_bytes() if record.get("merge_plan") else \
            (old_trip / "local-before.jsonl").read_bytes()
        sent = records((old_trip / "sent.jsonl").read_bytes())
        trip = trip_dir(sid, "back")
        with Store(CODEX_HOME, sid) as local, RemoteStore(record["host"], record["remote_codex_home"], sid) as remote, contextlib.ExitStack() as family_locks:
            recovered_intent = {}
            if record.get("returning") and record.get("pending_append_backup"):
                recovered_intent = local.recover(record["pending_append_backup"])
            here, there = local.snapshot(), remote.snapshot()
            before, remote_bytes = snapshot_bytes(here), snapshot_bytes(there)
            if not there["path"]:
                raise Refused("remote rollout disappeared; nothing appended")
            remote_tail = returned_tail(remote, old_trip, remote_bytes)
            record["remote_transcript"] = there["path"]
            if record.get("return_choice") == "here":
                remote_tail = []
            incoming = []
            mapping = list(record["mapping"])
            all_rows = list(remote_tail)
            for child in remote.family():
                child_export = readonly_store(child["id"], record["host"], "export")
                all_rows += records(base64.b64decode(child_export.get("portable_data", child_export["data"])))
            for asset in asset_paths(all_rows):
                if any(asset == destination and Path(source).is_file() for source, destination in mapping):
                    continue
                destination = str(move.LEDGER / sid / "assets" /
                    ("from-host-" + digest(asset.encode())[:16] + "-" + Path(asset).name))
                mapping = [(source, target) for source, target in mapping if target != asset]
                mapping.append((destination, asset))
                incoming.append({"local": destination, "remote": asset})
            tail = encode(reordinal(remap(remote_tail, [(dst, src) for src, dst in mapping]), records(baseline)))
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
            family_reports, family_operations = family_back(record, remote, trip, family_locks)
            record["family_pending"] = {store.sid: operation["backup"] for store, operation in family_operations}
            move.save_record(record)
            validate_return_folders(record)
            changes = []
            for number, pair in enumerate(record["folders"]):
                changes.append(sync_folder(pair, record["host"], trip, str(trip / "replaced" / str(number)), False))
            record["subagent_worktrees"] = carry_worktrees(record, trip, False)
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
            for child_target, child_operation in family_operations:
                child_target.recover(child_operation["backup"])
            local.recover(result["backup"])
            record.update(state="home", returned_at=move.stamp(), returned_lines=len(remote_tail),
                          back_trip=str(trip), append=result, folder_changes=changes, returning=False,
                          family_returned=family_reports, **held)
            if record.get("merge_plan"):
                record["merged"] = dict(record["merge_plan"], appended=len(remote_tail))
            record["left_running_on_" + record["host"]] = services
            for child_id, child in record.get("child_merges", {}).items():
                child.update(state="home", back_trip=str(trip / "family" / child_id), merged=child["merge_plan"])
            name = (local if record.get("return_choice") == "here" else remote).info().get("name")
            if name:
                record["name"] = record["title"] = name
            record["trips"].append(trip.name)
            move.save_record(record)
        finish_move(record, start, prompt, window)
    return record


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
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
    for verb in ("out", "back"):
        item = sub.choices[verb]
        item.add_argument("--stop", action="store_true")
        item.add_argument("--after-exit", type=int, default=0)
        item.add_argument("--subagents", choices=("wait", "pause", "stop"), default="wait")
        item.add_argument("--leaving", action="store_true")
        item.add_argument("--accept-down", action="append", default=[])
    sub.choices["back"].add_argument("--after-idle", type=int, default=0)
    merge = sub.choices["back"].add_mutually_exclusive_group()
    merge.add_argument("--branch", choices=("there", "here"))
    merge.add_argument("--keep-both", action="store_true")
    for verb in ("out", "back", "start"):
        sub.choices[verb].add_argument("--no-window", action="store_true")
    out.add_argument("--remote-window", action="store_true")
    sub.add_parser("routes").add_argument("session")
    worktree_parser = sub.add_parser("worktrees")
    worktree_parser.add_argument("session")
    worktree_parser.add_argument("--bring", action="store_true")
    args = parser.parse_args(argv)
    prompt = Path(args.prompt_file).read_text() if getattr(args, "prompt_file", None) else None
    if args.verb == "status":
        result = [row for row in move.status() if row.get("kind") == "codex"]
    elif args.verb == "plan":
        result = plan(args.session)
    elif args.verb == "out":
        if args.after_exit and not os.environ.get("MOVE_SESSION_WAITER"):
            sid, _ = resolve(args.session)
            result = move.detach_waiter(sid, "out", argv=["--codex"] + argv)
        else:
            result = move_out(args.session, args.host, args.workspace, args.to_dir, args.cwd, args.carry,
                not args.no_start, prompt, stop=args.stop, after_exit=args.after_exit, window=not args.no_window,
                leaving=args.leaving, accept_down=args.accept_down, subagents=args.subagents, remote_window=args.remote_window)
    elif args.verb == "back":
        if (args.after_exit or args.after_idle) and not os.environ.get("MOVE_SESSION_WAITER"):
            result = move.detach_waiter(load(args.session)["id"], "back", argv=["--codex"] + argv)
        else:
            result = move_back(args.session, not args.no_start, prompt, stop=args.stop, after_exit=args.after_exit,
                after_idle=args.after_idle, window=not args.no_window, leaving=args.leaving, accept_down=args.accept_down,
                subagents=args.subagents, branch=args.branch, keep_both=args.keep_both)
    elif args.verb == "routes":
        with ledger_lock(load(args.session)["id"]):
            result = move.routes(load(args.session)["id"])
    elif args.verb == "worktrees":
        result = worktrees(args.session, args.bring)
    else:
        record = load(args.session)
        with ledger_lock(record["id"]):
            record = load(record["id"])
            active = running(record["id"], record["host"] if record["state"] == "away" else None) \
                if args.verb == "start" and prompt is None else None
            if active:
                # A writer outside the managed server cannot be attached through that server.
                if record["state"] == "home" and active["status"] == "unknown":
                    raise Refused("thread is open outside the shared server; use its existing Codex window "
                                  "or exit its clients before reopening")
                result = {"threadId": record["id"], "status": "alreadyRunning", "host": record["host"] if record["state"] == "away" else "home",
                          "attach": "codex --remote unix:// resume " + record["id"]}
            else:
                if args.verb == "start":
                    finish_family_fork(record)
                    restore_child_names(record)
                result = start_thread(record, prompt, wait=args.verb == "check",
                                      standalone=args.verb == "start" and not args.no_window and record["state"] == "home")
            record["started" if args.verb == "start" else "checked"] = result
            move.save_record(record)
            if args.verb == "start":
                after_move(record, window=not args.no_window)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result


if __name__ == "__main__":
    try:
        main()
    except (Refused, OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
        print("REFUSED: {}".format(error), file=sys.stderr)
        sys.exit(1)
