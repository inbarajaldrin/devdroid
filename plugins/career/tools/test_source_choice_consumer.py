"""The Workflow source-choice consumer against pure observed protocol fixtures.

The data helper is the real rendered port invoked through pinned public OpenCLI.
DataBrowser is a component fixture, not native browser proof.
"""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest
import yaml

import integrations
from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from site_adapter_import import Source
from site_adapters import OPENCLI_VERSION
from site_answer_bindings import render_answer_bindings
from test_site_companies import public_runtime
from test_source_choice_data import fixture_source
from test_workflow import Browser, system

LABEL='Location (city)'
OPTIONS=['Riverton, ES','Elsewhere, ES']

class DataBrowser(Browser,OpenCLIBrowser):
    def __init__(self):
        Browser.__init__(self)
        self.state=dict(handle='fixture',tab='fixture-tab',account='demo',site='example-company',context='fixture-context',
                        origin=self.url,purpose='application',posting_id='job-one')
        self.runner=lambda argv:None
        self.queries=[]
        self.after_query=None
        self.fields=[dict(name=LABEL,id='current',selector='#current',type='combobox',required=True,value='',options=[],
            write={'command':'inspect-choice'},compare={'mode':'exact'},
            choice=dict(requires_search=True,search_selector='#current',search=''))]
        self.result_options=list(OPTIONS)
        self.page_changes={}

    def read(self):
        page=Browser.read(self)
        page['site_fields']=[dict(fid='source-current',label=LABEL,widget='typeahead',required=True,
            value=self.fields[0]['value'],options=[dict(text=o) for o in self.fields[0]['options']],
            refs={'input':{'sel':'#current','nth':None}})]
        page.update(deepcopy(self.page_changes))
        return page

    def search_choices(self,name,query):
        self.queries.append((name,query))
        self.fields[0]['options']=list(self.result_options)
        self.fields[0]['choice']['search']=query
        if self.after_query:self.after_query()
        return [dict(label=o) for o in self.result_options]

    def fill(self,name,value,kind):
        Browser.fill(self,name,value,kind)
        self.fields[0]['choice']['search']=''

@pytest.fixture
def consumer(system,tmp_path,monkeypatch,public_runtime):
    source=fixture_source(tmp_path/'source')
    rendered=render_answer_bindings(Source(source),'linkedin')
    adapter=Path.home()/'.opencli/clis/fixture-choice';adapter.mkdir(parents=True)
    for name,text in rendered['files'].items():(adapter/name).write_text(text)
    (adapter/'package.json').write_text('{"type":"module"}')
    write_json(adapter/'career.json',dict(version=1,opencli=OPENCLI_VERSION,site='fixture-choice',
        platform=dict(version=1,commands={},field_resolver={**rendered['field_resolver'],
            'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}),
        companies={'answer-bindings':dict(version=1,commands={'detail':rendered['command']})}))
    calls=[];attempts=[]
    def run(argv,**kwargs):
        calls.append(deepcopy(argv))
        attempt=dict(argv=deepcopy(argv));attempts.append(attempt)
        write_json(system.root/'public-data-attempts.json',attempts)
        result=subprocess.run(argv,text=True,capture_output=True)
        attempt.update(returncode=result.returncode,stdout=result.stdout,stderr=result.stderr)
        write_json(system.root/'public-data-attempts.json',attempts)
        if result.returncode:
            error=json.loads(result.stderr);raise Refused(error['code'],error['error'])
        return result.stdout
    monkeypatch.setattr(integrations,'run',run)
    profile=system.profile();profile['location']=dict(city='Riverton',state='Example State',state_code='ES',country='United States')
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    rec=system.record('job-one');rec['adapter']='fixture-choice';system.save(rec)
    system.browser=DataBrowser()
    system.dispatch('pick','job-one',decision='approved')
    # Only the fixture browser's application identity IO is external here.
    system.browser.url=rec['url']
    system.prepare_materials(system.record('job-one'))
    def fill():
        with monkeypatch.context() as patch:
            patch.setattr(system,'active',lambda pid:None)
            return system._fill_page(system.record('job-one'),system.browser.read(),rec['url'],None)
    return system,adapter,calls,fill


def test_real_public_data_query_exact_alternative_and_no_duplicate_write(consumer):
    owner,adapter,calls,fill=consumer
    rows,page=fill();row=rows[0]
    assert owner.browser.queries==[(LABEL,'Riverton')]
    assert owner.browser.writes==[(LABEL,'Riverton, ES','combobox')]
    assert row['value']=='Riverton, ES' and row['verified']
    assert row['source_decision']['query']=='Riverton'
    assert row['source_choice']['result']['source_decision']==row['source_decision']
    assert row['source_choice']['options']==OPTIONS
    assert any('--helper' in call and call[call.index('--helper')+1]=='resolve-choice' for call in calls)
    assert not owner.browser.clicks

@pytest.mark.parametrize('change,code',[
    ('duplicates','ADAPTER_CHOICE_REQUIRED'),('no-option','ADAPTER_CHOICE_REQUIRED'),
    ('unknown','FORM_UNREADABLE'),('auth','HUMAN_SIGN_IN'),('terms','FORM_CHANGED'),
    ('bystander','FORM_CHANGED'),('lease','IDENTITY_OR_PAGE'),('material','MATERIAL_CHANGED'),
    ('source','ADAPTER_RESOLVER_CHANGED'),('decision','MATERIAL_CHANGED')])
def test_query_mutations_never_select(consumer,change,code):
    owner,adapter,calls,fill=consumer
    def mutate():
        if change=='unknown':owner.browser.page_changes['unreadable']=['new widget']
        elif change=='auth':owner.browser.blocked=True
        elif change=='terms':owner.browser.page_changes['submission_terms']='Changed terms'
        elif change=='bystander':owner.browser.fields.append(dict(name='New question',type='text',value=''))
        elif change=='lease':owner.browser.state['tab']='other'
        elif change=='material':(owner.root/'resume.txt').write_text('Changed material')
        elif change=='source':(adapter/'bound-answers.py').write_text('# changed source')
        elif change=='decision':
            profile=owner.profile();profile['location']['city']='Elsewhere'
            (owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
    if change=='duplicates':owner.browser.result_options=['Riverton, ES','RIVERTON ES']
    elif change=='no-option':owner.browser.result_options=[]
    else:owner.browser.after_query=mutate
    with pytest.raises(Refused) as error:fill()
    assert error.value.code==code
    assert len(owner.browser.queries)==1 and not owner.browser.writes and not owner.browser.clicks

@pytest.mark.parametrize('mode',['mapping','person','cache','prior','ask-each','human','observed-map','disabled','absent'])
def test_person_precedence_and_opt_in_never_query(consumer,mode):
    owner,adapter,calls,fill=consumer
    field=owner.browser.fields[0];field['options']=list(OPTIONS)
    if mode=='mapping':
        profile=owner.profile();profile['location']['chosen']='Riverton, ES'
        (owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
        write_json(owner.answer_path('labels.json',write=True),{LABEL:dict(disposition='profile',profile_key='location.chosen')})
    elif mode=='person':owner.remember_answer('job-one',LABEL,'Riverton, ES','phone',field=field)
    elif mode in ('cache','ask-each'):
        classified=owner.classify(field,owner.material(owner.record('job-one')))
        key=owner.cache_key(classified,owner.record('job-one'),personal=True)
        write_json(owner.answer_path('saved.json',write=True),{key:dict(value='Ask me every time' if mode=='ask-each' else 'Riverton, ES',personal=True)})
    elif mode=='prior':
        write_json(owner.adir('job-one')/'review.json',dict(fill_digest='component prior review',boxes=[dict(name=LABEL,value='Riverton, ES',source='user edit',options=['older'])]))
    elif mode=='human':field.update(human_completed=True,value='Riverton, ES')
    elif mode=='observed-map':
        write_json(owner.answer_path('labels.json',write=True),{LABEL:dict(origin='classifier',disposition='ask',value_map={})})
        field['value_map']={'Riverton, Example State, United States':'Riverton, ES'}
    else:
        manifest=read_json(adapter/'career.json')
        if mode=='disabled':manifest['platform']['field_resolver']['enabled']=False
        else:manifest['platform']['field_resolver'].pop('choice_resolver')
        write_json(adapter/'career.json',manifest)
    fill()
    assert not owner.browser.queries
    assert not any('--helper' in call and call[call.index('--helper')+1]=='resolve-choice' for call in calls)

@pytest.mark.parametrize('contract',['text','root','group','no-search'])
def test_unsupported_choice_contract_never_queries(consumer,contract):
    owner,adapter,calls,fill=consumer
    if contract=='text':owner.browser.fields[0].update(type='text',write={'command':'fill'})
    elif contract=='root':owner.browser.fields[0]['selector']={'selector':'#current','roots':['#root']}
    elif contract=='group':owner.browser.fields[0].update(type='multiselect',write={'command':'toggle-options'})
    else:owner.browser.fields[0]['choice']['requires_search']=False
    # Source/native roots must agree even before the choice contract can run.
    with pytest.raises(Refused) as error:fill()
    assert error.value.code in ('ADAPTER_CHOICE_CONTRACT','ADAPTER_CONTEXT_REQUIRED')
    assert not owner.browser.queries and not owner.browser.writes


def test_extra_ungrounded_source_proxy_is_not_trimmed_from_coverage(consumer):
    owner,adapter,calls,fill=consumer
    # Explicit component shape corresponding to the legacy reader's nth REF.
    # It is not represented as an actual captured browser observation.
    observed=owner.browser.read()['site_fields']
    observed.append(dict(fid='text|#0',label='',widget='text',required=True,value='',options=[],
        refs={'input':dict(sel='input:not([aria-controls])',nth=1,facts={'tag':'input'})}))
    owner.browser.page_changes['site_fields']=observed
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='ADAPTER_CONTEXT_REQUIRED'
    assert not owner.browser.queries and not owner.browser.writes
    attempts=read_json(owner.root/'public-data-attempts.json')
    assert attempts[-1]['returncode']!=0 and '--context' in attempts[-1]['argv']
    context=json.loads(attempts[-1]['argv'][attempts[-1]['argv'].index('--context')+1])
    assert context['step_fields']==observed


def test_terms_changed_after_real_public_choice_computation_hold_before_selection(consumer,monkeypatch):
    owner,adapter,calls,fill=consumer
    actual=integrations.run
    def after_match(argv,**kwargs):
        raw=actual(argv,**kwargs)
        if '--helper' in argv and argv[argv.index('--helper')+1]=='resolve-choice':
            assert not owner.browser.writes
            owner.browser.page_changes['submission_terms']='New terms after the source matcher returned'
        return raw
    monkeypatch.setattr(integrations,'run',after_match)
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='FORM_CHANGED'
    assert owner.browser.queries==[(LABEL,'Riverton')] and not owner.browser.writes


def test_personal_answer_saved_during_query_holds_old_source_selection(consumer):
    owner,adapter,calls,fill=consumer
    changes=[]
    def personal_answer():
        before=owner.material_digest(owner.record('job-one'))
        owner.remember_answer('job-one',LABEL,'Elsewhere, ES','phone',field=owner.browser.fields[0])
        changes.append((before,owner.material_digest(owner.record('job-one'))))
    owner.browser.after_query=personal_answer
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='PERSONAL_ANSWER_CHANGED'
    assert len(changes)==1 and changes[0][0]==changes[0][1]
    assert any(row.get('personal') and row.get('value')=='Elsewhere, ES' for row in owner.answers())
    assert owner.browser.queries==[(LABEL,'Riverton')] and not owner.browser.writes


@pytest.mark.parametrize('change',['unchanged','name','type','required','selector','write','facts','extra','personal',
    'semantic:scope','semantic:meaning','semantic:profile_key','semantic:disposition','semantic:resume',
    'semantic:material_role','semantic:subject','semantic:value_map','native-personal','unknown-property'])
def test_retained_native_target_mirror_preserves_every_other_guard(consumer,monkeypatch,change):
    owner,adapter,calls,_=consumer
    capture=read_json(Path(__file__).parent/'fixtures/source-choice-consumer/native-mirror-snapshots.json')
    before=deepcopy(capture['before_read']);after=deepcopy(capture['after_raw'])
    assert set(before)-set(after)=={'identity_verified'} and before['url']==after['url']
    # OpenCLIBrowser.read adds this lease-verified value to the raw IO receipt.
    # No other captured native/source field is edited for the replay.
    after['identity_verified']=before['identity_verified']
    raw=after['safety_fields'][0]
    if change=='name':raw['name']='Changed native name'
    elif change=='type':raw['type']='text'
    elif change=='required':raw['required']=False
    elif change=='selector':raw['selector']={'selector':raw['selector'],'roots':['#other-root']}
    elif change=='write':raw['write']={'command':'fill'}
    elif change=='facts':raw['facts']={'changed':'native evidence'}
    elif change=='extra':after['safety_fields'].append(dict(raw,name='Other native control',selector='#bystander'))
    elif change=='personal':raw['human_only']=True
    elif change.startswith('semantic:'):
        key=change.split(':')[1]
        after['fields'][0][key]={'scope':'person','meaning':'Changed meaning','profile_key':'contact.email',
            'disposition':'profile','resume':True,'material_role':'resume','subject':'other',
            'value_map':{'Riverton':'Elsewhere'}}[key]
    elif change=='native-personal':after['fields'][0]['human_only']=True
    elif change=='unknown-property':after['fields'][0]['unrecognized_contract']='Changed native evidence'
    rec=owner.record('job-one');rec['url']=before['url'];owner.save(rec)
    owner.prepare_materials(owner.record('job-one'))
    matched=[]
    def read():
        page=deepcopy(after if owner.browser.queries else before)
        OpenCLIBrowser._safe(page)
        return page
    def search(name,query):
        owner.browser.queries.append((name,query))
        return []
    actual=integrations.run
    def public(argv,**kwargs):
        result=actual(argv,**kwargs)
        if '--helper' in argv and argv[argv.index('--helper')+1]=='resolve-choice':
            matched.append(json.loads(result))
            raise Refused('FIXTURE_MATCHER_COMPLETE','Component replay stops after the actual public matcher; native proof is separate.')
        return result
    monkeypatch.setattr(owner.browser,'read',read)
    monkeypatch.setattr(owner.browser,'search_choices',search)
    monkeypatch.setattr(owner,'active',lambda pid:None)
    monkeypatch.setattr(integrations,'run',public)
    with pytest.raises(Refused) as error:
        owner._fill_page(owner.record('job-one'),before,before['url'],None)
    expected='FIXTURE_MATCHER_COMPLETE' if change=='unchanged' else 'SENSITIVE_FIELD' if change in ('personal','native-personal') else 'FORM_CHANGED'
    assert error.value.code==expected
    assert len(matched)==(1 if change=='unchanged' else 0)
    assert owner.browser.queries==[(LABEL,'Riverton')] and not owner.browser.writes
