"""Actual local native assessment through company sessions, Q18 and the same final guard.

The provider task and cached recruiter source are synthetic, not captured employer DOM.
Only the external /ask and sign-in/OpenCLI process boundaries are substituted.
"""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
from threading import Event

import pytest

from assessment_native import NativeAssessments
from assessment_work import AssessmentWork
from company_work import CompanyWork, run
from integrations import Agents, OpenCLIBrowser
from runtime import CODE, Refused, read_json, write_json
from site_adapters import OPENCLI_VERSION
from test_company_workers import CLI, configured
from test_followups import app, source, message
from test_form_reader import reader
from test_site_companies import public_runtime
from worker_queue import WorkerQueue, company_reservations
from work_request_store import route_native_request
import work_requests
from workflow import digest

FIXTURES = CODE / 'tools/fixtures/assessment-work'
ANSWER = 'Repeatedly halve the sorted search interval until the target is found or the interval is empty.'


class Journey:
    def __init__(self, followups, reader, monkeypatch, tmp_path):
        self.followups, self.root, self.reader = followups, followups.root, reader
        raw = (FIXTURES / 'task.json').read_text().strip()
        context = dict(source_version=json.loads(raw)['source_version'],
                       definition_sha256=hashlib.sha256(raw.encode()).hexdigest())
        # Populate a real local DOM first; only its exact URL is bound below.
        reader((FIXTURES / 'task.html').read_text().replace('__TASK_JSON__', raw)
               .replace('__CONTEXT_DIGEST__', digest(context)))
        source = followups.record_message('fixture-mail', message.__wrapped__())
        assistance = followups.record_assessment(source, request='Help reason about this task', by='phone', context=context)
        native = NativeAssessments(self.root)
        self.record = native.bind(assistance['id'], dict(version=1, company_key='explicit-company',
            company_name='Explicit Company', company_revision='identity-one', account='synthetic',
            adapter_site='fixture', proof_site='example', url=reader.url, context_digest=digest(context)), by='phone')
        self.aid = self.record['id']
        plan = native.preview_fill(self.aid)
        self.fill = followups.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='person-fill')
        self.request_id = route_native_request(self.root, self.fill['id'])
        settings = dict(configured(), live_browser_writes='Enabled', account='synthetic')
        write_json(self.root / 'settings.json', settings)
        (self.root / 'profile.yml').unlink()  # Reasoning needs neither personal facts nor a CV.
        entry = self.root / 'fixture-sign-in.mjs'; entry.write_text('// Boundary only.\n')
        monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
        home = tmp_path / 'adapter-home'; site = home / '.opencli/clis/fixture'; site.mkdir(parents=True)
        script = (FIXTURES / 'reader.js').read_text(); (site / 'reader.js').write_text(script)
        (site / 'package.json').write_text('{"type":"module"}\n')
        write_json(site / 'career.json', dict(version=1, opencli=OPENCLI_VERSION, site='fixture', platform=dict(
            version=1, commands={name:dict(name=name, help=name+' local fixture')
                for name in ('search','detail','form','formfill','submit')},
            reader=dict(path='reader.js', sha256=hashlib.sha256(script.encode()).hexdigest()))))
        monkeypatch.setattr(Path, 'home', lambda: home)
        self.browser = OpenCLIBrowser(settings, root=self.root, runner=reader.runner)
        self.owner = AssessmentWork(self.root, self.aid, browser=self.browser)
        self.native = self.owner.native
        ask = self.root / 'fixture-ask.py'; ask.write_text('# Stock ask boundary only.\n')
        monkeypatch.setenv('ASK_SCRIPT', str(ask))
        self.cli = CLI('codex')
        self.auto = False
        self.results, self.scopes = [], []
        self.broker = CompanyWork(self.root, agents=Agents(settings, root=self.root, message_runner=self.runner),
                                  workflow_factory=self.factory)

    def factory(self, application):
        assert application['id'] == self.aid and application.get('kind') == 'assessment'
        return self.owner

    def answers(self, value=ANSWER):
        return dict(version=1, step_id='reasoning', values={'Explain binary search': value})

    def runner(self, argv, **kwargs):
        assert kwargs == dict(text=True, capture_output=True)
        output = self.cli(argv)  # Actual stock metadata/outcome written BEFORE any work/ACK return.
        prompt = self.cli.calls[-1]['prompt']
        scope = json.loads(next(line for line in prompt.splitlines() if line.startswith('Scope data ')).split(': ',1)[1])
        self.scopes.append(scope)
        assert [row['scope'] for row in company_reservations(self.root)
                if row['scope']['dispatch_id'] == scope['dispatch_id']] == [scope]
        if self.auto:
            payload = self.answers() if scope['action'] == 'fill' else None
            result = run(self.root, scope['dispatch_id'], payload=payload, workflow_factory=self.factory)
            self.results.append(result)
            run(self.root, scope['dispatch_id'], operation='finish',
                result={'attempt_nonce':result['nonce'], 'notes':['Actual local native receipt inspected.']},
                workflow_factory=self.factory)
        return subprocess.CompletedProcess(argv, 0, output, '')

    def admit(self):
        rows = []
        def callback(context, row, **kwargs):
            self.broker.bind(context, self.aid, kind='assessment')
            record = self.broker.dispatch(row, current_request_id=self.request_id, action='fill')
            rows.append(record)
            return record
        result = WorkerQueue(self.root, action_callback=callback,
            workflow_factory=lambda row:self.factory(dict(row, kind='assessment'))).run(
            [self.broker.owned(self.request_id, self.aid, 'fill')], action='fill', current_request_id=self.request_id)
        assert result['ok'], result
        return rows[0]['scope']['dispatch_id']

    def execute(self, raw):
        return work_requests.execute(self.root, route_native_request(self.root, raw),
                                     workflow_factory=self.factory, agent_runner=self.runner)

    def counters(self):
        return self.reader.command('eval', '[window.assessmentInputs,window.assessmentSubmits]')


@pytest.fixture
def journey(app, reader, monkeypatch, tmp_path, public_runtime):
    return Journey(app, reader, monkeypatch, tmp_path)


def test_company_queue_native_fill_then_fresh_person_final_same_session_actual_local_submit(journey):
    h = journey; h.auto = True
    fill = h.execute(h.fill['id'])
    assert fill['state'] == 'completed' and fill['applications'][0]['state'] == 'filled', fill
    assert h.results[0]['state'] == 'filled' and h.results[0]['snapshot']['complete'] is True
    snapshot = h.native.snapshot(h.aid)
    assert snapshot['rows'][0]['value'] == ANSWER and snapshot['files'] == []
    assert snapshot['definition']['step_ids'] == ['reasoning']
    assert h.followups.status(h.fill['id'])['state'] == 'completed'
    assert len(h.cli.calls) == 1 and h.counters() == [1,0] and not h.reader.posts
    assert company_reservations(h.root)[0]['state'] == 'closed'
    assert h.execute(h.fill['id']) == fill and h.counters() == [1,0]
    assert h.browser.state['purpose'] == 'assessment' and 'posting_id' not in h.browser.state
    assert not (h.root / 'data/postings').exists() and not (h.root / '.private/current-requests').exists()
    plan = h.native.preview_submit(h.aid)
    final = h.followups.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce='fresh-person-final')
    last = snapshot['steps'][-1]
    before = deepcopy(h.followups.status(final['id']))
    approved = (last['rows'], last.get('prefix'), last['url'], last)
    dryrun = h.browser.preflight_submit(last['submit_control']['name'], approved,
                                       context=h.native.context(final['id'], h.aid))
    assert dryrun['career_preflight'] is True and h.followups.status(final['id']) == before
    assert h.counters() == [1,0]
    submitted = h.execute(final['id'])
    assert submitted['state'] == 'completed' and submitted['applications'][0]['state'] == 'submitted', submitted
    actual = h.followups.status(final['id'])
    assert actual['state'] == 'completed' and actual['execution_started_at']
    assert actual['receipt']['career_submit'] is True and actual['receipt']['click_method'] == 'guarded-dom'
    assert h.owner.native.browser.read()['confirmation'] == 'Assessment received'
    assert h.counters() == [1,1] and not h.reader.posts
    assert len(h.cli.calls) == 2 and '--start' not in h.cli.calls[1]['argv']
    assert h.cli.calls[0]['session'] == h.cli.calls[1]['session']
    assert h.scopes[0]['company_key'] == h.scopes[1]['company_key']
    assert all(row['state'] == 'closed' for row in company_reservations(h.root))
    assert h.execute(final['id']) == submitted and h.counters() == [1,1] and len(h.cli.calls) == 2


def test_same_nonce_binds_answer_data_before_io_and_new_nonce_can_refill(journey):
    h = journey; did = h.admit()
    first = h.broker.engine(did, assessment_answers=h.answers())
    assert first['state'] == 'filled', first
    before = h.counters()
    assert h.broker.engine(did, assessment_answers=h.answers()) == first
    with pytest.raises(Refused) as error:
        h.broker.engine(did, assessment_answers=h.answers('A different reasoning answer.'))
    assert error.value.code == 'COMPANY_ATTEMPT_CONFLICT' and h.counters() == before
    second = h.broker.engine(did, assessment_answers=h.answers('A different reasoning answer.'), attempt_nonce='intentional-refill')
    assert second['state'] == 'filled' and second['snapshot']['digest'] != first['snapshot']['digest'], second
    assert h.broker.engine(did, assessment_answers=h.answers()) == first  # Original receipt immutable.
    with pytest.raises(Refused): h.broker.finish(did, {'attempt_nonce':'initial'})
    assert h.counters() == [2,0] and len(h.cli.calls) == 1
    assert h.followups.status(h.fill['id'])['state'] == 'pending'


@pytest.mark.parametrize('change,code', [
    ('definition','ASSESSMENT_COVERAGE_REQUIRED'), ('source','ASSESSMENT_SOURCE_CHANGED'),
    ('partial','ASSESSMENT_SOURCE_CHANGED'), ('unknown','FORM_UNREADABLE'),
    ('password',('SENSITIVE_FIELD','HUMAN_SIGN_IN')), ('error','FORM_ERRORS'), ('file','ASSESSMENT_FILE_CONTRACT_REQUIRED'),
    ('personal','ASSESSMENT_ANSWER_REQUIRED')])
def test_unobserved_or_unsafe_tasks_hold_without_submit_or_fabricated_coverage(journey, change, code):
    h = journey; did = h.admit()
    h.owner.attach()  # Apply drift to the owned lease; engine's first open legitimately reloads a setup page.
    script = {
        'definition':"document.querySelector('#task-definition').remove();true",
        'source':"document.querySelector('#task-definition').textContent += ' ';true",
        'partial':"let e=document.querySelector('#task-definition');let d=JSON.parse(e.textContent);d.step_ids.push('unobserved');e.textContent=JSON.stringify(d);true",
        'unknown':"document.querySelector('form').insertAdjacentHTML('beforeend','<div role=slider tabindex=0 aria-label=Unknown>Unknown</div>');true",
        'password':"document.querySelector('form').insertAdjacentHTML('beforeend','<input type=password aria-label=Password value=private-auth-sentinel>');true",
        'error':"document.querySelector('form').insertAdjacentHTML('beforeend','<p role=alert>Answer was not accepted</p>');true",
        'file':"document.querySelector('form').insertAdjacentHTML('beforeend','<label>Solution file<input type=file required></label>');true",
        'personal':"document.querySelector('form').insertAdjacentHTML('beforeend','<label>Your age<input name=age required></label>');true",
    }[change]
    h.reader.command('eval', script)
    result = h.broker.engine(did, assessment_answers=h.answers())
    assert result['state'] == 'held' and result['work_receipt']['error']['code'] in (code if isinstance(code, tuple) else (code,)), result
    assert 'private-auth-sentinel' not in json.dumps(result)
    assert not h.native._path(h.aid, 'fill').exists()
    assert h.counters() == [0,0] and len(h.cli.calls) == 1 and not h.reader.posts
    assert h.followups.status(h.fill['id'])['state'] == 'pending'
    assert company_reservations(h.root)[-1]['state'] == 'active'
    if change == 'personal':
        questions = [read_json(p) for p in (h.root / 'data/questions').glob('*.json')]
        assert any(q.get('applies_to',{}).get('assessment_id') == h.aid for q in questions)


def test_native_mutation_lost_ack_holds_actual_resource_and_never_replays(journey):
    h = journey; did = h.admit()
    original = h.browser.runner
    def lost(argv):
        output = original(argv)
        if len(argv) > 6 and argv[6] == 'fill':
            raise Refused('DEPENDENCY_REFUSED', 'Fixture mutation happened; acknowledgement lost.')
        return output
    h.browser.runner = lost
    result = h.broker.engine(did, assessment_answers=h.answers())
    assert result['state'] == 'uncertain', result
    assert h.followups.status(h.fill['id'])['state'] == 'uncertain'
    assert h.counters() == [1,0] and len(h.cli.calls) == 1
    with pytest.raises(Refused) as error:
        h.broker.engine(did, assessment_answers=h.answers(), attempt_nonce='forbidden-replay')
    assert error.value.code == 'COMPANY_TOOL_UNCERTAIN' and h.counters() == [1,0]
    assert company_reservations(h.root)[-1]['state'] == 'active'
    assert h.broker.workers.receipt(did)['scope'] == h.scopes[0]
