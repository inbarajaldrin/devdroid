"""Pure saved-file selection checks on disposable loopback-only native DOM."""
if __package__:
    from . import environment
else:
    import environment

import json

import pytest

from root_actions import root_source
from runtime import CODE
from test_form_reader import reader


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
