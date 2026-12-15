"""Run on the selected host over SSH, or on this machine for local-update; JSON requests, argv-based git/Claude calls."""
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


def deployed(checkout, commit, detached=True):
    current = clean(checkout)
    if current['after'] != commit:
        raise ValueError('marketplace update changed the deployed commit')
    if detached and run('git', 'rev-parse', '--abbrev-ref', 'HEAD', cwd=checkout) != 'HEAD':
        raise ValueError('marketplace update did not preserve the detached checkout')
    return current


def plugin_files(checkout, commit, plugin):
    catalog = json.loads((checkout / '.claude-plugin/marketplace.json').read_text())
    source = next(p['source'] for p in catalog['plugins'] if p['name'] == plugin.split('@')[0])
    if not isinstance(source, str) or not source.startswith('./'):
        raise ValueError('deployed plugin must have a repository-local source: ' + plugin)
    prefix = str(Path(source)).rstrip('/') + '/'
    expected = {}
    for record in run('git', 'ls-tree', '-rz', commit, '--', source, cwd=checkout).split('\0'):
        if record:
            attributes, name = record.split('\t', 1)
            mode, kind, oid = attributes.split()
            if kind != 'blob' or not name.startswith(prefix):
                raise ValueError('unsupported deployed plugin entry: ' + name)
            expected[name[len(prefix):]] = (mode, oid)
    if '.claude-plugin/plugin.json' not in expected:
        raise ValueError('deployed plugin has no manifest: ' + plugin)
    return expected


def verify_plugin(location, expected, plugin):
    location = Path(location)
    if not location.is_absolute():
        raise ValueError('installed plugin path must be absolute: ' + plugin)
    for name, (mode, oid) in expected.items():
        file = location / name
        if file.is_symlink() != (mode == '120000') or mode != '120000' and bool(file.stat().st_mode & 0o111) != (mode == '100755'):
            raise ValueError('installed plugin file type or executable mode differs: ' + plugin + '/' + name)
        content = os.readlink(file).encode() if mode == '120000' else file.read_bytes()
        blob = b'blob ' + str(len(content)).encode() + b'\0' + content
        if hashlib.new('sha1' if len(oid) == 40 else 'sha256', blob).hexdigest() != oid:
            raise ValueError('installed plugin differs from deployed content: ' + plugin + '/' + name)
    actual = set()
    for folder, directories, files in os.walk(location):
        directories[:] = [name for name in directories if name not in ('node_modules', '__pycache__', '.pytest_cache', '.git')]
        actual.update(str((Path(folder) / name).relative_to(location)) for name in files if name != '.DS_Store')
    extra = sorted(actual - expected.keys())
    if extra:
        raise ValueError('installed plugin contains undeployed files: ' + plugin + ': ' + ', '.join(extra[:5]) + (' and more' if len(extra) > 5 else ''))


def required_plugins(checkout, installed):
    """devdroid plugins that installed ones declare as dependencies but are not installed."""
    names = {name.split('@')[0] for name in installed}
    missing = []
    for name in sorted(names):
        manifest = checkout / 'plugins' / name / '.claude-plugin' / 'plugin.json'
        if not manifest.exists():
            continue
        for dependency in json.loads(manifest.read_text()).get('dependencies') or []:
            dependency = dependency if isinstance(dependency, str) else dependency.get('name', '')
            dependency = dependency.split('@')[0]
            if dependency and dependency not in names and (checkout / 'plugins' / dependency).is_dir() and dependency + '@devdroid' not in missing:
                missing.append(dependency + '@devdroid')
    return missing


def reinstall_plugin(registry, checkout, commit, plugin, check):
    entries = json.loads((registry / 'installed_plugins.json').read_text())['plugins'][plugin]
    entries = entries if isinstance(entries, list) else [entries]
    expected = plugin_files(checkout, commit, plugin)
    for entry in entries:
        scope = entry.get('scope', 'user')
        if scope not in ('user', 'project', 'local'):
            raise ValueError('deploy cannot reinstall a policy-managed plugin: ' + plugin)
        project = Path(entry['projectPath']) if scope != 'user' else checkout
        settings = registry.parent / 'settings.json' if scope == 'user' else project / '.claude' / ('settings.local.json' if scope == 'local' else 'settings.json')
        before = json.loads(settings.read_text()) if settings.exists() else {}
        enabled = before.get('enabledPlugins', {})
        try:
            check()
            # Unlike update, install refreshes a same-version cache. It also
            # enables the plugin, so restore this scope's exact setting below.
            run('claude', 'plugin', 'install', '--scope', scope, plugin, cwd=project)
        finally:
            current = json.loads(settings.read_text()) if settings.exists() else {}
            flags = current.setdefault('enabledPlugins', {})
            if plugin in enabled:
                flags[plugin] = enabled[plugin]
            else:
                flags.pop(plugin, None)
            if not flags and 'enabledPlugins' not in before:
                current.pop('enabledPlugins', None)
            if current != (json.loads(settings.read_text()) if settings.exists() else {}):
                settings.parent.mkdir(parents=True, exist_ok=True)
                fd, temporary = tempfile.mkstemp(prefix='.deploy-settings-', dir=settings.parent)
                try:
                    with os.fdopen(fd, 'w') as stream:
                        json.dump(current, stream, indent=2);stream.write('\n')
                    os.replace(temporary, settings)
                finally:
                    Path(temporary).unlink(missing_ok=True)
        check()
        installed = json.loads((registry / 'installed_plugins.json').read_text())['plugins'][plugin]
        installed = installed if isinstance(installed, list) else [installed]
        found = [row for row in installed if row.get('scope', 'user') == scope and (scope == 'user' or row.get('projectPath') == str(project))]
        if not found:
            raise ValueError('reinstall lost plugin scope: ' + plugin + ' ' + scope)
        for row in found:
            verify_plugin(row['installPath'], expected, plugin)


def migrate_docs(registry, checkout, commit, plugins, check):
    """Replace legacy docs in each scope after verifying its platform plugins."""
    legacy = 'docs@devdroid'
    if legacy not in plugins:
        return []
    targets = {'darwin': ['apple-docs'], 'win32': ['windows-docs'],
               'linux': ['apple-docs', 'windows-docs']}.get(sys.platform)
    if targets is None:
        raise ValueError('docs migration supports macOS, Windows and Linux')
    installed = json.loads((registry / 'installed_plugins.json').read_text())['plugins']
    entries = installed[legacy]
    entries = entries if isinstance(entries, list) else [entries]
    completed = []
    for entry in entries:
        scope = entry.get('scope', 'user')
        if scope not in ('user', 'project', 'local'):
            raise ValueError('docs is policy-managed; ask your administrator to replace it')
        project = Path(entry['projectPath']) if scope != 'user' else checkout
        settings = registry.parent / 'settings.json' if scope == 'user' else project / '.claude' / ('settings.local.json' if scope == 'local' else 'settings.json')
        flags = json.loads(settings.read_text()).get('enabledPlugins', {}) if settings.exists() else {}
        for name in targets:
            plugin = name + '@devdroid'
            expected = plugin_files(checkout, commit, plugin)
            current = json.loads((registry / 'installed_plugins.json').read_text())['plugins'].get(plugin, [])
            current = current if isinstance(current, list) else [current]
            same_scope = lambda row: row.get('scope', 'user') == scope and (scope == 'user' or row.get('projectPath') == str(project))
            existing = [row for row in current if same_scope(row)]
            check()
            if existing:
                reinstall_plugin(registry, checkout, commit, plugin, check)
            else:
                run('claude', 'plugin', 'install', '--scope', scope, plugin, cwd=project)
                if flags.get(legacy) is False:
                    run('claude', 'plugin', 'disable', '--scope', scope, plugin, cwd=project)
            current = json.loads((registry / 'installed_plugins.json').read_text())['plugins'].get(plugin, [])
            current = current if isinstance(current, list) else [current]
            rows = [row for row in current if same_scope(row)]
            if not rows:
                raise ValueError('replacement plugin is missing from the original docs scope: ' + plugin)
            for row in rows:
                verify_plugin(row['installPath'], expected, plugin)
            check()
            if plugin not in plugins:
                plugins.append(plugin)
            if plugin not in completed:
                completed.append(plugin)
        run('claude', 'plugin', 'uninstall', '--scope', scope, legacy, cwd=project)
        check()
    plugins.remove(legacy)
    return completed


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
    locations = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('installPath'), str):
            continue
        location = Path(entry['installPath'])
        if not location.is_absolute() or entry.get('gitCommitSha', commit) != commit:
            continue
        locations.append(location)
    # A directory marketplace loads its plugins in place, so the running /ask is the checkout's own copy.
    known = json.loads((registry.parent / 'known_marketplaces.json').read_text()) if (registry.parent / 'known_marketplaces.json').exists() else {}
    if entries and known.get('devdroid', {}).get('source', {}).get('source') == 'directory':
        locations.append(checkout / 'plugins' / 'session-tools')
    for location in locations:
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
    registry = Path(os.environ.get('CLAUDE_CONFIG_DIR', str(Path.home() / '.claude'))) / 'plugins'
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
    if request['action'] in ('update', 'local-update'):
        commit, bundle = request['commit'], request['bundle']
        own_source = request['action'] == 'local-update' and checkout == Path(request['source']).resolve()
        if not own_source:
            run('git', 'fetch', '--no-tags', bundle, 'HEAD', cwd=checkout)
            if run('git', 'rev-parse', 'FETCH_HEAD', cwd=checkout) != commit:
                raise ValueError('bundle HEAD differs from the deployed commit')
            clean(checkout)
            run('git', 'checkout', '--no-overwrite-ignore', '--detach', commit, cwd=checkout)
        result['after'] = commit
        check = lambda: deployed(checkout, commit, detached=not own_source)
        check()
        run('claude', 'plugin', 'marketplace', 'update', 'devdroid')
        result.update(check())
        result['completed'].extend(migrate_docs(registry, checkout, commit, plugins, check))
        # Plugins that installed ones depend on, such as the devdroid core, are installed when missing.
        for plugin in required_plugins(checkout, plugins):
            run('claude', 'plugin', 'install', '--scope', 'user', plugin, cwd=checkout)
            plugins.append(plugin)
            result['completed'].append(plugin)
        source = json.loads((registry / 'known_marketplaces.json').read_text())['devdroid'].get('source', {})
        for plugin in [p for p in plugins if p not in result['completed']]:
            # A directory marketplace loads its plugins in place from this checkout, which is
            # already at the deployed commit; only copied installs need refreshing.
            if source.get('source') != 'directory':
                reinstall_plugin(registry, checkout, commit, plugin, check)
            result['completed'].append(plugin)
        result.update(check())
        result['ask'] = verify_ask(checkout, commit, reconcile=True) if request['action'] == 'update' else []
        result.update(check())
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
