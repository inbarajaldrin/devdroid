"""Original search adapters converted and executed through the real sign-in boundary."""
import environment
import json
from pathlib import Path
import subprocess

import pytest

from runtime import CODE, Refused
from site_adapter_import import assert_complete, convert
from test_site_companies import public_runtime


@pytest.fixture
def search_adapters(tmp_path,monkeypatch,browser_dependencies):
    package=tmp_path/'signin/opencli/node_modules/@jackwener/opencli'
    package.parent.mkdir(parents=True);package.symlink_to(browser_dependencies['opencli'],target_is_directory=True)
    monkeypatch.setenv('SIGN_IN_HOME',str(tmp_path/'signin'))
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(CODE.parent/'sign-in/scripts/sign-in.mjs'))
    root=Path(__file__).parent/'fixtures/search-import-source'
    clis=tmp_path/'.opencli/clis'
    receipt=convert(root,clis)
    assert_complete(receipt)
    from site_adapters import SiteAdapters
    for site,domain in [('linkedin','www.linkedin.com'),('indeed','www.indeed.com'),('handshake','asu.joinhandshake.com')]:
        knowledge=SiteAdapters(clis).describe(site)
        assert knowledge['commands']['search']['domain']==domain
        assert any(need['domains']==[domain] and 'search' in need['required_for'] for need in knowledge['registration_needs'])
    return clis,receipt


def run_search(tmp_path,browser_dependencies,clis,**fixture):
    file=tmp_path/'fixture.json';file.write_text(json.dumps(fixture))
    result=subprocess.run(['node',str(Path(__file__).parent/'testing/search_adapters.mjs'),
        browser_dependencies['opencli'],browser_dependencies['chrome'],str(clis),str(file)],capture_output=True,text=True,timeout=60)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)


def test_linkedin_search_uses_protected_get_without_cookie_exposure(search_adapters,tmp_path,browser_dependencies):
    clis,receipt=search_adapters
    source=(clis/'linkedin/search.js').read_text()
    assert 'page.getCookies(' not in source and 'page.request(apiPath' in source
    assert receipt['rewrites']['linkedin/search.js']['operation']=='protected-csrf-get-v1'
    result=run_search(tmp_path,browser_dependencies,clis,site='linkedin',origin='https://www.linkedin.com',
        apiPrefix='/voyager/api/',response={'elements':[{'jobCardUnion':{'jobPostingCard':{
            'jobPostingUrn':'urn:li:jobPosting:12345','jobPostingTitle':'Fixture engineer __REFLECT_TOKEN__',
            'primaryDescription':{'text':'Example Co'},'secondaryDescription':{'text':'Fixture City'}}}}]})
    assert not result.get('error'),result
    assert result['result'][0]['title']=='Fixture engineer [redacted]'
    assert result['result'][0]['easy_apply']
    assert result['tokenSentCorrectly'] and result['cookieHidden']
    assert all(row['origin']=='https://www.linkedin.com' for row in result['requests'])


def test_protected_linkedin_redirect_never_reaches_another_origin(search_adapters,tmp_path,browser_dependencies):
    clis,_=search_adapters
    result=run_search(tmp_path,browser_dependencies,clis,site='linkedin',origin='https://www.linkedin.com',apiPrefix='/voyager/api/',redirect=True)
    assert result['error']['code']=='ADAPTER_REQUEST_FAILED'
    assert not any(row['origin']=='https://outside.example.invalid' for row in result['requests'])


def test_indeed_override_loads_and_reads_real_fixture_dom_through_opencli(search_adapters,tmp_path,browser_dependencies):
    clis,_=search_adapters
    result=run_search(tmp_path,browser_dependencies,clis,site='indeed',origin='https://www.indeed.com',html='''<title>Fixture jobs</title>
      <div class="job_seen_beacon"><h3 class="jobTitle"><a data-jk="abc123"><span title="Fixture engineer">Fixture engineer</span></a></h3>
      <span data-testid="company-name">Example Co</span><span data-testid="text-location">Fixture City</span></div>''')
    assert not result.get('error'),result
    assert result['result'][0]['title']=='Fixture engineer' and result['result'][0]['company']=='Example Co'


@pytest.mark.parametrize('granted',[False,True])
def test_handshake_query_obeys_site_grant_and_uses_preserved_dependency_closure(search_adapters,tmp_path,browser_dependencies,granted):
    clis,_=search_adapters
    result=run_search(tmp_path,browser_dependencies,clis,site='handshake',origin='https://asu.joinhandshake.com',grant=granted,
        apiPrefix='/hs/graphql',response={'data':{'jobSearch':{'totalCount':1,'edges':[{'node':{'job':{'id':'12345','title':'Fixture engineer','employer':{'name':'Example Co'}}}}]}}})
    writes=[row for row in result['requests'] if row['method']=='POST']
    if granted:
        assert not result.get('error'),result
        assert result['result'][0]['title']=='Fixture engineer' and len(writes)==1
    else:
        assert result.get('error') and not writes


def test_edited_private_cookie_code_requires_an_explicit_port(tmp_path,public_runtime):
    source=tmp_path/'source/opencli_adapters/linkedin';source.mkdir(parents=True)
    source.joinpath('search.js').write_text("const cookies = await page.getCookies({url:'https://www.linkedin.com'});")
    with pytest.raises(Refused) as error:convert(tmp_path/'source',tmp_path/'output')
    assert error.value.code=='ADAPTER_REWRITE_REQUIRED'
    assert not (tmp_path/'output').exists()
