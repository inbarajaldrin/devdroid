"""Agent helpers enforce writer ownership before local state or dependencies."""
import pytest
import integrations
import models
import runtime
from integrations import Agents
from runtime import Refused, write_json
from test_existing_workspace import harness, snapshot
from test_harness_writer import writer_registry


@pytest.mark.parametrize('entrance', ['task', 'message'])
@pytest.mark.parametrize('selected', ['career', 'harness', 'default'])
def test_agent_helpers_refuse_before_configuration_or_dependency_actions(harness, monkeypatch, entrance, selected):
    root = harness if selected == 'career' else harness / 'harness'
    monkeypatch.setattr(integrations, 'HOME', root)
    def unexpected(*args, **kwargs):
        pytest.fail('No model lookup, dependency resolution or command before writer ownership')
    monkeypatch.setattr(models, 'choice', unexpected)
    monkeypatch.setattr(integrations, 'script', unexpected)
    monkeypatch.setattr(integrations, 'run', unexpected)
    before = snapshot(harness)
    agent = Agents({}, root=None if selected == 'default' else root)
    with pytest.raises(Refused) as error:
        agent.task('drafter', {}) if entrance == 'task' else agent.message('Synthetic message')
    assert error.value.code == 'WORKSPACE_READ_ONLY'
    assert before == snapshot(harness)
    assert not (root / '.private').exists()


@pytest.mark.parametrize('layout', ['native', 'harness'])
def test_native_and_enabled_harness_keep_agent_command_behavior(harness, tmp_path, monkeypatch, layout):
    root = tmp_path / 'native' if layout == 'native' else harness / 'harness'
    root.mkdir(exist_ok=True)
    if layout == 'harness':
        write_json(runtime.WRITER_CONFIG, {'version':1, 'workspaces':{str(harness):{'writer':'career'}}})
    (root / 'prompts').mkdir()
    (root / 'prompts/drafter.md').write_text('Synthetic prompt')
    settings = {'drafter':{'agent':'synthetic-agent', 'model':'synthetic-model', 'reasoning_effort':'high'},
                'agent_commands':{'synthetic-agent':{'argv':['synthetic-agent', '{model}', '{reasoning_effort}']}},
                'coordinator':{'agent':'synthetic-agent', 'session':'synthetic-session', 'model':'synthetic-model', 'reasoning_effort':'high'},
                'message_command':['synthetic-message', '{prompt_file}', '{model}', '{reasoning_effort}']}
    calls = []
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return '{"value":"synthetic answer"}'
    monkeypatch.setattr(integrations, 'run', run)
    agent = Agents(settings, root=root)
    assert agent.task('drafter', {}) == {'value':'synthetic answer'}
    assert agent.message('Synthetic message') == {'ok':True, 'state':'queued'}
    assert [call[0][0] for call in calls] == ['synthetic-agent', 'synthetic-message']
    assert (root / '.private/agent-runs').is_dir()
    assert (root / '.private/agent-messages').is_dir()
