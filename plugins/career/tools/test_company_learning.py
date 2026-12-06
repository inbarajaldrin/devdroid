"""Owned company observation and local learning through actual public entrances."""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

import adapter_learning
from company_work import CompanyWork
from current_requests import CurrentRequests
from integrations import Agents, OpenCLIBrowser
from runtime import CODE, Refused, read_json, write_json
from site_adapters import SiteAdapters
from test_adapter_learning import cli, edit
from test_company_work import company, admitted
from test_company_workers import CLI, configured
from test_core_contracts import install_adapter_reader
from test_form_reader import reader
from test_site_companies import public_runtime
from test_work_requests import search, picked, issue
from test_workflow import make_system, seed
from worker_queue import WorkerQueue, close_company
from integrations import run as dependency_run

FIXTURES = CODE / 'tools/fixtures/company-learning'


def refused(code, call):
    with pytest.raises(Refused) as error:
        call()
    assert error.value.code == code
    return error.value


def test_one_company_reuses_actual_named_session_across_two_ats_roles(company, search):
    broker, cli_transport = company
    first = picked(search)
    request = issue(first, 'fill')
    one = admitted(broker, 'job-one', request, 'fill')
    broker.engine(one['scope']['dispatch_id'])
    broker.finish(one['scope']['dispatch_id'], {'attempt_nonce': 'initial'})
    seed(first, 'job-two')
    rec = first.record('job-two'); rec.update(site='second-ats', login='second-ats')
    first.save(rec)
    second = picked(search, 'job-two')
    request = issue(second, 'fill', ('job-two',))
    two = admitted(broker, 'job-two', request, 'fill')
    second_engine = broker.engine(two['scope']['dispatch_id'])
    assert second_engine['state'] == 'filled' and second.browser.opened[-1][2] == 'second-ats'
    assert broker.finish(two['scope']['dispatch_id'], {'attempt_nonce': 'initial'})['verified']
    assert one['scope']['site'] != two['scope']['site']
    assert one['scope']['company_key'] == two['scope']['company_key']
    assert one['scope']['company_revision'] == two['scope']['company_revision']
    assert len(cli_transport.calls) == 2 and '--start' not in cli_transport.calls[1]['argv']
    assert cli_transport.calls[0]['session'] == cli_transport.calls[1]['session']


def test_company_revision_binds_stable_identity_not_site_login_or_layer(company, search):
    import yaml
    broker, _ = company
    workflow = picked(search)
    request = issue(workflow, 'fill')
    config = dict(id='stable-company', name='Example Company', identity_revision='v1',
                  adapter='first-ats', login='first-login', adapter_company='first-layer')
    path = workflow.root / 'companies.yml'
    path.write_text(yaml.safe_dump({'companies': [config]}))
    first = broker.owned(request, 'job-one', 'fill')
    config.update(adapter='second-ats', login='second-login', adapter_company='second-layer')
    path.write_text(yaml.safe_dump({'companies': [config]}))
    second = broker.owned(request, 'job-one', 'fill')
    assert first['company_key'] == second['company_key'] == 'stable-company'
    assert first['company_revision'] == second['company_revision'] and first['site'] != second['site']
    config['identity_revision'] = 'v2'; path.write_text(yaml.safe_dump({'companies': [config]}))
    assert broker.owned(request, 'job-one', 'fill')['company_revision'] != first['company_revision']


@pytest.fixture
def native(tmp_path, monkeypatch, reader):
    html = (FIXTURES / 'unknown.html').read_text()
    reader(html)
    workflow = make_system(tmp_path)
    workflow.posting_id = workflow._operation_pid = 'job-one'
    site, _ = install_adapter_reader(tmp_path, monkeypatch, 'async(hashFiles,catalog,core)=>core', workspace=tmp_path)
    (site / 'package.json').write_text('{"type":"module"}\n')
    settings = read_json(tmp_path / 'settings.json')
    settings.update(live_browser_writes='Enabled')
    settings.setdefault('roles', {}).update(configured()['roles'])
    write_json(tmp_path / 'settings.json', settings)
    workflow.settings = settings
    entry = tmp_path / 'fixture-sign-in.mjs'; entry.write_text('// Only the external boundary is emulated.\n')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    browser = OpenCLIBrowser(settings, root=tmp_path, runner=reader.runner)
    browser.posting_id = 'job-one'
    rec = workflow.record('job-one')
    rec.update(url=reader.url, adapter='fixture', adapter_application='fixture-application', site='example-company', login='example-company')
    write_json(tmp_path / 'data/postings/job-one.json', rec)
    workflow.browser = browser
    workflow.dispatch('pick', 'job-one', decision='approved')
    ask = tmp_path / 'fixture-ask.py'; ask.write_text('# Never executed.\n')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    transport = CLI('codex')
    def runner(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout=transport(argv), stderr='')
    broker = CompanyWork(tmp_path, agents=Agents(settings, root=tmp_path, message_runner=runner),
                         workflow_factory=lambda application: workflow)
    request = issue(workflow, 'fill')
    dispatch = admitted(broker, 'job-one', request, 'fill')
    return workflow, browser, broker, dispatch['scope']['dispatch_id'], reader, site, transport


def held(native):
    workflow, browser, broker, did, reader, site, transport = native
    receipt = broker.engine(did)
    assert receipt['state'] == 'held' and receipt['work_receipt']['error']['code'] in ('HUMAN_SIGN_IN', 'FORM_UNREADABLE'), receipt
    return receipt


def test_native_observation_preserves_unknowns_blockers_and_questions_without_mutation(native):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    before_questions = {p.name: p.read_bytes() for p in (workflow.root / 'data/questions').glob('*.json')}
    assert before_questions, 'The held engine must create a real Questions/Q6 stop before observation.'
    before_request = CurrentRequests(workflow.root).read(broker.workers.receipt(did)['scope']['current_request_id'])
    from reader_source import native_reader_source
    expected = reader.command('eval', native_reader_source() + '(false,{})')
    reader.command('eval', 'window.fixtureMutations=0;window.fixtureObserver=new MutationObserver(rows=>window.fixtureMutations+=rows.length);window.fixtureObserver.observe(document,{subtree:true,childList:true,attributes:true,characterData:true});true')
    observed = broker.observe(did)
    assert observed['observation'] == expected
    assert observed['observation']['unreadable'] and observed['observation']['unknown'] and observed['observation']['blocked']
    assert reader.command('eval', '[window.fixtureMutations,window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]') == [0, 0, 0, 0]
    assert {p.name: p.read_bytes() for p in (workflow.root / 'data/questions').glob('*.json')} == before_questions
    assert CurrentRequests(workflow.root).read(observed['scope']['current_request_id']) == before_request
    assert len(transport.calls) == 1 and not reader.posts
    refused('HUMAN_SIGN_IN', lambda: browser.bind(workflow.active_state('job-one')['handle']))


@pytest.mark.parametrize('kind', ['password', 'otp', 'challenge', 'signed-out'])
def test_native_authentication_is_not_exposed_and_never_causes_an_action(native, kind):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    if kind in ('password', 'otp'):
        reader.command('eval', "(()=>{const label=document.createElement('label');label.textContent='Authentication';const input=document.createElement('input');input.type=" + json.dumps('password' if kind == 'password' else 'text') + ";input.autocomplete=" + json.dumps('current-password' if kind == 'password' else 'one-time-code') + ";input.value='private-auth-sentinel';label.append(input);document.body.append(label);return true;})()")
        code = 'SENSITIVE_FIELD'
    else:
        reader.command('eval', "document.querySelector('h1').textContent=" + json.dumps('Security challenge' if kind == 'challenge' else 'Signed out') + ';true')
        code = 'HUMAN_SIGN_IN'
        if kind == 'signed-out':
            # Native sign-out evidence is a password control, not an invented text heuristic.
            reader.command('eval', "document.body.insertAdjacentHTML('beforeend','<input type=password aria-label=Password>');true")
            code = 'SENSITIVE_FIELD'
    error = refused(code, lambda: broker.observe(did))
    assert 'private-auth-sentinel' not in str(error)
    assert reader.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]') == [0, 0, 0]
    assert len(transport.calls) == 1 and not reader.posts


def test_real_public_source_and_notes_publication_keeps_engine_hold_and_owned_assignment(native, public_runtime, monkeypatch, capsys):
    import career
    import company_work
    workflow, browser, broker, did, reader, site, transport = native
    monkeypatch.setattr(company_work, 'CompanyWork', lambda root, **kwargs: broker)
    def command(operation, payload=None):
        argv=['--home',str(workflow.root),'company-work',did,'--operation',operation]
        if payload is not None:
            path=workflow.root/'learning-input.json'
            write_json(path,payload)
            argv.extend(['--input-file',str(path)])
        assert career.main(argv)==0
        return json.loads(capsys.readouterr().out)
    first = held(native)
    scope = broker.workers.receipt(did)['scope']
    questions = {p.name: p.read_bytes() for p in (workflow.root / 'data/questions').glob('*.json')}
    assert questions, 'Publication must preserve a real existing engine stop.'
    before_request = CurrentRequests(workflow.root).read(scope['current_request_id'])
    owned = deepcopy(read_json(browser._path(browser.state['handle'])))
    plan = command('learning-preview', dict(layer='platform',edit=patch_for_site(),
        expected_revision=adapter_learning.revision(site.parent, 'fixture')))
    # The public fixture's namespace is selected from owned metadata, not caller routing.
    assert plan['site'] == 'fixture'
    receipt = command('learning-publish', plan)
    assert receipt['revision_after'] == adapter_learning.revision(site.parent, 'fixture')
    assert all((site / name).is_file() for name in plan['files'])
    knowledge = SiteAdapters(site.parent).describe('fixture', company='fixture-company', application='fixture-application')
    assert any(note['text'] == 'Use the learned detail command.\n' for note in knowledge['notes'])
    actual = SiteAdapters(site.parent, runner=dependency_run).invoke('fixture', 'detail')
    assert actual['result']['data'] == {'learned': True}
    assert command('learning-inspect', plan)['selected'] is True
    assert {p.name: p.read_bytes() for p in (workflow.root / 'data/questions').glob('*.json')} == questions
    assert CurrentRequests(workflow.root).read(scope['current_request_id']) == before_request
    assert read_json(browser._path(browser.state['handle'])) == owned
    second = broker.engine(did, attempt_nonce='intentional new attempt after local source learning')
    assert second['nonce'] != first['nonce'] and second['state'] == 'held'
    assert command('observe')['observation']['unknown']
    assert broker.workers.receipt(did)['scope'] == scope
    assert len(transport.calls) == 1
    assert reader.command('eval', 'window.fixtureSubmits') == 0 and not reader.posts


def patch_for_site():
    patch = edit()
    patch['layer']['commands']['detail']['site'] = 'fixture'
    patch['files']['command.js'] = patch['files']['command.js'].replace('"site": "example"', '"site": "fixture"')
    return patch


def preview(native, layer='platform', patch=None):
    workflow, browser, broker, did, reader, site, transport = native
    return broker.learning_preview(did, layer, patch or patch_for_site(),
        expected_revision=adapter_learning.revision(site.parent, 'fixture'))


def test_new_learning_rejects_inactive_unknown_scope_and_missing_reservation(native, public_runtime):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    plan = preview(native)
    revision = adapter_learning.revision(site.parent, 'fixture')
    import uuid
    refused('COMPANY_SCOPE', lambda: broker.observe(str(uuid.uuid4())))
    record = broker.workers.receipt(did)
    record['state'] = 'uncertain'
    path = broker.workers._file('dispatches', did)
    write_json(path, record)
    refused('COMPANY_SCOPE_INACTIVE', lambda: broker.observe(did))
    refused('COMPANY_SCOPE_INACTIVE', lambda: broker.learning_publish(did, plan))
    record['state'] = 'queued'; write_json(path, record)
    close_company(workflow.root, record['scope'])
    refused('WORKER_ADMISSION', lambda: broker.observe(did))
    refused('WORKER_ADMISSION', lambda: preview(native))
    refused('WORKER_ADMISSION', lambda: broker.learning_publish(did, plan))
    assert adapter_learning.revision(site.parent, 'fixture') == revision
    assert len(transport.calls) == 1 and not reader.posts


@pytest.mark.parametrize('layer', ['companies/not-owned', 'applications/not-owned'])
def test_learning_never_invents_company_or_application_layer_keys(native, public_runtime, layer):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    before = adapter_learning.revision(site.parent, 'fixture')
    refused('COMPANY_LEARNING_SCOPE', lambda: preview(native, layer=layer))
    assert adapter_learning.revision(site.parent, 'fixture') == before
    assert not (site / 'revisions').exists()


@pytest.mark.parametrize('layer', ['companies/fixture-company', 'applications/fixture-application'])
def test_learning_accepts_only_current_configured_layer_and_preserves_platform(native, public_runtime, layer):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    plan = preview(native, layer=layer)
    receipt = broker.learning_publish(did, plan)
    manifest = read_json(site / 'career.json')
    assert manifest['platform']['version'] == 1
    kind, key = layer.split('/')
    assert receipt['layer'] == layer and manifest[kind][key]['version'] in (3, 4)
    assert broker.learning_inspect(did, plan)['receipt'] == receipt


@pytest.mark.parametrize('change', ['origin', 'private', 'application', 'layer'])
def test_learning_precommit_drift_refuses_without_installed_source_effects(native, public_runtime, change):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    plan = preview(native)
    before = adapter_learning.revision(site.parent, 'fixture')
    if change == 'origin':
        reader.command('open', 'about:blank')
    elif change == 'private':
        path = browser._path(browser.state['handle']); state = read_json(path)
        state['phase'] = 'changed-before-publication'; write_json(path, state)
    elif change == 'application':
        state = read_json(workflow.session_path('job-one')); state['handle'] = 'different-private-handle'
        write_json(workflow.session_path('job-one'), state)
    else:
        import yaml
        path = workflow.root / 'companies.yml'; config = yaml.safe_load(path.read_text())
        config['companies'][0]['adapter_company'] = 'changed-layer'
        path.write_text(yaml.safe_dump(config))
    with pytest.raises(Refused):
        broker.learning_publish(did, plan)
    assert adapter_learning.revision(site.parent, 'fixture') == before
    assert not (site / 'revisions').exists() and len(transport.calls) == 1


@pytest.mark.parametrize('state', ['uncertain', 'closed'])
def test_saved_learning_inspection_after_uncertainty_or_closure_is_local_readonly(native, public_runtime, monkeypatch, state):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    plan = preview(native); receipt = broker.learning_publish(did, plan)
    if state == 'closed':
        final = broker.finish(did, {'attempt_nonce': 'initial', 'notes': ['Unknown source helper remains pending.']})
        assert final['verified']
    else:
        record = broker.workers.receipt(did); record['state'] = 'uncertain'
        write_json(broker.workers._file('dispatches', did), record)
    def forbidden(*args, **kwargs):
        pytest.fail('Historical learning inspection cannot observe a browser or commit.')
    monkeypatch.setattr(browser, 'runner', forbidden)
    monkeypatch.setattr(adapter_learning, 'publish', forbidden)
    result = broker.learning_inspect(did, plan)
    assert result['selected'] and result['receipt'] == receipt
    refused('COMPANY_SCOPE_INACTIVE', lambda: broker.observe(did))
    assert len(transport.calls) == 1


def test_late_after_commit_private_drift_retains_actual_receipt_without_fake_rollback(native, public_runtime, monkeypatch):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    plan = preview(native)
    original = adapter_learning._atomic
    def late(path, data):
        original(path, data)
        if path == site / 'career.json':
            private = browser._path(browser.state['handle']); captured = read_json(private)
            captured['origin'] = 'https://changed-origin.invalid/'
            write_json(private, captured)
    monkeypatch.setattr(adapter_learning, '_atomic', late)
    refused('COMPANY_LEARNING_UNCERTAIN', lambda: broker.learning_publish(did, plan))
    def forbidden(*args, **kwargs):
        pytest.fail('Read-only reconciliation cannot use native IO or replay publication.')
    monkeypatch.setattr(browser, 'runner', forbidden)
    monkeypatch.setattr(adapter_learning, 'publish', forbidden)
    result = broker.learning_inspect(did, plan)
    assert result['selected'] and result['revision'] == plan['revision_after']
    assert result['publication']['state'] == 'uncertain'
    assert result['publication']['receipt'] == result['receipt']
    assert all((site / name).is_file() for name in plan['files']) and len(transport.calls) == 1


def test_local_browser_command_registration_needs_are_only_data_without_write_grants(native, public_runtime, monkeypatch):
    workflow, browser, broker, did, reader, site, transport = native
    held(native)
    def forbidden(*args, **kwargs):
        pytest.fail('Local publication cannot authorize a browser write.')
    monkeypatch.setattr(browser, 'authorize_write', forbidden)
    patch = dict(files={'fill.js': cli('learned-fill', {'ok': True}, browser=True, access='write', domain='127.0.0.1')
        .replace('"site": "example"', '"site": "fixture"'), 'notes.md': 'Requires a browser grant at use.\n'},
        layer={'commands': {'formfill': dict(name='learned-fill', site='fixture', browser=True, access='write',
            transport='sign-in', domain='127.0.0.1', help='Help learned-fill')}, 'notes': ['notes.md']})
    wrong = deepcopy(patch); wrong['layer']['commands']['formfill']['domain'] = 'wrong-origin.invalid'
    refused('COMPANY_LEARNING_SCOPE', lambda: preview(native, patch=wrong))
    plan = preview(native, patch=patch)
    receipt = broker.learning_publish(did, plan)
    assert receipt['registration_needs']
    assert reader.command('eval', '[window.fixtureClicks,window.fixtureInputs,window.fixtureSubmits]') == [0, 0, 0]
    assert len(transport.calls) == 1 and not reader.posts


@pytest.mark.parametrize('key', [123, 'wrong/key'])
def test_invalid_owned_layer_metadata_refuses_without_inventing_or_normalizing_keys(company, search, key):
    import yaml
    broker, _ = company
    workflow = picked(search)
    rec = workflow.record('job-one'); rec['adapter'] = 'fixture'; workflow.save(rec)
    (workflow.root / 'companies.yml').write_text(yaml.safe_dump({'companies': [dict(
        name='Example Company', adapter='fixture', adapter_company=key)]}))
    refused('ADAPTER_NAME', lambda: broker._learning_meta({'application_id': 'job-one', 'site': 'fixture'}, workflow))
