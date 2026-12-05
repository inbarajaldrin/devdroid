"""Structured helpers through native DOM reads and the stock local command parser."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
import json
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, write_json
from structured_fields import act_repeater, date_parts, write_date_parts
from test_form_reader import reader


HERE = Path(__file__).parent
DISCOVER = (HERE / 'structured-page.js').read_text()
RECORDED = (HERE / 'fixtures/recorded-structured-fields.html').read_text()


def adapter(proofs=None, stopped=None):
    """Test composition only; production reader/submit integration belongs to core."""
    return '''(async () => {
      const core=await CORE;
      const all=(css,scope=document)=>Array.from(scope.querySelectorAll(css));
      const visible=el=>{for(let n=el;n;n=n.parentElement){const s=getComputedStyle(n);if(s.display==='none' || s.visibility==='hidden' || Number(s.opacity)===0)return false;}return !!el.getClientRects().length;};
      const selector=el=>el.id?'#'+CSS.escape(el.id):core.fields.find(f=>document.querySelector(f.selector)===el)?.selector;
      const label=el=>el.getAttribute('aria-label') || Array.from(el.labels || []).map(l=>l.textContent).join(' ').trim() || el.textContent.trim();
      const discovered=(DISCOVER)({queryAll:all,visible,selector,label,humanOnly:el=>STOPS.includes(el.id)});
      const consumed=new Set(discovered.handled);
      for(const field of discovered.fields){
        const parts=field.write.parts.map(p=>core.fields.find(f=>f.selector===p.selector));
        field.human_only ||= parts.some(p=>p?.human_only);
      }
      for(const repeater of discovered.repeaters){
        for(const control of [repeater.add_control,...repeater.entries.map(e=>e.save_control)].filter(Boolean)){
          const proof=PROOFS[control.selector];
          if(proof)Object.assign(control,proof);
        }
      }
      const fields=[...core.fields.filter(f=>!consumed.has(document.querySelector(f.selector))),...discovered.fields];
      const repeated=new Set(fields.filter(f=>fields.filter(other=>f.name===other.name).length>1).map(f=>f.name));
      for(const field of fields)if(repeated.has(field.name) && field.section)field.name=field.section+' / '+field.name;
      return {...core,safety_fields:core.fields,fields,repeaters:discovered.repeaters,
        handled_selectors:discovered.handled.map(selector)};
    })'''.replace('CORE', (HERE / 'form-page.js').read_text().strip()).replace('DISCOVER', DISCOVER).replace('STOPS', json.dumps(stopped or [])).replace('PROOFS', json.dumps(proofs or {}))


def read_structured(reader, html, **kwargs):
    reader(html)
    return reader.command('eval', adapter(**kwargs) + '()')


def open_structured(reader, tmp_path, monkeypatch, html, **kwargs):
    reader(html)
    entry = tmp_path / 'sign-in.mjs'
    entry.write_text('// synthetic sign-in proof supplied by the local fixture runner')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    settings = {'live_browser_writes': 'Enabled', 'account': 'synthetic'}
    write_json(tmp_path / 'settings.json', settings)
    calls = []
    def runner(argv):
        calls.append(argv)
        return reader.runner(argv)
    browser = OpenCLIBrowser(settings, root=tmp_path, runner=runner)
    monkeypatch.setattr(browser, '_reader', lambda:adapter(**kwargs))
    browser.open(reader.url, 'synthetic', 'example', 'owned-structured')
    return browser, calls


def field(day=False):
    parts = [{'unit': u, 'selector': '#' + u, 'command': 'fill'} for u in ('month', 'day', 'year') if day or u != 'day']
    return {'name': 'From', 'type': 'date-parts', 'selector': '#date', 'write': {'command': 'date-parts', 'parts': parts}, 'compare': {'mode': 'exact'}}


def current_date(browser):
    f = next(f for f in browser.read()['fields'] if f['type'] == 'date-parts')
    return browser._field(f['name'])


@pytest.mark.parametrize('value,day', [('2023-02-29', True), ('1900-02-29', True), ('0000-01', False), ('2024-13', False), ('2024-00', False), ('2024-2', False), ('2024', False), ('', False), ('2024-02-30', True), ('2024-02', True), ('2024-02-01', False)])
def test_complete_invalid_dates_never_reach_any_browser_command(value, day):
    class NoBrowser:
        def __getattr__(self, name):
            pytest.fail('Invalid dates must be refused before browser access: ' + name)
    with pytest.raises(Refused) as error:
        write_date_parts(NoBrowser(), field(day), value)
    assert error.value.code == 'DATE_VALUE'


@pytest.mark.parametrize('change', ['duplicate', 'missing', 'command', 'comparison', 'human'])
def test_date_contract_validates_every_part_before_writing(change):
    f = field(True)
    if change == 'duplicate':f['write']['parts'][1]['selector'] = '#month'
    if change == 'missing':f['write']['parts'][0]['unit'] = 'hour'
    if change == 'command':f['write']['parts'][2]['command'] = 'eval'
    if change == 'comparison':f['compare'] = {'mode': 'digits'}
    if change == 'human':f['write']['parts'][2]['human_only'] = True
    with pytest.raises(Refused):date_parts(f, '2024-02-29')


def test_calendar_dates_keep_exact_canonical_parts():
    assert date_parts(field(True), '2000-02-29') == [('fill', '#month', '02'), ('fill', '#day', '29'), ('fill', '#year', '2000')]


def test_discovery_retains_unrelated_native_inputs_and_year_only_pairs(reader):
    page = read_structured(reader, RECORDED)
    dates = [f for f in page['fields'] if f['type'] == 'date-parts']
    assert len(dates) == 1 and dates[0]['value'] == '2020-02'
    assert dates[0]['required'] and dates[0]['compare'] == {'mode': 'exact'}
    assert page['handled_selectors'] == ['#start-month', '#start-year']
    assert {'#title', '#school', '#education-from', '#education-to'} <= {f['selector'] for f in page['fields']}
    assert len(page['repeaters']) == 2
    assert all(r['add_control']['non_submitting'] is False and not r['add_control']['evidence'] for r in page['repeaters'])


@pytest.mark.parametrize('replacement', [
    ('aria-label="Year"', 'aria-label="Month"'),
    ('<input id="start-year"', '<input id="other"><input id="start-year"'),
    ('<legend>From</legend>', ''),
    ('id="start-year"', 'id="start-year" style="display:none"'),
])
def test_ambiguous_dates_consume_no_native_fields(reader, replacement):
    page = read_structured(reader, RECORDED.replace(*replacement))
    assert not page['handled_selectors']
    assert not any(f['type'] == 'date-parts' for f in page['fields'])


@pytest.mark.parametrize('change', ['part', 'context', 'persisted'])
def test_date_human_stops_propagate_from_parts_context_and_native_policy(reader, change):
    html = RECORDED
    if change == 'part':html = html.replace('aria-label="Year" placeholder="YYYY" required', 'aria-label="Year" autocomplete="one-time-code" placeholder="YYYY" required')
    if change == 'context':html = html.replace('<legend>From</legend>', '<legend>Declaration date</legend>')
    page = read_structured(reader, html, stopped=['start-year'] if change == 'persisted' else [])
    assert next(f for f in page['fields'] if f['type'] == 'date-parts')['human_only']
    with pytest.raises(Refused):OpenCLIBrowser._safe(page)


def test_invalid_partial_readback_is_distinct_from_an_empty_date(reader):
    page = read_structured(reader, RECORDED.replace('required value="2020"', 'required value=""'))
    f = next(f for f in page['fields'] if f['type'] == 'date-parts')
    assert f['value'] is None and not f['date_parts_valid']


def test_date_writes_use_real_stock_commands_and_core_readback(reader, tmp_path, monkeypatch):
    browser, calls = open_structured(reader, tmp_path, monkeypatch, RECORDED)
    f = current_date(browser)
    write_date_parts(browser, f, '2024-11')
    assert current_date(browser)['value'] == '2024-11'
    writes = [c for c in calls if 'fill' in c or 'type' in c]
    assert len(writes) == 2
    assert all('fill' in c for c in writes)
    assert reader.command('eval', 'document.getElementById("title").value') == 'Test Engineer'
    assert not reader.posts


def test_three_part_numeric_dates_use_stock_type_and_detect_lost_value(reader, tmp_path, monkeypatch):
    html = RECORDED.replace('<input id="start-year"', '<input id="start-day" type="number" aria-label="Day" value="1"><input id="start-year"')
    browser, calls = open_structured(reader, tmp_path, monkeypatch, html)
    write_date_parts(browser, current_date(browser), '2024-02-09')
    assert current_date(browser)['value'] == '2024-02-09'
    assert any('type' in c and '#start-day' in c for c in calls)
    reader.command('eval', 'document.getElementById("start-year").addEventListener("input",()=>document.getElementById("start-month").value="01");true')
    with pytest.raises(Refused) as error:write_date_parts(browser, current_date(browser), '2024-02-09')
    assert error.value.code == 'READBACK_MISMATCH'


def test_changed_part_contract_stops_remaining_commands(reader, tmp_path, monkeypatch):
    browser, calls = open_structured(reader, tmp_path, monkeypatch, RECORDED)
    f = current_date(browser)
    reader.command('eval', 'document.getElementById("start-month").addEventListener("input",()=>document.getElementById("start-year").id="changed-year");true')
    with pytest.raises(Refused) as error:write_date_parts(browser, f, '2024-11')
    assert error.value.code == 'FIELD_CONTRACT'
    assert len([c for c in calls if 'fill' in c]) == 1


REPEATER = '''<h1>Application</h1><form id="application" onsubmit="event.preventDefault();window.submits++">
<section id="entries" aria-label="Education">
  <fieldset id="entry-one"><legend>Education 1</legend><label>School<input id="school-one" value="Example College"></label>
    <button id="save-one" type="button" onclick="window.saves++;this.disabled=true">Save</button></fieldset>
  <button id="add" type="button" onclick="window.adds++;const node=document.getElementById('template').content.cloneNode(true);this.before(node)">Add Another</button>
</section><button type="submit">Submit application</button></form>
<template id="template"><fieldset id="entry-two"><legend>Education 2</legend><label>School<input id="school-two"></label><button id="save-two" type="button" onclick="this.disabled=true">Save</button></fieldset></template>
<script>window.adds=0;window.saves=0;window.submits=0;</script>'''

PROOFS = {s: {'non_submitting': True, 'evidence': 'Local fixture handler only edits its education entry; no submission.'} for s in ('#add', '#save-one')}


def test_add_and_bounded_save_use_one_stock_click_then_settle(reader, tmp_path, monkeypatch):
    browser, calls = open_structured(reader, tmp_path, monkeypatch, REPEATER, proofs=PROOFS)
    after = act_repeater(browser, browser.read()['repeaters'][0], 'add')
    assert len(after['repeaters'][0]['entries']) == 2
    after = act_repeater(browser, after['repeaters'][0], 'save', entry='#entry-one')
    assert not after['repeaters'][0]['entries'][0]['save_control']['enabled']
    assert reader.command('eval', '[window.adds,window.saves,window.submits]') == [1, 1, 0]
    assert len([c for c in calls if 'click' in c]) == 2
    assert not reader.posts


@pytest.mark.parametrize('unsafe', ['unproven', 'submit-type', 'wrong-entry', 'outer-save', 'changed', 'consent', 'forged-selector', 'forged-name'])
def test_repeater_refusals_never_click(reader, tmp_path, monkeypatch, unsafe):
    html = REPEATER
    proofs = deepcopy(PROOFS)
    if unsafe == 'unproven':proofs = {}
    if unsafe == 'submit-type':html = html.replace('id="save-one" type="button"', 'id="save-one" type="submit"')
    if unsafe == 'consent':proofs['#save-one']['name'] = 'Save consent'
    if unsafe == 'forged-selector':proofs['#save-one']['selector'] = '#add'
    if unsafe == 'forged-name':proofs['#save-one']['visible_name'] = 'Save entry'
    browser, calls = open_structured(reader, tmp_path, monkeypatch, html, proofs=proofs)
    repeater = browser.read()['repeaters'][0]
    if unsafe == 'changed':reader.command('eval', 'document.getElementById("save-one").textContent="Save changes";true')
    if unsafe == 'outer-save':reader.command('eval', 'document.querySelector("form").append(document.getElementById("save-one"));true')
    with pytest.raises(Refused):act_repeater(browser, repeater, 'save', entry='#missing' if unsafe == 'wrong-entry' else '#entry-one')
    assert not [c for c in calls if 'click' in c]
    assert reader.command('eval', 'window.submits') == 0


def test_add_without_one_new_entry_refuses_without_retry(reader, tmp_path, monkeypatch):
    html = REPEATER.replace("window.adds++;const node=document.getElementById('template').content.cloneNode(true);this.before(node)", 'window.adds++')
    browser, calls = open_structured(reader, tmp_path, monkeypatch, html, proofs=PROOFS)
    with pytest.raises(Refused) as error:act_repeater(browser, browser.read()['repeaters'][0], 'add')
    assert error.value.code == 'REPEATER_CONTRACT'
    assert reader.command('eval', 'window.adds') == 1
    assert len([c for c in calls if 'click' in c]) == 1


def test_save_without_completion_refuses_without_retry(reader, tmp_path, monkeypatch):
    html = REPEATER.replace('window.saves++;this.disabled=true', 'window.saves++')
    browser, calls = open_structured(reader, tmp_path, monkeypatch, html, proofs=PROOFS)
    with pytest.raises(Refused) as error:act_repeater(browser, browser.read()['repeaters'][0], 'save', entry='#entry-one')
    assert error.value.code == 'REPEATER_CONTRACT'
    assert reader.command('eval', 'window.saves') == 1
    assert len([c for c in calls if 'click' in c]) == 1


def test_save_cannot_report_success_after_altering_another_entry(reader, tmp_path, monkeypatch):
    html = REPEATER.replace('window.saves++;this.disabled=true', "window.saves++;this.disabled=true;document.getElementById('school-two').value='Changed'")
    browser, calls = open_structured(reader, tmp_path, monkeypatch, html, proofs=PROOFS)
    after = act_repeater(browser, browser.read()['repeaters'][0], 'add')
    with pytest.raises(Refused, match='outside its entry'):act_repeater(browser, after['repeaters'][0], 'save', entry='#entry-one')
    assert len([c for c in calls if 'click' in c]) == 2
    assert not reader.posts
