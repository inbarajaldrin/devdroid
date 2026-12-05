"""Private workspace paths and atomic local persistence."""
from __future__ import annotations

import contextlib
import argparse
import fcntl
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

CODE = Path(__file__).resolve().parent.parent
WORKSPACE_CONFIG = Path.home() / ".devdroid/career-workspace.json"
WRITER_CONFIG = Path.home() / ".devdroid/career-writers.json"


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
    # A legacy pointer is an importer input, never an in-place release home.
    return (Path.home() / ".devdroid/career").resolve()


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
    path = Path(path).expanduser().absolute()
    for parent in (path, *path.parents):
        if (parent / "harness/data/postings").is_dir():
            return parent.resolve()
    resolved = path.resolve()
    if resolved != path:
        for parent in (resolved, *resolved.parents):
            if (parent / 'harness/data/postings').is_dir():
                return parent
    return None


def assert_writable(path):
    standard = (Path.home() / '.devdroid/career').resolve()
    if Path(path).expanduser().resolve().is_relative_to(standard) and (standard / '.private/migration-hold.json').exists():
        raise Refused('MIGRATION_RECOVERY', 'Migration rollback is unproven; reconcile the private migration receipt before writing.')
    if Path(path).expanduser().resolve().is_relative_to(standard) and any(
            (standard / name).is_dir() for name in ('tools', 'scripts', 'app', 'web', 'prompts')):
        raise Refused('MIGRATION_REQUIRED', 'Import the legacy default home before writing; plugin code belongs in its installation.')
    root = harness_root(path)
    if root and not Path(path).expanduser().resolve().is_relative_to(root):
        raise Refused('WORKSPACE_PATH', 'Workspace writes must not follow links outside the selected folder.')
    if root and not writer_enabled(root):
        raise Refused("WORKSPACE_READ_ONLY", "This harness is read-only through /jobs and can only be imported into ~/.devdroid/career.")




def writer_enabled(root):
    """Legacy harnesses are importer sources; writer registries cannot enable them."""
    return False


def material_root(root):
    """The folder containing profile.yml, settings.json and data/."""
    root = Path(root).expanduser().resolve()
    harness = harness_root(root)
    if harness:
        if root not in (harness, harness / 'harness'):
            raise Refused('WORKSPACE_ROOT', 'Choose the Career folder or its harness folder.')
        return harness / 'harness'
    return root


def main(argv=None):
    """Public storage-policy entrance for callers outside Python."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--require-writer', type=Path, nargs='?', const=HOME)
    mode.add_argument('--workspace-paths', type=Path, nargs='?', const=HOME)
    args = parser.parse_args(argv)
    target = args.require_writer if args.require_writer is not None else args.workspace_paths
    if args.require_writer is not None:
        assert_writable(target)
    harness = harness_root(target)
    workspace = material_root(harness or target)
    read_only = bool(harness and not writer_enabled(harness))
    print(json.dumps({'ok': True, 'workspace': str(workspace),
                      'workspace_root': str(harness or workspace),
                      'layout': 'harness' if harness else 'career',
                      'read_only': read_only, 'writer_decision_required': read_only,
                      'applications': str(harness / 'applications' if harness else workspace / 'data/applications')}))
    return 0


if __name__ == '__main__':
    import sys
    try:
        sys.exit(main())
    except Refused as error:
        print(json.dumps({'ok': False, 'code': error.code, 'error': str(error)}), file=sys.stderr)
        sys.exit(1)
