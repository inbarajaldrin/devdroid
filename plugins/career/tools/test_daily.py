"""Personal daily review through the real HTTP and CLI entrances, fixture applications only."""
if __package__:
    from . import environment
else:
    import environment
import json

import pytest

import career
import daily
from runtime import Refused, read_json, write_json
from test_workflow import api, system, seed
from workflow import digest


def filled(system, pid='job-one'):
    system.dispatch('pick', pid, decision='approved')
    system.dispatch('fill', pid)
    system.dispatch('release', pid)
    rec = system.record(pid)
    rec['status'] = 'ready'
    system.save(rec)


def body(shown):
    return dict(items=[dict(id=i['id'], seen=i['seen']) for i in shown['items']], batch_digest=shown['batch_digest'])


def test_daily_http_approves_exact_previews_and_displayed_completed_consent(system, api):
    filled(system)
    seed(system, 'job-two')
    filled(system, 'job-two')
    fill = system.fill('job-two')
    fill['rows'].append(dict(name='I accept the terms', type='checkbox', value='Yes', human_completed=True,
                             verified=True, required=True, disposition='ask', meaning='Acceptance of displayed terms', scope='application', source='person answer', options=[]))
    write_json(system.adir('job-two') / 'form_fill.json', fill)
    review = system.review('job-two'); review['fill_digest'] = digest(fill)
    write_json(system.adir('job-two') / 'review.json', review)
    clicks = list(system.browser.clicks)
    notifications = list(system.text.messages)
    status, shown = api('POST', '/daily/preview', dict(ids=['job-one', 'job-two']))
    assert status == 200 and shown['items'][1]['fill']['rows'][-1]['value'] == 'Yes'
    status, result = api('POST', '/daily/approve', body(shown))
    assert status == 200, result
    assert result['approved'] == ['job-one', 'job-two']
    for pid in result['approved']:
        assert system.record(pid)['ruling']['submit_digest'] == digest(system.fill(pid))
        assert not system.gate(pid)
    assert clicks == system.browser.clicks and notifications == system.text.messages
    assert api('POST', '/daily/approve', body(shown))[0] == 409


@pytest.mark.parametrize('change', ['fill', 'review', 'comment', 'material'])
def test_stale_daily_list_refuses_all_decisions(system, api, change):
    filled(system); seed(system, 'job-two'); filled(system, 'job-two')
    shown = daily.preview(system, ['job-one', 'job-two'])
    if change == 'fill':
        doc = system.fill('job-two'); doc['rows'][0]['value'] = 'changed@example.invalid'
        write_json(system.adir('job-two') / 'form_fill.json', doc)
    elif change == 'review':
        doc = system.review('job-two'); doc['boxes'][0]['flags'] = [{'severity':'warn', 'message':'Check'}]
        write_json(system.adir('job-two') / 'review.json', doc)
    elif change == 'comment':
        write_json(system.root / 'data/chat.json', [dict(n=1, posting_id='job-two', text='Please fix', **{'from':'user'})])
    else:
        (system.root / 'resume.txt').write_text('Changed personal material')
    before = {p: p.read_bytes() for p in (system.root / 'data').rglob('*') if p.is_file()}
    status, result = api('POST', '/daily/approve', body(shown))
    assert status == 409 and result['code'] == 'STALE_APPROVAL'
    assert all(p.read_bytes() == value for p, value in before.items())


@pytest.mark.parametrize('hold', ['warning', 'posting-warning', 'comment', 'question', 'coordinator', 'consent'])
def test_current_daily_holds_do_not_partially_approve(system, api, hold):
    filled(system); seed(system, 'job-two'); filled(system, 'job-two')
    if hold == 'warning':
        doc = system.review('job-two'); doc['boxes'][0]['flags'] = [{'severity':'warn', 'message':'Check'}]
        write_json(system.adir('job-two') / 'review.json', doc)
    elif hold == 'posting-warning':
        rec = system.record('job-two'); rec['preview_notes'] = ['Reviewer asks you to check this posting']
        system.save(rec)
    elif hold == 'coordinator':
        write_json(system.root / 'data/questions/coordinator.json', dict(id='coordinator', title='Need your answer',
                   status='open', posting_id='job-two', applies_to={'application':True}))
    elif hold == 'comment':
        write_json(system.root / 'data/chat.json', [dict(n=1, posting_id='job-two', text='Fix', **{'from':'user'})])
    elif hold == 'question':
        write_json(system.root / 'data/questions/pending.json', dict(id='pending', title='Confirm answer', status='answered',
                   posting_id='job-two', answer='Changed', needs_reading=True, applies_to={'form_question':'Start date'}))
    else:
        doc = system.fill('job-two'); doc['rows'][0].update(name='I agree to terms', type='checkbox', human_completed=False, human_only=True)
        write_json(system.adir('job-two') / 'form_fill.json', doc)
        review = system.review('job-two'); review['fill_digest'] = digest(doc)
        write_json(system.adir('job-two') / 'review.json', review)
    shown = daily.preview(system, ['job-one', 'job-two'])
    assert daily.holds(system, 'job-two')
    first = system.review('job-one')
    assert api('POST', '/daily/approve', body(shown))[0] == 409
    assert system.review('job-one') == first
    assert not system.record('job-one')['ruling'].get('submit_digest')


def test_cli_preview_and_nonpersonal_approval_refusal(system, capsys, monkeypatch, tmp_path):
    filled(system)
    assert career.main(['--home', str(system.root), 'daily', 'preview', 'job-one']) == 0
    shown = json.loads(capsys.readouterr().out)
    path = tmp_path / 'preview.json'; path.write_text(json.dumps(shown))
    monkeypatch.setattr('sys.stdin.isatty', lambda:False)
    with pytest.raises(Refused, match='daily list'):
        career.main(['--home', str(system.root), 'daily', 'approve', '--preview-file', str(path)])
    with pytest.raises(Refused):
        daily.approve(system, **body(shown), by='agent')


def test_saved_answer_http_edit_propagates_same_meaning_and_scope_and_revokes_both(system, api):
    filled(system)
    rule = system.field_rule(system.fill('job-one')['rows'][0])
    seed(system, 'job-two')
    system.browser.fields[0].update(name='Contact address for correspondence', **rule)
    filled(system, 'job-two')
    shown = daily.preview(system, ['job-one', 'job-two'])
    assert api('POST', '/daily/approve', body(shown))[0] == 200
    answer = next(a for a in api('GET', '/answers')[1] if a['meaning'] == rule['meaning'])
    status, changed = api('POST', '/answers/' + answer['id'], dict(value='updated@example.invalid', scope='person', meaning=rule['meaning']))
    assert status == 200
    for pid in ('job-one', 'job-two'):
        assert not system.record(pid)['ruling'].get('submit_digest')
    system.dispatch('fill', 'job-two')
    row = next(row for row in system.fill('job-two')['rows'] if row['name'] == 'Contact address for correspondence')
    assert row['value'] == 'updated@example.invalid' and row['source'] == 'reused'
    # A different question or scope must not inherit the edited answer.
    for field in ({**row, 'meaning':'a different address'}, {**row, 'scope':'application'}):
        assert system.cache_key(field, system.record('job-two'), personal=True) != changed['id']
    system.dispatch('release', 'job-two')
    assert api('POST', '/answers/' + changed['id'], dict(value='Ask me every time'))[0] == 200
    seed(system, 'job-three')
    system.dispatch('pick', 'job-three', decision='approved')
    with pytest.raises(Refused):
        system.dispatch('fill', 'job-three')
    assert next(row for row in system.fill('job-three')['rows'] if row['name'] == 'Contact address for correspondence')['missing']
    system.remember_answer('job-three', 'Contact address for correspondence', 'do-not-cache@example.invalid', 'web', row)
    assert next(a for a in system.answers() if a['id'] == changed['id'])['value'] == 'Ask me every time'


def test_saved_country_answer_does_not_cross_country_or_polarity(system, api):
    rec = system.record('job-one'); rec['country'] = 'US'; system.save(rec)
    field = dict(name='Do you require sponsorship?', scope='country', meaning='requires sponsorship', disposition='ask')
    system.remember_answer('job-one', field['name'], 'No', 'web', field)
    answer = next(a for a in api('GET', '/answers')[1] if a['name'] == field['name'])
    assert api('POST', '/answers/' + answer['id'], dict(value='Yes'))[0] == 200
    edited = next(a for a in system.answers() if a['value'] == 'Yes')
    assert system.cache_key({**field, 'name':'Will sponsorship be required?'}, rec, personal=True) == edited['id']
    assert system.cache_key(field, {**rec, 'country':'CA'}, personal=True) != edited['id']
    assert system.cache_key({**field, 'meaning':'does not require sponsorship'}, rec, personal=True) != edited['id']


def test_daily_http_does_not_promote_an_agent_decision(system, api):
    filled(system)
    shown = daily.preview(system, ['job-one'])
    status, result = api('POST', '/daily/approve', dict(body(shown), by='agent'))
    assert status == 409 and result['code'] == 'PERSON_APPROVAL'
    assert not system.record('job-one')['ruling'].get('submit_digest')
