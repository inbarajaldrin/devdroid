"""Owned saved-file facade: inject process IO only, then prove actual Chrome.

Renderer descriptor value is {version,site,domain,origin,config,observer,sha256}.
The engine passes its separately validated canonical descriptor hash as
expected_sha256. Its installed JSON file's raw byte hash is a different receipt.
No adapter process may create a tab or supply browser ownership to this facade.
"""
import environment

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import select
import subprocess
from urllib.parse import urlsplit

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused
from site_adapter_import import Source
from site_stored_files import render_stored_files
from stored_file_browser import StoredFileBrowser
from stored_files import StoredFiles
from test_form_reader import reader

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures/stored-files'
URL = 'https://www.linkedin.com/jobs/application-settings/'


@pytest.fixture
def rendered():
    return render_stored_files(Source(FIXTURES), 'linkedin')


def locator(selector):
    return dict(roots=[], selector=selector)


class ProcessBoundary:
    """The external runtime/context/stock command envelopes, with no core patches."""
    def __init__(self):
        self.url, self.context_id = URL, 'fixture-context'
        self.surface = dict(kind='dialog', locator=locator('#application'), form=None)
        self.card = dict(id='urn:fixture:asset:one', name='CV.pdf', when='12/5/2026', selected=False,
            ref=dict(selector='#file-radio', tag='input'),
            control=dict(locator=locator('#file-radio'), tag='input', type='radio'), container=locator('#card'))
        self.calls, self.writes = [], []
        self.after_runtime = None
        self.granted, self.target_ok = True, True
        self.truncated = False
        self.scope, self.upload = 'dialog', None
        self.fields = []
        self.after_proof = None
        self.account, self.site = 'synthetic', 'personal-linkedin'

    def __call__(self, argv):
        self.calls.append(argv)
        from testing.signin_display import response
        display = response(argv, self.account, self.site, self.context_id)
        if display is not None:return display
        if argv[0] == 'node':
            if argv[1].endswith('browser-runtime.mjs'):
                if self.after_runtime: self.after_runtime()
                data = dict(binary='/fixture/opencli', version='2.0.3')
            else:
                assert argv[2] == 'context'
                self.account, self.site = argv[3], argv[5]
                url = urlsplit(argv[argv.index('--url') + 1]); action = argv[argv.index('--action') + 1]
                data = dict(account=argv[3], site=argv[5], status='browser-context', contextId=self.context_id,
                    action=action, origin=url.scheme+'://'+url.netloc,
                    resource=url.scheme+'://'+url.netloc+(url.path or '/'), granted=self.granted)
                if self.after_proof: self.after_proof(action)
        else:
            assert argv[:6] == ['/fixture/opencli', '--profile', 'fixture-context', 'browser', '--session', 'owned-files']
            assert argv[argv.index('--tab') + 1] == 'owned-tab'
            verb = argv[6]
            if verb == 'eval':
                source = argv[7]
                if source.startswith('((dom,p)=>'):
                    data = dict(selector='input#file-radio[type="radio"]') if self.target_ok else None
                else:
                    data = dict(scope=self.scope, url=self.url, surface=deepcopy(self.surface),
                                cards=[deepcopy(self.card)], truncated=self.truncated, upload=deepcopy(self.upload))
                    if 'fields:inventory.fields' in source:
                        data = dict(saved=data, fields=deepcopy(self.fields))
            else:
                self.writes.append(argv)
                raise AssertionError('This refusal test must stop before native mutation')
        return json.dumps(dict(ok=True, data=data))


@pytest.fixture
def owned(tmp_path, monkeypatch):
    entry = tmp_path / 'fixture-sign-in.mjs'; entry.write_text('// External fixture proof entrance')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    boundary = ProcessBoundary()
    browser = OpenCLIBrowser(dict(live_browser_writes='Enabled', account='synthetic'), root=tmp_path, runner=boundary)
    browser.state = dict(handle='owned-files', tab='owned-tab', account='synthetic', site='linkedin',
                         context='fixture-context', origin=URL)
    return browser, boundary


def facade(browser, rendered, **kwargs):
    descriptor = rendered['observer_descriptor']
    return StoredFileBrowser(browser, descriptor, expected_sha256=descriptor['sha256'], **kwargs)


def test_renderer_descriptor_uses_one_shared_observer_source(rendered):
    descriptor = rendered['observer_descriptor']
    serialized = rendered['files']['stored-file-observer.json']
    assert json.loads(serialized) == descriptor
    assert serialized == json.dumps(descriptor, sort_keys=True, separators=(',', ':')) + '\n'
    assert descriptor['observer']['source'] in rendered['files']['stored-file-runtime.mjs']
    assert descriptor['observer']['sha256'] == hashlib.sha256(descriptor['observer']['source'].encode()).hexdigest()
    body = {key: value for key, value in descriptor.items() if key != 'sha256'}
    assert descriptor['sha256'] == hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert set(rendered['replacements']['linkedin_page.py']) == {'load_registry', 'save_registry', '_sha', 'select_card'}


@pytest.mark.parametrize('change', ['source', 'source-and-hash', 'config', 'origin', 'site', 'expected'])
def test_metadata_or_digest_tampering_refuses_before_browser_io(owned, rendered, change):
    browser, boundary = owned
    descriptor = deepcopy(rendered['observer_descriptor']); expected = descriptor['sha256']
    if change.startswith('source'):
        descriptor['observer']['source'] = '()=>({})'
        if change == 'source-and-hash': descriptor['observer']['sha256'] = hashlib.sha256(b'()=>({})').hexdigest()
    elif change == 'config': descriptor['config']['SETTINGS_INPUT'] = '#password'
    elif change == 'origin': descriptor['origin'] = 'https://other.invalid'
    elif change == 'site': descriptor['site'] = 'other'
    else: expected = '0' * 64
    with pytest.raises(Refused) as error:
        StoredFileBrowser(browser, descriptor, expected_sha256=expected)
    assert error.value.code == 'STORED_FILE_DESCRIPTOR' and not boundary.calls


def test_fresh_proof_uses_actual_owned_url_and_keeps_handle_tab(owned, rendered):
    browser, boundary = owned
    boundary.url = 'https://www.linkedin.com/jobs/view/123456/'
    actor = facade(browser, rendered)
    assert actor.context() == dict(site='linkedin', account='synthetic', proof='fixture-context')
    proofs = [argv for argv in boundary.calls if argv[0] == 'node' and argv[2:3] == ['context']]
    assert proofs and all(argv[argv.index('--url')+1] == boundary.url for argv in proofs)
    assert browser.state['origin'] == URL
    assert not boundary.writes


def test_registered_alias_is_proved_independently_of_adapter_namespace(owned, rendered):
    browser, boundary = owned
    browser.state['site'] = 'personal-linkedin'
    actor = facade(browser, rendered)
    assert actor.descriptor['site'] == 'linkedin'
    assert actor.context() == dict(site='personal-linkedin', account='synthetic', proof='fixture-context')
    proofs = [argv for argv in boundary.calls if '--action' in argv]
    assert proofs and all(argv[argv.index('--site')+1] == 'personal-linkedin' for argv in proofs)
    browser.state['site'] = 'different-linkedin'
    with pytest.raises(Refused) as error: actor.observe()
    assert error.value.code == 'STORED_FILE_CONTEXT_CHANGED' and not boundary.writes


def test_descriptor_cannot_be_replaced_after_validation(owned, rendered):
    browser, boundary = owned
    actor = facade(browser, rendered)
    count = len(boundary.calls)
    actor.descriptor['observer']['source'] = '()=>({})'
    actor.descriptor['observer']['sha256'] = hashlib.sha256(b'()=>({})').hexdigest()
    body = {key: value for key, value in actor.descriptor.items() if key != 'sha256'}
    actor.descriptor['sha256'] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    with pytest.raises(Refused) as error: actor.observe()
    assert error.value.code == 'STORED_FILE_DESCRIPTOR' and len(boundary.calls) == count


@pytest.mark.parametrize('key', ['handle', 'tab', 'account', 'site', 'context'])
def test_parent_context_races_deny_before_any_native_write(owned, rendered, key):
    browser, boundary = owned
    actor = facade(browser, rendered)
    boundary.after_runtime = lambda: browser.state.update({key: 'changed'})
    with pytest.raises(Refused) as error: actor.select(deepcopy(boundary.card))
    assert error.value.code in ('STORED_FILE_CONTEXT_CHANGED', 'IDENTITY_OR_PAGE') and not boundary.writes


@pytest.mark.parametrize('change,code', [('url', 'CONTEXT_CHANGED'), ('origin', 'ORIGIN'), ('surface', 'CONTEXT_CHANGED'),
                                      ('proof', 'CONTEXT_CHANGED'), ('ref', 'CARD_CHANGED'), ('target', 'CARD_CHANGED')])
def test_stale_page_surface_proof_and_refs_deny_native_work(owned, rendered, change, code):
    browser, boundary = owned
    actor = facade(browser, rendered)
    card = deepcopy(boundary.card)
    if change == 'url': boundary.url = 'https://www.linkedin.com/jobs/view/another/'
    elif change == 'origin': boundary.url = 'https://other.invalid/jobs/'
    elif change == 'surface': boundary.surface['locator'] = locator('#other-dialog')
    elif change == 'proof': boundary.context_id = 'different-proof'
    elif change == 'ref': card['ref']['selector'] = '#other-input'
    else: boundary.target_ok = False
    with pytest.raises(Refused) as error: actor.select(card)
    assert error.value.code == 'STORED_FILE_' + code and not boundary.writes


def test_grant_revocation_and_unobservable_final_review_hold(owned, rendered):
    browser, boundary = owned
    actor = facade(browser, rendered); boundary.granted = False
    with pytest.raises(Refused) as error: actor.select(deepcopy(boundary.card))
    assert error.value.code == 'BROWSER_CONTEXT' and not boundary.writes
    boundary.granted = True; boundary.card['control'] = None
    with pytest.raises(Refused) as error: actor.observe()
    assert error.value.code == 'STORED_FILE_SURFACE_UNOBSERVABLE'


def test_account_upload_needs_fresh_upload_grant_and_never_dialog_fallback(owned, rendered, tmp_path):
    browser, boundary = owned
    dialog = facade(browser, rendered)
    path = tmp_path / 'CV.pdf'; path.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
    with pytest.raises(Refused) as error: dialog.upload(path)
    assert error.value.code == 'STORED_FILE_UPLOAD_UNSUPPORTED'
    boundary.scope = 'account'; boundary.surface['kind'] = 'account'
    boundary.upload = dict(selector='#resume-upload-button', tag='input', type='file', locator=locator('#resume-upload-button'))
    account = facade(browser, rendered, scope='account')
    boundary.granted = False
    with pytest.raises(Refused) as error: account.upload(path)
    assert error.value.code == 'BROWSER_CONTEXT' and not boundary.writes
    actions = [argv[argv.index('--action')+1] for argv in boundary.calls if '--action' in argv]
    assert 'upload' in actions


@pytest.mark.parametrize('fields', [None, [None], [{}], [dict(type='text', autocomplete='', name='Name', context='', options=[], value='not allowed')]])
def test_missing_or_value_bearing_control_inventory_holds_before_native_work(owned, rendered, fields):
    browser, boundary = owned
    actor = facade(browser, rendered)
    boundary.fields = fields
    with pytest.raises(Refused) as error: actor.select(deepcopy(boundary.card))
    assert error.value.code == 'STORED_FILE_OBSERVATION' and not boundary.writes


@pytest.mark.parametrize('action', ['select', 'upload'])
def test_auth_arriving_during_authorization_holds_on_fresh_snapshot(owned, rendered, tmp_path, action):
    browser, boundary = owned
    if action == 'upload':
        boundary.scope = 'account'; boundary.surface['kind'] = 'account'
        boundary.upload = dict(selector='#resume-upload-button', tag='input', type='file', locator=locator('#resume-upload-button'))
    actor = facade(browser, rendered, scope=boundary.scope)
    def auth_after_grant(proven):
        if proven == ('fill' if action == 'select' else 'upload'):
            boundary.fields = [dict(type='password', autocomplete='current-password', name='Password', context='', options=[])]
    boundary.after_proof = auth_after_grant
    with pytest.raises(Refused) as error:
        if action == 'select': actor.select(deepcopy(boundary.card))
        else:
            path = tmp_path / 'CV.pdf'; path.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
            actor.upload(path)
    assert error.value.code == 'STORED_FILE_HUMAN_SIGN_IN' and not boundary.writes


def test_selection_binding_needs_consistent_core_selection_evidence(owned, rendered):
    browser, boundary = owned
    boundary.card['selected'] = True
    actor = facade(browser, rendered)
    context = actor.context()
    card = {key: boundary.card[key] for key in ('id', 'name', 'when')}
    receipt = dict(id='a'*32, version=1, verified_upload=True, context=context, card=card,
                   selection=dict(context=context, card=card, scope='dialog'))
    binding = actor.selection_binding(receipt)
    assert binding['surface']['form'] is None and binding['control'] == boundary.card['control']['locator']
    receipt['selection']['context'] = {**context, 'proof': 'page-supplied'}
    with pytest.raises(Refused) as error: actor.selection_binding(receipt)
    assert error.value.code == 'STORED_FILE_SELECTION_MISMATCH' and not boundary.writes


@pytest.fixture
def intercepted(reader, tmp_path, browser_dependencies):
    # CDP fulfills the fixture at the declared HTTPS origin. DNS/proxy restrictions
    # from reader block all outside traffic; this interceptor fails every other URL.
    html = (FIXTURES / 'cards.html').read_text()
    start = html.index('<dialog open>'); end = html.index('</dialog>', start) + len('</dialog>')
    html = html[:start] + '<template id="saved-dialog">' + html[start:end] + '</template>' + html[end:]
    html = html.replace('<script>', '''<script>
      document.querySelector('#resume-upload-button').addEventListener('change',()=>{
        const template=document.querySelector('#saved-dialog');template.replaceWith(template.content.cloneNode(true));
      },{once:true});
    ''', 1)
    page = tmp_path / 'fixture.html'; page.write_text(html)
    helper = tmp_path / 'intercept.mjs'
    helper.write_text(_INTERCEPT)
    process = subprocess.Popen(['node', str(helper), browser_dependencies['opencli'],
        reader.env['CAREER_FIXTURE_CDP'], reader.env['CAREER_FIXTURE_TARGET'], str(page)],
        env=reader.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    try:
        assert select.select([process.stdout], [], [], 15)[0], 'Fixture interceptor did not start'
        assert json.loads(process.stdout.readline()) == {'ready': True}
        yield html
    finally:
        process.stdin.close()
        try: process.wait(timeout=8)
        except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=3)
        assert process.returncode == 0, process.stderr.read()
        process.stdout.close(); process.stderr.close()


@pytest.mark.parametrize('registered_site', ['linkedin', 'personal-linkedin'])
def test_actual_owned_chrome_facade_upload_select_binding_and_stale_target_hold(reader, intercepted, tmp_path, monkeypatch, rendered, registered_site):
    entry = tmp_path / 'sign-in.mjs'; entry.write_text('// Isolated runtime/context boundary')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    calls = []; mutate_target = None
    def runner(argv):
        calls.append(argv)
        if argv[0] != 'node' and argv[6] == 'click' and mutate_target:
            selector = '#uploaded-label' if mutate_target == 'label' else '#uploaded-radio'
            reader.command('eval', '''(selector=>{const l=document.querySelector(selector),b=document.createElement('button');
              b.id=l.id;b.type='button';l.replaceWith(b);return true;})(''' + json.dumps(selector) + ')')
        return reader.runner(argv)
    browser = OpenCLIBrowser(dict(live_browser_writes='Enabled', account='synthetic',
        timing=dict(settle_stable_seconds=0.01, poll_seconds=0.01)), root=tmp_path, runner=runner)
    browser.open(URL, 'synthetic', registered_site, 'owned-files')
    original = {key: browser.state[key] for key in StoredFileBrowser.KEYS}
    account = facade(browser, rendered, scope='account')
    context = account.context(); store = StoredFiles(tmp_path / 'career')
    assert context['site'] == registered_site and account.descriptor['site'] == 'linkedin'
    path = tmp_path / 'CV.pdf'; path.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
    uploaded = store.ensure(path, context, account)
    assert uploaded['material']['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert store.ensure(path, context, account) == uploaded
    dialog = facade(browser, rendered)
    observed = dialog.observe()
    assert set(observed['surface']) == {'kind', 'locator', 'form'} and observed['surface']['form'] is None
    assert observed['cards'][1]['ref']['tag'] == 'label'
    # The native selector retains label type, surface, container and immutable
    # asset at actual kernel resolution, even when DOM changes after target read.
    mutate_target = 'label'
    with pytest.raises(Refused): store.choose(path, context, dialog)
    assert reader.command('eval', "document.querySelector('#uploaded-radio').checked") is False
    mutate_target = None
    reader.command('eval', '''(()=>{const b=document.querySelector('#uploaded-label'),l=document.createElement('label');
      l.id=b.id;l.htmlFor='uploaded-radio';b.replaceWith(l);return true;})()''')
    mutate_target = 'radio'
    with pytest.raises(Refused): store.choose(path, context, dialog)
    assert reader.command('eval', "document.querySelector('#uploaded-radio').tagName") == 'BUTTON'
    mutate_target = None
    reader.command('eval', '''(()=>{const b=document.querySelector('#uploaded-radio'),r=document.createElement('input');
      r.id=b.id;r.type='radio';r.name='saved-resume';r.className='hidden-radio';b.replaceWith(r);return true;})()''')
    selected = store.choose(path, context, dialog)
    assert store.verify_selection(selected, path, context, dialog)['id'] == uploaded['id']
    binding = dialog.selection_binding(selected)
    assert set(binding) == {'scope', 'url', 'surface', 'asset', 'ref', 'control', 'container'}
    assert binding['asset'] == uploaded['card'] and binding['scope'] == 'dialog'
    assert binding['control'] == observed['cards'][1]['control']['locator']
    writes = reader.command('eval', 'window.fixtureWrites')
    assert writes == ['upload:CV.pdf', 'select:uploaded-radio']
    reader.command('eval', '''(()=>{const f=document.createElement('form');f.id='other-application';document.body.append(f);
      document.querySelector('#uploaded-radio').setAttribute('form',f.id);return true;})()''')
    with pytest.raises(Refused) as error: dialog.observe()
    assert error.value.code == 'STORED_FILE_SURFACE_UNOBSERVABLE'
    reader.command('eval', "document.querySelector('#uploaded-radio').removeAttribute('form');true")
    assert dialog.selection_binding(selected)['asset'] == uploaded['card']
    for argv in calls:
        if argv[0] != 'node':
            assert argv[1:6] == ['--profile', original['context'], 'browser', '--session', original['handle']]
            if '--tab' in argv: assert argv[argv.index('--tab')+1] == original['tab']
    browser.state['site'] = 'different-registered-site'
    with pytest.raises(Refused) as error: dialog.observe()
    assert error.value.code == 'STORED_FILE_CONTEXT_CHANGED'
    other = facade(browser, rendered)
    with pytest.raises(Refused) as error: store.choose(path, other.context(), other)
    assert error.value.code == 'STORED_FILE_REUPLOAD_REQUIRED'
    assert reader.command('eval', 'window.fixtureWrites') == writes
    browser.state['site'] = registered_site
    reader.command('eval', "document.querySelector('dialog').id='different-dialog';true")
    with pytest.raises(Refused) as error: dialog.observe()
    assert error.value.code == 'STORED_FILE_CONTEXT_CHANGED'
    assert not reader.posts


@pytest.mark.parametrize('drift', ['explicit-null', 'ancestor-null', 'explicit-owned', 'nested-owned', 'upload-owner'])
def test_native_form_owner_drift_after_target_denies_before_write(reader, intercepted, tmp_path, monkeypatch, rendered, drift):
    entry = tmp_path / 'sign-in.mjs'; entry.write_text('// Isolated context fixture')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    active = False
    def runner(argv):
        expected = 'upload' if drift == 'upload-owner' else 'click'
        if argv[0] != 'node' and argv[6] == expected and active:
            reader.command('eval', '''(mode=>{const f=document.createElement('form');f.id='other-application';
              const input=document.querySelector(mode==='upload-owner'?'#resume-upload-button':'#uploaded-radio');
              if(mode.startsWith('explicit')||mode==='upload-owner'){document.body.append(f);input.setAttribute('form',f.id);}
              else {const card=input.closest('[data-file-id]');card.before(f);f.append(card);}
              return true;})(''' + json.dumps(drift) + ')')
        return reader.runner(argv)
    browser = OpenCLIBrowser(dict(live_browser_writes='Enabled', account='synthetic',
        timing=dict(settle_stable_seconds=0.01, poll_seconds=0.01)), root=tmp_path, runner=runner)
    browser.open(URL, 'synthetic', 'linkedin', 'owned-files')
    account = facade(browser, rendered, scope='account')
    context = account.context(); store = StoredFiles(tmp_path / 'career')
    path = tmp_path / 'CV.pdf'; path.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
    if drift == 'upload-owner':
        active = True
        with pytest.raises(Refused): store.ensure(path, context, account)
        assert reader.command('eval', 'window.fixtureWrites') == []
        assert reader.command('eval', "document.querySelector('#resume-upload-button').files.length") == 0
        assert not store.path.exists()
        return
    store.ensure(path, context, account)
    reader.command('eval', '''(mode=>{const dialog=document.querySelector('dialog'),card=document.querySelector('#uploaded-radio').closest('[data-file-id]');
      dialog.id='owned-dialog';card.id='owned-card';
      if(mode.endsWith('owned')){const f=document.createElement('form');f.id='owned-application';dialog.before(f);f.append(dialog);}
      return true;})(''' + json.dumps(drift) + ')')
    dialog = facade(browser, rendered)
    assert (dialog.observe()['surface']['form'] is not None) == drift.endswith('owned')
    active = True
    with pytest.raises(Refused): store.choose(path, context, dialog)
    assert reader.command('eval', 'window.fixtureWrites') == ['upload:CV.pdf']
    assert reader.command('eval', "document.querySelector('#uploaded-radio').checked") is False
    assert not reader.posts


def test_actual_implicit_owned_form_remains_selectable(reader, intercepted, tmp_path, monkeypatch, rendered):
    entry = tmp_path / 'sign-in.mjs'; entry.write_text('// Isolated context fixture')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    browser = OpenCLIBrowser(dict(live_browser_writes='Enabled', account='synthetic',
        timing=dict(settle_stable_seconds=0.01, poll_seconds=0.01)), root=tmp_path, runner=reader.runner)
    browser.open(URL, 'synthetic', 'linkedin', 'owned-files')
    account = facade(browser, rendered, scope='account'); context = account.context()
    store = StoredFiles(tmp_path / 'career'); path = tmp_path / 'CV.pdf'; path.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
    store.ensure(path, context, account)
    reader.command('eval', '''(()=>{const dialog=document.querySelector('dialog'),form=document.createElement('form');
      form.id='owned-application';dialog.before(form);form.append(dialog);return true;})()''')
    dialog = facade(browser, rendered)
    chosen = store.choose(path, context, dialog)
    assert dialog.selection_binding(chosen)['surface']['form'] == locator('form#owned-application')
    assert store.verify_selection(chosen, path, context, dialog)['id'] == chosen['id']
    assert reader.command('eval', 'window.fixtureWrites') == ['upload:CV.pdf', 'select:uploaded-radio']
    reader.command('eval', "document.querySelector('#uploaded-radio').setAttribute('form','owned-application');true")
    with pytest.raises(Refused) as error: dialog.selection_binding(chosen)
    assert error.value.code == 'STORED_FILE_FORM_ASSOCIATION_UNSUPPORTED'
    assert reader.command('eval', 'window.fixtureWrites') == ['upload:CV.pdf', 'select:uploaded-radio']
    assert not reader.posts


@pytest.mark.parametrize('kind', ['password', 'otp'])
def test_visible_auth_overlay_same_url_stops_saved_card_selection(reader, intercepted, tmp_path, monkeypatch, rendered, kind):
    entry = tmp_path / 'sign-in.mjs'; entry.write_text('// Isolated context fixture')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    browser = OpenCLIBrowser(dict(live_browser_writes='Enabled', account='synthetic',
        timing=dict(settle_stable_seconds=0.01, poll_seconds=0.01)), root=tmp_path, runner=reader.runner)
    browser.open(URL, 'synthetic', 'linkedin', 'owned-files')
    account = facade(browser, rendered, scope='account'); context = account.context()
    store = StoredFiles(tmp_path / 'career'); path = tmp_path / 'CV.pdf'; path.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
    store.ensure(path, context, account)
    dialog = facade(browser, rendered)
    previous = dialog.observe()
    reader.command('eval', '''(kind=>{const overlay=document.createElement('section');overlay.id='authentication';
      overlay.setAttribute('role','dialog');overlay.setAttribute('aria-modal','true');
      overlay.style.cssText='position:fixed;top:5px;right:5px;width:240px;padding:10px;background:white;z-index:1000';
      const label=document.createElement('label'),input=document.createElement('input');
      label.textContent=kind==='password'?'Password':'Verification code';input.id='auth-control';
      input.type=kind==='password'?'password':'text';input.autocomplete=kind==='password'?'current-password':'one-time-code';
      input.value='SYNTHETIC-AUTH-VALUE-NOT-FOR-OBSERVATION';label.append(input);overlay.append(label);document.body.append(overlay);
      return true;})(''' + json.dumps(kind) + ')')
    assert reader.command('eval', 'location.href') == previous['url']
    from dismiss_controls import observer_source
    fields = reader.command('eval', '(' + observer_source() + ')(' + json.dumps(dict(
        surface_selector=':not(*)', control_selector=':not(*)', blocking_selectors=[])) + ').fields')
    assert fields and all(set(field) == {'type', 'autocomplete', 'name', 'context', 'options'} for field in fields)
    assert 'SYNTHETIC-AUTH-VALUE-NOT-FOR-OBSERVATION' not in json.dumps(fields)
    stopped = None
    try: store.choose(path, context, dialog)
    except Refused as error: stopped = error
    assert reader.command('eval', 'window.fixtureWrites') == ['upload:CV.pdf']
    assert stopped is not None and stopped.code in ('STORED_FILE_HUMAN_SIGN_IN', 'SENSITIVE_FIELD')
    assert reader.command('eval', "document.querySelector('#uploaded-radio').checked") is False
    assert not reader.posts


_INTERCEPT = r'''
import fs from 'node:fs';import path from 'node:path';import {pathToFileURL} from 'node:url';
const [pkg,endpoint,target,html]=process.argv.slice(2);
const {CDPBridge}=await import(pathToFileURL(path.join(pkg,'dist/src/browser/cdp.js')).href);
const tabs=await(await fetch(endpoint+'/json/list')).json(),tab=tabs.find(t=>t.id===target);
if(!tab)throw Error('The disposable owned target is unavailable');
const bridge=new CDPBridge();await bridge.connect({cdpEndpoint:tab.webSocketDebuggerUrl});
bridge.on('Fetch.requestPaused',p=>{
  const known=p.request.url.startsWith('https://www.linkedin.com/');
  const document=p.resourceType==='Document';
  const params=known?{requestId:p.requestId,responseCode:document?200:204,
    responseHeaders:[{name:'Content-Type',value:'text/html'}],body:document?fs.readFileSync(html).toString('base64'):''}:
    {requestId:p.requestId,errorReason:'BlockedByClient'};
  bridge.send(known?'Fetch.fulfillRequest':'Fetch.failRequest',params).catch(()=>{});
});
await bridge.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});
console.log(JSON.stringify({ready:true}));
process.stdin.resume();await new Promise(resolve=>process.stdin.on('end',resolve));
await bridge.send('Fetch.disable');await bridge.close();process.stdin.destroy();
'''
