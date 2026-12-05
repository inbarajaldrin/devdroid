"""Adapter routing, permission seams and static migration on disposable inputs."""
import environment
import hashlib
import json
import ast
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from runtime import CODE, Refused
from site_adapters import SiteAdapters
from site_adapter_import import convert, plan_import
from test_form_reader import reader


def test_pure_helper_gate_allows_only_named_readonly_stdlib_additions(tmp_path):
    from site_helper_port import port_helpers
    tree=ast.parse('''
import difflib as matching
from datetime import date as day
def score(left,right):
    return matching.SequenceMatcher(None,left,right).ratio()
def elapsed(year,month,day_of_month):
    return (day.today()-day(year,month,day_of_month)).days
def unknown(value):
    return value.SequenceMatcher(None,"a","b").ratio()
def shadow(day):
    return day.today()
def disk():
    return open("personal.json").read()
def browser(page):
    return page.read()
''')
    ported=port_helpers(tree)
    assert ported['helpers']==['elapsed','score']
    assert set(ported['pending'])=={'unknown','shadow','disk','browser'}
    program=tmp_path/'helpers.py';program.write_text(ported['source'])
    def call(helper,arguments):
        result=subprocess.run([sys.executable,str(program)],input=json.dumps({'helper':helper,'arguments':arguments}),
                              text=True,capture_output=True,check=True)
        return json.loads(result.stdout)
    assert call('score',{'left':'robot','right':'robot'})==1.0
    assert call('elapsed',{'year':2000,'month':1,'day_of_month':1})==(date.today()-date(2000,1,1)).days

# This suite verifies the protocol; test_site_state.py exercises real normalization.
FIXTURE_NORMALIZER = '((core, observation) => ({...core,site_state:observation.state,site_fields:observation.fields}))'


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


@pytest.mark.parametrize('board', [None, '', ' board '])
def test_schema_descriptor_preserves_explicit_data_and_checks_closure(adapters,board):
    api,site,manifest=adapters
    resolver=dict(version=1,enabled=True,company='source-read',arguments=['--helper','core-schema'],
                  files={'reader.js':hashlib.sha256((site/'reader.js').read_bytes()).hexdigest()},
                  input_defaults={'board':board})
    manifest['platform']['schema_resolver']=resolver
    (site/'career.json').write_text(json.dumps(manifest))
    assert api.describe('example')['schema_resolver']==resolver
    (site/'reader.js').write_text('changed')
    with pytest.raises(Refused) as error:api.describe('example')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'


@pytest.mark.parametrize('defaults',[{'url':'https://other.invalid/'},{'profile':{}},{'board':False},[]])
def test_schema_descriptor_rejects_other_defaults(adapters,defaults):
    api,site,manifest=adapters
    manifest['platform']['schema_resolver']=dict(version=1,company='source-read',arguments=[],
        files={'reader.js':hashlib.sha256((site/'reader.js').read_bytes()).hexdigest()},input_defaults=defaults)
    (site/'career.json').write_text(json.dumps(manifest))
    with pytest.raises(Refused) as error:api.describe('example')
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'


@pytest.mark.parametrize('coverage',[False,{'version':True,'arguments':[]},{'version':1,'arguments':'claims'},
                                    {'version':1,'arguments':['\0']}])
def test_field_coverage_requires_explicit_data_command(adapters,coverage):
    api,site,manifest=adapters
    manifest['platform']['field_resolver']=dict(version=1,company='answer-bindings',arguments=['--helper','resolve-field'],
        files={'reader.js':hashlib.sha256((site/'reader.js').read_bytes()).hexdigest()},coverage=coverage)
    (site/'career.json').write_text(json.dumps(manifest))
    with pytest.raises(Refused) as error:api.describe('example')
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'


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
    context = dict(current_request_id='a'*32, posting_id='role', fill_digest='b'*64,
        review_digest='c'*64, material_digest='d'*64,
        browser=dict(handle='handle', tab='tab', account='jobs', site='example', context='owned-context'))
    with pytest.raises(Refused, match='Ledger refused'):
        api.invoke('example', 'submit', execute=engine, context=context)
    for bad in (True, {'grant':True}, {'current_request_id':'a'*32}, {**context, 'fill_digest':True}):
        with pytest.raises(Refused, match='requires the engine'):
            api.invoke('example', 'submit', execute=lambda *args, **kwargs:pytest.fail('bad context executed'), context=bad)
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
def source(tmp_path,monkeypatch,browser_dependencies):
    signin=tmp_path/'signin';package=signin/'opencli/node_modules/@jackwener/opencli'
    package.parent.mkdir(parents=True);package.symlink_to(browser_dependencies['opencli'],target_is_directory=True)
    (package.parent.parent/'commander').symlink_to(browser_dependencies['commander'],target_is_directory=True)
    monkeypatch.setenv('SIGN_IN_HOME',str(signin))
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(CODE.parent/'sign-in/scripts/sign-in.mjs'))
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
    assert receipt['complete'] is True
    assert not receipt['pending']
    assert receipt['mapping']['example_page.py']
    assert any(row['path']=='helper.py' for row in receipt['source']['dependencies'])
    assert receipt['mapping']['helper.py']
    for relative, expected in receipt['files'].items():
        assert hashlib.sha256((destination / relative).read_bytes()).hexdigest() == expected
    closure = json.loads((destination / 'example/migration/apply_example.json').read_text())
    assert set(closure['modules']) == {'apply_example.py', 'helper.py'}
    assert (destination / 'searchboard/parse.js').is_file()
    assert SiteAdapters(destination, normalizer=FIXTURE_NORMALIZER).describe('example')['reader']['source'].startswith('(async (hashFiles=')
    with pytest.raises(Refused) as error:
        convert(source, destination, domains={'example':'careers.example.invalid'})
    assert error.value.code == 'ADAPTER_EXISTS'


def test_missing_domain_is_pending_and_local_js_escape_refuses(source, tmp_path):
    receipt = convert(source, tmp_path / 'first')
    assert not any(row['reason'] == 'Missing verified domain' for row in receipt['pending'])
    assert receipt['binding_templates'][0]['domain_binding']=='observed-owned-context-at-use'
    assert (tmp_path/'first/example/page-reader.js').is_file()
    knowledge=SiteAdapters(tmp_path/'first',normalizer=FIXTURE_NORMALIZER).describe('example')
    assert knowledge['commands']['form']['engine_only'] and not knowledge['registration_needs']
    assert not (tmp_path / 'first/example/career-form.js').exists()
    (source / 'opencli_adapters/searchboard/parse.js').write_text("import '../../escape.js';")
    with pytest.raises(Refused) as error:
        convert(source, tmp_path / 'second')
    assert error.value.code == 'ADAPTER_PATH'
    assert not (tmp_path / 'second').exists()


def test_experience_orchestration_is_not_proven_by_a_repeater_primitive(tmp_path):
    source=tmp_path/'source';source.mkdir()
    (source/'apply_workday.py').write_text('def fill_my_experience(page,ctx,step):\n    return page.populate(ctx)\n')
    receipt=convert(source,tmp_path/'clis')
    check=next(check for check in receipt['binding_checks'] if check['symbol']=='fill_my_experience')
    assert check['status']=='requires-automation-proof'
    assert check['expected_effects']==['resume-upload','work-history-population','education-population','skills','links']
    assert not check['proof'] and not receipt['code_complete'] and not receipt['complete']


def test_ported_alias_data_helper_runs_publicly_and_hides_internal_closure_names(source,tmp_path):
    destination=tmp_path/'clis';receipt=convert(source,destination)
    api=SiteAdapters(destination)
    knowledge=api.describe('example')
    assert knowledge['commands']['detail']['browser'] is False and not knowledge['registration_needs']
    assert not any(row['reason']=='Missing verified domain for site data helpers' for row in receipt['pending'])
    def run(argv,**kwargs):
        reply=subprocess.run(argv,text=True,capture_output=True)
        assert reply.returncode==0,reply.stderr
        return reply.stdout
    api.runner=run
    result=api.invoke('example','detail',['--helper','site_name','--input',json.dumps({'url':'https://jobs.example.invalid/role'})])
    assert result['result']['data']=='jobs.example.invalid' and result['knowledge']['notes']
    program=destination/'example/apply-example-helpers.py'
    tree=ast.parse(program.read_text())
    internal=next(node.name for node in tree.body if isinstance(node,ast.FunctionDef) and node.name.startswith('_career_'))
    reply=subprocess.run([sys.executable,'-I',str(program)],input=json.dumps({'helper':internal,'arguments':{}}),text=True,capture_output=True)
    assert reply.returncode!=0 and 'ADAPTER_HELPER_MISSING' in reply.stderr


def test_native_registration_metadata_is_parsed_without_source_execution(source):
    from site_adapter_import import _command_metadata
    result=_command_metadata('''
throw Error("Original module initialization must not execute");
const origin="jobs.example.invalid";
const unrelated={domain:"api.example.invalid",name:"search"};
cli({site:"example",name:"search",domain:origin,browser:true,access:"read",
     description:"Read fixture jobs",args:[{name:"query"}],func:async()=>[]});
''')
    assert result==[{'site':'example','name':'search','domain':'jobs.example.invalid','browser':True,
                    'access':'read','description':'Read fixture jobs'}]


def test_source_change_during_conversion_writes_no_output(source,tmp_path,monkeypatch):
    import site_adapter_import
    original=site_adapter_import._page_program
    def changed(*args,**kwargs):
        result=original(*args,**kwargs)
        (source/'helper.py').write_text('def name(url):\n    return "changed"\n')
        return result
    monkeypatch.setattr(site_adapter_import,'_page_program',changed)
    with pytest.raises(Refused) as error:
        convert(source,tmp_path/'output',domains={'example':'careers.example.invalid'})
    assert error.value.code=='ADAPTER_SOURCE_CHANGED'
    assert not (tmp_path/'output').exists()


def test_relative_esm_closure_is_hashed_mapped_and_rechecked(source,tmp_path,monkeypatch):
    import site_adapter_import
    layer=source/'opencli_adapters/searchboard'
    (layer/'parse.js').write_text("export * as fixture from './helpers/data.mjs';\n")
    (layer/'helpers').mkdir()
    dependency=layer/'helpers/data.mjs'
    dependency.write_text("import './cycle.mjs';\nexport const row=()=>({title:'Fixture engineer'});\n")
    (layer/'helpers/cycle.mjs').write_text("import './data.mjs';\n")
    receipt=convert(source,tmp_path/'good')
    row=next(row for row in receipt['source']['dependencies'] if row['path'].endswith('/data.mjs'))
    assert row['kind']=='opencli-dependency' and row['sha256']==hashlib.sha256(dependency.read_bytes()).hexdigest()
    assert 'searchboard/helpers/data.mjs' in receipt['mapping'][row['path']]
    assert (tmp_path/'good/searchboard/helpers/data.mjs').read_bytes()==dependency.read_bytes()
    original=site_adapter_import.plan_import
    def changed(*args):
        result=original(*args)
        dependency.write_text("export const row=()=>({title:'changed'});\n")
        return result
    monkeypatch.setattr(site_adapter_import,'plan_import',changed)
    with pytest.raises(Refused) as error:convert(source,tmp_path/'changed')
    assert error.value.code=='ADAPTER_SOURCE_CHANGED' and not (tmp_path/'changed').exists()


def test_dependency_parser_rejects_nested_dynamic_import_without_reading_prose_as_code(source,tmp_path):
    dependency=source/'opencli_adapters/searchboard/parse.js'
    dependency.write_text('const prose="import(\\\"./not-a-dependency.mjs\\\")";\nexport const row=()=>({title:prose});\n')
    assert not plan_import(source)['dependencies'] or all('not-a-dependency' not in row['path'] for row in plan_import(source)['dependencies'])
    dependency.write_text('export async function row(){return 1 + await import("./dynamic.mjs");}\n')
    with pytest.raises(Refused) as error:convert(source,tmp_path/'output')
    assert error.value.code=='ADAPTER_DEPENDENCY' and not (tmp_path/'output').exists()


def test_core_replacement_records_semantics_without_claiming_a_site_binding_proof(tmp_path):
    from site_adapter_import import assert_complete
    source=tmp_path/'source';source.mkdir()
    (source/'workday_page.py').write_text('STATE="() => ({step: \\"Review\\"})"\nclass Page:\n    pass\ndef set_text(page,field,value):\n    page.fill(field,value)\n')
    receipt=convert(source,tmp_path/'output',domains={'workday':'careers.example.invalid'})
    assert receipt['code_complete'] and not receipt['complete'] and not receipt['pending']
    assert receipt['core_replacements']['workday_page.py']['set_text']['target']=='integrations.OpenCLIBrowser.fill'
    check=receipt['binding_checks'][0]
    assert check['source_sha256'] and check['proof'] and check['status']=='requires-visible-proof'
    with pytest.raises(Refused) as error:assert_complete(receipt)
    assert error.value.code=='ADAPTER_BINDING_UNPROVEN'


def test_static_field_binding_knowledge_is_loaded_and_supplied_with_observations(source,tmp_path):
    file=source/'apply_example.py'
    file.write_text('SPECS=[(r"^name$","name.full_name"),(r"^custom$","@computed","User-specific helper")]\n')
    destination=tmp_path/'output'
    receipt=convert(source,destination,domains={'example':'careers.example.invalid'})
    api=SiteAdapters(destination,normalizer=FIXTURE_NORMALIZER)
    knowledge=api.describe('example')
    assert knowledge['field_rules'][0]['profile_key']=='name.full_name'
    assert knowledge['field_rules'][1]['profile_key']=='@computed'
    assert 'name.full_name' in knowledge['reader']['source']
    assert 'field-rules.json' in receipt['sites']['example']['commands']['form']['help'] or (destination/'example/field-rules.json').is_file()


def test_normalizer_composition_uses_exact_shared_core_helpers():
    from site_adapters import compose_normalizer
    from root_actions import root_source
    source=compose_normalizer('((core, observation)=>({core, observation,structured:__STRUCTURED_FIELDS__,prompt:__PROMPT_READER__,roots:__DOM_ROOTS__}))')
    assert '__STRUCTURED_FIELDS__' not in source and '__PROMPT_READER__' not in source and '__DOM_ROOTS__' not in source
    assert root_source() in source


def test_opencli_version_comes_from_sign_in_source_or_installed_runtime(tmp_path,monkeypatch):
    import integrations
    from runtime import CODE
    from site_adapters import OPENCLI_VERSION,opencli_version
    assert OPENCLI_VERSION==json.loads((CODE.parent/'sign-in/browser/versions.json').read_text())['opencli']['version']
    installed=tmp_path/'runtime';(installed/'scripts').mkdir(parents=True);(installed/'browser').mkdir()
    entry=installed/'scripts/sign-in.mjs';entry.write_text('// fixture entrance')
    pin=installed/'browser/versions.json';pin.write_text(json.dumps({'opencli':{'version':'7.8.9'}}))
    monkeypatch.setattr(integrations,'script',lambda *args:str(entry))
    assert opencli_version(tmp_path/'career')=='7.8.9'
    pin.write_text('{}')
    with pytest.raises(Refused) as error:opencli_version(tmp_path/'career')
    assert error.value.code=='ADAPTER_OPENCLI_PIN'


def test_runtime_upgrade_accepts_generated_manifest_without_rewriting_it(adapters,tmp_path,monkeypatch):
    import site_adapters
    api,directory,manifest=adapters
    original=(directory/'career.json').read_bytes()
    code=tmp_path/'plugins/career';pin=code.parent/'sign-in/browser/versions.json';pin.parent.mkdir(parents=True)
    pin.write_text(json.dumps({'opencli':{'version':'2.0.4'}}))
    monkeypatch.setattr(site_adapters,'OPENCLI_VERSION',site_adapters.opencli_version(code))
    entry=tmp_path/'sign-in.mjs';entry.write_text('// stock current runtime fixture')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    calls=[]
    api.runner=lambda argv,**kwargs:(calls.append(argv) or '{"ok":true,"data":[]}')
    result=api.invoke('example','search')
    assert result['knowledge']['opencli']=='2.0.4' and result['knowledge']['generated_opencli']=='2.0.3'
    assert calls==[['node',str(entry),'run','jobs','--site','example','--','example','search']]
    assert (directory/'career.json').read_bytes()==original
    manifest.pop('opencli');(directory/'career.json').write_text(json.dumps(manifest))
    assert api.describe('example')['generated_opencli'] is None


def test_generic_future_form_requires_owned_hook_without_employer_registration(tmp_path):
    root=tmp_path/'clis/public';root.mkdir(parents=True)
    (root/'career.json').write_text(json.dumps({'version':1,'site':'public','platform':{'version':1,
        'commands':{'search':{'name':'search','help':'Read public jobs','browser':False,'transport':'public'}}}}))
    api=SiteAdapters(root.parent);knowledge=api.describe('public')
    assert not knowledge['registration_needs']
    assert all(knowledge['commands'][op]['engine_only'] for op in ('form','formfill','submit'))
    assert knowledge['capabilities']['form']['registration']=='on-first-application'
    context=object()
    result=api.invoke('public','form',execute=lambda request,context=None:(request,context),context=context)
    assert result['result'][0]['operation']=='form' and result['result'][1] is context
    with pytest.raises(Refused) as error:api.invoke('public','formfill')
    assert error.value.code=='ADAPTER_OWNED_BROWSER_REQUIRED'
    with pytest.raises(Refused) as error:api.invoke('public','submit',context={'grant':True})
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'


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
    assert result['site_state'] == {'title':'Fixture', 'question':'Favourite topic'}
    assert result['fields'][0]['name'] == 'Favourite topic'
    assert reader.posts == []


@pytest.fixture
def provider_adapters(tmp_path):
    from site_adapter_import import assert_complete
    source = Path(__file__).parent / 'fixtures/site-import-source'
    destination = tmp_path / '.opencli/clis'
    domains = {name:'careers.example.invalid' for name in ('workday','lever','smartrecruiters','ashby','greenhouse',
        'amazon','linkedin','indeed','meta','bamboohr','jobtoolz','workable','realhand')}
    receipt = convert(source, destination, domains=domains)
    assert_complete(receipt)
    return SiteAdapters(destination, normalizer=FIXTURE_NORMALIZER), receipt


def adapter_command(reader, browser_dependencies, adapters, site, command, arguments=None, *, succeeds=True):
    import subprocess
    result = subprocess.run(['node', str(Path(__file__).parent / 'testing/opencli_site_adapters.mjs'),
        browser_dependencies['opencli'], str(adapters.root), site, command, json.dumps(arguments or {})],
        env=reader.env, text=True, capture_output=True)
    if not succeeds:
        assert result.returncode != 0
        return result.stderr
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)['result']


PROVIDER_HTML = {
    'workday': '''<h1 data-automation-id="jobPostingHeader">Fixture engineer</h1>
      <ol data-automation-id="progressBar"><li data-automation-id="progressBarActiveStep"><label>1</label><label>My Information</label></li></ol>
      <form><div data-automation-id="formField-firstName"><label for="name">Name</label><input id="name"></div>
      <button type="button" data-automation-id="pageFooterNextButton">Save and Continue</button></form>''',
    'lever': '''<h2>Fixture engineer</h2><form id="application-form"><li class="application-question">
      <label class="application-label" for="name">Name</label><input id="name" name="name"></li>
      <button id="btn-submit">Submit application</button></form>''',
    'smartrecruiters': '''<h1>Application</h1><form><spl-input id="first-name-input"></spl-input>
      <label for="name">Extra name<input id="name"></label><button>Submit application</button></form>
      <script>document.querySelector('spl-input').attachShadow({mode:'open'}).innerHTML=
        '<label for="inner-name">Given name</label><input id="inner-name" aria-label="Given name" required>';</script>''',
    'ashby': '''<h1>Application</h1><form><label for="name">Name</label><input id="name" data-field-path="_systemfield_name">
      <button>Submit application</button></form>''',
    'greenhouse': '''<h1>Application</h1><form id="application_form"><label for="name">Name</label><input id="name" name="first_name">
      <button>Submit application</button></form>''',
}


@pytest.mark.parametrize('site', list(PROVIDER_HTML))
def test_provider_read_fill_and_submit_refusal_through_pinned_opencli(site, provider_adapters, reader, browser_dependencies):
    from reader_source import native_reader_source
    adapters, _ = provider_adapters
    reader(PROVIDER_HTML[site])
    page = adapter_command(reader, browser_dependencies, adapters, site, 'form', {'core-reader':native_reader_source()})
    assert any(field['name'] in ('Name', 'Extra name', 'Given name') for field in page['fields'])
    if site == 'workday':
        assert page['site_state']['step'] == 'My Information'
        helper = adapter_command(reader, browser_dependencies, adapters, site, 'form', {'helper':'options'})
        assert helper['options'] == []
    if site == 'lever':
        assert page['site_state']['on_form']
        helper = adapter_command(reader, browser_dependencies, adapters, site, 'form', {'helper':'fields'})
        assert any(field['label'] == 'Name' for field in helper)
    if site == 'smartrecruiters':
        assert any(field['label'] == 'Given name' for field in page['site_state'])
    filled = adapter_command(reader, browser_dependencies, adapters, site, 'formfill', {'selector':'#name', 'value':'Fixture Person'})
    assert filled['verified'] and reader.command('eval', 'document.querySelector("#name").value') == 'Fixture Person'
    # Descriptor is exactly the parent-owned reader extension interface.
    observed = reader.command('eval', '(async()=>{const core=await ('+native_reader_source()+')();return await ('+
        adapters.describe(site)['reader']['source']+')(true,{},core);})()')
    assert observed['fields'] and 'site_state' in observed
    assert 'CURRENT_REQUEST_REQUIRED' in adapter_command(reader, browser_dependencies, adapters, site, 'submit', succeeds=False)
    assert not reader.posts


def test_pure_workday_greenhouse_and_ashby_helpers_run_through_opencli(provider_adapters, reader, browser_dependencies):
    adapters, _ = provider_adapters
    reader('<h1>Fixture</h1>')
    def helper(site, function, values):
        command = adapters.describe(site)['commands']['detail']['name']
        return adapter_command(reader, browser_dependencies, adapters, site, command, {'helper':function,'input':json.dumps(values)})
    result = helper('workday', 'tenant_info', {'url':'https://example.wd5.myworkdayjobs.com/en-US/Engineering/job/Somewhere/Engineer_REQ-42'})
    assert result['tenant'] == 'example' and result['job_id'] == 'REQ-42'
    assert helper('greenhouse','parse_greenhouse',{'url':'https://boards.greenhouse.io/example/jobs/123'}) == ['example','123']
    fields = helper('ashby','ashby_fields',{'job':{'applicationForm':{'sections':[{'fieldEntries':[
        {'isRequired':True,'field':{'path':'test','title':'Favourite topic','type':'ShortText'}}]}]}}})
    assert fields[0]['label'] == 'Favourite topic' and fields[0]['required']
