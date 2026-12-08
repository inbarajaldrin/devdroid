"""Review uses the existing storage importer; external effects refuse before IO."""
import environment
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import review_workspace
import runtime
from runtime import Refused, read_json, write_json
from test_migration import move
from test_existing_workspace import snapshot, harness
from workspace import Workspace


def test_review_copy_imports_data_without_changing_original_or_active_home(move, tmp_path, monkeypatch):
    source, active, operations, calls = move
    record_path = source / 'harness/data/postings/acme--robot-intern.json'
    record = read_json(record_path)
    record.setdefault('materials', {})['resume_pdf'] = str(source / 'applications/acme/2026-11_robot-intern/file.pdf')
    record_path.write_text(json.dumps(record))
    before = snapshot(source)
    def forbidden(*args, **kwargs):
        raise AssertionError('A review copy must not launch a provider or service')
    monkeypatch.setattr(subprocess, 'Popen', forbidden)
    target = tmp_path / 'review-copy'
    receipt = review_workspace.copy_for_review(source, target)
    assert receipt['external_effects'] is False and receipt['pointer_changed'] is False
    assert receipt['services_started'] is False and review_workspace.marker(target)
    original, copied = Workspace(source).inspect()['counts'], Workspace(target).inspect()['counts']
    # Old questions retire to private history; Questions starts clean after the move.
    assert {k: v for k, v in original.items() if 'questions' not in k} == {k: v for k, v in copied.items() if 'questions' not in k}
    assert read_json(target / '.private/history/question-move.json')['retired'] == original['questions']
    assert snapshot(source) == before and not active.exists() and not calls
    assert not runtime.WORKSPACE_CONFIG.exists()
    assert (target / 'profile.yml').read_bytes() == (source / 'harness/profile.yml').read_bytes()
    assert read_json(target / 'data/postings/acme--robot-intern.json')['materials']['resume_pdf'] == 'applications/acme/2026-11_robot-intern/file.pdf'
    assert not (target / '.private/services').exists()


def test_review_refuses_existing_or_overlapping_destination(move):
    source, active, *_ = move
    before = snapshot(source)
    for destination in (source, source / 'review', active):
        with pytest.raises(Refused):
            review_workspace.copy_for_review(source, destination)
    assert snapshot(source) == before and not active.exists()


def test_review_process_blocks_children_network_and_original_writes(tmp_path):
    root = tmp_path / 'review'; root.mkdir()
    private = root / '.private'; private.mkdir()
    (private / 'review-copy.json').write_text(json.dumps(dict(version=1, workspace=str(root.resolve()), external_effects=False)))
    original = tmp_path / 'original'; original.write_text('untouched')
    program = '''import json,socket,subprocess,sys
from pathlib import Path
from review_workspace import contain
from runtime import Refused
root=Path(sys.argv[1]);original=Path(sys.argv[2]);contain(root)
(root/'saved').write_text('copied preference')
codes=[]
for operation in (lambda:subprocess.Popen(['/fixture/never-start']),lambda:socket.socket().connect(('127.0.0.1',9)),lambda:original.write_text('changed')):
    try:operation()
    except Refused as error:codes.append(error.code)
    else:raise AssertionError('Review containment did not refuse')
print(json.dumps(codes))
'''
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parent), PYTHONDONTWRITEBYTECODE='1')
    result = subprocess.run([sys.executable, '-c', program, str(root), str(original)], env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ['REVIEW_COPY'] * 3
    assert original.read_text() == 'untouched' and (root / 'saved').read_text() == 'copied preference'
