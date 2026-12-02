"""Quote visibility across revisions, rollback and bounded history reads."""
import json
import sqlite3
from pathlib import Path

import pytest
from test_context_history import history, claude, codex, message, SID, BODY, PROBE
import context_history as reader


def inspect(tmp_path, harness, probe=PROBE):
    return reader.inspect_history(SID, harness, probe, home=tmp_path)['quoteInContext']


def test_authoritative_revision_excludes_abandoned_answer(tmp_path, monkeypatch):
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / '.codex'))
    rows = [codex('session_meta', {'id':SID}), codex('response_item', message('request','user')),
            codex('response_item', message(BODY))]
    for i, row in enumerate(rows): row['ordinal'] = i
    original = history(tmp_path, 'codex', rows)
    revision = original.with_name(original.stem+'_11111111-2222-4333-8444-555555555555.jsonl')
    revision.write_text(json.dumps(dict(codex('session_meta', {'id':SID, 'history_base':{'thread_id':SID,'end_ordinal_exclusive':2}}),ordinal=2))+'\n')
    with sqlite3.connect(tmp_path/'.codex/state_5.sqlite') as db:
        db.execute('create table threads(id text,rollout_path text)')
        db.execute('insert into threads values (?,?)',(SID,str(revision)))
    assert inspect(tmp_path,'codex') is False


@pytest.mark.parametrize('harness',['claude','codex'])
def test_substring_does_not_prove_visibility(tmp_path, monkeypatch, harness):
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / '.codex'))
    rows = [claude('assistant','The change is not approved.')] if harness=='claude' else [codex('response_item',message('The change is not approved.'))]
    history(tmp_path,harness,rows)
    assert inspect(tmp_path,harness,{'messageId':'sent-id','text':'approved'}) is False


def test_rollback_removes_whole_turn_with_steering(tmp_path, monkeypatch):
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / '.codex'))
    history(tmp_path,'codex',[codex('event_msg',{'type':'task_started','turn_id':'turn1'}),
        codex('response_item',message('request','user')),codex('response_item',message(BODY)),
        codex('response_item',message('mid-turn steering','user')),
        codex('event_msg',{'type':'task_complete','turn_id':'turn1'}),
        codex('event_msg',{'type':'thread_rolled_back','num_turns':1})])
    assert inspect(tmp_path,'codex') is False


def test_unchanged_history_is_cached_without_decoding_again(tmp_path,monkeypatch):
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / '.codex'))
    file=history(tmp_path,'codex',[codex('response_item',message(BODY))])
    assert inspect(tmp_path,'codex') is True
    original=Path.open
    def guarded(path,*args,**kwargs):
        assert path != file, 'unchanged rollout was read again'
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',guarded)
    assert inspect(tmp_path,'codex') is True
    assert inspect(tmp_path,'codex',{'text':'a different quote'}) is False


def test_oversized_history_cannot_prove_visibility(tmp_path,monkeypatch):
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / '.codex'))
    monkeypatch.setattr(reader,'MAX_HISTORY_BYTES',128,raising=False)
    history(tmp_path,'codex',[codex('response_item',message(BODY))])
    assert inspect(tmp_path,'codex') is None


@pytest.mark.parametrize('harness',['claude','codex'])
def test_exact_message_duplicates_and_incomplete_probes_are_not_proof(tmp_path, harness):
    rows = [claude('assistant',BODY,uid='a'),claude('assistant',BODY,uid='b',parent='a')] if harness=='claude' else [codex('response_item',message(BODY))]*2
    history(tmp_path,harness,rows)
    assert inspect(tmp_path,harness) is False
    history(tmp_path,harness,rows[:1])
    assert inspect(tmp_path,harness,{**PROBE,'complete':False}) is False


@pytest.mark.parametrize('harness',['claude','codex'])
def test_send_payload_requires_exact_body_and_correlated_identity(tmp_path, harness):
    def write(payload, command='node text.cjs respond --stdin'):
        args={'command':command+' <<\'JSON\'\n'+json.dumps(payload)+'\nJSON'}
        rows=[claude('assistant',[{'type':'tool_use','id':'send','name':'Bash','input':args}])] if harness=='claude' else [codex('response_item',{'type':'function_call','call_id':'send','arguments':json.dumps(args)})]
        history(tmp_path,harness,rows)
    probe={'messageId':'sent-id','deliveryId':'delivery-id','text':'approved'}
    write({'deliveryId':'delivery-id','message':'The change is not approved.'})
    assert inspect(tmp_path,harness,probe) is False
    write({'deliveryId':'wrong-delivery','message':'approved'})
    assert inspect(tmp_path,harness,probe) is False
    write({'deliveryId':'delivery-id','message':'approved'},'echo')
    assert inspect(tmp_path,harness,probe) is False
    write({'deliveryId':'delivery-id','message':'approved'},'echo "node text.cjs respond --stdin"')
    assert inspect(tmp_path,harness,probe) is False
    write({'deliveryId':'other','message':json.dumps({'deliveryId':'delivery-id','message':'approved'})})
    assert inspect(tmp_path,harness,probe) is False
    write({'deliveryId':'delivery-id','message':'approved'})
    assert inspect(tmp_path,harness,probe) is False
    file = next((tmp_path / ('.claude/projects/fixture' if harness == 'claude' else '.codex/sessions/2026/10/25')).glob('*.jsonl'))
    receipt = json.dumps({'ok': True, 'id': 'sent-id'}) + '\nrc=0'
    row = (claude('user', [{'type':'tool_result','tool_use_id':'send','content':receipt}], uid='result', parent='a')
           if harness == 'claude' else codex('response_item', {'type':'function_call_output','call_id':'send','output':receipt}))
    with file.open('a') as stream:
        stream.write(json.dumps(row) + '\n')
    assert inspect(tmp_path,harness,probe) is True


def test_revision_missing_pointer_or_unreadable_selected_file_is_unknown(tmp_path):
    original=history(tmp_path,'codex',[codex('response_item',message(BODY))])
    revision=original.with_name(original.stem+'_11111111-2222-4333-8444-555555555555.jsonl')
    revision.write_text(original.read_text())
    assert inspect(tmp_path,'codex') is None
    with sqlite3.connect(tmp_path/'.codex/state_5.sqlite') as db:
        db.execute('create table threads(id text,rollout_path text)')
        db.execute('insert into threads values (?,?)',(SID,str(revision)+'-missing'))
    assert inspect(tmp_path,'codex') is None


def test_budget_and_cache_invalidation_cover_growth_replacement_and_deadline(tmp_path,monkeypatch):
    file=history(tmp_path,'codex',[codex('response_item',message(BODY))])
    assert inspect(tmp_path,'codex') is True
    file.write_text(json.dumps(codex('compacted',{'replacement_history':[]}))+'\n')
    assert inspect(tmp_path,'codex') is False
    history(tmp_path,'codex',[codex('response_item',message(BODY))])
    assert inspect(tmp_path,'codex') is True
    replacement=file.with_suffix('.new')
    replacement.write_text(json.dumps(codex('response_item',message('different answer')))+'\n')
    replacement.replace(file)
    assert inspect(tmp_path,'codex') is False
    monkeypatch.setattr(reader,'MAX_SECONDS',-1)
    assert inspect(tmp_path,'codex') is None


def test_large_history_without_a_boundary_is_unknown(tmp_path,monkeypatch):
    file=history(tmp_path,'codex',[codex('response_item',message(BODY))])
    with file.open('ab') as stream:
        stream.truncate(106 * 1024 * 1024)
    assert inspect(tmp_path,'codex') is None


def test_selected_revision_follows_cutoff_changes_and_inherited_file_revisions(tmp_path):
    rows=[codex('session_meta',{'id':SID}),codex('response_item',message('request','user')),codex('response_item',message(BODY))]
    for i,row in enumerate(rows):row['ordinal']=i
    base=history(tmp_path,'codex',rows)
    revision=base.with_name(base.stem+'_11111111-2222-4333-8444-555555555555.jsonl')
    def select(cutoff):
        revision.write_text(json.dumps(dict(codex('session_meta',{'id':SID,'history_base':{'thread_id':SID,'end_ordinal_exclusive':cutoff}}),ordinal=cutoff))+'\n')
    select(3)
    with sqlite3.connect(tmp_path/'.codex/state_5.sqlite') as db:
        db.execute('create table threads(id text,rollout_path text)')
        db.execute('insert into threads values (?,?)',(SID,str(revision)))
    assert inspect(tmp_path,'codex') is True
    select(2)
    assert inspect(tmp_path,'codex') is False
    select(3)
    assert inspect(tmp_path,'codex') is True
    rows[-1]['payload']=message('replaced answer')
    base.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    assert inspect(tmp_path,'codex') is False
    select(20)
    assert inspect(tmp_path,'codex') is None


def test_selected_revision_does_not_fall_back_when_its_base_disappears(tmp_path):
    base=history(tmp_path,'codex',[dict(codex('session_meta',{'id':SID}),ordinal=0)])
    revision=base.with_name(base.stem+'_11111111-2222-4333-8444-555555555555.jsonl')
    header=dict(codex('session_meta',{'id':SID,'history_base':{'thread_id':SID,'end_ordinal_exclusive':1}}),ordinal=1)
    revision.write_text(json.dumps(header)+'\n'+json.dumps(dict(codex('response_item',message(BODY)),ordinal=2))+'\n')
    with sqlite3.connect(tmp_path/'.codex/state_5.sqlite') as db:
        db.execute('create table threads(id text,rollout_path text)')
        db.execute('insert into threads values (?,?)',(SID,str(revision)))
    assert inspect(tmp_path,'codex') is True
    base.unlink()
    assert inspect(tmp_path,'codex') is None


def test_rollback_cannot_leave_untagged_compaction_replacement_searchable(tmp_path):
    history(tmp_path,'codex',[codex('event_msg',{'type':'task_started','turn_id':'turn1'}),
        codex('response_item',message(BODY)),
        codex('compacted',{'replacement_history':[message(BODY)]}),
        codex('turn_context',{'turn_id':'turn1'}),
        codex('response_item',message('steering','user')),
        codex('event_msg',{'type':'thread_rolled_back','num_turns':1})])
    assert inspect(tmp_path,'codex') is None


def test_turn_context_and_start_markers_for_one_turn_share_one_boundary(tmp_path):
    history(tmp_path,'codex',[codex('turn_context',{'turn_id':'turn1'}),
        codex('event_msg',{'type':'task_started','turn_id':'turn1'}),
        codex('response_item',message(BODY)),
        codex('event_msg',{'type':'task_complete','turn_id':'turn1'}),
        codex('turn_context',{'turn_id':'turn2'}),
        codex('event_msg',{'type':'task_started','turn_id':'turn2'}),
        codex('response_item',message('second answer')),
        codex('event_msg',{'type':'thread_rolled_back','num_turns':1})])
    assert inspect(tmp_path,'codex') is True
