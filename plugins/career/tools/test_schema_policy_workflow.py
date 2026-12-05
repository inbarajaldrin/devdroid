"""Source schema policies use owned keys and verified journey readbacks."""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from application_schema import ApplicationSchema,require_values
from runtime import Refused,read_json,write_json
from site_schema_reads import render_site_reads
from test_application_schema import Definitions,definition,installed,fill,approve
from test_site_schema_reads import source,core_source,policy_source
from test_site_companies import public_runtime
from test_workflow import system,current_request
from test_form_reader import reader


def bound(policy_source,site,fields,*,phase='definition',status='available'):
    descriptor=render_site_reads(policy_source,site)['schema_resolver']
    adapter=Definitions(fields,status=status)
    instance=ApplicationSchema(dict(site=site,schema_resolver=descriptor),
        dict(id='job',url='https://raw.invalid/job',posting={'apply_url':'https://resolved.invalid/apply'}),
        'https://current.invalid/step',phase=phase,adapters=adapter)
    return instance,adapter


@pytest.mark.parametrize('site,key',[('greenhouse','id'),('ashby','field_path'),('workable','native_name')])
def test_policy_keys_and_advisories_never_replace_native_contract(policy_source,site,key):
    instance,_=bound(policy_source,site,[dict(definition('answer','API label',options=['API option']),ats_type='Date')],phase='prefill')
    field=dict(name='Native label',selector='#native',type='select',value='Native option',required=False,
               options=[],write={'command':'select'},compare={'mode':'exact'},**{key:'answer'})
    page=dict(fields=[field],unknown=[{'selector':'#other'}],unreadable=['other'],blocked=True)
    before=deepcopy(page);observed=instance.observe(page)
    assert page==before
    actual=observed['fields'][0]
    assert actual['schema_key']=='answer' and actual['schema_required'] and not actual['required']
    assert {name:actual[name] for name in field}==field
    assert observed['unknown']==page['unknown'] and observed['unreadable']==page['unreadable'] and observed['blocked']
    if site=='greenhouse':assert actual['schema_advisory']=={'options':['API option']}
    if site=='ashby':assert actual['schema_advisory']=={'ats_type':'Date'}
    if site=='workable':assert 'schema_advisory' not in actual


@pytest.mark.parametrize('site,wrong',[('ashby',{'id':'answer','aid':'answer'}),('workable',{'id':'answer','aid':'answer'})])
def test_prefill_key_only_never_uses_accessible_label_aid_or_other_key(policy_source,site,wrong):
    instance,_=bound(policy_source,site,[definition('answer','Same label')],phase='prefill')
    observed=instance.observe({'fields':[dict(name='Same label',selector='#native',**wrong)]})
    assert 'schema_key' not in observed['fields'][0] and not instance.coverage
    assert observed['schema_api_only']==instance.definition['fields']


def test_mutable_prefill_metadata_controls_promotion_not_final_definition_gate(policy_source):
    descriptor=render_site_reads(policy_source,'greenhouse')['schema_resolver']
    descriptor['policy']['prefill']['metadata']=['empty-option-hints']
    knowledge=dict(site='greenhouse',schema_resolver=descriptor);rec=dict(id='job',url='https://fixture.invalid/job')
    native={'fields':[dict(id='email',name='Email',type='combobox',required=False,options=[])]}
    prefill=ApplicationSchema(knowledge,rec,rec['url'],phase='prefill',adapters=Definitions([definition(options=['API'])]))
    field=prefill.observe(native)['fields'][0]
    assert 'schema_required' not in field and field['schema_advisory']=={'options':['API']} and field['options']==[]
    final=ApplicationSchema(knowledge,rec,rec['url'],adapters=Definitions([definition(options=['API'])]))
    assert final.observe(native)['fields'][0]['schema_required']


@pytest.mark.parametrize('site', ['greenhouse','ashby','workable'])
@pytest.mark.parametrize('phase',['prefill','definition'])
def test_source_phase_uses_distinct_raw_resolved_and_current_inputs(policy_source,site,phase):
    _,adapter=bound(policy_source,site,[],phase=phase)
    argv=adapter.calls[0][0][2]
    data=json.loads(argv[argv.index('--input')+1])
    assert data['phase']==phase and data['record_url']=='https://raw.invalid/job'
    assert data['url']==('https://raw.invalid/job' if site=='greenhouse' and phase=='prefill' else 'https://current.invalid/step')
    assert data.get('application_url')==('https://resolved.invalid/apply' if site=='ashby' and phase=='definition' else None)


def test_current_primary_prefill_keeps_explicit_raw_record_fallback(policy_source):
    descriptor=render_site_reads(policy_source,'greenhouse')['schema_resolver']
    descriptor['policy']['prefill'].update(url='current',fallback='record')
    adapter=Definitions([])
    schema=ApplicationSchema(dict(site='greenhouse',schema_resolver=descriptor),
        dict(id='job',url='https://raw.invalid/job',posting={'apply_url':'https://resolved.invalid/apply'}),
        'https://current.invalid/step',phase='prefill',adapters=adapter)
    argv=adapter.calls[0][0][2];data=json.loads(argv[argv.index('--input')+1])
    assert data['url']=='https://current.invalid/step' and data['record_url']=='https://raw.invalid/job'
    assert data['phase']=='prefill' and 'application_url' not in data
    assert schema.resolver['policy']['prefill']['fallback']=='record'


@pytest.mark.parametrize('fallback',[None,True,[], 'resolved-application'])
def test_schema_rejects_unknown_prefill_reference_fallback_before_invocation(policy_source,fallback):
    descriptor=render_site_reads(policy_source,'greenhouse')['schema_resolver']
    descriptor['policy']['prefill']['fallback']=fallback
    adapter=Definitions([])
    with pytest.raises(Refused) as error:
        ApplicationSchema(dict(site='greenhouse',schema_resolver=descriptor),dict(id='job',url='https://raw.invalid/job'),
            'https://current.invalid/step',phase='prefill',adapters=adapter)
    assert error.value.code=='ADAPTER_SCHEMA_POLICY' and not adapter.calls


def test_only_definition_applies_one_terminal_suffix_and_keeps_raw_evidence(policy_source):
    fields=[definition('email','API-only label')]
    field=dict(id='email[]',name='Email',selector='#native')
    prefill,_=bound(policy_source,'greenhouse',fields,phase='prefill')
    assert not prefill.observe({'fields':[field]})['fields'][0].get('schema_key')
    final,_=bound(policy_source,'greenhouse',fields)
    actual=final.observe({'fields':[field]})['fields'][0]
    assert actual['id']=='email[]' and actual['selector']=='#native'
    assert actual['schema_binding']['native_key']=='email[]' and actual['schema_key']=='email'
    twice,_=bound(policy_source,'greenhouse',fields)
    assert not twice.observe({'fields':[dict(field,id='email[][]')]})['fields'][0].get('schema_key')


@pytest.mark.parametrize('definitions,native',[
    ([definition('x','First'),definition('x[]','Second')],[dict(id='x',name='First')]),
    ([definition('x','First')],[dict(id='x',name='First'),dict(id='x[]',name='Second')]),
])
def test_definition_transform_collisions_hold_without_last_wins(policy_source,definitions,native):
    instance,_=bound(policy_source,'greenhouse',definitions)
    with pytest.raises(Refused) as error:instance.observe({'fields':native})
    assert error.value.code=='APPLICATION_SCHEMA_AMBIGUOUS'


def test_unavailable_prefill_is_pending_and_never_an_empty_or_unsupported_definition(policy_source):
    instance,_=bound(policy_source,'ashby',None,phase='prefill',status='unavailable')
    assert instance.observe({'fields':[]})=={'fields':[]}
    with pytest.raises(Refused):instance.require_coverage()
    with pytest.raises(Refused):require_values({'schema':instance.receipt(),'rows':[]})
    with pytest.raises(Refused):bound(policy_source,'ashby',None,status='unavailable')
    with pytest.raises(Refused):bound(policy_source,'ashby',None,status='unsupported')


@pytest.fixture
def policy_installed(installed,policy_source):
    directory=installed['directory'];rendered=render_site_reads(policy_source,'greenhouse')
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    manifest=read_json(directory/'career.json')
    manifest['platform']['schema_resolver']=dict(rendered['schema_resolver'],files={name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()})
    write_json(directory/'career.json',manifest)
    for field in installed['system'].browser.fields:field.setdefault('id','')
    return installed


def test_actual_public_policy_finishes_with_fresh_definition_and_current_readbacks(policy_installed):
    system=policy_installed['system']
    policy_installed['set_fields']([definition(label='API-only label'),definition('extra','Optional API question',False)])
    next(field for field in system.browser.fields if field['name']=='Email')['id']='email[]'
    result=fill(system)
    assert result['complete'] and result['schema']['definition']['evidence']['phase']=='definition'
    row=next(row for row in result['rows'] if row['name']=='Email')
    assert row['schema_key']=='email' and row['schema_binding']['native_key']=='email[]' and row['verified']
    assert result['schema']['api_only']==[definition('extra','Optional API question',False)]
    require_values(result)
    assert len(read_json(policy_installed['log']))==2 and not system.browser.clicks


def test_policy_proposal_preserves_native_keys_and_matches_fresh_fill(policy_installed):
    from test_workflow import seed
    system=policy_installed['system'];fill(system);system.dispatch('park','job-one')
    seed(system,'fresh-policy',adapter='greenhouse')
    rec=system.record('fresh-policy');rec['url']='https://boards.greenhouse.io/fixture/jobs/43';system.save(rec)
    proposed=system.dispatch('propose','fresh-policy',template_id='job-one')
    assert proposed['state']=='proposed' and proposed['live_verified'] is False,proposed
    system.dispatch('pick','fresh-policy',decision='approved')
    result=system.dispatch('fill','fresh-policy')
    assert proposed['approved_content']==system.approval_content(system.fill('fresh-policy'))
    assert not system.browser.clicks


def test_old_template_without_observed_native_keys_needs_refresh(policy_installed):
    from test_workflow import seed
    system=policy_installed['system'];template=fill(system);system.dispatch('park','job-one')
    for row in template['rows']:row.pop('id',None)
    for step in template['steps']:
        for row in step['rows']:row.pop('id',None)
    write_json(system.adir('job-one')/'form_fill.json',template)
    seed(system,'old-policy',adapter='greenhouse')
    rec=system.record('old-policy');rec['url']='https://boards.greenhouse.io/fixture/jobs/43';system.save(rec)
    result=system.dispatch('propose','old-policy',template_id='job-one')
    assert result['state']=='needs_preview' and result['code']=='PROPOSAL_SCHEMA',result
    assert not system.browser.clicks


@pytest.mark.parametrize('failed_phase',['prefill','definition'])
def test_actual_public_native_only_preparation_needs_successful_final_definition(policy_installed,tmp_path,failed_phase):
    preload=tmp_path/'fetch.mjs'
    text=preload.read_text().replace('status:200',"status:(calls.length==="+('1' if failed_phase=='prefill' else '2')+"?503:200)")
    preload.write_text(text)
    system=policy_installed['system']
    if failed_phase=='prefill':
        result=fill(system)
        assert result['complete'] and result['schema']['definition']['status']=='available'
        require_values(result)
    else:
        system.dispatch('pick','job-one',decision='approved')
        with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
        assert error.value.code=='APPLICATION_SCHEMA_UNAVAILABLE'
        assert not (system.fill('job-one') or {}).get('complete')
    assert system.browser.writes and not system.browser.clicks


def test_actual_public_raw_record_prefill_is_distinct_from_resolved_definition(policy_installed):
    system=policy_installed['system'];rec=system.record('job-one')
    rec.setdefault('posting',{})['apply_url']='https://boards.greenhouse.io/fixture/jobs/43';system.save(rec)
    result=fill(system)
    urls=read_json(policy_installed['log'])
    assert '/jobs/42?' in urls[0] and '/jobs/43?' in urls[1]
    assert result['schema']['binding']['record_url'].endswith('/42')
    assert result['schema']['binding']['application_url'].endswith('/43')


def test_final_definition_uses_only_readbacks_from_this_multistep_journey(policy_installed,tmp_path):
    from test_steps import Steps
    system=policy_installed['system'];system.browser=Steps()
    policy_installed['set_fields']([definition(),definition('start','Start date')])
    preload=tmp_path/'fetch.mjs'
    preload.write_text(preload.read_text().replace('status:200','status:(calls.length===1?503:200)'))
    result=fill(system)
    assert result['schema']['coverage']['email']['step']=='contact'
    assert result['schema']['coverage']['start']['step']=='replies'
    require_values(result)
    assert all(row['verified'] for row in result['rows']) and not system.browser.clicks


def test_policy_restore_and_final_refresh_keep_the_saved_primary_url(policy_installed,monkeypatch):
    import integrations
    system=policy_installed['system'];result=fill(system);runner=integrations.run;inputs=[]
    def captured(argv,**kwargs):
        if '--input' in argv:inputs.append(json.loads(argv[argv.index('--input')+1]))
        return runner(argv,**kwargs)
    monkeypatch.setattr(integrations,'run',captured)
    observed=system.browser.read
    system.browser.read=lambda:{**observed(),'url':result['url']+'/review'}
    # This isolates the definition phase input before the ordinary saved-page
    # comparison rejects the changed page URL.
    with pytest.raises(Refused):system._walk_saved(deepcopy(result))
    assert inputs[0]['phase']=='definition' and inputs[0]['url']==result['url']


@pytest.mark.parametrize('change',['id','value','heading'])
def test_final_public_definition_io_cannot_hide_current_native_drift(policy_installed,monkeypatch,change):
    import integrations
    system=policy_installed['system'];runner=integrations.run;calls=[]
    def changed(argv,**kwargs):
        result=runner(argv,**kwargs);calls.append(True)
        if len(calls)==2:
            if change=='heading':
                read=system.browser.read
                system.browser.read=lambda:{**read(),'heading':'Changed role after definition read'}
            else:next(field for field in system.browser.fields if field['name']=='Email')[change]='changed-after-write'
        return result
    monkeypatch.setattr(integrations,'run',changed)
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code in ('FORM_CHANGED','READBACK_MISMATCH')
    assert not (system.fill('job-one') or {}).get('complete') and not system.browser.clicks


def test_owned_ancestor_field_path_never_uses_neighbour_form_or_other_root(reader,policy_source):
    page=reader('''<h1>Application</h1><form data-field-path="not-a-field"><div data-field-path="employment.email"><label>Email<input id="email" name="native-email" type="email"></label></div><label>Other<input id="other"></label><button>Submit application</button></form>''')
    email=next(field for field in page['fields'] if field['name']=='Email')
    other=next(field for field in page['fields'] if field['name']=='Other')
    assert email['field_path']=='employment.email' and email['native_name']=='native-email'
    assert other['field_path']==''
    page=reader('''<h1>Application</h1><form><div data-field-path="outer"><div id="host"></div></div><button>Submit application</button></form><script>document.querySelector('#host').attachShadow({mode:'open'}).innerHTML='<label>Email<input id="email"></label>'</script>''')
    assert page['fields'][0]['field_path']==''
    reader('''<h1>Application</h1><form><div id="ambiguous"><label>First<input></label><label>Second<input></label></div><button>Submit application</button></form>''')
    reader.command('eval',"document.querySelector('#ambiguous').setAttribute('data-field-path','shared');true")
    page=reader.command('eval',reader.source)
    assert not page['unreadable'] and all(field['field_path'] is None for field in page['fields'])
    schema,_=bound(policy_source,'ashby',[definition()])
    with pytest.raises(Refused) as error:schema.observe(page)
    assert error.value.code=='APPLICATION_SCHEMA_FIELDS'


@pytest.mark.parametrize('owner',['other','missing'])
def test_ancestor_metadata_cannot_cross_actual_native_form_ownership(reader,owner):
    from root_actions import root_source
    reader('<h1>Application</h1><form id="layout"><div id="wrapper"><input id="target" form="'+owner+'"></div></form><form id="other"></form>')
    reader.command('eval',"document.querySelector('#wrapper').setAttribute('data-field-path','wrong-owner');true")
    code=reader.command('eval',"(()=>{const dom=("+root_source()+")(document);try{return dom.fieldAttribute(document.querySelector('#target'),'data-field-path')}catch(error){return error.code}})()")
    assert code=='NATIVE_KEY_AMBIGUOUS'


def test_native_name_and_field_path_are_observed_and_final_guard_rechecks_actual_control(policy_installed,reader):
    from integrations import OpenCLIBrowser
    system=policy_installed['system']
    reader('''<h1>Application</h1><form><label>Email<input id="email" name="native-email" data-field-path="source-email" type="email"></label><button type="submit">Submit application</button></form>''')
    path=reader.url.removeprefix(reader.base);reader.pages[path+'?gh_jid=42']=reader.pages[path]
    url=reader.url+'?gh_jid=42'
    manifest=read_json(policy_installed['directory']/'career.json')
    manifest['platform']['schema_resolver']['input_defaults']={'board':'fixture'}
    write_json(policy_installed['directory']/'career.json',manifest)
    rec=system.record('job-one');rec['url']=url;system.save(rec)
    settings=read_json(system.root/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled')
    write_json(system.root/'settings.json',settings)
    system.browser=OpenCLIBrowser(settings,root=system.root,runner=reader.runner)
    result=fill(system);row=result['rows'][0]
    assert row['native_name']=='native-email' and row['field_path']=='source-email'
    approve(system);request=current_request(system);last=result['steps'][-1]
    approved=(deepcopy(last['rows']),last.get('prefix'),last['url'],last)
    assert system.browser.preflight_submit('Submit application',approved=approved,context=system.submit_context('job-one',request))['career_preflight']
    reader.command('eval',"document.querySelector('#email').id='changed-email';true")
    with pytest.raises(Refused):system.browser.preflight_submit('Submit application',approved=approved,context=system.submit_context('job-one',request))
    assert not reader.posts


def test_public_ashby_definition_binds_owned_ancestor_and_same_dom_guard(policy_installed,policy_source,reader,tmp_path):
    from integrations import OpenCLIBrowser
    from test_site_schema_reads import CASES
    rendered=render_site_reads(policy_source,'ashby')
    directory=policy_installed['directory'].parent/'ashby';directory.mkdir()
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    descriptor=dict(rendered['schema_resolver'],files={name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()})
    write_json(directory/'career.json',dict(version=1,site='ashby',platform=dict(version=1,commands={},schema_resolver=descriptor),
        companies={'source-read':dict(version=1,commands={'detail':rendered['command']})}))
    (directory/'package.json').write_text('{"type":"module"}')
    payload=deepcopy(CASES['ashby']['responses'][0]['json'])
    payload['data']['jobPosting']['applicationForm']['sections'][0]['fieldEntries'][0]['field']['title']='API-only label'
    write_json(tmp_path/'definition.json',payload)
    rec=dict(id='job',url='https://jobs.ashbyhq.com/Example/12345678-1234-1234-1234-123456789abc/application')
    instance=ApplicationSchema(dict(site='ashby',schema_resolver=descriptor),rec,rec['url'])
    reader('''<h1>Application</h1><form><div data-field-path="_systemfield_email" id="owner"><label>Email<input id="native" type="email" value="person@example.org"></label></div><button type="submit">Submit application</button></form>''')
    system=policy_installed['system'];settings=read_json(system.root/'settings.json');settings['live_browser_writes']='Enabled'
    browser=OpenCLIBrowser(settings,root=system.root,runner=reader.runner)
    browser.open(reader.url,'demo','example','ashby-metadata')
    page=instance.observe(browser.read());instance.require_coverage()
    field=page['fields'][0]
    assert field['schema_key']=='_systemfield_email' and field['schema_binding']['native_key']=='_systemfield_email'
    row=dict(field,options=field.get('options',[]),missing=False,human_completed=False)
    approved=([row],None,page['url'],page)
    assert browser.preflight_submit('Submit application',approved=approved)['career_preflight']
    reader.command('eval',"document.querySelector('#owner').setAttribute('data-field-path','changed');true")
    with pytest.raises(Refused):browser.preflight_submit('Submit application',approved=approved)
    assert not reader.posts
