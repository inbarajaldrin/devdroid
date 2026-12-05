"""Stock-shaped /ask process boundary driving the actual company work tool.

Only tests import this helper. Completion comes from CompanyWork's real engine
and verifier; this transport does not fabricate a completed work receipt.
"""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
from threading import Lock
import uuid

from runtime import read_json, write_json


class CompanyCLI:
    def __init__(self, root, *, workflow_factory=None):
        self.root=Path(root)
        self.workflow_factory=workflow_factory
        self.calls,self.sessions=[],{}
        self.lock=Lock()
        self.mode='work'

    def __call__(self, argv, **kwargs):
        assert kwargs==dict(text=True,capture_output=True)
        assert '--raw' in argv and '--no-wait' in argv
        prompt=Path(argv[argv.index('--prompt-file')+1]).read_text()
        line=next(line for line in prompt.splitlines() if line.startswith('Scope data '))
        scope=json.loads(line.split(': ',1)[1])
        app='codex' if '--codex' in argv else 'claude'
        id_key='threadId' if app=='codex' else 'sessionId'
        with self.lock:
            if '--start' in argv:
                session=self.sessions.setdefault(scope['company_key'],str(uuid.uuid4()))
            else:
                session=argv[argv.index('--session')+1]
                assert session==self.sessions[scope['company_key']]
            self.calls.append(dict(argv=deepcopy(argv),scope=scope,session=session))
        metadata={id_key:session,'status':'accepted'}
        outcome=dict(version=1,kind='accepted',code='TURN_ACCEPTED' if app=='codex' else 'ENQUEUED',**metadata)
        if self.mode in ('lost-ack','work-lost-ack'):
            outcome.update(kind='unknown',code='ACCEPTANCE_UNKNOWN')
        write_json(argv[argv.index('--metadata')+1],metadata)
        write_json(argv[argv.index('--outcome')+1],outcome)
        if self.mode in ('work','work-lost-ack'):
            from company_work import run
            result=run(self.root,scope['dispatch_id'],workflow_factory=self.workflow_factory)
            if self.mode=='work':
                run(self.root,scope['dispatch_id'],operation='finish',
                    result={'attempt_nonce':result['nonce'],'notes':['Fixture agent inspected the actual engine receipt.']},
                    workflow_factory=self.workflow_factory)
        return subprocess.CompletedProcess(argv,1 if self.mode in ('lost-ack','work-lost-ack') else 0,json.dumps(metadata),'')


def company_cli(root, monkeypatch, *, workflow_factory=None):
    """Record explicit fixture role choices and substitute only the CLI boundary."""
    root=Path(root)
    settings=read_json(root/'settings.json',{})
    worker=settings.setdefault('roles',{}).setdefault('worker',{})
    for key,value in dict(app='codex',model='fixture-company-model',reasoning_effort='high').items():
        worker.setdefault(key,value)
    write_json(root/'settings.json',settings)
    script=root/'.private/fixture-ask.py';script.parent.mkdir(exist_ok=True)
    script.write_text('# Fixture process boundary: never executed.\n')
    monkeypatch.setenv('ASK_SCRIPT',str(script))
    return CompanyCLI(root,workflow_factory=workflow_factory)
