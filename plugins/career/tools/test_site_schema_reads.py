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


CORE_CASES = json.loads((FIXTURES / 'core/cases.json').read_text())


@pytest.fixture
def core_source(source):
    for module in ('apply', 'workable_page'):
        path = source.root / (module+'.py')
        path.write_text(path.read_text()+'\n'+(FIXTURES / 'core' / (module+'.py')).read_text())
    return Source(source.root)


def core_read(tmp_path, source, site, *, arguments=None, responses=None):
    result, calls, generated = run_read(tmp_path, source, site, helper='core-schema',
        arguments=CORE_CASES[site]['input'] if arguments is None else arguments, responses=responses)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)['data'], calls, generated


@pytest.mark.parametrize('site', CORE_CASES)
def test_core_schema_normalizes_the_public_definition(core_source, site, tmp_path, public_runtime):
    before = {path:path.read_bytes() for path in core_source.root.rglob('*') if path.is_file()}
    data, calls, generated = core_read(tmp_path, core_source, site)
    assert data['status'] == 'available' and data['fields'] == CORE_CASES[site]['fields']
    assert data['api_only'] is None  # No page coverage was supplied.
    assert data['source']['site'] == site and data['source']['helper'] == 'core-schema'
    assert data['evidence'] == dict(definition_only=True, attempts=[dict(url=calls[0]['url'], method=calls[0]['method'], status=200)])
    assert len(calls) == 1
    if site != 'greenhouse': assert calls[0]['url'] == CASES[site]['url']
    else: assert calls[0]['url'] == 'https://boards-api.greenhouse.io/v1/boards/fixture/jobs/42?questions=true'
    assert calls[0]['credentials'] is None and calls[0]['redirect'] == 'manual'
    assert not any(key.lower() in ('authorization', 'cookie') for key in calls[0]['headers'])
    resolver = generated['schema_resolver']
    assert resolver == dict(version=1, enabled=True, company='source-read', arguments=['--helper','core-schema'],
        context_schema=dict(type='object', required=['url'], additionalProperties=False, properties=resolver['context_schema']['properties']))
    assert set(resolver['context_schema']['properties']) == {'url','record_url','board','page_fields','phase','application_url'}
    for field in data['fields']:
        assert set(field) <= {'key','label','required','options','ats_type'}
        assert not any(key in json.dumps(field) for key in ('selector', 'refs', 'options_source'))
    parser = generated['files']['source-schema-parser.py']
    assert 'CORE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE' not in parser
    assert 'ashby_prefill' not in generated['replacements'].get('apply.py', [])
    assert all(path.read_bytes() == value for path,value in before.items())
    assert not (public_runtime / 'accounts.json').exists()


def test_greenhouse_normalized_legacy_merge_preserves_page_identity_and_required_api_only(core_source, tmp_path, public_runtime):
    arguments = dict(CORE_CASES['greenhouse']['input'], page_fields=CASES['greenhouse']['input']['page_fields'])
    responses = copy.deepcopy(CASES['greenhouse']['responses'])
    responses[0]['json']['questions'][2]['required'] = True
    original = copy.deepcopy(arguments)
    data, calls, _ = core_read(tmp_path, core_source, 'greenhouse', arguments=arguments, responses=responses)
    assert data['status'] == 'available' and len(calls) == 1 and arguments == original
    assert data['page_fields'] == CASES['greenhouse']['expected']['page_fields']
    assert data['merge'] == CASES['greenhouse']['expected']['merge']
    assert [field['key'] for field in data['api_only']] == ['answer','demographic_17']
    assert data['api_only'][0]['required'] is True
    assert len(data['fields']) == 5 and len(data['page_fields']) == 3
    assert all('selector' not in field for field in data['api_only'])


def test_ashby_legacy_merge_uses_exact_key_and_appends_unknown_without_native_proof(core_source, tmp_path, public_runtime):
    arguments = dict(CORE_CASES['ashby']['input'], page_fields=[
        dict(key='_systemfield_email',label='',kind='email',required=False,value='kept@example.invalid',selector='#native-email',options=[dict(label='Keep')]),
        dict(key='different-key',label='Portfolio',kind='text',required=False,value='kept',selector='#native-other')])
    job = copy.deepcopy(CASES['ashby']['expected'])
    entries = job['applicationForm']['sections'][0]['fieldEntries']
    entries.extend([
        dict(isRequired=True, field=dict(path='portfolio',title=' Portfolio  ',type='String',selectableValues=[dict(label=' A ')])),
        dict(isRequired=True, isHidden=True, field=dict(path='hidden', title='Hidden')),
        dict(isRequired=True, field=dict(title='Missing path'))])
    data, calls, _ = core_read(tmp_path, core_source, 'ashby', arguments=arguments,
        responses=[dict(json=dict(data=dict(jobPosting=job)))])
    assert data['status'] == 'available' and len(calls) == 1
    assert data['page_fields'][0] == dict(arguments['page_fields'][0],label='Email',required=True,ats_type='Email')
    assert data['page_fields'][1] == arguments['page_fields'][1]  # Matching labels cannot invent key identity.
    assert data['page_fields'][2] == dict(key='portfolio',label='Portfolio',type='String',required=True,
        value='',section='',selector=None,options=[dict(label='A',selector=None,nth=None)],kind='unknown')
    assert data['api_only'] == [dict(key='portfolio',label='Portfolio',required=True,options=['A'],ats_type='String')]
    assert data['merge'] == dict(api_only=['Portfolio'])
    assert [field['key'] for field in data['fields']] == ['_systemfield_email','portfolio']


@pytest.mark.parametrize('url,board,record_url,expected_token', [
    ('https://example.invalid/role?gh_jid=42','custom-board',None,'custom-board'),
    ('https://boards.greenhouse.io/embed/job_app?for=embedded&token=42',None,None,'embedded'),
    ('https://example.invalid/no-reference',None,'https://boards.greenhouse.io/fallback/jobs/42','fallback')])
def test_greenhouse_reference_uses_only_explicit_board_or_record_data(core_source, tmp_path, public_runtime, url, board, record_url, expected_token):
    arguments = dict(url=url)
    if board is not None: arguments['board'] = board
    if record_url is not None: arguments['record_url'] = record_url
    data, calls, _ = core_read(tmp_path, core_source, 'greenhouse', arguments=arguments)
    assert data['status'] == 'available' and len(calls) == 1
    assert calls[0]['url'] == 'https://boards-api.greenhouse.io/v1/boards/'+expected_token+'/jobs/42?questions=true'


def test_greenhouse_failed_read_does_not_fetch_record_fallback(core_source, tmp_path, public_runtime):
    arguments = dict(CORE_CASES['greenhouse']['input'], record_url='https://boards.greenhouse.io/other/jobs/99')
    data, calls, _ = core_read(tmp_path, core_source, 'greenhouse', arguments=arguments, responses=[dict(status=503)])
    assert data['status'] == 'unavailable' and data['fields'] is None and len(calls) == 1


def test_ashby_failed_current_read_retries_explicit_resolved_record_url(core_source, tmp_path, public_runtime):
    record_url = CORE_CASES['ashby']['input']['url'].replace('/Example/', '/Fallback/')
    data, calls, _ = core_read(tmp_path, core_source, 'ashby', arguments=dict(CORE_CASES['ashby']['input'],record_url=record_url),
        responses=[dict(status=503), *CASES['ashby']['responses']])
    assert data['status'] == 'available' and data['fields'] == CORE_CASES['ashby']['fields']
    assert len(calls) == 2 and len(data['evidence']['attempts']) == 2
    assert json.loads(calls[0]['body'])['variables']['organizationHostedJobsPageName'] == 'Example'
    assert json.loads(calls[1]['body'])['variables']['organizationHostedJobsPageName'] == 'Fallback'


@pytest.mark.parametrize('site', CORE_CASES)
@pytest.mark.parametrize('response', [dict(status=503,text='Unavailable'), dict(error='Offline fixture')])
def test_supported_definition_unavailable_is_distinct_from_empty(core_source, site, tmp_path, public_runtime, response):
    data, calls, _ = core_read(tmp_path, core_source, site, responses=[response])
    assert data['status'] == 'unavailable' and data['fields'] is None and len(calls) == 1
    assert data['evidence']['reason'] and len(data['evidence']['attempts']) == 1


@pytest.mark.parametrize('site,payload', [
    ('workable',None), ('workable',{}), ('workable',[dict(name='Missing fields')]),
    ('workable',[dict(fields=[dict(label='Missing key',required=True)])]),
    ('greenhouse',dict(questions={})), ('greenhouse',dict(questions='not a list')),
    ('ashby',dict(data=dict(jobPosting=dict(applicationForm=dict(id='missing-sections')))))])
def test_incomplete_public_definition_cannot_become_an_empty_success(core_source, tmp_path, public_runtime, site, payload):
    data, calls, _ = core_read(tmp_path, core_source, site, responses=[dict(json=payload)])
    assert data['status'] == 'unavailable' and data['fields'] is None and len(calls) == 1


@pytest.mark.parametrize('site,payload', [
    ('workable', []), ('ashby', dict(data=dict(jobPosting=dict(applicationForm=dict(sections=[])))))])
def test_explicit_successfully_read_empty_definition_is_available(core_source, tmp_path, public_runtime, site, payload):
    data, calls, _ = core_read(tmp_path, core_source, site, responses=[dict(json=payload)])
    assert data['status'] == 'available' and data['fields'] == [] and len(calls) == 1


@pytest.mark.parametrize('site,arguments', [
    ('greenhouse',dict(url='https://custom.invalid/job?gh_jid=42')),
    ('ashby',dict(url='https://unknown.invalid/job')),
    ('lever',dict(url='https://unknown.invalid/job')),
    ('workable',dict(url='https://unknown.invalid/job'))])
def test_missing_supported_reference_is_unavailable_without_arbitrary_fetch(core_source, tmp_path, public_runtime, site, arguments):
    data, calls, _ = core_read(tmp_path, core_source, site, arguments=arguments, responses=[])
    assert data['status'] == 'unavailable' and data['fields'] is None and not calls


def test_smartrecruiters_routing_is_not_a_definition(core_source, tmp_path, public_runtime):
    data, calls, generated = core_read(tmp_path, core_source, 'smartrecruiters', arguments=dict(url=CASES['smartrecruiters']['input']['url']),responses=[])
    assert data['status'] == 'unsupported' and data['fields'] is None and not calls
    assert 'schema_resolver' not in generated


@pytest.mark.parametrize('site,module,symbol', [
    ('greenhouse','apply','parse_greenhouse'),('ashby','apply','ashby_fields'),
    ('ashby','apply','ashby_prefill'),('workable','workable_page','shortcode')])
def test_changed_normalized_closure_does_not_retire_it_or_disable_raw_helpers(core_source, tmp_path, public_runtime, site, module, symbol):
    path = core_source.root / (module+'.py')
    tree = ast.parse(path.read_text())
    node = next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name == symbol)
    node.body = [ast.Return(ast.Constant(None))]; path.write_text(ast.unparse(tree))
    changed = Source(core_source.root)
    data, calls, generated = core_read(tmp_path, changed, site, responses=[])
    assert data['status'] == 'unsupported' and data['fields'] is None and not calls
    assert 'schema_resolver' not in generated and not generated['pending']
    assert symbol not in generated['replacements'].get(module+'.py', [])
    raw, raw_calls, _ = run_read(tmp_path, changed, site)
    assert raw.returncode == 0 and len(raw_calls) == 1
    assert json.loads(raw.stdout)['data'] == CASES[site]['expected']


@pytest.mark.parametrize('arguments', [{},dict(url=123),dict(url='',board=None),dict(url='',page_fields=[None]),dict(url='',token='no-implicit-config')])
def test_core_schema_invalid_input_is_typed_and_never_fetches(core_source, tmp_path, public_runtime, arguments):
    result, calls, _ = run_read(tmp_path, core_source, 'greenhouse', helper='core-schema',arguments=arguments,responses=[])
    assert result.returncode != 0 and json.loads(result.stderr)['code'] == 'ADAPTER_SCHEMA_INPUT'
    assert not calls


@pytest.mark.parametrize('site', ['greenhouse','ashby','workable'])
def test_normalized_detached_parser_runs_after_source_removal(core_source, tmp_path, public_runtime, site):
    generated = render_site_reads(core_source, site)
    parser = ast.parse(generated['files']['source-schema-parser.py'])
    name = dict(greenhouse='parse_greenhouse',ashby='ashby_fields',workable='shortcode')[site]
    module = 'workable_page' if site == 'workable' else 'apply'
    original = next(node for node in core_source.module(module)['tree'].body if isinstance(node,ast.FunctionDef) and node.name == name)
    emitted = [node for node in parser.body if isinstance(node,ast.FunctionDef)]
    assert len(emitted) == 1 and ast.unparse(emitted[0]) == ast.unparse(original)
    assert not any(isinstance(node,ast.ImportFrom) and node.module in ('apply','workable_page') for node in ast.walk(parser))
    shutil.rmtree(core_source.root)
    layer = tmp_path / 'clis' / site; layer.mkdir(parents=True)
    (layer / 'json.py').write_text('raise AssertionError("ADAPTER_LOCAL_JSON_MUST_NOT_IMPORT")\n')
    result, calls, _ = run_read(tmp_path, core_source, site, helper='core-schema',generated=generated,arguments=CORE_CASES[site]['input'])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['data']['fields'] == CORE_CASES[site]['fields'] and len(calls) == 1
    assert not (public_runtime / 'accounts.json').exists()


@pytest.mark.parametrize('site,helper,arguments,expected', [
    ('greenhouse','parse_greenhouse',dict(url='https://example.invalid/job?gh_jid=42',board='explicit'), ['explicit','42']),
    ('ashby','ashby_fields',dict(job=CASES['ashby']['expected']), [dict(key='_systemfield_email',label='Email',type='Email',required=True,value='',section='',selector=None,options=[])]),
    ('workable','shortcode',dict(url='https://account.workable.com/j/abc123/apply'), 'ABC123')])
def test_additional_recognized_pure_parser_entrances_need_no_fetch(core_source, tmp_path, public_runtime, site, helper, arguments, expected):
    result, calls, _ = run_read(tmp_path, core_source, site, helper=helper,arguments=arguments,responses=[])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['data'] == expected and not calls


def test_normalized_greenhouse_merge_prefers_key_and_keeps_non_option_kinds(core_source, tmp_path, public_runtime):
    page = [dict(key='email',label='Office',kind='select',required=False,options=[],selector='#actual',value='typed'),
            dict(key='different',label='Office',kind='text',required=False,options=[],selector='#other',value='retained')]
    data, _, _ = core_read(tmp_path, core_source, 'greenhouse',arguments=dict(CORE_CASES['greenhouse']['input'],page_fields=page))
    assert data['page_fields'] == [dict(page[0],required=True),page[1]]
    assert data['merge'] == dict(matched=2,options_from_api=0,api_only=['Answer?','Gender','Background'])


@pytest.fixture
def policy_source(core_source):
    path=core_source.root/'apply.py'
    path.write_text(path.read_text()+'\n'+(FIXTURES/'policy/apply.py').read_text())
    shutil.copyfile(FIXTURES/'policy/apply_workable.py',core_source.root/'apply_workable.py')
    return Source(core_source.root)


POLICIES = json.loads((FIXTURES/'policy/policies.json').read_text())


@pytest.mark.parametrize('site', POLICIES)
def test_source_policy_is_gated_nonretiring_data(policy_source,site):
    rendered=render_site_reads(policy_source,site)
    assert rendered['schema_resolver']['policy']==POLICIES[site]
    assert rendered['schema_resolver']['policy']['definition_key_transform']==dict(op='strip-suffix',suffix='[]')
    assert 'key_transform' not in rendered['schema_resolver']['policy']['prefill']
    preparation=[row for row in rendered['proof'] if row.get('scope')=='workable-preparation-context']
    assert len(preparation)==(1 if site=='workable' else 0)
    assert all(row['symbol']=='prepare' and row['source']=='apply_workable.py' and row['subset'] for row in preparation)
    metadata=[row for row in rendered['proof'] if row.get('subset') and row not in preparation]
    assert metadata and all(row['scope']==row['subset']=='schema-policy-metadata' for row in metadata)
    high={'greenhouse_prefill','ashby_prefill','form_definition','definition_blockers','greenhouse_board_for','required_gaps','prepare'}
    assert not high.intersection(name for names in rendered['replacements'].values() for name in names)
    for row in metadata:
        node=_policy_node(policy_source,Path(row['source']).stem,row['symbol'])
        assert row['source_sha256']==hashlib.sha256(ast.unparse(node).encode()).hexdigest()
        assert row['source'] in rendered['source_modules'] and row['proof']
    parser=ast.parse(rendered['files']['source-schema-parser.py'])
    assert not high.intersection(node.name for node in ast.walk(parser) if isinstance(node,ast.FunctionDef))
    assert 'SCHEMA_POLICY_SOURCE_MUST_NOT_EXECUTE' not in '\n'.join(rendered['files'].values())
    assert rendered['command']['browser'] is False and rendered['command']['transport']=='public'
    normalizer=next(node.value for node in _policy_node(policy_source,'apply','required_gaps').body
                    if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='key' for target in node.targets))
    assert isinstance(normalizer,ast.Lambda) and normalizer.body.args[0].value==r'\[\]$'
    assert not any(row['symbol']=='field_key' for row in rendered['proof'])


def _policy_node(source,module,name):
    return next(node for node in source.module(module)['tree'].body if isinstance(node,ast.FunctionDef) and node.name==name)


@pytest.mark.parametrize('site', POLICIES)
@pytest.mark.parametrize('phase', ['prefill','definition'])
def test_explicit_phase_reuses_public_reader_and_preserves_native_input(policy_source,tmp_path,public_runtime,site,phase):
    page=[dict(key='email' if site!='ashby' else '_systemfield_email',name='Native accessible name',label='Native label',
        kind='email',type='email',required=False,options=['Native option'],value='kept',
        selector=dict(roots=[],selector='#owned-control'),write={'command':'fill'})]
    arguments=dict(CORE_CASES[site]['input'],phase=phase,page_fields=page)
    before=copy.deepcopy(arguments)
    data,calls,_=core_read(tmp_path,policy_source,site,arguments=arguments)
    assert data['status']=='available' and data['fields']==CORE_CASES[site]['fields']
    assert len(calls)==1 and data['evidence']['phase']==phase and arguments==before
    assert all(set(field)<= {'key','label','required','options','ats_type'} for field in data['fields'])
    if site in ('greenhouse','ashby'):
        assert data['page_fields'][0]['selector']==page[0]['selector']
        assert data['page_fields'][0]['value']=='kept' and data['page_fields'][0]['write']==page[0]['write']
        assert data['page_fields'][0]['options']==['Native option']
    assert not (public_runtime/'accounts.json').exists()


def test_greenhouse_prefill_uses_only_caller_selected_primary_without_fallback(policy_source,tmp_path,public_runtime):
    arguments=dict(url='https://custom.invalid/no-reference',record_url='https://boards.greenhouse.io/raw/jobs/43',
                   application_url='https://boards.greenhouse.io/resolved/jobs/44',phase='prefill')
    data,calls,_=core_read(tmp_path,policy_source,'greenhouse',arguments=arguments,responses=[])
    assert data['status']=='unavailable' and data['fields'] is None and not calls


def test_greenhouse_definition_uses_raw_record_reference_before_single_fetch(policy_source,tmp_path,public_runtime):
    arguments=dict(url='https://custom.invalid/no-reference',record_url='https://boards.greenhouse.io/raw/jobs/43',
                   application_url='https://boards.greenhouse.io/resolved/jobs/44',phase='definition')
    data,calls,_=core_read(tmp_path,policy_source,'greenhouse',arguments=arguments)
    assert data['status']=='available' and len(calls)==1
    assert calls[0]['url']=='https://boards-api.greenhouse.io/v1/boards/raw/jobs/43?questions=true'


def test_greenhouse_definition_does_not_refetch_after_valid_primary_http_failure(policy_source,tmp_path,public_runtime):
    arguments=dict(CORE_CASES['greenhouse']['input'],record_url='https://boards.greenhouse.io/raw/jobs/43',phase='definition')
    data,calls,_=core_read(tmp_path,policy_source,'greenhouse',arguments=arguments,responses=[dict(status=503)])
    assert data['status']=='unavailable' and data['fields'] is None and len(calls)==1
    assert '/boards/fixture/jobs/42?' in calls[0]['url']


@pytest.mark.parametrize('phase', ['prefill','definition'])
def test_ashby_phase_separates_current_prefill_from_resolved_application_fallback(policy_source,tmp_path,public_runtime,phase):
    current=CORE_CASES['ashby']['input']['url']
    arguments=dict(url=current,record_url=current.replace('/Example/','/RawRecord/'),
        application_url=current.replace('/Example/','/ResolvedApplication/'),phase=phase)
    data,calls,_=core_read(tmp_path,policy_source,'ashby',arguments=arguments,
        responses=[dict(status=503),*CASES['ashby']['responses']])
    assert [json.loads(call['body'])['variables']['organizationHostedJobsPageName'] for call in calls]==(
        ['Example'] if phase=='prefill' else ['Example','ResolvedApplication'])
    assert data['status']==('unavailable' if phase=='prefill' else 'available')
    assert (data['fields'] is None) is (phase=='prefill')


def test_ashby_definition_never_treats_raw_record_as_resolved_application(policy_source,tmp_path,public_runtime):
    arguments=dict(CORE_CASES['ashby']['input'],record_url=CORE_CASES['ashby']['input']['url'].replace('/Example/','/RawRecord/'),phase='definition')
    data,calls,_=core_read(tmp_path,policy_source,'ashby',arguments=arguments,responses=[dict(status=503)])
    assert data['status']=='unavailable' and data['fields'] is None and len(calls)==1


def test_ashby_definition_preserves_same_url_second_attempt_when_explicit(policy_source,tmp_path,public_runtime):
    arguments=dict(CORE_CASES['ashby']['input'],application_url=CORE_CASES['ashby']['input']['url'],phase='definition')
    data,calls,_=core_read(tmp_path,policy_source,'ashby',arguments=arguments,responses=[dict(status=503),*CASES['ashby']['responses']])
    assert data['status']=='available' and len(calls)==2 and calls[0]['body']==calls[1]['body']


def test_ashby_optional_unknown_and_type_are_inventory_not_native_control_proof(policy_source,tmp_path,public_runtime):
    job=copy.deepcopy(CASES['ashby']['expected'])
    job['applicationForm']['sections'][0]['fieldEntries'].append(dict(isRequired=False,
        field=dict(path='date_optional',title='Optional date',type='Date',selectableValues=[])))
    native=dict(key='_systemfield_email',label='Native email',kind='text',type='text',required=False,
        selector='#native',value='kept',options=['Native'],write={'command':'fill'})
    data,_,rendered=core_read(tmp_path,policy_source,'ashby',arguments=dict(CORE_CASES['ashby']['input'],
        phase='prefill',page_fields=[native]),responses=[dict(json=dict(data=dict(jobPosting=job)))])
    optional=next(field for field in data['api_only'] if field['key']=='date_optional')
    assert optional==dict(key='date_optional',label='Optional date',required=False,options=[],ats_type='Date')
    assert data['page_fields'][1]['kind']=='unknown' and data['page_fields'][1]['selector'] is None
    assert data['page_fields'][0]['type']=='text' and data['page_fields'][0]['write']==native['write']
    assert rendered['schema_resolver']['policy']['prefill']['api_only']=='unknown'


@pytest.mark.parametrize('phase', ['prefill','definition'])
def test_workable_phase_never_fetches_another_application_after_failure(policy_source,tmp_path,public_runtime,phase):
    data,calls,_=core_read(tmp_path,policy_source,'workable',arguments=dict(CORE_CASES['workable']['input'],phase=phase,
        record_url='https://apply.workable.com/j/DEF456/',application_url='https://apply.workable.com/j/ABC999/'),responses=[dict(status=503)])
    assert data['status']=='unavailable' and data['fields'] is None and len(calls)==1 and calls[0]['url']==CASES['workable']['url']


@pytest.mark.parametrize('site,module,symbol', [
    ('greenhouse','apply','greenhouse_prefill'),('greenhouse','apply','greenhouse_board_for'),
    ('greenhouse','apply','form_definition'),('greenhouse','apply','definition_blockers'),
    ('ashby','apply','required_gaps'),('ashby','apply','norm_label'),('workable','apply_workable','prepare')])
def test_changed_policy_only_gate_omits_policy_and_keeps_no_phase_and_raw_compatibility(policy_source,tmp_path,public_runtime,site,module,symbol):
    path=policy_source.root/(module+'.py');tree=ast.parse(path.read_text())
    target=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==symbol)
    target.body=[ast.Return(value=ast.Constant(value=None))];path.write_text(ast.unparse(tree))
    changed=Source(policy_source.root)
    data,calls,rendered=core_read(tmp_path,changed,site)
    assert data['status']=='available' and data['fields']==CORE_CASES[site]['fields'] and len(calls)==1
    assert 'policy' not in rendered['schema_resolver'] and not any(row.get('subset') for row in rendered['proof'])
    assert not rendered['pending']
    phase,phase_calls,_=core_read(tmp_path,changed,site,arguments=dict(CORE_CASES[site]['input'],phase='prefill'),responses=[])
    assert phase['status']=='unsupported' and phase['fields'] is None and not phase_calls
    raw,raw_calls,_=run_read(tmp_path,changed,site)
    assert raw.returncode==0 and json.loads(raw.stdout)['data']==CASES[site]['expected'] and len(raw_calls)==1


def test_missing_workable_policy_module_preserves_no_phase_reader(policy_source,tmp_path,public_runtime):
    (policy_source.root/'apply_workable.py').unlink()
    data,_,rendered=core_read(tmp_path,Source(policy_source.root),'workable')
    assert data['status']=='available' and 'policy' not in rendered['schema_resolver']


@pytest.mark.parametrize('arguments', [dict(phase=None),dict(phase='other'),dict(phase=1),dict(application_url='https://example.invalid/'),dict(phase='definition',application_url=None)])
def test_phase_context_is_explicit_typed_data_not_a_silent_default(policy_source,tmp_path,public_runtime,arguments):
    result,calls,_=run_read(tmp_path,policy_source,'greenhouse',helper='core-schema',
        arguments=dict(CORE_CASES['greenhouse']['input'],**arguments),responses=[])
    assert result.returncode!=0 and json.loads(result.stderr)['code']=='ADAPTER_SCHEMA_INPUT' and not calls


@pytest.mark.parametrize('phase', [None,'prefill','definition'])
def test_definition_key_transform_does_not_rewrite_renderer_keys_or_legacy_merge(policy_source,tmp_path,public_runtime,phase):
    native=dict(key='question[]',label='',kind='text',required=False,options=[],value='kept',selector='#owned')
    arguments=dict(CORE_CASES['greenhouse']['input'],page_fields=[native])
    if phase is not None:arguments['phase']=phase
    response=dict(json=dict(questions=[dict(label='',required=True,fields=[dict(name='question[][]',type='input_text')])]))
    data,calls,rendered=core_read(tmp_path,policy_source,'greenhouse',arguments=arguments,responses=[response])
    assert data['status']=='available' and len(calls)==1
    assert data['fields'][0]['key']=='question[][]'
    assert data['page_fields']==[native] and data['merge']['matched']==0
    assert data['api_only']==data['fields']
    assert rendered['schema_resolver']['policy']['definition_key_transform']==dict(op='strip-suffix',suffix='[]')


@pytest.mark.parametrize('site', POLICIES)
@pytest.mark.parametrize('change', ['missing','nonterminal-normalizer'])
def test_definition_key_transform_requires_the_exact_existing_required_gaps_closure(policy_source,tmp_path,public_runtime,site,change):
    path=policy_source.root/'apply.py';tree=ast.parse(path.read_text())
    target=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='required_gaps')
    if change=='missing':tree.body.remove(target)
    else:
        normalizer=next(node.value for node in target.body if isinstance(node,ast.Assign) and
                        any(isinstance(name,ast.Name) and name.id=='key' for name in node.targets))
        normalizer.body.args[0]=ast.Constant(value=r'\[\]')  # Removes nonterminal suffixes too; not the recognized source operation.
    path.write_text(ast.unparse(tree))
    data,calls,rendered=core_read(tmp_path,Source(policy_source.root),site)
    assert data['status']=='available' and data['fields']==CORE_CASES[site]['fields'] and len(calls)==1
    assert 'policy' not in rendered['schema_resolver']
    assert not any(row.get('subset') for row in rendered['proof'])
    assert 'required_gaps' not in rendered['replacements'].get('apply.py',[])


@pytest.fixture
def board_source(policy_source):
    path=policy_source.root/'apply.py'
    path.write_text(path.read_text()+'\n'+(FIXTURES/'policy/company-normalization.py').read_text())
    return Source(policy_source.root)


@pytest.mark.parametrize('company,companies,expected',[
    (None,None,None),('',[],None),('Acme',None,None),('Acme',[],None),
    (' ACME\u00a0“Research” (required) ',[{'name':'Acme Research','ats':'greenhouse','board':'actual-token'}],'actual-token'),
    ('Acme',[{'name':'Acme','ats':'Greenhouse','board':'wrong'},{'name':'Acme','ats':'greenhouse','board':''},
             {'name':'Acme','ats':'greenhouse','board':'first'},{'name':'Acme','ats':'greenhouse','board':'last'}],'first'),
    ('Acme',[{'name':'Acme','ats':'greenhouse','board':0},{'name':'Acme','ats':'greenhouse','board':7}],'7'),
    ('Acme',[{'name':'Acme','ats':'greenhouse','board':False},{'name':'Acme','ats':'greenhouse','board':True}],'True'),
    ('Acme',[{'name':'Acme','ats':'greenhouse','board':[]},{'name':'Acme','ats':'greenhouse','board':['one','two']}],"['one', 'two']"),
    ('Acme',[{'name':'Acme','ats':'greenhouse','board':{}},{'name':'Acme','ats':'greenhouse','board':{'one':True}}],"{'one': True}"),
    ('Acme',[{'name':'Acme','ats':'greenhouse','board':1.0}],'1.0'),
    ('Acme',[{'name':'Acme','ats':'greenhouse','board':9007199254740993}],'9007199254740993'),
    ('Acme',[{'name':'Acme','ats':'greenhouse','board':{'2':'second','1':'first'}}],"{'2': 'second', '1': 'first'}"),
])
def test_company_board_snapshot_through_actual_public_cli(board_source,tmp_path,public_runtime,company,companies,expected):
    result,calls,rendered=run_read(tmp_path,board_source,'greenhouse',helper='greenhouse_board_for',
        arguments=dict(company=company,companies=companies),responses=[])
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['data']==expected and not calls
    assert 'greenhouse_board_for' in rendered['replacements']['apply.py']
    assert not {'greenhouse_prefill','form_definition','definition_blockers'} & set(rendered['replacements']['apply.py'])
    proof=next(row for row in rendered['proof'] if row['symbol']=='greenhouse_board_for' and 'subset' not in row)
    assert proof['source_sha256']==hashlib.sha256(ast.unparse(_policy_node(board_source,'apply','greenhouse_board_for')).encode()).hexdigest()


@pytest.mark.parametrize('arguments,expected',[
    ({'company':None},None),({'company':''},None),({'company':'','companies':False},None),
])
def test_company_board_short_circuit_does_not_read_snapshot(board_source,tmp_path,public_runtime,arguments,expected):
    result,calls,_=run_read(tmp_path,board_source,'greenhouse',helper='greenhouse_board_for',arguments=arguments,responses=[])
    assert result.returncode==0 and json.loads(result.stdout)['data']==expected and not calls


@pytest.mark.parametrize('arguments',[
    {'company':'Acme'}, {'company':'Acme','companies':False}, {'company':'Acme','companies':{}},
    {'company':'Acme','companies':[None]}, {'company':7,'companies':[]}, {'companies':[]},
    {'company':'Acme','companies':[],'path':'/outside.yaml'},
])
def test_company_board_missing_or_malformed_snapshot_is_typed(board_source,tmp_path,public_runtime,arguments):
    result,calls,_=run_read(tmp_path,board_source,'greenhouse',helper='greenhouse_board_for',arguments=arguments,responses=[])
    assert result.returncode!=0 and 'ADAPTER_CONTEXT_REQUIRED' in result.stdout+result.stderr and not calls


@pytest.mark.parametrize('change',['norm-body','lookup-body','norm-alias','norm-escape','re-mutation','re-alias','re-subscript','str-shadow','star-import'])
def test_company_lookup_drift_keeps_raw_schema_without_retirement(board_source,tmp_path,public_runtime,change):
    path=board_source.root/'apply.py';tree=ast.parse(path.read_text())
    if change in ('norm-body','lookup-body'):
        name='norm' if change=='norm-body' else 'greenhouse_board_for'
        next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==name).body.append(ast.Pass())
        path.write_text(ast.unparse(tree))
    else:path.write_text(path.read_text()+'\n'+{'norm-alias':'norm = lambda x: x','norm-escape':'norm_alias = norm\nnorm_alias.__code__ = (lambda x: x).__code__','re-mutation':'re.sub = lambda *a: "changed"',
        're-alias':'re_alias = re\nre_alias.sub = lambda *a: "changed"','re-subscript':'re.__dict__["sub"] = lambda *a: "changed"',
        'str-shadow':'str = lambda x: "changed"','star-import':'from opaque import *'}[change]+'\n')
    changed=Source(board_source.root);rendered=render_site_reads(changed,'greenhouse')
    if change in ('re-mutation','re-alias','re-subscript','str-shadow','star-import'):
        # Shared re.sub also changes norm_label/greenhouse_fields and their
        # merge dependency; replaced str or opaque star imports change its
        # globals too. A pristine detached raw schema is not that source.
        assert not rendered['command'] and not rendered['files'] and rendered['pending']
        assert not rendered['replacements'] and not rendered['proof'] and 'schema_resolver' not in rendered
        return
    assert 'source-schema-company.py' not in rendered['files'] and 'greenhouse_board_for' not in rendered['replacements']['apply.py']
    data,calls,_=core_read(tmp_path,changed,'greenhouse')
    assert data['status']=='available' and len(calls)==1


def test_company_snapshot_program_keeps_full_source_body_and_never_needs_originals(board_source,tmp_path,public_runtime):
    rendered=render_site_reads(board_source,'greenhouse')
    tree=ast.parse(rendered['files']['source-schema-company.py'])
    emitted={node.name:node for node in tree.body if isinstance(node,ast.FunctionDef)}
    original=copy.deepcopy(_policy_node(board_source,'apply','greenhouse_board_for'))
    local=next(index for index,node in enumerate(original.body) if isinstance(node,ast.Import))
    original.body[local]=ast.Assign(targets=[ast.Name(id='yaml',ctx=ast.Store())],value=ast.Name(id='_snapshot_yaml',ctx=ast.Load()))
    ast.fix_missing_locations(original)
    assert ast.dump(original,include_attributes=False)==ast.dump(emitted['greenhouse_board_for'],include_attributes=False)
    assert ast.dump(_policy_node(board_source,'apply','norm'),include_attributes=False)==ast.dump(emitted['norm'],include_attributes=False)
    assert {node.names[0].name for node in tree.body if isinstance(node,ast.Import)}=={'json','re','sys'}
    assert 'SOURCE_MUST_NOT_EXECUTE' not in rendered['files']['source-schema-company.py']
    rendered['files']['json.py']='raise AssertionError("ADAPTER_LOCAL_JSON_MUST_NOT_EXECUTE")\n'
    shutil.rmtree(board_source.root)
    result,calls,_=run_read(tmp_path,board_source,'greenhouse',helper='greenhouse_board_for',
        arguments=dict(company='Acme',companies=[dict(name='Acme',ats='greenhouse',board='exact')]),responses=[],generated=rendered)
    assert result.returncode==0 and json.loads(result.stdout)['data']=='exact' and not calls,result.stderr


def test_company_lookup_whole_proof_and_dependency_scope_survive_port_validation(board_source):
    from site_port_protocol import prepare_port
    rendered=render_site_reads(board_source,'greenhouse')
    port=prepare_port(board_source,'greenhouse','source-read',rendered)
    assert 'greenhouse_board_for' in port['replacements']['apply.py']
    assert port['file_hashes']['source-schema-company.py']==hashlib.sha256(rendered['files']['source-schema-company.py'].encode()).hexdigest()
    forged=copy.deepcopy(rendered);forged['replacements']['apply.py'].append('norm')
    with pytest.raises(Refused) as error:prepare_port(board_source,'greenhouse','source-read',forged)
    assert error.value.code=='ADAPTER_PORT_PROOF'


@pytest.fixture
def current_policy_source(policy_source):
    path=policy_source.root/'apply.py'
    lines=path.read_text().splitlines(keepends=True)
    node=_policy_node(policy_source,'apply','greenhouse_prefill')
    lines[node.lineno-1:node.end_lineno]=[(FIXTURES/'policy/greenhouse-current.py').read_text()]
    path.write_text(''.join(lines))
    return Source(policy_source.root)


def test_current_greenhouse_policy_adds_only_declared_prefill_reference_fallback(current_policy_source):
    rendered=render_site_reads(current_policy_source,'greenhouse')
    expected=copy.deepcopy(POLICIES['greenhouse'])
    expected['prefill'].update(url='current',fallback='record')
    assert rendered['schema_resolver']['policy']==expected
    proof=next(row for row in rendered['proof'] if row['symbol']=='greenhouse_prefill')
    node=_policy_node(current_policy_source,'apply','greenhouse_prefill')
    assert proof['scope']==proof['subset']=='schema-policy-metadata'
    assert proof['source_sha256']==hashlib.sha256(ast.unparse(node).encode()).hexdigest()
    assert 'greenhouse_prefill' not in rendered['replacements']['apply.py']


@pytest.mark.parametrize('primary,record,board,status,expected_job',[
    ('https://boards.greenhouse.io/fixture/jobs/42','https://boards.greenhouse.io/fixture/jobs/43',None,200,'42'),
    ('https://example.invalid/application','https://boards.greenhouse.io/fixture/jobs/43',None,200,'43'),
    ('https://example.invalid/application?gh_jid=42','https://boards.greenhouse.io/fixture/jobs/43','fixture',200,'42'),
    ('https://boards.greenhouse.io/fixture/jobs/42','https://boards.greenhouse.io/fixture/jobs/43',None,503,'42'),
    ('https://example.invalid/application','https://example.invalid/record',None,200,None),
])
def test_current_greenhouse_prefill_parses_current_then_record_before_one_fetch(current_policy_source,tmp_path,public_runtime,primary,record,board,status,expected_job):
    arguments=dict(phase='prefill',url=primary,record_url=record)
    if board is not None:arguments['board']=board
    responses=copy.deepcopy(CASES['greenhouse']['responses']);responses[0]['status']=status
    data,calls,_=core_read(tmp_path,current_policy_source,'greenhouse',arguments=arguments,responses=responses)
    assert len(calls)==int(expected_job is not None)
    if calls:assert '/jobs/'+expected_job+'?' in calls[0]['url']
    assert data['status']==('available' if expected_job is not None and status==200 else 'unavailable')
    assert data['evidence']['phase']=='prefill'


@pytest.mark.parametrize('phase',[None,'definition'])
def test_current_greenhouse_gate_keeps_definition_and_no_phase_fallback(current_policy_source,tmp_path,public_runtime,phase):
    arguments=dict(url='https://example.invalid/application',record_url='https://boards.greenhouse.io/fixture/jobs/43')
    if phase is not None:arguments['phase']=phase
    data,calls,_=core_read(tmp_path,current_policy_source,'greenhouse',arguments=arguments)
    assert data['status']=='available' and len(calls)==1 and '/jobs/43?' in calls[0]['url']


def test_current_greenhouse_wrapper_drift_omits_only_policy(current_policy_source,tmp_path,public_runtime):
    path=current_policy_source.root/'apply.py'
    tree=ast.parse(path.read_text())
    next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='greenhouse_prefill').body.append(ast.Pass())
    path.write_text(ast.unparse(tree))
    changed=Source(current_policy_source.root)
    rendered=render_site_reads(changed,'greenhouse')
    assert 'policy' not in rendered['schema_resolver']
    assert not any(row['symbol']=='greenhouse_prefill' for row in rendered['proof'])
    data,calls,_=core_read(tmp_path,changed,'greenhouse')
    assert data['status']=='available' and len(calls)==1
