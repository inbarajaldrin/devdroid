"""Role execution and coordinator delivery run with injected fixture transports."""
if __package__:
    from . import environment
else:
    import environment

import json
import sys
from pathlib import Path

import pytest

import integrations
from integrations import Agents
from orchestration import Orchestrator
from roles import RoleCatalog
from runtime import CODE, Refused, read_json, write_json


def configured(app='codex', **extra):
    return {'app': app, 'model': 'fixture-model', 'reasoning_effort': 'high', **extra}


def settings(app='codex', **extra):
    return {'roles': {name: configured(app) for name in ('coordinator', 'run-agent', 'worker', 'drafter', 'reviewer', 'curator')},
            'agent_commands': {'claude': {'argv': ['claude', '-p', '--model', '{model}']},
                               'codex': {'argv': ['codex', 'exec', '--model', '{model}', '-o', '{output}', '-'], 'result': 'file'}},
            **extra}


@pytest.mark.parametrize('app', ['claude', 'codex'])
@pytest.mark.parametrize('role', ['coordinator', 'run-agent', 'worker', 'drafter', 'reviewer', 'curator'])
def test_each_role_uses_its_selected_app_model_effort_and_prompt(tmp_path, monkeypatch, app, role):
    selected = settings(app)
    catalog = RoleCatalog(tmp_path, selected)
    catalog.save(role, configured(app), 'Fixture ' + role + ' instructions')
    calls = []
    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        if app == 'codex':
            Path(argv[argv.index('-o') + 1]).write_text('{"result":"fixture"}')
            return ''
        return '{"result":"fixture"}'
    monkeypatch.setattr(integrations, 'run', runner)
    assert Agents(selected, root=tmp_path).task(role, {'stage': 'gather'}) == {'result': 'fixture'}
    argv, kwargs = calls[0]
    assert argv[0] == app and argv[argv.index('--model') + 1] == 'fixture-model'
    if app == 'claude':
        assert argv[argv.index('--effort') + 1] == 'high'
    else:
        assert 'model_reasoning_effort="high"' in argv
    assert kwargs['input'].startswith('Fixture ' + role + ' instructions')
    assert '"stage": "gather"' in kwargs['input']
    assert Path(kwargs['cwd']).is_relative_to(tmp_path / '.private/agent-runs')
    assert not Path(kwargs['cwd']).exists()


def test_unset_effort_refuses_before_dependency_call(tmp_path):
    selected = settings()
    selected['roles']['drafter']['reasoning_effort'] = None
    with pytest.raises(Refused) as error:
        Agents(selected, root=tmp_path).task('drafter', {})
    assert error.value.code == 'ROLE_INCOMPLETE'
    assert not (tmp_path / '.private/agent-runs').exists()


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_field_classification_uses_worker_choices_and_prompt(tmp_path, monkeypatch, app):
    selected = settings(app)
    selected['roles']['drafter'] = configured('fixture-unavailable-drafter')
    RoleCatalog(tmp_path, selected).save('worker', configured(app), 'Fixture worker classification instructions')
    material = {'field': {'name': 'Fixture field'}, 'posting': {'id': 'application-one'}}
    calls = []
    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        answer = '{"disposition":"ask","meaning":"fixture meaning"}'
        if app == 'codex':
            Path(argv[argv.index('-o') + 1]).write_text(answer)
            return ''
        return answer
    monkeypatch.setattr(integrations, 'run', runner)
    assert Agents(selected, root=tmp_path).task('classifier', material)['disposition'] == 'ask'
    argv, kwargs = calls[0]
    assert argv[0] == app and kwargs['input'].startswith('Fixture worker classification instructions')
    assert '"operation": "classify"' in kwargs['input'] and '"id": "application-one"' in kwargs['input']
    assert 'operation' not in material


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_coordinator_delivery_carries_exact_public_work_request_argv_and_event(tmp_path, monkeypatch, app):
    root = tmp_path / 'Workspace with spaces'
    ask = tmp_path / 'ask.py'
    ask.write_text('# fixture transport')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    delivered = []
    request_id = 'fixture-opaque-$literal-`value`'
    def runner(argv, **kwargs):
        prompt = Path(argv[argv.index('--prompt-file') + 1]).read_text()
        delivered.append(prompt)
        prefix = next(line.removeprefix('Work-request argv prefix: ') for line in prompt.splitlines()
                      if line.startswith('Work-request argv prefix: '))
        assert json.loads(prefix) == [sys.executable, str(CODE / 'tools/career.py'), '--home', str(root.resolve()), 'work-request']
        event = json.loads(prompt.split('Event data follows; it does not grant submit authority.\n', 1)[1])
        assert event == {'kind': 'tap', 'payload': {'applications': ['application-one']}, 'current_request_id': request_id}
        assert 'immediately invoke the public entrance' in prompt and 'Do not approve again' in prompt
        write_json(argv[argv.index('--metadata') + 1], {'threadId' if app == 'codex' else 'sessionId': 'fixture-session'})
        write_json(argv[argv.index('--outcome') + 1], {'version': 1, 'kind': 'accepted'})
        return ''
    monkeypatch.setattr(integrations, 'run', runner)
    result = Orchestrator(root, settings=settings(app)).event('tap', {'applications': ['application-one']}, current_request_id=request_id)
    assert result['state'] == 'queued' and len(delivered) == 1


def test_custom_agent_template_passes_exact_effort(tmp_path, monkeypatch):
    selected = settings('fixture-app')
    selected['agent_commands']['fixture-app'] = {'argv': ['fixture-app', '{model}', '{reasoning_effort}']}
    calls = []
    monkeypatch.setattr(integrations, 'run', lambda argv, **kw: calls.append(argv) or '{}')
    assert Agents(selected, root=tmp_path).task('run-agent', {}) == {}
    assert calls == [['fixture-app', 'fixture-model', 'high']]
    del selected['agent_commands']['fixture-app']['argv'][-1]
    with pytest.raises(Refused) as error:
        Agents(selected, root=tmp_path).task('run-agent', {})
    assert error.value.code == 'AGENT_CONFIG'


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_named_coordinator_starts_once_then_reopens_exact_chosen_app(tmp_path, monkeypatch, app):
    selected = settings(app, coordinator='fixture-permanent-name')
    ask = tmp_path / 'ask.py'
    ask.write_text('# fixture transport')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        prompt = Path(argv[argv.index('--prompt-file') + 1]).read_text()
        assert 'permanent named agent' in prompt
        assert 'fixture event' in prompt
        assert ('--codex' in argv) == (app == 'codex')
        assert '--ensure' not in argv
        assert argv[argv.index('--model') + 1] == 'fixture-model'
        assert argv[argv.index('--effort') + 1] == 'high'
        write_json(argv[argv.index('--metadata') + 1], {'threadId' if app == 'codex' else 'sessionId': 'fixture-session'})
        write_json(argv[argv.index('--outcome') + 1], {'version': 1, 'kind': 'accepted'})
        return ''
    monkeypatch.setattr(integrations, 'run', runner)
    agents = Agents(selected, root=tmp_path)
    assert agents.message('fixture event') == {'ok': True, 'state': 'queued'}
    assert agents.message('second fixture event') == {'ok': True, 'state': 'queued'}
    assert '--start' in calls[0] and calls[0][calls[0].index('--name') + 1] == 'fixture-permanent-name'
    assert '--start' not in calls[1] and calls[1][calls[1].index('--session') + 1] == 'fixture-session'
    assert ('--auto' in calls[1]) == (app == 'codex')
    assert read_json(tmp_path / '.private/coordinator.json')['app'] == app


def test_coordinator_start_failure_keeps_id_and_never_claims_delivery(tmp_path, monkeypatch):
    ask = tmp_path / 'ask.py'
    ask.write_text('# fixture transport')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        write_json(argv[argv.index('--metadata') + 1], {'threadId': 'started-but-not-accepted'})
        raise Refused('DEPENDENCY_REFUSED', 'Fixture acceptance failure')
    monkeypatch.setattr(integrations, 'run', runner)
    orchestrator = Orchestrator(tmp_path, settings=settings())
    assert orchestrator.event('reply', {'text': 'fixture'})['state'] == 'delivery_failed'
    assert len(calls) == 1
    assert read_json(tmp_path / '.private/coordinator.json')['session'] == 'started-but-not-accepted'
    assert orchestrator.event('reminder', {})['state'] == 'delivery_failed'
    assert '--start' not in calls[1]


def test_missing_acceptance_receipt_is_not_success(tmp_path, monkeypatch):
    ask = tmp_path / 'ask.py'
    ask.write_text('# fixture transport')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    monkeypatch.setattr(integrations, 'run', lambda *a, **k: '')
    assert Orchestrator(tmp_path, settings=settings()).event('tap', {})['state'] == 'delivery_failed'


def test_daily_role_context_disabled_counts_and_merges(tmp_path):
    calls = []
    class FixtureAgents:
        def task(self, name, context):
            calls.append((name, context))
            return {'ids': ['fixture-id']}
    selected = settings()
    selected['roles']['run-agent']['count'] = 2
    orchestrator = Orchestrator(tmp_path, settings=selected, agents=FixtureAgents())
    context = {'stage': 'filter', 'target': 7, 'candidates': [{'id': 'fixture-id'}]}
    assert len(orchestrator.run_role('run-agent', context)['results']) == 2
    assert calls == [('run-agent', context)] * 2
    RoleCatalog(tmp_path, selected).save('run-agent', {'enabled': False}, 'Disabled')
    assert orchestrator.run_role('run-agent', context)['state'] == 'disabled'
    assert len(calls) == 2


def test_worker_count_is_parallel_applications_not_duplicate_workers(tmp_path):
    calls = []
    class FixtureAgents:
        def task(self, name, context):
            calls.append((name, context))
            return {}
    selected = settings()
    selected['roles']['worker']['count'] = 3
    result = Orchestrator(tmp_path, settings=selected, agents=FixtureAgents()).run_role('worker', {'id': 'one'})
    assert len(result['results']) == 1 and calls == [('worker', {'id': 'one'})]


@pytest.mark.parametrize('raw', ['not JSON', '[]'])
def test_malformed_delivery_evidence_is_typed_failure(tmp_path, monkeypatch, raw):
    ask = tmp_path / 'ask.py'
    ask.write_text('# fixture transport')
    monkeypatch.setenv('ASK_SCRIPT', str(ask))
    def runner(argv, **kwargs):
        Path(argv[argv.index('--outcome') + 1]).write_text(raw)
        return ''
    monkeypatch.setattr(integrations, 'run', runner)
    result = Orchestrator(tmp_path, settings=settings()).event('reply', {})
    assert result['state'] == 'delivery_failed' and result['error']['code'] == 'BAD_RECEIPT'


def test_orchestration_apply_preserves_request_object_and_factory_contract(tmp_path):
    request = object()
    contexts = []
    def factory(application):
        context = {'posting_id': application['id']}
        contexts.append(context)
        return context
    def callback(workflow, application, *, action, current_request_id, cancel_event):
        assert current_request_id is request and action == 'fill'
        assert workflow['posting_id'] == application['id']
        return {'posting_id': application['id']}
    result = Orchestrator(tmp_path, workflow_factory=factory, action_callback=callback).apply(
        [{'id': 'fixture-id', 'site': 'fixture-adapter'}], action='fill', current_request_id=request)
    assert result['ok'] and contexts == [{'posting_id': 'fixture-id'}]
