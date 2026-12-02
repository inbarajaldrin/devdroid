"""File contracts for session locations and SSH aliases; see ../references/registry.md.

Legacy readers are confined here. Consumers never import a transfer implementation.
"""
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


class RegistryError(ValueError):
    pass


def host_ok(host):
    return isinstance(host, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", host) is not None


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".registry-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream)
            stream.write("\n")
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextmanager
def machine_lock(root):
    # Both language adapters serialize read/merge/replace through this directory.
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = root / "machines.lock"
    deadline = time.monotonic() + 5
    while True:
        try:
            lock.mkdir(mode=0o700)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise RegistryError("MACHINES_LOCKED: registry writer did not finish; inspect machines.lock")
            time.sleep(0.01)
    try:
        yield
    finally:
        lock.rmdir()


def legacy_json(path):
    # Incomplete historical files are not authoritative; valid entries still migrate.
    try:
        value = read_json(path, {})
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def machines(add=(), local_host=None):
    """Merge aliases once from historical stores, then use only the neutral registry."""
    root = Path.home() / ".devdroid"
    with machine_lock(root):
        path = root / "machines.json"
        try:
            saved = read_json(path, {"version": 1, "hosts": []})
        except (OSError, ValueError) as error:
            raise RegistryError("INVALID_MACHINES: " + str(path)) from error
        if not isinstance(saved, dict) or saved.get("version") != 1 or not isinstance(saved.get("hosts"), list) or not all(host_ok(h) for h in saved["hosts"]):
            raise RegistryError("INVALID_MACHINES: expected version 1 and SSH aliases in hosts")
        hosts = set(saved["hosts"])
        if not saved.get("legacyImported"):
            configs = [root / "text/config.json", *sorted((root / "text/accounts").glob("*/config.json"))]
            for config in configs:
                old = legacy_json(config)
                old_hosts = old.get("machines")
                if isinstance(old_hosts, list):
                    hosts.update(h for h in old_hosts if host_ok(h))
                hosts.update(h for h in (old.get("host"), old.get("homeHost")) if host_ok(h))
                if config == configs[0] and host_ok(old.get("host")):
                    saved.setdefault("localHost", old["host"])
            for record in (root / "move-session").glob("*/record.json"):
                hosts.update(h for h in (legacy_json(record).get("host"),) if host_ok(h))
            saved["legacyImported"] = True
        if any(not host_ok(h) for h in add) or local_host is not None and not host_ok(local_host):
            raise RegistryError("INVALID_HOST: expected SSH aliases")
        hosts.update(add)
        if local_host:
            saved["localHost"] = local_host
            hosts.add(local_host)
        saved["hosts"] = sorted(hosts)
        if read_json(path) != saved:
            atomic_json(path, saved)
        return saved


def location_payload(host, kind="claude", state="ready"):
    if host != "" and not host_ok(host) or kind not in {"claude", "codex"} or state not in {"ready", "moving"}:
        raise RegistryError("INVALID_LOCATION: expected host, kind and ready/moving state")
    return {"host": host, "kind": kind, "state": state, "updatedAt": int(time.time() * 1000)}


def publish_location(session_id, host, kind="claude", state="ready"):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", session_id):
        raise RegistryError("INVALID_SESSION_ID")
    payload = location_payload(host, kind, state)
    atomic_json(Path.home() / ".devdroid/sessions" / session_id / "location.json", payload)
    return payload


# Remote adapter uses only the published file contract; the target needs no installed plugin.
WRITE_LOCATION_PY = r'''
import json, os, sys, tempfile
from pathlib import Path
sid, payload = sys.argv[1], json.loads(sys.argv[2])
folder = Path.home() / '.devdroid/sessions' / sid
folder.mkdir(parents=True, exist_ok=True, mode=0o700)
fd, tmp = tempfile.mkstemp(prefix='.registry-', dir=folder)
with os.fdopen(fd, 'w') as stream:
    json.dump(payload, stream)
os.replace(tmp, folder / 'location.json')
'''


def moved_id(query):
    if not re.fullmatch(r"[0-9a-fA-F][0-9a-fA-F-]{7,35}", query or ""):
        return None
    root = Path.home() / ".devdroid"
    found = {p.parent.name for p in (root / "sessions").glob(query.lower() + "*/location.json")}
    found.update(p.parent.name for name in ("record.json", "home.json")
                 for p in (root / "move-session").glob(query.lower() + "*/" + name))
    return next(iter(found)) if len(found) == 1 else None


def moved_destination(query, kind="claude"):
    """Host, '' for here, or None for unknown. A published location wins over legacy files."""
    # Full non-UUID historical Claude IDs are accepted only as exact directory names.
    sid = moved_id(query) or query
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", sid or ""):
        return None
    root = Path.home() / ".devdroid"
    path = root / "sessions" / sid / "location.json"
    try:
        payload = read_json(path)
    except (OSError, ValueError) as error:
        raise RegistryError("INVALID_LOCATION: " + str(path)) from error
    if payload is not None or path.exists():
        if not isinstance(payload, dict) or payload.get("kind") not in {"claude", "codex"} or not isinstance(payload.get("updatedAt"), (int, float)):
            raise RegistryError("INVALID_LOCATION: " + str(path))
        location_payload(payload.get("host"), payload["kind"], payload.get("state", "ready"))
        if payload["kind"] != kind:
            return None
        if payload.get("state", "ready") != "ready":
            raise RegistryError("Session transfer is unfinished; inspect its move ledger before messaging")
        return payload["host"]
    # Compatibility is read-only and per lookup: upgrading /ask need not run a transfer first.
    folder = root / "move-session" / sid
    try:
        record = read_json(folder / "record.json", {})
        note = read_json(folder / "home.json", {})
    except (OSError, ValueError) as error:
        raise RegistryError("INVALID_LEGACY_LOCATION: " + str(folder)) from error
    if not isinstance(record, dict) or not isinstance(note, dict):
        raise RegistryError("INVALID_LEGACY_LOCATION: " + str(folder))
    if record and record.get("kind", record.get("provider", "claude")) == kind:
        state = record.get("state")
        if state == "away":
            if not host_ok(record.get("host")):
                raise RegistryError("INVALID_LEGACY_LOCATION: " + str(folder))
            return record["host"]
        if state == "home":
            return ""
        if state not in {None, "away"}:
            raise RegistryError("Session transfer is unfinished; inspect its move ledger before messaging")
    if note.get("kind", "claude") == kind and note.get("returned"):
        home = note.get("home_host") or note.get("home", "").rpartition("@")[2]
        return home if host_ok(home) else None
    return None
