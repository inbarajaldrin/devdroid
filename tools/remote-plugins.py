"""Run on the selected host over SSH; JSON requests, argv-based git/Claude calls."""
import json
from pathlib import Path
import subprocess
import sys


def run(*args, cwd=None):
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, timeout=600)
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
    elif request['action'] != 'inspect':
        raise ValueError('unknown plugin deployment action')
    result.update(ok=True, plugins=plugins)
except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
    result['error'] = str(error)
    if checkout is not None:
        try:
            result.update(state(checkout))
        except (OSError, ValueError, subprocess.TimeoutExpired) as inspection:
            result['stateError'] = str(inspection)
print(json.dumps(result))
sys.exit(0 if result['ok'] else 1)
