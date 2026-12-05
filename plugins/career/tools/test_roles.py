"""User role choices, merged roles and refreshes use fixture workspaces only."""
if __package__:
    from . import environment
else:
    import environment

import shutil

import pytest

from roles import DEFAULTS, ROLE_NAMES, RoleCatalog
from runtime import Refused, read_json, write_json


def selected(**extra):
    return {'app': 'codex', 'model': 'fixture-model', 'reasoning_effort': 'high', **extra}


def test_all_six_defaults_are_explicitly_incomplete(tmp_path):
    catalog = RoleCatalog(tmp_path)
    assert set(catalog.names()) == set(ROLE_NAMES)
    for role in catalog.catalog()['roles']:
        assert role['missing'] == ['app', 'model', 'reasoning_effort']
        with pytest.raises(Refused, match='Choose and confirm') as error:
            catalog.get(role['name'], require_ready=True)
        assert error.value.code == 'ROLE_INCOMPLETE'
    assert catalog.get('worker')['count'] == 3
    assert catalog.get('worker')['per_site'] == 1


def test_user_prompt_and_settings_override_defaults_and_workspace_choices(tmp_path):
    write_json(tmp_path / 'settings.json', {'roles': {'worker': selected(count=4)}})
    catalog = RoleCatalog(tmp_path)
    catalog.save('worker', selected(app='claude', model='fixture-other', count=7, per_site=None), 'User worker prompt')
    role = catalog.get('worker', require_ready=True)
    assert role['prompt'] == 'User worker prompt'
    assert (role['app'], role['model'], role['count'], role['per_site']) == ('claude', 'fixture-other', 7, None)


def test_legacy_model_requires_effort_confirmation(tmp_path):
    role = RoleCatalog(tmp_path, {'drafter': {'agent': 'claude', 'model': 'fixture'}}).get('drafter')
    assert role['app'] == 'claude' and role['missing'] == ['reasoning_effort']


def test_disabled_zero_count_merged_and_additional_roles(tmp_path):
    catalog = RoleCatalog(tmp_path)
    catalog.save('reviewer', {'enabled': False}, 'No reviewer')
    assert not catalog.get('reviewer')['enabled']
    with pytest.raises(Refused) as error:
        catalog.get('reviewer', require_ready=True)
    assert error.value.code == 'ROLE_DISABLED'
    catalog.save('worker', {'count': 0}, 'Disabled worker')
    assert not catalog.get('worker')['enabled']
    catalog.save('fact-checker', selected(), 'Extra checking role')
    catalog.save('drafter', {'merged_into': 'fact-checker'}, 'Merged')
    role = catalog.get('drafter', require_ready=True)
    assert role['name'] == 'fact-checker' and role['requested_role'] == 'drafter'
    assert role['prompt'] == 'Extra checking role' and 'fact-checker' in catalog.names()
    with pytest.raises(Refused, match='cycle'):
        catalog.save('fact-checker', {'merged_into': 'drafter'}, 'Cycle')
    assert catalog.get('drafter')['prompt'] == 'Extra checking role'


def test_refresh_reports_drift_without_touching_overrides(tmp_path):
    defaults = tmp_path / 'plugin-defaults'
    shutil.copytree(DEFAULTS, defaults)
    catalog = RoleCatalog(tmp_path, defaults=defaults)
    catalog.save('reviewer', selected(), 'User review instructions')
    override = tmp_path / 'roles/reviewer.md'
    before = override.read_bytes()
    assert catalog.acknowledge_defaults() == []
    path = defaults / 'reviewer.md'
    path.write_text(path.read_text() + '\nMore default guidance\n')
    notices = catalog.default_notices()
    assert [row['role'] for row in notices] == ['reviewer']
    assert catalog.get('reviewer')['prompt'] == 'User review instructions'
    assert override.read_bytes() == before
    assert catalog.acknowledge_defaults() == notices
    assert catalog.default_notices() == []
    assert 'reviewer' in read_json(tmp_path / '.private/role-defaults.json')


def test_first_configuration_baselines_defaults_and_update_keeps_notices_until_ack(tmp_path):
    defaults = tmp_path / 'plugin-defaults'
    shutil.copytree(DEFAULTS, defaults)
    catalog = RoleCatalog(tmp_path, defaults=defaults)
    catalog.configure('reviewer', selected(), confirmed=True, prompt='Personal review')
    path = tmp_path / '.private/role-defaults.json'
    initial = path.read_bytes()
    stale = catalog.catalog()['defaults_token']
    (defaults / 'reviewer.md').write_text((defaults / 'reviewer.md').read_text() + '\nNew guidance\n')
    override = (tmp_path / 'roles/reviewer.md').read_bytes()
    assert catalog.record_defaults()['notices'][0]['role'] == 'reviewer'
    assert path.read_bytes() == initial
    with pytest.raises(Refused) as error:
        catalog.acknowledge_defaults(seen=stale)
    assert error.value.code == 'ROLE_DEFAULTS_CHANGED' and path.read_bytes() == initial
    current = catalog.catalog()['defaults_token']
    assert catalog.acknowledge_defaults(seen=current)[0]['role'] == 'reviewer'
    assert catalog.catalog()['notices'] == []
    assert (tmp_path / 'roles/reviewer.md').read_bytes() == override


def test_readonly_catalog_does_not_establish_or_advance_baseline(tmp_path):
    catalog = RoleCatalog(tmp_path)
    assert catalog.catalog()['notices'] == []
    assert not (tmp_path / '.private').exists()
    catalog.record_defaults()
    before = (tmp_path / '.private/role-defaults.json').read_bytes()
    catalog.catalog()
    assert (tmp_path / '.private/role-defaults.json').read_bytes() == before


def test_plugin_change_after_ack_token_capture_remains_unacknowledged(tmp_path, monkeypatch):
    defaults = tmp_path / 'plugin-defaults'
    shutil.copytree(DEFAULTS, defaults)
    catalog = RoleCatalog(tmp_path, defaults=defaults)
    catalog.configure('reviewer', selected(), confirmed=True, prompt='Personal review')
    reviewer = defaults / 'reviewer.md'
    reviewer.write_text(reviewer.read_text() + '\nInspected guidance B\n')
    inspected = catalog.default_digests()
    seen = catalog.defaults_token()
    original = catalog._defaults_token
    def token_then_change(current):
        token = original(current)
        reviewer.write_text(reviewer.read_text() + '\nUnseen guidance C\n')
        return token
    monkeypatch.setattr(catalog, '_defaults_token', token_then_change)
    assert catalog.acknowledge_defaults(seen=seen)[0]['role'] == 'reviewer'
    assert read_json(tmp_path / '.private/role-defaults.json') == inspected
    assert catalog.default_notices()[0]['role'] == 'reviewer'


@pytest.mark.parametrize('state', [None, [], {'reviewer':False}, {'reviewer':'bad'}])
def test_malformed_default_history_is_preserved(tmp_path, state):
    path = tmp_path / '.private/role-defaults.json'
    write_json(path, state)
    before = path.read_bytes()
    with pytest.raises(Refused) as error:
        RoleCatalog(tmp_path).record_defaults()
    assert error.value.code == 'ROLE_DEFAULTS' and path.read_bytes() == before


@pytest.mark.parametrize('name', ['../escape', 'Run Agent', '', 'x/y'])
def test_role_names_cannot_escape_workspace(tmp_path, name):
    with pytest.raises(Refused):
        RoleCatalog(tmp_path).get(name)


@pytest.mark.parametrize('settings', [{'count': -1}, {'count': True}, {'enabled': 'no'}])
def test_invalid_settings_refuse(tmp_path, settings):
    with pytest.raises(Refused):
        RoleCatalog(tmp_path, {'roles': {'worker': settings}}).get('worker')


def test_symlink_prompt_outside_role_directory_refuses(tmp_path):
    (tmp_path / 'roles').mkdir()
    outside = tmp_path / 'outside.md'
    outside.write_text('Outside')
    (tmp_path / 'roles/worker.md').symlink_to(outside)
    with pytest.raises(Refused):
        RoleCatalog(tmp_path).get('worker')


def test_generated_claude_definitions_use_resolved_roles(tmp_path):
    catalog = RoleCatalog(tmp_path)
    catalog.save('drafter', selected(app='claude'), 'Chosen drafting prompt')
    generated = catalog.generate_claude()
    assert len(generated) == 1
    text = (tmp_path / '.private/generated-claude-agents/career-drafter.md').read_text()
    assert 'model: fixture-model' in text and 'effort: high' in text and 'Chosen drafting prompt' in text
    catalog.save('drafter', {'enabled': False}, 'Disabled')
    assert catalog.generate_claude() == []


def test_incomplete_generation_preserves_previous_definitions(tmp_path):
    catalog = RoleCatalog(tmp_path)
    catalog.save('drafter', selected(app='claude'), 'Chosen drafting prompt')
    catalog.generate_claude()
    path = tmp_path / '.private/generated-claude-agents/career-drafter.md'
    before = path.read_bytes()
    catalog.save('reviewer', {'app': 'claude'}, 'Incomplete reviewer')
    with pytest.raises(Refused) as error:
        catalog.generate_claude()
    assert error.value.code == 'ROLE_INCOMPLETE' and path.read_bytes() == before
