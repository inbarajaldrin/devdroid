"""Installed data resolvers participate in real planning and current-request execution."""
import environment
import copy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest
import yaml

import integrations
import tap_actions
import work_requests
from runtime import Refused, read_json, write_json
from site_adapters import OPENCLI_VERSION, SiteAdapters
from site_adapter_import import Source
from site_answer_bindings import render_answer_bindings
from test_site_companies import public_runtime
from test_form_reader import reader
from test_workflow import Agents, Browser, Text, seed, system
from workflow import Workflow
from testing.company_cli import company_cli


@pytest.fixture
def resolver(system, tmp_path, monkeypatch, public_runtime):
    home = tmp_path / 'adapters-home'
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    adapter = home / '.opencli/clis/fixture-answers'
    adapter.mkdir(parents=True)
    (adapter / 'package.json').write_text('{"type":"module"}')
    source = """import {cli} from '@jackwener/opencli/registry';
cli({site:'fixture-answers',name:'bound-answers',browser:false,access:'read',description:'Fixture resolver',
args:[{name:'helper',type:'string'},{name:'input',type:'string'},{name:'context',type:'string'}],
func:async args=>{const {field}=JSON.parse(args.input),context=JSON.parse(args.context);
if('current_request_id' in context || 'browser' in context || 'grant' in context)throw Error('Data only');
if(field.id!=='available')return {matched:false};
return {matched:true,value:context.profile.availability?.start ?? null,missing:!context.profile.availability?.start,
meaning:'availability start',source:'explicit profile snapshot'};}});
"""
    (adapter / 'bound-answers.js').write_text(source)
    write_json(adapter / 'career.json', dict(version=1, opencli=OPENCLI_VERSION, site='fixture-answers',
        platform=dict(version=1, commands={}, field_resolver=dict(version=1, enabled=True,
            company='answer-bindings', arguments=['--helper', 'resolve-field'], context_schema={'required': ['profile']},
            files={'bound-answers.js': hashlib.sha256(source.encode()).hexdigest()})),
        companies={'answer-bindings': dict(version=1, commands={'detail': dict(name='bound-answers', site='fixture-answers',
            browser=False, transport='public', help='Resolve an observed field from explicit data')})}))
    profile = system.profile();profile['availability'] = {'start': '2027-02-01'}
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    system.browser.fields.append(dict(name='Available date', id='available', aid='observed-start', type='text', required=True, value=''))
    rec = system.record('job-one');rec['adapter'] = 'fixture-answers';system.save(rec)
    def run(argv, **kwargs):
        assert 'site-adapter-public.mjs' in argv[1]
        result = subprocess.run(argv, text=True, capture_output=True)
        if result.returncode:
            failure=json.loads(result.stderr)
            raise Refused(failure['code'],failure['error'])
        return result.stdout
    monkeypatch.setattr(integrations, 'run', run)
    return adapter


def test_resolved_value_reaches_fill_then_real_proposal_and_exact_current_request(resolver, system, monkeypatch):
    settings = read_json(system.root / 'settings.json');settings['review_mode'] = 'one_tap'
    write_json(system.root / 'settings.json', settings)
    system.settings = settings
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    row = next(row for row in system.fill('job-one')['rows'] if row['name'] == 'Available date')
    assert row['value'] == '2027-02-01' and row['source'] == 'adapter data' and row['material_dependent']
    system.dispatch('park', 'job-one')
    seed(system, 'fresh', adapter='fixture-answers')
    proposed = system.dispatch('propose', 'fresh', template_id='job-one')
    assert proposed['state'] == 'proposed', proposed
    assert next(row for row in proposed['approved_content']['rows'] if row['name'] == 'Available date')['value'] == '2027-02-01'
    shown = tap_actions.preview(system, ['fresh'])
    requested = tap_actions.today(system, ['fresh'], by='phone', seen=shown['seen'], dispatcher=lambda *a, **k: {'ok': True, 'state': 'queued'})
    contexts = []
    def factory(app):
        browser = Browser(storage=system.root / '.private/fresh-browser.json')
        browser.fields = copy.deepcopy(system.browser.fields)
        for field in browser.fields:
            field['value'] = ''
        workflow = Workflow(system.root, posting_id=app['id'], browser=browser, agents=Agents(), text=Text())
        contexts.append(workflow)
        return workflow
    external=company_cli(system.root,monkeypatch,workflow_factory=factory)
    result = work_requests.execute(system.root, requested['request_id'], workflow_factory=factory,agent_runner=external)
    assert result['state'] == 'completed', result
    assert all(context.posting_id=='fresh' for context in contexts)
    assert sum((context.browser.clicks for context in contexts),[]) == ['Submit application']
    created=len(contexts)
    assert work_requests.execute(system.root, requested['request_id'], workflow_factory=factory) == result
    assert len(contexts) == created


def test_missing_adapter_fact_becomes_a_question_without_a_draft(resolver, system):
    profile = system.profile();profile.pop('availability')
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused) as error:
        system.dispatch('fill', 'job-one')
    assert error.value.code == 'MISSING_FACT'
    row = next(row for row in system.fill('job-one')['rows'] if row['name'] == 'Available date')
    assert row['missing'] and row['disposition'] == 'ask' and not system.browser.clicks


def test_changed_resolver_bytes_refuse_before_any_browser_work(resolver, system):
    (resolver / 'bound-answers.js').write_text('throw Error("changed helper")')
    with pytest.raises(Refused) as error:
        system.material(system.record('job-one'))
    assert error.value.code == 'ADAPTER_RESOLVER_CHANGED'
    assert not system.browser.opened and not system.browser.writes


@pytest.mark.parametrize('disposition', ['profile', 'ask'])
def test_explicit_person_field_meaning_wins_over_adapter_mapping(resolver, system, disposition):
    profile = system.profile();profile['availability']['preferred'] = '2027-03-01'
    (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    write_json(system.answer_path('labels.json', write=True), {'Available date': dict(disposition=disposition,
        profile_key='availability.preferred', scope='application', meaning='chosen start date')})
    system.dispatch('pick', 'job-one', decision='approved')
    if disposition == 'ask':
        with pytest.raises(Refused) as error:
            system.dispatch('fill', 'job-one')
        assert error.value.code == 'MISSING_FACT'
    else:
        system.dispatch('fill', 'job-one')
    row = next(row for row in system.fill('job-one')['rows'] if row['name'] == 'Available date')
    assert row['value'] == ('2027-03-01' if disposition == 'profile' else '')
    assert row['missing'] is (disposition == 'ask')
    assert row['source'] != 'adapter data' and not system.browser.clicks


@pytest.mark.parametrize('answer_kind', ['missing', 'screening', 'reuse', 'saved', 'other-scope'])
def test_actual_generated_resolver_consumes_canonical_workspace_data(resolver, system, answer_kind):
    source = Source(Path(__file__).parent / 'fixtures/site-answer-bindings')
    rendered = render_answer_bindings(source, 'smartrecruiters')
    for name, text in rendered['files'].items():
        (resolver / name).write_text(text)
    manifest = read_json(resolver / 'career.json')
    manifest['platform']['field_resolver'].update(files={name: hashlib.sha256(text.encode()).hexdigest() for name, text in rendered['files'].items()})
    manifest['companies']['answer-bindings']['commands']['detail'].update(site='smartrecruiters')
    write_json(resolver / 'career.json', manifest)
    system.browser.fields = []
    label = 'Are you curious?' if answer_kind == 'screening' else 'What is your GPA?' if answer_kind == 'missing' else 'Which editor do you prefer?'
    field = dict(name=label, id='observed-target',selector='#observed-target',type='text', required=True, value='')
    system.browser.fields.append(field)
    native_read=system.browser.read
    def source_read():
        page=native_read()
        page['site_fields']=[dict(id='observed-target',label=label,widget='text',value=page['fields'][0]['value'])]
        return page
    system.browser.read=source_read
    if answer_kind == 'screening':
        path = system.root / 'answers/screening_rules.yaml';path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('rules:\n- match: Curious\n  answer: true\n')
    elif answer_kind == 'reuse':
        write_json(system.answer_path('earlier.json', write=True), {'entries': [dict(question=label, answer='Vim',
            company='Earlier company', role='Engineer', type='other', status='approved', date='2026-01-01')]})
    elif answer_kind == 'saved':
        system.remember_answer('job-one', label, 'Vim', 'phone', field=field)
    elif answer_kind == 'other-scope':
        seed(system, 'other')
        system.remember_answer('other', label, 'Other application only', 'phone', field=field)
    system.dispatch('pick', 'job-one', decision='approved')
    if answer_kind in ('missing', 'other-scope'):
        with pytest.raises(Refused) as error:
            system.dispatch('fill', 'job-one')
        assert error.value.code == 'MISSING_FACT'
    else:
        system.dispatch('fill', 'job-one')
    row = system.fill('job-one')['rows'][0]
    if answer_kind in ('missing', 'other-scope'):
        assert row['missing'] and not row['value']
        if answer_kind == 'missing':
            assert row.get('draft_note')
    else:
        assert row['value'] == ('Yes' if answer_kind == 'screening' else 'Vim')
        assert not row['missing']
    assert not system.browser.clicks


@pytest.mark.parametrize('answer,expected', [(0, '0'), (False, 'No'), (True, 'Yes'), ('0', '0')])
def test_screening_scalar_choices_preserve_zero_and_boolean_answers(system, answer, expected):
    path = system.root / 'answers/screening_rules.yaml';path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({'rules': [{'match': 'Years experience', 'answer': answer}]}))
    assert system.screening_rules() == [{'match': ['years experience'], 'answer': expected, 'confirm': False, 'note': ''}]


def test_screening_unquoted_yaml_keywords_read_as_words(system):
    path = system.root / 'answers/screening_rules.yaml';path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('rules:\n  - { match: [information given, true], answer: check }\n  - { match: [40, hours], answer: "Yes" }\n')
    assert [rule['match'] for rule in system.screening_rules()] == [['information given', 'true'], ['40', 'hours']]


@pytest.mark.parametrize('mode',['compute','known-default','classifier-map','observed-map','unclaimed','explicit','person','malformed','absent-observation'])
def test_generated_linkedin_helper_receives_observed_step_and_proven_ui_channel(resolver,system,reader,mode):
    rendered=render_answer_bindings(Source(Path(__file__).parent/'fixtures/site-answer-bindings'),'linkedin')
    for name,text in rendered['files'].items():(resolver/name).write_text(text)
    manifest=read_json(resolver/'career.json')
    manifest['platform']['field_resolver']={**rendered['field_resolver'],
        'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}
    manifest['companies']['answer-bindings']['commands']['detail'].update(site='linkedin')
    write_json(resolver/'career.json',manifest)
    profile=system.profile();profile['contact'].update(phone='+1 555 123 4567',phone_national='(555) 123-4567')
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    rec=system.record('job-one');rec['channel']='bridge-adapter';system.save(rec)
    schema=json.loads((Path(__file__).parent/'fixtures/site-state/form.json').read_text())
    source='async(hashes,catalog,core)=>{'+schema['BASE']+schema['DEFAULT_SITE_JS']+'\ncore.site_fields=('+schema['FIELDS']+')();return core;}'
    page=reader('<h1>Application</h1><form><label for="phone">Mobile phone number</label><input id="phone" type="tel"></form>',extension=source)
    native,=page['fields'];observed,=page['site_fields']
    assert observed['fid'] and observed['refs']['input']['sel']==native['selector']
    result=system.adapter_answer(rec,native,page,system.material(rec),{})
    assert result['matched'] and result['value']=='5551234567' and not result.get('missing')
    assert result['meaning']=='contact.phone_national'
    assert reader.command('eval','document.getElementById("phone").value')=='' and not reader.posts
    assert not (system.root/'.private/current-requests').exists()
    if mode=='compute':return
    rule=dict(disposition='profile',profile_key='contact.phone',scope='person',meaning='phone',origin='classifier')
    if mode in ('classifier-map','observed-map'):rule['value_map']={'5551234567':'stale classifier remap'}
    if mode=='explicit':rule.pop('origin')
    write_json(system.answer_path('labels.json',write=True),{native['name']:rule})
    system.browser.fields=[copy.deepcopy(native)]
    if mode=='observed-map':system.browser.fields[0]['value_map']={'5551234567':'observed mapping'}
    native_read=system.browser.read
    def source_read():
        current=native_read()
        source_field=copy.deepcopy(observed)
        source_field['value']=current['fields'][0]['value']
        if mode=='malformed':source_field['refs']['input']['facts']=False
        if mode!='absent-observation':current['site_fields']=[] if mode=='unclaimed' else [source_field]
        return current
    system.browser.read=source_read
    if mode=='person':system.remember_answer('job-one',native['name'],'5550000000','phone',field=native,personal=True)
    system.dispatch('pick','job-one',decision='approved')
    if mode in ('malformed','absent-observation'):
        with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
        assert error.value.code=='ADAPTER_CONTEXT_REQUIRED' and not system.browser.writes
        return
    system.dispatch('fill','job-one')
    row=system.fill('job-one')['rows'][0]
    expected='5551234567' if mode in ('known-default','classifier-map') else 'observed mapping' if mode=='observed-map' else '5550000000' if mode=='person' else profile['contact']['phone']
    assert row['value']==expected
    assert (row['source']=='adapter data') is (mode in ('known-default','classifier-map','observed-map'))
    assert not system.browser.clicks
