"""Every standalone writer refuses a synthetic harness before its personal switch."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import runtime
from runtime import CODE, Refused
from test_existing_workspace import harness, snapshot


def child_env(harness, tmp_path):
    home = tmp_path / 'child home'
    home.mkdir(exist_ok=True)
    return dict(os.environ, HOME=str(home), CAREER_HOME=str(harness), CAREER_PYTHON=sys.executable)


def test_runtime_public_policy_checks_targets_and_resolves_layout(harness, tmp_path, monkeypatch):
    env = child_env(harness, tmp_path)
    script = str(CODE / 'tools/runtime.py')
    before = snapshot(harness)
    for target in (harness, harness / 'harness/data/postings/new.json'):
        result = subprocess.run([sys.executable, script, '--require-writer', str(target)], env=env, capture_output=True, text=True)
        assert result.returncode == 1 and json.loads(result.stderr)['code'] == 'WORKSPACE_READ_ONLY'
    result = subprocess.run([sys.executable, script, '--workspace-paths', str(harness)], env=env, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)['workspace'] == str(harness / 'harness')
    assert json.loads(result.stdout)['applications'] == str(harness / 'applications')
    assert before == snapshot(harness)
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', Path(env['HOME']) / '.devdroid/career-writers.json')
    runtime.WRITER_CONFIG.parent.mkdir(parents=True,exist_ok=True)
    runtime.WRITER_CONFIG.write_text(json.dumps({'version':1,'workspaces':{str(harness):{'writer':'career'}}}))
    result = subprocess.run([sys.executable, script, '--require-writer', str(harness)], env=env, capture_output=True, text=True)
    assert result.returncode == 1 and json.loads(result.stderr)['code']=='WORKSPACE_READ_ONLY'
    assert before == snapshot(harness)


def test_node_scan_direct_cli_and_exported_main_require_writer(harness, tmp_path, monkeypatch):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is unavailable')
    env = child_env(harness, tmp_path)
    companies = harness / 'harness/companies.yml'
    companies.write_text('{"companies":[]}')
    before = snapshot(harness)
    script = CODE / 'tools/scan.mjs'
    result = subprocess.run([node, str(script)], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and 'read-only' in result.stderr
    assert before == snapshot(harness)
    companies.write_text(json.dumps({'companies':[{'name':'Example', 'feed_recipe':{
        'url':'https://careers.example.org/feed', 'items':'jobs', 'fields':{'title':'title', 'url':'url'}}}]}))
    fixture = "globalThis.fetch=async()=>{console.log('FETCH_CALLED');return new Response(JSON.stringify({jobs:[{title:'Robotics intern',url:'https://careers.example.org/new-role'}]}));};"
    invoke = fixture + 'const {main}=await import(' + json.dumps(script.as_uri()) + ');await main();'
    before = snapshot(harness)
    result = subprocess.run([node, '--input-type=module', '-e', invoke], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and 'read-only' in result.stderr and 'FETCH_CALLED' not in result.stdout
    assert before == snapshot(harness)
    result = subprocess.run([node, '--input-type=module', '-e', "process.argv=['node','fixture','--dry-run'];" + invoke], env=env, capture_output=True, text=True)
    assert result.returncode == 0 and 'FETCH_CALLED' in result.stdout, result.stderr
    assert before == snapshot(harness)
    unavailable = dict(env, CAREER_PYTHON=str(tmp_path / 'missing-python'))
    result = subprocess.run([node, '--input-type=module', '-e', invoke], env=unavailable, capture_output=True, text=True)
    assert result.returncode != 0 and 'FETCH_CALLED' not in result.stdout
    assert before == snapshot(harness)
    registry_path = Path(env['HOME']) / '.devdroid/career-writers.json'
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text('[]')
    result = subprocess.run([node, '--input-type=module', '-e', invoke], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and 'FETCH_CALLED' not in result.stdout
    assert before == snapshot(harness)
    registry_path.unlink()
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', Path(env['HOME']) / '.devdroid/career-writers.json')
    runtime.WRITER_CONFIG.parent.mkdir(parents=True,exist_ok=True)
    runtime.WRITER_CONFIG.write_text(json.dumps({'version':1,'workspaces':{str(harness):{'writer':'career'}}}))
    registry = runtime.WRITER_CONFIG.read_bytes()
    result = subprocess.run([node, '--input-type=module', '-e', invoke], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and 'read-only' in result.stderr
    assert len(list((harness / 'harness/data/postings').glob('*.json'))) == 1
    assert not (harness / 'harness/data/pipeline.md').exists()
    assert not (harness / 'data').exists()
    assert registry == runtime.WRITER_CONFIG.read_bytes()


def test_python_mutator_helpers_refuse_before_any_write_or_dependency(harness, tmp_path, monkeypatch):
    import build_app
    import ota
    import phone_deploy
    import posting_guard
    import serve
    import upgrade_companies
    import urgency
    postings = harness / 'harness/data/postings'
    target = postings / 'acme--robot-intern.json'
    companies = harness / 'harness/companies.yml'
    companies.write_text('companies: [{name: Example, ats: old, board: example}]')
    ipa = tmp_path / 'fixture.ipa'; ipa.write_bytes(b'PK synthetic')
    private = harness / 'harness/.private'
    monkeypatch.setattr(serve, 'TOKEN_PATH', private / 'token')
    monkeypatch.setattr(posting_guard, 'POSTINGS', postings)
    before = snapshot(harness)
    actions = [lambda: posting_guard.main(['records', '--write']),
               lambda: posting_guard.write_guard(target, posting_guard.check('Synthetic posting')),
               lambda: urgency.write_json(target, {}, True),
               lambda: upgrade_companies.upgrade(companies),
               lambda: ota.load_or_create_token(private / 'ota_token'),
               lambda: ota.publish(ipa, '1', '1', 'example.app', harness / 'harness/data/ota'),
               lambda: phone_deploy.run_once(harness / 'harness/data/ota'),
               lambda: build_app.build(harness, run=lambda *a, **kw: pytest.fail('No build allowed')),
               lambda: serve.load_or_create_token(), lambda: serve._write_private(private / 'state.json', {})]
    for action in actions:
        with pytest.raises(Refused) as caught:
            action()
        assert caught.value.code == 'WORKSPACE_READ_ONLY'
    assert before == snapshot(harness)


def test_linked_targets_do_not_bypass_harness_writer_refusal(harness, tmp_path):
    outside = tmp_path / 'outside.json'
    outside.write_text('{"retained":true}')
    linked = harness / 'harness/data/postings/linked.json'
    linked.symlink_to(outside)
    before = snapshot(harness)
    with pytest.raises(Refused) as caught:
        runtime.write_json(linked, {'changed':True})
    assert caught.value.code == 'WORKSPACE_PATH'
    assert outside.read_text() == '{"retained":true}'
    assert before == snapshot(harness)


def test_read_only_enrichment_modes_and_shell_mutators(harness, tmp_path):
    env = child_env(harness, tmp_path)
    before = snapshot(harness)
    for script, args in [('posting_guard.py', ['records']), ('urgency.py', ['--dry-run'])]:
        result = subprocess.run([sys.executable, str(CODE / 'tools' / script), *args], env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    for script, args in [('setup.sh', []), ('funnel.sh', ['on'])]:
        result = subprocess.run(['sh', str(CODE / 'scripts' / script), *args], env=dict(env, FUNNEL_PORT='8443'), capture_output=True, text=True)
        assert result.returncode != 0 and 'WORKSPACE_READ_ONLY' in result.stderr
    assert before == snapshot(harness)
