"""Exact native field writes through the existing OpenCLI eval entrance.

Callers validate the current named field and re-read with the core form reader.
Locators carry root-local host segments; no selector implicitly pierces roots.
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
from pathlib import Path

from field_policy import personal_control
from runtime import Refused

_EXPECTED_VALUE_UNSET = object()
_TEXT_FILL_TYPES = ('text','textarea','email','tel','url','search')


def root_source():
    """Pure JS function expression shared by the reader and guarded submit."""
    return Path(__file__).with_name('dom-roots.js').read_text().strip()


# No globals, browser runtime, or click/submit entrance. Native setters preserve
# the File object in the input so the submission guard can compare its identity.
_ACTION = r'''async (dom, request) => {
  const fail = code => { const error = new Error(code); error.code = code; throw error; };
  const conditional = Object.prototype.hasOwnProperty.call(request,'expected_value');
  const constrained = Object.prototype.hasOwnProperty.call(request,'expected_text_limit');
  let conditionalWriteStarted = false;
  const text = el => (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  const labelText = el => {
    const read = node => {
      if (node.nodeType === Node.TEXT_NODE) return node.textContent;
      if (node.nodeType !== Node.ELEMENT_NODE || node.matches('input,textarea,select,button,script,style,svg')) return '';
      return Array.from(node.childNodes).map(read).join(' ');
    };
    return el ? read(el).replace(/\s+/g,' ').trim() : '';
  };
  const names = el => {
    const scope = dom.root(el);
    return [el.getAttribute('aria-label'), el.getAttribute('placeholder'),
      ...(el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map(id => text(scope.getElementById(id))),
      ...Array.from(el.labels || []).map(labelText)].filter(Boolean);
  };
  const sensitive = el => {
    const terms = [...names(el), el.name, el.id, el.autocomplete];
    for (let node = el; node; node = dom.parent(node)) {
      if (node !== el && !node.matches('body,html')) {
        terms.push(node.getAttribute('aria-label'), node.getAttribute('title'));
        if (node.matches('form')) {
          terms.push(node.id, text(node.querySelector(':scope > legend,:scope > h1,:scope > h2')));
        }
        if (node.matches('label')) terms.push(labelText(node));
        if (node.matches('fieldset,[role=group],[role=radiogroup]')) {
          terms.push(text(node.querySelector('legend')), ...names(node));
        }
        if (node.shadowRoot) terms.push(...names(node), node.id);
      }
      const previous = node.previousElementSibling;
      if (previous && !previous.matches('input,textarea,select,button') && !dom.all('input,textarea,select,button',previous).length) terms.push(text(previous));
      if (node.matches('form,body')) break;
    }
    if (el.tagName === 'SELECT') terms.push(...Array.from(el.options).map(text));
    const evidence = terms.filter(Boolean).join(' ').replace(/[_-]/g,' ');
    // A select of country dial codes named only "Code" is picked, never typed (field_policy.dial_code_choice).
    const listed = el.tagName === 'SELECT' ? Array.from(el.options).map(text)
      .filter(value => value && !/^(?:select|choose|please (?:select|choose))\b.*$/i.test(value)) : [];
    const dialCodes = listed.length > 0 && listed.every(value =>
      /^\+\d{1,4}(?:[ -]\d{1,4})?(?:\s+\S.*)?$|^\S.*\(\+\d{1,4}(?:[ -]\d{1,4})?\)$/.test(value));
    return el.type === 'password' || /\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|two factor|one time)\b/i.test(evidence) ||
      /\b(?:verification|authentication|confirmation|security|login|access|email|sms|sign in|\d+ digit)\s+(?:code|token)\b|\bverification number\b|\bcode\b.{0,80}\b(?:sent|emailed|texted)\b|\bcode\s+from\s+your\b|\bsecurity question\b/i.test(evidence) ||
      [...names(el),el.id,el.name].filter(Boolean).some(value => /^pin$/i.test(value.trim()) || /^code$/i.test(value.trim()) && !dialCodes);
  };
  const typeOf = el => el.tagName === 'TEXTAREA' ? 'textarea' : el.tagName === 'SELECT' ? 'select' : el.type;
  const target = dom.resolve(request.locator);
  const validate = (el, type) => {
    if (!el.matches('input,textarea,select') || el.type === 'hidden' || el.matches('input[type=button],input[type=submit],input[type=reset],input[type=image]')) fail('ROOT_ACTION_UNSUPPORTED');
    if (sensitive(el)) fail('SENSITIVE_FIELD');
    if (typeOf(el) !== type) fail('FIELD_CONTRACT');
    if (el.matches(':disabled') || el.readOnly || dom.closest(el,'[inert],[aria-disabled=true],[hidden],[aria-hidden=true]')) fail('FIELD_UNAVAILABLE');
    // Hidden native file/choice controls may be represented by visible labels.
    const shown = node => {
      if (!node.getClientRects().length) return false;
      for (let p=node;p;p=dom.parent(p)) {
        const style=getComputedStyle(p);
        if (style.display==='none' || style.visibility==='hidden' || Number(style.opacity)===0) return false;
      }
      return true;
    };
    if (!shown(el) && !(['file','checkbox','radio'].includes(el.type) &&
        [...Array.from(el.labels || []), dom.root(el).host].filter(Boolean).some(shown))) fail('FIELD_UNAVAILABLE');
    if (el.isContentEditable || (el.getAttribute('role') === 'combobox' && el.tagName !== 'SELECT')) fail('ROOT_ACTION_UNSUPPORTED');
  };
  const nativeSet = (el, prop, value) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto,prop)?.set;
    if (!setter) fail('ROOT_ACTION_UNSUPPORTED');
    setter.call(el,value);
  };
  const emit = el => {
    for (const type of ['input','change']) el.dispatchEvent(new Event(type,{bubbles:true,composed:true}));
    el.dispatchEvent(new FocusEvent('blur',{bubbles:true,composed:true}));
  };
  const retained = () => { if (!target.isConnected || dom.resolve(request.locator) !== target) fail('READBACK_MISMATCH'); };
  const hash = async file => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('');
  try {
    let value;
    if (conditional && (!['text','textarea','email','tel','url','search'].includes(request.type) ||
        typeof request.expected_value!=='string' || typeof request.value!=='string')) {
      validate(target,request.type);
      fail('FIELD_CONTRACT');
    }
    if (constrained && !conditional) {
      validate(target,request.type);
      fail('FIELD_CONTRACT');
    }
    if (request.type === 'radio' || request.type === 'multiselect') {
      const type = request.type === 'radio' ? 'radio' : 'checkbox';
      const pairs = Object.entries(request.options || {}).map(([label,locator]) => ({label,locator,el:dom.resolve(locator)}));
      if (pairs.length < 1 || new Set(pairs.map(p=>p.el)).size !== pairs.length || !pairs.some(p=>p.el===target)) fail('OPTION_MISMATCH');
      const first = pairs[0].el;
      if (!first.name) fail('OPTION_MISMATCH');
      const group = dom.all(`input[type=${type}]`).filter(el=>dom.root(el)===dom.root(first) && el.form===first.form && el.name===first.name);
      if (group.length!==pairs.length || group.some(el=>!pairs.some(p=>p.el===el))) fail('FIELD_CONTRACT');
      for (const p of pairs) {
        validate(p.el,type);
        if (!names(p.el).includes(p.label)) fail('OPTION_MISMATCH');
      }
      const chosen = request.type === 'radio' ? [request.value] : request.value;
      if (!Array.isArray(chosen) || new Set(chosen).size!==chosen.length || chosen.some(label=>!pairs.some(p=>p.label===label))) fail('OPTION_MISMATCH');
      for (const p of pairs) {
        if (dom.resolve(p.locator)!==p.el) fail('FIELD_CONTRACT');
        validate(p.el,type);
        const checked=chosen.includes(p.label);
        if (request.type==='radio' && !checked) continue;
        if (p.el.checked!==checked) { nativeSet(p.el,'checked',checked); emit(p.el); }
      }
      retained();
      if (pairs.some(p=>dom.resolve(p.locator)!==p.el || p.el.checked!==chosen.includes(p.label))) fail('READBACK_MISMATCH');
      value=pairs.filter(p=>p.el.checked).map(p=>p.label).join('; ');
    } else {
      validate(target,request.type);
      if (request.type === 'file') {
        if (!request.file || !crypto?.subtle) fail('UPLOAD_RECEIPT');
        const binary=atob(request.file.base64), bytes=Uint8Array.from(binary,c=>c.charCodeAt(0));
        const file=new File([bytes],request.file.name,{type:request.file.mime});
        if (file.size!==request.file.size || await hash(file)!==request.file.sha256) fail('UPLOAD_RECEIPT');
        retained(); validate(target,'file');
        const dt=new DataTransfer(); dt.items.add(file);
        nativeSet(target,'files',dt.files);
        const attached=target.files?.[0];
        emit(target); retained();
        const actual=target.files?.[0];
        if (!attached || actual!==attached || target.files.length!==1 || actual.name!==request.file.name || actual.size!==request.file.size) fail('UPLOAD_RECEIPT');
        const sha256=await hash(actual);
        retained();
        if (target.files.length!==1 || target.files[0]!==actual || sha256!==request.file.sha256) fail('UPLOAD_RECEIPT');
        return {verified:true,locator:request.locator,type:'file',value:actual.name,name:actual.name,sha256,size:actual.size};
      }
      if (request.type === 'select') {
        if (target.multiple || !Array.isArray(request.labels) || JSON.stringify(Array.from(target.options).map(text))!==JSON.stringify(request.labels)) fail('FIELD_CONTRACT');
        const options=Array.from(target.options).filter(option=>text(option)===request.value);
        if (options.length!==1 || options[0].disabled || options[0].parentElement?.disabled) fail('OPTION_MISMATCH');
        nativeSet(target,'selectedIndex',Array.from(target.options).indexOf(options[0]));
      } else if (request.type === 'checkbox') {
        if (!['Yes','No'].includes(request.value)) fail('OPTION_MISMATCH');
        nativeSet(target,'checked',request.value==='Yes');
      } else {
        if (!['text','textarea','email','tel','url','search','number','date','month','time','datetime-local','week','color','range'].includes(request.type) || typeof request.value!=='string') fail('ROOT_ACTION_UNSUPPORTED');
        if (conditional) {
          if (constrained) {
            const packet=request.expected_text_limit, limit=packet?.maxlength;
            if (!packet || typeof packet!=='object' || Array.isArray(packet) ||
                Object.keys(packet).length!==2 || !Object.hasOwn(packet,'version') || packet.version!==1 || !Object.hasOwn(packet,'maxlength') ||
                !limit || typeof limit!=='object' || Array.isArray(limit) || Object.keys(limit).length!==3 ||
                !['present','raw','property'].every(key=>Object.hasOwn(limit,key)) || typeof limit.present!=='boolean' ||
                (limit.present ? typeof limit.raw!=='string' : limit.raw!==null) || !Number.isSafeInteger(limit.property)) fail('FIELD_CONTRACT');
            const actual=dom.textLimit(target).maxlength;
            if (actual.present!==limit.present || actual.raw!==limit.raw || actual.property!==limit.property) fail('TEXT_LIMIT_CHANGED');
          }
          if (target.value!==request.expected_value) fail('FIELD_NOT_EMPTY');
          conditionalWriteStarted = true;
        }
        nativeSet(target,'value',request.value);
      }
      emit(target); retained();
      value=request.type==='checkbox'?(target.checked?'Yes':'No'):request.type==='select'?text(target.selectedOptions[0]):target.value;
      if (value!==request.value) fail('READBACK_MISMATCH');
    }
    return {verified:true,locator:request.locator,type:request.type,value};
  } catch(error) {
    return {verified:false,code:conditionalWriteStarted && (error.code==='FIELD_NOT_EMPTY' || constrained && error.code==='TEXT_LIMIT_CHANGED') ? 'ROOT_ACTION_FAILED' : error.code || 'ROOT_ACTION_FAILED'};
  }
}'''


def write_root_field(browser, field, value, kind=None, *, expected_value=_EXPECTED_VALUE_UNSET, expected_text_limit=_EXPECTED_VALUE_UNSET):
    """Write one freshly validated field; never retries an uncertain mutation.

    ``field.locator`` (or ``selector``) is CSS or {roots: [...], selector: ...}.
    Choice groups carry exact ``option_selectors`` keyed by visible labels.
    An explicit string ``expected_value`` adds a native text compare-and-set.
    It is data, not write authority; the public fill caller decides blankness.
    The caller must read the resulting contract again before further actions.
    """
    if not isinstance(field, dict) or personal_control(field):
        raise Refused('SENSITIVE_FIELD', 'The person handles authentication and explicitly configured human-only fields.')
    kind = kind or field.get('type', 'text')
    if field.get('type', 'text') != kind:
        raise Refused('FIELD_CONTRACT', 'The native field type changed before its write.')
    locator = field.get('locator') or field.get('selector')
    if not locator:
        raise Refused('ROOT_LOCATOR', 'A write needs an exact root locator.')
    payload = {'locator': locator, 'type': kind, 'value': value}
    if expected_value is not _EXPECTED_VALUE_UNSET:
        action=field.get('write')
        if (kind not in _TEXT_FILL_TYPES or not isinstance(action,dict) or action.get('command')!='fill' or action.get('option') or
                not isinstance(value,str) or not isinstance(expected_value,str)):
            raise Refused('FIELD_CONTRACT', 'Conditional writes need a native text fill and exact observed string value.')
        payload['expected_value']=expected_value
    if expected_text_limit is not _EXPECTED_VALUE_UNSET:
        packet=expected_text_limit
        limit=packet.get('maxlength') if isinstance(packet,dict) else None
        if (expected_value is _EXPECTED_VALUE_UNSET or not isinstance(packet,dict) or set(packet)!={'version','maxlength'} or
                type(packet['version']) is not int or packet['version']!=1 or
                not isinstance(limit,dict) or set(limit)!={'present','raw','property'} or type(limit['present']) is not bool or
                (not isinstance(limit['raw'],str) if limit['present'] else limit['raw'] is not None) or
                type(limit['property']) is not int or abs(limit['property'])>9007199254740991):
            raise Refused('FIELD_CONTRACT','Use the exact typed native text-limit packet with a conditional text write.')
        if 'text_limit' not in field:
            raise Refused('FIELD_CONTRACT','The current native field has no text-limit observation.')
        try:
            matches=json.dumps(field['text_limit'],sort_keys=True,allow_nan=False)==json.dumps(packet,sort_keys=True,allow_nan=False)
        except (TypeError,ValueError):
            raise Refused('FIELD_CONTRACT','The native text-limit observation is malformed.') from None
        if not matches:
            raise Refused('TEXT_LIMIT_CHANGED','The native text-limit observation changed before dispatch; no write was dispatched.')
        payload['expected_text_limit']=packet
    if kind in ('radio', 'multiselect'):
        options = field.get('option_selectors')
        if not isinstance(options, dict) or list(options) != field.get('options'):
            raise Refused('FIELD_CONTRACT', 'Choice controls need exact recorded option locators.')
        payload['options'] = options
        if kind == 'multiselect':
            from field_policy import multiselect_value
            normalized = multiselect_value(value, field['options'])
            payload['value'] = normalized.split('; ') if normalized else []
    if kind == 'select':
        payload['labels'] = field.get('options')
    if kind == 'file':
        try:
            path = Path(value).expanduser().resolve()
            data = path.read_bytes()
        except (OSError, TypeError, ValueError) as error:
            raise Refused('UPLOAD_REQUIRED', 'The explicitly chosen local attachment cannot be read.') from error
        payload['value'] = path.name
        payload['file'] = {'name': path.name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                           'mime': mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
                           'base64': base64.b64encode(data).decode('ascii')}
    # Resolution failures also produce typed receipts; no exception may echo bytes.
    expression = '(async () => {try {const dom=(' + root_source() + ')(document);return await (' + _ACTION + ')(dom,' + json.dumps(payload) + ");} catch(error) {return {verified:false,code:error.code || 'ROOT_ACTION_FAILED'};}})()"
    try:
        receipt = browser._command('eval', expression)
    except Refused as error:
        # A transport exception cannot certify the conditional action's zero-setter ACK.
        code = ('ROOT_ACTION_FAILED' if expected_value is not _EXPECTED_VALUE_UNSET and error.code == 'FIELD_NOT_EMPTY' or
                expected_text_limit is not _EXPECTED_VALUE_UNSET and error.code == 'TEXT_LIMIT_CHANGED' else error.code)
        raise Refused(code, 'OpenCLI refused the native field action; no action was retried.') from None
    except Exception:
        # Dependency exception messages can contain argv, including file bytes.
        raise Refused('ROOT_ACTION_FAILED', 'OpenCLI returned no verified native field action; no action was retried.') from None
    if not isinstance(receipt, dict) or receipt.get('verified') is not True or 'code' in receipt:
        if (not isinstance(receipt,dict) or set(receipt)!={'verified','code'} or
                receipt['verified'] is not False or not isinstance(receipt['code'],str)):
            raise Refused('ROOT_ACTION_FAILED','OpenCLI returned no closed negative native action receipt; no action was retried.')
        code = receipt['code']
        allowed = {'SENSITIVE_FIELD','FIELD_CONTRACT','FIELD_UNAVAILABLE','ROOT_ACTION_UNSUPPORTED','ROOT_LOCATOR',
                   'ROOT_AMBIGUOUS','ROOT_INACCESSIBLE','OPTION_MISMATCH','READBACK_MISMATCH','UPLOAD_RECEIPT'}
        if expected_value is not _EXPECTED_VALUE_UNSET:allowed.add('FIELD_NOT_EMPTY')
        if expected_text_limit is not _EXPECTED_VALUE_UNSET:allowed.add('TEXT_LIMIT_CHANGED')
        raise Refused(code if code in allowed else 'ROOT_ACTION_FAILED', 'The selected native field did not produce a verified write receipt; no action was retried.')
    if receipt.get('locator') != locator or receipt.get('type') != kind:
        raise Refused('READBACK_MISMATCH', 'The write receipt described a different native field.')
    if kind == 'file':
        if any(receipt.get(key) != payload['file'][key] for key in ('name','size','sha256')) or receipt.get('value') != payload['file']['name']:
            raise Refused('UPLOAD_RECEIPT', 'The browser attachment did not match the chosen filename and bytes.')
    elif receipt.get('value') != ('; '.join(payload['value']) if kind == 'multiselect' else value):
        raise Refused('READBACK_MISMATCH', 'The selected native field did not retain the chosen value.')
    return receipt


class RootActionsMixin:
    def _root_write(self, field, value, kind=None):
        return write_root_field(self, field, value, kind)
