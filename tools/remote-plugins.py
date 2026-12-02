"""Run on the selected host over SSH; JSON requests, argv-based git/Claude calls."""
import hashlib
import glob
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile


def add_login_path():
    """Plain ssh skips the login profile, where tools such as claude are usually put on PATH."""
    try:
        login = subprocess.run(['bash', '-lc', 'printf %s "$PATH"'], stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return
    current = os.environ.get('PATH', '').split(os.pathsep)
    extra = [entry for entry in login.split(os.pathsep) if entry and entry not in current]
    os.environ['PATH'] = os.pathsep.join(current + extra)


add_login_path()


def run(*args, cwd=None, env=None, input=None):
    result = subprocess.run(args, cwd=cwd, env=env, input=input, text=True, capture_output=True, timeout=600)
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


def environment_file(contents):
    """systemd.exec EnvironmentFile values: quoting/continuations, no shell evaluation."""
    if any(c in contents for c in ('\0', '\ufeff')):
        raise ValueError('invalid service environment file encoding')
    assignments, position = {}, 0
    while position < len(contents):
        end = contents.find('\n', position)
        end = len(contents) if end < 0 else end
        header = contents[position:end]
        if header.lstrip().startswith(('#', ';')) and header.endswith('\\'):
            # systemd changed comment continuation handling in v254; never guess.
            raise ValueError('unsupported continuation in service environment file comment')
        if header.lstrip().startswith(('#', ';')) or '=' not in header:
            position = end + 1
            continue
        key, _ = header.split('=', 1)
        position += header.index('=') + 1
        value, mode, trim = [], 'start', None
        while position < len(contents):
            char = contents[position]
            position += 1
            if mode == 'single':
                if char == "'":
                    mode = 'start'
                else:
                    value.append(char)
                continue
            if mode == 'double':
                if char == '"':
                    mode = 'start'
                    continue
                if char != '\\':
                    value.append(char)
                    continue
            elif char == '\n':
                break
            elif mode == 'start':
                if char in ' \t\r':
                    continue
                if char in "'\"":
                    mode = 'single' if char == "'" else 'double'
                    continue
                mode = 'plain'
            if char == '\\':
                trim = None
                if position < len(contents):
                    escaped = contents[position]
                    position += 1
                    if escaped != '\n':
                        if mode == 'double' and escaped not in '\\"`$':
                            value.append('\\')
                        value.append(escaped)
            else:
                if char in ' \t\r':
                    if trim is None:
                        trim = len(value)
                else:
                    trim = None
                value.append(char)
        if mode == 'plain' and trim is not None:
            del value[trim:]
        if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', key.strip()):
            assignments[key.strip()] = ''.join(value)
    return assignments


def service_environment(unit):
    # User services inherit the manager's environment, rather than this SSH shell's overrides.
    env = {key:value for key, value in os.environ.items() if key not in ('ASK_SCRIPT', 'CODEX_HOME')}
    for block in [run('systemctl', '--user', 'show-environment'),
                  run('systemctl', '--user', 'show', unit, '--property=Environment', '--value')]:
        for item in shlex.split(block):
            key, separator, value = item.partition('=')
            if separator:
                env[key] = value
    # Loaded-unit properties have already resolved EnvironmentFile= quoting, the
    # optional '-' prefix and specifiers. systemctl emits one path/flag pair per line.
    declarations = run('systemctl', '--user', 'show', unit, '--property=EnvironmentFiles', '--value')
    for declaration in declarations.splitlines():
        match = re.fullmatch(r'(.+) \(ignore_errors=(yes|no)\)', declaration)
        if not match or not Path(match[1]).is_absolute():
            raise ValueError('unreadable service environment file declaration')
        pattern, optional = match[1], match[2] == 'yes'
        files = sorted(glob.glob(pattern))
        if not files and not optional:
            raise ValueError('required service environment file is unavailable')
        for name in files:
            try:
                with open(name, 'r', encoding='utf-8', newline='') as stream:
                    before = os.fstat(stream.fileno())
                    contents = stream.read(1024 * 1024 + 1)
                    after = os.fstat(stream.fileno())
            except OSError:
                if optional:
                    continue
                raise ValueError('required service environment file is unreadable') from None
            except UnicodeError:
                raise ValueError('invalid service environment file encoding') from None
            if len(contents) > 1024 * 1024 or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError('oversized or changing service environment file')
            env.update(environment_file(contents))
    for item in shlex.split(run('systemctl', '--user', 'show', unit, '--property=UnsetEnvironment', '--value')):
        key, separator, value = item.partition('=')
        if not separator or env.get(key) == value:
            env.pop(key, None)
    return env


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
            env = service_environment(unit)
        # Execute the same provider-selection entrance used by the deployed daemon
        # and doctor. This resolves a path only; ask.py and agents are never invoked.
        source = "const {resolveAsk}=require(process.argv[1]);console.log(resolveAsk(JSON.parse(require('node:fs').readFileSync(0,'utf8'))));"
        settings = {'askScript':config['askScript']} if 'askScript' in config else {}
        script = Path(run('node', '-e', source, str(checkout / 'plugins/text/engine/lib/ask.cjs'), input=json.dumps(settings), env=env)).resolve()
        if script not in providers:
            raise ValueError('resolved ask provider for ' + account + ' is not a deployed install')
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
