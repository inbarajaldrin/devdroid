"""Shared web/phone screen contract and the joint cutover readiness gate."""
import hashlib
from pathlib import Path

import mods
from runtime import CODE, read_json

PROTOCOL = 1
BASE = CODE / 'base'
WEB = BASE / 'web'
SHELL = BASE / 'app'


def shell_hash(source=None):
    source = Path(source) if source is not None else SHELL
    paths = sorted(p for p in source.rglob('*') if p.is_file()
                   and (p.relative_to(source).parts[0] in ('Sources', 'Resources') or p.name == 'project.yml'))
    if not paths or not (source / 'project.yml').is_file():
        from runtime import Refused
        raise Refused('SHELL_SOURCE', 'Plugin native shell source is missing.')
    value = hashlib.sha256()
    for path in paths:
        value.update(path.relative_to(source).as_posix().encode() + b'\0')
        value.update(hashlib.sha256(path.read_bytes()).digest())
    return value.hexdigest()


def manifest(root, client='web'):
    return dict(protocol=PROTOCOL, shell_hash=shell_hash(), entry='/web/',
                tabs=[dict(id=k, label=v) for k, v in (
                    ('today', 'Today'), ('inbox', 'Listings'), ('questions', 'Questions'), ('applied', 'Applied'))],
                mods=mods.load(root, client))


def readiness(root, *, require_phone=True):
    """Pure local check; a successful installer receipt is required for joint cutover."""
    root = Path(root)
    expected = shell_hash()
    published = read_json(root / 'data/ota/info.json', {})
    receipt = root / '.private/phone/deploy-state.json'
    installed = read_json(receipt if receipt.exists() else root / 'data/ota/deploy_state.json', {})
    web_ready = all((WEB / name).is_file() for name in ('index.html', 'app.js', 'app.css'))
    phone_ready = (published.get('shell_hash') == expected
                   and installed.get('installed_shell_hash') == expected
                   and str(installed.get('installed_build')) == str(published.get('build'))
                   and bool(published.get('build')))
    return dict(ready=web_ready and (phone_ready or not require_phone), protocol=PROTOCOL,
                shell_hash=expected, web_ready=web_ready, phone_ready=phone_ready,
                requires_shell_install=require_phone and not phone_ready,
                shell_changed=published.get('shell_hash') != expected, shell_installed=phone_ready)
