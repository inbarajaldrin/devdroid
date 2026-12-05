"""Exercise the installed setup script with fake installers and the real path policy."""
import environment
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from runtime import CODE
from test_existing_workspace import harness, snapshot


@pytest.fixture
def installer(tmp_path):
    binary = tmp_path / 'bin'
    binary.mkdir()
    trace = tmp_path / 'installer.jsonl'
    shim = f'''#!{sys.executable}
import json,os,pathlib,sys
args=sys.argv[1:]
trace=pathlib.Path(os.environ['FIXTURE_INSTALL_LOG'])
def log(kind,args):
    with trace.open('a') as stream:stream.write(json.dumps({{'kind':kind,'args':args}})+'\\n')
if pathlib.Path(sys.argv[0]).name=='npm':
    log('npm',args)
elif args[:2]==['-m','venv']:
    log('venv',args)
    root=pathlib.Path(args[2])/'bin';root.mkdir(parents=True)
    python=root/'python'
    python.write_text({('#!' + sys.executable + chr(10) + 'import json,os,sys\nwith open(os.environ["FIXTURE_INSTALL_LOG"],"a") as stream:stream.write(json.dumps({"kind":"pip","args":sys.argv[1:]})+"\\n")\n')!r})
    python.chmod(0o700)
elif args and (args[0]=='-' or args[0].endswith('/runtime.py')):
    os.execv({sys.executable!r},[{sys.executable!r}]+args)
else:
    raise SystemExit('Unexpected fixture installer invocation')
'''
    for name in ('python-fixture', 'npm'):
        path = binary / name
        path.write_text(shim)
        path.chmod(0o700)
    home = tmp_path / 'home'
    home.mkdir()
    env = dict(os.environ, HOME=str(home), PATH=str(binary) + os.pathsep + os.environ['PATH'],
               CAREER_PYTHON=str(binary / 'python-fixture'), FIXTURE_INSTALL_LOG=str(trace))
    def run(root):
        return subprocess.run(['sh', str(CODE / 'scripts/setup.sh')],
                              env=dict(env, CAREER_HOME=str(root)), text=True, capture_output=True)
    def calls():
        return [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
    return run, calls


def test_installed_dependencies_and_data_only_initial_home(installer, tmp_path):
    run, calls = installer
    root = tmp_path / 'career'
    result = run(root)
    assert result.returncode == 0, result.stderr
    assert calls() == [
        {'kind':'venv', 'args':['-m', 'venv', str(root / '.venv')]},
        {'kind':'pip', 'args':['-m', 'pip', 'install', '-r', str(CODE / 'requirements.txt')]},
        {'kind':'npm', 'args':['ci', '--prefix', str(CODE / 'tools'), '--ignore-scripts', '--no-audit', '--no-fund']},
    ]
    for folder in ('resume', 'answers', 'roles', 'mods/web', 'mods/phone', 'data/postings', 'data/questions', 'data/applications', '.private'):
        assert (root / folder).is_dir()
    for name in ('tools', 'scripts', 'app', 'web', 'requirements.txt', 'settings.json', 'profile.yml', '.private/services'):
        assert not (root / name).exists()
    assert root.stat().st_mode & 0o077 == 0


def test_legacy_harness_refuses_before_any_installer_or_source_write(installer, harness):
    run, calls = installer
    before = snapshot(harness)
    result = run(harness)
    assert result.returncode != 0 and 'WORKSPACE_READ_ONLY' in result.stderr
    assert not calls() and snapshot(harness) == before


def test_linked_data_directory_refuses_without_outside_writes(installer, tmp_path):
    run, calls = installer
    root = tmp_path / 'career'
    root.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (root / '.private').symlink_to(outside, target_is_directory=True)
    result = run(root)
    assert result.returncode != 0 and 'links' in result.stderr
    assert not calls() and not list(outside.iterdir())


def test_plugin_directory_is_never_prepared_as_personal_data(installer):
    run, calls = installer
    result = run(CODE)
    assert result.returncode != 0 and 'outside the installed plugin' in result.stderr
    assert not calls()
