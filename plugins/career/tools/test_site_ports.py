"""Detached ports reached through the staged converter and installed protocol."""
import environment
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from runtime import Refused
from integrations import run as dependency_run
from site_adapter_import import convert
from site_adapters import SiteAdapters
from site_company_import import convert_companies
from site_adapter_import import Source
from site_port_protocol import prepare_port, prepare_browser_port
from site_stored_files import render_stored_files
from test_site_companies import public_runtime
from test_site_answer_bindings import snapshot
from test_site_public_search import install_library_interpreter

FIXTURES=Path(__file__).parent/'fixtures'


def test_converted_saved_file_variant_routes_through_protected_or_owned_browser(tmp_path,public_runtime):
    source=tmp_path/'source';source.mkdir()
    original=Path(__file__).resolve().parents[1]/'fixtures/stored-files/linkedin_page.py'
    shutil.copyfile(original,source/'linkedin_page.py')
    before=(source/'linkedin_page.py').read_bytes()
    clis=tmp_path/'clis';receipt=convert(source,clis)
    api=SiteAdapters(clis);knowledge=api.describe('linkedin',company='stored-files')
    assert knowledge['registration_needs']==[dict(account='jobs',site='linkedin',domains=['www.linkedin.com'],required_for=['form','formfill'])]
    assert knowledge['capabilities']['stored_files']['status']=='partial'
    descriptor=knowledge['observer_descriptor'];artifact='linkedin/stored-file-observer.json'
    assert descriptor['site']=='linkedin' and descriptor['domain']=='www.linkedin.com'
    assert knowledge['observer_file']['sha256']==receipt['files'][artifact]
    assert api.describe('linkedin')['observer_descriptor']==descriptor
    port=next(port for port in receipt['ports'] if port['variant']=='stored-files')
    assert set(port['commands'])=={'form','formfill'} and port['command'] is None
    assert port['source_files']['linkedin_page.py']==hashlib.sha256(before).hexdigest()
    assert set(port['replacements']['linkedin_page.py'])=={'load_registry','save_registry','_sha','select_card'}
    assert any(set(row.get('definitions',[]))=={'ensure_account_resume','choose_resume'} for row in receipt['pending'])
    assert not receipt['complete']
    routed=[]
    api.runner=lambda argv,**kwargs:(routed.append(argv) or '{"ok":true,"data":{"cards":[]}}')
    api.invoke('linkedin','form',company='stored-files')
    assert routed[0][2:]==['run','jobs','--site','linkedin','--','linkedin','stored-file-state']
    assert routed[0][1].endswith('/sign-in.mjs')
    context={'browser':{'handle':'jobs','tab':'fixture','account':'jobs','site':'linkedin','context':'proof'},'standinggrant':'fixture'}
    calls=[]
    def execute(request,*,context):
        calls.append((request,context));return {'cards':[]}
    result=api.invoke('linkedin','form',['--scope','dialog'],company='stored-files',execute=execute,context=context)
    assert calls[0][0]['command']=='stored-file-state' and calls[0][1] is context
    assert 'Saved resumes' in json.dumps(result['knowledge']['notes'])
    with pytest.raises(Refused) as error:api.invoke('linkedin','submit',company='stored-files',execute=execute,context=context)
    assert error.value.code=='CURRENT_REQUEST_REQUIRED' and len(calls)==1
    assert (source/'linkedin_page.py').read_bytes()==before
    (clis/artifact).write_text((clis/artifact).read_text()+' ')
    with pytest.raises(Refused) as error:api.describe('linkedin')
    assert error.value.code=='ADAPTER_OBSERVER_CHANGED'


def test_browser_port_validation_cannot_extend_public_or_submit_authority(tmp_path,public_runtime):
    from copy import deepcopy
    source=tmp_path/'source';source.mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[1]/'fixtures/stored-files/linkedin_page.py',source/'linkedin_page.py')
    original=Source(source);rendered=render_stored_files(original,'linkedin')
    with pytest.raises(Refused) as error:prepare_port(original,'linkedin','stored-files',rendered)
    assert error.value.code=='ADAPTER_PORT_FORMAT'
    for change in ('submit','public','domain','proof','mixed','wrong-domain','name','missing-file','missing-runtime','observer-hash','observer-file'):
        modified=deepcopy(rendered)
        if change=='submit':modified['commands']['submit']=modified['commands']['formfill']
        if change=='public':modified['commands']['formfill']['transport']='public'
        if change=='domain':modified['commands']['form']['domain']='https://www.linkedin.com'
        if change=='proof':modified['proof'][0]['source_sha256']='0'*64
        if change=='mixed':modified['command']={'name':'data','browser':False,'transport':'public'}
        if change=='wrong-domain':modified['commands']['form']['domain']='other.invalid'
        if change=='name':modified['commands']['formfill']['name']='submit'
        if change=='missing-file':modified['files'].pop('stored-file-action.js')
        if change=='missing-runtime':modified['files'].pop('stored-file-runtime.mjs')
        if change=='observer-hash':modified['observer_descriptor']['observer']['sha256']='0'*64
        if change=='observer-file':modified['files'].pop('stored-file-observer.json')
        with pytest.raises(Refused):prepare_browser_port(original,'linkedin','stored-files',modified)


def test_shared_site_routing_and_required_field_helpers_execute_in_user_adapter(tmp_path,public_runtime):
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-routing-source',source)
    clis=tmp_path/'clis';receipt=convert(source,clis)
    assert not receipt['pending']
    api=SiteAdapters(clis,runner=dependency_run)
    def helper(name,values):
        return api.invoke('application-routing','detail',['--helper',name,'--input',json.dumps(values)])['result']['data']
    assert helper('detect_ats',{'url':'https://www.linkedin.com/jobs/view/123'})=='linkedin'
    assert helper('css_id',{'i':':r6:'})=='#\\:r6\\:'
    target='https://jobs.lever.co/example/fixture'
    assert helper('form_url',{'rec':{'url':'https://www.linkedin.com/jobs/view/123','posting':{'apply_url':target}}})==target
    assert helper('required_gaps',{'defined':[{'key':'one','label':'Required','required':True}], 'rows':[]})==['Required: not in the fill']
    for url,wanted in [
        ('https://jobs.ashbyhq.com/example/id?x=1#section','https://jobs.ashbyhq.com/example/id/application?x=1'),
        ('https://jobs.ashbyhq.com/example/id/application?x=1','https://jobs.ashbyhq.com/example/id/application?x=1'),
        ('https://jobs.lever.co/example/id?x=1','https://jobs.lever.co/example/id/apply'),
        ('https://example.myworkdayjobs.com/fr-FR/External/job/id','https://example.myworkdayjobs.com/en-US/External/job/id'),
        ('https://careers.example.invalid/job#section','https://careers.example.invalid/job'),
        (None,'')]:
        assert helper('apply_url',{'url':url})==wanted
    assert not api.describe('application-routing')['registration_needs']


def test_module_aliased_review_hash_executes_as_data_without_submit_authority(tmp_path,public_runtime):
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-review-alias',source)
    clis=tmp_path/'clis';receipt=convert(source,clis)
    assert receipt['complete'] and not receipt['pending']
    api=SiteAdapters(clis,runner=dependency_run)
    expected=hashlib.sha256(b'Name: Fixture Person Signed: <date>').hexdigest()
    texts=['Name: Fixture Person\nSigned: 12/5/2026\nFollow Example Co to stay up to date with their page\n2 hours ago',
           '12/5/2026\n Name: Fixture Person \nSigned: 2026-12-05\nFollow Other Org to stay up to date with their page\n7 minutes ago']
    for text in texts:
        result=api.invoke('linkedin','detail',['--helper','review_key','--input',json.dumps({'text':text})])
        assert result['result']['data']==expected
        assert not result['knowledge']['registration_needs']
    changed=api.invoke('linkedin','detail',['--helper','review_key','--input',json.dumps({'text':texts[0].replace('Fixture Person','Other Person')})])
    assert changed['result']['data']!=expected
    with pytest.raises(Refused) as error:api.invoke('linkedin','submit',context={'review_digest':expected})
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'
    assert receipt['mapping']['custom_apply.py']


def test_converted_material_variant_reads_only_explicit_snapshot(tmp_path,public_runtime):
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-material-bindings',source)
    clis=tmp_path/'clis';receipt=convert(source,clis)
    context=json.loads((source/'snapshot.json').read_text())
    api=SiteAdapters(clis,runner=dependency_run)
    result=api.invoke('workday','detail',['--helper','skills_from_tex','--context',json.dumps(context)],company='material-bindings')
    assert 'ROS 2' in result['result']['data'] and 'context outside bold' not in result['result']['data']
    assert not any('skills_from_tex' in row.get('definitions',[]) for row in receipt['pending'])
    assert any(port['variant']=='material-bindings' for port in receipt['ports'])
    assert not result['knowledge']['registration_needs']


def test_converted_entry_descriptor_hashes_subset_without_retiring_whole_experience(tmp_path,public_runtime):
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-entry-bindings',source)
    clis=tmp_path/'clis';receipt=convert(source,clis)
    api=SiteAdapters(clis,runner=dependency_run);knowledge=api.describe('workday')
    resolver=knowledge['entry_resolver'];fixture=json.loads((source/'current-page.json').read_text())
    result=api.invoke('workday','detail',[*resolver['arguments'],'--context',json.dumps(fixture['context']),
        '--input',json.dumps({'page':fixture['page']})],company=resolver['company'])
    assert result['result']['data']['groups'] and not result['result']['data']['holds']
    assert all(group['observed_complete'] is True for group in result['result']['data']['groups'])
    check=next(check for check in receipt['binding_checks'] if check['symbol']=='fill_my_experience')
    assert check['status']=='requires-automation-proof' and not receipt['complete']
    assert next(port for port in receipt['ports'] if port['variant']=='entry-bindings')['replacements']=={}
    (clis/'workday/entry-bindings.py').write_text('# altered\n')
    with pytest.raises(Refused) as error:api.describe('workday')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'


def test_converted_answer_resolver_uses_hashed_files_and_actual_public_command(tmp_path,public_runtime,snapshot):
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-answer-bindings',source)
    clis=tmp_path/'clis';receipt=convert(source,clis)
    api=SiteAdapters(clis,runner=dependency_run);knowledge=api.describe('bamboohr')
    resolver=knowledge['field_resolver']
    assert resolver['company']=='answer-bindings' and resolver['arguments']==['--helper','resolve-field']
    assert not knowledge['registration_needs']
    result=api.invoke('bamboohr','detail',[*resolver['arguments'],'--context',json.dumps(snapshot),'--input',json.dumps({
        'field':{'name':'Date Available','id':'FabricTextField-12','type':'text','options':[]}})],company=resolver['company'])
    assert result['result']['data']['matched'] and result['result']['data']['value']=='05/01/2032'
    assert not any(row['source']=='apply_bamboohr.py' and 'date_available' in row.get('definitions',[]) for row in receipt['pending'])
    proof=next(port for port in receipt['ports'] if port['site']=='bamboohr')
    assert proof['source_files']['apply_bamboohr.py']==hashlib.sha256((source/'apply_bamboohr.py').read_bytes()).hexdigest()
    program=clis/'bamboohr/bound-answers.py';program.write_text(program.read_text()+'\n# changed\n')
    with pytest.raises(Refused) as error:api.describe('bamboohr')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'
    manifest=json.loads((clis/'bamboohr/career.json').read_text())
    manifest['platform']['field_resolver']['enabled']=False
    (clis/'bamboohr/career.json').write_text(json.dumps(manifest))
    assert api.describe('bamboohr')['field_resolver'] is None


def test_converted_linkedin_resolver_preserves_source_closure_and_bound_native_identity(tmp_path,public_runtime,snapshot):
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-answer-bindings',source)
    clis=tmp_path/'clis';receipt=convert(source,clis)
    api=SiteAdapters(clis,runner=dependency_run);knowledge=api.describe('linkedin')
    resolver=knowledge['field_resolver']
    assert resolver['company']=='answer-bindings' and 'BOUND_ANSWERS.md' in resolver['files']
    assert not knowledge['registration_needs']
    row=dict(fid='text|First name#0',label='First name',widget='text',required=True,value='',
        refs={'input':{'sel':'#first-name','nth':None}},options=[])
    snapshot.update(step_fields=[row],step_labels=['First name'],channel='linkedin')
    result=api.invoke('linkedin','detail',[*resolver['arguments'],'--context',json.dumps(snapshot),
        '--input',json.dumps({'field':{'name':'First name','type':'text','selector':'#first-name'}})],company=resolver['company'])
    assert result['result']['data']['matched'] and result['result']['data']['value']==snapshot['profile']['name']['first_name']
    port=next(port for port in receipt['ports'] if port['site']=='linkedin' and port['variant']=='answer-bindings')
    assert set(port['source_files'])=={'answers_index.py','apply.py','apply_linkedin.py','apply_workday.py','custom_apply.py'}
    assert port['replacements']=={'apply_linkedin.py':['decide']}
    assert not any(row.get('source')=='apply_linkedin.py' and 'decide' in row.get('definitions',[]) for row in receipt['pending'])
    assert any('LinkedIn answer data' in note['text'] for note in result['knowledge']['notes'])
    program=clis/'linkedin/bound-answers.py';program.write_text(program.read_text()+'\n# modified\n')
    with pytest.raises(Refused) as error:api.describe('linkedin')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'


def test_converted_schema_variant_injects_shared_public_core(tmp_path,public_runtime):
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-schema-reads',source)
    clis=tmp_path/'clis';receipt=convert(source,clis)
    api=SiteAdapters(clis,runner=dependency_run)
    result=api.invoke('workable','detail',['--helper','api_fields','--input',json.dumps({'data':[
        {'name':'Fixture','fields':[{'id':'ready','label':'Ready?','required':True,'type':'boolean'}]}]})],company='source-read')
    assert result['result']['data'][0]['options']==['Yes','No']
    assert not result['knowledge']['registration_needs']
    assert not any('api_fields' in row.get('definitions',[]) for row in receipt['pending'])
    port=next(port for port in receipt['ports'] if port['site']=='workable')
    assert port['proof'][0]['status']=='verified' and port['replacements']['workable_page.py']==['api_fields']


def test_converted_anonymous_variant_keeps_optional_backend_inactive(tmp_path,monkeypatch,public_runtime):
    source=tmp_path/'legacy/tools';source.mkdir(parents=True)
    shutil.copyfile(FIXTURES/'site-public-search/session.py',source/'session.py')
    clis=tmp_path/'clis';base=convert(source,clis)
    assert any(row['path']=='session.py' for row in base['source']['dependencies'])
    (source.parent/'platforms.yml').write_text('platforms:\n  - name: Indeed\n    method: bridge-adapter\n    anonymous: python-jobspy\n    saved_searches: [fixture]\n')
    company=convert_companies({'companies':[]},clis,source_root=source.parent)
    assert not any(row.get('field')=='anonymous' for row in company['pending'])
    assert company['platform_mapping'][0]['capabilities']['search']['status']=='pending' # no native bridge fixture
    api=SiteAdapters(clis,runner=dependency_run);knowledge=api.describe('indeed',company='anonymous')
    assert knowledge['capabilities']['anonymous']['company']=='anonymous'
    assert not knowledge['registration_needs']
    _,fixture,calls=install_library_interpreter(clis/'indeed',tmp_path,monkeypatch)
    fixture.write_text(json.dumps({'rows':[{'site':'indeed','title':'Fixture','job_url':'https://jobs.example.invalid/one'}]}))
    result=api.invoke('indeed','search',['fixture'],company='anonymous')
    assert result['result']['data'][0]['title']=='Fixture' and calls.is_file()
    assert 'sources' not in (company['settings'] or {})
