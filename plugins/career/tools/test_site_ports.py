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


def test_artifact_validation_is_reusable_without_historical_source_or_retirement(public_runtime):
    from site_port_protocol import validate_port_artifacts
    files={'data.js':"import {cli} from '@jackwener/opencli/registry';cli({site:'fixture',name:'data',browser:false,access:'read',func:async()=>({})});",
           'helper.py':'raise AssertionError("COMPILE_ONLY")\n'}
    commands={'detail':dict(site='fixture',name='data',browser=False,access='read')}
    assert validate_port_artifacts(files,commands=commands)==files
    assert validate_port_artifacts({'helper.py':files['helper.py']})=={'helper.py':files['helper.py']}
    for changed in ({'data.js':files['data.js']+"\nimport './missing.mjs';"},
                    {'helper.py':'def broken(:pass'}, {'note.md':'\ud800'}):
        with pytest.raises(Refused) as error:validate_port_artifacts(changed,commands=commands)
        assert error.value.code=='ADAPTER_PORT_FORMAT'


def test_material_policy_proposal_is_hashed_public_data_without_retiring_source_effects(tmp_path,public_runtime):
    from site_material_policy import render_material_policy
    from test_site_material_policy import snapshot,entry
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-material-policy',source)
    source_model=Source(source)
    prepared=prepare_port(source_model,'application-routing','material-policy',render_material_policy(source_model))
    assert prepared['material_resolver']['adapter']=='application-routing'
    assert prepared['replacements']=={}
    clis=tmp_path/'clis';receipt=convert(source,clis)
    proposal=receipt['proposed_source_policy']
    assert proposal['adapter']=='application-routing' and proposal['company']=='material-policy'
    assert proposal['operations']==['resume','portfolio']
    assert proposal['files']==prepared['file_hashes']
    assert proposal['readset']==prepared['material_readset']
    assert proposal['readset']['sha256']==proposal['files'][proposal['readset']['path']]
    assert proposal['notes']==[{'path':'MATERIAL_POLICY.md','sha256':proposal['files']['MATERIAL_POLICY.md']}]
    assert proposal['source_files']['apply.py']==hashlib.sha256((source/'apply.py').read_bytes()).hexdigest()
    assert all(row['scope']=='material-selection-policy' and row['subset'] for row in proposal['proof'])
    for name,expected in proposal['files'].items():
        assert receipt['files']['application-routing/'+name]==expected
    api=SiteAdapters(clis,runner=dependency_run)
    knowledge=api.describe('application-routing',company='material-policy')
    assert knowledge['commands']['detail']['name']=='material-policy' and not knowledge['registration_needs']
    assert knowledge['capabilities']['material_policy_data']['status']=='data-only'
    manifest=json.loads((clis/'application-routing/career.json').read_text())
    assert 'material_resolver' not in manifest['platform'] and 'source_policy' not in manifest
    result=api.invoke('application-routing','detail',['--input',json.dumps({'record':{},'resume_arg':'cv.pdf'}),
        '--context',json.dumps(snapshot([entry('/career/cv.pdf')]))],company=proposal['company'])
    assert result['result']['data']['logical_path']=='resume/cv.pdf'
    pending={name for row in receipt['pending'] for name in row.get('definitions',[])}
    assert {'pick_resume','portfolio_pdf'}<=pending and not receipt['complete']


def test_material_policy_proposal_rejects_authority_metadata_and_missing_executable_closure(tmp_path,public_runtime):
    import copy
    from site_material_policy import render_material_policy
    source=tmp_path/'source';shutil.copytree(FIXTURES/'site-material-policy',source);model=Source(source)
    rendered=render_material_policy(model)
    for change in ('authority','namespace','browser','missing-runtime','retirement','readset-hash','readset-missing'):
        candidate=copy.deepcopy(rendered)
        if change=='authority':candidate['material_resolver']['grant']=True
        elif change=='namespace':candidate['material_resolver']['adapter']='other'
        elif change=='browser':candidate['command']['browser']=True
        elif change=='missing-runtime':candidate['files']['material-policy.js']="import './missing.mjs';\n"+candidate['files']['material-policy.js']
        elif change=='readset-hash':candidate['material_readset']['sha256']='0'*64
        elif change=='readset-missing':candidate['files'].pop(candidate['material_readset']['path'])
        else:candidate['replacements']={'apply.py':['pick_resume']}
        with pytest.raises(Refused):prepare_port(model,'application-routing','material-policy',candidate)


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
    binding=dict(version=1,enabled=True,material_role='resume',name='Resume',observer_sha256=descriptor['observer']['sha256'])
    manifest=json.loads((clis/'linkedin/career.json').read_text())
    assert manifest['platform']['stored_file_binding']==manifest['companies']['stored-files']['stored_file_binding']==binding
    assert knowledge['stored_file_binding']==binding
    assert api.describe('linkedin')['stored_file_binding']==binding
    assert descriptor['site']=='linkedin' and descriptor['domain']=='www.linkedin.com'
    assert knowledge['observer_file']['sha256']==receipt['files'][artifact]
    assert api.describe('linkedin')['observer_descriptor']==descriptor
    port=next(port for port in receipt['ports'] if port['variant']=='stored-files')
    assert set(port['commands'])=={'form','formfill'} and port['command'] is None
    assert port['stored_file_binding']==binding
    assert any(proof.get('symbol')=='choose_resume' and proof.get('subset') for proof in port['proof'])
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
    for change in ('submit','public','domain','proof','mixed','wrong-domain','name','missing-file','missing-runtime','observer-hash','observer-file','binding-hash','binding-role','binding-extra','binding-no-observer','subset-retirement','scope-retirement'):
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
        if change=='binding-hash':modified['stored_file_binding']['observer_sha256']='0'*64
        if change=='binding-role':modified['stored_file_binding']['material_role']='guessed'
        if change=='binding-extra':modified['stored_file_binding']['grant']=True
        if change=='binding-no-observer':modified.pop('observer_descriptor')
        if change=='subset-retirement':modified['replacements']['linkedin_page.py'].append('choose_resume')
        if change=='scope-retirement':
            next(proof for proof in modified['proof'] if proof['symbol']=='select_card')['scope']='schema-policy-metadata'
        with pytest.raises(Refused) as error:prepare_browser_port(original,'linkedin','stored-files',modified)
        if change in ('subset-retirement','scope-retirement'):assert error.value.code=='ADAPTER_PORT_PROOF'
    whole=deepcopy(rendered)
    for proof in whole['proof']:
        if 'subset' not in proof:proof['scope']='whole-symbol'
    assert prepare_browser_port(original,'linkedin','stored-files',whole)['replacements']==rendered['replacements']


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
    native=dict(name='Date Available',id='FabricTextField-12',selector='#date-available',type='text',options=[])
    snapshot.update(fields=[native],step_fields=[dict(fid='date-available',label='Date Available',widget='text',required=False,
        refs={'input':{'sel':'#date-available','nth':None}})])
    result=api.invoke('bamboohr','detail',[*resolver['arguments'],'--context',json.dumps(snapshot),'--input',json.dumps({
        'field':native})],company=resolver['company'])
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
    native=dict(name='First name',type='text',selector='#first-name')
    snapshot.update(fields=[native],step_fields=[row],step_labels=['First name'],channel='linkedin')
    result=api.invoke('linkedin','detail',[*resolver['arguments'],'--context',json.dumps(snapshot),
        '--input',json.dumps({'field':native})],company=resolver['company'])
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


@pytest.fixture
def normalized_schema_source(tmp_path):
    root=tmp_path/'legacy';root.mkdir()
    shutil.copytree(FIXTURES/'company-import-source',root,dirs_exist_ok=True)
    tools=root/'tools'
    shutil.copytree(FIXTURES/'site-schema-reads',tools,dirs_exist_ok=True)
    for module in ('apply','workable_page'):
        file=tools/(module+'.py')
        file.write_text(file.read_text()+'\n'+(tools/'core'/(module+'.py')).read_text())
    return root


def test_converted_normalized_schema_descriptor_hashes_complete_emitted_closure(normalized_schema_source,tmp_path,public_runtime):
    clis=tmp_path/'clis';receipt=convert(normalized_schema_source/'tools',clis)
    for site in ('greenhouse','ashby','lever','workable'):
        port=next(row for row in receipt['ports'] if row['site']==site and row['variant']=='source-read')
        manifest=json.loads((clis/site/'career.json').read_text())
        resolver=manifest['platform']['schema_resolver']
        assert resolver==dict(port['schema_resolver'],files=port['file_hashes'])
        assert resolver['company']=='source-read' and resolver['arguments']==['--helper','core-schema']
        assert 'source-schema.js' in resolver['files']
        for name,expected in resolver['files'].items():
            assert hashlib.sha256((clis/site/name).read_bytes()).hexdigest()==expected==receipt['files'][site+'/'+name]
        knowledge=SiteAdapters(clis).describe(site)
        assert knowledge['schema_resolver']==resolver
        assert not knowledge['registration_needs']
    assert 'schema_resolver' not in json.loads((clis/'smartrecruiters/career.json').read_text())['platform']
    assert not any(set(row.get('definitions',[])) & {'greenhouse_prefill','ashby_prefill','form_definition','definition_blockers'}
        for port in receipt['ports'] for row in [dict(definitions=sum(port['replacements'].values(),[]))])
    (clis/'greenhouse/source-schema-parser.py').write_text('# changed parser\n')
    with pytest.raises(Refused) as error:SiteAdapters(clis).describe('greenhouse')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'


@pytest.mark.parametrize('board',[None,'','fixture-board',' literal board '])
def test_company_schema_defaults_bind_literal_board_and_keep_native_page_identity(normalized_schema_source,tmp_path,public_runtime,board):
    import subprocess
    clis=tmp_path/'clis';base=convert(normalized_schema_source/'tools',clis)
    config={'companies':[dict(name='Example & Sons',ats='greenhouse',board=board,
        careers_url='https://jobs.example.invalid/apply?gh_jid=42',domain='robotics',require_domain=True)]}
    before=json.loads(json.dumps(config))
    receipt=convert_companies(config,clis,source_root=normalized_schema_source)
    assert config==before
    row=receipt['companies']['companies'][0];mapping=receipt['company_mapping'][0]
    assert row['domain']=='robotics' and row['require_domain'] is True and 'board' not in row
    knowledge=SiteAdapters(clis).describe(row['adapter'],company=row['adapter_company'])
    resolver=knowledge['schema_resolver']
    original=json.loads((clis/'greenhouse/career.json').read_text())['platform']['schema_resolver']
    defaults={} if board is None else {'board':board}
    assert resolver==dict(original,input_defaults=defaults)
    binding=mapping['schema_resolver_binding']
    assert binding==dict(path='greenhouse/companies/example-sons/source.json',field='board',value=board,
        sha256=receipt['files']['greenhouse/companies/example-sons/source.json'])
    assert json.loads((clis/binding['path']).read_text())['board']==board
    assert not knowledge['registration_needs']
    payload=dict(url='https://jobs.example.invalid/apply?gh_jid=42',page_fields=[dict(
        key='name',name='Native name',kind='text',selector='#native',value='Kept')],**defaults)
    preload=tmp_path/'schema-fetch.mjs';log=tmp_path/'schema-requests.json'
    responses=json.loads((FIXTURES/'site-schema-reads/cases.json').read_text())['greenhouse']['responses']
    preload.write_text("import fs from 'node:fs';const responses="+json.dumps(responses)+",calls=[];globalThis.fetch=async(url,init)=>{calls.push(String(url));fs.writeFileSync("+json.dumps(str(log))+",JSON.stringify(calls));return new Response(JSON.stringify(responses.shift().json),{status:200});};")
    def run(argv,**kwargs):
        result=subprocess.run([argv[0],'--import',str(preload),*argv[1:]],text=True,capture_output=True)
        assert result.returncode==0,result.stderr
        return result.stdout
    api=SiteAdapters(clis,runner=run)
    result=api.invoke('greenhouse','detail',[*resolver['arguments'],'--input',json.dumps(payload)],company=resolver['company'])['result']['data']
    if board:
        assert result['status']=='available'
        assert json.loads(log.read_text())==['https://boards-api.greenhouse.io/v1/boards/'+board.replace(' ','%20')+'/jobs/42?questions=true']
        assert result['page_fields'][0]['selector']=='#native' and result['page_fields'][0]['value']=='Kept'
        assert all('selector' not in field for field in result['fields'])
    else:
        assert result['status']=='unavailable' and result['fields'] is None and not log.exists()
    assert base['pending']  # Schema availability does not retire whole source wrappers.


@pytest.mark.parametrize('board',[True,1,[],{}])
def test_company_schema_board_rejects_nonliteral_data_without_publishing(normalized_schema_source,tmp_path,public_runtime,board):
    clis=tmp_path/'clis';convert(normalized_schema_source/'tools',clis)
    before={file.relative_to(clis):file.read_bytes() for file in clis.rglob('*') if file.is_file()}
    with pytest.raises(Refused) as error:
        convert_companies({'companies':[dict(name='Bad Board',ats='greenhouse',board=board)]},clis,source_root=normalized_schema_source)
    assert error.value.code=='ADAPTER_COMPANY_FORMAT'
    assert before=={file.relative_to(clis):file.read_bytes() for file in clis.rglob('*') if file.is_file()}
