"""Imported legacy selections are visible but cannot authorize a fill or replay."""
import environment
import json
from pathlib import Path

import pytest

import migration
from migration import migrate, preview
from runtime import Refused, read_json
from test_migration import harness, move
from test_workflow import make_system
from tap_actions import preview as tap_preview


def seed(source, pid, status, *, submission=None, intent=None):
    artifact = 'applications/fixture-company/2026-12_' + pid
    ruling = {'decision':'approved', 'reason':'Earlier personal shortlist', 'by':'web', 'decided_at':'2026-11-01',
              'submit_digest':'old-digest', 'submit_approved_at':'old', 'submit_approved_by':'web', 'submit_request_id':'old-request'}
    rec = {'id':pid, 'company':'Fixture company', 'title':pid, 'status':status, 'first_seen':'2026-12-01',
           'url':'https://careers.example.org/job/' + pid, 'site':'example-company', 'country':'Kenya',
           'ruling':ruling, 'selection':{'selected_by':'person', 'note':'Keep my choice'},
           'materials':{'application_dir':artifact}, 'custom_extension':{'keep':True}}
    if submission is not None:
        rec['submission'] = submission
    (source / 'harness/data/postings' / (pid + '.json')).write_text(json.dumps(rec))
    folder = source / artifact
    folder.mkdir(parents=True)
    if intent is not None:
        (folder / 'submit-intent.json').write_text(json.dumps(intent))
    return rec


def test_unattempted_queued_and_selected_jobs_reenter_today_and_require_fresh_personal_pick(move):
    source, root, operations, calls = move
    originals = [seed(source, status, status) for status in ('queued', 'approved')]
    plan = preview(source)
    assert plan['record_transformations']['statuses'] == [
        {'id':'approved', 'from':'approved', 'to':'new', 'attempted':False},
        {'id':'queued', 'from':'queued', 'to':'new', 'attempted':False}]
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    flow = make_system(root)
    for original in originals:
        rec = flow.record(original['id'])
        assert rec['status'] == 'new' and rec['ruling'] == {}
        assert rec['career_import']['legacy_status'] == original['status']
        assert rec['career_import']['legacy_ruling'] == original['ruling']
        assert rec['career_import']['legacy_selection']['selection'] == original['selection']
        assert rec['selection'] == original['selection'] and rec['custom_extension'] == {'keep':True}
        with pytest.raises(Refused) as error:
            flow.dispatch('fill', original['id'])
        assert error.value.code == 'PICK_REQUIRED'
    shown = flow.dispatch('batch', operation='set', items=[{'id':r['id'], 'why':'Imported personal shortlist'} for r in originals])
    assert shown['open'] == 2 and shown['missing'] == []
    tapped = tap_preview(flow)
    assert [item['id'] for item in tapped['items']] == ['queued', 'approved']
    assert tapped['seen'] and all(item['approved_content'] is None for item in tapped['items'])
    assert not flow.browser.opened and not flow.browser.writes and not flow.browser.clicks
    raw = root / '.private/backups' / Path(result['attempt']).name / 'source'
    for original in originals:
        assert read_json(raw / 'harness/data/postings' / (original['id'] + '.json')) == original


@pytest.mark.parametrize('status,submission,intent,expected', [
    ('approved', {'clicked_at':'2026-12-01T12:00:00Z'}, None, 'submission_unconfirmed'),
    ('queued', {'attempted_at':'2026-12-01T12:00:00Z'}, None, 'submission_unconfirmed'),
    ('approved', None, {'posting_id':'history', 'attempted_at':'2026-12-01T12:00:00Z', 'uncertain':True}, 'submission_unconfirmed'),
    ('applied', {}, None, 'applied'),
    ('under_review', {}, None, 'under_review'),
    ('rejected', {'confirmed_at':'2026-12-01T12:00:00Z'}, None, 'rejected'),
    ('closed', None, None, 'closed'),
    ('closed', None, {'attempted_at':'2026-12-01T12:00:00Z', 'uncertain':True}, 'closed'),
])
def test_attempts_terminal_states_and_tombstones_never_become_new_picks(move, status, submission, intent, expected):
    source, root, operations, calls = move
    original = seed(source, 'history', status, submission=submission, intent=intent)
    plan = preview(source)
    migrate(plan, confirmation=plan['digest'], operations=operations)
    rec = read_json(root / 'data/postings/history.json')
    assert rec['status'] == expected and rec['career_import']['legacy_status'] == status
    assert 'submit_digest' not in rec['ruling'] and 'submit_request_id' not in rec['ruling']
    if submission:
        for key,value in submission.items():
            assert rec['submission'][key] == value
    if intent:
        assert rec['submission']['attempted_at'] == intent['attempted_at']
        assert rec['career_import']['submission_tombstones'][0]['record'] == intent
        assert read_json(root / 'data' / original['materials']['application_dir'] / 'submit-intent.json') == intent
    flow = make_system(root)
    with pytest.raises(Refused):
        flow.dispatch('pick', 'history', decision='approved')
    assert not flow.browser.clicks and not flow.browser.opened


def test_legacy_form_and_context_archive_then_fresh_today_tap_can_fill_with_new_core(move):
    from tap_actions import today
    from current_requests import CurrentRequests
    source, root, operations, calls = move
    rec = seed(source, 'legacy-form', 'approved')
    folder = source / rec['materials']['application_dir']
    old_fill = {'fields':[{'label':'Email', 'value':'fixture@example.org'}], 'screenshot':'old.png'}
    old_review = {'boxes':[{'key':'old', 'label':'Email', 'state':'approved', 'approved_by':'web'}]}
    old_plan = {'approved_content':{'complete':True, 'rows':[{'name':'Email', 'value':'old'}]}}
    old_steps = {'moving':{'id':'old-step'}, 'steps':[{'id':'old', 'source':'legacy context'}]}
    for name,data in (('form_fill.json',old_fill), ('review.json',old_review), ('plan.json',old_plan), ('steps.json',old_steps)):
        (folder / name).write_text(json.dumps(data))
    rec['materials']['form_fill_json'] = rec['materials']['application_dir'] + '/form_fill.json'
    (source / 'harness/data/postings/legacy-form.json').write_text(json.dumps(rec))
    active = {'posting_id':'legacy-form', 'handle':'old-owned-handle', 'tab':'old-tab', 'context':'old-context'}
    (source / 'harness/data/active.json').write_text(json.dumps(active))
    sessions = source / 'harness/.private/application-sessions'
    sessions.mkdir()
    (sessions / 'legacy-form.json').write_text(json.dumps(active))
    requests = source / 'harness/.private/current-requests'
    requests.mkdir()
    old_id = '1' * 32
    (requests / (old_id + '.json')).write_text(json.dumps({'version':1, 'id':old_id, 'intent':'submit', 'by':'web',
                'applications':{'legacy-form':{'id':'legacy-form', 'state':'pending'}}}))
    (requests / 'latest.json').write_text(json.dumps({'legacy-form':old_id}))
    plan = preview(source)
    migrate(plan, confirmation=plan['digest'], operations=operations)
    flow = make_system(root)
    assert flow.record(rec['id'])['status'] == 'new'
    current_folder = flow.adir(rec['id'])
    assert flow.fill(rec['id']) is None and flow.review(rec['id']) == {'boxes':[]}
    assert flow.active_state(rec['id']) == {}
    metadata = flow.record(rec['id'])['career_import']
    archived = metadata['archived_artifacts']
    assert {Path(row['original']).name for row in archived} == {'form_fill.json','review.json','plan.json','steps.json'}
    for row in archived:
        assert (root / 'data' / row['history']).is_file()
    history_fill = flow.record(rec['id'])['materials']['form_fill_json']
    assert read_json(root / 'data' / history_fill) == old_fill
    manifests = list(root.glob('.private/history/imported-browser/*/manifest.json'))
    assert len(manifests) == 1
    assert {row['original'] for row in read_json(manifests[0])['files']} == {
        'data/active.json', '.private/application-sessions/legacy-form.json',
        '.private/current-requests/' + old_id + '.json', '.private/current-requests/latest.json'}
    with pytest.raises(Refused):
        CurrentRequests(root).read(old_id)
    with pytest.raises(Refused) as error:
        flow.dispatch('fill', rec['id'])
    assert error.value.code == 'PICK_REQUIRED'
    flow.dispatch('batch', operation='set', items=[{'id':rec['id'], 'why':'Rebuild with fresh current request'}])
    shown = tap_preview(flow)
    assert shown['items'][0]['approved_content'] is None
    requested = today(flow, [rec['id']], by='web', seen=shown['seen'],
                      dispatcher=lambda *args,**kwargs:{'ok':True,'state':'queued'})
    assert requested['request_id'] != old_id
    assert CurrentRequests(root).read(requested['request_id'])['intent'] == 'fill'
    flow.dispatch('fill', rec['id'])
    assert flow.fill(rec['id'])['posting_id'] == rec['id'] and flow.fill(rec['id'])['rows']
    assert flow.review(rec['id'])['fill_digest']
    assert flow.browser.writes and not flow.browser.clicks
    assert flow.active_state(rec['id'])['handle'] != active['handle']
    assert read_json(root / 'data' / history_fill) == old_fill
    assert (current_folder / 'history/imported').is_dir()


def test_historical_incompatible_forms_remain_readable_but_tombstone_and_tracking_stay_active(move):
    source, root, operations, calls = move
    intent = {'posting_id':'history', 'attempted_at':'2026-12-01T12:00:00Z', 'uncertain':True}
    rec = seed(source, 'history', 'approved', intent=intent)
    folder = source / rec['materials']['application_dir']
    old_fill = {'fields':[{'label':'Email', 'value':'old approved wording'}]}
    (folder / 'form_fill.json').write_text(json.dumps(old_fill))
    (folder / 'review.json').write_text(json.dumps({'boxes':[{'key':'old','label':'Email','state':'approved'}]}))
    plan = preview(source)
    migrate(plan, confirmation=plan['digest'], operations=operations)
    flow = make_system(root)
    record = flow.record('history')
    assert record['status'] == 'submission_unconfirmed'
    assert record['submission']['attempted_at'] == intent['attempted_at']
    assert read_json(flow.adir('history') / 'submit-intent.json') == intent
    assert any(Path(row['history']).name == 'form_fill.json' for row in record['career_import']['archived_artifacts'])
    shown = flow.preview('history')
    assert shown['read_only'] and not shown['can_submit']
    with pytest.raises(Refused):
        flow.dispatch('fill', 'history')
    assert not flow.browser.opened and not flow.browser.clicks


def test_partial_legacy_navigation_is_historical_even_without_a_fill(move):
    source, root, operations, calls = move
    rec = seed(source, 'partial', 'queued')
    folder = source / rec['materials']['application_dir']
    (folder / 'steps.json').write_text(json.dumps({'moving':{'id':'old-next-step'}, 'steps':[]}))
    plan = preview(source)
    migrate(plan, confirmation=plan['digest'], operations=operations)
    flow = make_system(root)
    assert not (flow.adir('partial') / 'steps.json').exists()
    assert flow.record('partial')['career_import']['archived_artifacts'][0]['original'].endswith('steps.json')
    flow.dispatch('pick', 'partial', decision='approved', by='web')
    flow.dispatch('fill', 'partial')
    assert flow.fill('partial')['rows'] and not flow.browser.clicks
