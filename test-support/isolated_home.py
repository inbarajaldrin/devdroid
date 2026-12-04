"""Import-time HOME isolation and an audit guard for real user state."""
import atexit
import json
import os
from pathlib import Path
import pwd
import sys
import tempfile

REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
WORKSPACE = Path(__file__).resolve().parents[1]
_scratch = None if os.environ.get("DEVDROID_TEST_ROOT") else tempfile.TemporaryDirectory(prefix="devdroid-tests-")
HOME = Path(_scratch.name).resolve() if _scratch else Path(os.environ["HOME"])
_homes = {
    "HOME": HOME, "USERPROFILE": HOME,
    "CODEX_HOME": HOME / ".codex", "CLAUDE_CONFIG_DIR": HOME / ".claude",
    "XDG_CONFIG_HOME": HOME / ".config", "XDG_CACHE_HOME": HOME / ".cache",
    "XDG_DATA_HOME": HOME / ".local/share", "XDG_STATE_HOME": HOME / ".local/state",
    "TEXT_HOME": HOME / ".devdroid/text", "SIGN_IN_HOME": HOME / ".devdroid/browser",
    "CAREER_HOME": HOME / ".devdroid/career", "CAPTURE_WINDOW_HOME": HOME / ".devdroid/capture-window",
}
if _scratch:
    for name, directory in _homes.items():
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.environ[name] = str(directory)
    os.environ["DEVDROID_TEST_ROOT"] = str(HOME)
    os.environ["CAPTURE_WINDOW_SETTINGS"] = str(_homes["CAPTURE_WINDOW_HOME"] / "settings.json")
    for name in ("ASK_SCRIPT", "SIGN_IN_SCRIPT", "TEXT_SCRIPT", "CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID"):
        os.environ.pop(name, None)
_support = Path(__file__).resolve().parent
os.environ["PYTHONPATH"] = str(_support) if _scratch else os.pathsep.join(filter(None, (str(_support), os.environ.get("PYTHONPATH"))))
_preload = "--require=" + json.dumps(str(_support / "home.cjs"))
if _preload not in os.environ.get("NODE_OPTIONS", ""):
    os.environ["NODE_OPTIONS"] = " ".join(filter(None, (os.environ.get("NODE_OPTIONS"), _preload)))

# Imported Python packages are code inputs; their caches must stay out of the real home.
sys.dont_write_bytecode = True
_libraries = tuple(Path(entry).resolve() for entry in sys.path if entry and ("site-packages" in entry or "lib/python" in entry))
# Ambient PYTHONPATH entries are not test dependencies. Do not search personal projects.
sys.path[:] = [entry for entry in sys.path if not entry or not Path(entry).resolve().is_relative_to(REAL_HOME)
               or Path(entry).resolve().is_relative_to(WORKSPACE)
               or any(Path(entry).resolve().is_relative_to(root) for root in _libraries)
               or Path(entry).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())]
_violations = []


def _check(file, write=False):
    if not isinstance(file, (str, bytes, os.PathLike)):
        return
    target = Path(os.fsdecode(file)).resolve()
    if not target.is_relative_to(REAL_HOME) or target.is_relative_to(WORKSPACE):
        return
    if not write and any(target.is_relative_to(root) for root in _libraries):
        return
    message = f"Test attempted to access real user state: {target}"
    _violations.append(message)
    raise AssertionError(message)


def _audit(event, args):
    if event == "open":
        _check(args[0], bool(args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)))
    elif event in {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime", "os.truncate"}:
        _check(args[0], True)
    elif event == "os.symlink":
        _check(Path(os.fsdecode(args[1])).parent / os.fsdecode(args[0]))
        _check(args[1], True)
    elif event in {"os.rename", "os.link"}:
        _check(args[0], True)
        _check(args[1], True)
    elif event in {"os.listdir", "os.scandir"}:
        _check(args[0])


sys.addaudithook(_audit)


def _finish():
    if _scratch:
        _scratch.cleanup()
    if _violations:
        print("\n".join(_violations), file=sys.stderr, flush=True)
        os._exit(1)  # atexit exceptions otherwise leave a successful exit code


atexit.register(_finish)
