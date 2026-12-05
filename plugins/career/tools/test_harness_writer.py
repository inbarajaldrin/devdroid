"""Legacy sources remain read-only; imported copies use the native workflow."""
import environment
from dataclasses import replace
import json
from pathlib import Path
import tarfile

import pytest
import questions
import runtime
from runtime import Refused, read_json, write_json
from serve import Store
from switch_over import RETIRED_JOBS, backup, disable, enable
from test_existing_workspace import harness, snapshot
from test_migration import move
from migration import migrate, preview
from test_workflow import make_system, seed
from workflow import Workflow, digest
from workspace import Workspace, application_dir


def test_backup_is_exclusive_private_and_does_not_enable_in_place_writes(harness, tmp_path):
    before = snapshot(harness)
    archive = tmp_path / 'backup.tar.gz'
    metadata = backup(harness, archive)
    assert archive.stat().st_mode & 0o777 == 0o600
    with tarfile.open(archive) as saved:
        assert 'Career/harness/profile.yml' in saved.getnames()
        assert 'Career/applications/acme/2026-11_robot-intern' in saved.getnames()
    with pytest.raises(Refused, match='never replaced'):
        backup(harness, archive)
    with pytest.raises(Refused, match='retired'):
        enable(harness, RETIRED_JOBS, backup_path=archive, quiesced=True,
               run=lambda *args, **kw: pytest.fail('No service calls'))
    assert metadata['sha256'] and before == snapshot(harness)
    assert Workspace(harness).inspect()['read_only']


def test_all_stores_refuse_even_with_old_or_malformed_writer_registry(harness, tmp_path, monkeypatch):
    registry = tmp_path / 'private/writers.json'
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', registry)
    before = snapshot(harness)
    paths = questions.Paths.for_workspace(harness)
    actions = [lambda: Workflow(harness), lambda: Store(paths.postings).write('acme--robot-intern', {'id':'oops'}),
               lambda: questions.add(paths, topic='other', title='Test', question='Test?'),
               lambda: write_json(paths.applications / 'test.json', {})]
    for value in ({'version':1, 'workspaces':{str(harness):{'writer':'career'}}}, []):
        write_json(registry, value)
        assert not runtime.writer_enabled(harness)
        for action in actions:
            with pytest.raises(Refused, match='read-only'):
                action()
    assert snapshot(harness) == before


@pytest.fixture
def imported(move):
    source, root, operations, calls = move
    plan = preview(source)
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    return source, root, result


def test_imported_nested_artifact_questions_and_unknown_fields_survive(imported, monkeypatch):
    source, root, result = imported
    flow = make_system(root)
    preserved = {name:(root / name).read_bytes() for name in ('profile.yml', 'rulings.md', 'writing.md')}
    pid = 'acme--robot-intern'
    seed(flow, pid, source_extension={'keep':[1,2]})
    rec = flow.record(pid)
    rec['materials'] = {'application_dir':'applications/acme/2026-11_robot-intern', 'custom':'keep'}
    flow.save(rec)
    folder = root / 'data/applications/acme/2026-11_robot-intern'
    assert flow.adir(pid) == folder
    assert Store(root / 'data/postings').applications == root / 'data/applications'
    paths = flow.question_paths()
    assert paths.applications == root / 'data/applications'
    import workflow
    monkeypatch.setattr(workflow, 'Agents', lambda *args, **kw: flow.agents)
    question = questions.add(paths, topic='application', title='Answer', question='What did you build?', posting_id=pid,
                    applies_to={'posting_id':pid, 'form_question':'What did you build?'})
    questions.answer(paths, question['id'], 'A robot calibration tool', by='web')
    assert 'A robot calibration tool' in (folder / 'form_answers.md').read_text()
    saved = flow.record(pid)
    assert saved['source_extension'] == {'keep':[1,2]} and saved['materials']['custom'] == 'keep'
    assert preserved == {name:(root / name).read_bytes() for name in preserved}
    assert (source / 'applications/acme/2026-11_robot-intern').is_dir()


def test_torn_source_chat_is_preserved_and_completed_messages_become_native_chat(imported):
    source, root, result = imported
    raw = root / '.private/backups' / Path(result['attempt']).name / 'source/harness/data/chat/thread.jsonl'
    assert raw.read_bytes().endswith(b'{"n":2')
    flow = make_system(root)
    write_json(root / 'data/chat.json', [{'n':7, 'from':'user', 'text':'Please check',
                'whatsapp_at':'keep', 'delivery_attempted_at':'keep', 'extra':{'a':1}}])
    message = flow.dispatch('chat', text='Checked', reply=True, resolve=7)
    assert message['n'] == 8
    prior = flow.messages()[0]
    assert prior['resolved_at'] and prior['whatsapp_at'] == 'keep' and prior['extra'] == {'a':1}
    assert raw.read_bytes().endswith(b'{"n":2')


@pytest.mark.parametrize('submission,status,expected', [
    ({'clicked_at':'2026-11-01T12:00:00Z', 'old_receipt':'keep'}, 'ready', '2026-11-01T12:00:00Z'),
    ({'submitted_at':'2026-11-01T12:01:00Z'}, 'applied', '2026-11-01T12:01:00Z'),
    ({}, 'applied', 'historical outcome; timestamp unknown'),
])
def test_imported_submission_history_retains_no_replay_guard(move, submission, status, expected):
    source, root, operations, calls = move
    path = source / 'harness/data/postings/acme--robot-intern.json'
    rec = json.loads(path.read_text())
    rec.update(status=status, submission=submission, url='https://careers.example.org/job/job-one',
               ruling={'decision':'approved', 'submit_digest':'old-approval', 'submit_approved_at':'old'})
    path.write_text(json.dumps(rec))
    plan = preview(source)
    migrate(plan, confirmation=plan['digest'], operations=operations)
    flow = make_system(root)
    carried = flow.record(rec['id'])
    assert carried['submission']['attempted_at'] == expected
    assert 'submit_digest' not in carried['ruling']
    assert flow.duplicate_application(flow.record('job-one')) == rec['id']
    for action in ('fill', 'submit'):
        with pytest.raises(Refused):
            flow.dispatch(action, rec['id'])
    assert flow.browser.opened == [] and flow.browser.clicks == []


def test_imported_artifact_escape_and_sensitive_question_paths_refuse(imported):
    source, root, result = imported
    for material in ('applications/../../escape', 'applications', str(root.parent / 'outside')):
        with pytest.raises(Refused):
            application_dir(root, {'id':'a', 'materials':{'application_dir':material}})
    flow = make_system(root)
    pid = 'acme--robot-intern'
    paths, folder = flow.question_paths(), flow.adir(pid)
    journal = {'moving': {'id':'uncertain-step'}, 'steps': []}
    write_json(folder / 'steps.json', journal)
    question = questions.add(paths, topic='application', title='Inspect navigation', question='Did the page move?',
                      kind='confirm', posting_id=pid, applies_to={'posting_id':pid,
                      'human_step':'NAVIGATION_UNCERTAIN', 'navigation_digest':digest(journal)})
    questions.answer(paths, question['id'], 'Confirmed', by='web')
    assert read_json(folder / 'steps.json')['moving'] is None
    write_json(folder / 'plan.json', {'rows':[{'name':'Employee detail', 'type':'password'}]})
    question = questions.add(paths, topic='application', title='Employee detail', question='Employee detail?',
                      posting_id=pid, applies_to={'posting_id':pid, 'form_question':'Employee detail'})
    with pytest.raises(questions.AskError, match='never collected'):
        questions.answer(paths, question['id'], 'do-not-save', by='web')
    assert questions.read_q(paths, question['id'])['answer'] is None


def test_cli_requires_person_and_server_refuses_before_creating_source_files(harness, tmp_path, monkeypatch):
    import serve
    import switch_over
    before = snapshot(harness)
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', tmp_path / 'private/writers.json')
    monkeypatch.setattr(switch_over.sys, 'argv', ['switch_over.py', 'disable', '--workspace', str(harness)])
    monkeypatch.setattr(switch_over.sys.stdin, 'isatty', lambda: False)
    with pytest.raises(Refused) as error:
        switch_over.main()
    assert error.value.code == 'PERSON_APPROVAL'
    monkeypatch.setattr(serve, 'WORKSPACE_ROOT', harness)
    monkeypatch.setattr(serve, 'TOKEN_PATH', harness / 'harness/.private/token')
    with pytest.raises(Refused, match='read-only'):
        serve.main(['--postings', str(harness / 'harness/data/postings')])
    assert snapshot(harness) == before and not runtime.WRITER_CONFIG.exists()
