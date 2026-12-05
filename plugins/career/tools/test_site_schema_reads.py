"""AST-only source inspection and real account-free OpenCLI schema commands."""
if __package__:
    from . import environment
else:
    import environment

import ast
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from runtime import CODE, Refused
from site_adapter_import import Source
import site_schema_reads
from site_schema_reads import render_site_reads
from test_site_companies import public_runtime


FIXTURES = Path(__file__).with_name('fixtures') / 'site-schema-reads'
CASES = json.loads((FIXTURES / 'cases.json').read_text())


@pytest.fixture
def source(tmp_path):
    root = tmp_path / 'originals'
    shutil.copytree(FIXTURES, root)
    return Source(root)


def test_recognition_ignores_unparser_formatting_but_receipt_tracks_runtime(source, monkeypatch):
    baseline = render_site_reads(source, 'greenhouse')
    original = ast.unparse
    target = next(node for node in source.module('apply')['tree'].body
                  if isinstance(node, ast.FunctionDef) and node.name == 'greenhouse_fields')
    # Recognition must survive a runtime changing its source formatting. Receipts
    # deliberately retain that runtime's exact unparse representation for hooks.
    monkeypatch.setattr(site_schema_reads.ast, 'unparse', lambda node: original(node)+('\n' if node is target else ''))
    generated = render_site_reads(source, 'greenhouse')
    assert generated['command'] and not generated['pending']
    proof = next(row for row in generated['proof'] if row['symbol'] == 'greenhouse_fields')
    assert proof['source_sha256'] == hashlib.sha256((original(target)+'\n').encode()).hexdigest()
    assert proof['source_sha256'] != next(row['source_sha256'] for row in baseline['proof'] if row['symbol'] == 'greenhouse_fields')


def test_structural_recognition_ignores_empty_optional_fields_but_keeps_semantic_values(source):
    node = next(node for node in source.module('apply')['tree'].body
                if isinstance(node, ast.FunctionDef) and node.name == 'greenhouse_fields')
    extended = copy.deepcopy(node)
    extended._fields = (*extended._fields, 'future_optional', 'future_empty')
    extended.future_optional = None; extended.future_empty = []
    assert site_schema_reads._fingerprint(extended) == site_schema_reads._fingerprint(node)
    extended.future_optional = False
    assert site_schema_reads._fingerprint(extended) != site_schema_reads._fingerprint(node)
    assert site_schema_reads._fingerprint(ast.Constant(value=False)) != site_schema_reads._fingerprint(ast.Constant(value=0))


def test_greenhouse_fstring_quote_variants_have_the_same_recognition(source):
    path = source.root / 'apply.py'
    text = path.read_text()
    changed = text.replace('f"demographic_{q.get(\'id\')}"', 'f\'demographic_{q.get("id")}\'')
    assert changed != text
    path.write_text(changed)
    generated = render_site_reads(Source(source.root), 'greenhouse')
    assert generated['command'] and not generated['pending']


@pytest.mark.parametrize('value', [b'changed source', 1j, Ellipsis])
def test_changed_non_json_literals_stay_pending_instead_of_breaking_recognition(source, value):
    path = source.root / 'apply.py'
    tree = ast.parse(path.read_text())
    target = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'greenhouse_fields')
    target.body = [ast.Return(value=ast.Constant(value=value))]
    path.write_text(ast.unparse(tree)+'\n')
    generated = render_site_reads(Source(source.root), 'greenhouse')
    assert generated['pending'] and generated['command'] is None
    assert not generated['files'] and not generated['replacements'] and not generated['proof']


def run_read(tmp_path, source, site, *, helper='schema', arguments=None, responses=None, generated=None):
    generated = render_site_reads(source, site) if generated is None else generated
    assert generated['command'] and not generated['pending'], generated
    clis = tmp_path / 'clis'
    layer = clis / site; layer.mkdir(parents=True, exist_ok=True)
    for relative, text in generated['files'].items():
        path = layer / relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text)
    queue = copy.deepcopy(CASES[site]['responses'] if responses is None else responses)
    for response in queue:
        if 'text_file' in response:
            response['text'] = (FIXTURES / response.pop('text_file')).read_text()
    log = tmp_path / 'fetch-log.json'
    log.unlink(missing_ok=True)
    preload = tmp_path / 'fetch-fixture.mjs'
    preload.write_text('''import fs from 'node:fs';
      const responses=RESPONSES,calls=[],log=LOG;
      globalThis.fetch=async(url,init={})=>{
        calls.push({url:String(url),method:init.method||'GET',headers:init.headers||{},body:init.body??null,
          credentials:init.credentials??null,redirect:init.redirect,has_signal:!!init.signal});
        fs.writeFileSync(log,JSON.stringify(calls));
        if(!responses.length)throw Error('UNEXPECTED_FIXTURE_REQUEST');
        const response=responses.shift();
        if(response.error)throw Error(response.error);
        return new Response(Object.hasOwn(response,'text')?response.text:JSON.stringify(response.json),
          {status:response.status||200,headers:response.headers||{}});
      };
    '''.replace('RESPONSES', json.dumps(queue)).replace('LOG', json.dumps(str(log))))
    result = subprocess.run(['node', '--import', str(preload), str(CODE / 'tools/site-adapter-public.mjs'),
        str(CODE.parent / 'sign-in/scripts/sign-in.mjs'), str(clis), site, 'source-schema',
        '--public-core', (CODE / 'tools/public-feed.mjs').as_uri(), '--helper', helper,
        '--input', json.dumps(CASES[site]['input'] if arguments is None else arguments)],
        capture_output=True, text=True, timeout=15)
    calls = json.loads(log.read_text()) if log.exists() else []
    return result, calls, generated


@pytest.mark.parametrize('site', CASES)
def test_public_source_schema_command(source, site, tmp_path, public_runtime):
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.root.rglob('*') if p.is_file()}
    result, calls, generated = run_read(tmp_path, source, site)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == dict(ok=True, data=CASES[site]['expected'])
    assert len(calls) == 1 and calls[0]['url'] == CASES[site]['url']
    assert calls[0]['method'] == ('POST' if site == 'ashby' else 'GET')
    assert calls[0]['credentials'] is None and calls[0]['redirect'] == 'manual' and calls[0]['has_signal']
    assert not any(key.lower() in ('authorization', 'cookie', 'proxy-authorization') for key in calls[0]['headers'])
    if site == 'ashby':
        body = json.loads(calls[0]['body'])
        assert body == dict(operationName='ApiJobPosting', query=source.constant('apply', 'ASHBY_QUERY'),
            variables=dict(organizationHostedJobsPageName='Example', jobPostingId='12345678-1234-1234-1234-123456789abc'))
        assert calls[0]['headers']['Content-Type'] == 'application/json'
    else:
        assert calls[0]['body'] is None
    assert generated['command'] == dict(name='source-schema', site=site, browser=False, access='read',
        transport='public', help='Read the observed public application schema without an account.', public_core=True)
    assert not generated['pending'] and generated['notes'] == ['source-schema-notes.md']
    assert all(row['status'] == 'verified' and row['proof'] for row in generated['proof'])
    expected_symbols = {(module, symbol) for module, symbols in generated['replacements'].items() for symbol in symbols}
    assert expected_symbols == {(row['source'], row['symbol']) for row in generated['proof']}
    for proof in generated['proof']:
        node = next(node for node in source.module(Path(proof['source']).stem)['tree'].body
                    if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == proof['symbol'])
        assert proof['source_sha256'] == hashlib.sha256(ast.unparse(node).encode()).hexdigest()
    assert set(generated['source_modules']) == {module+'.py' for module in source.modules}
    assert before == {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before}
    assert not (public_runtime / 'accounts.json').exists()
    assert all('SOURCE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE' not in text for text in generated['files'].values())


def test_detached_lever_parser_has_only_selected_ast_and_survives_source_removal(source, tmp_path, public_runtime):
    generated = render_site_reads(source, 'lever')
    parser = ast.parse(generated['files']['source-schema-parser.py'])
    original = {node.name:ast.unparse(node) for node in source.module('apply_lever')['tree'].body
                if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    selected = {node.name:ast.unparse(node) for node in parser.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    assert set(selected) == {'_Node', '_Tree', 'public_fields'}
    assert selected == {name:original[name] for name in selected}
    imports = [ast.unparse(node) for node in parser.body if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert imports == ['import json', 'import re', 'import sys', 'from html.parser import HTMLParser']
    shutil.rmtree(source.root)
    # Isolated Python must use its stdlib, even beside an adapter-local module.
    layer = tmp_path / 'clis/lever'; layer.mkdir(parents=True)
    (layer / 'json.py').write_text('raise AssertionError("ADAPTER_LOCAL_JSON_MUST_NOT_IMPORT")\n')
    result, calls, _ = run_read(tmp_path, source, 'lever', helper='public_fields',
        arguments={'page_html':(FIXTURES / 'lever.html').read_text()}, responses=[], generated=generated)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['data'] == CASES['lever']['expected']['fields']
    assert not calls and not (public_runtime / 'accounts.json').exists()


def test_detached_stdlib_parser_preserves_html_character_reference_rules(source, tmp_path, public_runtime):
    html = '<li class="application-question"><div class="application-label">A&#129; &CounterClockwiseContourIntegral; &#xD800; &#0;</div><input name=x></li>'
    result, calls, _ = run_read(tmp_path, source, 'lever', helper='public_fields', arguments={'page_html':html}, responses=[])
    assert result.returncode == 0, result.stderr
    field, = json.loads(result.stdout)['data']
    assert field['label'] == 'A\x81 ∳ � �' and field['aid'] == 'x'
    assert not calls


def test_detached_parser_failure_cannot_invent_a_card_field(source, tmp_path, public_runtime):
    html = '''<input name="cards[c][baseTemplate]" value='{"fields":[]}'>
      <li class="application-question"><input name="cards[c][field1]"></li>'''
    result, calls, _ = run_read(tmp_path, source, 'lever', helper='public_fields', arguments={'page_html':html}, responses=[])
    assert result.returncode != 0 and not result.stdout
    assert json.loads(result.stderr)['code'] == 'ADAPTER_SCHEMA_PARSE'
    assert not calls


@pytest.mark.parametrize('site,helper,arguments,expected', [
    ('lever', 'public_fields', {'page_html':(FIXTURES / 'lever.html').read_text()}, CASES['lever']['expected']['fields']),
    ('lever', 'application_url', {'url':CASES['lever']['input']['target']}, CASES['lever']['url']),
    ('workable', 'api_fields', {'data':CASES['workable']['responses'][0]['json']}, CASES['workable']['expected']),
    ('greenhouse', 'greenhouse_fields', {'data':CASES['greenhouse']['responses'][0]['json']}, CASES['greenhouse']['expected']['fields']),
    ('greenhouse', 'merge_greenhouse_fields', {'page_fields':CASES['greenhouse']['input']['page_fields'],
        'gh':CASES['greenhouse']['expected']['fields']}, CASES['greenhouse']['expected']['merge']),
    ('greenhouse', 'norm_label', {'s':' Office\u00a0(required) ** '}, 'office'),
    ('smartrecruiters', 'oneclick_url', {'url':CASES['smartrecruiters']['expected']}, CASES['smartrecruiters']['expected']),
])
def test_original_pure_helper_entrances_need_no_fetch(source, tmp_path, public_runtime, site, helper, arguments, expected):
    result, calls, _ = run_read(tmp_path, source, site, helper=helper, arguments=arguments, responses=[])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['data'] == expected
    assert not calls and not (public_runtime / 'accounts.json').exists()


@pytest.mark.parametrize('site,helper', [('lever','fetch_form'), ('workable','api_fields'),
    ('greenhouse','fetch_greenhouse_schema'), ('ashby','fetch_ashby_form')])
def test_original_fetch_helper_returns_the_observed_shape(source, tmp_path, public_runtime, site, helper):
    result, calls, _ = run_read(tmp_path, source, site, helper=helper)
    assert result.returncode == 0, result.stderr
    expected = CASES[site]['expected']
    if site == 'lever': expected = expected['html']
    elif site == 'greenhouse': expected = expected['schema']
    assert json.loads(result.stdout)['data'] == expected and len(calls) == 1


@pytest.mark.parametrize('site', ['lever', 'workable', 'greenhouse', 'ashby'])
@pytest.mark.parametrize('response', [{'status':503, 'text':'Unavailable'}, {'text':'not JSON'}, {'error':'Offline fixture'}])
def test_original_unavailable_reads_return_none_without_fallback(source, tmp_path, public_runtime, site, response):
    if site == 'lever' and response == {'text':'not JSON'}:
        response = {'error':'Unreadable response'}  # Lever returns text; JSON syntax is irrelevant to its read.
    result, calls, _ = run_read(tmp_path, source, site, responses=[response])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['data'] is None and len(calls) == 1


def test_smartrecruiters_failure_stays_a_failure_and_never_falls_back(source, tmp_path, public_runtime):
    result, calls, _ = run_read(tmp_path, source, 'smartrecruiters', responses=[{'status':403,'text':'Refused'}])
    assert result.returncode != 0 and not result.stdout
    assert json.loads(result.stderr)['ok'] is False and len(calls) == 1
    assert not (public_runtime / 'accounts.json').exists()


@pytest.mark.parametrize('site', ['lever', 'ashby', 'smartrecruiters'])
def test_nonmatching_url_cannot_select_an_arbitrary_request_host(source, tmp_path, public_runtime, site):
    result, calls, _ = run_read(tmp_path, source, site, arguments={'target':'https://secret.invalid/a',
        'url':'https://user:pass@secret.invalid/a'}, responses=[])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['data'] is None and not calls


@pytest.mark.parametrize('site,module,symbol', [('lever','apply_lever','public_fields'),
    ('lever','lever_page','application_url'), ('workable','workable_page','api_fields'),
    ('smartrecruiters','apply_smartrecruiters','oneclick_url'), ('greenhouse','apply','greenhouse_fields'),
    ('ashby','apply','fetch_ashby_form')])
def test_source_drift_retires_no_symbols_and_stays_pending(source, site, module, symbol):
    path = source.root / (module+'.py')
    tree = ast.parse(path.read_text())
    target = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == symbol)
    target.body = [ast.Return(value=ast.Constant(value=None))]
    path.write_text(ast.unparse(tree)+'\n')
    generated = render_site_reads(Source(source.root), site)
    assert generated['pending'] and generated['command'] is None and not generated['files']
    assert not generated['replacements'] and not generated['proof']
    assert any(symbol in row['definitions'] for row in generated['pending'])


def test_changed_endpoint_query_and_missing_dependency_are_not_generic_fetch_ports(source):
    path = source.root / 'apply.py'
    path.write_text(path.read_text().replace('https://boards-api.greenhouse.io/', 'https://user:secret@unknown.invalid/'))
    gh = render_site_reads(Source(source.root), 'greenhouse')
    assert gh['pending'] and not gh['files'] and not gh['replacements']
    path.write_text(path.read_text().replace('query ApiJobPosting(', 'mutation ApiJobPosting('))
    ashby = render_site_reads(Source(source.root), 'ashby')
    assert ashby['pending'] and not ashby['files'] and not ashby['replacements']
    (source.root / 'lever_page.py').unlink()
    lever = render_site_reads(Source(source.root), 'lever')
    assert lever['pending'] and not lever['files'] and not lever['replacements']
    assert any(row['source']=='lever_page.py' for row in lever['pending'])


def test_unknown_site_has_no_command_and_source_snapshot_changes_fail_loudly(source):
    assert render_site_reads(source, 'unknown') == dict(files={}, command=None, source_modules=[], proof=[], replacements={}, pending=[])
    path = source.root / 'apply.py'; snapshot = hashlib.sha256(path.read_bytes()).hexdigest()
    checked = Source(source.root, {'apply.py':snapshot})
    path.write_text(path.read_text()+'\n# changed bytes\n')
    with pytest.raises(Refused) as error: render_site_reads(checked, 'ashby')
    assert error.value.code == 'ADAPTER_SOURCE_CHANGED'
