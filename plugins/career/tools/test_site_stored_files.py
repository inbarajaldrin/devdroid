"""AST-gated source parity and actual stock OpenCLI/Chrome saved-file behavior."""
import environment

import ast
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess

import pytest

from runtime import Refused
from site_adapter_import import Source
from site_adapters import SiteAdapters
from site_stored_files import render_stored_files
from stored_files import StoredFiles, _sha, load_registry, save_registry

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures/stored-files'


@pytest.fixture
def source(tmp_path):
    root = tmp_path / 'original-source'
    root.mkdir()
    for name in ['linkedin_page.py']:
        shutil.copyfile(FIXTURES / name, root / name)
    return Source(root)


def test_renderer_publishes_executable_browser_commands_and_keeps_whole_effects_pending(source, tmp_path):
    before = {p.name: p.read_bytes() for p in source.root.iterdir()}
    rendered = render_stored_files(source, 'linkedin')
    assert set(rendered['commands']) == {'form', 'formfill'}
    assert rendered['stored_file_binding'] == dict(version=1, enabled=True, material_role='resume',
        name='Resume', observer_sha256=rendered['observer_descriptor']['observer']['sha256'])
    policy_proof = next(row for row in rendered['proof'] if row['symbol'] == 'choose_resume')
    assert 'no whole choose_resume replacement' in policy_proof['subset']
    for key, command in rendered['commands'].items():
        assert command['browser'] and command['transport'] == 'sign-in'
        assert command['name'] == 'stored-file-' + ('state' if key == 'form' else 'action')
        text = rendered['files'][command['name'] + '.js']
        declared, _ = json.JSONDecoder().raw_decode(text.split('cli({...', 1)[1])
        assert command['domain'] == declared['domain'] == 'www.linkedin.com'
    root = tmp_path / 'clis'
    layer = root / 'linkedin'; layer.mkdir(parents=True)
    (layer / 'career.json').write_text(json.dumps(dict(version=1, site='linkedin',
        platform=dict(version=1, commands=rendered['commands']))))
    knowledge = SiteAdapters(root).describe('linkedin')
    assert knowledge['domains'] == ['www.linkedin.com']
    assert knowledge['registration_needs'] == [dict(account='jobs', site='linkedin',
        domains=['www.linkedin.com'], required_for=['form', 'formfill'])]
    assert rendered['replacements'] == {'linkedin_page.py': ['load_registry', 'save_registry', '_sha', 'select_card']}
    assert rendered['pending'][0]['definitions'] == ['ensure_account_resume', 'choose_resume']
    for proof in rendered['proof']:
        node = next(n for n in source.module('linkedin_page')['tree'].body if isinstance(n, ast.FunctionDef) and n.name == proof['symbol'])
        assert proof['source_sha256'] == hashlib.sha256(ast.unparse(node).encode()).hexdigest()
    assert before == {p.name: p.read_bytes() for p in source.root.iterdir()}
    assert render_stored_files(source, 'indeed')['commands'] == {}


@pytest.mark.parametrize('name', ['select_card', 'choose_resume', 'ensure_account_resume', 'SETTINGS_INPUT', 'STATE'])
def test_changed_source_is_not_certified_or_executed(source, name):
    path = source.root / 'linkedin_page.py'
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            node.body = [ast.Raise(exc=ast.Call(func=ast.Name(id='RuntimeError', ctx=ast.Load()), args=[ast.Constant('CHANGED')], keywords=[]))]
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            node.value = ast.Constant('changed')
    path.write_text(ast.unparse(ast.fix_missing_locations(tree)))
    result = render_stored_files(Source(source.root), 'linkedin')
    assert result['pending'] and result['files'] == {} and result['replacements'] == {} and result['proof'] == []
    assert 'stored_file_binding' not in result


def test_missing_and_duplicate_source_definitions_stay_pending(source):
    path = source.root / 'linkedin_page.py'
    path.write_text(path.read_text() + '\ndef select_card(p, ref):\n    p.click(ref)\n')
    assert not render_stored_files(Source(source.root), 'linkedin')['files']
    path.unlink()
    assert not render_stored_files(Source(source.root), 'linkedin')['files']


def test_detached_legacy_primitive_parity(source, tmp_path):
    # Gate recognized AST first, then execute only these selected detached nodes.
    # The poison initializer and account/browser functions are never executed.
    rendered = render_stored_files(source, 'linkedin')
    assert rendered['commands'] and not any('fingerprint' in row['reason'] for row in rendered['pending'])
    nodes = [deepcopy(node) for node in source.module('linkedin_page')['tree'].body
             if isinstance(node, ast.FunctionDef) and node.name in ['load_registry', 'save_registry', '_sha', 'select_card']]
    namespace = {'Path': Path, 'REGISTRY': tmp_path / '.private/legacy-registry.json'}
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])), '<gated-detached-primitives>', 'exec'), namespace)
    old, new = tmp_path / 'old.json', tmp_path / 'new.json'
    for value in [None, '{corrupt', '{}', '[]', 'null', '42', '"text"']:
        if value is not None:
            old.write_text(value); new.write_text(value)
        assert namespace['load_registry'](old) == load_registry(new)
    old.write_text('{}'); new.write_text('{}')
    for channel, entry in [('linkedin', {'name': 'CV.pdf', 'when': '12/5/2026'}), ('indeed', {'sha256': 'old'}), ('linkedin', {'name': 'Résumé.pdf'})]:
        namespace['save_registry'](channel, entry, old)
        save_registry(channel, entry, new)
        assert namespace['load_registry'](old) == load_registry(new)
        assert old.read_bytes() == new.read_bytes()
    assert namespace['_sha'](FIXTURES / 'sample.pdf') == _sha(FIXTURES / 'sample.pdf')
    class Native:
        def __init__(self): self.calls = []
        def click(self, ref): self.calls.append(('click', ref))
        def check(self, ref): self.calls.append(('check', ref))
    p = Native()
    for ref in [{'facts': {'tag': 'label'}}, {'facts': {'tag': 'input'}}, {}]:
        namespace['select_card'](p, ref)
    assert [call[0] for call in p.calls] == ['click', 'check', 'check']


class ChromeBoundary:
    """Only the OS/process boundary is injected; all core and OpenCLI code is real."""
    def __init__(self, process): self.process = process

    def read(self):
        ready, _, _ = select.select([self.process.stdout], [], [], 25)
        assert ready, 'The local browser boundary timed out'
        line = self.process.stdout.readline()
        assert line, self.process.stderr.read()
        return json.loads(line)

    def request(self, op, **kwargs):
        self.process.stdin.write(json.dumps(dict(op=op, **kwargs)) + '\n'); self.process.stdin.flush()
        result = self.read()
        if not result.get('ok'):
            raise Refused(result.get('code'), result.get('error'))
        return result['data']

    def context(self): return self.request('context')
    def observe(self): return self.request('observe')
    def upload(self, path): return self.request('upload', path=path)
    def select(self, card): return self.request('select', card=card)


@pytest.fixture
def chrome(source, tmp_path, browser_dependencies):
    layer = tmp_path / 'clis/linkedin'; layer.mkdir(parents=True)
    rendered = render_stored_files(source, 'linkedin')
    for name, text in rendered['files'].items():
        (layer / name).write_text(text)
    package = Path(browser_dependencies['opencli'])
    modules = tmp_path / 'node_modules/@jackwener'; modules.mkdir(parents=True)
    (modules / 'opencli').symlink_to(package, target_is_directory=True)
    # Node's config/trace files stay isolated; Chrome alone receives real OS HOME.
    env = dict(os.environ, HOME=str(tmp_path / 'node-home'))
    Path(env['HOME']).mkdir()
    process = subprocess.Popen(['node', str(FIXTURES / 'browser-boundary.mjs'), str(package),
        browser_dependencies['chrome'], str(tmp_path), str(layer), str(FIXTURES / 'cards.html')],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    boundary = ChromeBoundary(process)
    try:
        boundary.ready = boundary.read()
        assert boundary.ready['ready'] and boundary.ready['opencli'] == '2.0.3'
        yield boundary
    finally:
        if process.poll() is None:
            try: boundary.request('close')
            finally:
                try: process.wait(timeout=8)
                except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=3)
        if process.returncode:
            raise AssertionError(process.stderr.read())
        for stream in [process.stdin, process.stdout, process.stderr]: stream.close()


def test_local_chrome_opencli_upload_and_exact_card_selection(chrome, tmp_path):
    path = tmp_path / 'CV.pdf'; shutil.copyfile(FIXTURES / 'sample.pdf', path)
    context = chrome.context(); store = StoredFiles(tmp_path / 'career')
    assert '--headless=new' in chrome.ready['chrome_args']
    assert '--use-mock-keychain' in chrome.ready['chrome_args']
    assert '--password-store=basic' in chrome.ready['chrome_args']
    assert chrome.observe()['cards'][0]['id'] == 'urn:fixture:asset:old'
    assert chrome.request('fixture', script='window.fixtureWrites') == []
    receipt = store.ensure(path, context, chrome)
    assert receipt['card']['id'] == 'urn:fixture:asset:new:1'
    assert receipt['material']['sha256'] == _sha(path)
    assert store.ensure(path, context, chrome) == receipt
    chrome.request('scope', scope='dialog')
    observed = chrome.observe()
    assert observed['cards'][1]['ref']['tag'] == 'label'
    selected = store.choose(path, context, chrome)
    assert selected['selection']['scope'] == 'dialog' and selected['saved_in'] == 'account'
    assert store.verify_selection(selected, path, context, chrome)['id'] == receipt['id']
    chrome.request('scope', scope='account')
    with pytest.raises(Refused) as error: store.verify_selection(selected, path, context, chrome)
    assert error.value.code == 'STORED_FILE_CONTEXT_CHANGED'
    chrome.request('scope', scope='dialog')
    assert store.verify_selection(selected, path, context, chrome)['id'] == receipt['id']
    assert chrome.request('fixture', script='window.fixtureWrites') == ['upload:CV.pdf', 'select:uploaded-radio']
    # The visible radio path also uses the same real native OpenCLI command.
    old = chrome.observe()['cards'][0]
    assert old['ref']['tag'] == 'input'
    chrome.select(old)
    with pytest.raises(Refused) as error: store.verify_selection(selected, path, context, chrome)
    assert error.value.code == 'STORED_FILE_SELECTION_MISMATCH'
    store.choose(path, context, chrome)
    stale = deepcopy(chrome.observe()['cards'][0]); stale['ref']['selector'] = '#uploaded-label'
    with pytest.raises(Refused) as error: chrome.select(stale)
    assert error.value.code == 'STORED_FILE_CARD_CHANGED'
    with pytest.raises(Refused) as error: store.choose(path, {**context, 'proof': 'unowned'}, chrome)
    assert error.value.code == 'STORED_FILE_CONTEXT_CHANGED'
    assert len([x for x in chrome.request('fixture', script='window.fixtureWrites') if x.startswith('upload:')]) == 1


def test_local_chrome_missing_asset_and_truncated_list_are_typed_holds(chrome, tmp_path):
    path = tmp_path / 'CV.pdf'; shutil.copyfile(FIXTURES / 'sample.pdf', path)
    chrome.request('fixture', script='document.querySelectorAll("[data-file-id]").forEach(e=>e.removeAttribute("data-file-id"));true')
    assert chrome.observe()['cards'][0]['id'] is None
    store = StoredFiles(tmp_path / 'career')
    with pytest.raises(Refused) as error: store.choose(path, chrome.context(), chrome)
    assert error.value.code == 'STORED_FILE_REUPLOAD_REQUIRED'
    chrome.request('fixture', script='document.querySelector("#resume-upload-button").addEventListener("change",()=>document.querySelectorAll("[data-file-id]").forEach(e=>e.removeAttribute("data-file-id")));true')
    with pytest.raises(Refused) as error: store.ensure(path, chrome.context(), chrome)
    assert error.value.code == 'STORED_FILE_UPLOAD_UNVERIFIED' and not store.path.exists()
    assert chrome.request('fixture', script='window.fixtureWrites') == ['upload:CV.pdf']
    chrome.request('fixture', script='(()=>{const b=document.createElement("button");b.setAttribute("aria-label","Show more resumes");b.textContent="More";document.body.append(b);return true;})()')
    with pytest.raises(Refused) as error: store.ensure(path, chrome.context(), chrome)
    assert error.value.code == 'STORED_FILE_LIST_TRUNCATED'
    assert chrome.request('fixture', script='window.fixtureWrites') == ['upload:CV.pdf']
