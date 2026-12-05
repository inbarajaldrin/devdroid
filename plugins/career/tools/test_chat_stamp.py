"""UI invalidation follows the active chat format without incidental receipts."""
import json
import os

import pytest
import runtime
from runtime import write_json
from test_existing_workspace import harness
from test_workflow import api, make_system


@pytest.fixture(params=['native', 'harness'])
def system(request, harness, tmp_path, monkeypatch):
    if request.param == 'harness':
        monkeypatch.setattr(runtime, 'WRITER_CONFIG', tmp_path / 'private/writers.json')
        write_json(runtime.WRITER_CONFIG, {'version':1, 'workspaces':{str(harness):{'writer':'career'}}})
        root = harness / 'harness'
        (root / 'data/chat/thread.jsonl').write_text('')
    else:
        root = tmp_path / 'native'
        root.mkdir()
    return make_system(root)


def test_stamp_changes_for_chat_only_updates_and_preserves_other_state(system, api):
    chat = system.root / ('data/chat/thread.jsonl' if system.harness else 'data/chat.json')
    message = {'n':1, 'from':'agent', 'text':'Synthetic reply', 'delivery_error':'pending'}
    chat.parent.mkdir(parents=True, exist_ok=True)
    def publish(row):
        previous = chat.stat().st_mtime_ns if chat.exists() else 0
        chat.write_text(json.dumps(row) + '\n' if system.harness else json.dumps([row]))
        stat = chat.stat()
        os.utime(chat, ns=(stat.st_atime_ns, max(stat.st_mtime_ns, previous + 1_000_000)))
    publish(message)
    watched = [*system.root.rglob('*.json'), *system.adir('job-one').glob('*.json')]
    other = {p:p.read_bytes() for p in watched if p != chat}
    first = api('GET', '/stamp')[1]['stamp']
    publish(dict(message, delivery_error='resolved', resolved_at='2026-12-01T00:00:00Z'))
    assert api('GET', '/stamp')[1]['stamp'] != first
    assert other == {p:p.read_bytes() for p in other}
    assert not (system.root / 'data/notifications.json').exists()
    assert api('GET', '/chat/page')[1]['messages'][0]['delivery_error'] == 'resolved'
    assert system.browser.clicks == [] and system.text.messages == []
