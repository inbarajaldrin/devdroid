"""Source policy data only; native dismiss behavior is the core's separate proof."""
import environment
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest
import field_policy

from site_adapter_import import Source
from site_dismiss_bindings import render_dismiss_controls
from test_form_reader import reader
from test_site_companies import company_source, public_runtime

FIXTURES=Path(__file__).parent/'fixtures'


@pytest.fixture(params=['lever','workable'])
def source(request,tmp_path):
    site=request.param;root=tmp_path/'source';root.mkdir()
    symbol='deny_cookies' if site=='lever' else 'decline_cookies'
    module=site+'_page'
    (root/(module+'.py')).write_text((FIXTURES/'site-import-source'/(module+'.py')).read_text()+'\n'+
        (FIXTURES/'site-dismiss-bindings'/(symbol+'.py')).read_text())
    (root/'form_page.py').write_bytes((FIXTURES/'site-import-source/form_page.py').read_bytes())
    return site,Source(root),symbol


def invoke(rendered,page=None,observed=None,native=None,helper=True):
    page=page or dict(url='https://fixture.invalid/apply',fields=[{'name':'Existing'}],blocked=True,
        unknown=[{'reason':'unaccounted'}],safety_fields=[{'name':'Native'}],dismiss_controls=[])
    script='''import fs from 'node:fs';const input=JSON.parse(fs.readFileSync(0,'utf8'));const call='''+rendered['reader_extension']+''';
      let called=0;const before=JSON.stringify(input.page);const helpers=input.helper?{dismiss_observer:args=>{called++;return input.native;}}:{};
      try{const result=call(input.page,input.observed,helpers);process.stdout.write(JSON.stringify({ok:true,result,called,unchanged:before===JSON.stringify(input.page)}));}
      catch(error){process.stdout.write(JSON.stringify({ok:false,code:error.code,called,unchanged:before===JSON.stringify(input.page)}));}
    '''
    result=subprocess.run(['node','--input-type=module','-e',script],input=json.dumps(dict(page=page,observed=observed or {},native=native,helper=helper)),text=True,capture_output=True,check=True)
    return json.loads(result.stdout)


def observed(site):
    text='Deny' if site=='lever' else 'Decline all'
    key='cookie_deny' if site=='lever' else 'cookie_decline'
    snapshot=dict(state={key:{'facts':{'text':text}}})
    native=dict(surface=dict(selector='#cookie',tag='div',role='dialog',text='Optional cookies '+text,visible=True),
        control=dict(selector='#decline',tag='button',type='button',name=text,visible_name=text,accessible_name=text,
            enabled=True,visible=True,contained=True),other_blocking=False,fields=[])
    return snapshot,native


def test_recognized_source_emits_only_observed_native_button_data(source):
    site,original,symbol=source;raw={p:p.read_bytes() for p in original.root.iterdir()}
    rendered=render_dismiss_controls(original,site);snapshot,native=observed(site)
    result=invoke(rendered,observed=snapshot,native=native)
    assert result['ok'] and result['unchanged'] and result['called']==1
    page=result['result'];action,=page['dismiss_controls']
    assert page['blocked'] is True and page['unknown']==[{'reason':'unaccounted'}]
    assert page['fields']==[{'name':'Existing'}] and page['safety_fields']==[{'name':'Native'}]
    assert set(action)=={'version','id','url','surface','control','completion'}
    assert action['surface']==native['surface'] and action['control']['type']=='button'
    assert action['control']['non_submitting'] is True and 'sha256:' in action['control']['evidence']
    assert action['completion']=={'visible':False,'timeout_seconds':5}
    assert rendered['replacements']=={} and rendered['pending'][0]['code']=='ADAPTER_DISMISS_PARTIAL'
    node=next(n for n in original.module(site+'_page')['tree'].body if isinstance(n,ast.FunctionDef) and n.name==symbol)
    assert rendered['proof'][0]['source_sha256']==hashlib.sha256(ast.unparse(node).encode()).hexdigest()
    assert all(path.read_bytes()==value for path,value in raw.items())
    assert 'ORIGINAL_SOURCE_MUST_NOT_EXECUTE' not in rendered['reader_extension']


@pytest.mark.parametrize('damage,code',[('observer','ADAPTER_DISMISS_OBSERVER_REQUIRED'),('tag','ADAPTER_DISMISS_UNSUPPORTED'),
    ('type','ADAPTER_DISMISS_UNSUPPORTED'),('native-text','ADAPTER_DISMISS_TEXT_CHANGED'),
    ('source-text','ADAPTER_DISMISS_TEXT_CHANGED'),('disabled','ADAPTER_DISMISS_TARGET_CHANGED'),
    ('surface','ADAPTER_DISMISS_TARGET_CHANGED')])
def test_missing_observer_or_unproved_native_target_is_a_typed_hold(source,damage,code):
    site,original,_=source;rendered=render_dismiss_controls(original,site);snapshot,native=observed(site)
    if damage=='tag':native['control']['tag']='a'
    if damage=='type':native['control']['type']='submit'
    if damage=='native-text':native['control']['visible_name']='Allow all'
    if damage=='source-text':next(iter(snapshot['state'].values()))['facts']['text']='Allow all'
    if damage=='disabled':native['control']['enabled']=False
    if damage=='surface':native['surface']=None
    result=invoke(rendered,observed=snapshot,native=native,helper=damage!='observer')
    assert not result['ok'] and result['code']==code and result['unchanged']


def test_absent_or_disabled_policy_never_probes_or_remembers_a_surface(source):
    site,original,_=source;rendered=render_dismiss_controls(original,site)
    empty=invoke(rendered,observed={'state':{}},helper=False)
    assert empty['ok'] and not empty['called'] and empty['result']['dismiss_controls']==[]
    manual=deepcopy(rendered);manual['reader_extension']=manual['reader_extension'].replace('"enabled": true','"enabled": false')
    result=invoke(manual,observed=observed(site)[0],helper=False)
    assert result['ok'] and not result['called'] and result['result']['dismiss_controls']==[]


@pytest.mark.parametrize('damage',['function','state','duplicate'])
def test_changed_source_behavior_or_selector_is_not_misclassified(source,damage):
    site,original,symbol=source;file=original.root/(site+'_page.py');tree=ast.parse(file.read_text())
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==symbol)
    if damage=='function':node.body.insert(0,ast.parse('p.other_action()').body[0])
    if damage=='state':
        assignment=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='STATE' for t in n.targets))
        assignment.value=ast.Constant('() => ({cookie_deny:null})')
    if damage=='duplicate':tree.body.append(deepcopy(node))
    file.write_text(ast.unparse(ast.fix_missing_locations(tree)))
    result=render_dismiss_controls(Source(original.root),site)
    assert result['reader_extension'] is None and not result['files'] and result['pending'][0]['code']=='ADAPTER_DISMISS_PORT_REQUIRED'


@pytest.mark.skipif(not hasattr(field_policy,'credential_control'),reason='The native dismiss observer requires the current core credential policy boundary.')
def test_converted_reader_uses_shared_native_observer_without_clicking(source,tmp_path,reader,company_source,public_runtime):
    from dismiss_controls import observer_source
    from reader_source import native_reader_source
    from site_adapter_import import convert
    from site_adapters import SiteAdapters
    from site_company_import import convert_companies
    site,original,symbol=source;clis=tmp_path/'clis'
    tools=company_source/'tools'
    for file in original.root.glob('*.py'):shutil.copyfile(file,tools/file.name)
    receipt=convert(tools,clis)
    company=convert_companies({'companies':[dict(name='Cookie Fixture',ats=site,board='fixture',
        careers_url='https://careers.example.invalid/apply')]},clis,source_root=company_source,
        site_mapping={'Cookie Fixture':{'domains':['careers.example.invalid']}})
    row=company['companies']['companies'][0]
    api=SiteAdapters(clis);knowledge=api.describe(site,company=row['adapter_company'])
    assert 'companies/'+row['adapter_company']+'/' in knowledge['reader']['path']
    assert knowledge['capabilities']['cookie_dismiss']['status']=='partial'
    assert any('Cookie policy data' in note['text'] for note in knowledge['notes'])
    assert not receipt['complete'] and any(symbol in row.get('definitions',[]) for row in receipt['pending'])
    attributes='class="cc-window"' if site=='lever' else 'data-ui="cookie-consent"'
    control='class="cc-deny"' if site=='lever' else 'data-ui="cookie-consent-decline"'
    text='Deny' if site=='lever' else 'Decline all'
    reader('<h1>Application</h1><form><label>Name<input id="name"></label><button>Submit application</button></form>'+
        '<div id="cookie" role="dialog" '+attributes+'><button id="decline" type="button" '+control+
        ' onclick="window.cookieClicks++">'+text+'</button></div><script>window.cookieClicks=0</script>')
    expression=('(async()=>{const core=await ('+native_reader_source()+')();return await ('+knowledge['reader']['source']+
        ')(true,{},core,{dismiss_observer:('+observer_source()+')});})()')
    page=reader.command('eval',expression);action,=page['dismiss_controls']
    assert action['control']['visible_name']==text and action['control']['type']=='button'
    assert any(field['selector']=='#name' for field in page['fields'])
    assert reader.command('eval','window.cookieClicks')==0 and not reader.posts
    reader.command('eval','document.getElementById("cookie").remove();true')
    assert reader.command('eval',expression)['dismiss_controls']==[]
    assert reader.command('eval','window.cookieClicks')==0 and not reader.posts
