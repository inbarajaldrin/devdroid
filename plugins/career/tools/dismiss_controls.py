"""Dismiss one source-proven DOM surface in an already owned browser.

The caller journals the captured action before invoking this entrance. Reads
never cause a click. A lost click receipt is resolved only by observing the
captured surface hidden; the click is never repeated. No browser state, profile,
request, grant or workflow is created here. Rooted locators and JS dialogs are
not part of this DOM-only contract.
"""
from copy import deepcopy
import json
import math
import time
from urllib.parse import urlsplit

from field_policy import credential_control, personal_control
from runtime import Refused


def _refuse(code, message):
    raise Refused(code, message)


def _action(action):
    if not isinstance(action, dict) or type(action.get('version')) is not int or action['version'] != 1:
        _refuse('DISMISS_CONTRACT', 'Use a version 1 captured dismiss observation.')
    if any(not isinstance(action.get(key), str) or not action[key].strip() for key in ('id', 'url')):
        _refuse('DISMISS_CONTRACT', 'The dismiss observation needs its source identity and exact URL.')
    surface, control, completion = (action.get(key) for key in ('surface', 'control', 'completion'))
    if (not isinstance(surface, dict) or any(not isinstance(surface.get(key), str) for key in ('selector', 'tag', 'role', 'text')) or
            not surface['selector'].strip() or not surface['tag'].strip() or surface.get('visible') is not True):
        _refuse('DISMISS_CONTRACT', 'Capture an exact visible native surface before dismissing it.')
    if (not isinstance(control, dict) or not isinstance(control.get('selector'), str) or not control['selector'].strip() or
            control.get('tag') not in ('button', 'input') or control.get('type') != 'button' or
            control.get('enabled') is not True or control.get('non_submitting') is not True or
            not isinstance(control.get('evidence'), str) or not control['evidence'].strip() or
            any(not isinstance(control.get(key), str) or not control[key].strip() for key in ('name', 'visible_name', 'accessible_name')) or
            control.get('final') or control.get('submitting') or personal_control(dict(control,
                context=' '.join(str(control.get(key) or '') for key in ('context', 'accessible_name'))))):
        _refuse('DISMISS_CONTRACT', 'A dismiss needs an exact proven non-final native button; links are unsupported.')
    seconds = completion.get('timeout_seconds') if isinstance(completion, dict) else None
    if (not isinstance(completion, dict) or completion.get('visible') is not False or
            type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 60):
        _refuse('DISMISS_CONTRACT', 'Completion must explicitly observe the surface hidden within a bounded time.')
    return surface, control, float(seconds)


_PROBE = r'''(request => {
  const all=selector=>Array.from(document.querySelectorAll(selector));
  const one=selector=>{const nodes=all(selector);if(nodes.length>1)throw Error('DISMISS_AMBIGUOUS');return nodes[0] || null;};
  const text=el=>String(el?.innerText || el?.textContent || '').replace(/\s+/g,' ').trim();
  const shown=el=>{
    if(!el || !el.getClientRects().length)return false;
    for(let node=el;node;node=node.parentElement){const style=getComputedStyle(node);
      if(style.display==='none' || style.visibility==='hidden' || Number(style.opacity)===0 || node.hidden)return false;}
    return true;
  };
  const surface=one(request.surface_selector),control=one(request.control_selector);
  const forms=all('form').filter(shown),form=forms.length===1?forms[0]:null;
  const blockers=all('dialog,[aria-modal=true],[role=alertdialog]').filter(shown).filter(el=>!form || !el.contains(form));
  const fields=all('input:not([type=hidden]),select,textarea,[contenteditable=true]').filter(shown).map(el=>({
    type:el.type || el.tagName.toLowerCase(),autocomplete:el.autocomplete || '',
    name:[el.getAttribute('aria-label'),el.name,el.id,...Array.from(el.labels || []).map(text),
      ...(el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map(id=>text(document.getElementById(id)))].filter(Boolean).join(' '),
    context:[text(el.closest('fieldset')?.querySelector('legend')),el.parentElement?.getAttribute('aria-label')].filter(Boolean).join(' '),
    options:el.tagName==='SELECT'?Array.from(el.options).map(text):[]
  }));
  const controlText=control?.tagName==='INPUT'?(control.type==='button'?control.value || '':''):text(control);
  const accessible=control?.getAttribute('aria-label') || (control?.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map(id=>text(document.getElementById(id))).join(' ') || controlText;
  const blocking=request.blocking_selectors;
  const blockingMatches=Array.isArray(blocking) && blocking.length===1 && typeof blocking[0]==='string' &&
    !!surface && one(blocking[0])===surface;
  return {surface:surface?{selector:request.surface_selector,tag:surface.tagName.toLowerCase(),role:surface.getAttribute('role') || '',text:text(surface),visible:shown(surface)}:null,
    control:control?{selector:request.control_selector,name:controlText || accessible,tag:control.tagName.toLowerCase(),type:control.type || null,
      visible_name:controlText,
      accessible_name:accessible,
      enabled:!control.matches(':disabled') && control.getAttribute('aria-disabled')!=='true',
      visible:shown(control),contained:!!surface && surface!==control && surface.contains(control)}:null,
    other_blocking:blockers.some(el=>el!==surface),blocking_matches:blockingMatches,fields};
})'''


def observer_source():
    """Return shared, synchronous native DOM observation; it grants no action."""
    return _PROBE


def _owned(browser):
    state = browser.state
    keys = ('account', 'site', 'context', 'handle', 'tab', 'origin')
    if (not isinstance(state, dict) or state.get('guest_probe') or
            any(not isinstance(state.get(key), str) or not state[key] for key in keys)):
        _refuse('DISMISS_OWNED_BROWSER_REQUIRED', 'Attach an owned application context before dismissing a surface.')
    return {key: state[key] for key in keys}


def _observe(browser, action, identity, *, before=False):
    if _owned(browser) != identity:
        _refuse('IDENTITY_OR_PAGE', 'The owned browser changed during dismissal.')
    page = browser._raw_read()
    if not isinstance(page, dict) or page.get('url') != action['url']:
        _refuse('IDENTITY_OR_PAGE', 'The dismiss operation left its exact observed page.')
    actual_url, origin = urlsplit(page['url']), urlsplit(identity['origin'])
    if actual_url.scheme != 'https' or (actual_url.scheme, actual_url.netloc) != (origin.scheme, origin.netloc):
        _refuse('IDENTITY_OR_PAGE', 'The surface is outside the owned application origin.')
    if before and (page.get('ready') is not True or page.get('busy')):
        _refuse('DISMISS_OBSERVATION', 'The surface observation is not settled.')
    # Authentication and unaccounted controls remain stops even behind a banner.
    if page.get('challenge') or page.get('signed_out') or page.get('unreadable'):
        browser._safe(page)
    if page.get('confirmation'):
        _refuse('DISMISS_OBSERVATION', 'A confirmation page is not a dismissible application surface.')
    proof = browser._command('eval', observer_source() + '(' + json.dumps(dict(
        surface_selector=action['surface']['selector'], control_selector=action['control']['selector'],
        blocking_selectors=page.get('blocking_surfaces'))) + ')')
    if not isinstance(proof, dict) or not isinstance(proof.get('fields'), list):
        _refuse('DISMISS_OBSERVATION', 'The native surface observation returned no complete proof.')
    if any(not isinstance(field, dict) or credential_control(field) for field in proof['fields']):
        _refuse('SENSITIVE_FIELD', 'Authentication controls remain a stop while dismissing a surface.')
    if proof.get('other_blocking') is not False:
        _refuse('DISMISS_SURFACE', 'An unrelated blocking dialog remains visible.')
    surface = proof.get('surface')
    if surface is not None and (not isinstance(surface, dict) or
            any(surface.get(key) != action['surface'][key] for key in ('tag', 'role')) or
            type(surface.get('visible')) is not bool):
        _refuse('DISMISS_SURFACE', 'The native surface identity changed.')
    visible = surface is not None and surface['visible']
    if page.get('blocked'):
        if not visible or proof.get('blocking_matches') is not True:
            _refuse('DISMISS_SURFACE', 'Only this explicitly accounted blocking surface can be dismissed.')
        browser._safe(dict(page, blocked=False))
    else:
        browser._safe(page)
    if before and visible:
        controls = page.get('dismiss_controls')
        if not isinstance(controls, list):
            _refuse('DISMISS_CONTRACT', 'The reader supplied no fresh dismiss observations.')
        matched = [candidate for candidate in controls if isinstance(candidate, dict) and candidate.get('id') == action['id']]
        if len(matched) != 1 or matched[0] != action:
            _refuse('DISMISS_CONTRACT', 'The captured dismiss action changed before its click.')
        control = proof.get('control')
        if (surface.get('text') != action['surface']['text'] or not isinstance(control, dict) or
                any(control.get(key) != action['control'][key] for key in ('tag', 'type', 'enabled', 'visible_name', 'accessible_name')) or
                control.get('visible') is not True or control.get('contained') is not True):
            _refuse('DISMISS_CONTROL', 'The native button or its exact surface changed.')
    return page, visible


def dismiss(browser, action, *, allow_click=True):
    """Click once at most and return only after native hidden-surface observation.

    A reader need not retain removed DOM text: the captured action stays local.
    Completion is data, never approval or permission to perform another action.
    Set allow_click=False to reconcile a journaled uncertain action by reads only.
    Raised exceptions report whether the native click call was attempted; that
    flag never proves the click's effect or clears an earlier uncertain intent.
    """
    phase = {'attempted': False}
    try:
        return _dismiss(browser, action, allow_click=allow_click, phase=phase)
    except Exception as error:
        error.dismiss_click_attempted = phase['attempted']
        raise


def _dismiss(browser, action, *, allow_click, phase):
    if type(allow_click) is not bool:
        _refuse('DISMISS_CONTRACT', 'The click allowance must be an explicit boolean.')
    action = deepcopy(action)
    _, _, seconds = _action(action)
    identity = _owned(browser)
    page, visible = _observe(browser, action, identity, before=allow_click)
    if not visible and page.get('ready') is True and not page.get('busy'):
        return dict(ok=True, state='already-hidden', action_id=action['id'], page=page, click_receipt_lost=False)
    if not allow_click:
        _refuse('DISMISS_OUTCOME_UNCERTAIN', 'The captured surface is still visible or unsettled; no click was permitted.')
    interval = browser.timing('poll_seconds')
    if type(interval) not in (int, float) or not math.isfinite(interval) or interval <= 0:
        _refuse('DISMISS_CONTRACT', 'The read-only polling interval must be positive and finite.')
    browser.authorize_write()
    # Recheck source observation and native identity after the grant, before clicking.
    page, visible = _observe(browser, action, identity, before=True)
    if not visible:
        return dict(ok=True, state='already-hidden', action_id=action['id'], page=page, click_receipt_lost=False)
    lost = False
    phase['attempted'] = True
    try:
        browser._command('click', action['control']['selector'])
    except (Refused, OSError, TimeoutError):
        lost = True
    deadline = time.monotonic() + seconds
    while True:
        page, visible = _observe(browser, action, identity)
        if not visible and page.get('ready') is True and not page.get('busy'):
            return dict(ok=True, state='dismissed', action_id=action['id'], page=page, click_receipt_lost=lost)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _refuse('DISMISS_OUTCOME_UNCERTAIN', 'The surface did not become hidden; the click was not repeated.')
        time.sleep(min(interval, remaining))
