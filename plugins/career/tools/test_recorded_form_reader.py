"""Minimal public DOM excerpts replayed only on the disposable loopback browser."""
import json
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from reader_source import native_reader_source
from runtime import Refused
from test_form_reader import reader


RECORDED = Path(__file__).with_name('fixtures') / 'recorded'


def test_source_resolvers_receive_observed_ids_without_changing_native_contracts(reader):
    page = reader('<h1>Application</h1><form><label for="FabricTextField-7">First name</label>'
                  '<input id="FabricTextField-7" data-automation-id="legalNameSection_firstName" required>'
                  '<button type="submit">Submit application</button></form>')
    field = page['fields'][0]
    assert field['id'] == 'FabricTextField-7' and field['aid'] == 'legalNameSection_firstName'
    assert field['selector'] == '#FabricTextField-7' and field['write']['command'] == 'fill'
    assert field['required'] and not field['human_only'] and not page['unreadable']
    reader.command('eval', 'document.querySelector("input").id="FabricTextField-19";true')
    after = reader.command('eval', '(' + native_reader_source() + ')(true,{})')
    assert after['fields'][0]['id'] == 'FabricTextField-19'
    assert after['fields'][0]['aid'] == field['aid']


def test_recorded_lever_labels_exclude_hidden_status_and_option_text(reader):
    page = reader((RECORDED / 'lever-labels.html').read_text())
    assert not page['unreadable'], page['unreadable']
    fields = page['fields']
    assert [f['name'] for f in fields] == [
        'Full name ✱', 'Resume/CV ✱', 'Gender',
        'In 1-3 sentences, tell us about one thing TRI is working on that you find exciting? ✱',
        'How did you hear about this internship? ✱',
    ]
    upload = fields[1]
    assert upload['type'] == 'file' and upload['upload_native'] and upload['required']
    assert upload['write'] == {'command': 'upload'}
    gender = fields[2]
    assert gender['options'] == ['Select ...', 'Male', 'Female', 'Decline to self-identify']
    radio = fields[-1]
    assert radio['options'] == ['Conference, Workshop, or Seminar', 'Professor, Advisor, or Committee Member']
    assert radio['required'] and radio['write'] == {'command': 'check', 'option': True}
    for label, selector in radio['option_selectors'].items():
        assert reader.command('eval', f'document.querySelector({json.dumps(selector)}).closest("label").innerText.trim()') == label


@pytest.mark.parametrize('fixture', ['security-check.html', 'device-check.html'])
def test_recorded_security_challenges_stop(reader, fixture):
    page = reader((RECORDED / fixture).read_text())
    assert page['challenge']
    with pytest.raises(Refused) as error:
        OpenCLIBrowser._safe(page)
    assert error.value.code == 'HUMAN_SIGN_IN'


def test_recorded_decorative_custom_tags_do_not_invent_controls(reader):
    page = reader((RECORDED / 'decorative-custom-tags.html').read_text())
    assert page['fields'] == [] and page['unknown'] == [] and page['unreadable'] == []


def test_unassociated_or_duplicate_radio_options_remain_unreadable(reader):
    page = reader('<form><label><input type="radio" name="internal">Yes</label><label><input type="radio" name="internal">No</label></form>')
    assert any('Ambiguous radio question' in reason for reason in page['unreadable'])
    page = reader('<form><fieldset><legend>Question</legend><label><input type="radio" name="internal">Yes</label><label><input type="radio" name="internal">Yes</label></fieldset></form>')
    assert any('Ambiguous radio question' in reason for reason in page['unreadable'])


def test_icon_accessibility_names_and_visible_mismatches(reader):
    page = reader('<form><button type="button" aria-label="Toggle flyout"><svg height="20" width="20"></svg></button></form>')
    assert not page['unreadable']
    assert page['controls'][0]['accessible_name'] == 'Toggle flyout'
    assert page['controls'][0]['name'] == 'Toggle flyout'
    page = reader('<form><button aria-label="Submit application">Create account</button></form>')
    assert page['unreadable']


@pytest.mark.parametrize('label', ['aria-label="Create account"', 'aria-labelledby="account-label"'])
def test_icon_only_account_names_remain_observable_controls(reader, label):
    page = reader(f'<span id="account-label">Create account</span><form><button {label}><svg height="20" width="20"></svg></button></form>')
    assert not page['unreadable']
    assert page['controls'][0]['name'] == 'Create account'
    assert not page['controls'][0].get('human_only')


def test_custom_interactions_and_embedded_forms_remain_unreadable(reader):
    page = reader('<form><custom-answer tabindex="0">Choose</custom-answer><iframe title="Application" src="about:blank"></iframe></form>')
    assert any('Custom or shadow control' in reason for reason in page['unreadable'])
    assert any('Unread widget' in reason for reason in page['unreadable'])


def test_native_ready_and_visible_busy_signals(reader):
    page = reader('<h1>Application</h1><div role="progressbar">Loading</div>')
    assert page['ready'] and page['busy']
    reader.command('eval', 'document.querySelector("[role=progressbar]").hidden=true')
    page = reader.command('eval', reader.source)
    assert page['ready'] and not page['busy']
    reader.command('eval', 'document.body.insertAdjacentHTML("beforeend", "<div aria-busy=true>Loading</div>")')
    assert reader.command('eval', reader.source)['busy']


def test_recorded_closed_choices_separate_owned_helpers_from_answers(reader):
    page = reader((RECORDED / 'figure-closed-choices.html').read_text())
    assert [f['name'] for f in page['fields']] == ['Country*', 'Location (City)*', 'Phone']
    assert not page['unreadable'], page['unreadable']
    country, location = page['fields'][:2]
    assert country['type'] == location['type'] == 'combobox'
    assert country['choice']['requires_search'] is False and location['choice']['requires_search'] is True
    assert not country['choice']['ready'] and not location['choice']['ready']
    # A named hidden fact beside the widget remains an unreadable field.
    reader.command('eval', 'document.querySelector(".select-shell").insertAdjacentHTML("beforeend", "<input aria-label=Unaccounted style=opacity:0>")')
    assert any('Unaccounted' in reason for reason in reader.command('eval', reader.source)['unreadable'])
    # A rendered search is still an unsupported interaction until the popup is read.
    reader.command('eval', 'document.querySelector("[role=dialog]").classList.remove("iti__hide")')
    page = reader.command('eval', reader.source)
    assert any(f['name'] == 'Search' for f in page['fields'])
    assert any('Search' in reason for reason in page['unreadable'])


def test_owned_helper_cannot_disguise_human_action_context(reader):
    html = (RECORDED / 'figure-closed-choices.html').read_text()
    page = reader(html.replace('aria-label="Search"', 'aria-label="Verification code"'))
    assert any('Verification code' in reason for reason in page['unreadable'])


def read_native(reader, catalog):
    return reader.command('eval', reader.source.strip()[:-2] + '(true,' + json.dumps(catalog) + ')')


def test_recorded_country_menu_has_exact_options_and_query_bound_inspection(reader):
    page = reader((RECORDED / 'figure-country-open.html').read_text())
    assert not page['unreadable'], page['unreadable']
    field = page['fields'][0]
    assert field['write'] == {'command': 'inspect-choice'} and field['compare'] == {'mode': 'exact'}
    assert field['value'] == '' and field['choice']['selection_known']
    assert field['choice']['expanded'] and field['choice']['ready'] and not field['choice']['loading']
    assert field['options'] == ['United States +1', 'Afghanistan +93', 'Åland Islands +358']
    assert not field['choice']['inspected']
    options = field['choice']['live']
    assert options[0] == {'label': 'United States +1', 'selector': '#react-select-country-option-0', 'key': 'iti__us'}
    catalog = {field['selector']: {'label': field['name'], 'query': '', 'options': options}}
    assert read_native(reader, catalog)['fields'][0]['choice']['inspected']
    # A buffer is not a selection and cannot borrow another query's inspection.
    reader.command('eval', 'document.querySelector("#country").value="Åland"')
    after = read_native(reader, catalog)['fields'][0]
    assert after['value'] == '' and after['choice']['search'] == 'Åland' and not after['choice']['inspected']
    catalog[field['selector']]['query'] = 'Åland'
    assert read_native(reader, catalog)['fields'][0]['choice']['inspected']
    reader.command('eval', 'document.querySelector("[role=listbox]").setAttribute("aria-busy","true")')
    after = read_native(reader, catalog)['fields'][0]
    assert after['choice']['loading'] and not after['choice']['ready']


def test_recorded_async_location_search_is_never_a_selected_answer(reader):
    page = reader((RECORDED / 'figure-location-search.html').read_text())
    assert not page['unreadable'], page['unreadable']
    field = page['fields'][0]
    assert field['value'] == '' and field['choice']['search'] == 'Tempe'
    assert field['choice']['query'] == 'Tempe' and field['choice']['requires_search']
    assert field['choice']['search_selector'] == '#candidate-location'
    assert not field['choice']['ready'] and not field['choice']['inspected']
    assert field['options'] == [] and field['choice']['live'] == []
    catalog = {field['selector']: {'label': field['name'], 'query': 'Tempe', 'options': []}}
    assert not read_native(reader, catalog)['fields'][0]['choice']['inspected']


def test_unknown_selected_identity_and_ambiguous_options_still_refuse(reader):
    reader((RECORDED / 'figure-country-open.html').read_text())
    reader.command('eval', 'document.querySelector(".select__value-container").insertAdjacentHTML("afterbegin", "<div class=select__single-value><span class=iti__flag></span></div>")')
    assert any('Unread selected dropdown identity' in reason for reason in reader.command('eval', reader.source)['unreadable'])
    reader.command('eval', 'document.querySelectorAll("[role=option]")[1].textContent=document.querySelector("[role=option]").textContent')
    assert any('Ambiguous dropdown options' in reason for reason in reader.command('eval', reader.source)['unreadable'])


def test_key_only_selection_requires_one_exact_inspected_identity(reader):
    page = reader((RECORDED / 'figure-country-open.html').read_text())
    field = page['fields'][0]
    # Derive an adversarial selected-state variant from the recorded option's flag.
    # No selected state was captured on the employer page.
    reader.command('eval', '''(() => {
      const selected=document.createElement('div');selected.className='select__single-value';
      selected.append(document.querySelector('[role=option] .iti__flag').cloneNode(true));
      document.querySelector('.select__value-container').prepend(selected);
      document.querySelector('[role=listbox]').remove();
      document.querySelector('#country').setAttribute('aria-expanded','false');
    })()''')
    assert any('Unread selected dropdown identity' in reason for reason in reader.command('eval', reader.source)['unreadable'])
    catalog = {field['selector']: {'label': field['name'], 'query': '', 'options': field['choice']['live']}}
    after = read_native(reader, catalog)
    assert not after['unreadable']
    assert after['fields'][0]['value'] == 'United States +1'
    assert after['fields'][0]['choice']['selected_key'] == 'iti__us'
    catalog[field['selector']]['options'].append({'label': 'Different identity', 'selector': '#other', 'key': 'iti__us'})
    assert any('Unread selected dropdown identity' in reason for reason in read_native(reader, catalog)['unreadable'])


def test_recorded_ashby_questions_have_generic_labels_search_and_button_contracts(reader):
    page = reader((RECORDED / 'ashby-questions.html').read_text())
    assert not page['unreadable'], page['unreadable']
    assert [f['name'] for f in page['fields']] == ['Full Name', 'Location', 'Onsite Work Requirement']
    location, answer = page['fields'][1:]
    assert location['type'] == 'combobox' and location['choice']['requires_search']
    assert location['value'] == '' and location['choice']['search'] == ''
    assert location['choice']['selection_known'] and not location['choice']['ready']
    assert location['write'] == {'command': 'inspect-choice'}
    assert answer['type'] == 'radio' and answer['options'] == ['Yes', 'No']
    assert answer['write'] == {'command': 'choose-option', 'option': True}
    assert answer['value'] == ''
    assert 'five-day-a-week onsite role' in answer['context']
    proxy = answer['proxy_selector']
    reader.command('eval', 'document.querySelector(' + json.dumps(proxy) + ').checked=true')
    assert reader.command('eval', reader.source)['fields'][-1]['value'] == ''
    for label, target in answer['option_selectors'].items():
        reader.command('eval', 'document.querySelectorAll("button[aria-pressed]").forEach(b=>b.setAttribute("aria-pressed","false"));document.querySelector(' + json.dumps(target) + ').setAttribute("aria-pressed","true")')
        after = reader.command('eval', reader.source)
        assert not after['unreadable'] and after['fields'][-1]['value'] == label


def test_button_answers_preserve_ambiguity_and_unrelated_hidden_controls(reader):
    html = (RECORDED / 'ashby-questions.html').read_text()
    page = reader(html.replace('aria-pressed="false"', 'aria-pressed="true"'))
    assert any('Ambiguous button selection' in reason for reason in page['unreadable'])
    page = reader(html.replace('data-option="no">No', 'data-option="no">Yes'))
    assert page['unreadable'] and any('Unread button answer' in reason for reason in page['unreadable'])
    page = reader(html.replace('tabindex="-1" type="checkbox"', 'aria-label="I agree to terms" tabindex="-1" type="checkbox"'))
    assert any('I agree to terms' in reason for reason in page['unreadable'])
    reader(html)
    reader.command('eval', 'document.querySelector("button[aria-pressed]").parentElement.insertAdjacentHTML("beforeend","<input type=checkbox tabindex=-1 aria-label=Unrelated>")')
    page = reader.command('eval', reader.source)
    assert any('Unrelated' in reason for reason in page['unreadable'])


def test_button_consent_questions_remain_fillable_answers(reader):
    html = (RECORDED / 'ashby-questions.html').read_text().replace('Onsite Work Requirement', 'I agree to the privacy terms')
    page = reader(html)
    assert not page['fields'][-1]['human_only']
    OpenCLIBrowser._safe(page)


def test_adjacent_autocomplete_requires_one_question_and_explicit_selection(reader):
    html = (RECORDED / 'ashby-questions.html').read_text()
    reader(html)
    reader.command('eval', 'document.querySelectorAll("[class]").forEach(n=>n.removeAttribute("class"))')
    page = reader.command('eval', reader.source)
    assert not page['unreadable']
    assert page['fields'][1]['name'] == 'Location' and page['fields'][1]['type'] == 'combobox'
    reader.command('eval', 'document.querySelector("[role=combobox]").value="Search text"')
    page = reader.command('eval', reader.source)
    assert page['fields'][1]['value'] == '' and page['fields'][1]['choice']['search'] == 'Search text'
    assert any('Unread selected dropdown identity' in reason for reason in page['unreadable'])
    reader(html.replace('Where are you currently based?', '<label>Different question</label>'))
    page = reader.command('eval', reader.source)
    assert any('Unread combobox' in reason for reason in page['unreadable'])


def test_recorded_hidden_captcha_storage_never_reads_value_or_clears_challenge(reader):
    page = reader((RECORDED / 'figure-captcha-storage.html').read_text())
    assert page['fields'] == []
    # The invisible-reCAPTCHA badge asks nothing of the person; a raised challenge is a separate frame.
    assert not page['challenge'] and not page['unreadable']
    assert not any('g-recaptcha-response' in reason for reason in page['unreadable'])
    reader.command('eval', '''Object.defineProperty(document.querySelector('textarea'), 'value', {
      get(){throw new Error('CAPTCHA response value must not be read');}
    })''')
    page = reader.command('eval', reader.source)
    assert page['fields'] == [] and not page['challenge']
    # An inactive integration is still evidence of storage ownership, not a challenge.
    reader.command('eval', 'document.querySelector("iframe").hidden=true')
    page = reader.command('eval', reader.source)
    assert not page['challenge'] and not page['unreadable'] and page['fields'] == []
    reader.command('eval', 'document.querySelector("iframe").remove()')
    assert reader.command('eval', reader.source)['unreadable']


@pytest.mark.parametrize('change', [
    'document.querySelector("iframe").remove()',
    'document.querySelector("iframe").src="https://recaptcha.net.example.org/recaptcha/enterprise/anchor"',
    'document.querySelector("textarea").setAttribute("aria-label","Verification code")',
    'document.querySelector("textarea").setAttribute("required","")',
])
def test_response_storage_shape_cannot_hide_unrelated_or_personal_fields(reader, change):
    reader((RECORDED / 'figure-captcha-storage.html').read_text())
    reader.command('eval', change)
    assert reader.command('eval', reader.source)['unreadable']


def test_hidden_captcha_storage_does_not_hide_visible_challenges_or_unrelated_inputs(reader):
    reader((RECORDED / 'figure-captcha-storage.html').read_text())
    reader.command('eval', 'document.querySelector("iframe").hidden=true;document.body.insertAdjacentHTML("beforeend", "<input aria-label=Unrelated style=display:none>")')
    assert any('Unrelated' in reason for reason in reader.command('eval', reader.source)['unreadable'])
    reader.command('eval', 'document.body.insertAdjacentHTML("beforeend", "<iframe title=\\"Security Check\\" src=about:blank></iframe>")')
    assert reader.command('eval', reader.source)['challenge']
    reader.command('eval', 'document.querySelectorAll("iframe").forEach(frame=>frame.hidden=true);document.querySelector("textarea").style.display="block"')
    page = reader.command('eval', reader.source)
    assert page['challenge'] and any('Unread CAPTCHA response control' in reason for reason in page['unreadable'])
