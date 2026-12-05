"""Adapter routing, permission seams and static migration on disposable inputs."""
import environment
import hashlib
import json
from pathlib import Path

import pytest

from runtime import Refused
from site_adapters import SiteAdapters
from site_adapter_import import convert, plan_import
from test_form_reader import reader


@pytest.fixture
def adapters(tmp_path):
    site = tmp_path / 'clis/example'
    site.mkdir(parents=True)
    source = '(() => ({site:"example"}))\n'
    (site / 'reader.js').write_text(source)
    (site / 'NOTES.md').write_text('Automatic platform cautions.')
    (site / 'company.md').write_text('Company specific setup.')
    (site / 'role.md').write_text('Role specific questions.')
    commands = {name: dict(name=name, help=name + ' help') for name in ('search', 'detail', 'form', 'formfill', 'submit')}
    manifest = dict(version=1, opencli='2.0.3', site='example', platform=dict(version=2, commands=commands,
        reader=dict(path='reader.js', sha256=hashlib.sha256(source.encode()).hexdigest())),
        companies={'acme':dict(version=3, notes=['company.md'], commands={'form':dict(name='acme-form', help='Acme wizard')})},
        applications={'role':dict(version=4, notes=['role.md'], commands={'formfill':dict(name='role-fill', help='Role fill')})})
    (site / 'career.json').write_text(json.dumps(manifest))
    return SiteAdapters(tmp_path / 'clis'), site, manifest


def test_layer_precedence_notes_and_reader_digest(adapters):
    api, site, manifest = adapters
    knowledge = api.describe('example', company='acme', application='role')
    assert knowledge['commands']['form']['name'] == 'acme-form'
    assert knowledge['commands']['formfill']['name'] == 'role-fill'
    assert [layer['version'] for layer in knowledge['layers']] == [2, 3, 4]
    assert [note['text'] for note in knowledge['notes']] == ['Automatic platform cautions.', 'Company specific setup.', 'Role specific questions.']
    assert knowledge['reader']['path'] == str(site / 'reader.js')
    (site / 'reader.js').write_text('changed')
    with pytest.raises(Refused, match='differs'):
        api.describe('example')


def test_sign_in_jobs_route_and_owned_browser_hook(adapters, tmp_path, monkeypatch):
    api, site, _ = adapters
    entry = tmp_path / 'sign-in.mjs'
    entry.write_text('// fixture')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    calls = []
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return '{"ok":true,"data":{"filled":true}}'
    api.runner = run
    result = api.invoke('example', 'formfill', ['--value', 'fixture'])
    assert calls == [(['node', str(entry), 'run', 'jobs', '--site', 'example', '--', 'example', 'formfill', '--value', 'fixture'], {'structured_errors':True})]
    assert result['result']['data']['filled']
    context = object()
    def owned(request, *, context):
        assert request['reader']['sha256']
        assert request['knowledge']['notes']
        return context
    assert api.invoke('example', 'form', execute=owned, context=context)['result'] is context
    assert len(calls) == 1


def test_submit_never_uses_a_standing_grant_or_historical_ruling(adapters):
    api, _, _ = adapters
    called = []
    api.runner = lambda *args, **kwargs: called.append(args)
    for options in ({}, {'execute':lambda request:None}, {'context':{'grant':True}}):
        with pytest.raises(Refused) as error:
            api.invoke('example', 'submit', **options)
        assert error.value.code == 'CURRENT_REQUEST_REQUIRED'
    # An engine hook is responsible for validating its opaque ledger context.
    def engine(request, *, context):
        assert request['operation'] == 'submit'
        raise Refused('CURRENT_REQUEST_REQUIRED', 'Ledger refused a historical ruling.')
    with pytest.raises(Refused):
        api.invoke('example', 'submit', execute=engine, context={'ruling':{'approved':True}})
    assert not called


@pytest.mark.parametrize('value', ['--profile=other', '--sess=other', '--window', '--format=json'])
def test_routing_flags_refused_before_execution(adapters, value):
    api, _, _ = adapters
    with pytest.raises(Refused) as error:
        api.invoke('example', 'form', [value], execute=lambda *args, **kwargs:pytest.fail('executed'))
    assert error.value.code == 'ADAPTER_ARGS'


def test_notes_cannot_escape_with_paths_or_symlinks(adapters, tmp_path):
    api, site, manifest = adapters
    outside = tmp_path / 'outside.md'
    outside.write_text('Not adapter knowledge')
    (site / 'link.md').symlink_to(outside)
    for name in ['../outside.md', str(outside), 'link.md']:
        manifest['platform']['notes'] = [name]
        (site / 'career.json').write_text(json.dumps(manifest))
        with pytest.raises(Refused) as error:
            api.describe('example')
        assert error.value.code == 'ADAPTER_PATH'


@pytest.fixture
def source(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'form_page.py').write_text('BASE = "const text = x => x.textContent;"\n')
    (source / 'example_page.py').write_text('import form_page as FP\nSITE_JS = "const ROOT = () => document.querySelector(\\"form\\");"\nSTATE = "() => ({title: document.title, question: text(ROOT().querySelector(\\"label\\"))})"\n')
    (source / 'apply_example.py').write_text('import helper\ndef site_name(url):\n    return helper.name(url)\nraise RuntimeError("source code must never execute")\n')
    (source / 'helper.py').write_text('def name(url):\n    return url.split("/")[2]\n')
    native = source / 'opencli_adapters/searchboard'
    native.mkdir(parents=True)
    (native / 'search.js').write_text("import {cli} from '@jackwener/opencli/registry';\nimport {row} from './parse.js';\ncli({site:'searchboard',name:'search',browser:false,access:'read',args:[],description:'Fixture search',func:async()=>[row()]});\n")
    (native / 'parse.js').write_text("export const row=()=>({title:'Fixture engineer'});\n")
    return source


def test_converter_maps_hashes_preserves_closure_and_refuses_overwrite(source, tmp_path):
    before = plan_import(source)
    destination = tmp_path / 'staged/clis'
    receipt = convert(source, destination, domains={'example':'careers.example.invalid'})
    assert receipt['source'] == before == plan_import(source)
    assert receipt['complete'] is False
    assert receipt['pending']
    assert receipt['mapping']['example_page.py']
    for relative, expected in receipt['files'].items():
        assert hashlib.sha256((destination / relative).read_bytes()).hexdigest() == expected
    closure = json.loads((destination / 'example/migration/apply_example.json').read_text())
    assert set(closure['modules']) == {'apply_example.py', 'helper.py'}
    assert (destination / 'searchboard/parse.js').is_file()
    assert SiteAdapters(destination).describe('example')['reader']['source'].startswith('(() =>')
    with pytest.raises(Refused) as error:
        convert(source, destination, domains={'example':'careers.example.invalid'})
    assert error.value.code == 'ADAPTER_EXISTS'


def test_missing_domain_is_pending_and_local_js_escape_refuses(source, tmp_path):
    receipt = convert(source, tmp_path / 'first')
    assert any(row['reason'] == 'Missing verified domain' for row in receipt['pending'])
    assert not (tmp_path / 'first/example/career-form.js').exists()
    (source / 'opencli_adapters/searchboard/parse.js').write_text("import '../../escape.js';")
    with pytest.raises(Refused) as error:
        convert(source, tmp_path / 'second')
    assert error.value.code == 'ADAPTER_PATH'
    assert not (tmp_path / 'second').exists()


def test_generated_adapters_load_and_invoke_through_pinned_opencli(source, tmp_path, reader, browser_dependencies):
    import subprocess
    from reader_source import native_reader_source
    reader('<form><label>Favourite topic<input name="topic"></label><button>Submit application</button></form>')
    destination = tmp_path / '.opencli/clis'
    convert(source, destination, domains={'example':'careers.example.invalid'})
    def command(site, operation, arguments):
        result = subprocess.run(['node', str(Path(__file__).parent / 'testing/opencli_site_adapters.mjs'),
            browser_dependencies['opencli'], str(destination), site, operation, json.dumps(arguments)],
            env=reader.env, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)['result']
    assert command('searchboard', 'search', {}) == [{'title':'Fixture engineer'}]
    result = command('example', 'form', {'core-reader':native_reader_source()})
    assert result['site'] == {'title':'Fixture', 'question':'Favourite topic'}
    assert result['core']['fields'][0]['name'] == 'Favourite topic'
    assert reader.posts == []
