"""A reviewed interview choice configures ordinary private calendar creation."""
import environment
from copy import deepcopy
import json

import pytest

import onboarding
import onboarding_apply
from followups import Followups
from runtime import Refused, read_json
from test_followups import app, message, source, public_google, calendar
from test_onboarding_apply import interview, snapshot


CHOICE={'mode':'create','account':'fixture-mail','calendar_id':'private-fixture','private':True}


def selected(root,choice=None):
    view=interview(root,until='mail')
    return onboarding.answer(root,'mail',{'preferences':{'enabled':False,'followups':{'calendar':choice or CHOICE}}},
        expected_revision=view['revision'])


def test_reviewed_exact_settings_bytes_reach_public_calendar_once(app,message,public_google):
    view=selected(app.root)
    before=snapshot(app.root)
    proposed=onboarding_apply.proposal(app.root,expected_revision=view['revision'],steps=['mail'],by='phone')
    assert snapshot(app.root)==before and not public_google()
    chosen=proposed['settings']['followups']['calendar']
    assert chosen==dict(CHOICE,by='phone',confirmed_at=read_json(app.root/'.private/onboarding.json')['updated_at'])
    settings_change=next(row for row in proposed['changes'] if row['path']=='settings.json')
    done=onboarding_apply.configure(app.root,expected_revision=view['revision'],steps=['mail'],by='phone',expected_digest=proposed['digest'])
    assert done['ok'] and not public_google()
    import hashlib
    assert hashlib.sha256((app.root/'settings.json').read_bytes()).hexdigest()==settings_change['sha256']
    assert app._calendar_preference()==chosen
    plan=calendar(app,app.record_message('fixture-mail',message))
    sent=app.create_calendar(plan['id'])
    assert sent['state']=='completed' and len(public_google())==1
    assert public_google()[0]['service']=='calendar'


def test_other_personal_surface_needs_fresh_exact_proposal_without_mutating_old_choice(app):
    view=selected(app.root)
    proposal=onboarding_apply.proposal(app.root,expected_revision=view['revision'],steps=['mail'],by='web')
    before=snapshot(app.root)
    with pytest.raises(Refused) as error:
        onboarding_apply.configure(app.root,expected_revision=view['revision'],steps=['mail'],by='phone',expected_digest=proposal['digest'])
    assert error.value.code=='ONBOARDING_STALE' and snapshot(app.root)==before
    current=onboarding_apply.proposal(app.root,expected_revision=view['revision'],steps=['mail'],by='phone')
    assert onboarding_apply.configure(app.root,expected_revision=view['revision'],steps=['mail'],by='phone',expected_digest=current['digest'])['ok']


@pytest.mark.parametrize('choice',[
    {'mode':'create'},dict(CHOICE,private=False),dict(CHOICE,by='web'),dict(CHOICE,confirmed_at='2026-12-05T00:00:00Z'),
    dict(CHOICE,unknown='payload'),{'mode':'other'}])
def test_invalid_calendar_proposals_never_write_or_authorize(app,choice):
    view=selected(app.root,choice)
    before=snapshot(app.root)
    with pytest.raises(Refused):
        onboarding_apply.proposal(app.root,expected_revision=view['revision'],steps=['mail'],by='web')
    assert snapshot(app.root)==before


def test_calendar_proposal_needs_named_personal_surface_but_no_provider(app):
    view=selected(app.root)
    before=snapshot(app.root)
    for by in (None,'agent','chat'):
        with pytest.raises(Refused) as error:
            onboarding_apply.proposal(app.root,expected_revision=view['revision'],steps=['mail'],by=by)
        assert error.value.code=='PERSON_APPROVAL'
    assert snapshot(app.root)==before


def test_explicit_null_followup_preferences_are_invalid_not_an_omitted_choice(app):
    view=interview(app.root,until='mail')
    view=onboarding.answer(app.root,'mail',{'preferences':{'enabled':False,'followups':None}},expected_revision=view['revision'])
    before=snapshot(app.root)
    with pytest.raises(Refused) as error:
        onboarding_apply.proposal(app.root,expected_revision=view['revision'],steps=['mail'],by='web')
    assert error.value.code=='FOLLOWUP_PREFERENCE' and snapshot(app.root)==before
