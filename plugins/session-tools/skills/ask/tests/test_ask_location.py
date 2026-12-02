"""The discovery contract runs only against fake providers and temporary homes."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


REPO = Path(__file__).resolve().parents[5]
READERS = [
    REPO / 'plugins/session-tools/skills/ask/scripts/ask_location.py',
    REPO / 'plugins/text/engine/lib/ask_location.py',
    REPO / 'plugins/sign-in/lib/ask_location.py',
    REPO / 'plugins/career/tools/ask_location.py',
]


def write(file, value, mode=0o600):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(value))
    file.chmod(mode)
    return file


def find(reader, home, **overrides):
    env = {**os.environ, 'HOME': str(home), 'CODEX_HOME': str(home / '.codex')}
    env.pop('ASK_SCRIPT', None)
    env.update(overrides)
    return subprocess.run([sys.executable, str(reader)], env=env, text=True, capture_output=True)


def test_vendored_readers_and_node_adapters_match():
    canonical = (REPO / 'shared/ask_location.py').read_bytes()
    for file in READERS:
        assert file.read_bytes() == canonical
    adapter = (REPO / 'shared/ask-location.cjs').read_bytes()
    for file in ['plugins/text/engine/lib/ask-location.cjs', 'plugins/sign-in/lib/ask-location.cjs']:
        assert (REPO / file).read_bytes() == adapter


@pytest.mark.parametrize('reader', READERS, ids=lambda p: p.parts[-4])
def test_override_publication_and_both_registries_in_order(reader, tmp_path):
    override = write(tmp_path / 'override ask.py', {})
    published = write(tmp_path / 'published ask.py', {})
    installed = tmp_path / 'installed'
    registered = write(installed / 'skills/ask/scripts/ask.py', {})
    location = write(tmp_path / '.devdroid/ask/location.json', {'version': 1, 'script': str(published)})
    registry = write(tmp_path / '.claude/plugins/installed_plugins.json',
                     {'plugins': {'session-tools@fixture': [{'installPath': str(installed)}]}})
    assert find(reader, tmp_path, ASK_SCRIPT=str(override)).stdout.strip() == str(override)
    assert find(reader, tmp_path).stdout.strip() == str(published)
    bad = find(reader, tmp_path, ASK_SCRIPT='relative.py')
    assert bad.returncode != 0 and 'ASK_SCRIPT' in bad.stderr
    published.unlink()
    assert find(reader, tmp_path).stdout.strip() == str(registered)
    registry.unlink()
    write(tmp_path / '.codex/plugins/installed_plugins.json',
          {'plugins': {'session-tools@fixture': {'installPath': str(installed)}}})
    assert find(reader, tmp_path).stdout.strip() == str(registered)
    location.unlink()
    assert find(reader, tmp_path).stdout.strip() == str(registered)


@pytest.mark.parametrize('value', [None, [], {'version': 2, 'script': '/missing'},
                                 {'version': 1, 'script': []}, {'version': 1, 'script': 'relative.py'}])
def test_bad_publication_and_registry_shapes_refuse_without_tracebacks(value, tmp_path):
    write(tmp_path / '.devdroid/ask/location.json', value)
    write(tmp_path / '.claude/plugins/installed_plugins.json', value)
    result = find(READERS[0], tmp_path)
    assert result.returncode == 1 and result.stderr.startswith('ERROR: ')
    assert 'Traceback' not in result.stderr


def test_bad_json_and_unsafe_publications_fall_through_to_registry(tmp_path):
    installed = tmp_path / 'provider'
    provider = write(installed / 'skills/ask/scripts/ask.py', {})
    other = write(tmp_path / 'other.py', {})
    registry = write(tmp_path / '.claude/plugins/installed_plugins.json',
                     {'plugins': {'session-tools@fixture': [{'installPath': str(installed)}]}})
    location = write(tmp_path / '.devdroid/ask/location.json', {'version': 1, 'script': str(other)}, 0o666)
    assert find(READERS[0], tmp_path).stdout.strip() == str(provider)
    location.unlink()
    target = write(tmp_path / 'redirect.json', {'version': 1, 'script': str(other)})
    location.symlink_to(target)
    assert find(READERS[0], tmp_path).stdout.strip() == str(provider)
    location.unlink()
    location.write_text('{broken')
    assert find(READERS[0], tmp_path).stdout.strip() == str(provider)
    registry.write_text('{broken')
    result = find(READERS[0], tmp_path)
    assert result.returncode == 1 and 'Traceback' not in result.stderr


def test_ask_publishes_itself_atomically_with_private_modes(tmp_path):
    script = READERS[0].with_name('ask.py')
    env = {**os.environ, 'HOME': str(tmp_path)}
    location = tmp_path / '.devdroid/ask/location.json'
    for _ in range(2):
        result = subprocess.run([sys.executable, str(script), '--help'], env=env, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(location.read_text()) == {'version': 1, 'script': str(script.resolve())}
        assert location.stat().st_mode & 0o777 == 0o600
        assert location.parent.stat().st_mode & 0o777 == 0o700
        assert list(location.parent.iterdir()) == [location]


def test_publication_refuses_a_symlink_directory(tmp_path):
    outside = tmp_path / 'outside'
    outside.mkdir()
    (tmp_path / '.devdroid').mkdir()
    (tmp_path / '.devdroid/ask').symlink_to(outside, target_is_directory=True)
    result = subprocess.run([sys.executable, str(READERS[0].with_name('ask.py')), '--help'],
                            env={**os.environ, 'HOME': str(tmp_path)}, text=True, capture_output=True)
    assert result.returncode != 0 and 'ERROR:' in result.stderr
    assert list(outside.iterdir()) == []
