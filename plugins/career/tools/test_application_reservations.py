"""One reserved native tab survives preparation without loading or replaying a form."""
import environment
from copy import deepcopy
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from test_form_reader import reader
from test_stored_file_assets import NativeBoundary,rendered,APP

URL='https://fixture.example/jobs/one'


class Boundary:
    def __init__(self):
        self.calls=[];self.tabs={};self.context='owned-context';self.after_new=None;self.after_open=None;self.after_proof=None

    def __call__(self,argv):
        self.calls.append(argv)
        from testing.signin_display import response
        display = response(argv, 'jobs', 'fixture', self.context)
        if display is not None:return display
        if argv[0]=='node':
            if argv[1].endswith('browser-runtime.mjs'):data=dict(binary='/fixture/opencli',version='2.0.3')
            else:
                url=urlsplit(argv[argv.index('--url')+1]);action=argv[argv.index('--action')+1]
                data=dict(account=argv[3],site=argv[5],contextId=self.context,status='browser-context',action=action,
                    origin=url.scheme+'://'+url.netloc,resource=url.scheme+'://'+url.netloc+url.path,granted=action!='read')
                if self.after_proof:self.after_proof()
        else:
            assert argv[:6]==['/fixture/opencli','--profile','owned-context','browser','--session','reserved-application']
            verb=argv[6]
            if verb=='tab':
                assert argv[7:9]==['new','about:blank'] and '--tab' not in argv
                data=dict(page='reserved-tab',url='about:blank');self.tabs[data['page']]=data['url']
                if self.after_new:self.after_new()
            else:
                assert argv[argv.index('--tab')+1]=='reserved-tab'
                if 'reserved-tab' not in self.tabs:raise Refused('TAB_MISSING','The reserved tab is gone.')
                if verb=='eval':
                    assert argv[7]=='location.href';data=self.tabs['reserved-tab']
                elif verb=='open':
                    assert argv[7]==URL
                    self.tabs['reserved-tab']=URL;data=dict(page='reserved-tab',url=URL)
                    if self.after_open:self.after_open()
                else:raise AssertionError('No form reader or control mutation belongs in reservation.')
        return json.dumps(dict(ok=True,data=data))

    def native(self,verb):
        return [argv for argv in self.calls if argv[0]=='/fixture/opencli' and argv[6]==verb]


@pytest.fixture
def reserved(tmp_path,monkeypatch):
    entry=tmp_path/'sign-in.mjs';entry.write_text('// Fixture context boundary')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    settings=dict(account='jobs',live_browser_writes='Enabled');write_json(tmp_path/'settings.json',settings)
    process=Boundary();browser=OpenCLIBrowser(settings,root=tmp_path,runner=process)
    return browser,process


def test_reservation_allocates_blank_then_loads_same_tab_once(reserved,monkeypatch):
    browser,process=reserved
    state=browser.reserve_application(URL,'jobs','fixture','reserved-application')
    assert state['purpose']=='application-pending' and state['phase']=='reserved' and state['origin']==URL
    assert process.tabs=={'reserved-tab':'about:blank'} and not process.native('open')
    published=deepcopy(state);published['tab']='other-tab'
    assert browser.state['tab']=='reserved-tab'
    assert all(argv[argv.index('--url')+1]==URL for argv in process.calls if '--url' in argv)
    rebound=OpenCLIBrowser(browser.settings,root=browser.root,runner=process)
    assert rebound.bind_reserved_application('reserved-application')==state
    monkeypatch.setattr(rebound,'wait_settled',lambda:{'url':URL,'identity_verified':True})
    assert rebound.load_application()['url']==URL
    assert rebound.state['purpose']=='application' and rebound.state['tab']==state['tab']
    assert len(process.native('tab'))==len(process.native('open'))==1
    with pytest.raises(Refused):rebound.load_application()
    assert len(process.native('open'))==1


@pytest.mark.parametrize('action',[
    lambda b:b.read(),lambda b:b._raw_read(),lambda b:b.bind('reserved-application'),
    lambda b:b.authorize_write(),lambda b:b.authorize_write(upload=True),
    lambda b:b._command('fill','#name','Person'),lambda b:b._command('upload','#file','CV.pdf'),
    lambda b:b._command('click','#next'),lambda b:b._command('keys','Enter'),
    lambda b:b._command('open',URL),lambda b:b._command('eval','document.body.click()'),
    lambda b:b._command('tab','new',URL,target=False),
    lambda b:b.open(URL,'jobs','fixture','reserved-application'),
    lambda b:b.open(URL,'jobs','fixture','other-application'),
])
def test_pending_owner_cannot_read_or_mutate_an_application(reserved,action):
    browser,process=reserved;browser.reserve_application(URL,'jobs','fixture','reserved-application')
    before=len(process.calls)
    with pytest.raises(Refused):action(browser)
    assert len(process.calls)==before and not process.native('open')


@pytest.mark.parametrize('lost',[False,True,'owner'])
def test_creation_uncertainty_retains_known_tab_and_never_allocates_twice(reserved,lost):
    browser,process=reserved
    def changed():
        assert read_json(browser._path('reserved-application'))['phase']=='opening'
        if lost is True:raise Refused('ACK_LOST','The native allocation reply was lost.')
        if lost=='owner':browser.state={'handle':'other-application'}
        else:process.context='changed-context'
    process.after_new=changed
    with pytest.raises(Refused):browser.reserve_application(URL,'jobs','fixture','reserved-application')
    saved=read_json(browser._path('reserved-application'))
    assert saved['phase']=='creation-uncertain' and saved.get('tab')==(None if lost is True else 'reserved-tab')
    fresh=OpenCLIBrowser(browser.settings,root=browser.root,runner=process)
    with pytest.raises(Refused):fresh.reserve_application(URL,'jobs','fixture','reserved-application')
    with pytest.raises(Refused):fresh.bind_reserved_application('reserved-application')
    assert len(process.native('tab'))==1 and not process.native('open')


@pytest.mark.parametrize('change',['lost','parent','target'])
def test_navigation_uncertainty_has_durable_intent_and_no_second_open(reserved,monkeypatch,change):
    browser,process=reserved;browser.reserve_application(URL,'jobs','fixture','reserved-application')
    def changed():
        assert read_json(browser._path('reserved-application'))['phase']=='navigation-dispatched'
        if change=='lost':raise Refused('ACK_LOST','The navigation reply was lost.')
        browser.state['tab' if change=='parent' else 'origin']='changed'
    process.after_open=changed
    monkeypatch.setattr(browser,'wait_settled',lambda:pytest.fail('An uncertain navigation cannot promote itself.'))
    with pytest.raises(Refused):browser.load_application()
    saved=read_json(browser._path('reserved-application'))
    assert saved['phase']=='navigation-uncertain' and saved['tab']=='reserved-tab' and saved['origin']==URL
    assert ('navigation_result' in saved)==(change!='lost')
    assert process.tabs['reserved-tab']==URL
    with pytest.raises(Refused):browser.load_application()
    with pytest.raises(Refused):browser.bind_reserved_application('reserved-application')
    assert len(process.native('tab'))==len(process.native('open'))==1


def test_missing_blank_tab_and_changed_saved_target_never_open_replacement(reserved):
    browser,process=reserved;browser.reserve_application(URL,'jobs','fixture','reserved-application')
    original=deepcopy(browser.state)
    browser.state['origin']='https://other.example/jobs/one'
    with pytest.raises(Refused):browser.load_application()
    browser.state=original;process.tabs.clear()
    with pytest.raises(Refused):browser.load_application()
    assert not process.native('open') and len(process.native('tab'))==1


@pytest.mark.parametrize('key',['tab','origin','phase'])
def test_readonly_binding_captures_lease_and_target_before_proof_io(reserved,key):
    browser,process=reserved;browser.reserve_application(URL,'jobs','fixture','reserved-application')
    before=len(process.native('eval'))
    process.after_proof=lambda:browser.state.update({key:'changed'})
    with pytest.raises(Refused) as error:browser.bind_reserved_application('reserved-application')
    assert error.value.code=='BROWSER_CONTEXT' and error.value.__cause__.code=='SURFACE_PARENT_CHANGED'
    assert len(process.native('eval'))==before and not process.native('open')


def test_close_drift_retains_both_metadata_files_and_targets_only_captured_tab(reserved):
    browser,process=reserved;browser.reserve_application(URL,'jobs','fixture','reserved-application')
    original=browser._path('reserved-application');other=browser._path('other-application')
    write_json(other,dict(handle='other-application',tab='other-tab',purpose='application'))
    before=other.read_bytes();closes=[]
    def runner(argv):
        if argv[0]!='node' and argv[6:9]==['tab','close','reserved-tab']:
            closes.append(argv)
            assert argv[5]=='reserved-application' and argv[argv.index('--tab')+1]=='reserved-tab'
            process.tabs.pop('reserved-tab');browser.state['handle']='other-application'
            return json.dumps(dict(ok=True,data=dict(closed='reserved-tab')))
        return process(argv)
    browser.runner=runner
    with pytest.raises(Refused) as error:browser.close()
    assert error.value.code=='SURFACE_PARENT_CHANGED'
    assert len(closes)==1 and other.read_bytes()==before and original.exists()


def test_actual_stock_blank_reservation_and_account_surface_precede_first_application_load(reader,rendered,tmp_path,monkeypatch,browser_dependencies):
    entry=tmp_path/'sign-in.mjs';entry.write_text('// Owned native fixture boundary')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    settings=dict(account='synthetic',live_browser_writes='Enabled',timing=dict(settle_stable_seconds=.01,poll_seconds=.01))
    write_json(tmp_path/'settings.json',settings)
    boundary=NativeBoundary(reader,tmp_path,browser_dependencies['opencli'])
    browser=OpenCLIBrowser(settings,root=tmp_path,runner=boundary)
    try:
        state=browser.reserve_application(APP,'synthetic','personal-linkedin','reserved-application')
        assert boundary.command(browser,'eval','location.href')=='about:blank'
        assert not [row for row in read_json(Path(str(boundary.sessions)+'.requests'),[]) if row['url']==APP]
        account=browser.open_surface(rendered['observer_descriptor']['config']['SETTINGS_URL'],'asset-reservation-test')
        assert account.state['parent_lease']=={key:state[key] for key in ('handle','tab','account','site','context')}
        assert boundary.command(browser,'eval','location.href')=='about:blank'
        assert boundary.command(account,'eval','location.href')==account.state['origin']
        account.close()
        assert not [row for row in read_json(Path(str(boundary.sessions)+'.requests'),[]) if row['url']==APP]
        page=browser.load_application()
        assert page['url']==APP and page['identity_verified'] and browser.state['tab']==state['tab']
        assert any(field['type']=='email' for field in page['fields'])
        requests=read_json(Path(str(boundary.sessions)+'.requests'),[])
        assert len([row for row in requests if row['url']==APP])==1
        assert all(row['method']=='GET' for row in requests) and boundary.count('upload')==0
        with pytest.raises(Refused):browser.load_application()
        assert boundary.count('open')==1
    finally:
        for handle,tab in read_json(boundary.sessions,{}).items():
            cleanup=OpenCLIBrowser(settings,root=tmp_path,runner=boundary);cleanup.state=dict(handle=handle,tab=tab)
            boundary.command(cleanup,'tab','close',tab)
    assert not reader.posts
