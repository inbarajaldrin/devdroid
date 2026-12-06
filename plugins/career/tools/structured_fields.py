"""Composite actions for the core browser; discovery never authorizes a click.

Call write_date_parts from OpenCLIBrowser.fill after its native safety checks.
Call act_repeater only with a freshly observed repeater carrying an explicit
non_submitting/evidence contract from the application's reviewed reader.
Both functions retain the browser's read, safety, stock command and settle paths.
"""
from copy import deepcopy
from datetime import date
import json
import re

from runtime import Refused


def date_parts(field, value):
    """Validate the complete value and action before returning any write arguments."""
    action = field.get('write') or {}
    if not isinstance(action, dict):
        raise Refused('FIELD_CONTRACT', 'The date must declare its native write action.')
    parts = action.get('parts')
    if (field.get('type') != 'date-parts' or action.get('command') != 'date-parts' or
            not isinstance(parts, list) or len(parts) not in (2, 3) or
            any(not isinstance(p, dict) for p in parts)):
        raise Refused('FIELD_CONTRACT', 'The date must declare all of its native parts.')
    units = [p.get('unit') for p in parts]
    if (any(u not in ('year', 'month', 'day') for u in units) or
            set(units) != ({'year', 'month'} if len(parts) == 2 else {'year', 'month', 'day'}) or
            any(p.get('command') not in ('fill', 'type') or not isinstance(p.get('selector'), str) or not p['selector'].strip() for p in parts) or
            len({p['selector'] for p in parts}) != len(parts) or field.get('compare') != {'mode': 'exact'}):
        raise Refused('FIELD_CONTRACT', 'The date parts need distinct selectors and exact comparison.')
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}' + (r'-\d{2}' if len(parts) == 3 else ''), value, re.ASCII):
        raise Refused('DATE_VALUE', 'Use a complete YYYY-MM or YYYY-MM-DD date matching the observed parts.')
    values = dict(zip(('year', 'month', 'day'), value.split('-')))
    try:
        date(int(values['year']), int(values['month']), int(values.get('day', '1')))
    except ValueError as error:
        raise Refused('DATE_VALUE', 'Choose a valid calendar date before writing any part.') from error
    from workflow import personal_control
    if personal_control(field) or any(personal_control(p) for p in parts):
        raise Refused('SENSITIVE_FIELD', 'The person must handle this date or one of its parts.')
    return [(p['command'], p['selector'], values[p['unit']]) for p in parts]


def _same_date(expected, actual):
    keys = ('name', 'type', 'selector', 'form', 'required', 'write', 'compare', 'context', 'section', 'human_only')
    if any(expected.get(k) != actual.get(k) for k in keys):
        raise Refused('FIELD_CONTRACT', 'The date contract changed before its write.')


def write_date_parts(browser, field, value):
    """Write once per part with fresh native checks; settle and compare exact readback."""
    field = deepcopy(field)
    commands = date_parts(field, value)
    for command, target, part_value in commands:
        current = browser._field(field['name'])
        _same_date(field, current)
        date_parts(current, value)
        browser._command(command, target, part_value)
    browser.wait_settled()
    actual = browser._field(field['name'])
    _same_date(field, actual)
    from field_policy import compare_value
    if not compare_value(actual.get('value'), value, field['compare']):
        raise Refused('READBACK_MISMATCH', 'The split date did not retain the complete chosen date.')


def _repeater(page, expected):
    matches = [r for r in page.get('repeaters', []) if r.get('selector') == expected.get('selector')]
    if len(matches) != 1 or matches[0] != expected:
        raise Refused('REPEATER_CONTRACT', 'The observed entry or its bounded controls changed.')
    return matches[0]


def _outside_fields(page, entry):
    owned = set((entry or {}).get('field_selectors', []))
    result = {}
    for source in ('fields', 'safety_fields'):
        for field in page.get(source, []):
            parts = (field.get('write') or {}).get('parts', [])
            if field.get('selector') in owned or any(p.get('selector') in owned for p in parts):
                continue
            result[(source, field.get('selector'))] = {k:field.get(k) for k in ('type', 'value', 'write', 'compare')}
    return result


def act_repeater(browser, repeater, action, *, entry=None):
    """Add one entry or Save one observed entry, never a final application action.

    A Save must disappear/disable within its retained entry after settling. Other
    completion shapes need an explicit reader contract before they are supported.
    """
    if action not in ('add', 'save'):
        raise Refused('REPEATER_CONTRACT', 'Choose one bounded Add or entry Save action.')
    repeater = deepcopy(repeater)
    before = browser.read()
    browser._safe(before)
    observed = _repeater(before, repeater)
    entries = observed.get('entries', [])
    selectors = [e.get('selector') for e in entries]
    if not selectors or not all(selectors) or len(set(selectors)) != len(selectors):
        raise Refused('REPEATER_CONTRACT', 'Entries must have unique observed selectors.')
    selected = None
    if action == 'save':
        matches = [e for e in entries if e.get('selector') == entry]
        if len(matches) != 1:
            raise Refused('REPEATER_CONTRACT', 'Save requires exactly one observed entry.')
        selected = matches[0]
        control = selected.get('save_control')
    else:
        if entry is not None:
            raise Refused('REPEATER_CONTRACT', 'Add belongs to its repeater, not an existing entry.')
        control = observed.get('add_control')
    if (not isinstance(control, dict) or control.get('non_submitting') is not True or
            not isinstance(control.get('evidence'), str) or not control['evidence'].strip() or
            control.get('enabled') is not True or not control.get('selector') or
            control.get('tag') not in ('button', 'input') or control.get('type') != 'button'):
        raise Refused('REPEATER_CONTRACT', 'A bounded action needs explicit non-submission evidence and a native button.')
    if ('form' not in control or control['form'] is not None and
            (not isinstance(control['form'], str) or not control['form'].strip())):
        raise Refused('REPEATER_CONTRACT', 'The control needs its observed form locator or explicit null.')
    from field_policy import personal_control
    if personal_control(control) or control.get('final') is True or control.get('submitting') is True:
        raise Refused('SENSITIVE_FIELD', 'Authentication, reserved and final controls require their own entrance.')
    # Validate and invoke in the same page task. A prior boolean reply never
    # authorizes a separate stock click on a subsequently changed control.
    payload = json.dumps({'action': action, 'scope': observed['selector'], 'entry': entry, 'control': control['selector'],
                          'form': control['form'], 'autocomplete': control.get('autocomplete') or '',
                          'tag': control['tag'], 'name': control.get('visible_name'),
                          'accessible': control.get('accessible_name', control.get('visible_name')),
                          'fields': (selected or {}).get('field_selectors', [])})
    expression = '''(p => {
      const one=s=>{const nodes=document.querySelectorAll(s);return nodes.length===1?nodes[0]:null;};
      const scope=one(p.scope),entry=p.entry?one(p.entry):scope,control=one(p.control);
      const form=p.form===null?null:one(p.form);
      const valid=()=>{
      if(!scope || !entry || !control || p.form!==null && (!form || !form.matches('form')) ||
        scope.ownerDocument!==document || entry.ownerDocument!==document || control.ownerDocument!==document ||
        p.entry && scope===entry || scope.matches('form,body,html') || entry.matches('form,body,html') ||
        !scope.contains(entry) || !entry.contains(control) || scope.closest('form')!==form ||
        entry.closest('form')!==form || control.closest('form')!==form || control.form!==form || control.hasAttribute('formaction'))return false;
      const visible=el=>{for(let n=el;n;n=n.parentElement){const s=getComputedStyle(n);if(n.disabled || n.hidden || n.inert ||
        n.getAttribute('aria-hidden')==='true' || n.getAttribute('aria-disabled')==='true' ||
        s.display==='none' || s.visibility==='hidden' || Number(s.opacity)===0)return false;}return !!el.getClientRects().length;};
      const text=(control.innerText || control.textContent || '').replace(/\\s+/g,' ').trim();
      if(control.tagName.toLowerCase()!==p.tag || text!==p.name || (control.getAttribute('aria-label') || text)!==p.accessible)return false;
      return control.matches('button[type=button],input[type=button]') && !control.matches(':disabled') && control.getAttribute('aria-disabled')!=='true' && visible(control) &&
        (control.getAttribute('autocomplete') || '')===p.autocomplete &&
        p.fields.every(s=>{const f=one(s);return f && f.ownerDocument===document && entry.contains(f) && f.closest('form')===form;});
      };
      const receipt={version:1,kind:'repeater',action:p.action,scope:p.scope,entry:p.entry,control:p.control};
      if(!valid())return {...receipt,invoked:false,code:'REPEATER_CONTRACT'};
      HTMLElement.prototype.click.call(control);
      return {...receipt,invoked:true};
    })(''' + payload + ')'
    browser.authorize_write()
    try:
        invoked = browser._command('eval', expression)
    except Exception as error:
        raise Refused('REPEATER_UNCERTAIN', 'The entry action has no verified invocation receipt; no action was retried.') from error
    expected = dict(version=1, kind='repeater', action=action, scope=observed['selector'], entry=entry, control=control['selector'])
    common = (isinstance(invoked, dict) and type(invoked.get('version')) is int and
              all(invoked.get(key) == value for key, value in expected.items()))
    if common and set(invoked) == set(expected) | {'invoked', 'code'} and invoked.get('invoked') is False and invoked.get('code') == 'REPEATER_CONTRACT':
        raise Refused('REPEATER_CONTRACT', 'The current native control refused the action before invocation.')
    if not (common and set(invoked) == set(expected) | {'invoked'} and invoked.get('invoked') is True):
        raise Refused('REPEATER_UNCERTAIN', 'The entry action returned no exact invocation receipt; no action was retried.')
    try:
        after = browser.wait_settled()
        browser._safe(after)
        if after.get('url') != before.get('url') or after.get('step') != before.get('step') or after.get('confirmation'):
            raise Refused('REPEATER_CONTRACT', 'The bounded action left the observed application step.')
        outside = _outside_fields(after, selected)
        if any(outside.get(key) != value for key, value in _outside_fields(before, selected).items()):
            raise Refused('REPEATER_CONTRACT', 'The bounded action changed a field outside its entry.')
        matches = [r for r in after.get('repeaters', []) if r.get('selector') == observed['selector'] and r.get('name') == observed.get('name')]
        if len(matches) != 1:
            raise Refused('REPEATER_CONTRACT', 'The repeater disappeared after its action.')
        current = matches[0].get('entries', [])
        untouched = [e for e in entries if e is not selected]
        if any(e not in current for e in untouched):
            raise Refused('REPEATER_CONTRACT', 'The action changed another observed entry.')
        if action == 'add':
            new = [e for e in current if e.get('selector') not in selectors]
            if len(current) != len(entries) + 1 or len(new) != 1:
                raise Refused('REPEATER_CONTRACT', 'Add did not produce exactly one new bounded entry; no click was retried.')
        else:
            saved = [e for e in current if e.get('selector') == entry]
            if len(current) != len(entries) or len(saved) != 1 or (saved[0].get('save_control') or {}).get('enabled'):
                raise Refused('REPEATER_CONTRACT', 'The entry Save has no settled completion observation; no click was retried.')
        return after
    except Exception as error:
        raise Refused('REPEATER_UNCERTAIN', 'The invoked entry action has no verified completion; no action was retried.') from error
