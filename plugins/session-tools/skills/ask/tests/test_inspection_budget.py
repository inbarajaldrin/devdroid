"""Inspection deadlines include resolution, with no harness or socket access."""
if __package__:
    from . import environment
else:
    import environment
import io
import json
import signal
from contextlib import redirect_stdout

import pytest
from test_ask import ask
from test_context_history import SID
import ctypes
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock
from inspection_clock import InspectionClock


@pytest.mark.parametrize('stage',['native_roster','session_continuation','moved_away'])
@pytest.mark.parametrize('quoted',[False,True])
def test_inspection_budget_includes_slow_discovery(tmp_path,monkeypatch,stage,quoted):
    clock = InspectionClock(ask, monkeypatch)
    row={'sessionId':SID,'name':'fixture'}
    monkeypatch.setattr(ask,'INSPECTION_SECONDS',0.05,raising=False)
    monkeypatch.setattr(ask,'native_roster',lambda *a,**k:[row])
    monkeypatch.setattr(ask,'session_continuation',lambda *a,**k:None)
    monkeypatch.setattr(ask,'moved_away',lambda *a,**k:None)
    monkeypatch.setattr(ask,'inspected_context',lambda *a,**k:{'compactedAt':0,**({'quoteInContext':True} if quoted else {})})
    def slow(*args,**kwargs):
        clock.advance(0.2)
        return [row] if stage=='native_roster' else None
    monkeypatch.setattr(ask,stage,slow)
    argv=['ask.py','--inspect','--exact','--session',SID]
    if quoted:
        probe=tmp_path/'probe.json';probe.write_text(json.dumps({'text':'fixture'}))
        argv += ['--context-file',str(probe)]
    else:
        argv += ['--compaction-only']
    monkeypatch.setattr('sys.argv',argv)
    previous=clock.handlers.copy()
    output=io.StringIO()
    with redirect_stdout(output):ask.main()
    assert 0 < clock.now <= ask.INSPECTION_SECONDS
    assert json.loads(output.getvalue())=={'compactedAt':None,**({'quoteInContext':None} if quoted else {})}
    assert clock.handlers == previous
    assert clock.remaining(signal.ITIMER_REAL)==(0.0,0.0)


def test_inspection_has_one_shared_budget_across_discovery_and_reading(monkeypatch):
    clock = InspectionClock(ask, monkeypatch)
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--compaction-only'])
    monkeypatch.setattr(ask,'INSPECTION_SECONDS',0.05)
    def work():
        clock.advance(0.03)
        clock.advance(0.03)
        print('{"compactedAt":0}')
    monkeypatch.setattr(ask,'_main',work)
    out=io.StringIO()
    with redirect_stdout(out):ask.main()
    assert json.loads(out.getvalue())=={'compactedAt':None}
    assert len(clock.armed)==2 and 0 < clock.armed[0] <= ask.INSPECTION_SECONDS and clock.armed[1]==0


def test_inspection_refuses_work_when_an_embedding_deadline_is_active(monkeypatch):
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--compaction-only'])
    monkeypatch.setattr(ask.signal,'getitimer',lambda _which:(1.0,0.0))
    monkeypatch.setattr(ask,'_main',lambda:pytest.fail('must not overwrite the embedding deadline'))
    out=io.StringIO()
    with redirect_stdout(out):ask.main()
    assert json.loads(out.getvalue())=={'compactedAt':None}


def test_inspection_refuses_work_when_interruptible_timers_are_unavailable(monkeypatch):
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--compaction-only'])
    previous=signal.getsignal(signal.SIGALRM)
    def unavailable(*args):raise ValueError('fixture timer unavailable')
    monkeypatch.setattr(ask.signal,'setitimer',unavailable)
    monkeypatch.setattr(ask,'_main',lambda:pytest.fail('cannot inspect without a deadline'))
    out=io.StringIO()
    with redirect_stdout(out):ask.main()
    assert json.loads(out.getvalue())=={'compactedAt':None}
    assert signal.getsignal(signal.SIGALRM)==previous


def test_inspection_budget_includes_final_receipt_writes(tmp_path,monkeypatch):
    clock = InspectionClock(ask, monkeypatch)
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--compaction-only'])
    monkeypatch.setattr(ask,'INSPECTION_SECONDS',0.2)
    receipt=tmp_path/'inspection.json'
    writing=[]
    def work():
        ask.OUTCOME['file']=str(receipt)
        print('{"compactedAt":0}')
    def slow_replace(*args):
        writing.append(True)
        clock.advance(0.5)
    monkeypatch.setattr(ask,'_main',work)
    monkeypatch.setattr(ask.os,'replace',slow_replace)
    out=io.StringIO()
    with redirect_stdout(out):ask.main()
    assert 0 < clock.now <= ask.INSPECTION_SECONDS
    assert writing
    assert json.loads(out.getvalue())=={'compactedAt':None}
    assert not receipt.exists()
    assert not list(tmp_path.glob('.ask-outcome-*'))


def test_embedded_inspection_does_not_take_ownership_of_unrelated_threads(monkeypatch):
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--compaction-only'])
    monkeypatch.setattr(ask.threading,'active_count',lambda:2)
    monkeypatch.setattr(ask,'_main',lambda:pytest.fail('must not intercept unrelated subprocesses'))
    original=ask.subprocess.Popen
    out=io.StringIO()
    with redirect_stdout(out):ask.main()
    assert json.loads(out.getvalue())=={'compactedAt':None}
    assert ask.subprocess.Popen is original


def test_python_inspection_does_not_intercept_processes_or_signal_unrelated_adoptees(monkeypatch):
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--compaction-only'])
    fake=Mock(return_value=SimpleNamespace(pid=9000,returncode=0,communicate=lambda **kw:('',None)))
    monkeypatch.setattr(subprocess,'Popen',fake)
    kill=Mock();monkeypatch.setattr(ask.os,'kill',kill)
    prctl=Mock(return_value=0);monkeypatch.setattr(ctypes,'CDLL',lambda *a,**kw:SimpleNamespace(prctl=prctl))
    def work():
        assert subprocess.Popen is fake
        print('{"compactedAt":0}')
    monkeypatch.setattr(ask,'_main',work)
    out=io.StringIO()
    with redirect_stdout(out):ask.main()
    assert json.loads(out.getvalue())=={'compactedAt':0}
    assert not kill.called and not prctl.called and not fake.called


def test_cleanup_error_always_restores_both_signal_handlers(monkeypatch):
    monkeypatch.setattr('sys.argv',['ask.py','--inspect','--compaction-only'])
    old_alarm,old_term=object(),object();handlers={signal.SIGALRM:old_alarm,signal.SIGTERM:old_term}
    monkeypatch.setattr(signal,'getsignal',lambda sig:handlers[sig])
    def install(sig,handler):handlers[sig]=handler
    monkeypatch.setattr(signal,'signal',install)
    monkeypatch.setattr(signal,'getitimer',lambda _which:(0,0))
    def timer(_which,seconds):
        if seconds==0:raise PermissionError('fixture cleanup error')
    monkeypatch.setattr(signal,'setitimer',timer)
    monkeypatch.setattr(ask,'_main',lambda:None)
    with pytest.raises(PermissionError):ask.main()
    assert handlers[signal.SIGALRM] is old_alarm
    assert handlers[signal.SIGTERM] is old_term
