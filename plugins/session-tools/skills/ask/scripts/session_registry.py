"""File contracts for session locations and SSH aliases; see ../references/registry.md.

Legacy readers are confined here. Consumers never import a transfer implementation.
"""
import json
import os
import re
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


class RegistryError(ValueError):
    pass


def host_ok(host):
    return isinstance(host, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", host) is not None


def private_json(path, default=None, migrate_legacy=False):
    """Authority comes from a regular file owned and accessible only by this user."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return default
    except OSError as error:
        raise RegistryError("OWNER_ONLY: cannot securely read " + str(path)) from error
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise RegistryError("OWNER_ONLY: expected a regular file owned by this user without group/world write access: " + str(path))
        if info.st_mode & 0o077 and migrate_legacy:
            # Legacy sources may be readable by others, but only their owner may write them.
            try:
                os.fchmod(fd, stat.S_IMODE(info.st_mode) & ~0o077)
            except OSError as error:
                raise RegistryError("OWNER_ONLY: cannot migrate legacy permissions: " + str(path)) from error
        elif info.st_mode & 0o077:
            raise RegistryError("OWNER_ONLY: expected a regular file owned by this user with mode 0600: " + str(path))
        with os.fdopen(fd, encoding="utf-8") as stream:
            fd = None
            return json.load(stream)
    finally:
        if fd is not None:
            os.close(fd)


def read_machines():
    """Read trusted inventory without enrolling hosts or importing location records."""
    path = Path.home() / ".devdroid/machines.json"
    try:
        saved = private_json(path, {"version": 1, "hosts": []})
    except RegistryError:
        raise
    except (OSError, ValueError) as error:
        raise RegistryError("INVALID_MACHINES: " + str(path)) from error
    if not isinstance(saved, dict) or saved.get("version") != 1 or not isinstance(saved.get("hosts"), list) or not all(host_ok(h) for h in saved["hosts"]):
        raise RegistryError("INVALID_MACHINES: expected version 1 and SSH aliases in hosts")
    return saved


def trusted_destination(host):
    inventory = read_machines()
    if host == "":
        return ""
    if not host_ok(host) or host not in inventory["hosts"]:
        raise RegistryError("UNTRUSTED_SESSION_HOST: " + str(host) + " is not in the user's machine registry; message held; register it through setup or an explicit move")
    return host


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
        value = private_json(path, {}, migrate_legacy=True)
        return value if isinstance(value, dict) else {}
    except RegistryError:
        raise
    except (OSError, ValueError):
        return {}


def machines(add=(), local_host=None):
    """Setup and explicit moves enroll hosts and import historical inventory once."""
    root = Path.home() / ".devdroid"
    with machine_lock(root):
        path = root / "machines.json"
        saved = read_machines()
        before = dict(saved)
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
        if before != saved:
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


# Transfer tools send this module on stdin so remote registry writes use the same rules.
WRITE_LOCATION_PY = r'''
import json, sys
scope = {'__name__': 'session_registry_remote'}
exec(sys.stdin.read(), scope)
payload = json.loads(sys.argv[2])
scope['machines'](add=json.loads(sys.argv[3]))
scope['publish_location'](sys.argv[1], payload['host'], payload['kind'], payload['state'])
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
        payload = private_json(path)
    except RegistryError:
        raise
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
        return trusted_destination(payload["host"])
    # Legacy lookups preserve contents and never enroll hosts; verified permissions may be normalized.
    folder = root / "move-session" / sid
    try:
        record = private_json(folder / "record.json", {}, migrate_legacy=True)
        note = private_json(folder / "home.json", {}, migrate_legacy=True)
    except RegistryError:
        raise
    except (OSError, ValueError) as error:
        raise RegistryError("INVALID_LEGACY_LOCATION: " + str(folder)) from error
    if not isinstance(record, dict) or not isinstance(note, dict):
        raise RegistryError("INVALID_LEGACY_LOCATION: " + str(folder))
    if record and record.get("kind", record.get("provider", "claude")) == kind:
        state = record.get("state")
        if state == "away":
            if not host_ok(record.get("host")):
                raise RegistryError("INVALID_LEGACY_LOCATION: " + str(folder))
            return trusted_destination(record["host"])
        if state == "home":
            # Claude's returned visitor note overrides an older home ledger after repeated trips.
            if kind == "claude" and note.get("kind", "claude") == kind and note.get("returned"):
                home = note.get("home_host") or note.get("home", "").rpartition("@")[2]
                return trusted_destination(home)
            return trusted_destination("")
        if state not in {None, "away"}:
            raise RegistryError("Session transfer is unfinished; inspect its move ledger before messaging")
    if note.get("kind", "claude") == kind and note.get("returned"):
        home = note.get("home_host") or note.get("home", "").rpartition("@")[2]
        return trusted_destination(home)
    return None
