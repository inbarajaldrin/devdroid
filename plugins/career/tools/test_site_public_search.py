"""Anonymous adapters use real OpenCLI/public execution with only JobSpy replaced."""
if __package__:
    from . import environment
else:
    import environment

import ast
import json
import os
from pathlib import Path
import shlex
import shutil
import sys

import pytest

from integrations import run as dependency_run
from runtime import CODE, Refused, write_json
from site_adapter_import import Source
from site_adapters import OPENCLI_VERSION, SiteAdapters
from site_public_search import render_public_search

FIXTURES = Path(__file__).with_name('fixtures') / 'site-public-search'


@pytest.fixture
def source(tmp_path):
    root=tmp_path/'originals'
    root.mkdir()
    shutil.copyfile(FIXTURES/'session.py',root/'session.py')
    return Source(root)


@pytest.fixture
def public_runtime(tmp_path,monkeypatch):
    configured=os.environ.get('CAREER_TEST_OPENCLI')
    if not configured:
        pytest.skip('Set CAREER_TEST_OPENCLI to the pinned disposable test package; these tests never download dependencies.')
    package=Path(configured).resolve()
    assert json.loads((package/'package.json').read_text())['version']==OPENCLI_VERSION
    commander=next((path for path in (package/'node_modules/commander',package.parent.parent/'commander') if (path/'esm.mjs').is_file()),None)
    assert commander is not None
    home=tmp_path/'sign-in-runtime'
    for original,target in ((package,home/'opencli/node_modules/@jackwener/opencli'),(commander,home/'opencli/node_modules/commander')):
        target.parent.mkdir(parents=True,exist_ok=True)
        target.symlink_to(original,target_is_directory=True)
    monkeypatch.setenv('SIGN_IN_HOME',str(home))
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(CODE.parent/'sign-in/scripts/sign-in.mjs'))
    monkeypatch.delenv('CAREER_PUBLIC_SEARCH_PYTHON',raising=False)
    return home


def install_library_interpreter(directory,tmp_path,monkeypatch,*,missing=False):
    """A real isolated Python launcher adds only the fake installed-library path."""
    library=tmp_path/'library'
    library.mkdir()
    (library/'jobspy.py').write_text('raise ImportError("fixture dependency missing")\n' if missing else (FIXTURES/'jobspy.py').read_text())
    support=Path(__file__).resolve().parents[3]/'test-support'
    bootstrap=tmp_path/'library-bootstrap.py'
    bootstrap.write_text('import sys,runpy\n'
        + 'sys.path[:0]='+repr([str(library),str(support)])+'\nimport isolated_home\n'
        + 'assert sys.argv[1]=="-I"\nprogram=sys.argv[2]\nsys.argv=[program]\nrunpy.run_path(program,run_name="__main__")\n')
    python=directory/'.venv/bin/python'
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\nexec '+shlex.quote(sys.executable)+' -I '+shlex.quote(str(bootstrap))+' "$@"\n')
    python.chmod(0o700)
    fixture=tmp_path/'library-response.json'
    calls=tmp_path/'library-calls.jsonl'
    monkeypatch.setenv('JOBSPY_FIXTURE',str(fixture))
    monkeypatch.setenv('JOBSPY_CALLS',str(calls))
    return python,fixture,calls


def stage(source,site,tmp_path):
    rendered=render_public_search(source,site)
    clis=tmp_path/'adapters with spaces'
    directory=clis/site
    directory.mkdir(parents=True)
    for relative,text in rendered['files'].items():
        (directory/relative).write_text(text)
    (directory/'package.json').write_text('{"type":"module"}\n')
    write_json(directory/'career.json',{'version':1,'opencli':OPENCLI_VERSION,'site':site,'platform':{'version':1},
        'companies':{'anonymous':{'version':1,'commands':{'search':rendered['command']}}}})
    return SiteAdapters(clis,runner=dependency_run),directory,rendered


def invoke(api,site,query='robotics "controls" $(literal)',*,location='United States',description=True):
    try:
        return api.invoke(site,'search',[query,'--location',location,'--limit','7','--hours-old','48','--description',str(description).lower()],company='anonymous')
    except Refused as error:
        error.add_note(error.code)
        raise


@pytest.mark.parametrize('site',['linkedin','indeed'])
def test_renderer_preserves_source_ast_and_declares_explicit_dependency(source,site):
    before=ast.dump(source.module('session')['tree'],include_attributes=True)
    rendered=render_public_search(source,site)
    assert before==ast.dump(source.module('session')['tree'],include_attributes=True)
    assert rendered['command']['name']=='anonymous-search'
    assert rendered['command']['browser'] is False and rendered['command']['transport']=='public'
    assert rendered['dependencies']==[{'package':'python-jobspy','import':'jobspy'}]
    assert rendered['source_modules']==['session'] and rendered['proof']
    assert rendered['files']['requirements-public-search.txt']=='python-jobspy\n'
    program=rendered['files']['anonymous-search.py']
    assert 'ORIGINAL_SESSION_MUST_NOT_EXECUTE' not in program
    assert 'import session' not in program and 'uv run' not in program and 'pip install' not in program
    assert '"browser":false' in rendered['files']['anonymous-search.js'].replace(' ', '')


@pytest.mark.parametrize('site',['linkedin','indeed'])
def test_anonymous_search_runs_through_public_runner_without_accounts(source,site,tmp_path,monkeypatch,public_runtime):
    api,directory,_=stage(source,site,tmp_path)
    _,fixture,calls=install_library_interpreter(directory,tmp_path,monkeypatch)
    write_json(fixture,{'rows':[{'site':site,'title':'Fixture engineer','job_url':'https://jobs.example.invalid/one','company':'Example','location':'Remote'}]})
    result=invoke(api,site)
    assert result['result']['data']==[{'title':'Fixture engineer','url':'https://jobs.example.invalid/one','company':'Example','location':'Remote','posted':'','direct':''}]
    assert len(calls.read_text().splitlines())==1
    assert not (public_runtime/'accounts.json').exists()
    assert not (public_runtime/'adapter-tabs').exists()
    assert not (public_runtime/'profiles').exists()
    assert not (directory/'.venv/pyvenv.cfg').exists(), 'The fixture injects a library, not a second Python runtime pin'


def test_original_query_and_result_contract_is_preserved(source,tmp_path,monkeypatch,public_runtime):
    api,directory,_=stage(source,'linkedin',tmp_path)
    _,fixture,calls=install_library_interpreter(directory,tmp_path,monkeypatch)
    rows=[{'site':'linkedin','title':'<b>Robotics</b> &amp; Controls','job_url':'https://www.linkedin.com/jobs/view/fixture-role-1234567?tracking=1',
           'company':'<i>Example Co</i>','location':'Remote&nbsp;US','date_posted':'2026-12-05T12:00:00Z','job_url_direct':'https://jobs.example.invalid/apply?id=7','description':'Fetched but not part of the old normalized columns'},
          {'site':'indeed','title':'Fixture role','job_url':'https://www.indeed.com/rc/clk?jk=aabbccddeeff0011&tracking=1',
           'company':'123e4567-e89b-12d3-a456-426614174000','date_posted':1704067200000},
          {'site':'indeed','title':'Decoy','job_url':'https://www.indeed.com/viewjob?jk=0123456789abcdef'},
          {'site':'indeed','title':'Descending decoy','job_url':'https://www.indeed.com/viewjob?jk=fedcba9876543210'},
          {'site':'linkedin','title':'','job_url':'https://jobs.example.invalid/skip'},
          {'site':'linkedin','title':'No URL'}]
    write_json(fixture,{'rows':rows})
    result=invoke(api,'linkedin',location='')
    assert result['result']['data']==[
        {'title':'Robotics & Controls','url':'https://www.linkedin.com/jobs/view/1234567','company':'Example Co','location':'Remote US','posted':'2026-12-05','direct':'https://jobs.example.invalid/apply?id=7'},
        {'title':'Fixture role','url':'https://www.indeed.com/viewjob?jk=aabbccddeeff0011','company':'Confidential (Indeed)','location':'','posted':'2024-01-01','direct':''}]
    assert json.loads(calls.read_text())=={'site_name':['linkedin'],'search_term':'robotics "controls" $(literal)','location':None,
        'results_wanted':7,'hours_old':48,'country_indeed':'USA','linkedin_fetch_description':True,'description_format':'markdown','verbose':0}


def test_omitted_options_preserve_original_defaults(source,tmp_path,monkeypatch,public_runtime):
    api,directory,_=stage(source,'indeed',tmp_path)
    _,fixture,calls=install_library_interpreter(directory,tmp_path,monkeypatch)
    write_json(fixture,{'rows':[]})
    assert api.invoke('indeed','search',['fixture query'],company='anonymous')['result']['data']==[]
    assert json.loads(calls.read_text())=={'site_name':['indeed'],'search_term':'fixture query','location':'United States',
        'results_wanted':25,'hours_old':168,'country_indeed':'USA','linkedin_fetch_description':False,'description_format':'markdown','verbose':0}


@pytest.mark.parametrize('arguments',[['fixture','--limit','1.5'],['fixture','--description','perhaps']])
def test_invalid_options_are_rejected_before_library_call(source,tmp_path,monkeypatch,public_runtime,arguments):
    api,directory,_=stage(source,'indeed',tmp_path)
    _,fixture,calls=install_library_interpreter(directory,tmp_path,monkeypatch)
    write_json(fixture,{'rows':[]})
    with pytest.raises(Refused):api.invoke('indeed','search',arguments,company='anonymous')
    assert not calls.exists()


def test_explicit_interpreter_override_has_no_local_environment_fallback(source,tmp_path,monkeypatch,public_runtime):
    api,directory,_=stage(source,'indeed',tmp_path)
    python,fixture,_=install_library_interpreter(directory,tmp_path,monkeypatch)
    chosen=tmp_path/'explicit interpreter'
    chosen.write_text(python.read_text());chosen.chmod(0o700);python.unlink()
    monkeypatch.setenv('CAREER_PUBLIC_SEARCH_PYTHON',str(chosen))
    write_json(fixture,{'rows':[]})
    assert invoke(api,'indeed')['result']['data']==[]
    monkeypatch.setenv('CAREER_PUBLIC_SEARCH_PYTHON',str(tmp_path/'missing chosen interpreter'))
    with pytest.raises(Refused) as error:invoke(api,'indeed')
    assert error.value.code=='ADAPTER_PUBLIC_PYTHON_REQUIRED'


def test_missing_local_interpreter_requires_setup_without_installing_anything(source,tmp_path,public_runtime):
    api,directory,_=stage(source,'indeed',tmp_path)
    with pytest.raises(Refused) as error:invoke(api,'indeed')
    assert error.value.code=='ADAPTER_PUBLIC_PYTHON_REQUIRED'
    assert not (directory/'.venv').exists()


def test_missing_library_is_a_typed_dependency_refusal(source,tmp_path,monkeypatch,public_runtime):
    api,directory,_=stage(source,'indeed',tmp_path)
    install_library_interpreter(directory,tmp_path,monkeypatch,missing=True)
    with pytest.raises(Refused) as error:invoke(api,'indeed')
    assert error.value.code=='ADAPTER_PUBLIC_DEPENDENCY_REQUIRED'


@pytest.mark.parametrize('message,expected',[('429 rate limited','ADAPTER_PUBLIC_SEARCH_BLOCKED'),('403 blocked CAPTCHA','ADAPTER_PUBLIC_SEARCH_BLOCKED'),('fixture unavailable','ADAPTER_PUBLIC_SEARCH_FAILED')])
def test_library_failures_never_retry_or_start_a_browser(source,tmp_path,monkeypatch,public_runtime,message,expected):
    api,directory,_=stage(source,'linkedin',tmp_path)
    _,fixture,calls=install_library_interpreter(directory,tmp_path,monkeypatch)
    write_json(fixture,{'error':message})
    with pytest.raises(Refused) as error:invoke(api,'linkedin')
    assert error.value.code==expected
    assert len(calls.read_text().splitlines())==1
    assert not (public_runtime/'accounts.json').exists()


@pytest.mark.parametrize('rows',[{},['not a job record']])
def test_malformed_library_rows_are_not_successful_empty_results(source,tmp_path,monkeypatch,public_runtime,rows):
    api,directory,_=stage(source,'indeed',tmp_path)
    _,fixture,_=install_library_interpreter(directory,tmp_path,monkeypatch)
    write_json(fixture,{'rows':rows})
    with pytest.raises(Refused) as error:invoke(api,'indeed')
    assert error.value.code=='ADAPTER_PUBLIC_SEARCH_OUTPUT'


@pytest.mark.parametrize('change',['kernel','normalizer','constants','imports'])
def test_unknown_source_behavior_stays_pending_without_execution(source,change):
    data=source.module('session')
    if change=='kernel':data['values']['JOBSPY_CODE']=ast.Constant(value='raise RuntimeError("changed source")')
    elif change=='normalizer':next(node for node in data['tree'].body if isinstance(node,ast.FunctionDef) and node.name=='normalize_jobspy').body=[ast.Return(value=ast.List(elts=[],ctx=ast.Load()))]
    elif change=='constants':data['values']['HEX_RUN']=ast.parse('load_hex_from_disk()',mode='eval').body
    else:data['tree'].body.append(ast.Import(names=[ast.alias(name='unknown_module',asname='re')]))
    with pytest.raises(Refused) as error:render_public_search(source,'linkedin')
    assert error.value.code=='ADAPTER_PLATFORM_PORT_REQUIRED'


def test_anonymous_backend_is_not_speculatively_registered_for_other_sites(source):
    with pytest.raises(Refused) as error:render_public_search(source,'handshake')
    assert error.value.code=='ADAPTER_PLATFORM_PORT_REQUIRED'
