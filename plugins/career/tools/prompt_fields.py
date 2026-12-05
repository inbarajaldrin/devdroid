"""Exact prompt branches, chips and explicit commits; searching stays in core."""
from copy import deepcopy
import json
import re

from field_policy import personal_control
from runtime import Refused


def _identity(item):
    if (not isinstance(item, dict) or not isinstance(item.get('label'), str) or not item['label'].strip() or
            item.get('key') is not None and (not isinstance(item['key'], str) or not item['key'].strip())):
        raise Refused('PROMPT_CONTRACT', 'A prompt action needs an exact observed label and optional key.')
    if personal_control({'name':item['label']}):
        raise Refused('SENSITIVE_FIELD', 'Prompt personal actions belong to the person.')
    return {'key': item.get('key'), 'label': item['label']}


def _prompt(field):
    choice = field.get('choice') or {}
    prompt = choice.get('prompt')
    if (not isinstance(prompt, dict) or (field.get('write') or {}).get('command') != 'inspect-prompt' or
            field.get('compare') != {'mode': 'exact'} or not field.get('selector') or
            prompt.get('root_selector') != field['selector'] or not choice.get('search_selector') or
            not isinstance(prompt.get('page_url'), str) or not prompt['page_url'] or
            not isinstance(prompt.get('chips'), list) or not isinstance(prompt.get('path'), list) or
            field.get('choice_identity') != prompt['chips']):
        raise Refused('PROMPT_CONTRACT', 'Use one observed prompt with separate search and chip identities.')
    if personal_control(field) or any(personal_control({'name':o.get('label'), **o}) for o in choice.get('live', [])):
        raise Refused('SENSITIVE_FIELD', 'Prompt personal actions belong to the person.')
    for item in [*prompt['chips'], *prompt['path']]:
        _identity(item)
    return choice, prompt


def _same_owner(before, after):
    _prompt(after)
    keys = ('name', 'selector', 'form', 'type', 'write', 'compare', 'context', 'human_only', 'required')
    if (any(before.get(k) != after.get(k) for k in keys) or
            before['choice']['search_selector'] != after['choice']['search_selector'] or
            before['choice']['prompt'].get('page_url') != after['choice']['prompt'].get('page_url')):
        raise Refused('PROMPT_CONTRACT', 'The prompt owner or its native contract changed.')


def _fresh(browser, field):
    _prompt(field)
    current = browser._field(field['name'])
    _same_owner(field, current)
    if field['choice'] != current['choice'] or field.get('value') != current.get('value'):
        raise Refused('PROMPT_CONTRACT', 'Re-inspect the changed prompt before acting.')
    return current


def _evidence(action):
    if (action.get('non_submitting') is not True or not isinstance(action.get('evidence'), str) or
            not action['evidence'].strip()):
        raise Refused('PROMPT_CONTRACT', 'Prompt actions need explicit observed non-submission evidence.')


def _guard(browser, field, *, option=None):
    choice, prompt = _prompt(field)
    payload = {'root': field['selector'], 'search': choice['search_selector'], 'query': choice['search'],
               'popup': prompt['popup_selector'], 'ownership': prompt.get('ownership_evidence', ''), 'option': option}
    safe = browser._command('eval', '''(p=>{
      const one=s=>{if(!s)return null;const nodes=document.querySelectorAll(s);return nodes.length===1?nodes[0]:null;};
      const visible=el=>{for(let n=el;n;n=n.parentElement){const s=getComputedStyle(n);if(s.display==='none'||s.visibility==='hidden'||Number(s.opacity)===0)return false;}return !!el?.getClientRects().length;};
      const root=one(p.root),search=one(p.search),popup=one(p.popup);
      if(!root || root.matches('form,body,html') || !search || !root.contains(search) || !visible(search) || search.disabled || search.readOnly || search.value!==p.query)return false;
      if(!p.option)return search===document.activeElement && search.matches('input[type=text],input[type=search],input:not([type])');
      const option=one(p.option.selector);
      if(!popup || !visible(popup) || !(popup.id && (search.getAttribute('aria-controls')||'').split(/\\s+/).includes(popup.id)) && !p.ownership)return false;
      if(!option || !popup.contains(option) || !visible(option) || option.matches('a,input,select,textarea,button:not([type=button]),:disabled') || option.getAttribute('aria-disabled')==='true' || option.querySelector('a,input,select,textarea,button:not([type=button])'))return false;
      const text=(option.innerText||option.textContent||'').replace(/\\s+/g,' ').trim();
      return text===p.option.visible_name && (option.getAttribute('aria-label')||text)===p.option.accessible_name;
    })(''' + json.dumps(payload) + ')')
    if safe is not True:
        raise Refused('PROMPT_CONTRACT', 'The prompt action is not bounded to its observed DOM owner.')


def _settled(browser, before, page_before):
    after = browser.wait_settled()
    browser._safe(after)
    if after.get('url') != page_before.get('url') or after.get('step') != page_before.get('step') or after.get('confirmation'):
        raise Refused('IDENTITY_OR_PAGE', 'The prompt action left its observed application step.')
    actual = browser._field(before['name'])
    _same_owner(before, actual)
    return actual


def _exact_chip(before, after, expected):
    old = _prompt(before)[1]['chips']
    choice, prompt = _prompt(after)
    if prompt['chips'] != old + [expected] or choice.get('search') or after.get('value') != '; '.join(c['label'] for c in prompt['chips']):
        raise Refused('READBACK_MISMATCH', 'The prompt did not add exactly the approved chip and clear its search buffer.')


def verify_prompt_commit(browser, before, expected_chip):
    """Verify an automatic chip after core search; never type, click, or press Enter."""
    before = deepcopy(before)
    _prompt(before)
    expected = _identity(expected_chip)
    page = browser.read()
    browser._safe(page)
    actual = _settled(browser, before, page)
    _exact_chip(before, actual, expected)
    return actual


def commit_prompt_search(browser, field, expected_chip):
    """Commit only an already-filled, focused search under an explicit contract."""
    field = deepcopy(field)
    current = _fresh(browser, field)
    choice, prompt = _prompt(current)
    expected = _identity(expected_chip)
    commit = prompt.get('commit') or {}
    _evidence(commit)
    if (commit.get('command') != 'keys' or commit.get('key') != 'Enter' or
            commit.get('search_selector') != choice['search_selector'] or not choice.get('search')):
        raise Refused('PROMPT_CONTRACT', 'Only an observed Enter commit of this nonempty search is supported.')
    page = browser.read()
    browser._safe(page)
    _guard(browser, current)
    browser._command('keys', 'Enter')
    actual = _settled(browser, current, page)
    _exact_chip(current, actual, expected)
    return actual


def choose_prompt_option(browser, field, option):
    """Click one exact observed branch or leaf; re-inspection follows each branch."""
    field, option = deepcopy(field), deepcopy(option)
    current = _fresh(browser, field)
    choice, prompt = _prompt(current)
    expected = _identity(option)
    matches = [o for o in choice.get('live', []) if o == option]
    if (len(matches) != 1 or option.get('kind') not in ('branch', 'leaf') or
            option.get('parent') != prompt['path'] or option.get('enabled') is not True or
            not choice.get('ready') or choice.get('loading')):
        raise Refused('PROMPT_CONTRACT', 'Choose one enabled exact option from the current branch.')
    _evidence(option)
    if personal_control({'name':option['label'], **option}) or re.search(r'\b(?:submit|apply|send|finish|finali[sz]e)\b', ' '.join(str(option.get(k) or '') for k in ('label','visible_name','accessible_name')), re.I):
        raise Refused('SENSITIVE_FIELD', 'Account, legal and final application actions are not prompt choices.')
    page = browser.read()
    browser._safe(page)
    _guard(browser, current, option=option)
    browser._command('click', option['selector'])
    actual = _settled(browser, current, page)
    after_choice, after_prompt = _prompt(actual)
    if option['kind'] == 'branch':
        if (after_prompt['chips'] != prompt['chips'] or actual.get('value') != current.get('value') or
                after_prompt['path'] != prompt['path'] + [expected] or not after_choice.get('ready') or after_choice.get('loading')):
            raise Refused('READBACK_MISMATCH', 'The branch did not expose its observed child path without selecting a chip.')
    else:
        _exact_chip(current, actual, expected)
    return actual
