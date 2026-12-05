"""Saved-file operations borrowed from one already-owned OpenCLIBrowser tab.

The engine validates the installed descriptor hash and supplies it separately.
This facade never opens a tab, routes an adapter, persists authority or submits.

Use StoredFileBrowser(browser, descriptor, expected_sha256=validated_value_hash,
scope='account') with StoredFiles.ensure. After the engine intentionally opens
an application in that same owned context, construct a scope='dialog' facade
for StoredFiles.choose/verify_selection. selection_binding(chosen_receipt)
returns only the frozen DOM predicate inputs; the engine must still validate
registry ownership, local bytes, actual application identity and current request.
"""
from __future__ import annotations

from copy import copy, deepcopy
import json
import time
from urllib.parse import urlsplit

from root_actions import root_source
from runtime import Refused
from stored_files import _material


def _hold(code, message):
    raise Refused('STORED_FILE_' + code, message)


def _origin(url):
    try:
        value = urlsplit(url) if isinstance(url, str) else None
        port = value.port if value else None
    except ValueError:
        _hold('ORIGIN', 'The saved-file page returned an invalid origin.')
    if (not value or value.scheme != 'https' or not value.hostname or value.username or value.password or
            port not in (None, 443)):
        _hold('ORIGIN', 'Saved files require the exact registered HTTPS origin.')
    return value.scheme + '://' + value.netloc


def _locator(value):
    return (isinstance(value, dict) and set(value) == {'roots', 'selector'} and
            isinstance(value['roots'], list) and all(isinstance(v, str) and v for v in value['roots']) and
            isinstance(value['selector'], str) and bool(value['selector']))


class StoredFileBrowser:
    """Trusted external boundary for StoredFiles; no new lease or adapter process.

    ``expected_sha256`` comes from the engine-validated installed descriptor,
    independently of the descriptor contents. Scope binds this facade to one
    observed URL and surface. Reuse an upload receipt via a new facade when the
    engine intentionally navigates from account settings to an application.
    The validated descriptor names the adapter platform; the captured browser
    site is its registered sign-in key and remains the receipt/proof identity.
    Native actions support implicit form ownership. Explicit input form
    attributes require a stronger native association primitive and are held.
    """
    KEYS = ('handle', 'tab', 'account', 'site', 'context')

    def __init__(self, browser, descriptor, *, expected_sha256, scope='dialog'):
        from integrations import OpenCLIBrowser
        from site_adapters import validate_observer_descriptor
        if not isinstance(browser, OpenCLIBrowser) or scope not in ('account', 'dialog'):
            _hold('BROWSER', 'Borrow an existing owned browser and an account or dialog surface.')
        try:
            descriptor = validate_observer_descriptor(descriptor, expected_sha256)
        except Refused:
            _hold('DESCRIPTOR', 'The observer or descriptor differs from its independently validated hash.')
        if len(descriptor['observer']['source']) > 128 * 1024:
            _hold('DESCRIPTOR', 'The installed observer exceeds the supported source bound.')
        state = browser.state
        if (not isinstance(state, dict) or any(not isinstance(state.get(k), str) or not state[k] for k in self.KEYS) or
                state.get('guest_probe') or
                _origin(state.get('origin')) != descriptor['origin']):
            _hold('CONTEXT_CHANGED', 'The descriptor does not belong to the existing owned browser context.')
        self.browser, self.descriptor, self.scope = browser, descriptor, scope
        self._descriptor_digest = expected_sha256
        self._adapter_site = descriptor['site']
        self._owned = {key: state[key] for key in self.KEYS}
        self._url, self._surface = None, None
        # Borrow the same lease with an immutable state copy. A parent state race
        # cannot make _command select another handle/tab during runtime/proof IO.
        self._view = copy(browser)
        self._view.state = deepcopy(state)
        runner = browser.runner
        def owned_runner(argv):
            self._check_state()
            result = runner(argv)
            self._check_state()
            return result
        self._view.runner = owned_runner
        self._snapshot()

    def _check_state(self):
        if (not isinstance(self.browser.state, dict) or
                any(self.browser.state.get(key) != value for key, value in self._owned.items())):
            _hold('CONTEXT_CHANGED', 'The parent changed the owned browser handle, tab or identity.')

    def _command(self, verb, *args):
        if verb not in ('eval', 'click', 'check', 'upload'):
            _hold('ACTION', 'Only pure observations and bounded native saved-file actions are supported.')
        self._check_state()
        result = self._view._command(verb, *args)
        self._check_state()
        return result

    def _expression(self):
        from site_adapters import validate_observer_descriptor
        from dismiss_controls import observer_source
        try:
            validate_observer_descriptor(self.descriptor, self._descriptor_digest, site=self._adapter_site)
        except Refused:
            _hold('DESCRIPTOR', 'The installed observer descriptor changed after validation.')
        saved = ('(' + self.descriptor['observer']['source'] + ')(' + json.dumps(self.scope) + ',' +
                 json.dumps(self.descriptor['config']) + ',(' + root_source() + ')(document))')
        # Reuse only the value-free inventory, without reading dismiss targets.
        inventory = observer_source() + '(' + json.dumps(dict(surface_selector=':not(*)',
            control_selector=':not(*)', blocking_selectors=[])) + ')'
        return '(()=>{const saved=' + saved + ';const inventory=' + inventory + ';return {saved,fields:inventory.fields};})()'

    def _read_observation(self):
        from field_policy import credential_control
        result = self._command('eval', self._expression())
        if (not isinstance(result, dict) or not isinstance(result.get('saved'), dict) or
                not isinstance(result.get('fields'), list) or len(result['fields']) > 10000):
            _hold('OBSERVATION', 'The native saved-file observation returned no complete authentication inventory.')
        for field in result['fields']:
            if (not isinstance(field, dict) or set(field) != {'type', 'autocomplete', 'name', 'context', 'options'} or
                    any(not isinstance(field[key], str) for key in ('type', 'autocomplete', 'name', 'context')) or
                    not isinstance(field['options'], list) or any(not isinstance(value, str) for value in field['options'])):
                _hold('OBSERVATION', 'The native control inventory is incomplete or contains unsupported data.')
            if credential_control(field):
                _hold('HUMAN_SIGN_IN', 'Visible authentication controls require the person before saved-file actions.')
        return result['saved']

    def _snapshot(self):
        observed = self._read_observation()
        if not isinstance(observed, dict) or observed.get('scope') != self.scope:
            _hold('OBSERVATION', 'The installed observer did not describe the requested surface.')
        url = observed.get('url')
        if _origin(url) != self.descriptor['origin']:
            _hold('ORIGIN', 'The owned page left the registered saved-file origin.')
        self._view.state['choice_url'] = url
        proof = self._view._proof(self._owned['account'], self._owned['site'], url, action='read')
        self._check_state()
        if proof != self._owned['context']:
            _hold('CONTEXT_CHANGED', 'The fresh sign-in proof differs from the owned browser context.')
        observed = self._read_observation()
        if not isinstance(observed, dict) or observed.get('url') != url or observed.get('scope') != self.scope:
            _hold('CONTEXT_CHANGED', 'The owned URL changed while its context was being proved.')
        if observed.get('challenge') or observed.get('signed_out'):
            _hold('HUMAN_SIGN_IN', 'The person must handle sign-in or the security check.')
        surface = observed.get('surface')
        if (not isinstance(surface, dict) or set(surface) != {'kind', 'locator', 'form'} or
                surface['kind'] != self.scope or not _locator(surface['locator']) or
                (surface['form'] is not None and not _locator(surface['form'])) or
                not isinstance(observed.get('cards'), list) or len(observed['cards']) > 1000):
            _hold('SURFACE_UNOBSERVABLE', 'No exact owned account/dialog surface is observable; filename-only review is unsupported.')
        if self.scope == 'dialog' and not any(card.get('control') for card in observed['cards'] if isinstance(card, dict)):
            _hold('SURFACE_UNOBSERVABLE', 'No current saved-card native radio is observable on this application surface.')
        if self._url is None:
            self._url, self._surface = url, deepcopy(surface)
        if url != self._url or surface != self._surface:
            _hold('CONTEXT_CHANGED', 'The owned saved-file URL or application/dialog surface changed.')
        if self.scope == 'account' and urlsplit(url).path != urlsplit(self.descriptor['config']['SETTINGS_URL']).path:
            _hold('SURFACE_UNOBSERVABLE', 'Account upload requires the observed settings page.')
        if any(not isinstance(card, dict) or not isinstance(card.get('name'), str) or
               not isinstance(card.get('id'), (str, type(None))) or type(card.get('selected')) is not bool
               for card in observed['cards']):
            _hold('OBSERVATION', 'The observer returned malformed saved cards.')
        ids = [card['id'] for card in observed['cards'] if card.get('id')]
        if len(ids) != len(set(ids)):
            _hold('AMBIGUOUS', 'The saved cards do not have unique immutable asset identities.')
        if observed.get('truncated') is not False:
            _hold('LIST_TRUNCATED', 'The complete saved-file list must be observable before an action.')
        return deepcopy(observed)

    def context(self):
        self._snapshot()
        return dict(site=self._owned['site'], account=self._owned['account'], proof=self._owned['context'])

    def observe(self):
        return self._snapshot()

    def _target(self, observed, card=None):
        """Read exact native facts and build a typed selector for the stock kernel."""
        payload = dict(surface=observed['surface'], url=observed['url'], upload=observed.get('upload'), card=card)
        result = self._command('eval', '(' + _TARGET + ')((' + root_source() + ')(document),' + json.dumps(payload) + ')')
        if isinstance(result, dict) and result.get('unsupported') == 'explicit-form':
            _hold('FORM_ASSOCIATION_UNSUPPORTED', 'Native saved-file actions require implicit form ownership; explicit form attributes are unsupported.')
        if not isinstance(result, dict) or not isinstance(result.get('selector'), str):
            _hold('CARD_CHANGED', 'The exact native control, asset owner or surface changed before the action.')
        return result

    def select(self, card):
        if self.scope != 'dialog' or not isinstance(card, dict) or not card.get('id'):
            _hold('REUPLOAD_REQUIRED', 'Selection requires an exact immutable dialog asset.')
        before = self._snapshot()
        matches = [value for value in before['cards'] if value.get('id') == card['id']]
        if len(matches) != 1 or matches[0] != card:
            _hold('CARD_CHANGED', 'Supply the exact card from the current owned observation.')
        if not card['selected']:
            self._view.authorize_write()
            # Permission IO may change the page; reobserve before native work.
            current = self._snapshot()
            if current != before:
                _hold('CARD_CHANGED', 'The saved-file observation changed while authorizing selection.')
            target = self._target(current, card)
            self._command('click' if card['ref']['tag'] == 'label' else 'check', target['selector'])
        after = self._snapshot()
        selected = [value for value in after['cards'] if value.get('selected')]
        if len(selected) != 1 or any(selected[0].get(key) != card.get(key) for key in ('id', 'name', 'when', 'control', 'container', 'ref')):
            _hold('SELECTION_MISMATCH', 'The exact native asset was not selected; no action was retried.')
        return dict(card=selected[0])

    def upload(self, path):
        if self.scope != 'account':
            _hold('UPLOAD_UNSUPPORTED', 'This site supports persistent account uploads, not dialog uploads.')
        material = _material(path)
        before = self._snapshot()
        self._view.authorize_write(upload=True)
        current = self._snapshot()
        if current != before:
            _hold('CARD_CHANGED', 'The saved-file observation changed while authorizing upload.')
        target = self._target(current)
        result = self._command('upload', target['selector'], material['path'])
        if not isinstance(result, dict) or result.get('uploaded') is not True or result.get('files') != 1:
            _hold('UPLOAD_UNVERIFIED', 'The native upload returned no exact single-file confirmation; never retry automatically.')
        after = self._snapshot()
        native = self._command('eval', '(' + _NATIVE_FILE + ')((' + root_source() + ')(document),' + json.dumps(current['upload']['locator']) + ')')
        expected = {key: material[key] for key in ('name', 'size', 'sha256')}
        if native != expected or _material(path) != material:
            _hold('UPLOAD_UNVERIFIED', 'The retained browser File does not match the exact requested local bytes.')
        for attempt in range(20):
            new = [card for card in after['cards'] if card.get('id') and not any(old.get('id') == card['id'] for old in before['cards'])]
            if new or len(after['cards']) > len(before['cards']):
                break
            time.sleep(0.05)
            after = self._snapshot()
        if len(new) != 1 or new[0].get('name') != material['name']:
            _hold('UPLOAD_UNVERIFIED', 'No uniquely new immutable uploaded asset was observed; filename/date cannot verify bytes.')
        return dict(native=native, card_id=new[0]['id'], card=new[0])

    def selection_binding(self, receipt):
        """Return DOM binding evidence only; StoredFiles/parent retain all authority."""
        observed = self._snapshot()
        selected = [card for card in observed['cards'] if card.get('selected')]
        context = self.context()
        selection = receipt.get('selection') if isinstance(receipt, dict) else None
        if (self.scope != 'dialog' or not isinstance(receipt, dict) or receipt.get('context') != context or
                receipt.get('verified_upload') is not True or receipt.get('version') != 1 or
                not isinstance(receipt.get('id'), str) or not isinstance(selection, dict) or
                len(selected) != 1 or {key: selected[0].get(key) for key in ('id', 'name', 'when')} != receipt.get('card') or
                selection.get('scope') != self.scope or selection.get('context') != context or selection.get('card') != receipt['card']):
            _hold('SELECTION_MISMATCH', 'The core receipt does not match the current selected native asset.')
        self._target(observed, selected[0])
        card = selected[0]
        return dict(scope=self.scope, url=observed['url'], surface=observed['surface'],
                    asset={key: card[key] for key in ('id', 'name', 'when')}, ref=card['ref'],
                    control=card['control']['locator'], container=card['container'])


_TARGET = r'''(dom,p)=>{try{
  const surface=dom.resolve(p.surface.locator),form=p.surface.form===null?null:dom.resolve(p.surface.form);
  if(!surface.isConnected||surface.ownerDocument.location.href!==p.url)return null;
  const owns=input=>input.form===form&&dom.closest(input,'form')===form&&
    (form===null||(form.tagName==='FORM'&&dom.root(form)===dom.root(input)&&dom.contains(form,input)));
  const selector=locator=>{
    if(!locator||locator.roots.length||typeof locator.selector!=='string')throw Error('Native root unsupported');
    return ':is('+locator.selector+')';
  };
  const prefix=selector(p.surface.locator);
  // Recheck association during the stock kernel's actual target resolution.
  // Attribute-based form ownership is refused, including explicit null forms.
  const association=form===null?':not([form]):not(form input)':
    ':not([form]):is(form'+selector(p.surface.form)+' input):not(form'+selector(p.surface.form)+' form input)';
  if(!p.card){
    if(!p.upload||p.upload.type!=='file')return null;
    const input=dom.resolve(p.upload.locator);
    if(input.hasAttribute('form'))return {unsupported:'explicit-form'};
    if(input.tagName!=='INPUT'||input.type!=='file'||input.disabled||!dom.contains(surface,input)||!owns(input))return null;
    return {selector:prefix+' input'+selector(p.upload.locator)+'[type="file"]:not(:disabled)'+association};
  }
  const c=p.card;if(c.control?.tag!=='input'||c.control.type!=='radio'||!c.ref||!['label','input'].includes(c.ref.tag))return null;
  const radio=dom.resolve(c.control.locator),container=dom.resolve(c.container),ref=dom.resolve(c.ref.selector);
  if(radio.hasAttribute('form'))return {unsupported:'explicit-form'};
  if(!radio.isConnected||!container.isConnected||!ref.isConnected||radio.tagName!=='INPUT'||radio.type!=='radio'||radio.disabled||radio.checked!==c.selected||
    container.getAttribute('data-file-id')!==c.id||!dom.contains(surface,container)||!dom.contains(container,radio)||
    !dom.contains(container,ref)||dom.root(surface)!==dom.root(radio)||dom.root(radio)!==dom.root(ref)||!owns(radio))return null;
  if(c.ref.tag==='label'?(ref.tagName!=='LABEL'||ref.control!==radio||!radio.id):ref!==radio)return null;
  const owner=prefix+' '+selector(c.container)+'[data-file-id='+JSON.stringify(c.id)+']'+
    ':has(input'+selector(c.control.locator)+'[type="radio"]:not(:disabled)'+association+') ';
  return {selector:owner+(c.ref.tag==='label'?'label':'input')+':is('+c.ref.selector+')'+(c.ref.tag==='label'?'[for='+JSON.stringify(radio.id)+']':'[type="radio"]'+association)+':not(:disabled)'};
}catch{return null;}}'''

_NATIVE_FILE = r'''async(dom,locator)=>{try{
  const input=dom.resolve(locator),files=input.files;
  if(input.tagName!=='INPUT'||input.type!=='file'||!files||files.length!==1)return null;
  const f=files[0];if(f.size<1||f.size>33554432)return null;
  return {name:f.name,size:f.size,sha256:Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await f.arrayBuffer()))).map(v=>v.toString(16).padStart(2,'0')).join('')};
}catch{return null;}}'''
