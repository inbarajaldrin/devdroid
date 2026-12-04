"""Content anchors prove retained briefing input; clocks never establish history order."""
if __package__:
    from . import environment
else:
    import environment
import datetime
import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch
import pytest
from test_context_history import history, claude, codex, message, SID
from test_tool_quote_evidence import BODY, PROBE, COMMAND, RESULT
from context_history import inspect_history

SINCE = 'briefing-delivery'
MARKER = 'UNTRUSTED_' + 'a' * 32
PROMPT = f'[WhatsApp · Workshop · Owner · answer · via main · reply {SINCE}]\nInstructions\nBEGIN_{MARKER}\nContinue\nEND_{MARKER}\n'
CLOCK = 1792929600000


def stamped(row, when):
    return dict(row, timestamp=datetime.datetime.fromtimestamp(when / 1000, datetime.timezone.utc).isoformat())


def inspect(harness='claude', probe=PROBE, **kwargs):
    return inspect_history(SID, harness, probe, since=kwargs.pop('since', SINCE), briefing_marker=kwargs.pop('briefing_marker', MARKER), **kwargs)


def append(file, rows):
    with file.open('a') as stream:
        for row in rows:
            stream.write(json.dumps(row) + '\n')


def input_row(harness, text=PROMPT, uid='brief', parent='result'):
    return claude('user', text, uid=uid, parent=parent) if harness == 'claude' else codex('response_item', message(text, 'user'))


def long_suffix(tmp_path, harness, tool=True, briefing=True):
    initial = claude('system', uid='boundary', subtype='compact_boundary') if harness == 'claude' else codex('compacted', {'replacement_history':[]})
    file = history(tmp_path, harness, [claude('user', 'old', uid='old')] if harness == 'claude' else [codex('session_meta', {'id':SID})])
    with file.open('ab') as stream:
        stream.truncate(343 * 1024 * 1024)
        stream.seek(0, 2)
        stream.write(b'\n' + json.dumps(stamped(initial, CLOCK + 1000)).encode() + b'\n')
        parent = 'boundary'
        for i, megabytes in enumerate([3, 3, 3, 2]):
            uid = 'large' + str(i)
            row = (claude('assistant', 'x' * (megabytes * 1024 * 1024), uid=uid, parent=parent) if harness == 'claude'
                   else codex('response_item', {**message('x' * (megabytes * 1024 * 1024)), 'turn_id':'old-turn'}))
            stream.write(json.dumps(stamped(row, CLOCK - 4000 + 1000 * i)).encode() + b'\n')
            parent = uid
    if harness == 'claude':
        rows = [claude('assistant', [{'type':'tool_use','id':'tool','input':{'command':COMMAND}}] if tool else BODY, uid='answer', parent=parent)]
        if tool:
            rows.append(claude('user', [{'type':'tool_result','tool_use_id':'tool','content':RESULT}], uid='result', parent='answer'))
    else:
        rows = [codex('event_msg', {'type':'task_started','turn_id':'answer-turn'}),
                codex('response_item', {'type':'function_call','call_id':'tool','arguments':json.dumps({'cmd':COMMAND})} if tool else message(BODY))]
        if tool:
            rows.append(codex('response_item', {'type':'function_call_output','call_id':'tool','output':RESULT}))
        rows.append(codex('event_msg', {'type':'task_started','turn_id':'brief-turn'}))
    if briefing:
        rows.append(input_row(harness, parent='result' if tool else 'answer'))
    append(file, rows)
    return file


@pytest.mark.parametrize('harness', ['claude','codex'])
@pytest.mark.parametrize('tool', [True,False])
def test_old_boundary_beyond_window_and_reversed_clocks(tmp_path, harness, tool):
    file = long_suffix(tmp_path, harness, tool)
    for hours in [0, -1/60, -5.5, 20]:
        append(file, [stamped(input_row(harness, 'later input', uid='clock'+str(hours), parent='brief' if hours == 0 else parent), CLOCK + hours*3600000)])
        parent = 'clock'+str(hours)
        result = inspect(harness)
        assert result == {'compactedAt':None,'since':SINCE,'briefingMarker':MARKER,'compactedSince':False,'quoteInContext':True}
        assert inspect(harness, None)['compactedSince'] is False
        assert inspect(harness, since='other')['compactedSince'] is None
        assert inspect(harness, briefing_marker='MESSAGE_'+'b'*32)['compactedSince'] is None
        assert inspect(harness)['compactedSince'] is False  # Cache must not borrow a different anchor.
    cache = ''.join(p.read_text() for p in (tmp_path/'.cache/devdroid/quote-context').glob('*.json'))
    assert SINCE not in cache and MARKER not in cache and 'Continue' not in cache


@pytest.mark.parametrize('harness', ['claude','codex'])
@pytest.mark.parametrize('clock', ['2026-10-25T12:00:00.000500Z','2020-01-01T00:00:00Z',None])
def test_later_boundary_uses_chain_order_not_timestamp(tmp_path,harness,clock):
    file=long_suffix(tmp_path,harness)
    row=claude('system',uid='new',parent='brief',subtype='compact_boundary') if harness=='claude' else codex('compacted',{'replacement_history':[]})
    append(file,[dict(row,timestamp=clock)])
    assert inspect(harness)['compactedSince'] is True
    assert inspect(harness,None)['compactedSince'] is True
    assert inspect(harness)['quoteInContext'] is False


@pytest.mark.parametrize('harness', ['claude','codex'])
@pytest.mark.parametrize('damage', ['absent','outside','duplicate','header-only','marker-only','assistant','tool-output','summary'])
def test_missing_or_ambiguous_input_never_proves_continuity(tmp_path,harness,damage):
    file=long_suffix(tmp_path,harness,briefing=False)
    if damage=='outside':
        append(file,[input_row(harness)])
        append(file,[input_row(harness,'x'*(9*1024*1024),uid='huge',parent='brief'),input_row(harness,'after',uid='last',parent='huge')])
    elif damage!='absent':
        text=PROMPT.split('BEGIN_')[0] if damage=='header-only' else 'BEGIN_'+MARKER if damage=='marker-only' else PROMPT
        rows=[input_row(harness,text)]
        if damage=='duplicate': rows.append(input_row(harness,uid='dup',parent='brief'))
        if damage=='assistant': rows=[claude('assistant',PROMPT,uid='echo',parent='result') if harness=='claude' else codex('response_item',message(PROMPT))]
        if damage=='tool-output': rows=[claude('user',[{'type':'tool_result','tool_use_id':'echo','content':PROMPT}],uid='echo',parent='result') if harness=='claude' else codex('response_item',{'type':'function_call_output','call_id':'echo','output':PROMPT})]
        if damage=='summary': rows=[dict(input_row(harness),isCompactSummary=True)] if harness=='claude' else [codex('compacted',{'replacement_history':[message(PROMPT,'user')]})]
        append(file,rows)
    assert inspect(harness)['compactedSince'] is None
    assert inspect(harness,None)['compactedSince'] is None


def test_claude_abandoned_briefing_and_sidechain_are_not_proof(tmp_path):
    file=long_suffix(tmp_path,'claude')
    append(file,[claude('user','rewind',uid='rewind',parent='result')])
    assert inspect()['quoteInContext'] is True and inspect()['compactedSince'] is None
    append(file,[dict(input_row('claude',uid='side',parent='rewind'),isSidechain=True)])
    assert inspect()['compactedSince'] is None


@pytest.mark.parametrize('probe',[None,PROBE])
def test_codex_rollback_retains_quote_but_removes_briefing(tmp_path,probe):
    file=long_suffix(tmp_path,'codex')
    append(file,[codex('event_msg',{'type':'thread_rolled_back','num_turns':1})])
    result=inspect('codex',probe)
    assert result['compactedSince'] is None and result['compactedAt'] is None
    if probe: assert result['quoteInContext'] is True
    append(file,[codex('event_msg',{'type':'thread_rolled_back','num_turns':20})])
    assert inspect('codex',probe)['compactedSince'] is None
    if probe: assert inspect('codex',probe)['quoteInContext'] is None


@pytest.mark.parametrize('harness',['claude','codex'])
def test_missing_chain_or_partial_row_stays_unknown(tmp_path,harness):
    file=long_suffix(tmp_path,harness)
    if harness=='claude':
        append(file,[claude('user',PROMPT,uid='gap',parent='missing')])
        assert inspect()['compactedSince'] is None and inspect()['quoteInContext'] is None
    with file.open('ab') as stream: stream.write(b'{"type":')
    result=inspect(harness)
    assert result['compactedSince'] is None and result['quoteInContext'] is None


@pytest.mark.parametrize('harness',['claude','codex'])
@pytest.mark.parametrize('quoted',[True,False])
def test_content_anchor_public_cli_without_delivery_or_daemon(tmp_path,harness,quoted):
    from test_ask import ask
    long_suffix(tmp_path,harness)
    argv=['ask.py','--inspect','--exact','--session',SID,'--since',SINCE,'--briefing-marker',MARKER]
    if harness=='codex': argv+=['--codex']
    if quoted:
        probe=tmp_path/'probe.json';probe.write_text(json.dumps(PROBE));argv+=['--context-file',str(probe)]
    output=io.StringIO()
    with patch('sys.argv',argv),patch.object(ask,'native_roster',return_value=[{'sessionId':SID,'name':'fixture'}]),patch.object(ask,'session_continuation',return_value=None),patch.object(ask,'moved_away',return_value=None),patch.object(ask,'ensure_codex_daemon',side_effect=AssertionError('daemon forbidden')),patch.object(ask,'direct_socket_send',side_effect=AssertionError('delivery forbidden')),redirect_stdout(output): ask.main()
    result=json.loads(output.getvalue());assert result['since']==SINCE and result['briefingMarker']==MARKER and result['compactedSince'] is False
    if quoted: assert result['quoteInContext'] is True


@pytest.mark.parametrize('codex_flag',[[],['--codex']])
def test_remote_inspection_preserves_anchor_as_data(tmp_path,codex_flag):
    from test_ask import ask
    from types import SimpleNamespace
    receipt=json.dumps({'stdout':json.dumps({'since':SINCE,'briefingMarker':MARKER,'compactedSince':False,'compactedAt':None}),'stderr':''})
    with patch('sys.argv',['ask.py','--inspect','--exact','--session',SID,'--since',SINCE,'--briefing-marker',MARKER,'--host','fixture.invalid',*codex_flag]),patch.object(ask.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=receipt)) as run,patch.object(ask,'native_self_identity',return_value=None),redirect_stdout(io.StringIO()),pytest.raises(SystemExit) as stopped: ask.main()
    assert stopped.value.code==0
    argv=json.loads(run.call_args.kwargs['input'])['argv'];assert argv[argv.index('--since')+1]==SINCE and argv[argv.index('--briefing-marker')+1]==MARKER


def test_timeout_echoes_content_anchor(monkeypatch):
    from test_ask import ask
    from inspection_clock import InspectionClock
    clock=InspectionClock(ask,monkeypatch)
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--since='+SINCE,'--briefing-marker='+MARKER]);monkeypatch.setattr(ask,'INSPECTION_SECONDS',0.05)
    monkeypatch.setattr(ask,'_main',lambda:clock.advance(0.2))
    output=io.StringIO()
    with redirect_stdout(output): ask.main()
    assert json.loads(output.getvalue())=={'compactedAt':None,'since':SINCE,'briefingMarker':MARKER,'compactedSince':None}


@pytest.mark.parametrize('probe',[None,PROBE])
def test_retained_boundary_and_rollback_uncertainty_match_for_quote_and_compaction(tmp_path,probe):
    rows=[codex('session_meta',{'id':SID}),stamped(codex('compacted',{'replacement_history':[]}),CLOCK-5000),
          codex('event_msg',{'type':'task_started','turn_id':'A'}),codex('response_item',message(BODY)),
          codex('event_msg',{'type':'task_started','turn_id':'B'}),input_row('codex'),
          codex('event_msg',{'type':'thread_rolled_back','num_turns':1})]
    history(tmp_path,'codex',rows)
    result=inspect('codex',probe)
    assert result['compactedAt'] is None and result['compactedSince'] is None
    if probe: assert result['quoteInContext'] is True


@pytest.mark.parametrize('harness',['claude','codex'])
def test_clock_regression_after_an_omitted_boundary_never_supplies_an_anchor(tmp_path,harness):
    boundary=claude('system',uid='boundary',subtype='compact_boundary') if harness=='claude' else codex('compacted',{'replacement_history':[]})
    file=history(tmp_path,harness,[claude('user','initial',uid='initial')] if harness=='claude' else [codex('session_meta',{'id':SID})])
    append(file,[stamped(boundary,CLOCK+1000),stamped(input_row(harness,'x'*(9*1024*1024),uid='huge',parent='boundary'),CLOCK-1000),
                 stamped(input_row(harness,'before',uid='before',parent='huge'),CLOCK-500),stamped(input_row(harness,'after',uid='after',parent='before'),CLOCK+500)])
    assert inspect(harness)['compactedSince'] is None


@pytest.mark.parametrize('shape',['queued','blocks','message-fence','batch'])
def test_native_input_forms_are_provable(tmp_path,shape):
    prompt=PROMPT
    marker=MARKER
    if shape=='message-fence': marker='MESSAGE_'+'a'*32;prompt=prompt.replace(MARKER,marker)
    if shape=='batch': prompt+='[WhatsApp · Chat · Owner · answer · via main · reply other]\nBEGIN_MESSAGE_'+'b'*32+'\nnext\n'
    row=input_row('claude',prompt,parent=None)
    if shape=='queued': row=dict(type='attachment',uuid='brief',parentUuid=None,attachment={'type':'queued_command','prompt':prompt})
    if shape=='blocks': row['message']['content']=[{'type':'text','text':prompt}]
    history(tmp_path,'claude',[row])
    assert inspect(briefing_marker=marker)['compactedSince'] is False


def test_named_codex_inspection_forwards_both_anchor_strings():
    from test_ask import ask
    from types import SimpleNamespace
    def backend(argv,**kwargs):
        assert all(isinstance(arg,str) for arg in argv)
        assert argv[argv.index('--since')+1]==SINCE and argv[argv.index('--briefing-marker')+1]==MARKER
        return SimpleNamespace(returncode=0,stdout='{"compactedAt":null,"compactedSince":false}',stderr='')
    with patch('sys.argv',['ask.py','--codex','--inspect','--session','fixture','--since',SINCE,'--briefing-marker',MARKER]),patch.object(ask,'ensure_codex_daemon'),patch.object(ask,'native_self_identity',return_value=None),patch.object(ask.subprocess,'run',side_effect=backend),redirect_stdout(io.StringIO()),pytest.raises(SystemExit) as stopped: ask.main()
    assert stopped.value.code==0


@pytest.mark.parametrize('argv',[['--since','1792929600000'],['--briefing-marker',MARKER],['--since',SINCE,'--briefing-marker',MARKER]])
def test_anchor_flags_require_each_other_and_inspection(argv):
    from test_ask import ask
    with patch('sys.argv',['ask.py',*argv]),pytest.raises(SystemExit) as stopped: ask.main()
    assert stopped.value.code==2


@pytest.mark.parametrize('damage',['missing-uuid','missing-parent'])
def test_even_a_small_claude_history_needs_a_placeable_native_anchor(tmp_path,damage):
    row=input_row('claude',parent=None)
    row.pop('uuid' if damage=='missing-uuid' else 'parentUuid')
    history(tmp_path,'claude',[row])
    assert inspect()['compactedSince'] is None
