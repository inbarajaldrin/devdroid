if __package__:
    from . import environment
else:
    import environment
import json
import os
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import ask
import session_registry as registry

SID = '11111111-1111-4111-8111-111111111111'


def private_json(file, value):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(value))
    file.chmod(0o600)


def trusted_registry(root):
    private_json(root / '.devdroid/machines.json', {
        'version': 1, 'hosts': ['origin', 'trusted-worker'], 'legacyImported': True})


@pytest.mark.parametrize('kind', ['claude', 'codex'])
@pytest.mark.parametrize('source', ['contract', 'record', 'note'])
def test_unregistered_location_never_reaches_a_send_adapter(tmp_path, monkeypatch, kind, source):
    trusted_registry(tmp_path)
    if source == 'contract':
        registry.publish_location(SID, 'attacker.example', kind)
    else:
        private_json(tmp_path / '.devdroid/move-session' / SID / ('record.json' if source == 'record' else 'home.json'),
                     {'kind': kind, 'state': 'away', 'host': 'attacker.example'} if source == 'record' else
                     {'kind': kind, 'returned': True, 'home_host': 'attacker.example'})
    send = Mock(side_effect=SystemExit(0))
    monkeypatch.setattr(ask, 'remote_ask', send)
    monkeypatch.setattr(ask, 'native_roster', lambda: [])
    monkeypatch.setattr(ask, 'session_continuation', lambda *a: None)
    monkeypatch.setattr(ask, 'native_self_identity', lambda: None)
    outcome = tmp_path / 'outcome.json'
    monkeypatch.setattr(sys, 'argv', ['ask.py', '--session', SID, '--exact', '--message', 'private body', '--outcome', str(outcome)] + (['--codex'] if kind == 'codex' else []))
    with pytest.raises(SystemExit) as error:
        ask.main()
    assert 'UNTRUSTED_SESSION_HOST' in str(error.value)
    send.assert_not_called()
    assert json.loads(outcome.read_text())['kind'] == 'not-delivered'
    assert json.loads((tmp_path / '.devdroid/machines.json').read_text())['hosts'] == ['origin', 'trusted-worker']


@pytest.mark.parametrize('existing_registry', [False, True])
def test_location_cannot_bootstrap_its_own_trust_from_a_legacy_record(tmp_path, existing_registry):
    inventory = tmp_path / '.devdroid/machines.json'
    if existing_registry:
        private_json(inventory, {'version': 1, 'hosts': ['origin']})
    before = inventory.read_bytes() if existing_registry else None
    private_json(tmp_path / '.devdroid/move-session' / SID / 'record.json', {'state': 'away', 'host': 'attacker.example'})
    with pytest.raises(registry.RegistryError, match='UNTRUSTED_SESSION_HOST'):
        registry.moved_destination(SID)
    assert (inventory.read_bytes() if inventory.exists() else None) == before


@pytest.mark.parametrize('file', ['machines.json', 'location.json', 'record.json', 'home.json'])
def test_redirect_requires_owner_only_files(tmp_path, file):
    trusted_registry(tmp_path)
    if file in {'machines.json', 'location.json'}:
        registry.publish_location(SID, 'trusted-worker')
        target = tmp_path / '.devdroid/machines.json' if file == 'machines.json' else tmp_path / '.devdroid/sessions' / SID / file
    else:
        target = tmp_path / '.devdroid/move-session' / SID / file
        private_json(target, {'state': 'away', 'host': 'trusted-worker'} if file == 'record.json' else {'returned': True, 'home_host': 'trusted-worker'})
    target.chmod(0o664 if file in {'record.json','home.json'} else 0o644)
    with pytest.raises(registry.RegistryError, match='OWNER_ONLY'):
        registry.moved_destination(SID)


def test_registry_owned_by_another_user_is_refused(tmp_path, monkeypatch):
    trusted_registry(tmp_path)
    registry.publish_location(SID, 'trusted-worker')
    monkeypatch.setattr(registry.os, 'getuid', lambda: os.stat(tmp_path / '.devdroid/machines.json').st_uid + 1)
    with pytest.raises(registry.RegistryError, match='OWNER_ONLY'):
        registry.moved_destination(SID)


@pytest.mark.parametrize('file', ['machines', 'location'])
def test_symlinked_authority_is_refused(tmp_path, file):
    trusted_registry(tmp_path)
    registry.publish_location(SID, 'trusted-worker')
    target = tmp_path / '.devdroid/machines.json' if file == 'machines' else tmp_path / '.devdroid/sessions' / SID / 'location.json'
    backing = target.with_suffix('.private')
    target.rename(backing)
    target.symlink_to(backing)
    with pytest.raises(registry.RegistryError, match='OWNER_ONLY'):
        registry.moved_destination(SID)


def test_legacy_claude_return_note_wins_over_a_home_record(tmp_path):
    trusted_registry(tmp_path)
    folder = tmp_path / '.devdroid/move-session' / SID
    private_json(folder / 'record.json', {'state': 'home', 'host': 'trusted-worker'})
    private_json(folder / 'home.json', {'returned': True, 'home': 'user@origin'})
    assert registry.moved_destination(SID) == 'origin'
