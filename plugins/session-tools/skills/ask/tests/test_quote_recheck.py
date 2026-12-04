"""Synthetic regressions for cache identity, uncertain boundaries, and cached identities."""
if __package__:
    from . import environment
else:
    import environment
import json
import sqlite3
from pathlib import Path

import pytest

from test_context_history import history, claude, codex, message, SID, BODY, PROBE
from context_history import inspect_history


def test_recheck_warm_cache_cannot_bypass_selected_thread_identity(tmp_path):
    other='22222222-2222-4222-8222-222222222222'
    file=history(tmp_path,'codex',[codex('session_meta',{'id':SID}),codex('response_item',message(BODY))])
    with sqlite3.connect(tmp_path/'.codex/state_5.sqlite') as db:
        db.execute('create table threads(id text,rollout_path text)')
        db.executemany('insert into threads values (?,?)',[(SID,str(file)),(other,str(file))])
    assert inspect_history(other,'codex',PROBE)['quoteInContext'] is None
    assert inspect_history(SID,'codex',PROBE)['quoteInContext'] is True
    assert inspect_history(other,'codex',PROBE)['quoteInContext'] is None


def test_recheck_unplaceable_claude_compaction_cannot_prove_visibility(tmp_path):
    history(tmp_path,'claude',[claude('assistant',BODY),
        {'type':'system','subtype':'compact_boundary','timestamp':'2026-10-25T12:00:00Z'}])
    assert inspect_history(SID,probe=PROBE) == {'compactedAt':None,'quoteInContext':None}
    assert inspect_history(SID) == {'compactedAt':None}


def test_recheck_cache_has_no_plaintext_payload_or_receipt_identities(tmp_path):
    private_delivery='PRIVATE_DELIVERY_CONTENT_314159'
    private_receipt='PRIVATE_RECEIPT_CONTENT_271828'
    payload={'deliveryId':private_delivery,'message':BODY}
    command="cat <<'EOF'\n"+BODY+'\nEOF\nnode text.cjs send chat --message-file /tmp/message --delivery-id '+private_delivery
    history(tmp_path,'codex',[
        codex('response_item',{'type':'function_call','call_id':'tool1','arguments':json.dumps({'cmd':command})}),
        codex('response_item',{'type':'function_call_output','call_id':'tool1','output':json.dumps({'ok':True,'id':private_receipt})})])
    probe={'deliveryId':private_delivery,'messageId':private_receipt,'text':BODY}
    assert inspect_history(SID,'codex',probe)['quoteInContext'] is True
    caches=list((tmp_path/'.cache/devdroid/quote-context').glob('*.json'))
    assert caches
    for file in caches:
        data=file.read_text()
        assert private_delivery not in data
        assert private_receipt not in data


@pytest.mark.parametrize('harness',['claude','codex'])
def test_tail_without_a_proven_boundary_is_unknown(tmp_path,harness):
    rows=[claude('assistant',BODY)] if harness=='claude' else [codex('session_meta',{'id':SID})]
    file=history(tmp_path,harness,rows)
    with file.open('ab') as stream:
        stream.truncate(106*1024*1024);stream.seek(0,2)
        stream.write(('\n'+json.dumps(claude('assistant','recent') if harness=='claude' else codex('response_item',message('recent')))+'\n').encode())
    assert inspect_history(SID,harness)=={'compactedAt':None}


def test_cache_is_partitioned_by_root_and_authoritative_validation_mode(tmp_path,monkeypatch):
    file=history(tmp_path,'codex',[codex('response_item',message(BODY))])
    assert inspect_history(SID,'codex',PROBE)['quoteInContext'] is True
    # A native pointer requires a native identity header, including on a previously warm path.
    with sqlite3.connect(tmp_path/'.codex/state_5.sqlite') as db:
        db.execute('create table threads(id text,rollout_path text)')
        db.execute('insert into threads values (?,?)',(SID,str(file)))
    assert inspect_history(SID,'codex',PROBE)['quoteInContext'] is None
    alternate=tmp_path/'other-codex';alternate.mkdir()
    with sqlite3.connect(alternate/'state_5.sqlite') as db:
        db.execute('create table threads(id text,rollout_path text)')
        db.execute('insert into threads values (?,?)',(SID,str(file)))
    monkeypatch.setenv('CODEX_HOME',str(alternate))
    assert inspect_history(SID,'codex',PROBE)['quoteInContext'] is None


def test_invalid_identity_fields_are_not_matching_or_cached(tmp_path):
    secret='private words with spaces and café'
    command="node text.cjs respond --stdin <<'JSON'\n"+json.dumps({'deliveryId':secret,'message':BODY})+'\nJSON'
    history(tmp_path,'codex',[codex('response_item',{'type':'function_call','call_id':'one','arguments':json.dumps({'cmd':command})})])
    assert inspect_history(SID,'codex',{'text':BODY,'deliveryId':secret})['quoteInContext'] is False
    for file in (tmp_path/'.cache/devdroid/quote-context').glob('*.json'):
        assert secret not in file.read_text()
