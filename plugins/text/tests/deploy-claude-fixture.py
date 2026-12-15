"""The deploy test's Claude updater installs actual source trees and records their paths."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

home = Path(os.environ['REMOTE_HOME'])
registry = home / '.claude/plugins'
market = Path(json.loads((registry / 'known_marketplaces.json').read_text())['devdroid']['installLocation'])
args = sys.argv[1:]
with open(os.environ['ACTION_LOG'], 'a') as stream:
    stream.write(json.dumps(['claude', args]) + '\n')
if os.environ.get('DRIFT_MARKET') and args[:2] == ['plugin', 'marketplace']:
    subprocess.run(['git', 'checkout', '--detach', os.environ['DRIFT_COMMIT']], cwd=market, check=True, capture_output=True)
if os.environ.get('DIRTY_WHEN') == args[-1]:
    Path(os.environ['DIRTY_FILE']).write_text('concurrent edit')
if os.environ.get('FAIL_MARKETPLACE') and args[:2] == ['plugin', 'marketplace']:
    sys.exit('fixture marketplace failed')
if (os.environ.get('FAIL_PLUGIN') or os.environ.get('FAIL_PLUGIN_NAME') == args[-1]) and args[:2] == ['plugin', 'install']:
    sys.exit('fixture plugin update failed')
if args[:2] == ['plugin', 'install']:
    plugin = args[-1].split('@')[0]
    if os.environ.get('SKIP_INSTALL') != plugin:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=market, text=True).strip()
        destination = registry / 'cache/devdroid' / plugin / commit
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(market / 'plugins' / plugin, destination, dirs_exist_ok=True)
        if os.environ.get('TAMPER_INSTALL') == plugin:
            (destination / 'skills/ask/scripts/ask.py').write_text('# stale or modified provider')
        installed = json.loads((registry / 'installed_plugins.json').read_text())
        installed['plugins'][args[-1]] = [{'installPath': str(destination), 'gitCommitSha': commit}]
        (registry / 'installed_plugins.json').write_text(json.dumps(installed))
if args[:2] == ['plugin', 'install']:
    settings = home / '.claude/settings.json'
    value = json.loads(settings.read_text()) if settings.exists() else {}
    value.setdefault('enabledPlugins', {})[args[-1]] = True
    settings.write_text(json.dumps(value))
print('installed')
