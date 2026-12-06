"""Learned native button -> fresh person request -> default broker/local final guard.

No original harness, provider, real account or external Submit runs. Only model,
Ask and owned browser/sign-in process boundaries are fixtures; the broker,
workflow, Questions, request gates, reader, writer and guard are actual code.
"""
import environment

from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import traceback

import pytest

import adapter_learning
import career
import integrations
from current_requests import CurrentRequests
from integrations import OpenCLIBrowser
from reader_source import native_reader_source
from runtime import CODE, Refused, read_json, write_json
from site_adapters import SiteAdapters
from test_company_button_learning import FIXTURES as BUTTONS, QUESTION, LAYER, patch, questions
from test_company_workers import CLI, configured
from test_core_contracts import install_adapter_reader
from test_form_reader import reader
from test_site_companies import public_runtime
from test_workflow import Agents as ModelReplies, make_system
from testing.workflow_fakes import profile_answer
from worker_queue import company_reservations
from workflow import Workflow

FIXTURES = CODE / 'tools/fixtures/company-button-request'
BASE = 'ce9d584e5f14b12d166a4d52926b9017d1b801c6'
PID = 'job-one'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def core_closure():
    return {path.name: sha(path.read_bytes()) for path in sorted((CODE / 'tools').iterdir())
            if path.is_file() and path.suffix in ('.py', '.js', '.mjs', '.json')
            and not path.name.startswith('test_') and path.name not in ('environment.py', 'conftest.py')}


@pytest.fixture(scope='module')
def retained(tmp_path_factory):
    supplied = os.environ.get('CAREER_BUTTON_REQUEST_PROOF_DIR')
    root = Path(supplied).absolute() if supplied else Path(tempfile.mkdtemp(prefix='career-button-request-proof-')).resolve()
    assert not root.resolve().is_relative_to(tmp_path_factory.getbasetemp().resolve())
    assert not any(part.startswith('pytest-of-') for part in root.parts)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    assert not list(root.glob('case-*.json')), 'Use a new retained proof directory.'
    yield root
    write_json(root / 'run-manifest.json', dict(version=1, baseline=BASE, retirement=False,
        case_files={path.name: sha(path.read_bytes()) for path in sorted(root.glob('case-*.json'))},
        note='Local learned-button/request consumer trace only. Pytest outcome is separate.'))


class Trace:
    def __init__(self, root, native, monkeypatch, dependencies, retained):
        self.root, self.native, self.dependencies, self.retained = root, native, dependencies, retained
        self.core = core_closure()
        self.commands, self.model_calls, self.native_calls, self.guards = [], [], [], []
        self.proofs, self.errors, self.browsers, self.precloses = [], [], [], []
        self.ask = CLI('codex')
        self.model = ModelReplies()
        self.late_drift = False
        self.drifted = False
        self.publication = None
        self.fill_request = self.submit_request = None
        self.outcomes = []
        seed = make_system(root)
        seed.posting_id = seed._operation_pid = PID
        profile_answer(seed, QUESTION, 'No')
        settings = read_json(root / 'settings.json')
        settings.update(live_browser_writes='Enabled', notifications='Disabled',
            timing=dict(settle_stable_seconds=.01, poll_seconds=.01))
        settings.setdefault('roles', {}).update(configured()['roles'])
        for role in ('drafter', 'reviewer'):
            settings['roles'][role] = dict(app='codex', model='explicit-fixture-model', reasoning_effort='high')
        settings['agent_commands'] = dict(codex=dict(
            argv=['fixture-model', '--model', '{model}', '--effort', '{reasoning_effort}', '--role', '{role}'],
            result='stdout'))
        write_json(root / 'settings.json', settings)
        self.settings = settings
        self.site, _ = install_adapter_reader(root, monkeypatch,
            'async(hashFiles,catalog,core)=>core', workspace=root)
        (self.site / 'package.json').write_text('{"type":"module"}\n')
        self.html = (BUTTONS / 'application.html').read_text() + '\n<script>\n' + (FIXTURES / 'confirmation.js').read_text() + '\n</script>'
        native(self.html)
        record = seed.record(PID)
        record.update(url=native.url, adapter='fixture', adapter_application='fixture-application',
                      country='US', site='example-company', login='example-company')
        seed.save(record)
        # Keep public_runtime's installed entry for static Acorn library discovery.
        # All browser/sign-in operations still go through native_process below.
        ask = root / 'fixture-ask.py'; ask.write_text('# External process boundary, never executed.\n')
        monkeypatch.setenv('ASK_SCRIPT', str(ask))
        original_init = OpenCLIBrowser.__init__
        def boundary(browser, settings, *, root=None, runner=None):
            assert Path(root).resolve() == self.root
            original_init(browser, settings, root=root, runner=runner or self.native_process)
            self.browsers.append(browser)  # Keep identities alive; every owner uses the actual constructor.
        monkeypatch.setattr(OpenCLIBrowser, '__init__', boundary)
        monkeypatch.setattr(integrations, 'run', self.process)
        # This setup decision uses normal personal authorization, not terminal input emulation.
        self.fresh().dispatch('pick', PID, decision='approved', by='phone')

    def fresh(self):
        return Workflow(self.root, posting_id=PID)

    def cli(self, *argv):
        output = StringIO()
        with redirect_stdout(output):
            assert career.main(['--home', str(self.root), *argv]) == 0
        result = json.loads(output.getvalue())
        self.commands.append(dict(argv=list(argv), result=deepcopy(result)))
        return result

    def tool(self, did, operation='engine', payload=None, nonce=None):
        argv = ['company-work', did, '--operation', operation]
        if payload is not None:
            path = self.root / ('tool-' + str(len(self.commands)) + '.json')
            write_json(path, payload)
            argv += ['--result-file' if operation == 'finish' else '--input-file', str(path)]
        if nonce is not None:
            argv += ['--attempt-nonce', nonce]
        return self.cli(*argv)

    def counters(self):
        return self.native.command('eval', '''(() => ({clicks:window.fixtureClicks,
          inputs:window.fixtureInputs,submits:window.fixtureSubmits,
          pressed:[...document.querySelectorAll('#sponsorship > button')].map(b=>b.getAttribute('aria-pressed')),
          confirmation:document.querySelector('[data-fixture-confirmation="button-request"]')?.textContent || null}))()''')

    def native_process(self, argv):
        item = dict(argv=deepcopy(argv))
        guard = None
        if argv[0] != 'node' and len(argv) > 7 and argv[6] == 'eval':
            expression = argv[7]
            item['argv'][7] = dict(sha256=sha(expression.encode()), bytes=len(expression.encode()))
            if 'const careerApproved = ' in expression:
                payload, _ = json.JSONDecoder().raw_decode(expression.split('const careerApproved = ', 1)[1].lstrip())
                guard = dict(payload=payload, expression_sha256=sha(expression.encode()))
                if not payload['dry_run'] and self.late_drift:
                    assert not self.drifted
                    self.native.command('eval', "document.querySelector('#sponsorship-no').setAttribute('aria-pressed','false');document.querySelector('#sponsorship-yes').setAttribute('aria-pressed','true');true")
                    self.drifted = True
                    guard['fixture_drift'] = 'pressed-state-after-final-authority-consumption'
                if not payload['dry_run']:
                    entry = CurrentRequests(self.root).read(self.submit_request)['applications'][PID]
                    assert entry['state'] == 'claimed' and entry.get('execution_started_at')
                    guard['request_before_dispatch'] = entry
            elif '--action' in argv:
                item['action'] = argv[argv.index('--action') + 1]
        if argv[0] == 'node' and '--action' in argv:
            item['action'] = argv[argv.index('--action') + 1]
        if argv[0] != 'node' and len(argv) > 7 and argv[6:8] == ['tab', 'close']:
            self.precloses.append(self.counters())
        self.native_calls.append(item)
        raw = self.native.runner(argv)
        if guard is not None:
            guard['result'] = json.loads(raw)['data']
            self.guards.append(guard)
        return raw

    def process(self, argv, **kwargs):
        if argv[0] == 'fixture-model':
            assert set(kwargs) == {'input', 'cwd'}
            assert argv[argv.index('--model') + 1] == 'explicit-fixture-model'
            role = argv[argv.index('--role') + 1]
            context = json.loads(kwargs['input'].rsplit('\n', 1)[1])
            value = self.model.task(role, context)
            self.model_calls.append(dict(argv=deepcopy(argv), role=role, context=context, response=value))
            return json.dumps(value)
        assert str(self.root / 'fixture-ask.py') in argv and not kwargs, (argv, kwargs)
        raw = self.ask(argv)  # Actual stock-shaped metadata/outcome BEFORE the callback returns.
        scope = json.loads(next(line for line in self.ask.calls[-1]['prompt'].splitlines()
                                if line.startswith('Scope data ')).split(': ', 1)[1])
        try:
            if scope['action'] == 'fill':
                self.learn_and_fill(scope)
            else:
                assert scope['action'] == 'submit'
                result = self.tool(scope['dispatch_id'])
                self.outcomes.append(result)
                finished = self.tool(scope['dispatch_id'], 'finish', dict(attempt_nonce=result['nonce']))
                assert finished['verified']
            return raw
        except BaseException:
            self.errors.append(traceback.format_exc())
            raise

    def learn_and_fill(self, scope):
        did = scope['dispatch_id']
        first = self.tool(did)
        assert first['state'] == 'held' and first['work_receipt']['error']['code'] == 'FORM_UNREADABLE'
        owner = self.fresh(); active = owner.active_state(PID)
        lease_path = owner.browser._path(active['handle'])
        lease = read_json(lease_path)
        self.initial_lease = deepcopy(lease)
        q6 = questions(owner)
        request = CurrentRequests(self.root).read(self.fill_request)
        before = self.counters()
        assert q6 and before['clicks'] == before['inputs'] == before['submits'] == 0
        expected = self.native.command('eval', native_reader_source() + '(false,{})')
        self.native.command('eval', 'window.publicationMutations=0;window.publicationObserver=new MutationObserver(rows=>window.publicationMutations+=rows.length);window.publicationObserver.observe(document,{subtree:true,childList:true,attributes:true,characterData:true});true')
        start = len(self.native_calls)
        observation = self.tool(did, 'observe')
        assert observation['observation'] == expected and observation['scope'] == scope
        learning = patch()
        original_patch = deepcopy(learning)
        wrapper = (FIXTURES / 'confirmation-reader.js').read_text().replace(
            '__CAREER_BUTTON_READER__', (BUTTONS / 'reader.js').read_text())
        learning['files']['request-reader.js'] = wrapper
        learning['layer']['reader'] = dict(path='request-reader.js', sha256=sha(wrapper.encode()))
        assert all(learning['files'][name] == text for name,text in original_patch['files'].items())
        plan = self.tool(did, 'learning-preview', dict(layer=LAYER, edit=learning,
            expected_revision=adapter_learning.revision(self.site.parent, 'fixture')))
        published = self.tool(did, 'learning-publish', plan)
        assert self.tool(did, 'learning-inspect', plan)['selected'] is True
        knowledge = SiteAdapters(self.site.parent).describe('fixture', company='fixture-company', application='fixture-application')
        assert knowledge['reader']['source'] == wrapper and knowledge['reader']['sha256'] == sha(wrapper.encode())
        assert (BUTTONS / 'reader.js').read_text() in wrapper
        assert any(note['text'] == (BUTTONS / 'NOTES.md').read_text() for note in knowledge['notes'])
        assert questions(owner) == q6 and CurrentRequests(self.root).read(self.fill_request) == request
        assert read_json(lease_path) == lease and self.counters() == before
        assert self.native.command('eval', 'window.publicationMutations') == 0
        publication_calls = deepcopy(self.native_calls[start:])
        assert all(item.get('action', 'read') == 'read' for item in publication_calls)
        assert not any(item['argv'][0] != 'node' and item['argv'][6] in
                       ('fill', 'type', 'click', 'check', 'uncheck', 'select', 'upload') for item in publication_calls)
        self.publication = dict(first=first, scope=scope, plan=plan, receipt=published,
            observation=observation, questions_sha256={key:sha(value) for key,value in q6.items()},
            request_before=request, request_after=CurrentRequests(self.root).read(self.fill_request),
            lease_before=lease, lease_after=read_json(lease_path), counters_before=before, counters_after=self.counters(),
            dom_mutations=0, process_calls=publication_calls)
        self.native.command('eval', 'window.publicationObserver.disconnect();true')
        count = len(self.native_calls)
        assert self.tool(did) == first and len(self.native_calls) == count
        nonce = 'explicit new fill after local reader publication'
        filled = self.tool(did, nonce=nonce)
        assert filled['state'] == 'filled' and filled['nonce'] != first['nonce'], filled
        fresh = self.fresh(); fresh.active(PID)
        page = fresh.browser.read(); fill = fresh.fill(PID)
        row = next(row for row in fill['rows'] if row['name'] == QUESTION)
        assert fill['complete'] and fresh.review(PID)['coverage_complete'] and row['verified']
        assert row['value'] == 'No' and row['write'] == {'command':'choose-option', 'option':True}
        assert not page['unreadable'] and self.counters()['pressed'] == ['false', 'true']
        assert self.counters()['clicks'] == 1 and self.counters()['submits'] == 0
        self.filled = dict(receipt=filled, fill=fill, native_page=page, counters=self.counters())
        self.fill_finish = self.tool(did, 'finish', dict(attempt_nonce=nonce))
        assert self.fill_finish['verified'] and self.fill_finish['work_receipt']['state'] == 'filled'

    def run(self, late_drift):
        current = CurrentRequests(self.root)
        self.fill_request = current.issue(self.fresh(), [dict(id=PID)], by='phone', intent='fill')['id']
        self.fill_result = self.cli('work-request', self.fill_request)
        assert self.fill_result['state'] == 'completed', json.dumps(self.fill_result) + '\n' + '\n'.join(self.errors)
        assert current.read(self.fill_request)['applications'][PID]['state'] == 'completed'
        assert all(row['state'] == 'closed' for row in company_reservations(self.root))
        owner = self.fresh(); owner.active(PID)
        last = owner.fill(PID)['steps'][-1]
        approved = (deepcopy(last['rows']), last.get('prefix'), last['url'], last)
        with pytest.raises(Refused) as error:
            owner.browser.preflight_submit(last['submit_control']['name'], approved=approved,
                                          context=owner.submit_context(PID, self.fill_request))
        assert error.value.code == 'CURRENT_REQUEST_REQUIRED'
        for box in owner.review(PID)['boxes']:
            if box['state'] != 'approved':
                owner.dispatch('box', PID, name=box['name'], decision='approve', by='phone')
        owner.dispatch('approve-submit', PID, by='phone', fill_digest=owner.review(PID)['fill_digest'])
        assert owner.gate(PID) == []
        self.submit_request = current.issue(owner, [current.snapshot(owner, PID)], by='phone')['id']
        assert self.submit_request != self.fill_request
        before = current.read(self.submit_request)
        context = owner.submit_context(PID, self.submit_request)
        preflight = owner.browser.preflight_submit(last['submit_control']['name'], approved=approved, context=context)
        assert preflight['career_preflight'] is True and current.read(self.submit_request) == before
        assert self.counters()['submits'] == 0 and not (owner.adir(PID) / 'submit-intent.json').exists()
        self.proofs.append(dict(context=context, request_before=before, request_after=current.read(self.submit_request),
            receipt=preflight, counters=self.counters(), intent_exists=False, rejected_fill_request=error.value.code))
        self.late_drift = late_drift
        self.final_result = self.cli('work-request', self.submit_request)
        assert not self.errors, '\n'.join(self.errors)
        assert len(self.ask.calls) == 2 and self.ask.calls[0]['session'] == self.ask.calls[1]['session']
        assert '--start' in self.ask.calls[0]['argv'] and '--start' not in self.ask.calls[1]['argv']
        scopes = [json.loads(next(line for line in call['prompt'].splitlines() if line.startswith('Scope data ')).split(': ',1)[1]) for call in self.ask.calls]
        assert scopes[0]['company_key'] == scopes[1]['company_key']
        assert scopes[0]['dispatch_id'] != scopes[1]['dispatch_id']
        assert [scope['current_request_id'] for scope in scopes] == [self.fill_request, self.submit_request]
        final_guards = [guard for guard in self.guards if guard['payload']['dry_run'] is False]
        assert len(final_guards) == 1 and not self.native.posts
        ledger = current.read(self.submit_request)
        entry = ledger['applications'][PID]
        assert entry.get('claimed_at') and entry.get('execution_started_at')
        intent = read_json(owner.adir(PID) / 'submit-intent.json')
        assert intent['current_request_id'] == self.submit_request and intent['attempted_at']
        if late_drift:
            assert self.drifted and self.final_result['state'] == 'uncertain', self.final_result
            assert final_guards[0]['result'] == {'career_submit':False, 'code':'FORM_CHANGED'}
            terminal = self.counters()
            assert terminal['submits'] == 0 and terminal['clicks'] == 1 and not terminal['confirmation']
            assert entry['state'] == 'uncertain' and not owner.record(PID).get('submission',{}).get('confirmed_at')
            assert any(row['state'] == 'active' for row in company_reservations(self.root))
        else:
            assert self.final_result['state'] == 'completed' and self.final_result['applications'][0]['state'] == 'submitted', self.final_result
            assert final_guards[0]['result']['career_submit'] is True and final_guards[0]['result']['click_method'] == 'guarded-dom'
            assert len(self.precloses) == 1
            terminal = self.precloses[0]
            assert terminal['submits'] == 1 and terminal['clicks'] == 2
            assert terminal['confirmation'] == 'Local application received. Reference BUTTON-1.'
            assert owner.record(PID)['status'] == 'applied' and entry['state'] == 'completed'
            assert (owner.adir(PID) / 'confirmation.png').read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
            assert all(row['state'] == 'closed' for row in company_reservations(self.root))
        count = len(self.native_calls)
        assert self.cli('work-request', self.submit_request) == self.final_result
        assert len(self.native_calls) == count and len(self.ask.calls) == 2
        assert core_closure() == self.core
        package = Path(self.dependencies['opencli'])
        stock = {str(path.relative_to(package)):sha(path.read_bytes()) for path in sorted((package/'dist').rglob('*.js'))}
        stock['package.json'] = sha((package/'package.json').read_bytes())
        files = [Path(__file__), BUTTONS/'application.html', BUTTONS/'reader.js', BUTTONS/'NOTES.md',
                 FIXTURES/'confirmation.js', FIXTURES/'confirmation-reader.js',
                 CODE/'tools/test_company_button_learning.py', CODE/'tools/test_company_workers.py',
                 CODE/'tools/test_core_contracts.py', CODE/'tools/test_workflow.py',
                 CODE/'tools/test_form_reader.py', CODE/'tools/testing/opencli_local.mjs']
        write_json(self.retained / ('case-' + ('late-pressed-drift' if late_drift else 'local-confirmed-submit') + '.json'),
            dict(version=1, baseline=BASE, retirement=False, scope='synthetic-learned-button-request-consumer',
                publication=self.publication, filled=self.filled, fill_finish=self.fill_finish,
                fill_request=current.read(self.fill_request), submit_request=ledger,
                preflight=self.proofs, final_result=self.final_result, company_scopes=scopes,
                ask_calls=self.ask.calls, commands=self.commands, model_calls=self.model_calls,
                guards=self.guards, native_calls=self.native_calls, terminal=terminal,
                reservations=company_reservations(self.root), intent=intent, posting=owner.record(PID),
                browser_constructor_count=len(self.browsers), initial_lease=self.initial_lease,
                core_closure=self.core, core_closure_sha256=sha(json.dumps(self.core,sort_keys=True,separators=(',',':')).encode()),
                harness={str(path.relative_to(CODE)):sha(path.read_bytes()) for path in files},
                application_html_sha256=sha(self.html.encode()), stock_raw_closure=stock,
                stock_version=read_json(package/'package.json')['version'],
                limits=['Synthetic bare-button source only; Ashby supplies structural support, no new employer capture',
                        'Fixture-person approvals and current requests only; local prevented submit, no HTTP POST or real account',
                        'No source helper, stage/copy2, catalog, SourceActionPlan or migration retirement claim']))


@pytest.mark.parametrize('late_drift', [False, True], ids=['confirmed-local-submit', 'late-pressed-drift'])
def test_public_learning_fill_then_new_person_request_same_company_session_native_final(
        tmp_path, monkeypatch, reader, public_runtime, browser_dependencies, retained, late_drift):
    trace = Trace(tmp_path, reader, monkeypatch, browser_dependencies, retained)
    trace.run(late_drift)
