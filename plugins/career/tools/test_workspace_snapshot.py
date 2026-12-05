"""Approval staging retains workspace layout without granting another writer."""
from concurrent.futures import ThreadPoolExecutor

import pytest
import runtime
from runtime import Refused, read_json, writable_snapshot, write_json
from test_existing_workspace import harness, snapshot
from test_harness_writer import activate, writer_registry
from test_workflow import make_system
from workflow import Workflow


def test_read_only_harness_cannot_be_staged(harness):
    before = snapshot(harness)
    with pytest.raises(Refused, match='read-only'):
        with writable_snapshot(harness):
            pytest.fail('Staging must not bypass source ownership')
    assert snapshot(harness) == before
    assert not runtime.WRITER_CONFIG.exists()


def test_harness_snapshot_keeps_applications_jsonl_stops_and_legacy_guards(harness, tmp_path):
    activate(harness, tmp_path)
    flow = make_system(harness / 'harness')
    (flow.root / 'data/chat/thread.jsonl').write_text('')
    flow.dispatch('pick', 'job-one', decision='approved')
    flow.dispatch('fill', 'job-one')
    write_json(flow.root / '.private/human-stops.json', ['Saved private stop'])
    write_json(flow.root / 'data/postings/old.json', {
        'id':'old', 'company':'Other', 'title':'Older role', 'status':'ready',
        'submission':{'clicked_at':'2026-11-01T00:00:00Z'}})
    before, registry = snapshot(harness), runtime.WRITER_CONFIG.read_bytes()
    with writable_snapshot(flow.root) as staged_home:
        staged = Workflow(staged_home, browser=flow.browser, agents=flow.agents, text=flow.text)
        assert staged.harness == staged_home
        assert staged.root == staged_home / 'harness'
        assert not runtime.writer_enabled(staged_home)
        assert read_json(staged.root / '.private/human-stops.json') == ['Saved private stop']
        assert staged.messages() == []
        assert staged.fill('job-one') == flow.fill('job-one')
        assert staged.review('job-one') == flow.review('job-one')
        assert staged.material_digest(staged.record('job-one')) == flow.material_digest(flow.record('job-one'))
        assert staged.record('old')['submission']['attempted_at'] == '2026-11-01T00:00:00Z'
        staged.box(staged.record('job-one'), 'Why this role?', 'approve', by='web')
        staged.approve(staged.record('job-one'), by='web', fill_digest=staged.review('job-one')['fill_digest'])
        assert staged.gate('job-one') == []
        relative = staged.adir('job-one').relative_to(staged_home)
        assert harness / relative == flow.adir('job-one')
        assert staged.review('job-one')['boxes'] != flow.review('job-one')['boxes']
        # Authorization is local to this execution context, not a registry grant.
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pytest.raises(Refused, match='read-only'):
                pool.submit(Workflow, staged_home).result()
        assert before == snapshot(harness)
        assert registry == runtime.WRITER_CONFIG.read_bytes()
    assert not staged_home.exists()
    assert runtime._WRITE_SNAPSHOTS.get() == ()
    assert before == snapshot(harness)
    assert flow.browser.clicks == []


def test_native_snapshot_and_exception_cleanup(tmp_path):
    flow = make_system(tmp_path)
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match='staged refusal'):
        with writable_snapshot(flow.root) as staged_home:
            staged = Workflow(staged_home, browser=flow.browser, agents=flow.agents, text=flow.text)
            assert staged.harness is None and staged.root == staged_home
            staged.save_messages([{'n':1, 'from':'user', 'text':'only in staging'}])
            raise ValueError('staged refusal')
    assert not staged_home.exists()
    assert runtime._WRITE_SNAPSHOTS.get() == ()
    assert before == snapshot(tmp_path)


def test_snapshot_materializes_links_and_refuses_absolute_source_artifacts(harness, tmp_path):
    activate(harness, tmp_path)
    flow = make_system(harness / 'harness')
    original = harness / 'applications/acme/2026-11_robot-intern'
    write_json(original / 'review.json', {'boxes':[]})
    (flow.root / 'data/questions/linked.json').symlink_to(flow.root / 'data/postings/job-one.json')
    rec = flow.record('job-one')
    rec['materials'] = {'application_dir':str(original)}
    flow.save(rec)
    before = snapshot(harness)
    with writable_snapshot(harness) as staged_home:
        staged = Workflow(staged_home, browser=flow.browser, agents=flow.agents, text=flow.text)
        copied = staged.root / 'data/questions/linked.json'
        assert not copied.is_symlink()
        write_json(copied, {'id':'local-change'})
        with pytest.raises(Refused, match='stay in their workspace'):
            staged.adir('job-one')
    assert before == snapshot(harness)


def test_copy_failure_never_installs_snapshot_authorization(tmp_path, monkeypatch):
    flow = make_system(tmp_path)
    before = snapshot(tmp_path)
    def fail(*args, **kwargs):
        raise runtime.shutil.Error('unreadable source input')
    monkeypatch.setattr(runtime.shutil, 'copytree', fail)
    with pytest.raises(Refused) as caught:
        with writable_snapshot(flow.root):
            pytest.fail('Copy failure must stop staging')
    assert caught.value.code == 'WORKSPACE_SNAPSHOT'
    assert runtime._WRITE_SNAPSHOTS.get() == ()
    assert before == snapshot(tmp_path)


def test_snapshot_measures_and_retains_arbitrary_extension_inputs(tmp_path):
    for name in ('site/input.json', 'portfolio/video.bin', '.git/extension-input',
                 '.venv/custom-input', 'node_modules/custom/input.js', 'recipes/reader.js'):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'extension input')
    measured = runtime.measure_snapshot(tmp_path)
    assert measured['bytes'] == 6 * len(b'extension input')
    with writable_snapshot(tmp_path) as staged:
        for source in tmp_path.rglob('*'):
            if source.is_file():
                assert (staged / source.relative_to(tmp_path)).read_bytes() == source.read_bytes()


@pytest.mark.parametrize('limit', ['bytes', 'entries'])
def test_snapshot_budget_refuses_before_copying(tmp_path, monkeypatch, limit):
    (tmp_path / 'large-input').write_bytes(b'x' * 64)
    before = snapshot(tmp_path)
    monkeypatch.setattr(runtime.shutil, 'copytree', lambda *a, **kw: pytest.fail('Oversized state must not be copied'))
    options = {'max_bytes':32} if limit == 'bytes' else {'max_entries':1}
    with pytest.raises(Refused) as caught:
        with writable_snapshot(tmp_path, **options):
            pytest.fail('Budget must refuse staging')
    assert caught.value.code == 'SNAPSHOT_BUDGET'
    assert before == snapshot(tmp_path)
    assert runtime._WRITE_SNAPSHOTS.get() == ()


@pytest.mark.parametrize('growth', ['bytes', 'entries'])
def test_snapshot_rechecks_budget_if_source_grows(tmp_path, monkeypatch, growth):
    (tmp_path / 'input').write_bytes(b'x')
    measure = runtime.measure_snapshot
    def grow(*args, **kwargs):
        result = measure(*args, **kwargs)
        if growth == 'bytes':
            (tmp_path / 'input').write_bytes(b'x' * 64)
        else:
            (tmp_path / 'added').write_bytes(b'')
        return result
    monkeypatch.setattr(runtime, 'measure_snapshot', grow)
    with pytest.raises(Refused) as caught:
        with writable_snapshot(tmp_path, max_bytes=32, max_entries=2):
            pytest.fail('Growth must refuse staging')
    assert caught.value.code == 'SNAPSHOT_BUDGET'
    assert runtime._WRITE_SNAPSHOTS.get() == ()


def test_snapshot_refuses_cyclic_and_non_file_inputs(tmp_path):
    import os
    (tmp_path / 'cycle').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(Refused, match='cycles'):
        runtime.measure_snapshot(tmp_path)
    (tmp_path / 'cycle').unlink()
    os.mkfifo(tmp_path / 'pipe')
    with pytest.raises(Refused, match='not a regular file'):
        runtime.measure_snapshot(tmp_path)
