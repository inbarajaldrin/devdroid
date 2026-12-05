"""Company migration stages real public OpenCLI commands without an employer account."""
import environment
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

import integrations
from runtime import CODE, Refused
from site_adapters import SiteAdapters
from site_company_import import convert_companies


@pytest.fixture
def public_runtime(tmp_path,monkeypatch,browser_dependencies):
    package=Path(browser_dependencies['opencli'])
    signin=tmp_path/'signin'
    for source,target in [(package,signin/'opencli/node_modules/@jackwener/opencli'),
                          (Path(browser_dependencies['commander']),signin/'opencli/node_modules/commander')]:
        target.parent.mkdir(parents=True,exist_ok=True);target.symlink_to(source,target_is_directory=True)
    monkeypatch.setenv('SIGN_IN_HOME',str(signin))
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(CODE.parent/'sign-in/scripts/sign-in.mjs'))
    return signin


@pytest.fixture
def company_source(tmp_path):
    source=tmp_path/'legacy';source.mkdir()
    shutil.copytree(Path(__file__).parent/'fixtures/company-import-source',source,dirs_exist_ok=True)
    return source


def public_search(api,adapter,company,tmp_path,response):
    preload=tmp_path/'fetch-fixture.mjs';log=tmp_path/'requests.json'
    preload.write_text("import fs from 'node:fs';globalThis.fetch=async(url,init)=>{fs.writeFileSync("+json.dumps(str(log))+",JSON.stringify({url,method:init.method,body:init.body}));return new Response(JSON.stringify("+json.dumps(response)+"),{status:200});};")
    def run(argv,**kwargs):
        result=subprocess.run([argv[0],'--import',str(preload),*argv[1:]],text=True,capture_output=True)
        assert result.returncode==0,result.stderr
        return result.stdout
    api.runner=run
    result=api.invoke(adapter,'search',company=company)
    return result,json.loads(log.read_text())


def test_observed_ats_feed_runs_through_public_opencli_without_an_account(company_source,tmp_path,public_runtime):
    config={'title_filter':{'domain':['robotics']},'companies':[{'name':'Example','ats':'greenhouse','board':'observed-board',
        'careers_url':'https://careers.example.invalid/','domain':'robotics','require_domain':True,'tier':1,'note':'Company caution'}]}
    original=copy.deepcopy(config);clis=tmp_path/'clis'
    receipt=convert_companies(config,clis,source_root=company_source)
    assert config==original and receipt['complete']
    company=receipt['companies']['companies'][0]
    assert company=={'name':'Example','tier':1,'domain':'robotics','require_domain':True,
                     'login':'example','adapter':'greenhouse','adapter_company':'example'}
    assert not receipt['company_mapping'][0]['registration_needs']
    assert receipt['source_files']['tools/scan.mjs']
    api=SiteAdapters(clis)
    knowledge=api.describe('greenhouse',company='example')
    assert knowledge['login']=='example' and knowledge['commands']['search']['site']=='example'
    assert knowledge['commands']['search']['browser'] is False and not knowledge['registration_needs']
    result,request=public_search(api,'greenhouse','example',tmp_path,{'jobs':[
        {'title':'Robotics Intern','absolute_url':'https://jobs.example.invalid/one','location':{'name':'Fixture City'}},
        {'title':'Another Intern','absolute_url':'https://jobs.example.invalid/two'}]})
    # The scanner applies the personal title filter after the adapter read.
    assert [row['title'] for row in result['result']['data']]==['Robotics Intern','Another Intern']
    assert 'domain' not in json.loads((clis/'greenhouse/companies/example/source.json').read_text())
    assert request['url']=='https://boards-api.greenhouse.io/v1/boards/observed-board/jobs'
    assert not (public_runtime/'accounts.json').exists()
    for name,expected in receipt['files'].items():assert hashlib.sha256((clis/name).read_bytes()).hexdigest()==expected


def test_workday_search_reuses_generic_pagination_and_original_location_mapping(company_source,tmp_path,public_runtime):
    config={'companies':[{'name':'Workday Example','ats':'workday','workday':{
        'host':'example.wd5.myworkdayjobs.com','tenant':'example','site':'External','searchText':'intern'}}]}
    clis=tmp_path/'clis';receipt=convert_companies(config,clis,source_root=company_source)
    assert receipt['complete']
    result,request=public_search(SiteAdapters(clis),'workday','workday-example',tmp_path,
        {'total':1,'jobPostings':[{'title':'Fixture Intern','externalPath':'/job/US-AZ-Phoenix/Engineer_REQ1','locationsText':'2 Locations'}]})
    row=result['result']['data'][0]
    assert row['url']=='https://example.wd5.myworkdayjobs.com/en-US/External/job/US-AZ-Phoenix/Engineer_REQ1'
    assert row['location']=='US AZ Phoenix +2 Locations'
    assert request['method']=='POST' and json.loads(request['body'])['searchText']=='intern'


def test_legacy_native_feed_parser_and_page_reader_move_outside_career_home(tmp_path,public_runtime):
    source=tmp_path/'native';(source/'recipes').mkdir(parents=True)
    (source/'feed.yml').write_text('url: https://feed.example.invalid/jobs\nparser: recipes/parse.js\n')
    (source/'recipes/parse.js').write_text('export default data=>data.rows.map(row=>({title:row.label,url:row.link}));\n')
    (source/'recipes/page.js').write_text('(async (hashes,catalog,core)=>({...core,source_note:"Fixture page"}))')
    config={'companies':[{'name':'Native Example','feed_recipe':'feed.yml','page_script':'recipes/page.js','careers_url':'https://jobs.example.invalid'}],
            'settings':{'resume':'resume/current.pdf','mail':{'enabled':True},'recipes':'Enabled','page_scripts':{'unowned':'recipes/page.js'}}}
    clis=tmp_path/'clis';receipt=convert_companies(config,clis,source_root=source)
    company=receipt['companies']['companies'][0]
    assert 'feed_recipe' not in company and 'page_script' not in company
    assert receipt['settings']['resume']=='resume/current.pdf' and receipt['settings']['mail']=={'enabled':True}
    assert receipt['settings']['recipes']=='Enabled' and 'page_scripts' not in receipt['settings']
    assert any(row['code']=='ADAPTER_SETTINGS_MAPPING_REQUIRED' for row in receipt['pending'])
    api=SiteAdapters(clis);knowledge=api.describe(company['adapter'],company=company['adapter_company'])
    assert 'Fixture page' in knowledge['reader']['source']
    result,_=public_search(api,company['adapter'],company['adapter_company'],tmp_path,
        {'rows':[{'label':'Native Fixture','link':'https://jobs.example.invalid/role'}]})
    assert result['result']['data'][0]['title']=='Native Fixture'
    assert (source/'feed.yml').is_file() and (source/'recipes/page.js').is_file()


def test_unautomated_manual_targets_keep_visible_nonblocking_limitations(tmp_path,public_runtime):
    receipt=convert_companies({'companies':[{'name':'Unmapped','ats':'custom','enabled':True,
        'careers_url':'https://unknown.example.invalid','domain':'robotics'}]},tmp_path/'clis')
    assert receipt['complete'] and not receipt['pending']
    assert receipt['limitations'][0]['code']=='ADAPTER_SEARCH_UNSUPPORTED' and not receipt['limitations'][0]['blocking']
    assert receipt['company_mapping'][0]['index']==0 and not receipt['company_mapping'][0]['registration_needs']
    assert receipt['companies']['companies'][0]['domain']=='robotics'
    assert receipt['companies']['companies'][0]['enabled'] is True
    api=SiteAdapters(tmp_path/'clis');knowledge=api.describe('unmapped',company='unmapped')
    assert knowledge['capabilities']['search']['status']=='unsupported'
    assert knowledge['capabilities']['form']['registration']=='on-first-application'
    def run(argv,**kwargs):
        result=subprocess.run(argv,capture_output=True,text=True)
        assert result.returncode==1 and 'ADAPTER_SEARCH_UNSUPPORTED' in result.stderr
        return '{"ok":false,"code":"ADAPTER_SEARCH_UNSUPPORTED"}'
    api.runner=run
    assert api.invoke('unmapped','search',company='unmapped')['result']['code']=='ADAPTER_SEARCH_UNSUPPORTED'


def test_configured_automated_feed_without_parser_remains_blocking(tmp_path):
    receipt=convert_companies({'companies':[{'name':'Configured','ats':'greenhouse','board':'fixture-board'}]},tmp_path/'clis')
    assert not receipt['complete'] and not receipt['limitations']
    assert receipt['pending'][0]['code']=='ADAPTER_FEED_MAPPING_REQUIRED'


def test_two_companies_bind_one_platform_to_explicit_distinct_browser_origins(tmp_path):
    source=tmp_path/'legacy';(source/'tools').mkdir(parents=True)
    (source/'tools/workday_page.py').write_text('STATE="() => ({step: \\"Review\\"})"\nFIELDS="() => []"\n')
    config={'companies':[{'name':'Alpha','ats':'workday','feed_recipe':{'url':'https://api.example.invalid/a','items':'jobs','fields':{'title':'title','url':'url'}}},
                         {'name':'Beta','ats':'workday','feed_recipe':{'url':'https://api.example.invalid/b','items':'jobs','fields':{'title':'title','url':'url'}}}]}
    sites={'Alpha':{'login':'alpha-site','domains':['alpha.wd5.example.invalid']},
           'Beta':{'login':'beta-site','domains':['beta.wd5.example.invalid']}}
    clis=tmp_path/'clis';receipt=convert_companies(config,clis,source_root=source,site_mapping=sites)
    assert receipt['complete'] and len(receipt['resolved_base_bindings'])==2
    for index,name in enumerate(('Alpha','Beta')):
        row=receipt['company_mapping'][index];knowledge=SiteAdapters(clis).describe('workday',company=name.lower())
        domain=sites[name]['domains'][0]
        assert knowledge['login']==sites[name]['login']
        assert knowledge['commands']['form']['site']==name.lower()
        assert row['registration_needs']==[{'account':'jobs','site':sites[name]['login'],'domains':[domain],'required_for':['form','formfill','submit']}]
        proof=receipt['resolved_base_bindings'][index]
        assert proof['source']=='workday_page.py' and proof['source_sha256']==hashlib.sha256((source/'tools/workday_page.py').read_bytes()).hexdigest()
        assert proof['index']==index and proof['command_site']==name.lower()


def test_unbound_inherited_browser_operations_cannot_make_a_complete_company_receipt(tmp_path):
    clis=tmp_path/'clis';root=clis/'example';root.mkdir(parents=True)
    from site_adapters import OPENCLI_VERSION
    (root/'career.json').write_text(json.dumps({'version':1,'opencli':OPENCLI_VERSION,'site':'example','platform':{'version':1,
        'commands':{'form':{'name':'form','help':'Owned browser form'}}},'companies':{},'applications':{}}))
    config={'companies':[{'name':'Example','adapter':'example','feed_recipe':{'url':'https://feed.example.invalid','items':'jobs','fields':{'title':'title','url':'url'}}}]}
    receipt=convert_companies(config,clis)
    assert not receipt['complete'] and receipt['binding_pending']
    assert receipt['company_mapping'][0]['registration_needs']==[]


def test_registration_needs_keep_unbound_operation_distinct_from_known_origin(tmp_path):
    from site_adapters import OPENCLI_VERSION
    root=tmp_path/'clis/example';root.mkdir(parents=True)
    (root/'career.json').write_text(json.dumps({'version':1,'opencli':OPENCLI_VERSION,'site':'example',
        'platform':{'version':1,'commands':{
            'form':{'name':'form','help':'Read','domain':'jobs.example.invalid'},
            'formfill':{'name':'formfill','help':'Fill'}}}}))
    needs=SiteAdapters(root.parent).describe('example')['registration_needs']
    assert needs==[{'account':'jobs','site':'example','domains':['jobs.example.invalid'],'required_for':['form']},
                   {'account':'jobs','site':'example','domains':[],'required_for':['formfill']}]


def test_observed_postings_and_company_tenant_propose_hashed_application_domains(tmp_path):
    source=tmp_path/'legacy';(source/'tools').mkdir(parents=True)
    (source/'data/postings').mkdir(parents=True)
    (source/'tools/workday_page.py').write_text('STATE="() => ({step: \\"Review\\"})"\nFIELDS="() => []"\n')
    (source/'tools/lever_page.py').write_text('STATE="() => ({title: \\"Apply\\"})"\nFIELDS="() => []"\n')
    config={'companies':[
        {'name':'Tenant','ats':'workday','domain':'simulation','workday':{'host':'tenant.wd5.myworkdayjobs.com','tenant':'tenant','site':'External'},
         'feed_recipe':{'url':'https://api.example.invalid/jobs','items':'jobs','fields':{'title':'title','url':'url'}}},
        {'name':'Lever','ats':'lever','board':'observed-board','feed_recipe':{'url':'https://api.example.invalid/lever','items':'jobs','fields':{'title':'title','url':'url'}}}]}
    (source/'companies.json').write_text(json.dumps(config))
    posting={'company':'Lever','url':'https://jobs.lever.co/observed-board/fixture-id'}
    (source/'data/postings/observed.json').write_text(json.dumps(posting))
    (source/'data/postings/not-application.json').write_text(json.dumps({'company':'Lever','url':'https://api.lever.co/v0/postings/observed-board'}))
    caller_mapping={};receipt=convert_companies(config,tmp_path/'clis',source_root=source,site_mapping=caller_mapping)
    assert caller_mapping=={} and receipt['complete']
    assert len(receipt['resolved_base_bindings'])==2
    for name,expected in [('Tenant','tenant.wd5.myworkdayjobs.com'),('Lever','jobs.lever.co')]:
        proposal=receipt['proposed_site_mapping'][name]
        assert proposal['domains']==[expected]
        for evidence in proposal['domain_evidence']:
            assert evidence['domain']==expected
            assert hashlib.sha256((source/evidence['path']).read_bytes()).hexdigest()==evidence['sha256']
            assert receipt['source_files'][evidence['path']]==evidence['sha256']
    assert receipt==convert_companies(config,tmp_path/'again',source_root=source)


def test_careers_url_board_slug_uses_observed_source_detection(company_source,tmp_path,public_runtime):
    receipt=convert_companies({'companies':[{'name':'Observed Ashby','ats':'ashby',
        'careers_url':'https://jobs.ashbyhq.com/observed-board'}]},tmp_path/'clis',source_root=company_source)
    assert receipt['complete'] and not receipt['limitations']
    result,request=public_search(SiteAdapters(tmp_path/'clis'),'ashby','observed-ashby',tmp_path,
        {'jobs':[{'title':'Fixture','jobUrl':'https://jobs.ashbyhq.com/observed-board/one'}]})
    assert request['url']=='https://api.ashbyhq.com/posting-api/job-board/observed-board?includeCompensation=true'
    assert result['result']['data'][0]['title']=='Fixture'


def test_source_literal_host_constrains_observed_company_subdomain_binding(tmp_path):
    source=tmp_path/'legacy';(source/'tools').mkdir(parents=True)
    (source/'tools/meta_page.py').write_text('HOST="careers.example.invalid"\nSTATE="() => ({title: \\"Apply\\"})"\nFIELDS="() => []"\n')
    config={'companies':[{'name':'Recorded','ats':'custom','careers_url':'https://www.careers.example.invalid/roles'}]}
    (source/'companies.json').write_text(json.dumps(config))
    receipt=convert_companies(config,tmp_path/'clis',source_root=source)
    assert receipt['complete'] and len(receipt['limitations'])==1
    assert receipt['resolved_base_bindings'][0]['domains']==['www.careers.example.invalid']
    assert receipt['proposed_site_mapping']['Recorded']['domain_evidence'][0]['field']=='careers_url'


def test_named_settings_feed_ownership_moves_without_resetting_general_choices(tmp_path,public_runtime):
    config={'companies':[{'name':'Owned','enabled':True}],
        'settings':{'resume':'resume/current.pdf','scan':{'page_size':50},
            'feed_recipes':{'Owned':{'url':'https://feed.example.invalid/jobs','items':'jobs','fields':{'title':'title','url':'url'}}}}}
    receipt=convert_companies(config,tmp_path/'clis')
    assert receipt['complete'] and receipt['settings']=={'resume':'resume/current.pdf','scan':{'page_size':50}}
    assert config['settings']['feed_recipes']['Owned']
    result,_=public_search(SiteAdapters(tmp_path/'clis'),'owned','owned',tmp_path,
        {'jobs':[{'title':'Fixture','url':'https://jobs.example.invalid/role'}]})
    assert result['result']['data'][0]['title']=='Fixture'


def test_platform_search_queries_notes_and_capabilities_move_under_opencli(company_source,tmp_path,public_runtime):
    from site_adapter_import import convert
    clis=tmp_path/'clis'
    convert(Path(__file__).parent/'fixtures/search-import-source',clis)
    (company_source/'platforms.yml').write_text('''platforms:
  - name: LinkedIn
    method: bridge-adapter
    saved_searches: [robotics intern, simulation intern]
    anonymous: python-jobspy
    notes: Preserve observed search caution.
  - name: Manual Board
    method: browser
    enabled: false
    notes: Visit the board for discovery.
cadence:
  platforms: every 3 days
''')
    receipt=convert_companies({'companies':[]},clis,source_root=company_source)
    assert not receipt['complete'] and len(receipt['platform_mapping'])==2
    assert receipt['pending']==[{'source':'platforms','index':0,'name':'LinkedIn','adapter':'linkedin',
        'code':'ADAPTER_PLATFORM_PORT_REQUIRED','reason':'The configured anonymous backend needs its own executable adapter port','field':'anonymous'}]
    assert receipt['platform_settings']['cadence']=={'platforms':'every 3 days'}
    api=SiteAdapters(clis);knowledge=api.describe('linkedin')
    assert [row['arguments'] for row in knowledge['searches']]==[['robotics intern'],['simulation intern']]
    assert any('observed search caution' in note['text'] for note in knowledge['notes'])
    assert receipt['platform_mapping'][0]['registration_needs']==[{'account':'jobs','site':'linkedin',
        'domains':['www.linkedin.com'],'required_for':['search']}]
    assert receipt['source_files']['platforms.yml']
    assert receipt['platform_mapping'][1]['limitations'][0]['code']=='ADAPTER_SEARCH_UNSUPPORTED'
    assert not receipt['platform_mapping'][1]['registration_needs']
    assert receipt['platform_mapping'][0]['enabled'] is True and receipt['platform_mapping'][0]['channel']=='bridge-adapter'
    assert receipt['platform_mapping'][1]['enabled'] is False and receipt['platform_mapping'][1]['channel']=='browser'
    assert api.describe('manual-board')['enabled'] is False
    request=api.invoke('linkedin','search',knowledge['searches'][0]['arguments'],execute=lambda request,**kwargs:request)['result']
    assert request['arguments']==['robotics intern'] and request['knowledge']['notes']
