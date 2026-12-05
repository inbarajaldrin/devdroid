"""Minimal public DOM excerpts replayed only on the disposable loopback browser."""
import json
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused
from test_form_reader import reader


RECORDED = Path(__file__).with_name('fixtures') / 'recorded'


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
    assert upload['type'] == 'file' and upload['upload_native']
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
    page = reader('<form><button aria-label="Submit application">Create account</button></form>')
    assert page['unreadable']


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
    assert page['unreadable'] == ['Unread combobox: Country*', 'Unread combobox: Location (City)*']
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
