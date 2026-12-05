"""Account surfaces borrow one context and never navigate the application tab."""
import environment
from copy import deepcopy
import json
from urllib.parse import urlsplit

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused,read_json,write_json

URL='https://fixture.example/settings/files'


class Boundary:
    def __init__(self):
        self.calls=[];self.tabs={'application-tab':'https://fixture.example/jobs/1'}
        self.context='owned-context';self.same_tab=False;self.after_proof=None;self.after_new=None

    def __call__(self,argv):
        self.calls.append(argv)
        from testing.signin_display import response
        display = response(argv, 'jobs', 'fixture', self.context)
        if display is not None:return display
        if argv[0]=='node':
            if argv[1].endswith('browser-runtime.mjs'):data=dict(binary='/fixture/opencli',version='2.0.3')
            else:
                parsed=urlsplit(argv[argv.index('--url')+1]);action=argv[argv.index('--action')+1]
                data=dict(account=argv[3],site=argv[5],contextId=self.context,status='browser-context',
                    action=action,origin=parsed.scheme+'://'+parsed.netloc,
                    resource=parsed.scheme+'://'+parsed.netloc+parsed.path,granted=action!='read')
                if self.after_proof:self.after_proof()
        else:
            assert argv[:5]==['/fixture/opencli','--profile','owned-context','browser','--session']
            assert argv[5]=='owned-assets'
            verb=argv[6]
            if verb=='tab' and argv[7]=='new':
                assert '--tab' not in argv and argv[8]==URL
                tab='application-tab' if self.same_tab else 'asset-tab'
                if not self.same_tab:self.tabs[tab]=URL
                data={'page':tab,'url':URL}
                if self.after_new:self.after_new()
            else:
                assert argv[argv.index('--tab')+1]=='asset-tab'
                if 'asset-tab' not in self.tabs:raise Refused('TAB_MISSING','The recorded asset tab is gone.')
                if verb=='eval':
                    assert argv[7]=='location.href';data=self.tabs['asset-tab']
                elif verb=='tab' and argv[7:9]==['close','asset-tab']:
                    self.tabs.pop('asset-tab');data={'closed':'asset-tab'}
                else:raise AssertionError('No form reader or native field action belongs here.')
        return json.dumps({'ok':True,'data':data})


@pytest.fixture
def owned(tmp_path,monkeypatch):
    entry=tmp_path/'sign-in.mjs';entry.write_text('// Fixture boundary')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    settings=dict(account='jobs',live_browser_writes='Enabled')
    write_json(tmp_path/'settings.json',settings)
    process=Boundary();browser=OpenCLIBrowser(settings,root=tmp_path,runner=process)
    browser.state=dict(handle='owned-application',tab='application-tab',account='jobs',site='fixture',
        context='owned-context',origin='https://fixture.example/jobs/1',purpose='application',posting_id='job-one')
    write_json(browser._path(browser.state['handle']),browser.state)
    return browser,process


def test_detached_surface_opens_explicit_new_tab_and_closes_only_that_lease(owned):
    browser,process=owned;before=deepcopy(browser.state)
    surface=browser.open_surface(URL,'owned-assets')
    assert browser.state==before and surface is not browser
    assert surface.state['purpose']=='account-assets' and surface.state['tab']=='asset-tab'
    assert surface.state['parent_lease']=={key:before[key] for key in ('handle','tab','account','site','context')}
    assert process.tabs['application-tab']==before['origin']
    assert not any(argv[0]=='/fixture/opencli' and argv[6] in ('open','eval') for argv in process.calls)
    attached=browser.bind_surface('owned-assets')
    assert attached.state==surface.state and browser.state==before
    attached.close()
    assert process.tabs=={'application-tab':before['origin']}
    assert browser._path('owned-application').is_file() and not browser._path('owned-assets').exists()


def test_surface_is_never_read_as_an_application_or_reopened(owned):
    browser,process=owned;surface=browser.open_surface(URL,'owned-assets');before=len(process.calls)
    for action in (surface.read,lambda:browser.bind('owned-assets'),lambda:browser.open_surface(URL,'owned-assets')):
        with pytest.raises(Refused) as error:action()
        assert error.value.code in ('SURFACE_READER_REQUIRED','SURFACE_LEASE_EXISTS')
    assert len(process.calls)==before


def test_missing_asset_tab_never_creates_a_replacement(owned):
    browser,process=owned;browser.open_surface(URL,'owned-assets');process.tabs.pop('asset-tab')
    before=len([argv for argv in process.calls if argv[0]=='/fixture/opencli'])
    with pytest.raises(Refused) as error:browser.bind_surface('owned-assets')
    assert error.value.code=='TAB_MISSING'
    assert [argv[6] for argv in process.calls if argv[0]=='/fixture/opencli'][before:]==['eval']


@pytest.mark.parametrize('change',['origin','context','account','site','tab','parent'])
def test_changed_asset_lease_or_context_stops_before_native_work(owned,change):
    browser,process=owned;browser.open_surface(URL,'owned-assets')
    state=read_json(browser._path('owned-assets'))
    if change=='parent':state['parent_lease']['tab']='other-tab'
    elif change=='origin':process.tabs['asset-tab']='https://other.example/settings'
    elif change=='context':process.context='changed-context'
    elif change=='tab':state['tab']='application-tab'
    else:state[change]='other'
    write_json(browser._path('owned-assets'),state)
    with pytest.raises(Refused):browser.bind_surface('owned-assets')
    assert process.tabs['application-tab']=='https://fixture.example/jobs/1'


@pytest.mark.parametrize('case',['disabled','context','parent-race','other-origin','same-handle','invalid-handle'])
def test_open_preconditions_refuse_without_native_navigation(owned,case):
    browser,process=owned;url=URL;handle='owned-assets'
    if case=='disabled':write_json(browser.root/'settings.json',dict(account='jobs',live_browser_writes='Disabled'))
    elif case=='context':process.context='changed-context'
    elif case=='parent-race':process.after_proof=lambda:browser.state.update(tab='other-tab')
    elif case=='other-origin':url='https://other.example/settings'
    elif case=='same-handle':handle=browser.state['handle']
    else:handle='../outside'
    with pytest.raises(Refused):browser.open_surface(url,handle)
    assert not any(argv[0]=='/fixture/opencli' for argv in process.calls)


def test_native_new_tab_receipt_cannot_reuse_application_identity(owned):
    browser,process=owned;process.same_tab=True
    with pytest.raises(Refused) as error:browser.open_surface(URL,'owned-assets')
    assert error.value.code=='SURFACE_TAB_REUSED'
    assert read_json(browser._path('owned-assets'))['tab']=='application-tab'
    with pytest.raises(Refused):browser.bind_surface('owned-assets')
    assert process.tabs=={'application-tab':'https://fixture.example/jobs/1'}


def test_published_parent_metadata_does_not_alias_private_runner_capture(owned):
    browser,process=owned;surface=browser.open_surface(URL,'owned-assets')
    surface.state['parent_lease']['tab']='changed-tab'
    browser.state['tab']='changed-tab'
    before=len(process.calls)
    with pytest.raises(Refused) as error:surface._command('eval','location.href')
    assert error.value.code=='SURFACE_PARENT_CHANGED' and len(process.calls)==before


@pytest.mark.parametrize('lost_reply',[False,True])
def test_creation_intent_and_native_receipt_survive_late_io_failure_without_replay(owned,lost_reply):
    browser,process=owned;before=deepcopy(browser.state)
    def after_new():
        pending=read_json(browser._path('owned-assets'))
        assert pending['phase']=='opening' and pending['parent_lease']['tab']=='application-tab'
        if lost_reply:raise Refused('REPLY_LOST','The tab creation reply was lost.')
        browser.state['tab']='changed-tab'
    process.after_new=after_new
    with pytest.raises(Refused):browser.open_surface(URL,'owned-assets')
    saved=read_json(browser._path('owned-assets'))
    assert saved['phase']=='uncertain'
    assert saved.get('tab')==(None if lost_reply else 'asset-tab')
    browser.state=before;process.after_new=None
    with pytest.raises(Refused) as error:browser.open_surface(URL,'owned-assets')
    assert error.value.code=='SURFACE_LEASE_EXISTS'
    creations=[argv for argv in process.calls if len(argv)>8 and argv[6:8]==['tab','new']]
    assert len(creations)==1
    if lost_reply:
        with pytest.raises(Refused):browser.bind_surface('owned-assets')
    else:
        assert browser.bind_surface('owned-assets').state['tab']=='asset-tab'
    assert process.tabs['application-tab']==before['origin']
