"""Owned client, installed user code, worker CSP and the ordinary guarded API."""
import environment
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
import shutil
import threading
import time

import pytest

import serve
from runtime import CODE, write_json
from test_form_reader import reader
from test_workflow import system, api, seed


FIXTURES=CODE/'tools/fixtures/mods'


def install(root, name, source, *, version=2, tabs=None):
    directory=root/'mods/web';directory.mkdir(parents=True,exist_ok=True)
    (directory/(name+'.js')).write_text(source)
    write_json(directory/(name+'.json'),dict(api_version=version,id=name,label=name,module=name+'.js',**({'tabs':tabs} if tabs else {})))
    return directory/(name+'.js')


def wait(reader, expression):
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        result=reader.command('eval',expression)
        if result:return result
        time.sleep(.025)
    raise AssertionError([expression,reader.command('eval',"({text:document.body.innerText.slice(0,3000),status:window.CareerMods?.status()})")])


@contextmanager
def client(reader):
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        reader.command('open',f'http://127.0.0.1:{server.server_port}/web/')
        reader.command('eval',"localStorage.clear();localStorage.setItem('careerapp.token','synthetic-api-token');location.reload();true")
        wait(reader,"!!window.CareerMods && !!document.querySelector('[data-mod-panel]')")
        yield
    finally:
        reader.command('open','about:blank')
        server.shutdown();server.server_close();thread.join()


def personal(system):
    directory=system.root/'mods/web';directory.mkdir(parents=True)
    for name in ['personal.json','personal.js']:shutil.copyfile(FIXTURES/name,directory/name)
    seed(system,'job-two')
    for pid,location in [('job-one','Northport'),('job-two','Southport')]:
        record=system.record(pid);record['location']=location;system.save(record)


def test_installed_code_groups_words_styles_materials_and_base_owned_action(reader,system,api):
    personal(system)
    # These filesystem paths must remain exclusively in the authenticated base.
    directory=system.adir('job-one');directory.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(system.root/'resume.pdf',directory/'resume.pdf')
    link=system.artifact('job-one','resume.pdf')
    record=system.record('job-one');record['materials']={'resume_pdf':link,'private_source':'/private/never-export'}
    record['opaque_request_id']='never-export-authority';system.save(record)
    install(system.root,'z-inspector',"CareerMod.register({api_version:2,hooks:{layout:context=>[{id:'inspect',tab:'today',title:'Worker input',blocks:[{type:'text',text:JSON.stringify(context)}]}]}});")
    with client(reader):
        assert reader.command('eval',"document.querySelector('[data-mod-panel]').textContent.includes('Worker network blocked; isolated: true')")
        assert reader.command('eval',"document.querySelector('[data-mod-panel]').textContent.includes('<script>literal user wording</script>')")
        assert not reader.command('eval',"!!document.querySelector('[data-mod-panel] script')")
        assert reader.command('eval',"getComputedStyle(document.querySelector('[data-mod-panel]')).color")=='rgb(18, 52, 86)'
        inspection=reader.command('eval',"document.querySelector('[data-mod-panel=\"z-inspector--inspect\"]').textContent")
        assert 'synthetic-api-token' not in inspection and '/private/never-export' not in inspection and 'never-export-authority' not in inspection
        assert 'resume.pdf' not in inspection and 'resume_pdf' in inspection
        reader.command('click','[data-mod-panel="personal--focus"] .mat button[aria-expanded]')
        wait(reader,"document.querySelector('[data-mod-panel=\"personal--focus\"] .preview iframe')?.src.startsWith('blob:')")
        assert api('GET','/files/'+link,token='wrong')[0]==401
        assert not system.browser.writes and not system.agents.messages
        assert not (system.root/'.private/current-requests').exists()
        reader.command('eval',"location.hash='#/inbox';true")
        wait(reader,"document.querySelector('input.search')?.placeholder==='Search my opportunities'")
        assert reader.command('eval',"document.querySelector('.list-body').textContent.includes('My region: Northport')")
        assert reader.command('eval',"document.querySelector('.segmented').textContent.includes('My shortlist candidates')")
        reader.command('eval',"location.hash='#/mod/personal--focus';true")
        wait(reader,"document.querySelector('#main').textContent.includes('User-arranged view')")
        assert reader.command('eval',"!!document.querySelector('[data-mod-action=\"posting.preview\"]')")
        reader.command('eval',"location.hash='#/today';true")
        wait(reader,"!!document.querySelector('[data-mod-action=\"posting.approve\"][data-record=job-one]')")
        # A synthetic call cannot turn a presentation descriptor into authority.
        reader.command('eval',"document.querySelector('[data-mod-action=\"posting.approve\"][data-record=job-one]').click();true")
        assert not reader.command('eval',"document.querySelector('#dialog').open")
        reader.command('click','[data-mod-action="posting.approve"][data-record=job-one]')
        wait(reader,"document.querySelector('#dialog').open")
        assert reader.command('eval',"document.querySelector('#dialog').textContent.includes('Approve posting')")
        reader.command('click','#dialog button.primary')
        wait(reader,"fetch('/web/api/postings/job-one',{headers:{Authorization:'Bearer synthetic-api-token'}}).then(r=>r.json()).then(r=>r.status==='approved')")
        assert system.record('job-one')['status']=='approved'
        assert not system.record('job-one')['ruling'].get('submit_digest')
        assert not (system.root/'.private/current-requests').exists() and not system.browser.writes and not system.browser.clicks


@pytest.mark.parametrize('bad,reason',[
    ('throw Error("User module broke");','User module broke'),
    ('CareerMod.register({api_version:99,hooks:{wording:()=>({})}});','Register version 2'),
    ('while(true){}','response deadline'),
])
def test_bad_and_incompatible_modules_are_isolated_and_code_edit_reloads(reader,system,api,bad,reason):
    personal(system)
    broken=install(system.root,'broken',bad)
    install(system.root,'future','throw Error("must not load");',version=99)
    with client(reader):
        wait(reader,"window.CareerMods.status().some(mod=>mod.id==='broken'&&mod.state==='disabled')")
        status=reader.command('eval','window.CareerMods.status()')
        assert any(mod.get('id')=='personal' and mod['state']=='active' for mod in status)
        assert any('future.json' in mod.get('file','') for mod in status)
        assert reason in reader.command('eval',"document.querySelector('.mod-disabled').textContent")
        broken.write_text("CareerMod.register({api_version:2,hooks:{layout:()=>[{id:'recovered',tab:'today',title:'Recovered user module',blocks:[]}]}});")
        reader.command('click','#btn-refresh')
        wait(reader,"document.querySelector('#main').textContent.includes('Recovered user module')")
        assert reader.command('eval',"window.CareerMods.status().find(mod=>mod.id==='broken').state")=='active'
        assert not system.browser.opened and not (system.root/'.private/current-requests').exists()


@pytest.mark.parametrize('hook,expression,reason',[
    ('grouping',"[{id:'missing',label:'Omitted data',posting_ids:[]}]",'Grouping needs'),
    ('layout',"[{id:'forged',tab:'today',title:'Wrong action',blocks:[{type:'action',name:'submit',id:'job-one'}]}]",'Actions name'),
    ('layout',"[{id:'forged',tab:'today',title:'Wrong record',blocks:[{type:'posting',id:'invented'}]}]",'Use a current posting'),
    ('style',"{backgroundImage:'url(https://external.invalid/)'}",'Unsupported or unbounded'),
    ('style',"JSON.parse('{\"__proto__\":12}')",'Unsupported or unbounded'),
    ('wording',"{'submit.confirm':'Do something else'}",'Wording must'),
])
def test_invalid_outputs_disable_whole_mod_without_actions(reader,system,api,hook,expression,reason):
    personal(system)
    source="CareerMod.register({api_version:2,hooks:{"+hook+":()=> ("+expression+")}});"
    install(system.root,'invalid',source)
    with client(reader):
        wait(reader,"window.CareerMods.status().some(mod=>mod.id==='invalid'&&mod.state==='disabled')")
        assert reason in reader.command('eval',"window.CareerMods.status().find(mod=>mod.id==='invalid').reason")
        assert reader.command('eval',"window.CareerMods.status().find(mod=>mod.id==='personal').state")=='active'
        assert not (system.root/'.private/current-requests').exists() and not system.browser.writes and not system.agents.messages
