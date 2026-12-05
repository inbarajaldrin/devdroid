"""The writer switch and all persistence use disposable harness-shaped workspaces."""
import json
from pathlib import Path
import tarfile
from types import SimpleNamespace

import pytest
import questions
import runtime
from runtime import Refused, read_json, write_json
from serve import Store
from switch_over import RETIRED_JOBS, backup, disable, enable
from test_existing_workspace import harness, snapshot
from test_workflow import make_system, ready, seed
from workflow import Workflow
from workspace import Workspace, application_dir


@pytest.fixture(autouse=True)
def writer_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', tmp_path / 'private/writers.json')


def unloaded(argv, **kwargs):
    assert argv[:2] == ['launchctl', 'print']
    return SimpleNamespace(returncode=113, stderr='Could not find service "fixture" in domain for user gui')


def activate(root, tmp_path, **overrides):
    archive = tmp_path / 'backup.tar.gz'
    if not archive.exists():
        backup(root, archive)
    return enable(root, list(RETIRED_JOBS), backup_path=archive, quiesced=True, run=unloaded, **overrides)


def test_switch_requires_person_quiescence_all_jobs_backup_and_proven_absence(harness, tmp_path):
    before = snapshot(harness)
    archive = tmp_path / 'backup.tar.gz'
    with pytest.raises(Refused, match='Stop manual'):
        enable(harness, list(RETIRED_JOBS), backup_path=archive)
    with pytest.raises(Refused, match='all retired'):
        enable(harness, ['invented'], backup_path=archive, quiesced=True)
    with pytest.raises(Refused, match='verified'):
        enable(harness, list(RETIRED_JOBS), backup_path=archive, quiesced=True, run=unloaded)
    assert before == snapshot(harness)


def test_backup_and_writer_enable_disable_are_explicit_and_do_not_touch_harness(harness, tmp_path):
    before = snapshot(harness)
    archive = tmp_path / 'backup.tar.gz'
    metadata = backup(harness, archive)
    assert archive.stat().st_mode & 0o777 == 0o600
    with tarfile.open(archive) as saved:
        assert 'Career/harness/profile.yml' in saved.getnames()
        assert 'Career/applications/acme/2026-11_robot-intern' in saved.getnames()
    with pytest.raises(Refused, match='never replaced'):
        backup(harness, archive)
    def loaded(*args, **kwargs):
        return SimpleNamespace(returncode=0, stderr='')
    with pytest.raises(Refused, match='loaded'):
        enable(harness, RETIRED_JOBS, backup_path=archive, quiesced=True, run=loaded)
    assert not runtime.WRITER_CONFIG.exists()
    result = activate(harness, tmp_path)
    assert result['writer'] == 'career' and result['shared_lock'] is False
    assert not Workspace(harness).inspect()['read_only']
    entry = read_json(runtime.WRITER_CONFIG)['workspaces'][str(harness)]
    assert entry['backup'] == metadata
    assert Workflow(harness).root == harness / 'harness'
    assert Workflow(harness / 'harness').root == harness / 'harness'
    with pytest.raises(Refused, match='already'):
        activate(harness, tmp_path)
    disable(harness)
    assert Workspace(harness).inspect()['read_only']
    assert before == snapshot(harness)


def test_missing_corrupt_backup_and_unknown_service_state_never_enable(harness, tmp_path):
    archive = tmp_path / 'backup.tar.gz'
    with pytest.raises(Refused, match='verified'):
        enable(harness, RETIRED_JOBS, backup_path=archive, quiesced=True, run=unloaded)
    backup(harness, archive)
    def unknown(*args, **kwargs):
        return SimpleNamespace(returncode=1, stderr='permission denied')
    with pytest.raises(Refused, match='unproven'):
        enable(harness, RETIRED_JOBS, backup_path=archive, quiesced=True, run=unknown)
    archive.write_bytes(b'corrupt')
    with pytest.raises(Refused, match='verified'):
        enable(harness, RETIRED_JOBS, backup_path=archive, quiesced=True, run=unloaded)
    assert not runtime.WRITER_CONFIG.exists()


def test_pre_switch_and_rollback_guard_every_store(harness, tmp_path):
    before = snapshot(harness)
    paths = questions.Paths.for_workspace(harness)
    store = Store(paths.postings)
    actions = [lambda: Workflow(harness), lambda: store.write('acme--robot-intern', {'id':'oops'}),
               lambda: questions.add(paths, topic='other', title='Test', question='Test?'),
               lambda: write_json(paths.applications / 'test.json', {})]
    for action in actions:
        with pytest.raises(Refused, match='read-only'):
            action()
    assert snapshot(harness) == before
    activate(harness, tmp_path)
    workflow = Workflow(harness)
    disable(harness)
    for action in actions + [lambda: workflow.save_messages([])]:
        with pytest.raises(Refused, match='read-only'):
            action()
    assert snapshot(harness) == before


def test_nested_paths_questions_answers_chat_and_unknown_fields_survive(harness, tmp_path, monkeypatch):
    activate(harness, tmp_path)
    flow = make_system(harness / 'harness')
    preserved = {name:(flow.root / name).read_bytes() for name in ('profile.yml', 'STATE.md', 'WRITING.md')}
    flow.save({'id':'new-company--new-role', 'company':'New company', 'title':'New role', 'status':'new',
               'first_seen':'2026-11-01', 'custom_field':'keep'})
    assert flow.adir('new-company--new-role') == harness / 'applications/new-company/2026-11_new-role'
    pid = 'acme--robot-intern'
    seed(flow, pid, first_seen='2026-11-01', source_extension={'keep': [1, 2]})
    rec = flow.record(pid)
    rec['materials'] = {'application_dir': 'applications/acme/2026-11_robot-intern', 'custom': 'keep'}
    flow.save(rec)
    folder = harness / 'applications/acme/2026-11_robot-intern'
    assert flow.adir(pid) == folder
    assert Store(flow.root / 'data/postings').applications == harness / 'applications'
    paths = flow.question_paths()
    assert paths.applications == harness / 'applications'
    import workflow
    monkeypatch.setattr(workflow, 'Agents', lambda *args, **kwargs: flow.agents)
    q = questions.add(paths, topic='application', title='Answer', question='What did you build?', posting_id=pid,
                      applies_to={'posting_id':pid, 'form_question':'What did you build?'})
    questions.answer(paths, q['id'], 'A robot calibration tool', by='web')
    assert 'A robot calibration tool' in (folder / 'form_answers.md').read_text()
    assert not (flow.root / 'data/applications').exists()
    thread = flow.root / 'data/chat/thread.jsonl'
    thread.write_text(json.dumps({'n':7, 'from':'user', 'text':'Please check', 'posting_id':pid,
                                 'whatsapp_at':'keep', 'delivery_attempted_at':'keep', 'extra':{'a':1}})+'\n')
    message = flow.dispatch('chat', text='Checked', reply=True, resolve=7, posting_id=pid)
    assert message['n'] == 8
    prior = flow.messages()[0]
    assert prior['resolved_at'] and prior['whatsapp_at'] == 'keep' and prior['extra'] == {'a':1}
    assert not (flow.root / 'data/chat.json').exists()
    saved = flow.record(pid)
    assert saved['source_extension'] == {'keep':[1,2]} and saved['materials']['custom'] == 'keep'
    assert preserved == {name:(flow.root / name).read_bytes() for name in preserved}


def test_torn_chat_refuses_instead_of_dropping_old_bytes(harness, tmp_path):
    activate(harness, tmp_path)
    flow = Workflow(harness)
    before = snapshot(harness)
    with pytest.raises(Refused, match='chat thread'):
        flow.chat('hello')
    assert before == snapshot(harness)


def test_native_fill_review_submit_paths_and_durable_uncertain_intent(harness, tmp_path):
    activate(harness, tmp_path)
    flow = make_system(harness / 'harness')
    (flow.root / 'data/chat/thread.jsonl').write_text('')
    ready(flow)
    rec = flow.record('job-one')
    folder = flow.adir('job-one')
    assert folder.parent == harness / 'applications/job-one'
    assert rec['materials']['application_dir'] == flow.artifact('job-one')
    assert flow.review('job-one')['boxes']
    assert flow.gate('job-one') == []
    comment = flow.dispatch('chat', text='Please check my application', posting_id='job-one')
    assert 'resolve the application comment in chat' in flow.gate('job-one')
    flow.dispatch('chat', text='Checked', reply=True, resolve=comment['n'], posting_id='job-one')
    flow.dispatch('approve-submit', 'job-one', fill_digest=flow.review('job-one')['fill_digest'])
    flow.browser.show_confirmation = False
    with pytest.raises(Refused, match='positive confirmation'):
        flow.dispatch('submit', 'job-one')
    assert (folder / 'submit-intent.json').is_file()
    assert flow.record('job-one')['status'] == 'submission_unconfirmed'
    with pytest.raises(Refused):
        flow.dispatch('submit', 'job-one')
    assert flow.browser.clicks == ['Submit application']
    assert not (flow.root / 'data/applications').exists()


def test_legacy_fill_and_review_refuse_without_inheriting_approval(harness, tmp_path):
    activate(harness, tmp_path)
    flow = Workflow(harness)
    pid = 'acme--robot-intern'
    folder = flow.adir(pid)
    write_json(folder / 'form_fill.json', {'id':pid, 'fields':[{'label':'Email', 'value':'a@b.c'}]})
    write_json(folder / 'review.json', {'posting_id':pid, 'boxes':[{'key':'f-old', 'label':'Email', 'state':'approved'}]})
    before = snapshot(harness)
    for action in (lambda:flow.fill(pid), lambda:flow.review(pid), lambda:flow.gate(pid)):
        with pytest.raises(Refused) as caught:
            action()
        assert caught.value.code == 'HARNESS_REVIEW_REQUIRED'
    assert before == snapshot(harness)


def test_artifact_escape_and_malformed_registry_fail_closed(harness, tmp_path):
    for material in ('applications/../../escape', 'applications', str(tmp_path / 'outside')):
        with pytest.raises(Refused):
            application_dir(harness, {'id':'a', 'materials':{'application_dir':material}})
    runtime.WRITER_CONFIG.parent.mkdir()
    runtime.WRITER_CONFIG.write_text('[]')
    with pytest.raises(Refused) as caught:
        Workflow(harness)
    assert caught.value.code == 'WRITER_CONFIG'


def test_harness_clicked_at_and_historical_variants_keep_no_replay_guard(harness, tmp_path):
    activate(harness, tmp_path)
    flow = make_system(harness / 'harness')
    seed(flow, 'old-job')
    rec = flow.record('old-job')
    rec.update(status='ready', url=flow.record('job-one')['url'],
               submission={'clicked_at':'2026-11-01T12:00:00Z', 'old_receipt':'keep'})
    write_json(flow.root / 'data/postings/old-job.json', rec)
    carried = flow.record('old-job')
    assert carried['submission']['attempted_at'] == '2026-11-01T12:00:00Z'
    assert carried['status'] == 'submission_unconfirmed'
    flow.save(dict(carried, submission={}))
    assert flow.record('old-job')['submission']['old_receipt'] == 'keep'
    assert flow.duplicate_application(flow.record('job-one')) == 'old-job'
    for action in ('fill', 'submit'):
        with pytest.raises(Refused):
            flow.dispatch(action, 'old-job')
    assert flow.browser.opened == [] and flow.browser.clicks == []
    raw = read_json(flow.root / 'data/postings/old-job.json')
    raw.update(status='applied', submission={})
    write_json(flow.root / 'data/postings/old-job.json', raw)
    assert flow.duplicate_application(flow.record('job-one')) == 'old-job'


def test_questions_use_nested_navigation_and_sensitive_field_paths(harness, tmp_path):
    from workflow import digest
    activate(harness, tmp_path)
    flow = Workflow(harness)
    pid = 'acme--robot-intern'
    paths, folder = flow.question_paths(), flow.adir(pid)
    journal = {'moving': {'id':'uncertain-step'}, 'steps': []}
    write_json(folder / 'steps.json', journal)
    q = questions.add(paths, topic='application', title='Inspect navigation', question='Did the page move?',
                      kind='confirm', posting_id=pid, applies_to={'posting_id':pid,
                      'human_step':'NAVIGATION_UNCERTAIN', 'navigation_digest':digest(journal)})
    questions.answer(paths, q['id'], 'Confirmed', by='web')
    assert read_json(folder / 'steps.json')['moving'] is None
    write_json(folder / 'plan.json', {'rows':[{'name':'Employee detail', 'type':'password'}]})
    q = questions.add(paths, topic='application', title='Employee detail', question='Employee detail?',
                      posting_id=pid, applies_to={'posting_id':pid, 'form_question':'Employee detail'})
    with pytest.raises(questions.AskError, match='never collected'):
        questions.answer(paths, q['id'], 'do-not-save', by='web')
    assert questions.read_q(paths, q['id'])['answer'] is None


def test_cli_requires_a_person_and_server_refuses_before_creating_files(harness, tmp_path, monkeypatch):
    import serve
    import switch_over
    before = snapshot(harness)
    monkeypatch.setattr(switch_over.sys, 'argv', ['switch_over.py', 'disable', '--workspace', str(harness)])
    monkeypatch.setattr(switch_over.sys.stdin, 'isatty', lambda: False)
    with pytest.raises(Refused) as caught:
        switch_over.main()
    assert caught.value.code == 'PERSON_APPROVAL'
    monkeypatch.setattr(serve, 'WORKSPACE_ROOT', harness)
    monkeypatch.setattr(serve, 'TOKEN_PATH', harness / 'harness/.private/token')
    with pytest.raises(Refused, match='read-only'):
        serve.main(['--postings', str(harness / 'harness/data/postings')])
    assert snapshot(harness) == before
    assert not runtime.WRITER_CONFIG.exists()
