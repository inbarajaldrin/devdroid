"""Daily decisions retain company/month artifacts after a synthetic import."""
if __package__:
    from . import environment
else:
    import environment

import pytest

import daily
import runtime
from runtime import Refused, read_json, write_json
from test_migration import harness, move
from migration import preview as migration_preview, migrate
from test_workflow import make_system, seed
from workflow import Workflow, digest
from workspace import Workspace, application_dir

PID = 'fixture-company--robot-controls'
ARTIFACT = 'applications/fixture-company/2026-11_robot-controls-reviewed'


def files(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob('*')
            if path.is_file() and path.name != '.workflow.lock'}


@pytest.fixture
def imported_harness(move):
    source, root, operations, calls = move
    plan = migration_preview(source)
    migrate(plan, confirmation=plan['digest'], operations=operations)
    flow = make_system(root)
    write_json(root / 'data/chat.json', [{'n':1, 'from':'agent', 'text':'Fixture context', 'extension':{'keep':True}}])
    return root, flow


def prepared(root, flow, *, absolute=False):
    seed(flow, PID, first_seen='2026-11-12', source_extension={'owner': 'fixture', 'keep': [1, 2]})
    rec = flow.record(PID)
    folder = root / 'data' / ARTIFACT
    rec['materials'] = {'application_dir': str(folder) if absolute else ARTIFACT,
                        'owner_attachment': ARTIFACT + '/owner-evidence.bin'}
    flow.save(rec)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'owner-evidence.bin').write_bytes(b'fixture-owned artifact\x00\xff')
    flow.dispatch('pick', PID, decision='approved')
    flow.dispatch('fill', PID)
    if absolute:
        rec = flow.record(PID)
        rec['materials']['application_dir'] = str(folder)
        flow.save(rec)
    assert flow.adir(PID) == folder
    assert not (flow.root / 'applications').exists()
    return folder


@pytest.mark.parametrize('absolute', [False, True])
def test_daily_approval_publishes_to_recorded_company_month_folder(
        imported_harness, absolute):
    root, flow = imported_harness
    folder = prepared(root, flow, absolute=absolute)
    selected = root
    flow = Workflow(selected, browser=flow.browser, agents=flow.agents, text=flow.text)
    assert flow.root == root
    assert Workspace(selected).applications == root / 'data/applications'
    assert application_dir(flow.root, flow.record(PID)) == folder
    flow.dispatch('batch', operation='set', items=[{'id': PID, 'why': 'Fixture daily review'}])
    original = flow.record(PID)
    fill_bytes = (folder / 'form_fill.json').read_bytes()
    owned_bytes = (folder / 'owner-evidence.bin').read_bytes()
    thread = flow.root / 'data/chat.json'
    chat_bytes = thread.read_bytes()
    unrelated = (flow.root / 'data/postings/acme--robot-intern.json').read_bytes()
    shown = daily.preview(flow)
    assert [item['id'] for item in shown['items']] == [PID]
    item = shown['items'][0]
    assert item['fill'] == flow.fill(PID)
    assert item['record']['materials'] == original['materials']
    assert item['fill_digest'] == digest(flow.fill(PID))
    assert not item['holds']
    assert not original['ruling'].get('submit_digest')
    no_actions = (len(flow.browser.writes), len(flow.browser.clicks), len(flow.agents.messages), len(flow.text.messages))
    result = daily.approve(flow, [{'id': PID, 'seen': item['seen']}], shown['batch_digest'], by='web')
    assert result['approved'] == [PID]
    saved = flow.record(PID)
    assert saved['ruling']['submit_digest'] == item['fill_digest']
    assert saved['materials'] == original['materials']
    assert saved['source_extension'] == original['source_extension']
    assert all(box['state'] == 'approved' for box in read_json(folder / 'review.json')['boxes'])
    assert flow.review(PID)['fill_digest'] == item['fill_digest']
    assert (folder / 'form_fill.json').read_bytes() == fill_bytes
    assert (folder / 'owner-evidence.bin').read_bytes() == owned_bytes
    assert thread.read_bytes() == chat_bytes
    assert (flow.root / 'data/postings/acme--robot-intern.json').read_bytes() == unrelated
    assert not flow.gate(PID)
    assert (root / 'data/applications/TRACKER.md').is_file()
    assert no_actions == (len(flow.browser.writes), len(flow.browser.clicks), len(flow.agents.messages), len(flow.text.messages))
    assert not (flow.root / 'applications').exists()
    assert (root / 'data').is_dir()
    assert not (root / 'applications' / PID).exists()


def test_stale_imported_preview_refuses_without_publishing_decisions(imported_harness):
    root, flow = imported_harness
    folder = prepared(root, flow)
    shown = daily.preview(flow, [PID])
    flow.dispatch('box', PID, name='Why this role?', decision='edit',
                  value='A personally corrected fixture answer.', by='web')
    before = files(root)
    with pytest.raises(Refused) as error:
        daily.approve(flow, shown['items'], shown['batch_digest'], by='web')
    assert error.value.code == 'STALE_APPROVAL'
    assert files(root) == before
    assert not flow.record(PID)['ruling'].get('submit_digest')
    assert flow.adir(PID) == folder
    assert not (flow.root / 'applications').exists()
    assert not flow.browser.clicks



def test_imported_chat_comment_holds_daily_approval_without_mutation(imported_harness):
    root, flow = imported_harness
    folder = prepared(root, flow)
    flow.chat(text='Please check this application before approval.', by='web', posting_id=PID)
    shown = daily.preview(flow, [PID])
    assert 'Resolve the application comment in chat' in shown['items'][0]['holds']
    before = files(root)
    with pytest.raises(Refused) as error:
        daily.approve(flow, shown['items'], shown['batch_digest'], by='web')
    assert error.value.code == 'DAILY_HOLD'
    assert files(root) == before
    assert not flow.record(PID)['ruling'].get('submit_digest')
    assert folder == flow.adir(PID)
    assert (flow.root / 'data/chat.json').is_file()
    assert not (flow.root / 'applications').exists()
