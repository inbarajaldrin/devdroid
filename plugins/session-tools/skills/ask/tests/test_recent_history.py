"""Large synthetic transcripts; no harnesses or user state."""
if __package__:
    from . import environment
else:
    import environment
import json
import time

import pytest

from test_context_history import history, claude, codex, message, SID, BODY, PROBE
import context_history
from history_source import Reader


def large_history(tmp_path, harness, distance=4800 * 1024):
    file = history(tmp_path, harness, [claude('assistant', 'old')] if harness == 'claude'
                   else [codex('session_meta', {'id': SID})])
    marker = (claude('system', uid='boundary', subtype='compact_boundary') if harness == 'claude'
              else codex('compacted', {'replacement_history': []}))
    answer = (claude('assistant', BODY, uid='answer', parent='boundary') if harness == 'claude'
              else codex('response_item', message(BODY)))
    with file.open('ab') as stream:
        stream.truncate(349 * 1024 * 1024 - distance)
        stream.seek(0, 2)
        # Pre-boundary rows must never be decoded, even when over 1 MiB each.
        stream.write(b'\n' + json.dumps(claude('progress', 'x' * (1100 * 1024))).encode() + b'\n')
        stream.write(json.dumps(marker).encode() + b'\n')
        # Complete, large rows between the marker and answer are still validated.
        for i in range(3):
            stream.write(json.dumps({'type': 'progress', 'data': 'x' * (1500 * 1024)}).encode() + b'\n')
        stream.write(json.dumps(answer).encode() + b'\n')
    return file


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_recent_boundary_and_quote_in_huge_history(tmp_path, monkeypatch, harness):
    file = large_history(tmp_path, harness)
    original = json.loads
    def decode(value, *args, **kwargs):
        assert '"old"' not in str(value) and '"content": "xxx' not in str(value)
        return original(value, *args, **kwargs)
    monkeypatch.setattr(json, 'loads', decode)
    started = time.monotonic()
    assert context_history.inspect_history(SID, harness) == {'compactedAt': 1792929600000}
    assert context_history.inspect_history(SID, harness, PROBE) == {'compactedAt': 1792929600000, 'quoteInContext': True}
    assert time.monotonic() - started < 1.5
    # Cache invalidation still sees a new boundary.
    with file.open('ab') as stream:
        row = claude('system', uid='new', parent='answer', subtype='compact_boundary') if harness == 'claude' else codex('compacted', {})
        stream.write(json.dumps(row).encode() + b'\n')
    assert context_history.inspect_history(SID, harness, PROBE)['quoteInContext'] is False


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_suffix_limits_deadline_and_changes_are_unknown(tmp_path, monkeypatch, harness):
    file = large_history(tmp_path, harness)
    with monkeypatch.context() as patch:
        patch.setattr(context_history, 'MAX_HISTORY_BYTES', 256 * 1024)
        # The quote itself fits, even though compaction and earlier context do not.
        assert context_history.inspect_history(SID, harness, PROBE)['quoteInContext'] is True
        assert context_history.inspect_history(SID, harness)['compactedAt'] is None
    with monkeypatch.context() as patch:
        patch.setattr(context_history, 'MAX_SECONDS', -1)
        assert context_history.inspect_history(SID, harness, PROBE)['quoteInContext'] is None
    with monkeypatch.context() as patch:
        patch.setattr(Reader, 'stable', lambda self: False)
        assert context_history.inspect_history(SID, harness, PROBE)['quoteInContext'] is None
    with file.open('ab') as stream:
        stream.write(b'{"type":')
    assert context_history.inspect_history(SID, harness, PROBE)['quoteInContext'] is None
