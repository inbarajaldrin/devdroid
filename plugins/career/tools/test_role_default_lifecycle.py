"""Setup, HTTP, CLI and update-facing calls share durable default observations."""
import environment
import json

import roles
from career import main
from runtime import read_json
from test_workflow import system, api


def test_cli_update_observation_and_http_ack_keep_personal_choices(system, api, monkeypatch, capsys):
    monkeypatch.setattr(roles, 'fingerprint', lambda path: 'a' * 64)
    roles.RoleCatalog(system.root).configure('reviewer',
        {'app':'codex', 'model':'fixture', 'reasoning_effort':'high'}, confirmed=True, prompt='User instructions')
    main(['--home', str(system.root), 'roles', '--record-defaults'])
    initial = json.loads(capsys.readouterr().out)
    baseline = system.root / '.private/role-defaults.json'
    before = baseline.read_bytes()
    settings = (system.root / 'settings.json').read_bytes()
    monkeypatch.setattr(roles, 'fingerprint', lambda path: 'b' * 64)
    main(['--home', str(system.root), 'roles', '--record-defaults'])
    updated = json.loads(capsys.readouterr().out)
    assert updated['notices'] and updated['defaults_token'] != initial['defaults_token']
    assert baseline.read_bytes() == before
    assert api('GET', '/roles')[1]['notices'] == updated['notices']
    assert api('POST', '/roles/defaults/acknowledge', {'seen':updated['defaults_token']}, token='wrong')[0] == 401
    assert api('POST', '/roles/defaults/acknowledge', {'seen':initial['defaults_token']})[0] == 409
    assert baseline.read_bytes() == before
    status, result = api('POST', '/roles/defaults/acknowledge', {'seen':updated['defaults_token']})
    assert status == 200 and result['acknowledged'] == updated['notices'] and not result['notices']
    assert read_json(baseline)['worker'] == 'b' * 64
    assert (system.root / 'settings.json').read_bytes() == settings
    assert not system.browser.writes and not system.browser.clicks


def test_cli_ack_uses_the_catalog_token(system, monkeypatch, capsys):
    monkeypatch.setattr(roles, 'fingerprint', lambda path: 'a' * 64)
    roles.RoleCatalog(system.root).configure('reviewer',
        {'app':'codex', 'model':'fixture', 'reasoning_effort':'high'}, confirmed=True, prompt='User instructions')
    monkeypatch.setattr(roles, 'fingerprint', lambda path: 'b' * 64)
    catalog = roles.RoleCatalog(system.root).catalog()
    main(['--home', str(system.root), 'roles', '--acknowledge-defaults', catalog['defaults_token']])
    assert json.loads(capsys.readouterr().out)['acknowledged'] == catalog['notices']
    assert not roles.RoleCatalog(system.root).catalog()['notices']
