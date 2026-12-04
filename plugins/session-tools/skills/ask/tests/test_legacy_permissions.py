"""Files created by the published move writer under its normal umask remain usable."""
if __package__:
    from . import environment
else:
    import environment
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import session_registry as registry

SID = '11111111-1111-4111-8111-111111111111'


def old_writer(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    previous = os.umask(0o022)
    try:
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(record, indent=2) + '\n')
        tmp.replace(path)
    finally:
        os.umask(previous)
    assert path.stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize('kind', ['claude', 'codex'])
@pytest.mark.parametrize('file', ['record.json', 'home.json'])
def test_lookup_migrates_verified_old_writer_permissions(tmp_path, kind, file):
    registry.machines(add=['worker'])
    path = tmp_path / '.devdroid/move-session' / SID / file
    old_writer(path, {'kind':kind, 'state':'away', 'host':'worker'} if file == 'record.json'
               else {'kind':kind, 'returned':True, 'home_host':'worker'})
    before = path.read_bytes()
    assert registry.moved_destination(SID, kind) == 'worker'
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_bytes() == before


def test_inventory_migrates_old_writer_without_losing_hosts(tmp_path):
    path = tmp_path / '.devdroid/move-session' / SID / 'record.json'
    old_writer(path, {'host':'old-worker'})
    assert registry.machines(add=['new-worker'])['hosts'] == ['new-worker','old-worker']
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('mode', [0o664, 0o646, 0o666])
def test_writable_legacy_files_are_rejected_without_permission_repair(tmp_path, mode):
    registry.machines(add=['worker'])
    path = tmp_path / '.devdroid/move-session' / SID / 'record.json'
    old_writer(path, {'state':'away','host':'worker'})
    path.chmod(mode)
    with pytest.raises(registry.RegistryError, match='OWNER_ONLY'):
        registry.moved_destination(SID)
    assert path.stat().st_mode & 0o777 == mode


def test_wrong_owner_and_symlinks_cannot_be_migrated(tmp_path, monkeypatch):
    path = tmp_path / '.devdroid/move-session' / SID / 'record.json'
    old_writer(path, {'host':'worker'})
    with monkeypatch.context() as mock:
        mock.setattr(registry.os,'getuid',lambda:path.stat().st_uid + 1)
        with pytest.raises(registry.RegistryError, match='OWNER_ONLY'):
            registry.machines(add=['worker'])
    assert path.stat().st_mode & 0o777 == 0o644
    backing = path.with_suffix('.kept')
    path.rename(backing)
    path.symlink_to(backing)
    with pytest.raises(registry.RegistryError, match='OWNER_ONLY'):
        registry.machines(add=['worker'])
    assert backing.stat().st_mode & 0o777 == 0o644
