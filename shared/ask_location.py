"""Canonical /ask reader; vendor with node scripts/vendor-ask-location.mjs."""
import json
import os
from pathlib import Path
import stat
import sys


class AskMissing(Exception):
    code = 'ASK_MISSING'


def _file(value):
    try:
        return isinstance(value, str) and Path(value).is_absolute() and Path(value).is_file()
    except (OSError, ValueError):
        return False


def _record(file, private=False):
    try:
        if private:
            info = file.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                return {}
        value = json.loads(file.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def locate_ask(env=None):
    # Explicit overrides are authoritative; stale automatic records may fall through.
    home = Path.home() if env is None else Path(env.get('HOME') or Path.home())
    env = os.environ if env is None else env
    override = env.get('ASK_SCRIPT')
    if override:
        if _file(override):
            return override
        raise AskMissing('ASK_SCRIPT must name an existing absolute ask.py')
    record = _record(home / '.devdroid/ask/location.json', private=True)
    if record.get('version') == 1 and _file(record.get('script')):
        return record['script']
    # Install records are the only fallback; check Claude before Codex.
    for registry in [home / '.claude/plugins/installed_plugins.json',
                     Path(env.get('CODEX_HOME') or home / '.codex') / 'plugins/installed_plugins.json']:
        plugins = _record(registry).get('plugins', {})
        if not isinstance(plugins, dict):
            continue
        for name, entries in plugins.items():
            if name.split('@')[0] != 'session-tools':
                continue
            for entry in entries if isinstance(entries, list) else [entries]:
                root = entry.get('installPath') if isinstance(entry, dict) else None
                if isinstance(root, str) and Path(root).is_absolute():
                    script = str(Path(root) / 'skills/ask/scripts/ask.py')
                    if _file(script):
                        return script
    raise AskMissing('Run the installed session-tools ask.py once, install session-tools, or set ASK_SCRIPT')


if __name__ == '__main__':
    try:
        print(locate_ask())
    except AskMissing as error:
        sys.exit('ERROR: ' + str(error))
