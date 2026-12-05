"""Legacy observations normalized through the real core on disposable local Chrome."""
if __package__:
    from . import environment
else:
    import environment

import hashlib
import json
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, write_json
from site_adapters import OPENCLI_VERSION, normalizer_source
from test_form_reader import reader


HERE = Path(__file__).parent
FIXTURES = HERE / 'fixtures/site-state'


def normalizer():
    return normalizer_source()


def extension(platform, *, bindings='null', alter=''):
    form = json.loads((FIXTURES / 'form.json').read_text())
    if platform in ('ashby', 'greenhouse'):
        prelude = form['BASE'] + form['DEFAULT_SITE_JS']
        state = '() => ({})'
        fields = form['FIELDS']
    else:
        source = json.loads((FIXTURES / (platform + '.json')).read_text())
        prelude = source.get('PRELUDE', form['BASE']) + source.get('LEVER_JS', '')
        state = source.get('STATE', '() => {' + source['FIELDS'] + '}')
        fields = source.get('FIELDS', '() => []') if platform != 'smartrecruiters' else '() => []'
    return '''(async (hashes,catalog,core) => {
      PRELUDE
      const observation={platform:PLATFORM,state:(STATE)(),fields:(FIELDS)()};
      if(PLATFORM==='smartrecruiters')delete observation.fields;
      const bindings=BINDINGS;if(bindings)observation.prompt_bindings=bindings;
      ALTER
      return (NORMALIZER)(core,observation);
    })'''.replace('PRELUDE', prelude).replace('PLATFORM', json.dumps(platform)).replace('STATE', state).replace('FIELDS', fields).replace('BINDINGS', bindings).replace('ALTER', alter).replace('NORMALIZER', normalizer())


def open_browser(reader, tmp_path, monkeypatch, html, source):
    reader(html)
    entry = tmp_path / 'sign-in.mjs'
    entry.write_text('// Synthetic proof supplied by the fixture runner.')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    settings = {'live_browser_writes': 'Enabled', 'account': 'synthetic'}
    write_json(tmp_path / 'settings.json', settings)
    home = tmp_path / 'home'
    monkeypatch.setattr(Path, 'home', lambda: home)
    adapter = home / '.opencli/clis/fixture'
    adapter.mkdir(parents=True)
    (adapter / 'reader.js').write_text(source)
    write_json(adapter / 'career.json', dict(version=1, opencli=OPENCLI_VERSION, site='fixture',
        platform=dict(version=1,
            commands={name: dict(name=name, help=name + ' on the isolated local fixture')
                      for name in ('form', 'formfill', 'submit')},
            reader=dict(path='reader.js', sha256=hashlib.sha256(source.encode()).hexdigest()))))
    write_json(tmp_path / 'data/postings/fixture.json', {'id': 'fixture', 'adapter': 'fixture'})
    browser = OpenCLIBrowser(settings, root=tmp_path, runner=reader.runner)
    browser.posting_id = 'fixture'
    page = browser.open(reader.url, 'synthetic', 'fixture', 'owned-site-state')
    assert 'site_state' in page, 'The browser must read through the installed OpenCLI descriptor'
    return browser


NATIVE_HTML = '''<h1>Application</h1><form id="application-form">
  <li class="application-question"><label class="application-label" for="name">Name</label><input id="name" name="name"></li>
  <label for="extra">Additional answer</label><input id="extra" name="extra">
  <label for="remote">Work remotely?</label><select id="remote" name="remote"><option value="">Choose</option><option>Yes</option><option>No</option></select>
  <button type="submit" id="btn-submit">Submit application</button></form>'''


@pytest.mark.parametrize('platform', ['lever', 'ashby', 'greenhouse'])
def test_native_contracts_fill_compare_and_preflight_without_losing_other_fields(platform, reader, tmp_path, monkeypatch):
    browser = open_browser(reader, tmp_path, monkeypatch, NATIVE_HTML, extension(platform))
    page = browser.read()
    assert not page['unreadable'], page['unreadable']
    assert {field['name'] for field in page['fields']} == {'Name', 'Additional answer', 'Work remotely?'}
    assert next(field for field in page['fields'] if field['name'] == 'Work remotely?')['write'] == {'command': 'select'}
    browser.fill('Name', 'Fixture Person', 'text')
    browser.fill('Additional answer', 'Synthetic answer', 'text')
    browser.fill('Work remotely?', 'Yes', 'select')
    after = browser.read()
    rows = [{**field, 'options': field.get('options', []), 'human_completed': False, 'missing': False} for field in after['fields']]
    assert browser.preflight_submit('Submit application', approved=(rows, None, after['url'], after))['career_preflight']
    reader.command('eval', 'document.getElementById("extra").value="Changed";true')
    with pytest.raises(Refused):
        browser.preflight_submit('Submit application', approved=(rows, None, after['url'], after))
    assert not reader.posts


DATE_HTML = '''<h1>Application</h1><form><section aria-label="Experience" id="experience">
  <fieldset id="entry"><legend>Experience 1</legend>
  <div data-automation-id="formField-startDate" id="date"><label>Start date *</label>
    <div><input id="month" data-automation-id="dateSectionMonth-input" aria-label="Date section" required>
    DAY
    <input id="year" data-automation-id="dateSectionYear-input" aria-label="Date section" required></div>
  </div></fieldset><button type="button">Add Another</button></section>
  <label>Unrelated answer<input id="extra"></label><button type="submit">Submit application</button></form>'''


@pytest.mark.parametrize('day', [False, True])
def test_workday_legacy_date_refs_use_shared_calendar_writer_and_preflight(day, reader, tmp_path, monkeypatch):
    html = DATE_HTML.replace('DAY', '<input id="day" data-automation-id="dateSectionDay-input" aria-label="Date section">' if day else '')
    browser = open_browser(reader, tmp_path, monkeypatch, html, extension('workday'))
    page = browser.read()
    assert not page['unreadable'], page['unreadable']
    field = next(field for field in page['fields'] if field['name'] == 'Start date')
    assert field['type'] == 'date-parts' and field['required'] and field['compare'] == {'mode': 'exact'}
    assert {part['unit'] for part in field['write']['parts']} == ({'month','year','day'} if day else {'month','year'})
    assert all(isinstance(part['selector'], str) for part in field['write']['parts'])
    assert any(item['selector'] == '#month' and item['field'] == 'Start date' for item in page['handled_selectors'])
    assert any(field['name'] == 'Unrelated answer' for field in page['fields'])
    assert page['repeaters'][0]['name'] == 'Experience'
    assert not page['repeaters'][0]['add_control']['non_submitting']
    before = reader.command('eval', '[month.value,year.value]')
    with pytest.raises(Refused): browser.fill('Start date', '2023-02-29' if day else '2023-13', 'date-parts')
    assert reader.command('eval', '[month.value,year.value]') == before
    expected = '2024-02-29' if day else '2024-02'
    browser.fill('Start date', expected, 'date-parts')
    after = browser.read()
    assert next(field for field in after['fields'] if field['name'] == 'Start date')['value'] == expected
    rows = [{**field, 'options': field.get('options', []), 'human_completed': False, 'missing': False} for field in after['fields']]
    assert browser.preflight_submit('Submit application', approved=(rows, None, after['url'], after))['career_preflight']
    reader.command('eval', 'year.value="2025";true')
    with pytest.raises(Refused): browser.preflight_submit('Submit application', approved=(rows, None, after['url'], after))
    assert not reader.posts


def test_smartrecruiters_keeps_real_root_paths_with_duplicate_shadow_ids(reader, tmp_path, monkeypatch):
    html = '''<h1>Application</h1><form>
      <spl-input id="first-name-input"></spl-input><spl-input id="last-name-input"></spl-input>
      <label>Additional answer<input id="extra"></label><button>Submit application</button></form>
      <script>for(const [id,label] of [['first-name-input','Given name'],['last-name-input','Family name']]){
      document.getElementById(id).attachShadow({mode:'open'}).innerHTML='<label for="name">'+label+'</label><input id="name" required>';}</script>'''
    browser = open_browser(reader, tmp_path, monkeypatch, html, extension('smartrecruiters'))
    page = browser.read()
    assert not page['unreadable'], page['unreadable']
    fields = {field['name']: field for field in page['fields']}
    assert fields['Given name']['selector'] != fields['Family name']['selector']
    assert len(fields['Given name']['selector']['roots']) == 1
    browser.fill('Given name', 'Fixture', 'text')
    browser.fill('Family name', 'Person', 'text')
    after = browser.read()
    assert {field['name']: field['value'] for field in after['fields']} == {'Given name':'Fixture','Family name':'Person','Additional answer':''}
    rows = [{**field, 'options': field.get('options', []), 'human_completed': False, 'missing': False} for field in after['fields']]
    assert browser.preflight_submit('Submit application', approved=(rows, None, after['url'], after))['career_preflight']
    assert not reader.posts


def test_workday_indexed_date_refs_keep_repeated_sections_and_handled_aliases(reader, tmp_path, monkeypatch):
    entry = '''<fieldset id="entry-N"><legend>Experience N</legend>
      <div data-automation-id="formField-startDate"><label>Start date *</label>
        <input data-automation-id="dateSectionMonth-input" aria-label="Date section">
        <input data-automation-id="dateSectionYear-input" aria-label="Date section">
      </div></fieldset>'''
    html = '<h1>Application</h1><form>' + entry.replace('N','1') + entry.replace('N','2') + '<button>Submit application</button></form>'
    browser = open_browser(reader, tmp_path, monkeypatch, html, extension('workday'))
    page = browser.read()
    assert not page['unreadable'], page['unreadable']
    assert {field['name'] for field in page['fields']} == {'Experience 1 / Start date','Experience 2 / Start date'}
    assert {item['field'] for item in page['handled_selectors']} == {field['name'] for field in page['fields']}
    assert [row['refs']['year']['nth'] for row in page['site_fields']] == [0,1]
    browser.fill('Experience 1 / Start date', '2020-02', 'date-parts')
    browser.fill('Experience 2 / Start date', '2024-03', 'date-parts')
    assert {field['name']:field['value'] for field in browser.read()['fields']} == {
        'Experience 1 / Start date':'2020-02','Experience 2 / Start date':'2024-03'}
    assert not reader.posts


# These bindings are source-reviewed adapter evidence over the recorded local
# handler. Legacy observations by themselves do not contain this information.
PROMPT_BINDINGS = '''[{
  root:'#prompt',search:'#search',popup:'#popup',
  path:JSON.parse(document.getElementById('prompt').dataset.path),
  chips:Array.from(document.querySelectorAll('[data-automation-id=selectedItem]')).map(el=>({ref:'#'+el.id,key:el.dataset.key})),
  options:Array.from(document.querySelectorAll('[data-automation-id=promptLeafNode]')).map(el=>({ref:'#'+el.id,key:el.dataset.key,kind:el.dataset.kind,
    non_submitting:true,evidence:'Reviewed fixture handler changes only its prompt branch or chip.'})),
  commit:{command:'keys',key:'Enter',search_selector:'#search',non_submitting:true,evidence:'Reviewed fixture keydown handler prevents default and adds one chip.'}
}]'''


def prompt_html():
    return ((HERE / 'fixtures/recorded-prompt.html').read_text()
            .replace('id="prompt"', 'id="prompt" data-automation-id="formField-fieldOfStudy"')
            .replace("chip.dataset.automationId='selectedItem';", "chip.id='chip-'+key;chip.dataset.automationId='selectedItem';"))


def test_workday_prompt_uses_shared_search_branch_leaf_and_exact_chip_readback(reader, tmp_path, monkeypatch):
    browser = open_browser(reader, tmp_path, monkeypatch, prompt_html(), extension('workday', bindings=PROMPT_BINDINGS))
    page = browser.read()
    assert not page['unreadable'], page['unreadable']
    field = browser._field('Field of Study')
    assert field['write'] == {'command':'inspect-prompt'} and field['value'] == ''
    browser.prompt_action('Field of Study', 'option', field['choice']['live'][0])
    branch = browser._field('Field of Study')
    assert branch['choice']['prompt']['path'] == [{'key':'engineering','label':'Engineering'}]
    browser.prompt_action('Field of Study', 'option', branch['choice']['live'][0])
    browser.fill('Field of Study', 'Robotics', 'combobox')
    assert browser._field('Field of Study')['choice_identity'] == [{'key':'robotics','label':'Robotics'}]
    assert reader.command('eval', '[window.promptClicks,window.submits]') == [2,0]
    assert not reader.posts


def test_workday_prompt_core_query_and_explicit_commit(reader, tmp_path, monkeypatch):
    browser = open_browser(reader, tmp_path, monkeypatch, prompt_html(), extension('workday', bindings=PROMPT_BINDINGS))
    # The core owns search typing and query checks, including search-only lists.
    reader.command('eval', 'document.getElementById("popup").innerHTML="";true')
    result = browser.search_choices('Field of Study', 'robot')
    assert result['query'] == 'robot'
    browser.prompt_action('Field of Study', 'commit', {'key':'robotics','label':'Robotics'})
    assert browser._field('Field of Study')['value'] == 'Robotics'
    assert reader.command('eval', '[window.promptCommits,window.submits]') == [1,0]
    assert not reader.posts


def test_normalized_prompt_does_not_certify_missing_action_evidence(reader, tmp_path, monkeypatch):
    bindings = PROMPT_BINDINGS.replace('non_submitting:true', 'non_submitting:false')
    browser = open_browser(reader, tmp_path, monkeypatch, prompt_html(), extension('workday', bindings=bindings))
    field = browser._field('Field of Study')
    with pytest.raises(Refused) as error:
        browser.prompt_action('Field of Study', 'option', field['choice']['live'][0])
    assert error.value.code == 'PROMPT_CONTRACT'
    assert reader.command('eval', '[window.promptClicks,window.promptCommits,window.submits]') == [0,0,0]
    assert not reader.posts


def test_accounted_popup_does_not_clear_another_unknown_with_the_same_reason(reader):
    alter = '''const item=core.unknown.find(item=>item.selector==='#popup');
      if(!item)throw new Error('Fixture must expose its popup as native unknown');
      core.unknown.push({selector:'#unrelated',reason:item.reason});'''
    page = reader(prompt_html(), extension=extension('workday', bindings=PROMPT_BINDINGS, alter=alter))
    unknown = next(item for item in page['unknown'] if item['selector'] == '#unrelated')
    assert unknown['reason'] in page['unreadable']
    assert not any(item['selector'] == '#popup' for item in page['unknown'])


@pytest.mark.parametrize('alter', [
    '',
    'observation.fields[0].refs.search={sel:"#missing",nth:null};',
    'observation.fields[0].widget="unknown";',
])
def test_legacy_prompt_without_metadata_is_typed_unreadable_and_keeps_native_inventory(reader, alter):
    page = reader(prompt_html(), extension=extension('workday', alter=alter))
    assert page['unreadable'] and any(item.get('code') == 'SITE_STATE_UNREADABLE' for item in page['unknown'])
    assert any(field['selector'] == '#search' for field in page['fields'])
    assert any(field['selector'] == '#unrelated' for field in page['fields'])
    assert not page['handled_selectors']
    with pytest.raises(Refused): OpenCLIBrowser._safe(page)


def test_native_safety_unknowns_flags_and_controls_cannot_disappear(reader):
    source = extension('greenhouse', alter='core.challenge=true;core.account_creation=true;core.safety={inventory:["native"]};')
    page = reader('<h1>Application</h1><form><label>Additional answer<input id="extra"></label><div role="combobox" aria-label="Unknown choice">Choose</div><button>Submit application</button></form>', extension=source)
    assert page['challenge'] and page['account_creation'] and page['safety'] == {'inventory':['native']}
    assert page['unreadable'] and any('Unknown choice' in reason for reason in page['unreadable'])
    assert page['safety_controls'] and page['safety_fields']
    assert not page['handled_selectors']
    assert not reader.posts


@pytest.mark.parametrize('platform,html,bindings', [
    ('greenhouse', NATIVE_HTML, 'null'),
    ('workday', DATE_HTML.replace('DAY',''), 'null'),
    ('workday', prompt_html(), PROMPT_BINDINGS),
])
def test_no_dom_or_core_mutations_during_normalization(reader, platform, html, bindings):
    reader(html)
    result = reader.command('eval', '''(async()=>{
      const core=await CORE();
      const before=JSON.stringify(core),html=document.documentElement.outerHTML;
      const changes=[];const watcher=new MutationObserver(records=>changes.push(...records));watcher.observe(document,{subtree:true,attributes:true,childList:true,characterData:true});
      const page=await (EXTENSION)(true,{},core);await Promise.resolve();watcher.disconnect();
      return {same:before===JSON.stringify(core),dom:html===document.documentElement.outerHTML,count:changes.length,unreadable:page.unreadable};
    })()'''.replace('CORE', __import__('reader_source').native_reader_source()).replace('EXTENSION', extension(platform, bindings=bindings)))
    assert result == {'same':True,'dom':True,'count':0,'unreadable':[]}


def test_invalid_observations_fail_with_a_typed_error_and_legacy_sensitive_values_are_redacted(reader):
    reader(NATIVE_HTML)
    result = reader.command('eval', '''(async()=>{
      const core=await CORE(),normalize=(NORMALIZER);
      const invalid=[null,{}, {platform:'example',state:{} ,fields:{}}, {platform:'',state:{}}];
      const codes=invalid.map(value=>{try{normalize(core,value);return null;}catch(error){return error.code;}});
      const observation={platform:'smartrecruiters',state:[{tag:'input',id:'unbound',type:'password',label:'Password',value:'synthetic placeholder'}]};
      const before=JSON.stringify(observation),page=normalize(core,observation);
      return {codes,same:before===JSON.stringify(observation),state:page.site_state[0].value,fields:page.site_fields[0].value};
    })()'''.replace('CORE', __import__('reader_source').native_reader_source()).replace('NORMALIZER', normalizer()))
    assert result == {'codes':['SITE_STATE_UNREADABLE']*4,'same':True,'state':'','fields':''}


@pytest.mark.parametrize('alter', [
    'observation.fields[0].refs.year.nth=999;',
    'observation.fields[0].refs.year.facts.tag="textarea";',
    '[observation.fields[0].refs.month,observation.fields[0].refs.year]=[observation.fields[0].refs.year,observation.fields[0].refs.month];',
])
def test_stale_workday_date_references_do_not_consume_native_controls(reader, alter):
    page = reader(DATE_HTML.replace('DAY',''), extension=extension('workday', alter=alter))
    assert page['unreadable'] and any(item.get('code') == 'SITE_STATE_UNREADABLE' for item in page['unknown'])
    assert not page['handled_selectors']
    assert len(page['fields']) == len(page['safety_fields'])
