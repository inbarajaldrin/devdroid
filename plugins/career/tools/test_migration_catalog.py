"""Private catalog transport/matcher fixtures; these publish no browser claims.

The synthetic core fingerprint belongs only to this temporary test directory.
Its mechanical proof records cannot match the installed core or a real migration.
"""
import environment
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import migration
from runtime import Refused, read_json
import site_binding_proofs as proofs
from test_migration import harness, move


@pytest.fixture
def catalog_case(move, tmp_path, monkeypatch):
    source, target, operations, effects = move
    tools = source / 'harness/tools'
    tools.mkdir()
    module = tools / 'fixture_page.py'
    module.write_text('STATE="() => ({fixture: true})"\n'
                      'def set_text(page, field, value):\n    page.fill(field, value)\n')
    code = tmp_path / 'synthetic-core'
    (code / 'tools').mkdir(parents=True)
    for name in (*proofs.READERS, 'integrations.py'):
        (code / 'tools' / name).write_text('# synthetic bridge mechanics only; never installed\n')
    monkeypatch.setattr(proofs, 'CODE', code)
    plan = migration.preview(source, binding_catalog={'version':1, 'bindings':[]})
    checks = plan['adapters']['conversion']['binding_checks']
    assert len(checks) == 1 and checks[0]['status'] == 'requires-visible-proof'
    artifact = tmp_path / 'synthetic-matcher-artifact.json'
    artifact.write_text('{"scope":"private catalog bridge mechanics, no browser claim"}\n')
    evidence = {'status':'passed', 'capability':'operable', 'assertions':sorted(proofs.OPERABLE),
                'tests':['test_migration_catalog.py synthetic bridge mechanics; no browser claim'],
                'fixtures':[{'name':artifact.name,'sha256':hashlib.sha256(artifact.read_bytes()).hexdigest()}], 'effects':[]}
    proof = proofs.fixture_proof(checks[0], evidence)
    return source, target, operations, effects, module, code, checks[0], {'version':1,'bindings':[proof]}


def test_reviewed_catalog_is_exactly_bound_and_forwarded_through_fixture_apply(catalog_case, monkeypatch):
    import site_adapter_import
    source, target, operations, effects, module, code, check, catalog = catalog_case
    before = copy.deepcopy(catalog)
    seen = []
    convert = site_adapter_import.convert
    def capture(*args, binding_catalog=None, **kwargs):
        seen.append(copy.deepcopy(binding_catalog))
        return convert(*args, binding_catalog=binding_catalog, **kwargs)
    monkeypatch.setattr(site_adapter_import, 'convert', capture)
    plan = migration.preview(source, binding_catalog=catalog)
    assert catalog == before and plan['binding_catalog'] == before
    assert plan['adapters']['complete']
    assert plan['adapters']['conversion']['binding_checks'][0]['capability'] == 'operable'
    catalog['bindings'].clear()  # Caller mutation cannot rewrite the confirmed proposal.
    assert plan['binding_catalog'] == before
    result = migration.migrate(plan, confirmation=plan['digest'], operations=operations)
    assert result['ok'] and len(seen) == 3 and all(item == before for item in seen)
    assert read_json(result['receipt'])['plan']['binding_catalog'] == before


def test_mutated_saved_catalog_requires_new_confirmation_without_effects(catalog_case):
    source, target, operations, effects, module, code, check, catalog = catalog_case
    plan = migration.preview(source, binding_catalog=catalog)
    plan['binding_catalog']['bindings'][0]['evidence']['fixtures'][0]['sha256'] = 'f'*64
    with pytest.raises(Refused) as error:
        migration.migrate(plan, confirmation=plan['digest'], operations=operations)
    assert error.value.code == 'MIGRATION_CONFIRM' and not effects and not target.exists()


@pytest.mark.parametrize('drift', ['source', 'reader', 'core'])
def test_source_reader_or_core_drift_invalidates_catalog_and_saved_plan(catalog_case, drift):
    source, target, operations, effects, module, code, check, catalog = catalog_case
    plan = migration.preview(source, binding_catalog=catalog)
    if drift == 'source':
        module.write_text(module.read_text() + '\n# different raw source bytes\n')
    elif drift == 'reader':
        module.write_text(module.read_text().replace('fixture: true', 'fixture: false'))
    else:
        (code / 'tools/site-state.js').write_text('different core normalization contract\n')
    fresh = migration.preview(source, binding_catalog=catalog)
    assert fresh['adapters']['conversion']['binding_checks'][0]['status'] != 'verified'
    assert not fresh['adapters']['complete']
    with pytest.raises(Refused) as error:
        migration.migrate(plan, confirmation=plan['digest'], operations=operations)
    assert error.value.code == 'MIGRATION_STALE' and not effects and not target.exists()


def test_safe_refusal_retains_evidence_but_cannot_establish_operability(catalog_case):
    source, target, operations, effects, module, code, check, catalog = catalog_case
    evidence = copy.deepcopy(catalog['bindings'][0]['evidence'])
    evidence.update(capability='refuses-unreadable-state', assertions=sorted(proofs.REFUSAL))
    safe = {'version':1, 'bindings':[proofs.fixture_proof(check, evidence)]}
    plan = migration.preview(source, binding_catalog=safe)
    receipt = plan['adapters']
    observed = receipt['conversion']['binding_checks'][0]
    assert observed['status'] == 'verified' and observed['readability'] == 'deferred'
    assert observed['fixture_evidence'] == evidence and not receipt['complete']
    assert any(row.get('code') == 'DEFERRED_LIVE_CAPABILITY' for row in receipt['unresolved_base_pending'])
    # This is a pure fixture gate: it must refuse before even the injected readiness callback.
    with pytest.raises(Refused) as error:
        migration.check_readiness(plan, operations=operations)
    assert error.value.code == 'MIGRATION_ADAPTERS' and not effects and not target.exists()


@pytest.mark.parametrize('catalog', [[], 'catalog', 7, {'bindings':[float('nan')]}, {'bindings':{1,2}}])
def test_catalog_must_be_a_reviewed_json_object(move, catalog):
    source, target, operations, effects = move
    with pytest.raises(Refused) as error:
        migration.preview(source, binding_catalog=catalog)
    assert error.value.code == 'MIGRATION_OPTIONS' and not effects and not target.exists()


def test_cli_and_updater_embed_reviewed_catalog_without_effects(move, tmp_path):
    source, target, operations, effects = move
    catalog = {'version':1, 'bindings':[]}
    file = tmp_path / 'reviewed catalog.json'
    file.write_text(json.dumps(catalog))
    env = dict(os.environ, HOME=str(Path.home()), CAREER_HOME=str(source), CAREER_PYTHON=sys.executable,
               CAREER_MIGRATION_BINDING_CATALOG=str(file), PYTHONDONTWRITEBYTECODE='1')
    entry = Path(migration.__file__)
    process = subprocess.run([sys.executable,str(entry),'preview','--source',str(source),'--binding-catalog',str(file)],
                             env=env, capture_output=True, text=True)
    assert process.returncode == 0, process.stderr
    plan = json.loads(process.stdout)
    assert plan['binding_catalog'] == catalog and not target.exists()
    plugin = entry.parent.parent
    updater = plugin.parent / 'devdroid/scripts/update.mjs'
    code = "import {careerUpdate} from " + json.dumps(updater.as_uri()) + ";\n" + \
           "const providers=[{plugins:[{name:'career',path:" + json.dumps(str(plugin)) + "}]}];\n" + \
           "console.log(JSON.stringify(careerUpdate(providers,process.env).migration.plan));\n"
    process = subprocess.run(['node','--input-type=module','-e',code], env=env, capture_output=True, text=True)
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)['binding_catalog'] == catalog
    assert not effects and not target.exists()


def test_cli_rejects_nonobject_catalog_without_effects(move, tmp_path):
    source, target, operations, effects = move
    file = tmp_path / 'not-object.json'
    file.write_text('null')
    env = dict(os.environ, HOME=str(Path.home()), CAREER_HOME=str(source))
    process = subprocess.run([sys.executable,str(Path(migration.__file__)),'preview','--source',str(source),
                              '--binding-catalog',str(file)], env=env, capture_output=True, text=True)
    assert process.returncode == 1 and json.loads(process.stderr)['code'] == 'MIGRATION_OPTIONS'
    assert not effects and not target.exists()
