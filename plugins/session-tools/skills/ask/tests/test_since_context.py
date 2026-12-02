"""A bounded active suffix proves recent questions without the earlier compaction."""
import datetime
import json
import io
from contextlib import redirect_stdout
from unittest.mock import patch

import pytest

from test_context_history import history, claude, codex, message, SID
from test_tool_quote_evidence import BODY, PROBE, COMMAND, RESULT
from context_history import inspect_history

SINCE = 1792929600000


def stamped(row, when):
    return dict(row, timestamp=datetime.datetime.fromtimestamp(when / 1000, datetime.timezone.utc).isoformat())


def long_suffix(tmp_path, harness, tool=True):
    initial = claude('system', uid='boundary', subtype='compact_boundary') if harness == 'claude' else codex('compacted', {'replacement_history':[]})
    file = history(tmp_path, harness, [claude('user', 'old', uid='old')] if harness == 'claude' else [codex('session_meta', {'id':SID})])
    with file.open('ab') as stream:
        stream.truncate(343 * 1024 * 1024)
        stream.seek(0, 2)
        stream.write(b'\n' + json.dumps(stamped(initial, SINCE - 60000)).encode() + b'\n')
        parent = 'boundary'
        for i, megabytes in enumerate([3, 3, 3, 2]):
            uid = 'large' + str(i)
            row = (claude('assistant', 'x' * (megabytes * 1024 * 1024), uid=uid, parent=parent) if harness == 'claude'
                   else codex('response_item', {**message('x' * (megabytes * 1024 * 1024)), 'turn_id':'old-turn'}))
            stream.write(json.dumps(stamped(row, SINCE - 4000 + 1000 * i)).encode() + b'\n')
            parent = uid
        if harness == 'claude':
            rows = [claude('assistant', [{'type':'tool_use','id':'tool','input':{'command':COMMAND}}] if tool else BODY, uid='answer', parent=parent)]
            if tool:
                rows.append(claude('user', [{'type':'tool_result','tool_use_id':'tool','content':RESULT}], uid='result', parent='answer'))
        else:
            rows = [codex('event_msg', {'type':'task_started','turn_id':'recent-turn'}),
                    codex('response_item', {'type':'function_call','call_id':'tool','arguments':json.dumps({'cmd':COMMAND})} if tool else message(BODY))]
            if tool:
                rows.append(codex('response_item', {'type':'function_call_output','call_id':'tool','output':RESULT}))
        for i, row in enumerate(rows):
            stream.write(json.dumps(stamped(row, SINCE + i + 100)).encode() + b'\n')
    return file


@pytest.mark.parametrize('harness', ['claude', 'codex'])
@pytest.mark.parametrize('tool', [True, False])
def test_old_compaction_beyond_window_does_not_hide_recent_proofs(tmp_path, harness, tool):
    long_suffix(tmp_path, harness, tool)
    result = inspect_history(SID, harness, PROBE, since=SINCE)
    assert result == {'compactedAt':None, 'since':SINCE, 'compactedSince':False, 'quoteInContext':True}
    assert inspect_history(SID, harness, since=SINCE) == {'compactedAt':None, 'since':SINCE, 'compactedSince':False}
    # The same revision cache must not reuse a newer briefing's coverage for an older one.
    older = inspect_history(SID, harness, PROBE, since=SINCE - 60000)
    assert older['compactedSince'] is None and older['quoteInContext'] is True
    assert inspect_history(SID, harness, PROBE, since=SINCE)['compactedSince'] is False
    assert inspect_history(SID, harness, PROBE)['quoteInContext'] is True


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_a_later_active_compaction_restores_briefing_and_quote(tmp_path, harness):
    file = long_suffix(tmp_path, harness)
    row = (claude('system', uid='new', parent='result', subtype='compact_boundary') if harness == 'claude'
           else codex('compacted', {'replacement_history':[]}))
    with file.open('a') as stream:
        stream.write(json.dumps(stamped(row, SINCE + 1000)) + '\n')
    assert inspect_history(SID, harness, PROBE, since=SINCE) == {'compactedAt':SINCE + 1000, 'since':SINCE, 'compactedSince':True, 'quoteInContext':False}


def test_a_gap_inside_the_claude_suffix_is_unknown(tmp_path):
    file = long_suffix(tmp_path, 'claude')
    with file.open('a') as stream:
        stream.write(json.dumps(stamped(claude('user', 'follow up', uid='latest', parent='missing-parent'), SINCE + 500)) + '\n')
    assert inspect_history(SID, probe=PROBE, since=SINCE) == {'compactedAt':None, 'since':SINCE, 'compactedSince':None, 'quoteInContext':None}


def test_claude_rewind_excludes_abandoned_send_and_boundary(tmp_path):
    file = long_suffix(tmp_path, 'claude')
    with file.open('a') as stream:
        stream.write(json.dumps(stamped(claude('system', uid='abandoned-boundary', parent='large3', subtype='compact_boundary'), SINCE + 300)) + '\n')
        stream.write(json.dumps(stamped(claude('user', 'current', uid='current', parent='result'), SINCE + 400)) + '\n')
    result = inspect_history(SID, probe=PROBE, since=SINCE)
    assert result['quoteInContext'] is True and result['compactedSince'] is False
    with file.open('a') as stream:
        stream.write(json.dumps(stamped(claude('user', 'rewind', uid='rewind', parent='large3'), SINCE + 500)) + '\n')
    assert inspect_history(SID, probe=PROBE, since=SINCE)['quoteInContext'] is not True


def test_sidechains_cannot_supply_a_boundary_or_quote(tmp_path):
    file = long_suffix(tmp_path, 'claude', tool=False)
    with file.open('a') as stream:
        row = dict(claude('system', uid='side', parent='answer', subtype='compact_boundary'), isSidechain=True)
        stream.write(json.dumps(stamped(row, SINCE + 500)) + '\n')
    assert inspect_history(SID, probe=PROBE, since=SINCE)['compactedSince'] is False


@pytest.mark.parametrize('harness', ['claude', 'codex'])
def test_short_coverage_bad_clock_and_partial_rows_stay_unknown(tmp_path, harness):
    file = long_suffix(tmp_path, harness)
    result = inspect_history(SID, harness, PROBE, since=SINCE - 2000)
    assert result['compactedSince'] is None  # Equal to the earliest complete retained timestamp.
    with file.open('a') as stream:
        row = claude('user', 'clock regression', uid='clock', parent='result') if harness == 'claude' else codex('event_msg', {'type':'task_complete','turn_id':'recent-turn'})
        stream.write(json.dumps(stamped(row, SINCE - 10000)) + '\n')
    assert inspect_history(SID, harness, PROBE, since=SINCE)['compactedSince'] is None
    with file.open('ab') as stream:
        stream.write(b'{"type":')
    result = inspect_history(SID, harness, PROBE, since=SINCE)
    assert result['compactedSince'] is None and result['quoteInContext'] is None


def test_codex_rollback_beyond_known_turns_is_unknown(tmp_path):
    file = long_suffix(tmp_path, 'codex')
    with file.open('a') as stream:
        stream.write(json.dumps(stamped(codex('event_msg', {'type':'thread_rolled_back','num_turns':20}), SINCE + 500)) + '\n')
    result = inspect_history(SID, 'codex', PROBE, since=SINCE)
    assert result['compactedSince'] is None and result['quoteInContext'] is None


@pytest.mark.parametrize('damage', ['missing-time', 'naive-time', 'duplicate-id', 'missing-uuid', 'missing-parent-field', 'sidechain-only'])
def test_unprovable_claude_suffix_cases(tmp_path, damage):
    file = long_suffix(tmp_path, 'claude')
    if damage in ('missing-time', 'naive-time'):
        with file.open('a') as stream:
            stream.write(json.dumps(dict(claude('user', 'untimed', uid='untimed', parent='result'), timestamp=None if damage == 'missing-time' else '2026-10-25T12:00:01')) + '\n')
    else:
        row = (claude('user', 'duplicate', uid='answer', parent='result') if damage == 'duplicate-id'
               else claude('user', 'missing uuid', uid=None, parent='result') if damage == 'missing-uuid'
               else claude('assistant', BODY, uid='unlinked') if damage == 'missing-parent-field'
               else claude('user', 'rewind', uid='rewind', parent='large3'))
        if damage == 'missing-parent-field':
            row.pop('parentUuid')
        with file.open('a') as stream:
            if damage == 'sidechain-only':
                side = dict(claude('assistant', BODY, uid='side', parent='result'), isSidechain=True)
                stream.write(json.dumps(stamped(side, SINCE + 200)) + '\n')
            stream.write(json.dumps(stamped(row, SINCE + 500)) + '\n')
    result = inspect_history(SID, probe=PROBE, since=SINCE)
    if damage == 'sidechain-only':
        assert result['quoteInContext'] is not True
    elif damage in ('missing-time', 'naive-time'):
        assert result['compactedSince'] is None and result['quoteInContext'] is True
    else:
        assert result['compactedSince'] is None and result['quoteInContext'] is None


@pytest.mark.parametrize('harness', ['claude', 'codex'])
@pytest.mark.parametrize('quoted', [True, False])
def test_since_public_cli_without_delivery_or_daemon(tmp_path, harness, quoted):
    from test_ask import ask
    long_suffix(tmp_path, harness)
    argv = ['ask.py', '--inspect', '--exact', '--session', SID, '--since', str(SINCE)]
    if harness == 'codex':
        argv += ['--codex']
    if quoted:
        probe = tmp_path / 'probe.json'
        probe.write_text(json.dumps(PROBE))
        argv += ['--context-file', str(probe)]
    output = io.StringIO()
    with patch('sys.argv', argv), patch.object(ask, 'native_roster', return_value=[{'sessionId':SID,'name':'fixture'}]), \
         patch.object(ask, 'session_continuation', return_value=None), patch.object(ask, 'moved_away', return_value=None), \
         patch.object(ask, 'ensure_codex_daemon', side_effect=AssertionError('daemon forbidden')), \
         patch.object(ask, 'direct_socket_send', side_effect=AssertionError('delivery forbidden')), redirect_stdout(output):
        ask.main()
    result = json.loads(output.getvalue())
    assert result['since'] == SINCE and result['compactedSince'] is False
    if quoted:
        assert result['quoteInContext'] is True


@pytest.mark.parametrize('codex_flag', [[], ['--codex']])
def test_remote_inspection_preserves_since_as_data(tmp_path, codex_flag):
    from test_ask import ask
    from types import SimpleNamespace
    receipt = json.dumps({'stdout':json.dumps({'since':SINCE,'compactedSince':False,'compactedAt':None}), 'stderr':''})
    with patch('sys.argv', ['ask.py', '--inspect', '--exact', '--session', SID, '--since', str(SINCE), '--host', 'fixture.invalid', *codex_flag]), \
         patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(returncode=0,stdout=receipt)) as run, \
         patch.object(ask, 'native_self_identity', return_value=None), redirect_stdout(io.StringIO()), pytest.raises(SystemExit) as stopped:
        ask.main()
    assert stopped.value.code == 0
    request = json.loads(run.call_args.kwargs['input'])
    index = request['argv'].index('--since')
    assert request['argv'][index + 1] == str(SINCE)


def test_since_timeout_returns_unknown_for_the_same_cutoff(monkeypatch):
    from test_ask import ask
    from inspection_clock import InspectionClock
    clock = InspectionClock(ask, monkeypatch)
    monkeypatch.setattr('sys.argv', ['ask.py','--inspect','--since='+str(SINCE)])
    monkeypatch.setattr(ask,'INSPECTION_SECONDS',0.05)
    def expired():
        clock.advance(0.2)
    monkeypatch.setattr(ask, '_main', expired)
    output = io.StringIO()
    with redirect_stdout(output):
        ask.main()
    assert json.loads(output.getvalue()) == {'compactedAt':None,'since':SINCE,'compactedSince':None}


def test_named_codex_inspection_forwards_since_as_a_cli_string():
    from test_ask import ask
    from types import SimpleNamespace
    def backend(argv, **kwargs):
        assert all(isinstance(arg, str) for arg in argv)
        assert argv[argv.index('--since') + 1] == str(SINCE)
        return SimpleNamespace(returncode=0, stdout='{"compactedAt":null,"compactedSince":false}', stderr='')
    with patch('sys.argv', ['ask.py','--codex','--inspect','--session','fixture','--since',str(SINCE)]), \
         patch.object(ask,'ensure_codex_daemon'), patch.object(ask,'native_self_identity',return_value=None), \
         patch.object(ask.subprocess,'run',side_effect=backend), redirect_stdout(io.StringIO()), pytest.raises(SystemExit) as stopped:
        ask.main()
    assert stopped.value.code == 0
