"""Company identity uses material choices from real CV extraction receipts."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
import hashlib
import json

import pytest

import cv_documents as CV
from runtime import read_json, write_json
from test_company_workers import Harness, refused
from test_cv_documents import tools, real_pdf


@pytest.fixture
def extracted_choices(tmp_path, tools):
    source = real_pdf(tmp_path, tools)
    receipts = [CV.extract(source, destination=tmp_path / 'extractions', toolchain=tools[0])
                for _ in range(2)]
    assert receipts[0]['text'] == receipts[1]['text']
    assert receipts[0]['builds'][0]['argv'] != receipts[1]['builds'][0]['argv']
    assert CV.verify_extraction(receipts[0]) == CV.verify_extraction(receipts[1])
    choices = [CV.guided_choices(strategy='master', source=source, recipe=tools[1], extraction=receipt)
               ['settings']['application_materials'] for receipt in receipts]
    # Saved upload/proof evidence is distinct from the user's material choices.
    for choice, receipt in zip(choices, receipts):
        choice['resume']['evidence'] = {'extraction_build': deepcopy(receipt['builds'][0])}
    return choices


def save_materials(h, choices):
    settings = read_json(h.root / 'settings.json')
    settings['application_materials'] = deepcopy(choices)
    write_json(h.root / 'settings.json', settings)


@pytest.mark.parametrize('app', ['codex', 'claude'])
def test_same_pdf_attempt_and_evidence_keep_active_scope_and_next_role_session(
        tmp_path, monkeypatch, extracted_choices, app):
    h = Harness(tmp_path / 'workspace', monkeypatch, app)
    initial, repeated = extracted_choices
    save_materials(h, initial)
    first = h.dispatch()
    scope = deepcopy(first['scope'])
    owner = read_json(h.workers._file('companies', scope['company_key']))
    save_materials(h, repeated)
    h.workers = h.instance()
    assert h.workers.scope(scope['dispatch_id']) == scope
    final = h.finish(first)
    assert final['verified'] is True and final['state'] == 'completed'
    assert len(h.verifications) == 1
    h.workers = h.instance()
    second = h.dispatch('role-b')
    assert second['state'] == 'queued'
    assert second['scope']['selection'] == scope['selection']
    current = read_json(h.workers._file('companies', scope['company_key']))
    assert current['name'] == owner['name'] and current['session'] == owner['session']
    assert len(h.cli.calls) == 2
    assert h.cli.calls[1]['session'] == h.cli.calls[0]['session']
    assert '--session' in h.cli.calls[1]['argv'] and '--start' not in h.cli.calls[1]['argv']


@pytest.mark.parametrize('phase', ['active', 'idle'])
@pytest.mark.parametrize(('path', 'value'), [
    (('resume', 'source'), '/explicitly/different/source.txt'),
    (('resume', 'mode'), 'ready'),
    (('resume', 'scope'), 'per-application'),
    (('resume', 'instructions'), 'Use the revised confirmed instructions.'),
    (('resume', 'recipe'), 'other-explicit-recipe'),
    (('recipes', 'chosen-cv', 'argv'), ['chosen-renderer', '{source}', '{output}']),
    (('resume', 'extraction', 'source', 'sha256'), 'a' * 64),
    (('resume', 'extraction', 'text', 'sha256'), 'b' * 64),
    (('resume', 'extraction', 'source_choices'), {'explicit-source': 'different-target'}),
    (('resume', 'extraction', 'toolchain', 'pdf', 'executable_sha256'), 'c' * 64),
    (('resume', 'extraction', 'builds', 0, 'files'), {'chosen-input.tex': 'd' * 64}),
])
def test_meaningful_material_changes_hold_owned_work_without_new_agent(
        tmp_path, monkeypatch, extracted_choices, path, value, phase):
    h = Harness(tmp_path / 'workspace', monkeypatch)
    initial, changed = deepcopy(extracted_choices)
    save_materials(h, initial)
    first = h.dispatch()
    if phase == 'idle':
        assert h.finish(first)['verified'] is True
    owner_path = h.workers._file('companies', first['scope']['company_key'])
    owner = read_json(owner_path)
    target = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    save_materials(h, changed)
    if phase == 'active':
        refused('COMPANY_PREFERENCES_STALE', lambda: h.workers.scope(first['scope']['dispatch_id']))
        refused('COMPANY_PREFERENCES_STALE', lambda: h.finish(first))
        assert not h.verifications
        assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'held'
    else:
        h.workers = h.instance()
        refused('COMPANY_PREFERENCES_STALE', lambda: h.dispatch('role-b'))
        assert len(h.verifications) == 1
    assert len(h.cli.calls) == 1 and read_json(owner_path) == owner


@pytest.mark.parametrize('malformed', [None, [], 'opaque legacy data', {'resume': []},
                                     {'portfolio': 'bad'}, {'cover_letter': False},
                                     {'resume': {'extraction': {'builds': None}}},
                                     {'resume': {'extraction': {'builds': [None]}}}])
def test_malformed_existing_materials_are_typed_before_any_dispatch(tmp_path, monkeypatch, malformed):
    h = Harness(tmp_path, monkeypatch)
    save_materials(h, malformed)
    refused('MATERIAL_CONFIG', h.dispatch)
    assert not h.cli.calls


@pytest.mark.parametrize('initial', ['missing', 'empty'])
def test_missing_materials_key_is_not_added_or_collapsed(tmp_path, monkeypatch, initial):
    h = Harness(tmp_path, monkeypatch)
    if initial == 'empty':
        save_materials(h, {})
    first = h.dispatch()
    settings = read_json(tmp_path / 'settings.json')
    if initial == 'missing':
        settings['application_materials'] = {}
    else:
        del settings['application_materials']
    write_json(tmp_path / 'settings.json', settings)
    refused('COMPANY_PREFERENCES_STALE', lambda: h.workers.scope(first['scope']['dispatch_id']))
    assert len(h.cli.calls) == 1


@pytest.mark.parametrize('key', ['notifications', 'daily_target'])
def test_other_preferences_still_hold_after_equivalent_material_receipt(
        tmp_path, monkeypatch, extracted_choices, key):
    h = Harness(tmp_path / 'workspace', monkeypatch)
    save_materials(h, extracted_choices[0])
    first = h.dispatch()
    save_materials(h, extracted_choices[1])
    settings = read_json(h.root / 'settings.json')
    settings[key] = 'explicitly-changed'
    write_json(h.root / 'settings.json', settings)
    refused('COMPANY_PREFERENCES_STALE', lambda: h.workers.scope(first['scope']['dispatch_id']))
    assert len(h.cli.calls) == 1


def test_opaque_legacy_saved_digest_is_not_migrated_or_replaced(tmp_path, monkeypatch, extracted_choices):
    h = Harness(tmp_path / 'workspace', monkeypatch)
    save_materials(h, extracted_choices[0])
    first = h.dispatch()
    h.finish(first)
    path = h.workers._file('companies', first['scope']['company_key'])
    owner = read_json(path)
    # The former raw settings digest cannot reveal which material choices it captured.
    raw_settings = read_json(h.root / 'settings.json')
    legacy_digest = hashlib.sha256(json.dumps(raw_settings, sort_keys=True, ensure_ascii=False,
                                            separators=(',', ':')).encode()).hexdigest()
    assert legacy_digest != owner['selection']['preference_digest']
    owner['selection']['preference_digest'] = legacy_digest
    write_json(path, owner)
    save_materials(h, extracted_choices[1])
    h.workers = h.instance()
    refused('COMPANY_PREFERENCES_STALE', lambda: h.dispatch('role-b'))
    assert read_json(path) == owner and len(h.cli.calls) == 1


def test_malformed_update_holds_actual_result_without_verification(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    save_materials(h, {})
    first = h.dispatch()
    save_materials(h, {'resume': {'extraction': {'builds': [None]}}})
    refused('MATERIAL_CONFIG', lambda: h.workers.scope(first['scope']['dispatch_id']))
    refused('MATERIAL_CONFIG', lambda: h.finish(first))
    assert not h.verifications and len(h.cli.calls) == 1
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'held'
