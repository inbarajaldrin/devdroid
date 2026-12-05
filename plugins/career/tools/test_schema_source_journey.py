"""Scoped source effects through public schema commands and owned native journeys.

Source captures are AST data. Only the emitted selected parsers execute; runtime,
identity/grant delivery, model replies and external HTTP are fixture boundaries.
"""
import environment

import ast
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
from site_schema_reads import render_site_reads
from test_form_reader import reader
from test_site_companies import public_runtime
from test_workflow import system


FIXTURES=Path(__file__).with_name('fixtures')/'schema-source-journey'
URLS={
    'greenhouse':'https://boards.greenhouse.io/fixture/jobs/42',
    'ashby':'https://jobs.ashbyhq.com/Fixture/12345678-1234-1234-1234-123456789abc/application',
    'workable':'https://apply.workable.com/fixture/j/ABC123/apply/',
}
KEYS={'greenhouse':('id','email'),'ashby':('field_path','_systemfield_email'),'workable':('native_name','email')}
WRAPPERS={'greenhouse':('apply.py','greenhouse_prefill'),'ashby':('apply.py','ashby_prefill'),
          'workable':('apply_workable.py','prepare')}


@pytest.fixture
def captured_source():
    return Source(FIXTURES/'source')


def test_captured_full_nodes_and_raw_closure_remain_ast_only(captured_source):
    capture=read_json(FIXTURES/'source-capture.json')
    for filename,receipt in capture['source_files'].items():
        raw=(FIXTURES/'source'/filename).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==receipt['snapshot_sha256']
        lines=raw.splitlines(keepends=True)
        assert isinstance(ast.parse(raw).body[0],ast.Raise)
        for symbol,expected in receipt['symbols'].items():
            node=next(node for node in ast.parse(raw).body if getattr(node,'name',None)==symbol or
                isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id==symbol for target in node.targets))
            assert hashlib.sha256(b''.join(lines[node.lineno-1:node.end_lineno])).hexdigest()==expected['raw_sha256']
    for site,(filename,symbol) in WRAPPERS.items():
        rendered=render_site_reads(captured_source,site)
        assert rendered['command'] and not rendered['pending']
        row=next(row for row in rendered['proof'] if row['source']==filename and row['symbol']==symbol)
        node=next(node for node in captured_source.module(Path(filename).stem)['tree'].body if getattr(node,'name',None)==symbol)
        assert row['source_sha256']==hashlib.sha256(ast.unparse(node).encode()).hexdigest()
        assert row['scope']==row['subset']=='schema-policy-metadata'
        assert symbol not in rendered['replacements'].get(filename,[])
        assert 'SCHEMA_JOURNEY_SOURCE_MUST_NOT_EXECUTE' not in ''.join(rendered['files'].values())


@pytest.fixture
def journey(request,system,reader,public_runtime,browser_dependencies,tmp_path,monkeypatch,captured_source):
    site=request.param
    rendered=render_site_reads(captured_source,site)
    assert rendered.get('schema_resolver',{}).get('policy'),rendered.get('pending')
    home=tmp_path/'adapter-home';monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    directory=home/'.opencli/clis'/site;directory.mkdir(parents=True)
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    descriptor=dict(rendered['schema_resolver'],files={name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()})
    write_json(directory/'career.json',dict(version=1,site=site,platform=dict(version=1,commands={},schema_resolver=descriptor),
        companies={'source-read':dict(version=1,commands={'detail':rendered['command']})}))
    (directory/'package.json').write_text('{"type":"module"}')
    response=tmp_path/'response.json';response.write_bytes((FIXTURES/(site+'.json')).read_bytes())
    log=tmp_path/'public-requests.json';state=tmp_path/'public-state.json'
    write_json(state,dict(response=str(response),statuses=[]))
    preload=tmp_path/'public-fetch.mjs'
    preload.write_text('''import fs from 'node:fs';import {createHash} from 'node:crypto';
      globalThis.fetch=async(url,init={})=>{
        const state=JSON.parse(fs.readFileSync(STATE)),calls=fs.existsSync(LOG)?JSON.parse(fs.readFileSync(LOG)):[];
        const bytes=fs.readFileSync(state.response),status=state.statuses[calls.length]??200;
        calls.push({url:String(url),method:init.method||'GET',body:init.body??null,headers:init.headers,
          credentials:init.credentials??null,status,response_sha256:createHash('sha256').update(bytes).digest('hex')});
        fs.writeFileSync(LOG,JSON.stringify(calls));return new Response(bytes,{status});
      };'''.replace('STATE',json.dumps(str(state))).replace('LOG',json.dumps(str(log))))
    audit=tmp_path/'browser-requests.json'
    config=tmp_path/'browser-documents.json'
    write_json(config,dict(audit=str(audit),documents={URLS[site]:str(FIXTURES/(site+'.html'))}))
    intercepted=subprocess.Popen(['node',str(FIXTURES/'intercept.mjs'),browser_dependencies['opencli'],
        reader.env['CAREER_FIXTURE_CDP'],reader.env['CAREER_FIXTURE_TARGET'],str(config)],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert json.loads(intercepted.stdout.readline())['ready'] is True
    calls=[];inputs=[]
    def runner(argv,**kwargs):
        calls.append(argv)
        if argv[0]=='node' and argv[1].endswith('site-adapter-public.mjs'):
            inputs.append(json.loads(argv[argv.index('--input')+1]))
            result=subprocess.run([argv[0],'--import',str(preload),*argv[1:]],capture_output=True,text=True,timeout=20)
            assert result.returncode==0,result.stdout+result.stderr
            return result.stdout
        return reader.runner(argv)
    monkeypatch.setattr(integrations,'run',runner)
    settings=read_json(system.root/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled')
    write_json(system.root/'settings.json',settings)
    profile=yaml.safe_load((system.root/'profile.yml').read_text());profile['name']={'full_name':'Synthetic Applicant'}
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    system.browser=OpenCLIBrowser(settings,root=system.root,runner=runner)
    rec=system.record('job-one');rec.update(adapter=site,url=URLS[site])
    if site=='greenhouse':rec['url']='https://boards.greenhouse.io/fixture/jobs/43';rec['posting']={'apply_url':URLS[site]}
    system.save(rec)
    system.dispatch('pick','job-one',decision='approved')
    value=dict(system=system,site=site,reader=reader,rendered=rendered,calls=calls,inputs=inputs,
        log=log,state=state,response=response,source=captured_source,tmp_path=tmp_path,config=config)
    try:yield value
    finally:
        intercepted.stdin.close();intercepted.wait(timeout=10)
        assert intercepted.returncode==0,intercepted.stderr.read()
        assert not reader.posts
        assert all(row['method']=='GET' for row in read_json(audit,[]))


def fill(journey):
    journey['system'].dispatch('fill','job-one')
    return journey['system'].fill('job-one')


def public_receipts(journey):
    calls=read_json(journey['log'])
    digest=hashlib.sha256(journey['response'].read_bytes()).hexdigest()
    assert all(row['response_sha256']==digest and row['credentials'] is None for row in calls)
    assert all(not any(key.lower() in ('authorization','cookie') for key in row['headers']) for row in calls)
    assert [item['phase'] for item in journey['inputs']]==['prefill','definition']
    return calls


@pytest.mark.parametrize('journey',['greenhouse','ashby','workable'],indirect=True)
def test_native_source_effects_keep_exact_keys_required_inventory_and_current_readback(journey):
    result=fill(journey);site=journey['site'];system=journey['system'];browser=system.browser
    assert result['complete'] and result['schema']['definition']['status']=='available'
    rows={row['name']:row for row in result['rows']}
    email=rows['Email'];name=rows['Full name'];key_source,native_key=KEYS[site]
    assert email['verified'] and email['value']=='person@example.org'
    assert email['required'] is False and email['schema_required'] is True
    assert name['verified'] and name['required'] is True and name['value']=='Synthetic Applicant'
    assert 'schema_key' not in name
    assert email['schema_binding']['key_source']==key_source and email['schema_binding']['native_key']==native_key
    assert email['schema_binding']['selector']
    assert email['options']==[] and email['write']=={'command':'fill'}
    assert set(result['schema']['coverage'])=={native_key if site=='ashby' else 'email'}
    assert [(item['key'],item['required']) for item in result['schema']['api_only']]==[('optional-only',False)]
    assert result['schema']['api_only_mode']==('unknown' if site=='ashby' else 'report')
    fresh=browser.read();assert not fresh['unreadable'] and len(fresh['fields'])==2
    assert 'schema_api_only' not in fresh  # Public inventory was not fabricated as native DOM fields.
    last=result['steps'][-1];approved=(deepcopy(last['rows']),last.get('prefix'),last['url'],last)
    assert browser.preflight_submit('Submit application',approved=approved)['career_preflight']
    with pytest.raises(Refused) as error:system.dispatch('submit','job-one')
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'
    assert not system.record('job-one').get('submission',{}).get('attempted_at')
    assert journey['reader'].command('eval','window.submits')==0
    calls=public_receipts(journey);assert len(calls)==2
    assert journey['inputs'][0]['url']==URLS[site] and journey['inputs'][1]['url']==URLS[site]
    if site=='greenhouse':
        assert all('/jobs/42?' in row['url'] for row in calls)
        assert all(item['record_url'].endswith('/43') for item in journey['inputs'])
    if site=='ashby':assert all(json.loads(row['body'])['operationName']=='ApiJobPosting' for row in calls)
    if site=='workable':assert all(row['url'].endswith('/ABC123/form') for row in calls)
    filename,symbol=WRAPPERS[site]
    stages=[]
    for source,symbol,subset in [(filename,symbol,'native-key-required-api-only-prefill'),
            ('apply.py','form_definition','fresh-definition-phase-with-native-readback'),
            ('apply.py','required_gaps','current-journey-required-value-coverage')]:
        original=next(row for row in journey['rendered']['proof'] if row['source']==source and row['symbol']==symbol)
        stages.append(dict(original,scope='schema-journey-effects',subset=subset,
            proof=['test_schema_source_journey.py::test_native_source_effects_keep_exact_keys_required_inventory_and_current_readback['+site+']']))
    write_json(journey['tmp_path']/'effect-proof.json',dict(stages=stages,
        source_capture=read_json(FIXTURES/'source-capture.json'),public_reads=calls,
        native_binding=email['schema_binding'],native_guard={'dry_run':True,'current_request_required':True},
        emitted_hashes=result['schema']['binding']['resolver']['files']))
    # A changed actual key cannot be hidden behind the same accessible label.
    expression={'greenhouse':"document.querySelector('#email').id='different'",
        'ashby':"document.querySelector('[data-field-path]').dataset.fieldPath='different'",
        'workable':"document.querySelector('#native-email').name='different'"}[site]
    journey['reader'].command('eval',expression+';true')
    with pytest.raises(Refused):browser.preflight_submit('Submit application',approved=approved)
    assert journey['reader'].command('eval','window.submits')==0


@pytest.mark.parametrize('journey',['greenhouse','ashby','workable'],indirect=True)
@pytest.mark.parametrize('failed_phase',['prefill','definition'])
def test_unavailable_public_phase_never_counts_as_a_verified_empty_definition(journey,failed_phase):
    state=read_json(journey['state']);state['statuses']=[503,200] if failed_phase=='prefill' else [200,503]
    if failed_phase=='definition' and journey['site']=='ashby':state['statuses'].append(503)
    write_json(journey['state'],state)
    if failed_phase=='prefill':
        result=fill(journey)
        assert result['complete'] and result['schema']['definition']['status']=='available'
        assert all(row['verified'] for row in result['rows'])
    else:
        with pytest.raises(Refused) as error:fill(journey)
        assert error.value.code=='APPLICATION_SCHEMA_UNAVAILABLE'
        assert not (journey['system'].fill('job-one') or {}).get('complete')
    assert len(public_receipts(journey))==(3 if failed_phase=='definition' and journey['site']=='ashby' else 2)
    assert journey['reader'].command('eval','window.submits')==0


@pytest.mark.parametrize('journey',['greenhouse','ashby','workable'],indirect=True)
def test_required_api_only_field_cannot_be_credited_to_an_unrelated_native_control(journey):
    payload=read_json(journey['response']);site=journey['site']
    if site=='greenhouse':payload['questions'][1]['required']=True
    elif site=='ashby':payload['data']['jobPosting']['applicationForm']['sections'][0]['fieldEntries'][1]['isRequired']=True
    else:payload[0]['fields'][1]['required']=True
    write_json(journey['response'],payload)
    with pytest.raises(Refused) as error:fill(journey)
    assert error.value.code=='APPLICATION_SCHEMA_UNOBSERVED'
    assert not (journey['system'].fill('job-one') or {}).get('complete')
    assert len(public_receipts(journey))==2
    assert journey['reader'].command('eval','window.submits')==0


@pytest.mark.parametrize('journey',['greenhouse'],indirect=True)
def test_greenhouse_uses_inspected_native_options_when_public_options_disagree(journey):
    config=read_json(journey['config']);config['documents'][URLS['greenhouse']]=str(FIXTURES/'greenhouse-options.html')
    write_json(journey['config'],config)
    payload=read_json(journey['response'])
    payload['questions'].append(dict(label='Office',required=True,fields=[dict(name='office',type='single_select',values=[{'label':'API-only unavailable choice'}])]))
    write_json(journey['response'],payload)
    profile=yaml.safe_load((journey['system'].root/'profile.yml').read_text())
    profile['standard_answers']['Office']='South'
    (journey['system'].root/'profile.yml').write_text(yaml.safe_dump(profile))
    result=fill(journey)
    row=next(row for row in result['rows'] if row['name']=='Office')
    assert row['verified'] and row['value']=='South' and row['options']==['North','South']
    assert row['write']=={'command':'inspect-choice'}
    api=next(field for field in result['schema']['definition']['fields'] if field['key']=='office')
    assert api['options']==['API-only unavailable choice'] and row['schema_required']
    assert journey['reader'].command('eval','window.choiceClicks')==['South']
    assert journey['reader'].command('eval','window.freeEntryAttempts')==0
    assert not any(argv[0]!='node' and argv[6] in ('fill','type') and '#office' in argv for argv in journey['calls'])
    last=result['steps'][-1]
    approved=(deepcopy(last['rows']),last.get('prefix'),last['url'],last)
    assert journey['system'].browser.preflight_submit('Submit application',approved=approved)['career_preflight']
    assert journey['reader'].command('eval','window.submits')==0
    assert len(public_receipts(journey))==2
