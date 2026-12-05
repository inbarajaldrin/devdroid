"""Private workspace paths and atomic local persistence."""
from __future__ import annotations

import contextlib
import contextvars
import fcntl
import json
import os
import re
import shutil
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

CODE = Path(__file__).resolve().parent.parent
WORKSPACE_CONFIG = Path.home() / ".devdroid/career-workspace.json"
WRITER_CONFIG = Path.home() / ".devdroid/career-writers.json"
_WRITE_SNAPSHOTS = contextvars.ContextVar('career_write_snapshots', default=())
SNAPSHOT_MAX_BYTES = 256 * 1024 * 1024
SNAPSHOT_MAX_ENTRIES = 20_000
_SNAPSHOT_LOCKS = frozenset(('.workflow.lock', '.lock'))


def workspace_home():
    if os.environ.get("CAREER_HOME"):
        return Path(os.environ["CAREER_HOME"]).expanduser().resolve()
    try:
        selected = json.loads(WORKSPACE_CONFIG.read_text())
    except FileNotFoundError:
        return (Path.home() / ".devdroid/career").resolve()
    if (not isinstance(selected, dict) or selected.get("version") != 1 or
            not isinstance(selected.get("workspace"), str) or not Path(selected["workspace"]).is_absolute()):
        raise ValueError("Invalid career-workspace.json; choose a workspace through setup.py.")
    return Path(selected["workspace"]).resolve()


HOME = workspace_home()
PERSON_BY = ("phone", "web", "terminal-person")

# Validation for saved settings, shared by chat and Questions; no setup interview.
SETTING_OPTIONS = {
    "resume_mode": ("one resume", "tailored per application"),
    "review_min_words": None,
    "account": None, "coordinator": None,
    "resume": None, "resume_pdf": None, "drafter": None, "reviewer": None,
    "scheduled_scans": ("Enabled", "Disabled"),
    "notifications": ("Enabled", "Disabled"),
    "recipes": ("Enabled", "Disabled"),
    "application_assistance": ("Enabled", "Disabled"),
    "live_browser_writes": ("Enabled", "Disabled"),
    "remote_access": ("Local only", "Private mesh", "Public HTTPS"),
    "apple_team_id": None, "bundle_id_prefix": None, "phone_device": None,
    "ota_base": None,
}

class Refused(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def write_text(path, text):
    path = Path(path)
    assert_writable(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".career-")
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def slug(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,200}", value):
        raise Refused("BAD_ID", "Use a posting or question id from the inbox.")
    return value


@contextlib.contextmanager
def locked(root, *, blocking=True):
    root = Path(root)
    assert_writable(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / ".workflow.lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError as error:
            raise Refused("BUSY", "An application operation is running; retry after it finishes.") from error
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def company_url(url):
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise Refused("COMPANY_SITE_REQUIRED", "Choose an HTTPS application on a company career site.")
    return host


def harness_root(path):
    """Recognize either the Career folder or a path inside its live harness."""
    path = Path(path).expanduser().resolve()
    for parent in (path, *path.parents):
        if (parent / "harness/data/postings").is_dir():
            return parent
    return None


def assert_writable(path):
    root = harness_root(path)
    if root and root not in _WRITE_SNAPSHOTS.get() and not writer_enabled(root):
        raise Refused("WORKSPACE_READ_ONLY", "This harness is read-only through /jobs until its explicit switch-over action.")


@contextlib.contextmanager
def writable_snapshot(root, *, max_bytes=SNAPSHOT_MAX_BYTES, max_entries=SNAPSHOT_MAX_ENTRIES):
    """Stage decisions in an isolated copy with the same layout, never a writer grant.

    The source must already be writable. Only the newly created temporary root is
    authorized in this execution context; registry entries and source files are
    untouched. Symlinks are materialized so writes cannot follow them to source.
    Absolute artifact paths retain their normal workspace-boundary refusal.
    All extension inputs are retained. Oversized trees are refused before copying;
    the same byte and entry limits also apply if the source grows during copying.
    """
    root = Path(root).expanduser().resolve()
    material_root(root)  # Validate the selected workspace entrance.
    source = harness_root(root) or root
    assert_writable(source)
    measure_snapshot(source, max_bytes=max_bytes, max_entries=max_entries)
    copied_bytes, copied_entries = 0, 1

    def bounded_entries(folder, names):
        nonlocal copied_entries
        ignored = _SNAPSHOT_LOCKS.intersection(names)
        copied_entries += len(names) - len(ignored)
        if copied_entries > max_entries:
            raise Refused('SNAPSHOT_BUDGET', f'Snapshot exceeds {max_entries} entries; review its scope before approving.')
        return ignored

    def bounded_copy(source_file, target_file):
        nonlocal copied_bytes
        with open(source_file, 'rb') as incoming, open(target_file, 'wb') as outgoing:
            while chunk := incoming.read(min(1024 * 1024, max_bytes - copied_bytes + 1)):
                if copied_bytes + len(chunk) > max_bytes:
                    raise Refused('SNAPSHOT_BUDGET', f'Snapshot exceeds {max_bytes} bytes; review its scope before approving.')
                outgoing.write(chunk)
                copied_bytes += len(chunk)
        shutil.copystat(source_file, target_file)
        return target_file

    with tempfile.TemporaryDirectory(prefix='career-review-') as directory:
        staged = Path(directory).resolve() / 'workspace'
        try:
            shutil.copytree(source, staged, symlinks=False, ignore=bounded_entries, copy_function=bounded_copy)
        except (OSError, shutil.Error, RecursionError) as error:
            raise Refused('WORKSPACE_SNAPSHOT', 'Cannot build an isolated workspace copy; source decisions remain unchanged.') from error
        token = _WRITE_SNAPSHOTS.set((*_WRITE_SNAPSHOTS.get(), staged))
        try:
            yield staged
        finally:
            _WRITE_SNAPSHOTS.reset(token)


def measure_snapshot(root, *, max_bytes=SNAPSHOT_MAX_BYTES, max_entries=SNAPSHOT_MAX_ENTRIES):
    """Read metadata only; refuse oversized, cyclic or non-file inputs without copying.

    Counts include all workspace inputs, even hidden trees and materialized
    symlinks. Only the workflow lock filenames are excluded. Limits are capacity
    guards, not a claim about acceptable real-workspace approval latency.
    """
    if type(max_bytes) is not int or max_bytes < 1 or type(max_entries) is not int or max_entries < 1:
        raise Refused('SNAPSHOT_BUDGET', 'Snapshot byte and entry limits must be positive integers.')
    root = Path(root).expanduser().resolve()
    material_root(root)
    source = harness_root(root) or root
    entries, size = 0, 0

    def visit(path, ancestors):
        nonlocal entries, size
        metadata = path.stat()
        entries += 1
        if entries > max_entries:
            raise Refused('SNAPSHOT_BUDGET', f'Snapshot exceeds {max_entries} entries at {path.relative_to(source)}; review its scope before approving.')
        if stat.S_ISREG(metadata.st_mode):
            size += metadata.st_size
            if size > max_bytes:
                raise Refused('SNAPSHOT_BUDGET', f'Snapshot exceeds {max_bytes} bytes at {path.relative_to(source)}; review its scope before approving.')
        elif stat.S_ISDIR(metadata.st_mode):
            identity = (metadata.st_dev, metadata.st_ino)
            if identity in ancestors:
                raise Refused('WORKSPACE_SNAPSHOT', 'A directory link cycles through snapshot inputs; review its scope before approving.')
            with os.scandir(path) as children:
                for child in children:
                    if child.name not in _SNAPSHOT_LOCKS:
                        visit(path / child.name, ancestors | {identity})
        else:
            raise Refused('WORKSPACE_SNAPSHOT', f'Snapshot input is not a regular file or directory: {path.relative_to(source)}')

    try:
        visit(source, set())
    except (OSError, RecursionError) as error:
        raise Refused('WORKSPACE_SNAPSHOT', 'Cannot measure all snapshot inputs; source decisions remain unchanged.') from error
    return {'source': str(source), 'entries': entries, 'bytes': size,
            'max_entries': max_entries, 'max_bytes': max_bytes}


def writer_enabled(root):
    try:
        data = read_json(WRITER_CONFIG, {'version': 1, 'workspaces': {}})
        if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('workspaces'), dict):
            raise ValueError('Invalid writer registry')
        entry = data['workspaces'].get(str(Path(root).resolve()), {})
        if not isinstance(entry, dict):
            raise ValueError('Invalid writer entry')
        return entry.get('writer') == 'career'
    except (OSError, ValueError) as error:
        raise Refused('WRITER_CONFIG', 'Unreadable writer registry; restore it before making workspace changes.') from error


def material_root(root):
    """The folder containing profile.yml, settings.json and data/."""
    root = Path(root).expanduser().resolve()
    harness = harness_root(root)
    if harness:
        if root not in (harness, harness / 'harness'):
            raise Refused('WORKSPACE_ROOT', 'Choose the Career folder or its harness folder.')
        return harness / 'harness'
    return root
