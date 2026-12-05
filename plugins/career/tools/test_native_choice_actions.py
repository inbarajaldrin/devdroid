"""Public core actions against recorded widget anatomy with synthetic local behavior."""
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused
from test_form_reader import reader
from test_workflow import system


def attached(reader, tmp_path, monkeypatch, *, posting_id=None):
    entry = tmp_path / 'sign-in.mjs'
    entry.write_text('// fixture identity receipt')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    browser = OpenCLIBrowser({'live_browser_writes':'Enabled', 'account':'synthetic',
                             'timing':{'choice_stable_seconds':0.01, 'poll_seconds':0.01}},
                            root=tmp_path, runner=reader.runner)
    browser.posting_id=posting_id
    browser.open(reader.url, 'synthetic', 'example', 'owned-choice')
    return browser


def search_page(reader):
    html = (Path(__file__).with_name('fixtures') / 'recorded/figure-location-search.html').read_text()
    behavior = '''(() => {
      const input=document.querySelector('#candidate-location'),shell=input.closest('.select-shell');
      input.addEventListener('input',()=>{
        document.querySelector('#local-options')?.remove();
        input.setAttribute('aria-expanded','true');input.setAttribute('aria-controls','local-options');
        const list=document.createElement('div');list.id='local-options';list.setAttribute('role','listbox');
        for(const [i,label] of ['Riverton, Fictionland','Northport, Fictionland'].entries()){
          const option=document.createElement('div');option.id='local-option-'+i;option.setAttribute('role','option');
          option.textContent=label;option.onclick=()=>{
            shell.querySelector('.select__single-value')?.remove();
            const selected=document.createElement('div');selected.className='select__single-value';selected.textContent=label;
            shell.querySelector('.select__value-container').prepend(selected);input.value='';
            input.setAttribute('aria-expanded','false');list.remove();
          };list.append(option);
        }shell.append(list);
      });return true;
    })()'''
    reader(html.replace('value="Tempe"', 'value=""').replace('data-value="Tempe"', 'data-value=""')
           + '<script>' + behavior + '</script>')


def test_search_buffer_requires_exact_observed_choice_and_readback(reader, tmp_path, monkeypatch):
    search_page(reader)
    browser = attached(reader, tmp_path, monkeypatch)
    with pytest.raises(Refused, match='Search this field'):
        browser.fill('Location (City)*', 'Riverton, Fictionland', 'combobox')
    options = browser.search_choices('Location (City)*', 'River')
    assert [o['label'] for o in options] == ['Riverton, Fictionland', 'Northport, Fictionland']
    field = browser.read()['fields'][0]
    assert field['value'] == '' and field['choice']['search'] == 'River'
    browser.fill('Location (City)*', 'Riverton, Fictionland', 'combobox')
    field = browser.read()['fields'][0]
    assert field['value'] == 'Riverton, Fictionland' and field['choice']['search'] == ''


def test_search_result_cannot_be_reused_after_buffer_or_page_changes(reader, tmp_path, monkeypatch):
    search_page(reader)
    browser = attached(reader, tmp_path, monkeypatch)
    browser.search_choices('Location (City)*', 'River')
    reader.command('fill', '#candidate-location', 'Other')
    with pytest.raises(Refused, match='Finish or clear'):
        browser.fill('Location (City)*', 'Riverton, Fictionland', 'combobox')
    with pytest.raises(Refused) as error:
        browser.search_choices('Location (City)*', '\n')
    assert error.value.code == 'CHOICE_QUERY'


def test_search_never_writes_personal_controls(tmp_path, monkeypatch):
    browser = OpenCLIBrowser({}, root=tmp_path)
    monkeypatch.setattr(browser, '_field', lambda name: {'name':'Consent', 'type':'combobox',
        'human_only':True,
        'selector':'#consent', 'choice':{'requires_search':True,'search_selector':'#consent'},
        'write':{'command':'inspect-choice'}})
    monkeypatch.setattr(browser, '_command', lambda *args: pytest.fail('personal write'))
    with pytest.raises(Refused) as error:
        browser.search_choices('Consent', 'yes')
    assert error.value.code == 'FIELD_CONTRACT'


def test_native_button_answer_click_and_readback(reader, tmp_path, monkeypatch):
    html = (Path(__file__).with_name('fixtures') / 'recorded/ashby-questions.html').read_text()
    reader(html + '''<script>for(const button of document.querySelectorAll('[aria-pressed]')){
      button.type='button';button.onclick=()=>{
        for(const other of button.parentElement.querySelectorAll('button'))other.setAttribute('aria-pressed',String(other===button));
        button.parentElement.querySelector('input').checked=button.textContent==='Yes';
      };
    }</script>''')
    browser = attached(reader, tmp_path, monkeypatch)
    fields = {f['name']:f for f in browser.read()['fields']}
    assert 'Onsite Work Requirement' in fields, list(fields)
    assert fields['Onsite Work Requirement']['value'] == ''
    browser.fill('Onsite Work Requirement', 'Yes', 'radio')
    assert next(f for f in browser.read()['fields'] if f['name']=='Onsite Work Requirement')['value'] == 'Yes'


def test_core_shadow_fields_upload_and_composite_date_readback(reader, tmp_path, monkeypatch):
    reader('''<h1>Application</h1><form id=application><field-box id=name></field-box><field-box id=resume></field-box>
      <fieldset><legend>From</legend><input aria-label=Month placeholder=MM><input aria-label=Year placeholder=YYYY></fieldset>
      <button type=submit>Submit application</button></form><script>
      document.querySelector('#name').attachShadow({mode:'open'}).innerHTML='<label for=name>Full Name</label><input id=name>';
      document.querySelector('#resume').attachShadow({mode:'open'}).innerHTML='<label for=resume>Resume</label><input id=resume type=file>';
      </script>''')
    browser = attached(reader, tmp_path, monkeypatch)
    page = browser.read()
    assert not page['unreadable']
    assert [f['name'] for f in page['fields']] == ['From', 'Full Name', 'Resume']
    browser.fill('Full Name', 'Fictional Applicant', 'text')
    browser.fill('From', '2024-02', 'date-parts')
    file = tmp_path / 'fixture.pdf'
    file.write_bytes(b'%PDF-1.0\nfixture bytes\x00\xff')
    receipt = browser.fill('Resume', str(file), 'file')
    import hashlib
    assert receipt == {'name':file.name, 'sha256':hashlib.sha256(file.read_bytes()).hexdigest()}
    fields = {f['name']:f for f in browser.read()['fields']}
    assert fields['Full Name']['value'] == 'Fictional Applicant'
    assert fields['From']['value'] == '2024-02'
    assert fields['Resume']['sha256'] == receipt['sha256']
    page = browser.read()
    rows = [{**field,'options':field.get('options',[]),'missing':False,'human_completed':False,
             **({'upload_name':receipt['name'],'upload_sha256':receipt['sha256']} if field['type']=='file' else {})}
            for field in page['fields']]
    assert browser.preflight_submit('Submit application',(rows,None,page['url'],page))['career_preflight']


def test_application_modal_is_readable_and_unrelated_overlay_still_blocks(reader):
    page = reader('<dialog open><form><label>Name<input></label><button>Submit application</button></form></dialog>')
    assert not page['blocked'] and not page['unreadable']
    OpenCLIBrowser._safe(page)
    page = reader('<form><label>Name<input></label><button>Submit application</button></form><dialog open>Cookie options</dialog>')
    assert page['blocked']
    with pytest.raises(Refused):
        OpenCLIBrowser._safe(page)


def test_text_only_validation_is_visible_to_the_submission_guard(reader):
    page = reader('<form><label>Email<input aria-invalid=true aria-errormessage=email-error></label><span id=email-error>Use a valid email</span><button>Submit application</button></form>')
    assert page['errors'] == ['Use a valid email']


def test_selection_criteria_acknowledgment_follows_user_field_policy():
    from field_policy import personal_control
    assert not personal_control({'name':'Export controls', 'type':'radio', 'required':True,
                             'options':['I have read and understand the selection criteria.']})


def test_optional_resume_parser_is_separate_from_required_application_upload(reader):
    html = '''<h1>Application</h1><div role=presentation><input type=file tabindex=-1>
      <h3>Autofill from resume</h3><button>Upload file</button></div>
      <label>Resume<input type=file required></label><button>Submit Application</button>'''
    page = reader(html)
    assert [f['name'] for f in page['fields']] == ['Resume']
    assert page['submit_control']['name'] == 'Submit Application'
    assert not page['unreadable']
    # Required or labelled controls cannot be hidden by an autofill heading.
    page = reader(html.replace('<input type=file tabindex=-1>', '<input type=file tabindex=-1 required>'))
    assert len(page['fields']) == 2


def test_public_search_and_entry_actions_need_unapproved_active_context(system, monkeypatch):
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    calls = []
    monkeypatch.setattr(system.browser, 'search_choices', lambda name, query: calls.append((name,query)) or ['Exact result'], raising=False)
    monkeypatch.setattr(system.browser, 'repeater', lambda name, action, entry=None: calls.append((name,action,entry)) or {'settled':True}, raising=False)
    assert system.dispatch('search-choice', 'job-one', name='Location', query='River') == ['Exact result']
    assert system.dispatch('entry', 'job-one', name='Education', operation='add') == {'settled':True}
    rec = system.record('job-one')
    rec['ruling']['approved_at'] = 'fixture-personal-approval'
    system.save(rec)
    with pytest.raises(Refused) as error:
        system.dispatch('search-choice', 'job-one', name='Location', query='Other')
    assert error.value.code == 'APPROVAL_ACTIVE'
    assert calls == [('Location','River'), ('Education','add',None)]


def test_entry_cli_preserves_dispatch_action_and_bounded_operation(tmp_path, monkeypatch, capsys):
    import career
    import workflow
    calls = []
    class Entrance:
        def __init__(self, root):
            assert root == tmp_path
        def dispatch(self, action, pid, **body):
            calls.append((action,pid,body))
            return {'ok':True}
    monkeypatch.setattr(workflow, 'Workflow', Entrance)
    assert career.main(['--home',str(tmp_path),'entry','job-one','Education','--action','add']) == 0
    assert calls == [('entry','job-one',{'name':'Education','operation':'add','entry':None})]


def test_composite_grouping_retains_a_previously_stopped_native_part(reader, tmp_path, monkeypatch):
    from runtime import write_json
    reader('<h1>Application</h1><form><fieldset><legend>From</legend><input id=month aria-label=Month placeholder=MM><input id=year aria-label=Year placeholder=YYYY></fieldset><button>Submit application</button></form>')
    write_json(tmp_path / '.private/auth-stops.json', ['Month'])
    with pytest.raises(Refused) as error:
        attached(reader, tmp_path, monkeypatch)
    assert error.value.code == 'SENSITIVE_FIELD'


def test_identically_named_radio_groups_in_separate_roots_stay_independent(reader, tmp_path, monkeypatch):
    reader('''<h1>Application</h1><form><answer-box id=first></answer-box><answer-box id=second></answer-box><button>Submit application</button></form>
      <script>for(const [i,host] of [...document.querySelectorAll('answer-box')].entries())host.attachShadow({mode:'open'}).innerHTML=
        '<fieldset><legend>Question '+(i+1)+'</legend><label><input name=answer type=radio value=yes>Yes</label><label><input name=answer type=radio value=no>No</label></fieldset>';</script>''')
    browser = attached(reader, tmp_path, monkeypatch)
    fields = browser.read()['fields']
    assert [f['name'] for f in fields] == ['Question 1', 'Question 2']
    browser.fill('Question 1', 'Yes', 'radio')
    browser.fill('Question 2', 'No', 'radio')
    assert [f['value'] for f in browser.read()['fields']] == ['Yes', 'No']


def test_outer_shadow_label_keeps_visible_consent_and_benign_names(reader):
    page=reader('''<h1>Application</h1><form><label for=agreement>I agree to the terms and consent to data processing</label><demo-answer id=agreement></demo-answer><button>Submit application</button></form>
      <script>document.querySelector('demo-answer').attachShadow({mode:'open'}).innerHTML='<input type=checkbox aria-label=Response checked required>';</script>''')
    assert not page['fields'][0]['human_only']
    assert any('labels disagree' in reason for reason in page['unreadable'])
    with pytest.raises(Refused):OpenCLIBrowser._safe(page)
    page=reader('''<form><label for=name>Full name</label><demo-answer id=name></demo-answer></form>
      <script>document.querySelector('demo-answer').attachShadow({mode:'open'}).innerHTML='<input>';</script>''')
    assert page['fields'][0]['name']=='Full name' and not page['fields'][0]['human_only']
    assert not page['unreadable']


def test_human_confirmation_expires_with_legal_context(reader, tmp_path, monkeypatch):
    from runtime import write_json
    write_json(tmp_path / 'field-rules.json', {'I agree': {'human_only': True}})
    reader('<h1>Application</h1><form><fieldset><legend>Consent to process contact details</legend><label>I agree<input type=checkbox checked required></label></fieldset><button>Submit application</button></form>')
    with pytest.raises(Refused):
        attached(reader,tmp_path,monkeypatch)
    browser=OpenCLIBrowser({'live_browser_writes':'Enabled','account':'synthetic'},root=tmp_path,runner=reader.runner)
    browser.state={'context':'fixture-context','handle':'owned-choice','account':'synthetic','site':'example','origin':reader.url,'tab':'unused'}
    # Reuse the owned session receipt, including its exact live tab identity.
    from runtime import read_json
    browser.state=read_json(browser._path('owned-choice'))
    with pytest.raises(Refused):browser.read()
    previous=browser.pending_human
    foreign=tmp_path/'data/questions/foreign-confirmed.json'
    write_json(foreign,{'status':'answered','answer':'Confirmed','applies_to':{'human_scope':{**previous,'url':'https://other-employer.invalid/private-role'}}})
    assert 'other-employer.invalid' not in browser._reader()
    write_json(tmp_path/'data/questions/confirmed.json',{'status':'answered','answer':'Confirmed','applies_to':{'human_scope':previous}})
    page=browser.read()
    assert page['fields'][0]['human_completed']
    rows=[{**field,'options':field.get('options',[]),'missing':False,'human_completed':True}for field in page['fields']]
    assert browser.preflight_submit('Submit application',(rows,None,page['url'],page))['career_preflight']
    assert browser.read()['fields'][0]['human_completed']
    reader.command('eval','document.querySelector("legend").textContent="Consent to binding arbitration and background check";true')
    with pytest.raises(Refused):browser.read()
    assert browser.pending_human != previous


def test_native_acknowledgment_radio_requires_personal_confirmation_in_guard(reader, tmp_path, monkeypatch):
    from runtime import read_json, write_json
    write_json(tmp_path / 'field-rules.json', {'Selection criteria': {'human_only': True}})
    reader('<h1>Application</h1><form><fieldset><legend>Selection criteria</legend><label><input type=radio name=criteria checked required>I have read and understand the selection criteria.</label></fieldset><button>Submit application</button></form>')
    with pytest.raises(Refused):attached(reader,tmp_path,monkeypatch)
    browser=OpenCLIBrowser({'live_browser_writes':'Enabled','account':'synthetic'},root=tmp_path,runner=reader.runner)
    browser.state=read_json(browser._path('owned-choice'))
    with pytest.raises(Refused):browser.read()
    scope=browser.pending_human
    file=tmp_path/'data/questions/person-confirmed.json'
    write_json(file,{'status':'answered','answer':'Confirmed','applies_to':{'human_scope':scope}})
    page=browser.read()
    assert page['fields'][0]['human_only'] and page['fields'][0]['human_completed']
    rows=[{**field,'options':field.get('options',[]),'missing':False}for field in page['fields']]
    assert browser.preflight_submit('Submit application',(rows,None,page['url'],page))['career_preflight']
    with pytest.raises(Refused):browser.fill(page['fields'][0]['name'],page['fields'][0]['value'],'radio')
    write_json(file,{'status':'answered','answer':'Not confirmed','applies_to':{'human_scope':scope}})
    with pytest.raises(Refused):browser.preflight_submit('Submit application',(rows,None,page['url'],page))
