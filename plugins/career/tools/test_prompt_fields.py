"""Observed prompt bindings over synthetic recorded structures, using stock commands."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
import json
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from prompt_fields import choose_prompt_option, commit_prompt_search, verify_prompt_commit
from runtime import Refused, write_json
from test_form_reader import reader


HERE = Path(__file__).parent
SOURCE = (HERE / 'prompt-page.js').read_text()
HTML = (HERE / 'fixtures/recorded-prompt.html').read_text()
EXPECTED = {'key': 'robotics', 'label': 'Robotics'}
PROOF = 'Reviewed local handler changes only this prompt; it never submits the form.'


def adapter(core, *, evidence=True, stopped=None, ownership='', include_keys=True):
    # Source-specific DOM binding lives only in this fixture, never in the engine.
    return '''(async () => {
      const core=await CORE;
      const root=document.getElementById('prompt'),search=document.getElementById('search'),popup=document.getElementById('popup');
      const visible=el=>{for(let n=el;n;n=n.parentElement){const s=getComputedStyle(n);if(s.display==='none'||s.visibility==='hidden'||Number(s.opacity)===0)return false;}return !!el?.getClientRects().length;};
      const selector=el=>el.id?'#'+CSS.escape(el.id):core.fields.find(f=>document.querySelector(f.selector)===el)?.selector || el.tagName.toLowerCase()+'[data-key="'+el.dataset.key+'"]';
      const label=el=>el.getAttribute('aria-label') || el.textContent.trim();
      const result=(SOURCE)({root,search,popup,visible,selector,label,
        humanOnly:el=>STOPS.includes(el.id),ownershipEvidence:OWNERSHIP,
        chips:Array.from(root.querySelectorAll('[data-automation-id=selectedItem]')).map(element=>({element,key:KEYS?(element.dataset.key || null):null})),
        options:Array.from(popup?.querySelectorAll('[data-automation-id=promptLeafNode]') || []).map(element=>({element,key:KEYS?(element.dataset.key || null):null,kind:element.dataset.kind,non_submitting:EVIDENCE,evidence:EVIDENCE?PROOF:''})),
        path:JSON.parse(root.dataset.path).map(p=>({label:p.label,key:KEYS?p.key:null})),commit:{command:'keys',key:'Enter',search_selector:'#search',non_submitting:EVIDENCE,evidence:EVIDENCE?PROOF:''}});
      const consumed=new Set(result.handled);
      const handled=selector=>{const node=document.querySelector(selector);return node && consumed.has(node);};
      const unknown=(core.unknown || []).filter(item=>!handled(item.selector)).concat(result.unknown);
      const cleared=(core.unknown || []).filter(item=>handled(item.selector)).map(item=>item.reason);
      const unreadable=(core.unreadable || []).filter(reason=>!cleared.includes(reason)).concat(result.unknown.map(item=>item.reason));
      if(result.field)result.field.human_only ||= (core.safety_fields || core.fields).some(f=>handled(f.selector) && f.human_only);
      return {...core,safety_fields:core.safety_fields || core.fields,fields:[...core.fields.filter(f=>!handled(f.selector)),...(result.field?[result.field]:[])],unreadable,unknown,
        handled_selectors:result.handled.map(selector)};
    })'''.replace('CORE', core).replace('SOURCE', SOURCE).replace('STOPS', json.dumps(stopped or [])).replace('OWNERSHIP', json.dumps(ownership)).replace('EVIDENCE', json.dumps(evidence)).replace('PROOF', json.dumps(PROOF)).replace('KEYS', json.dumps(include_keys))


def read_prompt(reader, html=HTML, **kwargs):
    reader(html)
    return reader.command('eval', adapter(reader.source, **kwargs) + '()')


def open_prompt(reader, tmp_path, monkeypatch, html=HTML, **kwargs):
    reader(html)
    entry = tmp_path / 'sign-in.mjs'
    entry.write_text('// Local fixture supplies synthetic account proof')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    settings = {'live_browser_writes': 'Enabled', 'account': 'synthetic'}
    write_json(tmp_path / 'settings.json', settings)
    calls = []
    def runner(argv):
        calls.append(argv)
        return reader.runner(argv)
    browser = OpenCLIBrowser(settings, root=tmp_path, runner=runner)
    native = browser._reader()
    monkeypatch.setattr(browser, '_reader', lambda:adapter('(' + native + ')(true,{})', **kwargs))
    browser.open(reader.url, 'synthetic', 'example', 'owned-prompt')
    return browser, calls


def prompt(browser):
    return browser._field('Field of Study')


def mutations(calls):
    return [c for c in calls if 'browser' in c and any(verb in c for verb in ('click', 'fill', 'type', 'keys', 'uncheck', 'check'))]


def test_reader_separates_buffer_branch_chips_and_unrelated_native_answer(reader):
    page = read_prompt(reader)
    f = next(f for f in page['fields'] if f.get('choice', {}).get('prompt'))
    assert not page['unreadable'], page['unreadable']
    assert f['value'] == '' and f['options'] == []
    assert f['choice']['prompt']['chips'] == []
    assert f['choice_identity'] == []
    assert len(f['choice']['live']) == 1 and f['choice']['live'][0]['kind'] == 'branch'
    assert any(f['selector'] == '#unrelated' for f in page['fields'])
    assert '#search' in page['handled_selectors']
    reader.command('fill', '#search', 'Search buffer only')
    page = reader.command('eval', adapter(reader.source) + '()')
    f = next(f for f in page['fields'] if f.get('choice', {}).get('prompt'))
    assert f['value'] == '' and f['choice']['search'] == 'Search buffer only'


@pytest.mark.parametrize('broken', ['ownership', 'ownership-type', 'kind', 'duplicate', 'path'])
def test_ambiguous_bindings_refuse_without_consuming_native_controls(reader, broken):
    html = HTML
    if broken.startswith('ownership'):html = html.replace('aria-controls="popup"', '')
    if broken == 'kind':html = html.replace('data-kind="branch"', 'data-kind="unknown"')
    if broken == 'duplicate':html = html.replace('</div>\n<script>', '<div id="duplicate" data-automation-id="promptLeafNode" data-kind="leaf">Engineering</div></div>\n<script>')
    if broken == 'path':html = html.replace('data-path="[]"', 'data-path=\'[{}]\'')
    page = read_prompt(reader, html, ownership=False if broken == 'ownership-type' else '')
    assert not page['handled_selectors']
    assert page['unreadable']
    assert any(f['selector'] == '#search' for f in page['fields'])


@pytest.mark.parametrize('stopped', ['prompt', 'search', 'engineering'])
def test_native_human_stops_apply_to_every_prompt_part(reader, stopped):
    page = read_prompt(reader, stopped=[stopped])
    assert next(f for f in page['fields'] if f.get('choice', {}).get('prompt'))['human_only']
    with pytest.raises(Refused):OpenCLIBrowser._safe(page)


@pytest.mark.parametrize('include_keys', [True, False])
def test_exact_cascade_reinspects_branch_then_selects_leaf_with_real_stock_clicks(reader, tmp_path, monkeypatch, include_keys):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch, include_keys=include_keys)
    before = prompt(browser)
    after = choose_prompt_option(browser, before, before['choice']['live'][0])
    assert after['choice']['prompt']['path'] == [{'key': 'engineering' if include_keys else None, 'label': 'Engineering'}]
    assert after['value'] == ''
    assert after['choice']['live'][0]['label'] == 'Robotics'
    after = choose_prompt_option(browser, after, after['choice']['live'][0])
    assert after['choice']['prompt']['chips'] == [{**EXPECTED, 'key': 'robotics' if include_keys else None}] and after['value'] == 'Robotics'
    assert after['choice_identity'] == after['choice']['prompt']['chips']
    assert after['choice']['live'] == []
    assert reader.command('eval', '[window.promptClicks,window.submits]') == [2, 0]
    assert len(mutations(calls)) == 2
    assert reader.command('eval', 'document.getElementById("unrelated").value') == 'Synthetic fact'
    assert not reader.posts


def fill_buffer(browser, reader, mode='cascade'):
    reader.command('eval', 'document.getElementById("prompt").dataset.mode=' + json.dumps(mode) + ';true')
    browser._command('fill', '#search', 'robot')
    browser._command('click', '#search')


def test_explicit_commit_uses_one_enter_without_a_second_search_implementation(reader, tmp_path, monkeypatch):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch)
    fill_buffer(browser, reader)
    before = len(mutations(calls))
    actual = commit_prompt_search(browser, prompt(browser), EXPECTED)
    assert actual['value'] == 'Robotics' and not actual['choice']['search']
    assert len(mutations(calls)) == before + 1
    assert mutations(calls)[-1][mutations(calls)[-1].index('keys') + 1] == 'Enter'
    assert reader.command('eval', '[window.promptCommits,window.submits]') == [1, 0]
    assert not reader.posts


def test_core_search_commit_chip_is_verified_without_additional_actions(reader, tmp_path, monkeypatch):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch)
    before = prompt(browser)
    browser._command('fill', '#search', 'robot')
    browser._command('keys', 'Enter')
    writes = len(mutations(calls))
    actual = verify_prompt_commit(browser, before, EXPECTED)
    assert actual['choice']['prompt']['chips'] == [EXPECTED]
    assert actual['choice_identity'] == [EXPECTED]
    assert len(mutations(calls)) == writes
    assert reader.command('eval', '[window.promptClicks,window.promptCommits,window.submits]') == [0, 1, 0]


@pytest.mark.parametrize('problem', ['wrong', 'empty', 'key'])
def test_unexpected_commit_refuses_without_retry_or_compensating_delete(reader, tmp_path, monkeypatch, problem):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch)
    fill_buffer(browser, reader, problem)
    writes = len(mutations(calls))
    expected = {**EXPECTED, 'key': 'unapproved-key'} if problem == 'key' else EXPECTED
    with pytest.raises(Refused) as error:commit_prompt_search(browser, prompt(browser), expected)
    assert error.value.code == 'READBACK_MISMATCH'
    assert len(mutations(calls)) == writes + 1
    assert reader.command('eval', 'window.promptCommits') == 1


@pytest.mark.parametrize('problem', ['evidence', 'focus', 'empty', 'sensitive-answer'])
def test_unproven_or_unfocused_commit_never_presses_enter(reader, tmp_path, monkeypatch, problem):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch, evidence=problem != 'evidence')
    if problem != 'empty':fill_buffer(browser, reader)
    if problem == 'focus':reader.command('eval', 'document.getElementById("unrelated").focus();true')
    writes = len(mutations(calls))
    expected = {'label': 'Email verification code'} if problem == 'sensitive-answer' else EXPECTED
    with pytest.raises(Refused):commit_prompt_search(browser, prompt(browser), expected)
    assert len(mutations(calls)) == writes
    assert reader.command('eval', 'window.promptCommits') == 0


@pytest.mark.parametrize('problem', ['evidence', 'tampered-option', 'stale-field', 'submit-button'])
def test_unproven_stale_or_submit_like_options_never_click(reader, tmp_path, monkeypatch, problem):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch, evidence=problem != 'evidence')
    before = prompt(browser)
    option = deepcopy(before['choice']['live'][0])
    if problem == 'tampered-option':option['label'] = 'Another branch'
    if problem == 'stale-field':browser._command('fill', '#search', 'changed')
    if problem == 'submit-button':
        reader.command('eval', '''document.getElementById('engineering').outerHTML='<button type="submit" form="application" id="engineering" data-automation-id="promptLeafNode" data-kind="branch" data-key="engineering">Engineering</button>';true''')
        before = prompt(browser);option = before['choice']['live'][0]
    writes = len(mutations(calls))
    with pytest.raises(Refused):choose_prompt_option(browser, before, option)
    assert len(mutations(calls)) == writes
    assert reader.command('eval', 'window.submits') == 0


def test_branch_without_independently_observed_child_path_refuses_after_one_click(reader, tmp_path, monkeypatch):
    html = HTML.replace('root.dataset.path=JSON.stringify([{key:option.dataset.key,label:option.textContent}]);', '')
    browser, calls = open_prompt(reader, tmp_path, monkeypatch, html)
    f = prompt(browser)
    with pytest.raises(Refused) as error:choose_prompt_option(browser, f, f['choice']['live'][0])
    assert error.value.code == 'READBACK_MISMATCH'
    assert len(mutations(calls)) == 1


def test_automatic_chip_cannot_cross_same_origin_navigation(reader, tmp_path, monkeypatch):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch)
    before = prompt(browser)
    reader.command('eval', "addChip('robotics','Robotics');history.pushState({},'',location.pathname+'?changed');true")
    with pytest.raises(Refused):verify_prompt_commit(browser, before, EXPECTED)
    assert mutations(calls) == []


def test_missing_observation_does_not_mean_no_selected_chips(reader):
    reader(HTML)
    result = reader.command('eval', '(' + SOURCE + ')({root:document.getElementById("prompt"),selector:el=>"#"+el.id})')
    assert result['field'] is None and result['handled'] == [] and result['unknown']


def test_reviewed_popup_ownership_can_bind_an_opaque_source_structure(reader):
    page = read_prompt(reader, HTML.replace('aria-controls="popup"', ''), ownership=PROOF)
    assert not page['unreadable']
    assert next(f for f in page['fields'] if f.get('choice', {}).get('prompt'))['choice']['prompt']['ownership_evidence'] == PROOF


def test_composition_replaces_the_same_prompt_field_without_a_duplicate(reader):
    reader(HTML)
    twice = reader.command('eval', adapter(adapter(reader.source) + '()') + '()')
    assert len([f for f in twice['fields'] if f['selector'] == '#prompt']) == 1
    assert any(f['selector'] == '#unrelated' for f in twice['fields'])


def test_commit_preserves_every_previously_selected_chip(reader, tmp_path, monkeypatch):
    browser, calls = open_prompt(reader, tmp_path, monkeypatch)
    reader.command('eval', "addChip('systems','Systems');document.getElementById('popup').hidden=false;true")
    fill_buffer(browser, reader)
    actual = commit_prompt_search(browser, prompt(browser), EXPECTED)
    assert actual['choice']['prompt']['chips'] == [{'key': 'systems', 'label': 'Systems'}, EXPECTED]
    assert actual['choice_identity'] == actual['choice']['prompt']['chips']
    assert actual['value'] == 'Systems; Robotics'
    assert reader.command('eval', 'window.submits') == 0


def test_legal_prompt_choices_remain_fillable_without_clearing_explicit_stops(reader):
    html = HTML.replace('Field of Study', 'Certification selection').replace('Engineering', 'I agree to the terms')
    page = read_prompt(reader, html)
    field = next(f for f in page['fields'] if f.get('choice', {}).get('prompt'))
    assert not field['human_only'] and not field['choice']['live'][0]['human_only']
    stopped = read_prompt(reader, html, stopped=['engineering'])
    assert next(f for f in stopped['fields'] if f.get('choice', {}).get('prompt'))['human_only']


@pytest.mark.parametrize('hint', ['Email verification code', 'One-time code', 'Password'])
def test_authentication_prompt_names_and_options_still_stop(reader, hint):
    page = read_prompt(reader, HTML.replace('Engineering', hint))
    field = next(f for f in page['fields'] if f.get('choice', {}).get('prompt'))
    assert field['human_only'] and field['choice']['live'][0]['human_only']
