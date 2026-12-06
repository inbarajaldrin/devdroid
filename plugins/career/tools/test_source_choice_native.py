"""Cached source DATA → real native query/selection → current-person dry-run final guard.

No original Python source imports/execution, external account, final Submit or
retirement of the source writer. Chrome allocation is required before this file.
"""
import environment
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import pytest

from current_requests import CurrentRequests
from integrations import OpenCLIBrowser
from runtime import Refused,read_json,write_json
from site_adapter_import import Source
from site_answer_bindings import render_answer_bindings
from test_form_reader import reader
from test_source_choice_consumer import consumer,public_runtime,system

TOOLS=Path(__file__).parent
CAPTURE=TOOLS/'fixtures/site-answer-choices/source.json'

@pytest.fixture
def native(consumer,reader,monkeypatch,request):
    owner,adapter,calls,_=consumer
    selected=os.environ.get('CAREER_CHOICE_CACHE_ROOT')
    if not selected:pytest.skip('Select existing e413 code-only cache; never discover or audit originals')
    cache=Path(selected);capture=read_json(CAPTURE)
    assert hashlib.sha256((cache/'snapshot.json').read_bytes()).hexdigest()==capture['snapshot_sha256']
    source=Source(cache/'tools')
    rendered=render_answer_bindings(source,'linkedin')
    for name,text in rendered['files'].items():(adapter/name).write_text(text)
    # Extract constant JavaScript via AST. No original module or function runs.
    schema={name:source.constant('form_page',name) for name in ('BASE','DEFAULT_SITE_JS','FIELDS')}
    read_source='async(hashes,catalog,core)=>{'+schema['BASE']+schema['DEFAULT_SITE_JS']+'\ncore.site_fields=('+schema['FIELDS']+')();return core;}'
    (adapter/'reader.js').write_text(read_source)
    manifest=read_json(adapter/'career.json')
    manifest['platform']['field_resolver']={**rendered['field_resolver'],
        'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}
    manifest['platform']['reader']=dict(path='reader.js',sha256=hashlib.sha256(read_source.encode()).hexdigest())
    write_json(adapter/'career.json',manifest)
    if getattr(request,'param',None)=='original-proxy':
        html=(TOOLS/'fixtures/recorded/figure-location-search.html').read_text()
        html=html.replace('value="Tempe"','value=""').replace('data-value="Tempe"','data-value=""')
        html=html.replace('</form>','<button type="submit">Submit application</button></form>')
    else:
        html=(TOOLS/'fixtures/source-choice-consumer/application.html').read_text()
    html+='<script>'+(TOOLS/'fixtures/source-choice-consumer/behavior.js').read_text()+'</script>'
    page=reader(html)
    settings=read_json(owner.root/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled',
        timing={'choice_stable_seconds':.01,'poll_seconds':.01,'settle_stable_seconds':.01})
    write_json(owner.root/'settings.json',settings);owner.settings=settings
    rec=owner.record('job-one');rec['url']=reader.url;owner.save(rec)
    mutate={'fn':None};native_calls=[];native_io=[]
    def run(argv):
        native_calls.append(deepcopy(argv))
        receipt=dict(argv=deepcopy(argv));native_io.append(receipt)
        write_json(owner.root/'native-io.json',native_io)
        try:
            result=reader.runner(argv)
            receipt['result']=result
        except BaseException as error:
            receipt['error']=dict(type=type(error).__name__,code=getattr(error,'code',None),message=str(error))
            raise
        finally:
            write_json(owner.root/'native-io.json',native_io)
        if len(argv)>7 and argv[6]=='fill' and argv[7]=='#candidate-location' and mutate['fn']:
            fn=mutate['fn'];mutate['fn']=None;fn()
        return result
    owner.browser=OpenCLIBrowser(settings,root=owner.root,runner=run)
    outcome={}
    def fill():
        try:
            result=owner.dispatch('fill','job-one')
            outcome['state']='filled'
            return result
        except Refused as error:
            outcome.update(code=error.code,message=str(error))
            raise
    def effects():return reader.command('eval','window.fixtureEffects')
    try:
        yield dict(owner=owner,adapter=adapter,calls=calls,native_calls=native_calls,reader=reader,fill=fill,effects=effects,mutate=mutate,
                   source_receipt=dict(snapshot_sha256=capture['snapshot_sha256'],source_files=capture['source_files']))
    finally:
        final_effects=effects()
        write_json(owner.root/'native-proof.json',dict(version=1,nodeid=request.node.nodeid,final_effects=final_effects,
            fixture='original recorded proxy negative' if getattr(request,'param',None)=='original-proxy' else 'synthetic single-input native choice',
            source_snapshot_sha256=capture['snapshot_sha256'],source_files=capture['source_files'],
            public_attempts='public-data-attempts.json',native_io='native-io.json',
            outcome=outcome,fill=owner.fill('job-one'),review=owner.review('job-one'),posts=reader.posts))
        assert final_effects['submits']==0 and not reader.posts


def test_cached_source_alternative_reaches_actual_current_request_final_preflight(native):
    owner=native['owner'];native['fill']()
    fill=owner.fill('job-one');row,=fill['rows']
    assert row['verified'] and row['value']=='Riverton, ES'
    assert row['source_decision']['query']=='Riverton' and row['source_decision']['strict'] is True
    assert row['source_choice']['result']['source_decision']==row['source_decision']
    assert row['source_choice']['options']==['Riverton, ES','Elsewhere, ES']
    current=owner.browser.read();observed,=current['site_fields'];field,=current['fields']
    assert observed['refs']['input']['sel']==field['selector']=='#candidate-location'
    assert field['value']=='Riverton, ES' and not field['choice']['search']
    assert row.get('choice_identity')==field.get('choice_identity')
    assert native['effects']()==dict(queries=['Riverton'],selections=['Riverton, ES'],submits=0)
    boxes=owner.review('job-one')['boxes'];assert boxes[0]['source_choice']==row['source_choice']
    for box in boxes:
        if box['state']!='approved':owner.dispatch('box','job-one',name=box['name'],decision='approve',by='phone')
    owner.dispatch('approve-submit','job-one',fill_digest=owner.review('job-one')['fill_digest'],by='phone')
    requests=CurrentRequests(owner.root)
    issued=requests.issue(owner,[requests.snapshot(owner,'job-one')],by='phone')
    last=deepcopy(owner.fill('job-one')['steps'][-1])
    context=owner.submit_context('job-one',issued['id'])
    approved=(deepcopy(last['rows']),last.get('prefix'),last['url'],last)
    result=owner.browser.preflight_submit(last['submit_control']['name'],approved=approved,context=context)
    assert result['career_preflight'] is True
    assert requests.read(issued['id'])['applications']['job-one']['state']=='pending'
    assert not (owner.adir('job-one')/'submit-intent.json').exists()
    assert native['effects']()['submits']==0 and not native['reader'].posts
    # The saved full proof participates in the existing current request check.
    edited=owner.fill('job-one');edited['rows'][0]['source_choice']['decision']['strict']=False
    write_json(owner.adir('job-one')/'form_fill.json',edited)
    with pytest.raises(Refused):requests.validate(owner,issued['id'],'job-one')


@pytest.mark.parametrize('change',['duplicates','unknown','auth','material','source'])
def test_native_late_mutation_retains_one_query_zero_selection_or_submit(native,change):
    owner=native['owner'];reader=native['reader']
    def mutate():
        if change=='duplicates':reader.command('eval',"document.querySelector('#fixture-option-1').textContent='RIVERTON ES';true")
        elif change=='unknown':reader.command('eval',"document.querySelector('form').insertAdjacentHTML('beforeend','<div role=slider tabindex=0 aria-label=Unmapped aria-valuemin=0 aria-valuemax=10 aria-valuenow=2></div>');true")
        elif change=='auth':reader.command('eval',"document.querySelector('form').insertAdjacentHTML('beforeend','<label>Password<input type=password autocomplete=current-password></label>');true")
        elif change=='material':(owner.root/'resume.txt').write_text('Changed source material during query')
        elif change=='source':(native['adapter']/'bound-answers.py').write_text('# changed data helper')
    native['mutate']['fn']=mutate
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code==dict(duplicates='ADAPTER_CHOICE_REQUIRED',unknown='FORM_UNREADABLE',
        auth='HUMAN_SIGN_IN',material='MATERIAL_CHANGED',source='ADAPTER_RESOLVER_CHANGED')[change]
    if change=='duplicates':
        attempts=read_json(owner.root/'public-data-attempts.json')
        choices=[attempt for attempt in attempts if '--helper' in attempt['argv'] and
                 attempt['argv'][attempt['argv'].index('--helper')+1]=='resolve-choice']
        assert len(choices)==1
        args=choices[0]['argv'];context=json.loads(args[args.index('--context')+1])
        assert context['fields'][0]['options']==['Riverton, ES','RIVERTON ES']
    effects=native['effects']()
    assert effects==dict(queries=['Riverton'],selections=[],submits=0)
    assert not (owner.adir('job-one')/'submit-intent.json').exists()
    assert not owner.record('job-one').get('submission',{}).get('attempted_at')


@pytest.mark.parametrize('native',['original-proxy'],indirect=True)
def test_original_proxy_source_reference_remains_held(native):
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='ADAPTER_CONTEXT_REQUIRED'
    assert native['effects']()==dict(queries=[],selections=[],submits=0)
