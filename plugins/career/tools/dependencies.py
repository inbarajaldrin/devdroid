"""Install declared plugin dependencies through the stock plugin CLI, without vendoring."""
import argparse
import json
import os
from pathlib import Path
import shutil

from integrations import run, script
from runtime import CODE, Refused


def installation_host(host=None):
    if host is None:
        if os.environ.get('CODEX_THREAD_ID') or os.environ.get('CODEX_SESSION_ID'):
            host = 'codex'
        elif os.environ.get('CLAUDE_CODE_SESSION_ID') or os.environ.get('CLAUDECODE'):
            host = 'claude'
        else:
            available = [name for name in ('claude','codex') if shutil.which(name)]
            if len(available) == 1:
                host = available[0]
    if host not in ('claude','codex'):
        raise Refused('DEPENDENCY_HOST', 'Select --host claude or --host codex for plugin installation.')
    if not shutil.which(host):
        raise Refused('DEPENDENCY_HOST', 'Install the selected plugin CLI: '+host)
    return host


def install(*, marketplace=None, host=None, runner=run):
    results = []
    entries = json.loads((CODE / 'dependencies.json').read_text())['required']
    # Preflight incubation names before making any installation changes.
    resolved = []
    for entry in entries:
        try:
            path = script(entry['env'], entry['entrance'], entry['fallback'])
        except Refused:
            if os.environ.get(entry["env"]):
                raise
            path = None
        market = entry.get('marketplace') or marketplace
        if path is None and not market:
            raise Refused('DEPENDENCY_CATALOG', 'Register a catalog containing the required plugins, then supply --marketplace. Nothing was installed.')
        resolved.append((entry, path, market))
    if any(path is None for entry,path,market in resolved):
        host = installation_host(host)
    for entry, path, market in resolved:
        if path is None:
            command = ['codex', 'plugin', 'add'] if host == 'codex' else ['claude', 'plugin', 'install']
            runner(command + [entry['plugin'] + '@' + market])
        results.append({'plugin':entry['plugin'], 'state':'available' if path else 'installed', 'path':path})
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--marketplace', help='Registered catalog containing the required plugins')
    parser.add_argument('--host', choices=('claude','codex'), help='Plugin CLI; defaults to the invoking agent')
    try:
        args = parser.parse_args()
        print(json.dumps(install(marketplace=args.marketplace, host=args.host), indent=2))
    except Refused as error:
        parser.exit(1, error.code + ': ' + str(error) + '\n')
