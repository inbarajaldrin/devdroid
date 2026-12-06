"""Pure mutation-boundary proof using real writer/parser/lease and broker paths.

EngineEvidence supplies typed reads; only native/sign-in/Ask process boundaries
are emulated. These tests make no DOM or native-browser claim.
"""
import environment
from copy import deepcopy
import json
import subprocess

import pytest

from assessment_work import AssessmentWork
from company_work import CompanyWork
from integrations import Agents
from runtime import Refused, read_json, write_json
from test_assessment_native import EngineEvidence
from test_assessment_work import source_definition
from test_followups import app, source, message
from test_company_workers import CLI, configured
from testing.signin_display import response
from worker_queue import WorkerQueue, company_reservations
from work_request_store import route_native_request

VALUE = 'An updated reasoning answer.'


class Boundary:
    def __init__(self, definition, monkeypatch):
        native, record, declared = definition
        self.root, self.record, self.followups = native.root, record, native.followups
        self.browser = EngineEvidence(self.root, record)
        self.browser.page['step'] = {'id':'reasoning'}
        self.browser.page['assessment_definition'] = declared
        self.browser.page['fields'][0]['value'] = ''
        self.owner = AssessmentWork(self.root, record['id'], browser=self.browser)
        monkeypatch.setattr(self.owner, 'attach', lambda:None)
        monkeypatch.setattr(self.owner.owner, 'knowledge', lambda:{'reader':{'sha256':'a'*64}})
        self.field = self.browser.page['fields'][0]
        self.observed = dict(version=1, binding_digest=record['binding_digest'])
        self.writes, self.mode, self.after_raw = [], 'valid', []
        self.read = self.browser.read
        self.browser.read = self.readback
        # Isolate source-adapter routing as in the independent original probe.
        # These are the actual shared writer body, _command, _lease_view and parser.
        self.browser.fill = self.browser._fill
        self.browser.runner = self.runner
        signin = self.root / 'fixture-sign-in.mjs'; signin.write_text('// Boundary only.\n')
        monkeypatch.setenv('SIGN_IN_SCRIPT', str(signin))
        plan = native.preview_fill(record['id'])
        self.request = self.followups.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='person-fill')
        self.routed = route_native_request(self.root, self.request['id'])

    def readback(self, **kwargs):
        if self.writes and self.mode == 'readback-raises':
            raise Refused('READBACK_MISMATCH', 'Fixture readback failed after actual mutation.')
        page = self.read(**kwargs)
        if self.writes and self.mode == 'readback-mismatch':
            page['fields'][0]['value'] = 'A different actual readback.'
        return page

    def runner(self, argv):
        binding = self.record['binding']
        display = response(argv, binding['account'], binding['proof_site'], 'fixture-context')
        if display is not None:return display
        if argv[0] == 'node' and argv[1].endswith('browser-runtime.mjs'):
            return json.dumps({'ok':True, 'data':{'binary':'/fixture/pinned/opencli','version':'2.0.3'}})
        if argv[0] == 'node':
            from urllib.parse import urlsplit
            parsed = urlsplit(argv[argv.index('--url')+1]); action = argv[argv.index('--action')+1]
            return json.dumps({'ok':True, 'data':{'account':binding['account'], 'site':binding['proof_site'],
                'status':'browser-context','contextId':'fixture-context','origin':parsed.scheme+'://'+parsed.netloc,
                'resource':parsed.scheme+'://'+parsed.netloc+(parsed.path or '/'),'action':action,'granted':action!='read'}})
        assert argv[6] in ('fill','eval'), argv
        # Intent must already be durable before the external mutation runs.
        assert self.owner.uncertain is True
        assert read_json(self.owner.owner.path())['io'] == {'state':'running','field':self.field['name']}
        self.writes.append(deepcopy(argv))
        self.field['value'] = VALUE
        self.after_raw.append((self.owner.uncertain, read_json(self.owner.owner.path())['io']['state']))
        if self.mode == 'malformed': return 'not-json'
        if self.mode == 'negative': return json.dumps({'ok':False,'error':{'code':'ACK_UNKNOWN'}})
        if self.mode == 'missing-data': return json.dumps({'ok':True})
        if self.mode == 'raises': raise Refused('DEPENDENCY_REFUSED','Mutation happened; ACK lost.')
        if argv[6] == 'eval':
            data = dict(verified=self.mode != 'root-negative', locator=self.field['selector'],
                        type=self.field['type'], value=VALUE)
        else:data = {}
        return json.dumps({'ok':True,'data':data})

    def write(self):
        return self.owner._write(self.field, VALUE, self.observed, request_id=self.request['id'])

    def admit(self, monkeypatch):
        settings = configured(); write_json(self.root / 'settings.json', settings)
        ask = self.root / 'fixture-ask.py'; ask.write_text('# Stock Ask boundary only.\n')
        monkeypatch.setenv('ASK_SCRIPT',str(ask))
        self.cli = CLI('codex')
        def runner(argv, **kwargs):
            assert kwargs == dict(text=True,capture_output=True)
            return subprocess.CompletedProcess(argv,0,self.cli(argv),'')
        broker = CompanyWork(self.root, agents=Agents(settings,root=self.root,message_runner=runner),
                             workflow_factory=lambda row:self.owner)
        records = []
        result = WorkerQueue(self.root, action_callback=lambda context,row,**kwargs:
            records.append(broker.dispatch(row,current_request_id=self.routed,action='fill'))).run(
                [broker.owned(self.routed,self.record['id'],'fill')], action='fill',current_request_id=self.routed)
        assert result['ok'], result
        return broker, records[0]['scope']['dispatch_id']


@pytest.fixture
def boundary(source_definition, monkeypatch):
    return Boundary(source_definition, monkeypatch)


@pytest.mark.parametrize('mode,code', [
    ('malformed','BROWSER_PROTOCOL'), ('negative','OPENCLI_REFUSED'), ('missing-data','OPENCLI_REFUSED'),
    ('raises','DEPENDENCY_REFUSED'), ('readback-raises','READBACK_MISMATCH'), ('readback-mismatch','READBACK_MISMATCH')])
def test_unconfirmed_write_retains_running_intent_and_actual_broker_resource(boundary, monkeypatch, mode, code):
    h = boundary; h.mode = mode
    broker, did = h.admit(monkeypatch)
    result = broker.engine(did, assessment_answers=dict(version=1,step_id='reasoning',values={h.field['name']:VALUE}))
    assert result['state'] == 'uncertain' and result['work_receipt']['error']['code'] == code, result
    assert h.owner.uncertain is True and h.field['value'] == VALUE and len(h.writes) == 1
    assert read_json(h.owner.owner.path())['io']['state'] == 'running'
    assert h.followups.status(h.request['id'])['state'] == 'uncertain'
    assert company_reservations(h.root)[0]['state'] == 'active' and len(h.cli.calls) == 1
    assert broker.engine(did, assessment_answers=dict(version=1,step_id='reasoning',values={h.field['name']:VALUE})) == result
    with pytest.raises(Refused) as error:
        broker.engine(did,attempt_nonce='forbidden-new-nonce',
                      assessment_answers=dict(version=1,step_id='reasoning',values={h.field['name']:VALUE}))
    assert error.value.code == 'COMPANY_TOOL_UNCERTAIN' and len(h.writes) == 1
    assert not broker.workers.receipt(did).get('verified')


@pytest.mark.parametrize('mode', ['malformed','negative','root-negative','readback-mismatch'])
def test_engine_owned_root_eval_uses_same_uncertainty_boundary(boundary, mode):
    h = boundary; h.mode = mode
    h.field['selector'] = {'roots':['#task-host'],'selector':'#answer'}
    with pytest.raises(Refused): h.write()
    assert h.owner.uncertain is True and len(h.writes) == 1 and h.writes[0][6] == 'eval'
    assert read_json(h.owner.owner.path())['io']['state'] == 'running'


def test_validated_writer_readback_is_the_only_success_boundary(boundary):
    h = boundary
    h.write()
    assert h.after_raw == [(True,'running')]
    assert h.owner.uncertain is False and len(h.writes) == 1 and h.field['value'] == VALUE
    assert read_json(h.owner.owner.path())['io'] == {'state':'verified','field':h.field['name']}


@pytest.mark.parametrize('stage', ['grant','read'])
def test_pre_dispatch_refusal_has_zero_effect_and_no_mutation_intent(boundary, monkeypatch, stage):
    h = boundary
    def refuse(*args,**kwargs):raise Refused('BROWSER_CONTEXT','Pre-dispatch fixture refusal.')
    monkeypatch.setattr(h.browser, 'authorize_write' if stage == 'grant' else 'read', refuse)
    with pytest.raises(Refused) as error:h.write()
    assert error.value.code == 'BROWSER_CONTEXT'
    assert not h.writes and h.field['value'] == '' and h.owner.uncertain is False
    assert not h.owner.owner.path().exists()
    assert h.followups.status(h.request['id'])['state'] == 'pending'


def test_pre_dispatch_scope_hold_has_zero_effect_then_verified_hold_closes_normally(boundary, monkeypatch):
    h = boundary; broker, did = h.admit(monkeypatch)
    def refuse(*args,**kwargs):raise Refused('BROWSER_CONTEXT','No native write was dispatched.')
    monkeypatch.setattr(h.browser,'authorize_write',refuse)
    result = broker.engine(did, assessment_answers=dict(version=1,step_id='reasoning',values={h.field['name']:VALUE}))
    assert result['state'] == 'held' and result['work_receipt']['error']['code'] == 'BROWSER_CONTEXT'
    assert not h.writes and h.owner.uncertain is False
    assert 'io' not in read_json(h.owner.owner.path())
    assert h.followups.status(h.request['id'])['state'] == 'pending'
    assert company_reservations(h.root)[0]['state'] == 'active'
    closed = broker.finish(did,{'attempt_nonce':'initial'})
    assert closed['verified'] and closed['work_receipt']['state'] == 'held'
    assert company_reservations(h.root)[0]['state'] == 'closed'
