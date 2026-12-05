"""Bamboo source data opens only through the actual explicit fill journey."""
import environment
import ast
from copy import deepcopy
import hashlib
import inspect
import json
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from integrations import OpenCLIBrowser
from runtime import Refused,read_json,write_json
from site_adapter_import import Source,convert
from site_adapters import SiteAdapters
from site_bootstrap_bindings import render_bootstrap
from site_company_import import convert_companies
from test_form_reader import reader
from test_site_companies import company_source,public_runtime
from test_workflow import Agents,Text,make_system
from workflow import Workflow

FIXTURES=Path(__file__).parent/'fixtures'


@pytest.fixture
def source(tmp_path):
    root=tmp_path/'source';root.mkdir()
    (root/'bamboohr_page.py').write_text((FIXTURES/'site-import-source/bamboohr_page.py').read_text()+'\n'+
        (FIXTURES/'site-bootstrap-bindings/open_form.py').read_text())
    shutil.copyfile(FIXTURES/'site-import-source/form_page.py',root/'form_page.py')
    return Source(root)


def page():
    control=dict(name='Apply for This Job',visible_name='Apply for This Job',accessible_name='Apply for This Job',
        selector='#opener',tag='button',type='button',enabled=True,in_form=False,href=None)
    return dict(fields=[],controls=[control],submit_control=control,unknown=[{'reason':'native unknown'}],
        blocked=True,safety_controls=[control],safety_fields=[{'name':'Native authentication'}])


def invoke(rendered,data=None,state=None):
    script='''import fs from 'node:fs';const p=JSON.parse(fs.readFileSync(0,'utf8'));const extension='''+rendered['reader_extension']+''';
    const before=JSON.stringify(p.page);try{const result=extension(p.page,{state:p.state});process.stdout.write(JSON.stringify({ok:true,result,unchanged:before===JSON.stringify(p.page)}));}
    catch(error){process.stdout.write(JSON.stringify({ok:false,code:error.code,unchanged:before===JSON.stringify(p.page)}));}'''
    run=subprocess.run(['node','--input-type=module','-e',script],input=json.dumps(dict(page=page() if data is None else data,
        state=dict(on_form=False) if state is None else state)),capture_output=True,text=True,check=True)
    return json.loads(run.stdout)


def test_read_only_bootstrap_uses_native_inventory_and_preserves_safety(source):
    rendered=render_bootstrap(source,'bamboohr');native=page();result=invoke(rendered,native)
    assert result['ok'] and result['unchanged']
    observed=result['result'];assert observed['submit_control'] is None
    assert observed['apply_control']==dict(native['controls'][0],non_submitting=True,evidence=observed['apply_control']['evidence'])
    assert 'open_form sha256:' in observed['apply_control']['evidence']
    for key in ('fields','controls','unknown','blocked','safety_controls','safety_fields'):assert observed[key]==native[key]
    assert rendered['replacements']=={} and rendered['pending'][0]['code']=='ADAPTER_BOOTSTRAP_PARTIAL'
    assert 'ORIGINAL_BOOTSTRAP_MUST_NOT_EXECUTE' not in rendered['reader_extension']


@pytest.mark.parametrize('damage,code',[('absent','TARGET_REQUIRED'),('duplicate','TARGET_REQUIRED'),('disabled','TARGET_CHANGED'),
    ('selector','TARGET_CHANGED'),('label','TEXT_CHANGED'),('submit','UNSUPPORTED'),('link-form','UNSUPPORTED'),
    ('link-no-url','UNSUPPORTED'),('inventory','NATIVE_REQUIRED'),('state','STATE_REQUIRED'),('conflict','CONFLICT')])
def test_unproved_bootstrap_target_holds_without_changing_native_inventory(source,damage,code):
    native=page();state={'on_form':False};control=native['controls'][0]
    if damage=='absent':native['controls']=[]
    if damage=='duplicate':native['controls'].append(dict(control,selector='#other'))
    if damage=='disabled':control['enabled']=False
    if damage=='selector':control['selector']=None
    if damage=='label':control['accessible_name']='Submit application'
    if damage=='submit':control['type']='submit'
    if damage=='link-form':control.update(tag='a',href='https://fixture.invalid/apply',in_form=True)
    if damage=='link-no-url':control.update(tag='a')
    if damage=='inventory':native.pop('controls')
    if damage=='state':state={}
    if damage=='conflict':native['apply_control']=dict(control,selector='#other')
    result=invoke(render_bootstrap(source,'bamboohr'),native,state)
    assert result==dict(ok=False,code='ADAPTER_BOOTSTRAP_'+code,unchanged=True)


@pytest.mark.parametrize('mode',['fields','on-form','closed','other-final'])
def test_existing_form_and_other_final_controls_are_preserved(source,mode):
    native=page();state={'on_form':False}
    if mode=='fields':native['fields']=[dict(name='Native value')]
    if mode=='on-form':state['on_form']=True
    if mode=='closed':state['closed']=True
    if mode=='other-final':native['submit_control']=dict(native['controls'][0],selector='#final',name='Submit application')
    result=invoke(render_bootstrap(source,'bamboohr'),native,state)
    assert result['ok'] and result['unchanged']
    if mode!='other-final':assert result['result']==native
    else:assert result['result']['submit_control']==native['submit_control']


@pytest.mark.parametrize('symbol',['BambooPage','open_form','OPEN_FORM'])
def test_changed_source_never_publishes_bootstrap_or_retires_class(source,symbol):
    file=source.root/'bamboohr_page.py';tree=ast.parse(file.read_text())
    node=next(n for n in tree.body if getattr(n,'name',None)==symbol or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id==symbol for t in n.targets))
    if isinstance(node,ast.Assign):node.value=ast.Constant('()=>null')
    else:node.body.append(ast.Pass())
    file.write_text(ast.unparse(ast.fix_missing_locations(tree)))
    rendered=render_bootstrap(Source(source.root),'bamboohr')
    assert rendered['reader_extension'] is None and not rendered['files'] and rendered['replacements']=={}
    assert rendered['pending'][0]['code']=='ADAPTER_BOOTSTRAP_PORT_REQUIRED'


@pytest.mark.skipif('context' not in inspect.signature(OpenCLIBrowser.submit).parameters,reason='Requires current owned browser/Workflow boundary.')
@pytest.mark.parametrize('kind',['button','link','grant-denied'])
def test_bamboo_explicit_fill_opens_once_and_reads_native_fields(source,tmp_path,monkeypatch,reader,company_source,public_runtime,kind):
    # Original source is AST/data only; the generated reader is all the browser loads.
    before={p.name:p.read_bytes() for p in source.root.iterdir()}
    tools=company_source/'tools'
    for name in before:shutil.copyfile(source.root/name,tools/name)
    home=tmp_path/'adapter-home';monkeypatch.setattr(Path,'home',classmethod(lambda cls:home));clis=home/'.opencli/clis'
    base=convert(tools,clis)
    receipt=convert_companies({'companies':[dict(name='Fixture Bamboo',ats='bamboohr',
        careers_url=reader.base+'/application')]},clis,source_root=company_source,
        site_mapping={'Fixture Bamboo':{'domains':['127.0.0.1']}})
    row=receipt['companies']['companies'][0]
    knowledge=SiteAdapters(clis).describe('bamboohr',company=row['adapter_company'])
    assert 'companies/fixture-bamboo/' in knowledge['reader']['path']
    assert knowledge['capabilities']['application_bootstrap']['read_only'] is True
    assert any('Explicit application bootstrap' in note['text'] for note in knowledge['notes'])
    assert any('BambooPage' in item.get('definitions',[]) for item in base['pending'])
    assert any(port['variant']=='application-bootstrap-data' and port['replacements']=={} for port in base['reader_ports'])
    opener='<a id="opener" href="#application" onclick="openApplication(event)">Apply for This Job</a>' if kind=='link' else '<button id="opener" type="button" onclick="openApplication(event)">Apply for This Job</button>'
    html=(FIXTURES/'site-bootstrap-bindings/posting.html').read_text().replace('__OPENER__',opener)
    reader(html)
    root=tmp_path/'career';root.mkdir();owner=make_system(root)
    settings=read_json(root/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled',account='jobs');write_json(root/'settings.json',settings)
    (root/'companies.yml').write_text(yaml.safe_dump(receipt['companies']))
    rec=owner.record('job-one');rec.update(company='Fixture Bamboo',adapter='bamboohr',adapter_company=row['adapter_company'],login=row['login'],url=reader.url);owner.save(rec)
    def run(argv):
        result=reader.runner(argv)
        if kind=='grant-denied' and argv[0]=='node' and len(argv)>2 and argv[2]=='context' and argv[argv.index('--action')+1]!='read':
            data=json.loads(result);data['data']['granted']=False;return json.dumps(data)
        return result
    browser=OpenCLIBrowser(settings,root=root,runner=run)
    workflow=Workflow(root,browser=browser,agents=Agents(),text=Text())
    browser.posting_id='job-one';browser.open(reader.url,'jobs',row['login'],'owned-bamboo-bootstrap')
    first=browser.read();second=browser.read()
    assert not first['fields'] and first['apply_control']['selector']=='#opener' and second['apply_control']==first['apply_control']
    assert first['submit_control'] is None and reader.command('eval','window.openClicks')==0
    workflow.dispatch('pick','job-one',decision='approved')
    if kind=='grant-denied':
        with pytest.raises(Refused):workflow.dispatch('fill','job-one')
        assert reader.command('eval','[window.openClicks,window.fieldWrites,window.finalClicks]')==[0,0,0]
    else:
        workflow.dispatch('fill','job-one')
        filled=workflow.fill('job-one');assert filled['complete'] and filled['rows'][0]['verified']
        assert reader.command('eval','window.openClicks')==1
        assert reader.command('eval','document.querySelector("#email").value')==workflow.profile()['contact']['email']
        assert browser.read()['apply_control'] is None
        assert reader.command('eval','window.finalClicks')==0
    assert not reader.posts and not (root/'.private/current-requests').exists()
    assert before=={p.name:p.read_bytes() for p in source.root.iterdir()}
