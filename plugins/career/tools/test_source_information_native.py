"""Allocated-only cached policy DATA → actual owned browser → Workflow/dry final guard.

Six cases, seven explicit fill attempts. Collection starts no fixture or browser.
No original Python imports, external accounts, final Submit or whole-step claim.
"""
import environment
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest
import yaml

import integrations
import questions
import root_actions
from current_requests import CurrentRequests
from integrations import OpenCLIBrowser
from runtime import CODE, Refused, read_json, write_json
from site_adapter_import import Source
from site_adapters import OPENCLI_VERSION, SiteAdapters, resolver_descriptor
from site_answer_bindings import render_answer_bindings
from test_form_reader import reader
from test_site_companies import public_runtime
from test_workflow import make_system

TOOLS=Path(__file__).parent
FIXTURE=TOOLS/'fixtures/source-information-native'
CAPTURE=TOOLS/'fixtures/site-answer-choices/source.json'
EMAIL='Email Address'
FIRST='First Name'
WANTED='source@example.invalid'
GIVEN='Source First'

pytestmark=pytest.mark.skipif(not os.environ.get('CAREER_INFORMATION_NATIVE_PROOF'),
    reason='Requires explicit native allocation and a fresh retained proof directory.')


def install_catalog(cache,directory):
    """Pure cached AST rendering and temporary metadata installation; no original execution."""
    capture=read_json(CAPTURE)
    snapshot=read_json(cache/'snapshot.json')
    assert hashlib.sha256((cache/'snapshot.json').read_bytes()).hexdigest()==capture['snapshot_sha256']
    expected={row['path']:row['sha256'] for row in snapshot['source']['files']}
    source=Source(cache/'tools',expected=expected)
    rendered=render_answer_bindings(source,'workday')
    assert rendered.get('write_policy_provenance') and not rendered['pending']
    constants={name:source.constant('workday_page',name) for name in ('PRELUDE','STATE','FIELDS')}
    read_source=('async(hashes,catalog,core)=>{'+constants['PRELUDE']+
        '\ncore.site_state=('+constants['STATE']+')();\ncore.site_fields=('+constants['FIELDS']+')();return core;}')
    directory.mkdir(parents=True)
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    (directory/'reader.js').write_text(read_source)
    (directory/'package.json').write_text('{"type":"module"}')
    descriptor={**rendered['field_resolver'],'version':2,'arguments':['--helper','resolve-field-policy'],
        'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}
    manifest=dict(version=1,opencli=OPENCLI_VERSION,site='workday',
        platform=dict(version=1,commands={},field_resolver=descriptor,
            reader=dict(path='reader.js',sha256=hashlib.sha256(read_source.encode()).hexdigest())),
        companies={'answer-bindings':dict(version=1,commands={'detail':rendered['command']})})
    write_json(directory/'career.json',manifest)
    assert resolver_descriptor(directory,descriptor,kind='field_resolver')['version']==2
    return dict(snapshot_sha256=capture['snapshot_sha256'],source_files=expected,
        constant_hashes={name:hashlib.sha256(text.encode()).hexdigest() for name,text in constants.items()},
        helper_files=descriptor['files'],reader=manifest['platform']['reader'],proof=rendered['proof'])


@pytest.fixture
def native(tmp_path,monkeypatch,reader,public_runtime,request):
    selected=os.environ.get('CAREER_INFORMATION_CACHE_ROOT')
    if not selected:pytest.fail('Explicitly select the existing immutable e413 code cache; never discover originals.')
    proof=Path(os.environ['CAREER_INFORMATION_NATIVE_PROOF'])/'cases'/hashlib.sha256(request.node.nodeid.encode()).hexdigest()[:16]
    proof.mkdir(parents=True,exist_ok=False)
    workspace=tmp_path/'workspace';workspace.mkdir()
    owner=make_system(workspace)
    settings=read_json(owner.root/'settings.json')
    settings.update(live_browser_writes='Enabled',notifications='Disabled')
    write_json(owner.root/'settings.json',settings);owner.settings=settings
    profile=owner.profile();profile['contact']['email']=WANTED;profile['name']={'first_name':GIVEN}
    (owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
    adapter=Path.home()/'.opencli/clis/workday'
    provenance=install_catalog(Path(selected),adapter)
    write_json(proof/'source-provenance.json',provenance)
    write_json(proof/'manifest.json',read_json(adapter/'career.json'))
    html=(FIXTURE/'application.html').read_text()
    if request.node.name=='test_retained_email_questions_then_explicit_person_resume':
        assert html.count('<input id="native-email"')==1
        html=html.replace('<input id="native-email"','<input id="native-email" value="retained@example.invalid"',1)
    html+='<script>'+(FIXTURE/'behavior.js').read_text()+'</script>'
    (proof/'application.html').write_text(html)
    initial=reader(html)
    assert not initial.get('unreadable') and len(initial['fields'])==2
    rec=owner.record('job-one');rec.update(url=reader.url,adapter='workday');owner.save(rec)
    assert SiteAdapters().describe('workday')['field_resolver']['version']==2
    public=[];io=[];actions=[];foreign=[];fills=[];reads=[];field_replies=[];attempts=[];mutations=[];hooks={}
    def save(name,value):write_json(proof/name,value)
    def snapshot():return reader.command('eval','window.fixtureSnapshot()')
    def stimulus(kind,value=None):
        expression='window.fixtureStimulus('+json.dumps(kind)+','+json.dumps(value)+')'
        event=dict(kind=kind,value=value,command=['eval',expression],before=snapshot());mutations.append(event);save('mutations.json',mutations)
        reader.command('eval',expression)
        event['after']=snapshot();save('mutations.json',mutations)
    def data_run(argv,**kwargs):
        assert Path(argv[1]).name=='site-adapter-public.mjs',argv
        item=dict(argv=deepcopy(argv));public.append(item);save('public-data.json',public)
        result=subprocess.run(argv,text=True,capture_output=True,timeout=30)
        item.update(returncode=result.returncode,stdout=result.stdout,stderr=result.stderr);save('public-data.json',public)
        if result.returncode:
            payload=json.loads(result.stderr);raise Refused(payload['code'],payload['error'])
        if argv[argv.index('--helper')+1]=='resolve-field-policy' and hooks.get('after_policy'):
            hooks.pop('after_policy')()
        return result.stdout
    monkeypatch.setattr(integrations,'run',data_run)
    def runner(argv):
        item=dict(argv=deepcopy(argv));io.append(item);save('native-io.json',io)
        command=argv[6] if argv and argv[0]=='/fixture/pinned/opencli' else None
        if command is not None and '--tab' in argv and argv[argv.index('--tab')+1]!=reader.env['CAREER_FIXTURE_TARGET']:
            foreign.append(deepcopy(argv));save('foreign-argv.json',foreign)
            raise Refused('FIXTURE_FOREIGN_TAB','Refused foreign fixture dispatch before executing it.')
        if command=='eval' and any(root_actions._ACTION in str(arg) for arg in argv):
            expression=next(arg for arg in argv if root_actions._ACTION in str(arg))
            payload,_=json.JSONDecoder().raw_decode(expression.split(root_actions._ACTION+')(dom,',1)[1])
            actions.append(payload);save('action-payloads.json',actions)
        try:
            result=reader.runner(argv);item['result']=result;return result
        except BaseException as error:
            item['error']=dict(type=type(error).__name__,code=getattr(error,'code',None));raise
        finally:save('native-io.json',io)
    owner.browser=OpenCLIBrowser(settings,root=owner.root,runner=runner)
    original_fill=OpenCLIBrowser.fill;original_read=OpenCLIBrowser.read;original_field=OpenCLIBrowser._field
    def observed_fill(view,name,value,kind,*,only_if_empty=False):
        event=dict(name=name,value=value,kind=kind,only_if_empty=only_if_empty,state=deepcopy(view.state))
        fills.append(event);save('fill-calls.json',fills)
        try:
            receipt=original_fill(view,name,value,kind,only_if_empty=only_if_empty)
            event['receipt']=deepcopy(receipt);save('fill-calls.json',fills)
            if name==EMAIL and only_if_empty and hooks.get('after_email'):
                assert receipt['verified'] is True and snapshot()['effects']['email']['setters']==[WANTED]
                hooks.pop('after_email')()
            if name==FIRST and hooks.get('tail_terms'):hooks['reads_after_first']=0
            return receipt
        except BaseException as error:
            event['error']=dict(type=type(error).__name__,code=getattr(error,'code',None));save('fill-calls.json',fills);raise
    def observed_read(view,**kwargs):
        if 'reads_after_first' in hooks:
            hooks['reads_after_first']+=1
            if hooks['reads_after_first']==2:
                assert hooks.pop('tail_terms') is True
                stimulus('terms','By submitting this application, I agree to DIFFERENT privacy terms.')
                hooks.pop('reads_after_first')
        page=original_read(view,**kwargs)
        reads.append(dict(state=deepcopy(view.state),page=deepcopy(page)));save('reads.json',reads)
        return page
    def observed_field(view,name):
        field=original_field(view,name)
        event=dict(name=name,field=deepcopy(field),captured_state=deepcopy(view.state),
            parent_state=deepcopy(owner.browser.state))
        field_replies.append(event);save('field-replies.json',field_replies)
        if name==FIRST and hooks.get('first_field_lease'):
            hooks.pop('first_field_lease')()
            event['after_hook_parent_state']=deepcopy(owner.browser.state);save('field-replies.json',field_replies)
        return field
    monkeypatch.setattr(OpenCLIBrowser,'fill',observed_fill)
    monkeypatch.setattr(OpenCLIBrowser,'read',observed_read)
    monkeypatch.setattr(OpenCLIBrowser,'_field',observed_field)
    owner.dispatch('pick','job-one',decision='approved')
    def fill():
        attempt=dict(index=len(attempts)+1,before=snapshot());attempts.append(attempt);save('attempts.json',attempts)
        try:
            value=owner.dispatch('fill','job-one');attempt['result']=deepcopy(value);return value
        except BaseException as error:
            attempt['error']=dict(type=type(error).__name__,code=getattr(error,'code',None));raise
        finally:
            attempt.update(after=snapshot(),fill=owner.fill('job-one'),review=owner.review('job-one'))
            save('attempts.json',attempts)
    def policy_calls():
        return [item for item in public if item['argv'][item['argv'].index('--helper')+1]=='resolve-field-policy']
    def assert_raw_policy():
        for item in policy_calls():
            argv=item['argv'];field=json.loads(argv[argv.index('--input')+1])['field']
            context=json.loads(argv[argv.index('--context')+1])
            assert field==next(row for row in context['fields'] if row['name']==field['name'])
            native_id=field['id'];owned=next(row for row in context['step_fields'] if row['refs']['input']['facts'].get('aid')==field.get('aid'))
            assert owned['aid']!=native_id and owned['aid']!=field.get('aid')
            assert owned['refs']['input']['sel']==field['selector'] and owned['aidNth']==0
            assert len(context['fields'])==len(context['step_fields'])==2
    def no_final():
        assert snapshot()['effects']['submits']==0 and not reader.posts and not foreign
        assert not (owner.adir('job-one')/'submit-intent.json').exists()
        assert not owner.record('job-one').get('submission',{}).get('attempted_at')
    before_files={name:hashlib.sha256((TOOLS/name).read_bytes()).hexdigest() for name in
        ('workflow.py','integrations.py','root_actions.py','site_adapters.py','current_requests.py',
         'reader_source.py','form-page.js','submit-page.js','dom-roots.js','site_answer_bindings.py')}
    save('core-before.json',before_files)
    save('fixture-boundaries.json',dict(native='stock pinned OpenCLI/owned loopback Chrome',
        external='synthetic sign-in grant/context/display and task classification/review only',
        original_python_execution=False,helper_and_guard='actual production, no fabricated positive results',
        reader_cleanup='module-scoped test_form_reader.reader finally terminates Chrome and closes/joins server'))
    try:
        yield dict(owner=owner,reader=reader,proof=proof,hooks=hooks,fill=fill,snapshot=snapshot,stimulus=stimulus,
            policies=policy_calls,assert_raw=assert_raw_policy,no_final=no_final,actions=actions,fills=fills,io=io,
            reads=reads,field_replies=field_replies,attempts=attempts,save=save)
    finally:
        save('result.json',dict(nodeid=request.node.nodeid,snapshot=snapshot(),state=owner.browser.state,
            record=owner.record('job-one'),fill=owner.fill('job-one'),review=owner.review('job-one'),
            questions=questions.list_q(owner.question_paths()),posts=reader.posts,foreign=foreign))
        (proof/'final.html').write_text(reader.command('eval','document.documentElement.outerHTML'))
        after={name:hashlib.sha256((TOOLS/name).read_bytes()).hexdigest() for name in before_files}
        save('core-after.json',after)
        save('artifact-sha256.json',{str(path.relative_to(proof)):hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(proof.rglob('*')) if path.is_file() and path.name!='artifact-sha256.json'})
        assert after==before_files
        no_final()
        assert_raw_policy()


def test_blank_source_fields_reach_pending_person_dry_preflight(native):
    owner=native['owner'];native['fill']();fill=owner.fill('job-one')
    rows={row['name']:row for row in fill['rows']}
    assert all(row['verified'] for row in rows.values()) and rows[EMAIL]['value']==WANTED and rows[FIRST]['value']==GIVEN
    assert rows[EMAIL]['source_information']['write_receipt']==dict(verified=True,locator='#native-email',type='email',value=WANTED)
    assert rows[EMAIL]['source_information']['response']['write_policy']['spec']['only_if_empty'] is True
    assert not rows[FIRST]['source_information']['response']['write_policy']['spec'].get('only_if_empty')
    states=[item['page']['site_state'] for item in native['reads'] if 'site_state' in item['page']]
    assert states and all(state==states[0] for state in states)
    for item in native['policies']():
        field=json.loads(item['argv'][item['argv'].index('--input')+1])['field']
        response=json.loads(item['stdout'])['data']
        if response.get('ok') is True:response=response['data']
        assert rows[field['name']]['source_information']['response']==response
    assert native['snapshot']()['effects']['email']['setters']==[WANTED]
    assert len(native['actions'])==1 and native['actions'][0]['expected_value']==''
    stock=[item for item in native['io'] if item['argv'][0]=='/fixture/pinned/opencli' and item['argv'][6:8]==['fill','#native-first']]
    assert len(stock)==1 and native['snapshot']()['effects']['first']['events']
    reply=json.loads(stock[0]['result'])
    assert reply['ok'] is True and reply['data']['verified'] is True and reply['data']['actual']==GIVEN
    leases=[{key:item['state'].get(key) for key in ('handle','tab','account','site','context','origin','purpose')} for item in native['fills']]
    assert len(leases)==2 and leases[0]==leases[1]
    for box in owner.review('job-one')['boxes']:owner.dispatch('box','job-one',name=box['name'],decision='approve',by='phone')
    owner.dispatch('approve-submit','job-one',fill_digest=owner.review('job-one')['fill_digest'],by='phone')
    requests=CurrentRequests(owner.root);issued=requests.issue(owner,[requests.snapshot(owner,'job-one')],by='phone')
    last=deepcopy(owner.fill('job-one')['steps'][-1])
    result=owner.browser.preflight_submit(last['submit_control']['name'],
        approved=(deepcopy(last['rows']),last.get('prefix'),last['url'],last),
        context=owner.submit_context('job-one',issued['id']))
    native['save']('pending-preflight.json',dict(request=requests.read(issued['id']),result=result))
    assert result['career_preflight'] is True and requests.read(issued['id'])['applications']['job-one']['state']=='pending'
    native['no_final']()


def test_retained_email_questions_then_explicit_person_resume(native):
    owner=native['owner']
    assert native['snapshot']()['fields'][0]['value']=='retained@example.invalid'
    assert not native['snapshot']()['stimuli']  # Initial HTML value, not a timed setter stimulus.
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='MISSING_FACT'
    row=next(row for row in owner.fill('job-one')['rows'] if row['name']==EMAIL)
    assert row['value']=='retained@example.invalid' and row['wanted']==WANTED and row['missing'] and not row['verified']
    assert row['profile_key'] is None and not native['actions'] and not native['snapshot']()['effects']['email']['setters']
    assert native['snapshot']()['fields'][0]['value']=='retained@example.invalid'
    assert not any(call['name']==EMAIL for call in native['fills'])
    email_policy=next(item for item in native['policies']()
        if json.loads(item['argv'][item['argv'].index('--input')+1])['field']['name']==EMAIL)
    target=json.loads(email_policy['argv'][email_policy['argv'].index('--input')+1])['field']
    assert type(target['value']) is str and target['value']=='retained@example.invalid'
    question=next(q for q in questions.list_q(owner.question_paths(),'open') if q['applies_to'].get('form_question')==EMAIL)
    before=native['snapshot']()
    answer=questions.answer(owner.question_paths(),question['id'],'person@example.invalid',by='phone')
    native['save']('question-answer.json',answer)
    assert native['snapshot']()==before
    count=len(native['policies']());native['fill']()  # Separate explicit operation; real entrance refreshes material.
    later=native['policies']()[count:]
    assert all(json.loads(item['argv'][item['argv'].index('--input')+1])['field']['name']!=EMAIL for item in later)
    row=next(row for row in owner.fill('job-one')['rows'] if row['name']==EMAIL)
    assert row['value']=='person@example.invalid' and row['verified'] and 'source_information' not in row
    assert len(native['attempts'])==2 and not native['actions']
    native['no_final']()


def test_postwrite_native_identity_replacement_holds_without_replay(native):
    native['hooks']['after_email']=lambda:native['stimulus']('replace-email')
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='FORM_CHANGED'
    assert native['snapshot']()['effects']['email']['setters']==[WANTED]
    assert len(native['actions'])==1 and len(native['fills'])==1
    assert native['fills'][0]['receipt']['verified'] is True and not native['snapshot']()['effects']['first']['events']


def test_final_tail_terms_change_holds_after_verified_native_effects(native):
    native['hooks']['tail_terms']=True
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='FORM_CHANGED'
    assert native['snapshot']()['effects']['email']['setters']==[WANTED] and len(native['actions'])==1
    assert len(native['fills'])==2 and 'receipt' in native['fills'][1]
    assert len(native['snapshot']()['stimuli'])==1 and native['snapshot']()['stimuli'][0]['kind']=='terms'
    assert native['snapshot']()['effects']['first']['events']


def test_unconditional_source_read_reply_lease_drift_never_dispatches_foreign(native):
    def change():native['owner'].browser.state['tab']='deliberately-foreign-fixture-tab'
    native['hooks']['first_field_lease']=change
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='SURFACE_PARENT_CHANGED'
    assert native['snapshot']()['effects']['email']['setters']==[WANTED] and len(native['actions'])==1
    assert len(native['fills'])==2 and native['fills'][1]['name']==FIRST
    reply=next(item for item in native['field_replies'] if item['name']==FIRST and 'after_hook_parent_state' in item)
    assert reply['field']['id']=='native-first' and reply['field']['value']==''
    assert reply['captured_state']['tab']==native['reader'].env['CAREER_FIXTURE_TARGET']
    assert reply['after_hook_parent_state']['tab']=='deliberately-foreign-fixture-tab'
    assert not native['snapshot']()['effects']['first']['setters'] and not native['snapshot']()['effects']['first']['events']
    assert not any(item['argv'][0]=='/fixture/pinned/opencli' and item['argv'][6:8]==['fill','#native-first'] for item in native['io'])


def test_person_answer_during_actual_policy_query_holds_before_native_write(native):
    def answer():
        item=next(row for row in native['reads'][-1]['page']['fields'] if row['name']==EMAIL)
        native['owner'].remember_answer('job-one',EMAIL,'late-person@example.invalid','phone',field=item)
    native['hooks']['after_policy']=answer
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='PERSONAL_ANSWER_CHANGED'
    assert len(native['policies']())==1 and not native['fills'] and not native['actions']
    assert not native['snapshot']()['effects']['email']['setters'] and not native['snapshot']()['effects']['first']['events']
