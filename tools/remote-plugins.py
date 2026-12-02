"""Run on the selected host over SSH; JSON requests, argv-based git/Claude calls."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tempfile


def run(*args, cwd=None, env=None):
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, timeout=600)
    if result.returncode:
        raise ValueError((result.stderr or result.stdout or 'Command failed: ' + ' '.join(args)).strip())
    return result.stdout.strip()


def state(checkout):
    return {'after': run('git', 'rev-parse', 'HEAD', cwd=checkout),
            'status': run('git', 'status', '--porcelain=v1', '--untracked-files=all', cwd=checkout)}


def clean(checkout):
    current = state(checkout)
    if current['status']:
        raise ValueError('devdroid marketplace has local changes; checkout left unchanged')
    return current


def deployed(checkout, commit):
    current = clean(checkout)
    if current['after'] != commit:
        raise ValueError('marketplace update changed the deployed commit')
    if run('git', 'rev-parse', '--abbrev-ref', 'HEAD', cwd=checkout) != 'HEAD':
        raise ValueError('marketplace update did not preserve the detached checkout')
    return current


def publish_provider(script):
    directory = Path.home() / '.devdroid/ask'
    for folder in (directory.parent, directory):
        folder.mkdir(mode=0o700, exist_ok=True)
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('automatic ask location directory must be owned by this user and not a symlink')
    record = directory / 'location.json'
    if record.exists() or record.is_symlink():
        info = record.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('automatic ask location must be an owned regular file, not a symlink')
    directory.chmod(0o700)
    fd, temporary = tempfile.mkstemp(prefix='.location-', dir=directory)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump({'version':1, 'script':str(script)}, stream)
            stream.write('\n')
        os.replace(temporary, record)
    finally:
        Path(temporary).unlink(missing_ok=True)


def verify_ask(checkout, commit, reconcile=False):
    registry = Path.home() / '.claude/plugins/installed_plugins.json'
    installed = json.loads(registry.read_text()).get('plugins', {})
    entries = installed.get('session-tools@devdroid', [])
    entries = entries if isinstance(entries, list) else [entries]
    root = Path.home() / '.devdroid/text'
    configs = [file for file in [root / 'config.json', *root.glob('accounts/*/config.json')] if file.is_file()]
    if not entries and not configs:
        return []
    expected = {}
    for record in run('git', 'ls-tree', '-rz', commit, '--', 'plugins/session-tools', cwd=checkout).split('\0'):
        if record:
            attributes, name = record.split('\t', 1)
            mode, kind, oid = attributes.split()
            if kind != 'blob':
                raise ValueError('unsupported deployed session-tools entry: ' + name)
            expected[str(Path(name).relative_to('plugins/session-tools'))] = (mode, oid)
    if 'skills/ask/scripts/ask.py' not in expected:
        raise ValueError('deployed commit has no session-tools ask provider')
    providers = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('installPath'), str):
            continue
        location = Path(entry['installPath'])
        if not location.is_absolute() or entry.get('gitCommitSha', commit) != commit:
            continue
        try:
            matches = True
            for name, (mode, oid) in expected.items():
                file = location / name
                content = os.readlink(file).encode() if mode == '120000' else file.read_bytes()
                blob = b'blob ' + str(len(content)).encode() + b'\0' + content
                if hashlib.new('sha1' if len(oid) == 40 else 'sha256', blob).hexdigest() != oid:
                    matches = False
                    break
            if matches:
                providers.append((location / 'skills/ask/scripts/ask.py').resolve())
        except OSError:
            continue
    if not providers:
        raise ValueError('no installed session-tools ask provider matches the deployed commit')
    if reconcile:
        publish_provider(providers[0])
    resolved = []
    for file in configs or [None]:
        config = json.loads(file.read_text()) if file else {}
        env = dict(os.environ)
        account = file.parent.name if file and file.parent.parent.name == 'accounts' else 'main'
        if file:
            unit = 'devdroid-text' + ('' if account == 'main' else '-' + account) + '.service'
            for item in shlex.split(run('systemctl', '--user', 'show', unit, '--property=Environment', '--value')):
                key, separator, value = item.partition('=')
                if separator:
                    env[key] = value
        # Execute the same provider-selection entrance used by the deployed daemon
        # and doctor. This resolves a path only; ask.py and agents are never invoked.
        source = "const {resolveAsk}=require(process.argv[1]);console.log(resolveAsk(JSON.parse(process.argv[2])));"
        script = Path(run('node', '-e', source, str(checkout / 'plugins/text/engine/lib/ask.cjs'), json.dumps(config), env=env)).resolve()
        if script not in providers:
            raise ValueError('resolved ask provider for ' + account + ' is not a deployed install: ' + str(script))
        resolved.append({'account':account, 'script':str(script)})
    return resolved


request = json.load(sys.stdin)
result, checkout = {'ok': False, 'completed': []}, None
try:
    registry = Path.home() / '.claude/plugins'
    checkout = Path(json.loads((registry / 'known_marketplaces.json').read_text())['devdroid']['installLocation']).expanduser().resolve()
    # A directory inside another repository is not a marketplace checkout.
    try:
        top = Path(run('git', 'rev-parse', '--show-toplevel', cwd=checkout)).resolve()
        if top != checkout:
            raise ValueError('not the repository root')
    except (ValueError, OSError) as error:
        raise ValueError('devdroid marketplace is not a git checkout: ' + str(checkout)) from error
    before = run('git', 'rev-parse', 'HEAD', cwd=checkout)
    result.update(before=before, after=before, checkout=str(checkout))
    result.update(clean(checkout))
    installed = json.loads((registry / 'installed_plugins.json').read_text()).get('plugins', {})
    plugins = [name for name in installed if name.endswith('@devdroid')]
    if request['action'] == 'update':
        commit, bundle = request['commit'], request['bundle']
        run('git', 'fetch', '--no-tags', bundle, 'HEAD', cwd=checkout)
        if run('git', 'rev-parse', 'FETCH_HEAD', cwd=checkout) != commit:
            raise ValueError('bundle HEAD differs from the deployed commit')
        clean(checkout)
        run('git', 'checkout', '--no-overwrite-ignore', '--detach', commit, cwd=checkout)
        result['after'] = commit
        run('claude', 'plugin', 'marketplace', 'update', 'devdroid')
        result.update(deployed(checkout, commit))
        for plugin in plugins:
            deployed(checkout, commit)
            run('claude', 'plugin', 'update', plugin)
            result['completed'].append(plugin)
        result.update(deployed(checkout, commit))
        result['ask'] = verify_ask(checkout, commit, reconcile=True)
        result.update(deployed(checkout, commit))
    elif request['action'] == 'verify':
        result.update(deployed(checkout, request['commit']))
        result['ask'] = verify_ask(checkout, request['commit'])
        result.update(deployed(checkout, request['commit']))
    elif request['action'] != 'inspect':
        raise ValueError('unknown plugin deployment action')
    result.update(ok=True, plugins=plugins)
except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
    result['error'] = str(error)
    if checkout is not None:
        for key, arguments in [('after', ['rev-parse', 'HEAD']),
                               ('status', ['status', '--porcelain=v1', '--untracked-files=all'])]:
            try:
                result[key] = run('git', *arguments, cwd=checkout)
            except (OSError, ValueError, subprocess.TimeoutExpired) as inspection:
                result[key] = None
                result['stateError'] = result.get('stateError', '') + str(inspection) + '\n'
print(json.dumps(result))
sys.exit(0 if result['ok'] else 1)
