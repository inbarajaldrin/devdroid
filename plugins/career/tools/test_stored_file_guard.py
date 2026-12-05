"""Pure saved-file selection checks on disposable loopback-only native DOM."""
if __package__:
    from . import environment
else:
    import environment

import hashlib
import json

import pytest

from root_actions import root_source
from runtime import CODE
from site_adapter_import import Source
from site_stored_files import render_stored_files
from stored_file_browser import StoredFileBrowser
from stored_files import StoredFiles
from integrations import OpenCLIBrowser
from test_form_reader import reader
from test_stored_file_browser import intercepted


HTML = (CODE / 'tools/fixtures/stored-file-guard.html').read_text()
GUARD = (CODE / 'tools/stored-file-guard.js').read_text()
SETUP = '''
const dom=(ROOT)(document), clone=value=>structuredClone(value);
const node=selector=>document.querySelector(selector), loc=selector=>dom.locator(node(selector));
const surface={kind:'dialog',locator:loc('#apply-dialog'),form:loc('#owned-form')};
const observed={scope:'dialog',url:location.href,surface,cards:[
  {id:'urn:fixture:old',name:'CV.pdf',when:'12/5/2026',selected:false,
   ref:{selector:'#old-radio',tag:'input'},control:{locator:loc('#old-radio'),tag:'input',type:'radio'},container:loc('#old-card')},
  {id:'urn:fixture:chosen',name:'CV.pdf',when:'12/5/2026',selected:true,
   ref:{selector:'#chosen-label',tag:'label'},control:{locator:loc('#chosen-radio'),tag:'input',type:'radio'},container:loc('#chosen-card')}
],truncated:false,upload:null};
let approved={scope:'dialog',url:location.href,surface:clone(surface),asset:{id:'urn:fixture:chosen',name:'CV.pdf',when:'12/5/2026'},
  ref:clone(observed.cards[1].ref),control:clone(observed.cards[1].control.locator),container:clone(observed.cards[1].container)};
'''.replace('ROOT', root_source())


def check(reader, change='', *, expected=False, setup=SETUP):
    reader(HTML)
    result = reader.command('eval', '''(()=>{
      SETUP
      CHANGE
      const freeze=value=>{if(value&&typeof value==='object'){for(const child of Object.values(value))freeze(child);Object.freeze(value);}return value;};
      freeze(approved);freeze(observed);
      const before=JSON.stringify({approved,observed}), html=document.documentElement.outerHTML;
      const states=()=>dom.all('input').map(input=>({id:input.id,type:input.type,checked:input.checked,disabled:input.disabled,form:input.form?.id??null}));
      const native=JSON.stringify(states()), observer=new MutationObserver(()=>{});
      observer.observe(document,{subtree:true,childList:true,attributes:true,characterData:true});
      const value=(GUARD)(approved,observed,dom);
      const mutations=observer.takeRecords().length;observer.disconnect();
      return {value,pureData:before===JSON.stringify({approved,observed}),pureDOM:html===document.documentElement.outerHTML&&native===JSON.stringify(states()),mutations,clicks:window.fixtureClicks};
    })()'''.replace('SETUP', setup).replace('CHANGE', change).replace('GUARD', GUARD))
    assert type(result['value']) is bool and result['value'] is expected, result
    assert result['pureData'] and result['pureDOM'] and result['mutations'] == 0 and result['clicks'] == 0, result


@pytest.mark.parametrize('change', [
    '',
    "node('#chosen-radio').style.display='';approved.ref={selector:'#chosen-radio',tag:'input'};observed.cards[1].ref=clone(approved.ref);",
    "const form=node('#owned-form');form.replaceWith(...form.childNodes);approved.surface.form=null;observed.surface.form=null;",
    "const old=node('#owned-form'),dialog=node('#apply-dialog');old.replaceWith(dialog);const form=document.createElement('form');form.id='inner-form';const panel=node('.jobs-easy-apply-content');panel.replaceWith(form);form.append(panel);approved.surface.form=loc('#inner-form');observed.surface.form=clone(approved.surface.form);",
    "approved.asset.when=null;observed.cards[1].when=null;",
    "approved.control={selector:approved.control.selector,roots:[]};approved.container={selector:approved.container.selector,roots:[]};",
    "node('#old-radio').disabled=true;",
], ids=['label-for-hidden-radio', 'native-radio-ref', 'explicit-no-form', 'enclosed-form', 'unknown-date', 'locator-key-order', 'disabled-unselected-card'])
def test_exact_selection_is_read_only(reader, change):
    check(reader, change, expected=True)


CASES = [
    ('no-approved', 'approved=null;'),
    ('registry-sha-only', "approved={sha256:'a'.repeat(64)};"),
    ('missing-asset-id', 'delete approved.asset.id;'),
    ('missing-asset-date', 'delete approved.asset.when;'),
    ('extra-asset-hash', "approved.asset.sha256='a'.repeat(64);"),
    ('scope-account', "approved.scope='account';observed.scope='account';"),
    ('scope-application', "approved.scope='application';observed.scope='application';"),
    ('surface-account', "approved.surface.kind='account';observed.surface.kind='account';"),
    ('no-final-reference', 'observed.cards=[];'),
    ('no-surface', 'delete observed.surface;'),
    ('truncated', 'observed.truncated=true;'),
    ('unknown-truncation', 'delete observed.truncated;'),
    ('unknown-observer-metadata', "observed.invented_nonce='unknown';"),
    ('wrong-id-same-name-date', "approved.asset.id='urn:fixture:other';"),
    ('actual-asset-changed', "node('#chosen-card').setAttribute('data-file-id','urn:fixture:changed');"),
    ('forged-observation-id', "approved.asset.id='urn:fixture:forged';observed.cards[1].id=approved.asset.id;"),
    ('wrong-name', "observed.cards[1].name='Other.pdf';"),
    ('wrong-date', "observed.cards[1].when='Yesterday';"),
    ('no-date-normalization', "approved.asset.when='12/05/2026';"),
    ('missing-explicit-form', 'delete approved.surface.form;delete observed.surface.form;'),
    ('unknown-extra-surface-key', "approved.surface.instance='invented';observed.surface.instance='invented';"),
    ('wrong-form', "approved.surface.form=loc('#foreign-form');observed.surface.form=clone(approved.surface.form);"),
    ('foreign-form-association', "node('#chosen-radio').setAttribute('form','foreign-form');approved.surface.form=loc('#foreign-form');observed.surface.form=clone(approved.surface.form);"),
    ('omitted-real-form', 'approved.surface.form=null;observed.surface.form=null;'),
    ('stale-selection', "node('#chosen-radio').checked=false;"),
    ('wrong-selected-radio', "node('#old-radio').checked=true;"),
    ('two-selected-assets', "node('#old-radio').name='another';node('#old-radio').checked=true;observed.cards[0].selected=true;"),
    ('duplicate-asset-id', "node('#old-card').setAttribute('data-file-id','urn:fixture:chosen');observed.cards[0].id='urn:fixture:chosen';"),
    ('duplicate-row', 'observed.cards.push(clone(observed.cards[1]));'),
    ('duplicate-native-reference', 'observed.cards[0].control=clone(observed.cards[1].control);'),
    ('not-native-radio', "node('#chosen-radio').type='checkbox';"),
    ('role-radio-descriptor', "observed.cards[1].control.tag='div';"),
    ('missing-native-reference', 'delete observed.cards[1].control;'),
    ('missing-container', 'delete observed.cards[1].container;'),
    ('different-approved-container', "approved.container=loc('#old-card');"),
    ('different-approved-control', "approved.control=loc('#old-radio');"),
    ('not-radio-container', "node('#owned-form').append(node('#chosen-radio'));"),
    ('card-outside-surface', "node('#owned-form').append(node('#chosen-card'));"),
    ('ref-points-to-other-radio', "node('#chosen-label').htmlFor='old-radio';"),
    ('ref-outside-surface', "approved.ref={selector:'#outside-label',tag:'label'};observed.cards[1].ref=clone(approved.ref);"),
    ('ref-type-mismatch', "approved.ref.tag='input';observed.cards[1].ref=clone(approved.ref);"),
    ('ref-no-future-root-path', "approved.ref={selector:{roots:[],selector:'#chosen-label'},tag:'label'};observed.cards[1].ref=clone(approved.ref);"),
    ('unresolvable-ref', "approved.ref.selector='#gone';observed.cards[1].ref=clone(approved.ref);"),
    ('ambiguous-surface', "const copy=node('#apply-dialog').cloneNode(true);document.body.append(copy);"),
    ('closed-dialog', "node('#apply-dialog').open=false;"),
    ('not-a-dialog', "approved.surface.locator=loc('#owned-form');observed.surface.locator=clone(approved.surface.locator);"),
    ('disabled-selected-control', "node('#chosen-radio').disabled=true;"),
    ('disabled-fieldset', "const fieldset=document.createElement('fieldset');fieldset.disabled=true;const card=node('#chosen-card');card.replaceWith(fieldset);fieldset.append(card);"),
    ('inert-selected-container', "node('#chosen-card').inert=true;"),
    ('aria-disabled-ref', "node('#chosen-label').setAttribute('aria-disabled','true');"),
    ('wrong-observation-url', "observed.url=location.href+'#other';"),
    ('stale-url-both-inputs', "approved.url='https://www.linkedin.com/jobs/';observed.url=approved.url;"),
    ('actual-url-moved', "history.replaceState(null,'','#moved');"),
    ('string-control-locator', "approved.control='#chosen-radio';"),
    ('unknown-root-locator-key', "approved.control.frame='invented';"),
    ('missing-form-element', "node('#owned-form').removeAttribute('id');"),
    ('native-root-mismatch', "const host=document.createElement('div');host.id='host';document.body.append(host);host.attachShadow({mode:'open'}).append(node('#chosen-card'));const input=host.shadowRoot.querySelector('input');observed.cards[1].control.locator=dom.locator(input);observed.cards[1].container=dom.locator(host.shadowRoot.querySelector('.card'));approved.control=clone(observed.cards[1].control.locator);approved.container=clone(observed.cards[1].container);"),
    ('malformed-selected-flag', 'observed.cards[1].selected=1;'),
]


@pytest.mark.parametrize('name,change', CASES, ids=[name for name, _ in CASES])
def test_unproved_or_changed_selection_is_false_without_mutation(reader, name, change):
    check(reader, change)


def test_missing_or_throwing_dom_dependency_is_false(reader):
    for expression in ['null', '{}', '{resolve(){throw Error("ambiguous")},contains(){return true},root(){return document}}']:
        reader(HTML)
        result = reader.command('eval', '(()=>{'+SETUP+';return ('+GUARD+')(approved,observed,'+expression+');})()')
        assert result is False


@pytest.mark.parametrize('key', ['challenge', 'signed_out'])
@pytest.mark.parametrize('value', [False, True, None, 0])
def test_optional_auth_metadata_requires_exact_false(reader, key, value):
    check(reader, 'observed['+json.dumps(key)+']='+json.dumps(value)+';', expected=value is False)


@pytest.fixture(scope='module')
def rendered_observer():
    return render_stored_files(Source(CODE / 'fixtures/stored-files'), 'linkedin')


def test_descriptor_and_emitted_runtime_share_the_exact_observer(rendered_observer):
    descriptor = rendered_observer['observer_descriptor']
    source = descriptor['observer']['source']
    assert descriptor['observer']['sha256'] == hashlib.sha256(source.encode()).hexdigest()
    body = {key:value for key,value in descriptor.items() if key != 'sha256'}
    assert descriptor['sha256'] == hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert rendered_observer['files']['stored-file-observer.json'] == json.dumps(descriptor, sort_keys=True, separators=(',', ':'))+'\n'
    assert 'const readCards = '+source+';\n' in rendered_observer['files']['stored-file-runtime.mjs']


SHARED_CASES = [
    ('label', '', '', True),
    ('native-radio', "node('#chosen-radio').style.display='';", '', True),
    ('no-form', "const form=node('#owned-form');form.replaceWith(...form.childNodes);", '', True),
    ('fresh-name-changed', '', "node('#chosen-card .filename').textContent='Changed.pdf';", False),
    ('fresh-date-changed', '', "node('#chosen-card .when').textContent='Yesterday';", False),
    ('no-final-radio-reference', '', "document.querySelectorAll('#apply-dialog input,#apply-dialog label').forEach(element=>element.remove());", False),
    ('role-without-native-control', '', "const originalRadio=node('#chosen-radio'),role=document.createElement('span');role.id=originalRadio.id;role.setAttribute('role','radio');role.setAttribute('aria-checked','true');originalRadio.replaceWith(role);", False),
    ('no-observable-asset-id', '', "node('#chosen-card').removeAttribute('data-file-id');", False),
    ('fresh-selection-changed', '', "node('#old-radio').checked=true;", False),
    ('hidden-list', '', "const more=document.createElement('button');more.textContent='Show more resumes';node('#apply-dialog').append(more);", False),
]


@pytest.mark.parametrize('name,initial,change,expected', SHARED_CASES, ids=[case[0] for case in SHARED_CASES])
def test_guard_consumes_the_shared_observer_full_same_dom_result(reader, rendered_observer, name, initial, change, expected):
    descriptor = rendered_observer['observer_descriptor']
    setup = '''
      const dom=(ROOT)(document), clone=value=>structuredClone(value);
      const node=selector=>document.querySelector(selector);
      const readSavedCards=(OBSERVER), config=CONFIG;
      INITIAL
      const firstObservation=readSavedCards('dialog',config,dom), selectedCard=firstObservation.cards.find(card=>card.selected);
      let approved={scope:firstObservation.scope,url:firstObservation.url,surface:clone(firstObservation.surface),
        asset:{id:selectedCard.id,name:selectedCard.name,when:selectedCard.when},ref:clone(selectedCard.ref),
        control:clone(selectedCard.control.locator),container:clone(selectedCard.container)};
      CHANGE
      const observed=readSavedCards('dialog',config,dom);
    '''.replace('ROOT', root_source()).replace('OBSERVER', descriptor['observer']['source']).replace('CONFIG', json.dumps(descriptor['config'])).replace('INITIAL', initial).replace('CHANGE', change)
    check(reader, expected=expected, setup=setup)


@pytest.mark.parametrize('enclosed_form', [False, True], ids=['implicit-no-form', 'implicit-owned-form'])
def test_guard_accepts_actual_owned_facade_selection_binding_without_another_action(reader, intercepted, tmp_path, monkeypatch, rendered_observer, enclosed_form):
    entry = tmp_path / 'sign-in.mjs'; entry.write_text('// Synthetic external runtime/context entrance')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    browser = OpenCLIBrowser(dict(live_browser_writes='Enabled', account='synthetic',
        timing=dict(settle_stable_seconds=0.01, poll_seconds=0.01)), root=tmp_path, runner=reader.runner)
    browser.open('https://www.linkedin.com/jobs/application-settings/', 'synthetic', 'linkedin', 'guard-handoff')
    descriptor = rendered_observer['observer_descriptor']
    account = StoredFileBrowser(browser, descriptor, expected_sha256=descriptor['sha256'], scope='account')
    path = tmp_path / 'CV.pdf'; path.write_bytes((CODE / 'fixtures/stored-files/sample.pdf').read_bytes())
    context = account.context(); store = StoredFiles(tmp_path / 'career')
    uploaded = store.ensure(path, context, account)
    if enclosed_form:
        reader.command('eval', '''(()=>{const dialog=document.querySelector('dialog'),form=document.createElement('form');
          form.id='owned-application';dialog.before(form);form.append(dialog);return true;})()''')
    dialog = StoredFileBrowser(browser, descriptor, expected_sha256=descriptor['sha256'])
    chosen = store.choose(path, context, dialog)
    approved = dialog.selection_binding(chosen)
    assert store.verify_selection(chosen, path, context, dialog)['id'] == uploaded['id']
    writes = reader.command('eval', 'window.fixtureWrites')
    assert writes == ['upload:CV.pdf', 'select:uploaded-radio']
    expression = '''(()=>{
      const dom=(ROOT)(document), observed=(OBSERVER)('dialog',CONFIG,dom);
      return (GUARD)(APPROVED,observed,dom);
    })()'''.replace('ROOT', root_source()).replace('OBSERVER', descriptor['observer']['source']).replace('CONFIG', json.dumps(descriptor['config'])).replace('GUARD', GUARD).replace('APPROVED', json.dumps(approved))
    assert reader.command('eval', expression) is True
    reader.command('eval', "document.querySelector('#old-radio').checked=true;true")
    assert reader.command('eval', expression) is False
    reader.command('eval', '''(()=>{document.querySelector('#uploaded-radio').checked=true;
      const form=document.createElement('form');form.id='foreign-application';document.body.append(form);
      document.querySelectorAll('dialog input[type=radio]').forEach(input=>input.setAttribute('form',form.id));return true;})()''')
    assert reader.command('eval', expression) is False
    assert reader.command('eval', 'window.fixtureWrites') == writes
    assert not reader.posts
