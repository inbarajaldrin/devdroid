"""Real StoredFiles/facade/lifecycle; only runtime/context/CDP process IO injected."""
import environment

from copy import deepcopy
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, locked, read_json
from stored_file_assets import StoredFileAssets
from stored_file_browser import StoredFileBrowser
from stored_files import StoredFiles
from test_form_reader import reader
from test_stored_file_browser import rendered, FIXTURES, owned

APP = 'https://www.linkedin.com/jobs/view/123456/'


class NativeBoundary:
    def __init__(self, reader, root, package):
        self.reader, self.root, self.package = reader, root, package
        self.helper = root / 'multi-tab.mjs'; self.helper.write_text(MULTI_TAB)
        self.sessions = root / 'native-sessions.json'
        self.calls, self.dispatches = [], []
        self.fail = None
        self.before = None
        self.after = None
        self.env = dict(reader.env, CAREER_ASSET_SESSIONS=str(self.sessions))

    def __call__(self, argv):
        self.calls.append(argv)
        if argv[0] == 'node':
            return self.reader.runner(argv)
        if self.before: self.before(argv)
        self.dispatches.append(argv)
        result = subprocess.run(['node', str(self.helper), self.package, *argv[1:]], env=self.env,
                                text=True, capture_output=True, timeout=45)
        if result.returncode:
            raise Refused('FIXTURE_NATIVE', 'The pinned native fixture refused: '+result.stdout+result.stderr)
        verb = argv[6]
        failure = 'open' if verb == 'tab' and argv[7] == 'new' else 'close' if verb == 'tab' else verb
        if failure == self.fail:
            self.fail = None
            raise Refused('FIXTURE_ACK_LOST', 'The native action completed, but its acknowledgement was lost.')
        if self.after: self.after(argv)
        return result.stdout

    def command(self, browser, verb, *args):
        argv = ['/fixture/pinned/opencli','--profile','fixture-context','browser','--session',browser.state['handle'],
                verb,*args,'--tab',browser.state['tab']]
        return json.loads(self(argv))['data']

    def count(self, verb):
        return sum(a[6] == verb for a in self.dispatches)


@pytest.fixture
def native(reader, tmp_path, monkeypatch, browser_dependencies, rendered, request):
    entry = tmp_path / 'sign-in.mjs'; entry.write_text('// Owned fixture context boundary')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    settings = dict(live_browser_writes='Enabled', account='synthetic',
                    timing=dict(settle_stable_seconds=.01, poll_seconds=.01))
    boundary = NativeBoundary(reader, tmp_path, browser_dependencies['opencli'])
    browser = OpenCLIBrowser(settings, root=tmp_path, runner=boundary)
    if getattr(request, 'param', 'application') == 'pending':
        browser.reserve_application(APP, 'synthetic', 'personal-linkedin', 'reserved-application')
    else:
        browser.open(APP, 'synthetic', 'personal-linkedin', 'owned-application')
    path = tmp_path / 'CV.pdf'; path.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
    assets = StoredFileAssets(tmp_path)
    descriptor = rendered['observer_descriptor']
    yield browser, boundary, assets, path, descriptor
    # Fixture cleanup owns all created native targets; never a personal profile.
    sessions = read_json(boundary.sessions, {})
    for handle, tab in sessions.items():
        owner = OpenCLIBrowser(settings, root=tmp_path, runner=boundary)
        owner.state = dict(handle=handle, tab=tab)
        if boundary.command(owner, 'eval', 'location.href').startswith('https://www.linkedin.com/'):
            boundary.command(owner, 'eval', 'localStorage.clear();true')
            break  # about:blank has no origin storage to clear.
    for handle, tab in list(sessions.items()):
        if tab == reader.env['CAREER_FIXTURE_TARGET']: continue
        cleanup = OpenCLIBrowser(settings, root=tmp_path, runner=boundary)
        cleanup.state = dict(handle=handle, tab=tab)
        try: boundary.command(cleanup, 'tab', 'close', tab)
        except Refused: pass
    assert not reader.posts
    requests = read_json(Path(str(boundary.sessions)+'.requests'), [])
    assert requests and all(request['method'] == 'GET' for request in requests)


def ensure(fixture):
    browser, _, assets, path, descriptor = fixture
    return assets.ensure(browser, path, descriptor, expected_sha256=descriptor['sha256'])


def journal(fixture):
    return next(fixture[2].root.glob('.private/stored-file-assets/*/journal.json'))


def active(fixture):
    value = read_json(journal(fixture))
    return value['attempts'][value['active']]


def inspect(fixture, attempt):
    browser, _, assets, _, descriptor = fixture
    return assets.inspect(browser, attempt, descriptor, expected_sha256=descriptor['sha256'])


@pytest.mark.parametrize('change', ['hash','root','purpose','origin','guest','parent'])
def test_invalid_owned_inputs_hold_before_journal_or_external_io(owned, rendered, tmp_path, change):
    browser, boundary = owned
    descriptor = rendered['observer_descriptor']; expected = descriptor['sha256']
    root = browser.root
    if change == 'hash': expected = '0'*64
    elif change == 'root': root = tmp_path / 'unrelated'
    elif change == 'purpose': browser.state['purpose'] = 'account-assets'
    elif change == 'origin': browser.state['origin'] = 'https://foreign.invalid/settings'
    elif change == 'guest': browser.state['guest_probe'] = True
    else: browser.state['tab'] = None
    path = tmp_path / 'CV.pdf'; path.write_bytes(b'synthetic approved file')
    with pytest.raises(Refused):
        StoredFileAssets(root).ensure(browser, path, descriptor, expected_sha256=expected)
    assert not boundary.calls and not list(tmp_path.glob('.private/stored-file-assets/*/journal.json'))


def test_actual_stock_isolated_ensure_reuse_then_owned_application_choose(native):
    browser, boundary, assets, path, descriptor = native
    parent = deepcopy(browser.state)
    saw = []
    def durable_before_dispatch(argv):
        if argv[6:8] == ['tab','new'] or argv[6] == 'upload':
            row = active(native)
            saw.append((argv[6], row['state']))
            assert row['parent'] == {k:parent[k] for k in StoredFileBrowser.KEYS}
            assert row['handle'] == argv[5]
            if argv[6] == 'upload': assert row['before']['scope'] == 'account'
    boundary.before = durable_before_dispatch
    receipt = ensure(native)
    assert saw == [('tab','opening'),('upload','upload-possible')]
    assert active(native)['state'] == 'closed'
    assert browser.state == parent
    assert boundary.command(browser, 'eval', 'location.href') == APP
    assert boundary.command(browser, 'eval', 'window.applicationMarker') == 'same-application'
    assert read_json(boundary.sessions) == {'owned-application':parent['tab']}
    assert not browser._path(active(native)['handle']).exists()
    assert receipt['context']['site'] == 'personal-linkedin' and receipt['saved_in'] == 'account'
    assert inspect(native, active(native)['id'])['observed'] is None  # Historical closed report.
    assert ensure(native) == receipt
    assert boundary.count('upload') == 1
    facade = StoredFileBrowser(browser, descriptor, expected_sha256=descriptor['sha256'])
    store = StoredFiles(assets.root)
    chosen = store.choose(path, facade.context(), facade, receipt_id=receipt['id'])
    assert store.verify_selection(chosen, path, facade.context(), facade)['id'] == receipt['id']
    assert facade.selection_binding(chosen)['asset'] == receipt['card']
    assert boundary.command(browser, 'eval', 'window.fixtureWrites') == ['select:uploaded-radio']
    assert boundary.command(browser, 'eval', 'JSON.parse(localStorage.assetWrites)') == ['upload:CV.pdf']
    assert boundary.command(browser, 'eval', 'window.applicationMarker') == 'same-application'


@pytest.mark.parametrize('failure', ['open','upload','close'])
def test_actual_lost_native_ack_keeps_journal_and_never_retries(native, failure):
    browser, boundary, assets, path, descriptor = native
    boundary.fail = failure
    with pytest.raises(Refused) as error: ensure(native)
    assert error.value.code == 'FIXTURE_ACK_LOST'
    row = active(native); attempt = error.value.attempt_id
    assert attempt == row['id'] and row['state'] == {'open':'opening','upload':'upload-possible','close':'confirmed'}[failure]
    count = len([a for a in boundary.dispatches if a[6] == 'upload' or a[6:8] == ['tab','new']])
    for _ in range(2):
        with pytest.raises(Refused): ensure(native)
    assert count == len([a for a in boundary.dispatches if a[6] == 'upload' or a[6:8] == ['tab','new']])
    before = journal(native).read_bytes()
    if failure in ('open','close'):
        with pytest.raises(Refused): inspect(native, attempt)
    else:
        report = inspect(native, attempt)
        assert report['receipt'] is None and report['hold'] == 'STORED_FILE_ASSETS_UNCERTAIN'
        assert len(report['observed']['cards']) == 1
        assert not assets.store.path.exists()
        # Another application cannot adopt or bypass this context's uncertainty.
        browser.state['handle'] = 'second-application'; browser.state['tab'] = 'another-tab'
        with pytest.raises(Refused) as changed: ensure(native)
        assert changed.value.code == 'STORED_FILE_ASSETS_PARENT_CHANGED'
        browser.state['handle'] = row['parent']['handle']; browser.state['tab'] = row['parent']['tab']
        other = path.with_name('other.pdf'); other.write_bytes(b'different synthetic bytes')
        with pytest.raises(Refused) as changed:
            assets.ensure(browser, other, descriptor, expected_sha256=descriptor['sha256'])
        assert changed.value.code == 'STORED_FILE_ASSETS_PENDING'
        before = journal(native).read_bytes()
        assert inspect(native, attempt)['receipt'] is None
    assert journal(native).read_bytes() == before
    assert boundary.command(browser, 'eval', 'window.applicationMarker') == 'same-application'


def test_context_lock_and_corrupt_private_journal_stop_before_browser_io(native):
    browser, boundary, assets, path, descriptor = native
    ensure(native)
    location = journal(native); before = len(boundary.calls)
    with locked(location.parent):
        with pytest.raises(Refused) as error: ensure(native)
        assert error.value.code == 'BUSY'
    assert len(boundary.calls) == before
    good = location.read_bytes()
    malformed = json.loads(good); malformed['active'] = None
    unfinished = json.loads(good); unfinished['attempts'][unfinished['active']]['state'] = 'evidence-received'
    unfinished['attempts'][unfinished['active']]['evidence'] = None
    for bad in ('not json', '{"version":true}', json.dumps(dict(version=1,scope={},attempts={},active=None)),
                json.dumps(malformed), json.dumps(unfinished)):
        location.write_text(bad)
        with pytest.raises(Refused) as error: ensure(native)
        assert error.value.code == 'STORED_FILE_ASSETS_JOURNAL'
        assert len(boundary.calls) == before
    location.write_bytes(good); location.chmod(0o644)
    with pytest.raises(Refused) as error: ensure(native)
    assert error.value.code == 'STORED_FILE_ASSETS_JOURNAL' and len(boundary.calls) == before
    location.chmod(0o600)
    saved = location.with_name('original.json'); location.rename(saved); location.symlink_to(saved)
    with pytest.raises(Refused): ensure(native)
    assert len(boundary.calls) == before
    location.unlink(); saved.rename(location)


@pytest.mark.parametrize('inspect_drift', [False, True], ids=['stable-material', 'inspect-material-drift'])
def test_actual_existing_core_receipt_recovers_after_journal_write_failure_without_reupload(native, inspect_drift):
    browser, boundary, assets, path, descriptor = native
    protected = None
    def disk_failure_after_evidence(argv):
        nonlocal protected
        candidates = list(assets.root.glob('.private/stored-file-assets/*/journal.json'))
        if protected is None and candidates and active(native)['state'] == 'evidence-received':
            protected = candidates[0].parent
            protected.chmod(0o500)  # Actual filesystem failure, at the injected process boundary.
    boundary.before = disk_failure_after_evidence
    try:
        with pytest.raises(Refused) as error: ensure(native)
        assert error.value.code == 'STORED_FILE_ASSETS_JOURNAL'
    finally:
        boundary.before = None
        if protected: protected.chmod(0o700)
    row = active(native)
    assert row['state'] == 'evidence-received' and row['receipt'] is None
    owned = read_json(assets.store.path)['receipts']
    assert len(owned) == 1
    before = (journal(native).read_bytes(), assets.store.path.read_bytes())
    if inspect_drift:
        original = path.read_bytes()
        observations = 0
        def drift(argv):
            nonlocal observations
            if argv[6] == 'eval':
                observations += 1
                if observations == 10:
                    path.write_bytes(b'changed during inspection read-only browser observations')
        boundary.before = drift
        try:
            report = inspect(native, row['id'])
            assert observations >= 10 and path.read_bytes() != original
            assert report['receipt'] is None and report['hold'] == 'STORED_FILE_ASSETS_MATERIAL_CHANGED'
            assert before == (journal(native).read_bytes(), assets.store.path.read_bytes())
            assert boundary.count('upload') == 1
        finally:
            boundary.before = None
            path.write_bytes(original)
    report = inspect(native, row['id'])
    assert report['receipt']['id'] in owned
    assert before == (journal(native).read_bytes(), assets.store.path.read_bytes())
    receipt = ensure(native)
    assert receipt['id'] == report['receipt']['id'] and active(native)['state'] == 'closed'
    assert boundary.count('upload') == 1
    assert len([a for a in boundary.dispatches if a[6:8] == ['tab','new']]) == 1


def test_actual_local_bytes_changed_during_post_upload_read_hold_before_confirmation(native):
    browser, boundary, assets, path, descriptor = native
    original = path.read_bytes(); observations = 0
    def drift(argv):
        nonlocal observations
        candidates = list(assets.root.glob('.private/stored-file-assets/*/journal.json'))
        if argv[6] == 'eval' and candidates and active(native)['state'] == 'evidence-received':
            observations += 1
            if observations == 3: path.write_bytes(b'changed during post-upload observation')
    boundary.before = drift
    with pytest.raises(Refused) as error: ensure(native)
    boundary.before = None
    assert error.value.code == 'STORED_FILE_ASSETS_MATERIAL_CHANGED'
    assert active(native)['state'] == 'evidence-received' and not active(native)['close_started']
    assert inspect(native, active(native)['id'])['hold'] == 'STORED_FILE_ASSETS_MATERIAL_CHANGED'
    path.write_bytes(original)
    assert ensure(native)['saved_in'] == 'account'
    assert boundary.count('upload') == 1


def test_actual_parent_drift_after_creation_resumes_exact_retained_tab_without_new_creation(native):
    browser, boundary, assets, path, descriptor = native
    parent = deepcopy(browser.state)
    def drift(argv):
        if argv[6:8] == ['tab','new']: browser.state['tab'] = 'changed-parent-tab'
    boundary.after = drift
    with pytest.raises(Refused) as error: ensure(native)
    assert error.value.code == 'SURFACE_PARENT_CHANGED'
    row = active(native)
    retained = read_json(browser._path(row['handle']))
    assert retained['phase'] == 'uncertain' and retained['tab'] != parent['tab']
    browser.state = parent; boundary.after = None
    receipt = ensure(native)
    assert receipt['saved_in'] == 'account' and active(native)['asset']['tab'] == retained['tab']
    assert len([a for a in boundary.dispatches if a[6:8] == ['tab','new']]) == 1
    assert boundary.count('upload') == 1


# Development-only multi-target transport for the pinned stock parser/CDP page.
# newTab creates a REAL target before navigating; maps are fixture session leases.
# Every document is fulfilled locally, every other request is blocked.
MULTI_TAB = r'''
import fs from 'node:fs';import path from 'node:path';import {pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
const [pkg,...argv]=process.argv.slice(2),load=p=>import(pathToFileURL(path.join(pkg,p)).href);
const {Command}=createRequire(path.join(pkg,'package.json'))('commander');
const {registerBrowserCommands}=await load('dist/src/commands/browser.js');
const {BrowserBridge}=await load('dist/src/browser/bridge.js');
const {CDPBridge}=await load('dist/src/browser/cdp.js');const {emitFailure}=await load('dist/src/command-output.js');
const endpoint=process.env.CAREER_FIXTURE_CDP,initial=process.env.CAREER_FIXTURE_TARGET,file=process.env.CAREER_ASSET_SESSIONS;
if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(endpoint))throw Error('Only disposable loopback CDP');
const sessions=fs.existsSync(file)?JSON.parse(fs.readFileSync(file)):{};
const save=()=>fs.writeFileSync(file,JSON.stringify(sessions));
const list=async()=>await(await fetch(endpoint+'/json/list')).json();
const bridges=[];
const html=url=>`<!doctype html><meta charset="utf-8"><title>Local owned assets</title>
<style>body{font:16px sans-serif}dialog{position:static}label{display:inline-block;padding:4px}</style>
${url.includes('application-settings')?'<h1>Resume settings</h1><label for="resume-upload-button">Upload resume</label><input type="file" id="resume-upload-button"><div id="account-cards"></div>':'<h1>Application</h1><dialog open><form id="application"><label>Email<input type="email" name="email"></label><h2>Apply to Local Fixture</h2><div data-sdui-screen="jobs.easyapply.EasyApply"><div id="dialog-cards"></div></div><button type="submit">Submit application</button></form></dialog>'}
<script>
window.applicationMarker='same-application';window.fixtureWrites=[];
const render=()=>{const account=document.querySelector('#account-cards'),dialog=document.querySelector('#dialog-cards');
 const dest=account||dialog;dest.replaceChildren();for(const a of JSON.parse(localStorage.assets||'[]')){
 const c=document.createElement('div');c.className=account?'jobs-resume-card__container':'card';c.dataset.fileId=a.id;
 if(dialog){const r=document.createElement('input');r.type='radio';r.name='saved-resume';r.id='uploaded-radio';
 const l=document.createElement('label');l.htmlFor=r.id;l.style.cssText='width:20px;height:20px';c.append(r,l);}
 const n=document.createElement(account?'h3':'span');n.className='jobs-resume-card__filedata';n.textContent=a.name;
 const d=document.createElement('p');d.textContent='12/5/2026';c.append(n,d);dest.append(c);}};render();
window.addEventListener('storage',render);
document.addEventListener('change',e=>{if(e.target.type==='radio')window.fixtureWrites.push('select:'+e.target.id);});
const input=document.querySelector('#resume-upload-button');if(input)input.addEventListener('change',e=>{
 const f=input.files[0];if(!f)return;const writes=JSON.parse(localStorage.assetWrites||'[]');writes.push('upload:'+f.name);
 localStorage.assetWrites=JSON.stringify(writes);const rows=JSON.parse(localStorage.assets||'[]');
 rows.push({id:'urn:fixture:asset:'+writes.length,name:f.name});localStorage.assets=JSON.stringify(rows);render();});
</script>`;
async function connect(id){const tab=(await list()).find(t=>t.id===id&&t.type==='page');if(!tab)throw Error('Exact owned tab missing');
 const bridge=new CDPBridge();bridges.push(bridge);const page=await bridge.connect({cdpEndpoint:tab.webSocketDebuggerUrl});
 bridge.on('Fetch.requestPaused',p=>{const audit=file+'.requests';const requests=fs.existsSync(audit)?JSON.parse(fs.readFileSync(audit)):[];requests.push({method:p.request.method,url:p.request.url});fs.writeFileSync(audit,JSON.stringify(requests));const document=p.resourceType==='Document',known=p.request.url.startsWith('https://www.linkedin.com/');
 bridge.send(known?'Fetch.fulfillRequest':'Fetch.failRequest',known?{requestId:p.requestId,responseCode:document?200:204,
 responseHeaders:[{name:'Content-Type',value:'text/html'}],body:document?Buffer.from(html(p.request.url)).toString('base64'):''}:
 {requestId:p.requestId,errorReason:'BlockedByClient'}).catch(()=>{});});
 await bridge.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});return page;}
BrowserBridge.prototype.connect=async function(opts){if(opts.contextId!=='fixture-context')throw Error('Wrong fixture context');
 const session=opts.session;let id=sessions[session];
 if(!id){if(session==='owned-application'){id=initial;sessions[session]=id;save();}
 else if(argv.includes('new'))id=initial;else throw Error('Unrecorded fixture lease');}
 const page=await connect(id);page.session=session;
 page.getActivePage=()=>id;page.tabs=async()=>{const tabs=await list();return tabs.filter(t=>t.id===sessions[session]).map(t=>({page:t.id,url:t.url}));};
 page.setActivePage=target=>{if(target!==sessions[session])throw Error('Foreign fixture tab');};
 page.newTab=async url=>{if(sessions[session])throw Error('Never create a second target for a fixture session');
 const created=await page.cdp('Target.createTarget',{url:'about:blank'});sessions[session]=created.targetId;save();
 const child=await connect(created.targetId);await child.goto(url);return created.targetId;};
 page.closeTab=async target=>{if(target!==sessions[session])throw Error('Foreign close');
 const result=await page.cdp('Target.closeTarget',{targetId:target});if(!result.success)throw Error('Close failed');
 delete sessions[session];save();};return page;};
const program=new Command().name('opencli').option('--profile <name>').exitOverride();registerBrowserCommands(program);
try{await program.parseAsync(['node','opencli',...argv]);}catch(error){emitFailure(error);}
finally{for(const bridge of bridges)await bridge.close();}
'''


def test_historical_receipt_cannot_resolve_unacknowledged_new_upload(native):
    browser, boundary, assets, path, descriptor = native
    prior = ensure(native)
    old = boundary.command(browser, 'eval', 'JSON.parse(localStorage.assets)')
    assert old[0]['id'] == prior['card']['id']
    boundary.command(browser, 'eval', 'localStorage.assets="[]";true')
    boundary.fail = 'upload'
    with pytest.raises(Refused): ensure(native)
    pending = active(native)
    assert pending['state'] == 'upload-possible' and pending['evidence'] is None
    assert pending['before']['cards'] == []
    current = boundary.command(browser, 'eval', 'JSON.parse(localStorage.assets)')
    assert len(current) == 1 and current[0]['id'] != old[0]['id']
    # A prior owned asset reappearing does not acknowledge this possible upload.
    boundary.command(browser, 'eval', 'localStorage.assets='+json.dumps(json.dumps(old+current))+';true')
    before = deepcopy(read_json(boundary.sessions))
    registry = assets.store.path.read_bytes()
    for _ in range(2):
        with pytest.raises(Refused) as error: ensure(native)
        assert error.value.code == 'STORED_FILE_ASSETS_UNCERTAIN'
    report = inspect(native, pending['id'])
    assert report['hold'] == 'STORED_FILE_ASSETS_UNCERTAIN' and report['receipt'] is None
    assert len(report['observed']['cards']) == 2
    assert active(native)['state'] == 'upload-possible' and not active(native)['close_started']
    assert boundary.count('upload') == 2 and read_json(boundary.sessions) == before
    assert assets.store.path.read_bytes() == registry
    assert len([a for a in boundary.dispatches if a[6:8] == ['tab','close']]) == 1


@pytest.mark.parametrize('phase', [None, 'preflight', 'opening', 'creation-uncertain',
                                  'navigation-preflight', 'navigation-dispatched', 'navigation-uncertain', 'loaded'])
def test_pending_parent_admission_requires_reserved_phase_before_io(owned, rendered, tmp_path, phase):
    browser, boundary = owned
    browser.state.update(purpose='application-pending', phase=phase)
    path = tmp_path / 'CV.pdf'; path.write_bytes(b'synthetic approved file')
    descriptor = rendered['observer_descriptor']
    with pytest.raises(Refused) as error:
        StoredFileAssets(tmp_path).ensure(browser, path, descriptor, expected_sha256=descriptor['sha256'])
    assert error.value.code == 'STORED_FILE_ASSETS_PARENT'
    assert not boundary.calls and not list(tmp_path.glob('.private/stored-file-assets/*/journal.json'))


@pytest.mark.parametrize('native', ['pending'], indirect=True)
def test_actual_reserved_blank_parent_ensures_asset_before_first_application_load(native):
    browser, boundary, assets, path, descriptor = native
    parent = deepcopy(browser.state)
    assert parent['purpose'] == 'application-pending' and parent['phase'] == 'reserved'
    assert boundary.command(browser, 'eval', 'location.href') == 'about:blank'
    audit = Path(str(boundary.sessions)+'.requests')
    assert not [row for row in read_json(audit, []) if row['url'] == APP]
    receipt = ensure(native)
    row = active(native)
    assert row['state'] == 'closed' and row['parent'] == {k:parent[k] for k in StoredFileBrowser.KEYS}
    assert receipt['saved_in'] == 'account' and receipt['material']['path'] == str(path)
    assert browser.state == parent and boundary.command(browser, 'eval', 'location.href') == 'about:blank'
    assert read_json(boundary.sessions) == {parent['handle']:parent['tab']}
    assert not browser._path(row['handle']).exists() and boundary.count('upload') == 1
    assert not [entry for entry in read_json(audit, []) if entry['url'] == APP]
    assert ensure(native) == receipt and boundary.count('upload') == 1
    try:
        page = browser.load_application()
    except Refused as error:
        # Core radio accounting requires the engine's installed saved-file
        # projection. The service proves ordering without inventing that binding.
        assert error.code == 'FORM_UNREADABLE', error.code
    else:
        assert page['url'] == APP and page['identity_verified']
    assert browser.state['tab'] == parent['tab'] and browser.state['purpose'] == 'application'
    requests = read_json(audit, [])
    assert len([entry for entry in requests if entry['url'] == APP]) == 1
    assert boundary.count('open') == 1 and boundary.count('upload') == 1
    assert all(entry['method'] == 'GET' for entry in requests)


@pytest.mark.parametrize('native', ['pending'], indirect=True)
def test_actual_reserved_parent_lost_upload_ack_holds_without_loading_application(native):
    browser, boundary, assets, path, descriptor = native
    parent = deepcopy(browser.state)
    boundary.fail = 'upload'
    with pytest.raises(Refused) as error: ensure(native)
    assert error.value.code == 'FIXTURE_ACK_LOST'
    row = active(native)
    assert row['state'] == 'upload-possible' and row['evidence'] is None
    with pytest.raises(Refused) as repeated: ensure(native)
    assert repeated.value.code == 'STORED_FILE_ASSETS_UNCERTAIN'
    report = inspect(native, row['id'])
    assert report['receipt'] is None and report['hold'] == 'STORED_FILE_ASSETS_UNCERTAIN'
    assert browser.state == parent and boundary.command(browser, 'eval', 'location.href') == 'about:blank'
    assert browser._path(row['handle']).is_file() and not row['close_started']
    assert boundary.count('upload') == 1 and boundary.count('open') == 0
    assert not [entry for entry in read_json(Path(str(boundary.sessions)+'.requests'), []) if entry['url'] == APP]
    assert not assets.store.path.exists()
