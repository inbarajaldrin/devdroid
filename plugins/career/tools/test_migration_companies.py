"""Company/site conversion is one private transaction; registrations are metadata only."""
import environment
from dataclasses import replace
import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
import yaml

import migration
from migration import migrate, preview
from runtime import Refused, read_json
from test_migration import harness, move, legacy_default
from test_site_companies import public_runtime
from test_workflow import Browser, Agents, Text


@pytest.fixture
def company_import(move, monkeypatch):
    source, target, operations, calls = move
    material = source / 'harness'
    tools = material / 'tools'
    tools.mkdir()
    (tools / 'apply_fixture.py').write_text('raise RuntimeError("source must never execute")\n')
    original = {'companies':[{'name':'Nvidia', 'ats':'workday', 'board':'legacy-board',
                             'careers_url':'https://nvidia.jobs.example', 'domain':'robotics', 'require_domain':True,
                             'tier':1, 'referral':'Personal introduction', 'enabled':True,
                             'notes':'Site form caution', 'feed_recipe':{'url':'https://api.jobs.example/feed'}}],
                'title_filter':{'domain':['robotics', 'controls']}, 'location_filter':{'countries':['Kenya']}}
    settings = {'account':'old-jobs', 'resume':'../base/cv/main.pdf',
                'mail':{'enabled':False}, 'custom':{'keep':True}, 'feed_recipe':{'code':'legacy site config'}}
    (material / 'companies.yml').write_text(yaml.safe_dump(original, sort_keys=False))
    (material / 'settings.json').write_text(json.dumps(settings))
    state = {'public':False, 'pending':[], 'calls':[], 'bad_hash':False, 'source':original, 'settings':settings}
    def file_hashes(stage):
        return {row['path']:row['sha256'] for row in migration.inventory(stage) if row['kind'] == 'file'}
    def base(tools, stage):
        assert tools == material / 'tools'
        assert not stage.is_relative_to(Path.home() / '.opencli/clis')
        folder = stage / 'workday'
        folder.mkdir(parents=True)
        manifest = {'version':1, 'opencli':'2.0.3', 'site':'workday',
                    'platform':{'version':1, 'commands':{}}, 'companies':{}, 'applications':{}}
        if not state['public']:
            manifest['platform']['commands'] = {'form':{'name':'form', 'help':'Read observed form',
                'site':'platform-workday', 'domain':'nvidia.jobs.example', 'transport':'sign-in'}}
        (folder / 'career.json').write_text(json.dumps(manifest))
        (folder / 'base.js').write_text('// stable platform observations\n')
        return {'complete':True, 'pending':[], 'files':file_hashes(stage)}
    def companies(config, stage, *, source_root=None, templates=None, site_mapping=None):
        assert source_root == material
        assert config['settings'] == settings
        state['calls'].append({'stage':str(stage), 'templates':copy.deepcopy(templates), 'site_mapping':copy.deepcopy(site_mapping)})
        folder = stage / 'workday'
        folder.mkdir(exist_ok=True)
        manifest = read_json(folder / 'career.json', {'version':1, 'opencli':'2.0.3', 'site':'workday',
                    'platform':{'version':1, 'commands':{}}, 'companies':{}, 'applications':{}})
        command = {'name':'search' if state['public'] else 'form', 'help':'Company operation',
                   'site':'nvidia', 'domain':'nvidia.jobs.example', 'browser':not state['public'],
                   'transport':'public' if state['public'] else 'sign-in'}
        op = 'search' if state['public'] else 'form'
        manifest['companies']['nvidia'] = {'version':1, 'login':'nvidia', 'commands':{op:command}}
        (folder / 'career.json').write_text(json.dumps(manifest))
        (folder / 'company-nvidia.js').write_text('// company-owned layer\n')
        (folder / 'source.json').write_text(json.dumps(config))
        canonical = {k:v for k,v in original.items() if k != 'companies'}
        canonical['companies'] = [{'name':'Nvidia', 'login':'nvidia', 'adapter':'workday', 'adapter_company':'nvidia',
                                   'tier':1, 'referral':'Personal introduction', 'enabled':True, 'domain':'robotics', 'require_domain':True}]
        needs = [] if state['public'] or state['pending'] else [{'account':'jobs', 'site':'nvidia', 'domains':['nvidia.jobs.example'], 'required_for':['form']}]
        files = file_hashes(stage)
        if state['bad_hash']:
            files['workday/company-nvidia.js'] = '0' * 64
        return {'companies':canonical, 'settings':{k:v for k,v in settings.items() if k != 'feed_recipe'},
                'company_mapping':[{'index':0, 'name':'Nvidia', 'login':'nvidia', 'adapter':'workday',
                                    'adapter_company':'nvidia', 'source_sha256':migration.digest(original['companies'][0]),
                                    'files':['workday/company-nvidia.js'], 'registration_needs':needs,
                                    'pending':copy.deepcopy(state['pending'])}],
                'files':files, 'pending':copy.deepcopy(state['pending']), 'complete':not state['pending']}
    monkeypatch.setitem(sys.modules, 'site_adapter_import', SimpleNamespace(convert=base))
    monkeypatch.setitem(sys.modules, 'site_company_import', SimpleNamespace(convert_companies=companies))
    def carry(context):
        calls.append(('carry', copy.deepcopy(context)))
        return {'ok':True, 'registrations':copy.deepcopy(context['registration_needs'])}
    return source, target, replace(operations, carry=carry), calls, state


def test_combined_preview_apply_hashes_final_union_and_writes_only_canonical_configs(company_import):
    source, target, operations, calls, state = company_import
    plan = preview(source, company_templates={'fixture':{'url':'https://api.jobs.example/feed'}},
                   site_mapping={'Nvidia':{'adapter':'workday','login':'nvidia'}})
    assert not target.exists() and not (Path.home() / '.opencli').exists()
    adapter = plan['adapters']
    assert adapter['conversion']['files']['workday/career.json'] != adapter['files']['workday/career.json']
    # Postings no adapter routes get an empty starter adapter for their worker; the rest is the company union.
    starters = {row['adapter'] for row in adapter['site_bindings']['new_adapters']}
    assert {k:v for k,v in adapter['files'].items() if k.split('/')[0] not in starters} == adapter['company_conversion']['files']
    assert plan['registration_needs'] == [{'account':'jobs', 'site':'nvidia', 'domains':['nvidia.jobs.example'], 'required_for':['form']}]
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    canonical = yaml.safe_load((target / 'companies.yml').read_text())
    assert canonical == adapter['company_conversion']['companies']
    assert canonical['title_filter'] == {'domain':['robotics', 'controls']}
    assert canonical['companies'][0]['referral'] == 'Personal introduction'
    assert canonical['companies'][0]['domain'] == 'robotics' and canonical['companies'][0]['require_domain'] is True
    assert not migration.SITE_KEYS.intersection(canonical['companies'][0])
    settings = read_json(target / 'settings.json')
    assert settings['account'] == 'jobs' and settings['resume'] == 'resume/legacy/main.pdf'
    assert settings['mail'] == {'enabled':False} and settings['custom'] == {'keep':True}
    assert 'feed_recipe' not in settings
    raw = target / '.private/backups' / Path(result['attempt']).name / 'source/harness'
    assert yaml.safe_load((raw / 'companies.yml').read_text()) == state['source']
    assert read_json(raw / 'settings.json') == state['settings']
    assert not (target / 'tools').exists()
    published = Path.home() / '.opencli/clis'
    for name, expected in adapter['files'].items():
        assert migration.checksum(published / name) == expected
    journal = read_json(result['receipt'])
    assert journal['registrations'] == plan['registration_needs']
    assert all(item['templates'] == plan['company_templates'] and item['site_mapping'] == plan['site_mapping'] for item in state['calls'])


def test_public_company_only_feed_needs_no_new_login_or_registration_proof(company_import):
    source, target, operations, calls, state = company_import
    state['public'] = True
    # There need be no legacy application helper for a public-only feed.
    tool = source / 'harness/tools/apply_fixture.py'
    tool.unlink()
    tool.parent.rmdir()
    def carry(context):
        assert context['registration_needs'] == []
        calls.append(('carry', copy.deepcopy(context)))
        return {'ok':True}
    plan = preview(source)
    assert plan['adapters']['source_tools'] is None and not plan['registration_needs']
    assert plan['adapters']['conversion'] is None
    result = migrate(plan, confirmation=plan['digest'], operations=replace(operations, carry=carry))
    assert result['ok'] and read_json(target / 'settings.json')['account'] == 'old-jobs'
    assert not (Path.home() / '.devdroid/browser').exists()


@pytest.mark.parametrize('mutate', ['missing', 'platform', 'wrong-domain', 'extra-domain', 'wrong-operation', 'not-registered'])
def test_unproven_browser_registration_holds_before_publication_and_switch(company_import, mutate):
    source, target, operations, calls, state = company_import
    def carry(context):
        rows = copy.deepcopy(context['registration_needs'])
        if mutate == 'missing':
            return {'ok':True}
        if mutate == 'platform': rows[0]['site'] = 'workday'
        if mutate == 'wrong-domain': rows[0]['domains'] = ['api.jobs.example']
        if mutate == 'extra-domain': rows[0]['domains'].append('unreviewed.jobs.example')
        if mutate == 'wrong-operation': rows[0]['required_for'] = ['search']
        if mutate == 'not-registered': rows[0]['registered'] = False
        return {'ok':True, 'registrations':rows}
    plan = preview(source)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=replace(operations, carry=carry))
    assert not (Path.home() / '.opencli').exists() and not target.exists()
    assert 'switch' not in [name for name, _ in calls]
    journal = read_json(next(target.parent.glob('career-migrations/*/receipt.json')))
    assert journal['failure']['code'] == 'MIGRATION_REGISTRATIONS'
    assert journal['status'] == 'rolled_back'


def test_pending_company_mapping_is_retained_without_carry_or_publishing(company_import):
    source, target, operations, calls, state = company_import
    state['pending'] = [{'name':'Nvidia', 'code':'BINDING_PENDING', 'reason':'Unknown application origin'}]
    plan = preview(source)
    assert plan['registration_needs'] == []
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=operations)
    assert not (Path.home() / '.opencli').exists() and 'carry' not in [name for name,_ in calls]
    journal = read_json(next(target.parent.glob('career-migrations/*/receipt.json')))
    assert journal['adapters']['company_conversion']['pending'] == state['pending']


def test_company_hash_mismatch_refuses_preview_before_any_external_effect(company_import):
    source, target, operations, calls, state = company_import
    state['bad_hash'] = True
    with pytest.raises(Refused) as error:
        preview(source)
    assert error.value.code == 'MIGRATION_BYTES' and not calls
    assert not target.exists() and not (Path.home() / '.opencli').exists()


def test_options_and_external_adapter_edits_are_bound_to_exact_preview(company_import):
    source, target, operations, calls, state = company_import
    plan = preview(source, site_mapping={'Nvidia':{'login':'nvidia'}})
    plan['site_mapping']['Nvidia']['login'] = 'unreviewed-site'
    with pytest.raises(Refused) as error:
        migrate(plan, confirmation=plan['digest'], operations=operations)
    assert error.value.code == 'MIGRATION_CONFIRM' and not calls
    plan = preview(source)
    published = Path.home() / '.opencli/clis/workday/company-nvidia.js'
    published.parent.mkdir(parents=True)
    published.write_text('Later personal commands')
    with pytest.raises(Refused) as error:
        migrate(plan, confirmation=plan['digest'], operations=operations)
    assert error.value.code == 'MIGRATION_STALE'
    assert published.read_text() == 'Later personal commands' and not calls


def test_company_publication_rollback_retains_new_versions_and_restores_originals(company_import):
    source, target, operations, calls, state = company_import
    published = Path.home() / '.opencli/clis/workday/company-nvidia.js'
    published.parent.mkdir(parents=True)
    published.write_bytes(b'personal company code\x00\xff')
    def health(context):
        assert published.read_text().startswith('// company-owned')
        raise RuntimeError('fixture health failure')
    plan = preview(source)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=replace(operations, health=health))
    assert published.read_bytes() == b'personal company code\x00\xff'
    receipt = next(target.parent.glob('career-migrations/*/receipt.json'))
    assert (receipt.parent / 'adapters-after/workday/company-nvidia.js').is_file()
    assert (receipt.parent / 'retained-home/companies.yml').is_file()


@pytest.fixture
def real_company_source(move):
    source, target, operations, calls = move
    material = source / 'harness'
    def configure(config):
        (material / 'companies.yml').write_text(yaml.safe_dump(config, sort_keys=False))
    def carry(context):
        calls.append(('carry', copy.deepcopy(context)))
        return {'ok':True, 'registrations':copy.deepcopy(context['registration_needs'])}
    return source, target, replace(operations, carry=carry), calls, material, configure


def test_real_public_company_hook_preserves_focus_and_requires_no_login(real_company_source):
    source, target, operations, calls, material, configure = real_company_source
    config = {'title_filter':{'domain':['simulation']}, 'companies':[{
        'name':'Public', 'feed_recipe':{'url':'https://api.example.invalid/jobs', 'items':'jobs', 'fields':{'title':'title','url':'url'}},
        'domain':'simulation', 'require_domain':True, 'enabled':True, 'tier':2, 'referral':'Personal note'}]}
    configure(config)
    plan = preview(source)
    assert plan['adapters']['complete'] and not plan['registration_needs']
    assert plan['adapters']['conversion'] is None
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    company = yaml.safe_load((target / 'companies.yml').read_text())['companies'][0]
    assert company['domain'] == 'simulation' and company['require_domain'] is True and company['enabled'] is True
    assert company['referral'] == 'Personal note' and 'feed_recipe' not in company
    assert not (Path.home() / '.devdroid/browser').exists()
    assert result['ok'] and not any(row['registration_needs'] for row in plan['adapters']['company_conversion']['company_mapping'])


def test_real_two_company_reader_closures_preserve_template_and_exact_bound_origins(real_company_source):
    source, target, operations, calls, material, configure = real_company_source
    tools = material / 'tools'
    tools.mkdir()
    (tools / 'workday_page.py').write_text('STATE=' + repr("() => ({step: 'Review'})") + '\nFIELDS=' + repr('() => []') + '\n')
    configure({'companies':[{'name':name, 'ats':'workday', 'feed_recipe':{'url':'https://api.example.invalid/' + name.lower(),
                    'items':'jobs', 'fields':{'title':'title','url':'url'}}} for name in ('Alpha','Beta')]})
    mapping = {'Alpha':{'login':'alpha-site','domains':['alpha.wd5.example.invalid']},
               'Beta':{'login':'beta-site','domains':['beta.wd5.example.invalid']}}
    before = copy.deepcopy(mapping)
    plan = preview(source, site_mapping=mapping)
    adapter = plan['adapters']
    assert mapping == before
    base = adapter['conversion']
    assert not base['pending'] and base['complete']
    template = next(row for row in base['binding_templates'] if row['source'] == 'workday_page.py')
    assert template['engine_only'] and template['reader_sha256'] == base['files']['workday/page-reader.js']
    assert adapter['unresolved_base_pending'] == [] and adapter['complete']
    assert len(adapter['resolved_base_bindings']) == 2
    assert plan['registration_needs'] == [
        {'account':'jobs', 'site':site, 'domains':[domain], 'required_for':['form','formfill','submit']}
        for site,domain in [('alpha-site','alpha.wd5.example.invalid'),('beta-site','beta.wd5.example.invalid')]]
    for proof in adapter['resolved_base_bindings']:
        assert proof['source_sha256'] == migration.checksum(tools / proof['source'])
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    from site_adapters import SiteAdapters
    api = SiteAdapters(Path.home() / '.opencli/clis')
    for layer,site,domain in [('alpha','alpha-site','alpha.wd5.example.invalid'),('beta','beta-site','beta.wd5.example.invalid')]:
        actual = api.describe('workday', company=layer)
        assert actual['login'] == site and actual['commands']['form']['site'] == layer
        assert actual['commands']['form']['domain'] == domain
    assert read_json(result['receipt'])['adapters']['conversion']['pending'] == adapter['conversion']['pending']


def test_real_observed_posting_binding_is_digest_bound_without_mutating_caller_mapping(real_company_source):
    source, target, operations, calls, material, configure = real_company_source
    tools = material / 'tools'
    tools.mkdir()
    (tools / 'lever_page.py').write_text('STATE=' + repr("() => ({step: 'Apply'})") + '\nFIELDS=' + repr('() => []') + '\n')
    configure({'companies':[{'name':'Observed', 'ats':'lever', 'board':'observed',
        'feed_recipe':{'url':'https://api.example.invalid/jobs','items':'jobs','fields':{'title':'title','url':'url'}}}]})
    posting = material / 'data/postings/observed.json'
    posting.write_text(json.dumps({'id':'observed','company':'Observed','title':'Role','status':'queued',
                                  'url':'https://jobs.lever.co/observed/role-one','first_seen':'2026-12-01'}))
    mapping = {}
    plan = preview(source, site_mapping=mapping)
    assert mapping == {} and plan['site_mapping'] == {}
    proposed = plan['adapters']['company_conversion']['proposed_site_mapping']['Observed']
    assert proposed['domains'] == ['jobs.lever.co']
    assert proposed['domain_evidence'][0]['sha256'] == migration.checksum(posting)
    assert plan['adapters']['complete'] and not plan['adapters']['unresolved_base_pending']
    migrate(plan, confirmation=plan['digest'], operations=operations)
    assert yaml.safe_load((target / 'companies.yml').read_text())['companies'][0]['login'] == 'observed'
    assert read_json(target / 'data/postings/observed.json')['status'] == 'new'


def test_real_unknown_application_origin_is_pending_without_api_host_account_guess(real_company_source):
    source, target, operations, calls, material, configure = real_company_source
    tools = material / 'tools'
    tools.mkdir()
    (tools / 'workday_page.py').write_text('STATE="() => ({})"\nFIELDS="() => []"\n')
    configure({'companies':[{'name':'Unbound', 'ats':'workday',
        'feed_recipe':{'url':'https://api.example.invalid/jobs','items':'jobs','fields':{'title':'title','url':'url'}}}]})
    plan = preview(source)
    assert not plan['adapters']['complete'] and plan['adapters']['company_conversion']['binding_pending']
    assert plan['registration_needs'] == []
    with pytest.raises(Refused):
        migration.check_readiness(plan, operations=operations)
    assert not calls and not target.exists()


def test_company_binding_keeps_first_use_template_and_unsupported_helpers_pending(real_company_source):
    source, target, operations, calls, material, configure = real_company_source
    tools = material / 'tools'
    tools.mkdir()
    (tools / 'workday_page.py').write_text('STATE="() => ({})"\nFIELDS="() => []"\n')
    (tools / 'apply_unknown.py').write_text('def unknown_side_effect():\n    open("source-must-not-be-written", "w").write("never execute source")\n')
    configure({'companies':[{'name':name,'ats':'workday','feed_recipe':{'url':'https://api.example.invalid/jobs','items':'jobs',
                'fields':{'title':'title','url':'url'}}} for name in ('Alpha','Beta')]})
    plan = preview(source, site_mapping={'Alpha':{'domains':['alpha.jobs.example.invalid']}})
    adapter = plan['adapters']
    assert len(adapter['resolved_base_bindings']) == 1 and not adapter['complete']
    template = next(row for row in adapter['conversion']['binding_templates'] if row['source'] == 'workday_page.py')
    assert template['engine_only'] and template['reader_sha256'] == adapter['conversion']['files']['workday/page-reader.js']
    assert any(row.get('name') == 'Beta' for row in adapter['company_conversion']['binding_pending'])
    # An unported helper is kept as notes in its adapter (Q13b), not executed and not a command.
    assert any(row.get('source') == 'apply_unknown.py' and row['notes'] == 'unknown/NOTES.md' for row in adapter['notes_only'])
    assert plan['registration_needs'] == [{'account':'jobs','site':'alpha','domains':['alpha.jobs.example.invalid'],
                                            'required_for':['form','formfill','submit']}]
    with pytest.raises(Refused):
        migration.check_readiness(plan, operations=operations)
    assert not calls


@pytest.mark.parametrize('field,value', [('sha256','0'*64), ('value','https://jobs.lever.co/forged/role'), ('company_index',99)])
def test_observed_host_receipt_cannot_forge_source_evidence(real_company_source, monkeypatch, field, value):
    import site_company_import
    source, target, operations, calls, material, configure = real_company_source
    (material / 'tools').mkdir()
    (material / 'tools/lever_page.py').write_text('STATE="() => ({})"\nFIELDS="() => []"\n')
    configure({'companies':[{'name':'Observed','ats':'lever','board':'observed','feed_recipe':{
        'url':'https://api.example.invalid/jobs','items':'jobs','fields':{'title':'title','url':'url'}}}]})
    posting = material / 'data/postings/observed.json'
    posting.write_text(json.dumps({'id':'observed','company':'Observed','title':'Role','status':'queued',
                                  'url':'https://jobs.lever.co/observed/role','first_seen':'2026-12-01'}))
    convert = site_company_import.convert_companies
    def forged(*args, **kwargs):
        result = convert(*args, **kwargs)
        result['proposed_site_mapping']['Observed']['domain_evidence'][0][field] = value
        return result
    monkeypatch.setattr(site_company_import, 'convert_companies', forged)
    with pytest.raises(Refused) as error:
        preview(source)
    assert error.value.code == 'MIGRATION_BINDINGS' and not calls and not target.exists()


def test_real_manual_targets_keep_nonblocking_limitations_and_enabled_choice(real_company_source):
    source, target, operations, calls, material, configure = real_company_source
    configure({'companies':[{'name':'Manual contact','ats':'custom','careers_url':'https://company.example.invalid',
                             'domain':'robot-learning','require_domain':True,'enabled':True}]})
    plan = preview(source)
    converted = plan['adapters']['company_conversion']
    assert converted['complete'] and converted['limitations'] and not converted['pending']
    assert converted['company_mapping'][0]['capabilities']['search']['status'] == 'unsupported'
    assert plan['adapters']['complete'] and plan['registration_needs'] == []
    migrate(plan, confirmation=plan['digest'], operations=operations)
    row = yaml.safe_load((target / 'companies.yml').read_text())['companies'][0]
    assert row['enabled'] is True and row['domain'] == 'robot-learning' and row['require_domain'] is True


def test_real_saved_platforms_and_source_cadence_stay_outside_active_site_config(real_company_source):
    source, target, operations, calls, material, configure = real_company_source
    # Platform-only source needs the company hook even when companies/tools are absent.
    cadence = {'company_ats_api':'daily','company_browser':'every 3 days','platforms':'every 3 days','digest':'after each run'}
    (material / 'platforms.yml').write_text(yaml.safe_dump({'cadence':cadence, 'platforms':[
        {'name':'Email sources','method':'manual','saved_searches':['Robotics roles'], 'notes':'Personal source instructions'},
        {'name':'Disabled board','enabled':False,'method':'public-page','saved_searches':['Saved disabled query']} ]}, sort_keys=False))
    plan = preview(source)
    company = plan['adapters']['company_conversion']
    assert company['platform_settings']['cadence'] == cadence
    assert company['platform_mapping'][0]['limitations']
    assert company['complete'] and plan['adapters']['audit']['platforms'] == 2
    expected_sources = [{'name':'Email sources','adapter':'email-sources','enabled':True,'channel':'manual'},
                        {'name':'Disabled board','adapter':'disabled-board','enabled':False,'channel':'public-page'}]
    assert plan['adapters']['source_selections'] == expected_sources
    assert set(plan['adapters']['audit']['source_cadence_keys']) == set(cadence)
    migrate(plan, confirmation=plan['digest'], operations=operations)
    assert read_json(target / 'settings.json')['source_cadence'] == cadence
    assert read_json(target / 'settings.json')['sources'] == expected_sources
    assert not (target / 'platforms.yml').exists()
    from site_adapters import SiteAdapters
    knowledge = SiteAdapters(Path.home() / '.opencli/clis').describe('email-sources')
    assert knowledge['searches'][0]['query'] == 'Robotics roles'
    assert knowledge['registration_needs'] == []


@pytest.mark.parametrize('choices', [[], ['linkedin'], [{'name':'My explicit selection','adapter':'personal','enabled':False,'company':'anonymous','channel':'anonymous'}]])
def test_existing_source_choices_remain_exact_even_with_other_imported_platforms(real_company_source, choices):
    source, target, operations, calls, material, configure = real_company_source
    settings = read_json(material / 'settings.json', {})
    settings['sources'] = choices
    (material / 'settings.json').write_text(json.dumps(settings))
    (material / 'platforms.yml').write_text(yaml.safe_dump({'platforms':[
        {'name':'Other source','method':'manual','saved_searches':['Saved source query']}]}))
    plan = preview(source)
    assert plan['adapters']['source_selections'] is None
    migrate(plan, confirmation=plan['digest'], operations=operations)
    assert read_json(target / 'settings.json')['sources'] == choices


def test_native_source_recipe_and_parser_move_to_opencli_with_raw_backup(legacy_default, public_runtime):
    source, operations, calls = legacy_default
    (source / 'recipes').mkdir()
    (source / 'feed.yml').write_text('url: https://feed.example.invalid/jobs\nparser: recipes/parse.js\n')
    (source / 'recipes/parse.js').write_text('export default data=>data.rows.map(row=>({title:row.label,url:row.link}));\n')
    original = {'companies':[{'name':'Native target','feed_recipe':'feed.yml','domain':'simulation','require_domain':True}]}
    (source / 'companies.yml').write_text(yaml.safe_dump(original))
    plan = preview(source)
    assert plan['adapters']['complete'] and not plan['registration_needs']
    assert plan['adapters']['company_conversion']['source_files']['recipes/parse.js'] == migration.checksum(source / 'recipes/parse.js')
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    row = yaml.safe_load((source / 'companies.yml').read_text())['companies'][0]
    assert row['domain'] == 'simulation' and row['require_domain'] is True and 'feed_recipe' not in row
    assert read_json(source / 'settings.json')['resume'] == 'resume/resume.pdf'
    assert not (source / 'recipes').exists() and not (source / 'feed.yml').exists()
    raw = source / '.private/backups' / Path(result['attempt']).name / 'source'
    assert yaml.safe_load((raw / 'companies.yml').read_text()) == original
    assert (raw / 'recipes/parse.js').is_file()


def test_native_search_registration_queries_and_source_selection_compose(real_company_source, public_runtime):
    source, target, operations, calls, material, configure = real_company_source
    native = material / 'tools/opencli_adapters/linkedin'
    native.mkdir(parents=True)
    marker = material / 'must-not-execute'
    (native / 'search.js').write_text("import {cli} from '@jackwener/opencli/registry';\n"
        "import fs from 'node:fs';\nfs.writeFileSync(" + json.dumps(str(marker)) + ",'bad');\n"
        "cli({site:'linkedin',name:'search',domain:'www.linkedin.com',browser:true,access:'read',args:[],func:async()=>[]});\n")
    (material / 'platforms.yml').write_text(yaml.safe_dump({'platforms':[
        {'name':'LinkedIn','method':'bridge-adapter','saved_searches':['robotics intern']},
        {'name':'Manual disabled','method':'public-page','enabled':False,'saved_searches':['control systems']}]}))
    plan = preview(source)
    assert plan['adapters']['complete'] and not marker.exists()
    needs = [{'account':'jobs','site':'linkedin','domains':['www.linkedin.com'],'required_for':['search']}]
    assert plan['registration_needs'] == needs
    assert plan['adapters']['company_conversion']['platform_mapping'][0]['registration_needs'] == needs
    migrate(plan, confirmation=plan['digest'], operations=operations)
    assert not marker.exists()
    assert read_json(target / 'settings.json')['sources'] == [
        {'name':'LinkedIn','adapter':'linkedin','enabled':True,'channel':'bridge-adapter'},
        {'name':'Manual disabled','adapter':'manual-disabled','enabled':False,'channel':'public-page'}]
    from site_adapters import SiteAdapters
    api = SiteAdapters(Path.home() / '.opencli/clis')
    assert api.describe('linkedin')['searches'][0]['query'] == 'robotics intern'
    assert api.describe('manual-disabled')['enabled'] is False
    assert not (public_runtime / 'accounts.json').exists()


@pytest.mark.parametrize('existing_channel', [None, {'enabled':False,'quota':7}, {'enabled':True,'quota':3}])
def test_imported_platform_selection_reaches_scheduled_gather_with_preserved_intake_choice(
        real_company_source, public_runtime, monkeypatch, existing_channel):
    import daily_run
    import integrations
    import subprocess
    from schedule import tick
    source, target, operations, calls, material, configure = real_company_source
    native = material / 'tools/opencli_adapters/saved-source'
    native.mkdir(parents=True)
    (native / 'search.js').write_text("import {cli} from '@jackwener/opencli/registry';\n"
        "cli({site:'saved-source',name:'search',browser:false,access:'read',args:[{name:'query',positional:true,required:true}],"
        "func:async(args)=>[{title:args.query,url:'https://jobs.example.invalid/'+encodeURIComponent(args.query)}]});\n")
    settings = read_json(material / 'settings.json', {})
    settings.update(daily_run={'enabled':True,'gather':True}, roles={'run-agent':{'enabled':False}})
    if existing_channel is not None:
        settings['intake_channels'] = {'public-page':existing_channel}
    (material / 'settings.json').write_text(json.dumps(settings))
    (material / 'platforms.yml').write_text(yaml.safe_dump({'cadence':{'platforms':'every 3 days'},'platforms':[
        {'name':'Saved source','method':'public-page','saved_searches':['robotics intern','simulation intern']},
        {'name':'Manual source','method':'manual','saved_searches':['Personal manual search']},
        {'name':'Disabled source','method':'public-page','enabled':False,'saved_searches':['Do not run']}]}))
    plan = preview(source)
    adapter = plan['adapters']
    assert adapter['intake_channel_choices'] == ({'public-page':{'enabled':True}} if existing_channel is None else {})
    assert bool(adapter['source_channel_holds']) == (existing_channel is not None and existing_channel['enabled'] is False)
    assert 'manual' not in adapter['intake_channel_choices']
    migrate(plan, confirmation=plan['digest'], operations=operations)
    saved = read_json(target / 'settings.json')
    assert saved['intake_channels'] == {'public-page':existing_channel if existing_channel is not None else {'enabled':True}}
    assert saved['roles'] == settings['roles'] and saved['daily_run'] == settings['daily_run']
    from workflow import Workflow
    flow = Workflow(target, browser=Browser(), agents=Agents(), text=Text())
    searched = []
    def run(argv, **kwargs):
        assert 'site-adapter-public.mjs' in argv[1], 'Only disposable public OpenCLI code may run in this fixture'
        searched.append(argv)
        result = subprocess.run(argv, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        return result.stdout
    monkeypatch.setattr(integrations, 'run', run)
    instant = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
    def scheduled(at):
        return tick(target, instant=at, daily=lambda root,instant:daily_run.run_daily(root, workflow=flow, instant=instant))
    result = scheduled(instant)
    assert result['daily']['completed_at'] == instant.isoformat()
    run_receipt = read_json(target / 'data/daily-run.json')
    sources = run_receipt['steps'][0]['result']['sources']
    expected = 'intake_disabled' if existing_channel is not None and existing_channel['enabled'] is False else 'completed'
    assert [row['state'] for row in sources] == [expected, 'manual', 'disabled']
    if expected == 'completed':
        assert len(searched) == 2
        queue = daily_run.forwarded_queue(target)
        assert {row['evidence']['query'] for row in queue} == {'robotics intern','simulation intern'}
        assert {row['channel'] for row in queue} == {'public-page'}
        assert all(row['state'] == 'pending' for row in queue)
        scheduled(instant + timedelta(days=1))
        assert len(searched) == 2
        scheduled(instant + timedelta(days=3))
        assert len(searched) == 4
    else:
        assert not searched and not (target / '.private/search-sources.json').exists()
    assert not flow.browser.opened and not flow.browser.writes and not flow.browser.clicks
    assert not (target / '.private/current-requests').exists()
