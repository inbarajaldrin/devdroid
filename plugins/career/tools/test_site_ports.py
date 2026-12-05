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
from test_site_companies import public_runtime
from test_site_answer_bindings import snapshot
from test_site_public_search import install_library_interpreter

FIXTURES=Path(__file__).parent/'fixtures'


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
    assert not api.describe('application-routing')['registration_needs']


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
