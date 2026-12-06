"""Owned source-shaped button learning through actual CLI, writer and final guard."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

import adapter_learning
import career
import company_work
from company_work import CompanyWork
from current_requests import CurrentRequests
from integrations import Agents, OpenCLIBrowser
from reader_source import native_reader_source
from runtime import CODE, Refused, read_json, write_json
from site_adapters import SiteAdapters
from test_company_work import admitted
from test_company_workers import CLI, configured
from test_core_contracts import install_adapter_reader
from test_form_reader import reader
from test_site_companies import public_runtime
from test_work_requests import issue
from test_workflow import make_system
from testing.workflow_fakes import profile_answer
from worker_queue import company_reservations

FIXTURES = CODE / 'tools/fixtures/company-button-learning'
QUESTION = 'Do you require sponsorship?'
LAYER = 'applications/fixture-application'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def patch():
    files = {name: (FIXTURES / name).read_text() for name in ('reader.js', 'NOTES.md')}
    return dict(files=files, layer=dict(reader=dict(path='reader.js',
        sha256=hashlib.sha256(files['reader.js'].encode()).hexdigest()), notes=['NOTES.md']))


def test_reader_only_preview_is_source_bound_and_keeps_existing_writer_commands(tmp_path, monkeypatch, public_runtime):
    workspace = tmp_path / 'workspace'; workspace.mkdir()
    site, original = install_adapter_reader(tmp_path, monkeypatch,
        'async(hashFiles,catalog,core)=>core', workspace=workspace)
    (site / 'package.json').write_text('{"type":"module"}\n')
    before = {p.relative_to(site): p.read_bytes() for p in site.rglob('*') if p.is_file()}
    plan = adapter_learning.preview(site.parent, 'fixture', LAYER, patch(),
        expected_revision=adapter_learning.revision(site.parent, 'fixture'))
    selected = plan['manifest']['applications']['fixture-application']
    assert selected['reader']['sha256'] == sha(FIXTURES / 'reader.js')
    assert selected['reader']['path'].startswith('revisions/')
    assert selected.get('commands') == original['applications']['fixture-application'].get('commands')
    assert plan['manifest']['platform'] == original['platform']
    assert plan['manifest']['companies'] == original['companies']
    assert {p.relative_to(site): p.read_bytes() for p in site.rglob('*') if p.is_file()} == before


@pytest.fixture
def owned(tmp_path, monkeypatch, reader, capsys):
    reader((FIXTURES / 'application.html').read_text())
    workflow = make_system(tmp_path)
    workflow.posting_id = workflow._operation_pid = 'job-one'
    profile_answer(workflow, QUESTION, 'No')  # Fictional person confirmation before actor/scope creation.
    site, _ = install_adapter_reader(tmp_path, monkeypatch,
        'async(hashFiles,catalog,core)=>core', workspace=tmp_path)
    (site / 'package.json').write_text('{"type":"module"}\n')
    settings = read_json(tmp_path / 'settings.json')
    settings.update(live_browser_writes='Enabled')
    settings.setdefault('roles', {}).update(configured()['roles'])
    write_json(tmp_path / 'settings.json', settings); workflow.settings = settings
    entry = tmp_path / 'fixture-sign-in.mjs'; entry.write_text('// External identity boundary only.\n')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    browser = OpenCLIBrowser(settings, root=tmp_path, runner=reader.runner)
    browser.posting_id = 'job-one'
    rec = workflow.record('job-one')
    rec.update(url=reader.url, adapter='fixture', adapter_application='fixture-application', country='US',
               site='example-company', login='example-company')
    write_json(tmp_path / 'data/postings/job-one.json', rec)
    workflow.browser = browser
    workflow.dispatch('pick', 'job-one', decision='approved')
    ask = tmp_path / 'fixture-ask.py'; ask.write_text('# Stock metadata/outcome boundary is injected.\n')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    transport = CLI('codex')
    def runner(argv, **kwargs):
        assert kwargs == dict(text=True, capture_output=True)
        return subprocess.CompletedProcess(argv, 0, stdout=transport(argv), stderr='')
    broker = CompanyWork(tmp_path, agents=Agents(settings, root=tmp_path, message_runner=runner),
                         workflow_factory=lambda application: workflow)
    request = issue(workflow, 'fill')
    record = admitted(broker, 'job-one', request, 'fill')
    did, scope = record['scope']['dispatch_id'], record['scope']
    def selected(root, **kwargs):
        assert Path(root).resolve() == workflow.root and not kwargs
        return broker  # Inject the same owned browser/transport, not an alternate operation path.
    monkeypatch.setattr(company_work, 'CompanyWork', selected)
    def command(operation, payload=None, *, nonce=None):
        argv = ['--home', str(workflow.root), 'company-work', did, '--operation', operation]
        if payload is not None:
            path = workflow.root / 'learning-input.json'; write_json(path, payload)
            argv.extend(['--input-file', str(path)])
        if nonce is not None:
            argv.extend(['--attempt-nonce', nonce])
        assert career.main(argv) == 0
        return json.loads(capsys.readouterr().out)
    return workflow, browser, broker, scope, reader, site, transport, command


def questions(workflow):
    return {p.name: p.read_bytes() for p in (workflow.root / 'data/questions').glob('*.json')}


def publish(owned):
    workflow, browser, broker, scope, native, site, transport, command = owned
    first = command('engine')
    assert first['state'] == 'held' and first['work_receipt']['error']['code'] == 'FORM_UNREADABLE'
    q6, request = questions(workflow), CurrentRequests(workflow.root).read(scope['current_request_id'])
    assert q6, 'Original engine hold must have actual Questions/Q6 evidence.'
    lease = read_json(browser._path(browser.state['handle']))
    before = native.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]')
    expected = native.command('eval', native_reader_source() + '(false,{})')
    native.command('eval', 'window.learningMutations=0;window.learningObserver=new MutationObserver(rows=>window.learningMutations+=rows.length);window.learningObserver.observe(document,{subtree:true,childList:true,attributes:true,characterData:true});true')
    observed = command('observe')
    assert observed['scope'] == scope and observed['observation']['unreadable']
    assert observed['observation'] == expected
    assert {item['selector'] for item in observed['observation']['unknown']} == {'#sponsorship-yes', '#sponsorship-no'}
    plan = command('learning-preview', dict(layer=LAYER, edit=patch(),
        expected_revision=adapter_learning.revision(site.parent, 'fixture')))
    receipt = command('learning-publish', plan)
    assert command('learning-inspect', plan)['selected'] is True
    knowledge = SiteAdapters(site.parent).describe('fixture', company='fixture-company', application='fixture-application')
    assert knowledge['reader']['source'] == (FIXTURES / 'reader.js').read_text()
    assert any(note['text'] == (FIXTURES / 'NOTES.md').read_text() for note in knowledge['notes'])
    assert receipt['revision_after'] == adapter_learning.revision(site.parent, 'fixture')
    assert questions(workflow) == q6 and CurrentRequests(workflow.root).read(scope['current_request_id']) == request
    assert read_json(browser._path(browser.state['handle'])) == lease
    assert native.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]') == before == [0, 0, 0]
    assert native.command('eval', 'window.learningMutations') == 0
    assert broker.workers.scope(scope['dispatch_id']) == scope and len(transport.calls) == 1
    return first, lease


def test_owned_cli_reader_publication_new_nonce_fills_then_same_guard_comparison_only(owned, public_runtime):
    workflow, browser, broker, scope, native, site, transport, command = owned
    unchanged = {name: sha(CODE / 'tools' / name) for name in
        ('integrations.py', 'submit-page.js', 'native_final.py', 'root_actions.py', 'structured_fields.py')}
    first, lease = publish(owned)
    assert command('engine') == first  # Same nonce is inspection, never an engine replay.
    nonce = 'intentional fill after owned reader publication'
    second = command('engine', nonce=nonce)
    assert second['state'] == 'filled' and second['nonce'] != first['nonce'], second
    fill, review = workflow.fill('job-one'), workflow.review('job-one')
    assert fill['complete'] is True and review['coverage_complete'] is True
    answer = next(row for row in fill['rows'] if row['name'] == QUESTION)
    assert answer['value'] == 'No' and answer['verified'] is True and not answer['missing']
    assert answer['write'] == {'command': 'choose-option', 'option': True}
    page = browser.read()
    assert not page['unreadable']
    assert [item for item in page['handled_selectors'] if item['field'] == QUESTION] == [
        {'selector': '#sponsorship-yes', 'field': QUESTION}, {'selector': '#sponsorship-no', 'field': QUESTION}]
    assert native.command('eval', "[document.querySelector('#sponsorship-yes').getAttribute('aria-pressed'),document.querySelector('#sponsorship-no').getAttribute('aria-pressed')]") == ['false', 'true']
    assert native.command('eval', 'window.fixtureClicks') == 1
    current = CurrentRequests(workflow.root)
    assert current.selection(scope['current_request_id'], 'job-one', intent='fill')
    workflow.verified_materials(workflow.record('job-one'))
    snapshot = current.snapshot(workflow, 'job-one')
    assert snapshot == second['snapshot'] and fill['material_digest'] == workflow.material_digest(workflow.record('job-one'))
    assert broker.verify_result(scope, {'attempt_nonce': nonce})['state'] == 'filled'
    last = fill['steps'][-1]
    preflight = browser.preflight_submit(last['submit_control']['name'],
        approved=(last['rows'], last.get('prefix'), last['url'], last), context=None)
    assert preflight['career_preflight'] is True  # Native comparison only, no request-aware approval assertion.
    with pytest.raises(Refused) as refusal:
        current.validate(workflow, scope['current_request_id'], 'job-one')
    assert refusal.value.code == 'CURRENT_REQUEST_REQUIRED'
    assert current.snapshot(workflow, 'job-one') == snapshot
    assert broker.workers.scope(scope['dispatch_id']) == scope
    assert company_reservations(workflow.root)[0]['state'] == 'active'
    assert len(transport.calls) == 1 and not native.posts
    assert native.command('eval', 'window.fixtureSubmits') == 0
    assert not (workflow.adir('job-one') / 'submit-intent.json').exists()
    final_lease = read_json(browser._path(browser.state['handle']))
    assert all(final_lease[key] == lease[key] for key in ('handle', 'tab', 'account', 'site', 'context', 'origin'))
    assert {name: sha(CODE / 'tools' / name) for name in unchanged} == unchanged


@pytest.mark.parametrize('change', ['unknown', 'password', 'blocker', 'ambiguous', 'label-drift', 'selector-drift'])
def test_learned_reader_preserves_unexplained_native_facts_and_refuses_new_fill(owned, public_runtime, change):
    workflow, browser, broker, scope, native, site, transport, command = owned
    publish(owned)
    scripts = {
        'unknown': "document.querySelector('form').insertAdjacentHTML('beforeend','<div id=unrelated role=slider tabindex=0 aria-label=Unimplemented>Unknown</div>');true",
        'password': "document.querySelector('form').insertAdjacentHTML('beforeend','<input type=password aria-label=Password value=private-auth-sentinel>');true",
        'blocker': "document.body.insertAdjacentHTML('beforeend','<dialog open aria-modal=true>Unknown notice<button type=button>Close</button></dialog>');true",
        'ambiguous': "document.querySelectorAll('#sponsorship button').forEach(button=>button.setAttribute('aria-pressed','true'));true",
        'label-drift': "document.querySelector('#sponsorship-no').textContent='Different answer';true",
        'selector-drift': "document.querySelector('#sponsorship-no').id='changed-selector';true",
    }
    native.command('eval', scripts[change])
    before = native.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]')
    if change == 'password':
        with pytest.raises(Refused) as error:
            command('observe')
        assert error.value.code == 'SENSITIVE_FIELD' and 'private-auth-sentinel' not in str(error.value)
    else:
        observed = command('observe')['observation']
        if change == 'blocker':
            assert observed['blocked'] is True
        elif change == 'unknown':
            assert any(item['selector'] == '#unrelated' for item in observed['unknown'])
    result = command('engine', nonce='intentional refusal after ' + change)
    assert result['state'] == 'held' and result['work_receipt']['error']['code'] in (
        'FORM_UNREADABLE', 'HUMAN_SIGN_IN', 'SENSITIVE_FIELD'), result
    assert 'private-auth-sentinel' not in json.dumps(result)
    assert native.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]') == before
    assert company_reservations(workflow.root)[0]['state'] == 'active'
    assert broker.workers.scope(scope['dispatch_id']) == scope and len(transport.calls) == 1 and not native.posts


@pytest.mark.parametrize('timing', ['before-preflight', 'after-reader-snapshot'])
def test_same_native_final_guard_refuses_pressed_drift_even_after_reader_snapshot(owned, public_runtime, monkeypatch, timing):
    workflow, browser, broker, scope, native, site, transport, command = owned
    publish(owned)
    filled = command('engine', nonce='intentional fill before native drift probe')
    assert filled['state'] == 'filled', filled
    fill = workflow.fill('job-one'); last = fill['steps'][-1]
    drift = "document.querySelector('#sponsorship-no').setAttribute('aria-pressed','false');document.querySelector('#sponsorship-yes').setAttribute('aria-pressed','true');"
    if timing == 'before-preflight':
        native.command('eval', drift + 'true')
    else:
        # Existing test seam: mutate only after the final reader computed its snapshot.
        from test_shadow_submit import stale_final_reader
        source = stale_final_reader(browser._reader(), drift)
        monkeypatch.setattr(browser, '_reader', lambda: source)
    before = native.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]')
    with pytest.raises(Refused) as error:
        browser.preflight_submit(last['submit_control']['name'],
            approved=(last['rows'], last.get('prefix'), last['url'], last), context=None)
    assert error.value.code == 'FORM_CHANGED'
    assert native.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]') == before
    assert native.command('eval', 'window.fixtureSubmits') == 0 and not native.posts
    assert len(transport.calls) == 1 and company_reservations(workflow.root)[0]['state'] == 'active'
