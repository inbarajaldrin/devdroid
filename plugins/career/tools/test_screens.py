"""Declarative extensions and the local joint-client cutover protocol."""
if __package__:
    from . import environment
else:
    import environment

import json
import shutil
import pytest
import mods
import screens
from runtime import Refused, write_json
from test_workflow import system, api


def test_mods_are_retained_and_incompatible_entries_are_flagged(tmp_path):
    source = json.loads((screens.BASE.parent / 'tools/fixtures/mod-v1.json').read_text())
    path = tmp_path / 'mods/web/example.json'
    write_json(path, source)
    old = tmp_path / 'mods/web/old.json'
    write_json(old, dict(api_version=99, id='old'))
    before = old.read_bytes()
    result = mods.load(tmp_path)
    assert result['enabled'] == [source]
    assert len(result['disabled']) == 1 and 'Incompatible' in result['disabled'][0]['reason']
    assert old.read_bytes() == before
    assert mods.load(tmp_path, 'phone')['enabled'] == [source]
    source['enabled'] = False
    write_json(path, source)
    assert not mods.load(tmp_path)['enabled']


@pytest.mark.parametrize('change', [dict(actions=[dict(id='bad', label='Bad', href='javascript:alert(1)')]),
    dict(columns=[dict(id='bad', label='Bad', field='__proto__')]), dict(grouping={'field': 'secret'}),
    dict(api_version=True), dict(panels=[dict(id='bad', label='Bad', text='<script>safe text</script>', code='evil')])])
def test_invalid_extensions_are_disabled_without_touching_them(tmp_path, change):
    path = tmp_path / 'mods/web/bad.json'
    write_json(path, {**dict(api_version=1, id='bad'), **change})
    original = path.read_bytes()
    result = mods.load(tmp_path)
    assert not result['enabled'] and len(result['disabled']) == 1
    assert path.read_bytes() == original


def test_mod_symlinks_cannot_read_outside_workspace(tmp_path):
    outside = tmp_path / 'outside.json'; outside.write_text('{"private":"fixture"}')
    directory = tmp_path / 'mods/web'; directory.mkdir(parents=True)
    (directory / 'leak.json').symlink_to(outside)
    result = mods.load(tmp_path)
    assert not result['enabled'] and 'private' not in json.dumps(result)
    with pytest.raises(Refused): mods.load(tmp_path, 'other')


def test_hash_ignores_user_data_web_and_mods_but_changes_with_shell(tmp_path):
    source = tmp_path / 'shell'; shutil.copytree(screens.SHELL, source)
    initial = screens.shell_hash(source)
    write_json(tmp_path / 'mods/web/mod.json', {'api_version': 1})
    assert screens.shell_hash(source) == initial
    (source / 'project.yml').write_text((source / 'project.yml').read_text() + '\n# fixture\n')
    assert screens.shell_hash(source) != initial


def test_joint_switch_waits_for_matching_installed_shell_receipt(tmp_path):
    state = screens.readiness(tmp_path)
    assert state['web_ready'] and not state['ready'] and state['requires_shell_install']
    published = dict(build='3', shell_hash=state['shell_hash'])
    write_json(tmp_path / 'data/ota/info.json', published)
    assert not screens.readiness(tmp_path)['ready']
    write_json(tmp_path / '.private/phone/deploy-state.json', dict(installed_build=3, installed_shell_hash=state['shell_hash']))
    assert screens.readiness(tmp_path)['ready']
    published['build'] = '4'; write_json(tmp_path / 'data/ota/info.json', published)
    assert not screens.readiness(tmp_path)['ready']
    assert screens.readiness(tmp_path, require_phone=False)['ready']


def test_private_receipt_wins_over_legacy_receipt_and_handover_can_read_legacy(tmp_path):
    expected = screens.shell_hash()
    write_json(tmp_path / 'data/ota/info.json', dict(build='2', shell_hash=expected))
    write_json(tmp_path / 'data/ota/deploy_state.json', dict(installed_build=2, installed_shell_hash=expected))
    assert screens.readiness(tmp_path)['phone_ready']
    write_json(tmp_path / '.private/phone/deploy-state.json', dict(installed_build=1, installed_shell_hash='old'))
    assert not screens.readiness(tmp_path)['phone_ready']


def test_authenticated_screen_contract_shared_by_both_api_mounts(system, api):
    for endpoint in ('/screens', '/mods', '/screens/readiness'):
        assert api('GET', endpoint, token='wrong')[0] == 401
        assert api('GET', endpoint)[0] == 200
    web = api('GET', '/screens')[1]
    phone = api('GET', '/screens?client=phone')[1]
    assert web == phone and web['protocol'] == 1
    assert api('GET', '/screens?client=other')[0] == 409


def test_client_refresh_stamp_includes_changed_mods(system, api):
    before = api('GET', '/stamp')[1]
    write_json(system.root / 'mods/web/notes.json', dict(api_version=1, id='notes',
        panels=[dict(id='note', label='Note', text='My notes')]))
    after = api('GET', '/stamp')[1]
    assert before['stamp'] != after['stamp'] and before['web'] == after['web']
    assert api('GET', '/screens')[1]['mods']['enabled'][0]['id'] == 'notes'
