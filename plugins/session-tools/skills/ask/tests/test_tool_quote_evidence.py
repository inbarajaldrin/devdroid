"""Receipt-correlated complete bodies in native tool calls, without shell interpretation."""
if __package__:
    from . import environment
else:
    import environment
import json
from pathlib import Path

import pytest

from test_context_history import history, claude, codex, SID
from context_history import inspect_history

BODY = ('A complete video answer.\nLiteral "quotes", backslash \\ and café.\n' + 'Detailed explanation. ' * 60)[:1020]
PROBE = {'messageId': 'WA-VIDEO-FIXTURE', 'text': BODY}
COMMAND = "MSG=$(cat <<'EOF'\n" + BODY + '\nEOF\n)\ntimeout 120 node ~/.devdroid/text/runtime/scripts/text.cjs send owner@lid "$MSG" --video /tmp/demo.mp4; echo rc=$?'
RESULT = json.dumps({'ok': True, 'id': PROBE['messageId']}) + '\nrc=0'


def transcript(tmp_path, harness, calls, compact=True):
    agent = 'claude' if harness == 'claude' else 'codex'
    rows = ([claude('system', uid='boundary', subtype='compact_boundary')] if agent == 'claude'
            else [codex('compacted', {'replacement_history': []})]) if compact else []
    parent = 'boundary' if compact else None
    for i, (command, output) in enumerate(calls):
        call_id = 'call' + str(i)
        if agent == 'claude':
            rows.append(claude('assistant', [{'type': 'tool_use', 'id': call_id, 'name': 'Bash', 'input': {'command': command}}], uid=call_id, parent=parent))
            if output is not None:
                rows.append(claude('user', [{'type': 'tool_result', 'tool_use_id': call_id, 'content': output}], uid='result' + str(i), parent=call_id))
                parent = 'result' + str(i)
            else:
                parent = call_id
        else:
            item = ({'type': 'custom_tool_call', 'call_id': call_id, 'input': command} if harness == 'codex-custom'
                    else {'type': 'function_call', 'call_id': call_id, 'arguments': json.dumps({'cmd': command})})
            rows.append(codex('response_item', item))
            if output is not None:
                rows.append(codex('response_item', {'type': 'custom_tool_call_output' if harness == 'codex-custom' else 'function_call_output', 'call_id': call_id, 'output': output}))
    return history(tmp_path, agent, rows)


@pytest.mark.parametrize('harness', ['claude', 'codex', 'codex-custom'])
def test_heredoc_variable_video_send_and_rc_receipt(tmp_path, monkeypatch, harness):
    assert len(BODY) == 1020
    file = transcript(tmp_path, harness, [(COMMAND, RESULT)])
    agent = 'claude' if harness == 'claude' else 'codex'
    assert inspect_history(SID, agent, PROBE) == {'compactedAt': 1792929600000, 'quoteInContext': True}
    original = Path.open
    with monkeypatch.context() as patch:
        def cached(path, *args, **kwargs):
            assert path != file, 'a repeated probe must use the revision cache'
            return original(path, *args, **kwargs)
        patch.setattr(Path, 'open', cached)
        assert inspect_history(SID, agent, PROBE)['quoteInContext'] is True
    # A different complete body for the same id needs its own comparison, even on a warm cache.
    assert inspect_history(SID, agent, {**PROBE, 'text': 'absent body'})['quoteInContext'] is False
    assert inspect_history(SID, agent, PROBE)['quoteInContext'] is True
    for cache in (tmp_path / '.cache/devdroid/quote-context').glob('*.json'):
        saved = cache.read_text()
        assert BODY not in saved and 'Detailed explanation.' not in saved
        assert PROBE['messageId'] not in saved


@pytest.mark.parametrize('harness', ['claude', 'codex', 'codex-custom'])
@pytest.mark.parametrize('form', ['inline', 'file', 'respond', 'post'])
def test_receipt_proof_does_not_depend_on_command_syntax(tmp_path, harness, form):
    commands = {'inline': 'arbitrary-cli --message "' + BODY + '"',
                'file': "cat > /tmp/message <<'EOF'\n" + BODY + '\nEOF\nnode text.cjs send chat --message-file /tmp/message',
                'respond': 'node text.cjs respond handle "' + BODY + '"',
                'post': 'post-to-chat --text "' + BODY + '"'}
    transcript(tmp_path, harness, [(commands[form], RESULT)])
    assert inspect_history(SID, 'claude' if harness == 'claude' else 'codex', PROBE)['quoteInContext'] is True


@pytest.mark.parametrize('harness', ['claude', 'codex', 'codex-custom'])
@pytest.mark.parametrize('refusal', ['no-result', 'wrong-id', 'id-only', 'partial', 'split-calls', 'ambiguous', 'escaped-body', 'failed', 'incomplete-probe'])
def test_receipt_without_same_call_complete_verbatim_text_is_not_proof(tmp_path, harness, refusal):
    calls = {
        'no-result': [(COMMAND, None)],
        'wrong-id': [(COMMAND, RESULT.replace(PROBE['messageId'], 'OTHER-ID'))],
        'id-only': [('node text.cjs send chat --message-file /tmp/old-message', RESULT)],
        'partial': [(COMMAND.replace(BODY, BODY[:200]), RESULT)],
        'split-calls': [(COMMAND, None), ('some other call', RESULT)],
        'ambiguous': [(COMMAND, RESULT), ('a different message', RESULT)],
        'escaped-body': [('send ' + json.dumps(BODY), RESULT)],
        'failed': [(COMMAND, RESULT.replace('true', 'false'))],
        'incomplete-probe': [(COMMAND, RESULT)],
    }[refusal]
    transcript(tmp_path, harness, calls)
    probe = {**PROBE, 'complete': False} if refusal == 'incomplete-probe' else PROBE
    assert inspect_history(SID, 'claude' if harness == 'claude' else 'codex', probe)['quoteInContext'] is False


@pytest.mark.parametrize('harness', ['claude', 'codex', 'codex-custom'])
def test_receipts_before_compaction_do_not_prove_visibility(tmp_path, harness):
    file = transcript(tmp_path, harness, [(COMMAND, RESULT)], compact=False)
    agent = 'claude' if harness == 'claude' else 'codex'
    assert inspect_history(SID, agent, PROBE)['quoteInContext'] is True
    marker = claude('system', uid='boundary', parent='result0', subtype='compact_boundary') if agent == 'claude' else codex('compacted', {'replacement_history': []})
    with file.open('a') as stream:
        stream.write(json.dumps(marker) + '\n')
    assert inspect_history(SID, agent, PROBE)['quoteInContext'] is False


@pytest.mark.parametrize('harness', ['claude', 'codex', 'codex-custom'])
def test_duplicate_result_cannot_overwrite_an_ambiguous_receipt(tmp_path, harness):
    file = transcript(tmp_path, harness, [(COMMAND, RESULT)])
    agent = 'claude' if harness == 'claude' else 'codex'
    assert inspect_history(SID, agent, PROBE)['quoteInContext'] is True
    row = (claude('user', [{'type':'tool_result','tool_use_id':'call0','content':RESULT}], uid='duplicate', parent='result0')
           if agent == 'claude' else codex('response_item', {'type':'function_call_output','call_id':'call0','output':RESULT}))
    with file.open('a') as stream:
        stream.write(json.dumps(row) + '\n')
    assert inspect_history(SID, agent, PROBE)['quoteInContext'] is False


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_text_block_receipt_is_native_output(tmp_path, harness):
    transcript(tmp_path, harness, [(COMMAND, [{'type':'text','text':RESULT}])])
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is True


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_receipt_proof_works_in_the_bounded_large_history_suffix(tmp_path, harness):
    from test_recent_history import large_history
    file = large_history(tmp_path, harness)
    extra = transcript(tmp_path / 'extra', harness, [(COMMAND, RESULT)], compact=False).read_text()
    rows = [json.loads(line) for line in extra.splitlines()]
    if harness == 'claude':
        rows[0]['parentUuid'] = 'answer'
    with file.open('a') as stream:
        stream.write(''.join(json.dumps(row) + '\n' for row in rows))
    assert inspect_history(SID, harness, PROBE) == {'compactedAt':1792929600000, 'quoteInContext':True}
