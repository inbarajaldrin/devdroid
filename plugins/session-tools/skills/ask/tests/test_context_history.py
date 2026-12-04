"""Synthetic transcripts only: context inspection never delivers or opens a socket."""
if __package__:
    from . import environment
else:
    import environment
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest
from test_ask import ask
from test_named_agents import SID
from context_history import inspect_history

BODY = 'Full answer with a line break.\n' + 'Long quoted text. ' * 60 + 'café at the end.'
PROBE = {"messageId": "WA-SENT-FIXTURE", "deliveryId": "delivery-fixture", "text": BODY}


def claude(kind, content=None, uid="a", parent=None, **extra):
    row = dict(type=kind, uuid=uid, parentUuid=parent, isSidechain=False,
               timestamp="2026-10-25T12:00:00Z", **extra)
    if content is not None:
        row["message"] = {"role": kind, "content": content}
    return row


def codex(kind, payload):
    return {"timestamp": "2026-10-25T12:00:00Z", "type": kind, "payload": payload}


def message(body, role="assistant"):
    return {"type": "message", "role": role, "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": body}]}


def history(tmp_path, harness, rows):
    file = (tmp_path / '.claude/projects/fixture' / (SID + '.jsonl') if harness == 'claude'
            else tmp_path / '.codex/sessions/2026/10/25' / ('rollout-2026-10-25T12-00-00-' + SID + '.jsonl'))
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
    return file


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_inspect_current_full_message_and_notice_new_compactions(tmp_path, harness):
    rows = ([claude('assistant', BODY)] if harness == 'claude' else [codex('response_item', message(BODY))])
    file = history(tmp_path, harness, rows)
    assert inspect_history(SID, harness, PROBE) == {'compactedAt': 0, 'quoteInContext': True}
    boundary = (claude('system', uid='b', parent='a', subtype='compact_boundary') if harness == 'claude'
                else codex('compacted', {'message': 'Short summary', 'replacement_history': [message('Short summary', 'user')]}))
    with file.open('a') as stream:
        stream.write(json.dumps(boundary) + '\n')
    assert inspect_history(SID, harness, PROBE) == {'compactedAt': 1792929600000, 'quoteInContext': False}
    # Replacement/truncation must not keep a cached presence result.
    file.write_text(json.dumps(rows[0]) + '\n')
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is True


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_tool_send_json_and_tool_receipt_are_context(tmp_path, harness):
    payload = {'cmd': 'respond', 'deliveryId': PROBE['deliveryId'], 'message': BODY}
    if harness == 'claude':
        rows = [claude('assistant', [{'type': 'tool_use', 'id': 'tool1', 'name': 'text', 'input': payload}])]
    else:
        rows = [codex('response_item', {'type': 'function_call', 'call_id': 'tool1', 'name': 'text', 'arguments': json.dumps(payload)})]
    file = history(tmp_path, harness, rows)
    # Codex tool arguments are themselves JSON strings, so escaped text may be nested.
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is False
    receipt = json.dumps({'ok': True, 'id': PROBE['messageId']})
    rows = ([claude('user', [{'type': 'tool_result', 'tool_use_id': 'tool1', 'content': receipt}])]
            if harness == 'claude' else [codex('response_item', {'type': 'function_call_output', 'call_id': 'tool1', 'output': receipt})])
    with file.open('a') as stream:
        stream.write(json.dumps(dict(rows[0], **({'uuid':'result','parentUuid':'a'} if harness == 'claude' else {}))) + '\n')
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is True
    file.write_text(json.dumps(rows[0]) + '\n')
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is False
    assert inspect_history(SID, harness, {'messageId':PROBE['messageId']})['quoteInContext'] is False


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_delivery_input_or_snippet_or_metadata_does_not_prove_answer_visible(tmp_path, harness):
    text = '[reply-to handle: delivery-fixture]\n' + BODY[:140]
    rows = ([claude('user', text), dict(type='queue-operation', content=BODY)] if harness == 'claude'
            else [codex('response_item', message(text, 'user')), codex('event_msg', {'type': 'agent_message', 'message': BODY})])
    history(tmp_path, harness, rows)
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is False


def test_claude_active_branch_excludes_abandoned_and_sidechain_messages(tmp_path):
    history(tmp_path, 'claude', [claude('user', 'root', uid='root'),
        claude('assistant', BODY, uid='abandoned', parent='root'),
        claude('assistant', 'current', uid='current', parent='root'),
        dict(claude('assistant', BODY, uid='side', parent='current'), isSidechain=True)])
    assert inspect_history(SID, probe=PROBE)['quoteInContext'] is False


def test_claude_queued_input_without_a_correlated_send_is_not_proof(tmp_path):
    history(tmp_path, 'claude', [claude('assistant', 'old'),
        claude('system', uid='b', parent='a', subtype='compact_boundary'),
        claude('user', PROBE['messageId'], uid='summary', parent='b', isCompactSummary=True),
        dict(claude('attachment', uid='q', parent='summary'), attachment={'type': 'queued_command', 'prompt': BODY})])
    assert inspect_history(SID, probe=PROBE)['quoteInContext'] is False


def test_claude_system_parents_and_trailing_metadata_do_not_hide_current_messages(tmp_path):
    history(tmp_path, 'claude', [claude('assistant', BODY, uid='answer'),
        claude('progress', uid='progress', parent='answer'),
        claude('user', 'follow up', uid='current', parent='progress'),
        claude('user', 'metadata', uid='meta', parent=None, isMeta=True)])
    assert inspect_history(SID, probe=PROBE)['quoteInContext'] is True


def test_claude_summary_needs_the_complete_body_not_a_reference(tmp_path):
    rows = [claude('assistant', BODY), claude('system', uid='b', parent='a', subtype='compact_boundary'),
            claude('user', PROBE['messageId'] + ': short summary', uid='summary', parent='b', isCompactSummary=True)]
    file = history(tmp_path, 'claude', rows)
    assert inspect_history(SID, probe=PROBE)['quoteInContext'] is False
    rows[-1]['message']['content'] = 'Complete retained quote:\n' + BODY
    file.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    assert inspect_history(SID, probe=PROBE)['quoteInContext'] is False


def test_codex_replacement_and_rollback(tmp_path):
    file = history(tmp_path, 'codex', [codex('compacted', {'message': 'summary', 'replacement_history': [message(BODY)]})])
    assert inspect_history(SID, 'codex', PROBE)['quoteInContext'] is True
    history(tmp_path, 'codex', [codex('response_item', message('request', 'user')),
        codex('response_item', message(BODY)), codex('event_msg', {'type': 'thread_rolled_back', 'num_turns': 1})])
    assert inspect_history(SID, 'codex', PROBE)['quoteInContext'] is None
    archived = tmp_path / '.codex/archived_sessions' / file.name
    archived.parent.mkdir()
    file.rename(archived)
    assert inspect_history(SID, 'codex', PROBE)['quoteInContext'] is None


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_missing_corrupt_and_partial_history(tmp_path, harness):
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is None
    rows = [claude('assistant', BODY)] if harness == 'claude' else [codex('response_item', message(BODY))]
    file = history(tmp_path, harness, rows)
    with file.open('a') as stream:
        stream.write('{"type":')
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is None
    file.write_text('bad record\n' + json.dumps(rows[0]) + '\n')
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is None


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_public_inspect_checks_history_without_delivery(tmp_path, harness):
    history(tmp_path, harness, [claude('assistant', BODY)] if harness == 'claude' else [codex('response_item', message(BODY))])
    probe = tmp_path / 'probe.json'
    probe.write_text(json.dumps(PROBE))
    if harness == 'codex':
        out = io.StringIO()
        with patch('sys.argv', ['ask.py', '--codex', '--session', SID, '--exact', '--inspect', '--context-file', str(probe)]), \
             patch.object(ask, 'ensure_codex_daemon', side_effect=AssertionError('daemon forbidden')), \
             patch.object(ask.subprocess, 'run', side_effect=AssertionError('harness forbidden')), redirect_stdout(out):
            ask.main()
        output = out.getvalue()
    else:
        out = io.StringIO()
        with patch('sys.argv', ['ask.py', '--session', SID, '--exact', '--inspect', '--context-file', str(probe)]), \
             patch.object(ask, 'native_roster', return_value=[{'sessionId': SID, 'name': 'fixture'}]), \
             patch.object(ask, 'session_continuation', return_value=None), \
             patch.object(ask, 'moved_away', return_value=None), \
             patch.object(ask, 'direct_socket_send', side_effect=AssertionError('delivery forbidden')), redirect_stdout(out):
            ask.main()
        output = out.getvalue()
    assert json.loads(output)['quoteInContext'] is True


@pytest.mark.parametrize('codex_flag', [[], ['--codex']])
def test_remote_inspection_forwards_probe_as_stdin_data(tmp_path, codex_flag):
    probe = tmp_path / 'probe.json'
    probe.write_text(json.dumps(PROBE))
    from types import SimpleNamespace
    receipt = json.dumps({'stdout': '{"quoteInContext":true}\n', 'stderr': ''})
    with patch('sys.argv', ['ask.py', *codex_flag, '--session', SID, '--host', 'fixture-host', '--inspect', '--context-file', str(probe)]), \
         patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=receipt)) as run, \
         patch.object(ask, 'native_self_identity', return_value=None), \
         patch.object(ask, 'native_roster', side_effect=AssertionError('local roster forbidden')), redirect_stdout(io.StringIO()), pytest.raises(SystemExit) as stopped:
        ask.main()
    assert stopped.value.code == 0
    request = json.loads(run.call_args.kwargs['input'])
    assert request['context'] == PROBE
    assert '--context-file' not in request['argv']
    assert str(probe) not in request['argv']
    assert BODY not in ' '.join(run.call_args.args[0])


def test_moved_claude_context_is_read_on_its_host_even_without_local_roster(tmp_path):
    probe = tmp_path / 'probe.json'
    probe.write_text(json.dumps(PROBE))
    with patch('sys.argv', ['ask.py', '--session', SID, '--exact', '--inspect', '--context-file', str(probe)]), \
         patch.object(ask, 'native_roster', return_value=None), \
         patch.object(ask, 'session_continuation', return_value=None), \
         patch.object(ask, 'moved_away', return_value='fixture-host'), \
         patch.object(ask, 'session_inbox', return_value=None), \
         patch.object(ask, '_pid_alive', return_value=False), \
         patch.object(ask, 'remote_ask', side_effect=SystemExit(0)) as remote:
        with pytest.raises(SystemExit):
            ask.main()
    assert remote.call_args.args[0].host == 'fixture-host'
    assert remote.call_args.args[0].context_file == str(probe)
