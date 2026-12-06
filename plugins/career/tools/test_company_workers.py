"""Company full-agent ownership through the real Agents /ask entrance, with CLI fixtures."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
import json
from pathlib import Path
from threading import Barrier, Thread

import pytest

import integrations
from company_workers import CompanyWorkers, context_configuration
from integrations import Agents
from roles import RoleCatalog
from runtime import Refused, read_json, write_json

FIXTURES = Path(__file__).parent / 'fixtures/company-workers'


def configured(app='codex', **options):
    return {'roles': {'worker': dict(app=app, model='explicit-fixture-model', reasoning_effort='high', **options)}}


class CLI:
    """The real transport builds argv; this fake writes stock ask metadata/outcome files."""
    def __init__(self, app, mode='accepted'):
        self.app, self.mode, self.calls = app, mode, []
        self.receipts = read_json(FIXTURES / 'ask-receipts.json')
        self.sessions = {}

    def __call__(self, argv, **kwargs):
        assert not kwargs
        assert argv[0] == 'env' and argv[1:3] == ['-u', 'CLAUDE_CODE_AUTO_COMPACT_WINDOW']
        if self.app == 'claude':
            assert 'CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000' in argv
            assert '--codex' not in argv
        else:
            assert '--codex' in argv
            assert not any(arg.startswith('CLAUDE_CODE_AUTO_COMPACT_WINDOW=') for arg in argv)
            assert not any('model_context_window' in arg for arg in argv)
        assert argv[argv.index('--model') + 1] == 'explicit-fixture-model'
        assert argv[argv.index('--effort') + 1] == 'high'
        assert '--no-wait' in argv and '--raw' in argv
        prompt = Path(argv[argv.index('--prompt-file') + 1]).read_text()
        if '--start' in argv:
            name = argv[argv.index('--name') + 1]
            id_key = 'threadId' if self.app == 'codex' else 'sessionId'
            template_id = self.receipts[self.app + '_accepted']['metadata'][id_key]
            self.sessions.setdefault(name, template_id[:-12] + f'{len(self.sessions) + 1:012x}')
            session = self.sessions[name]
        else:
            assert '--exact' in argv
            session = argv[argv.index('--session') + 1]
            assert ('--auto' in argv) == (self.app == 'codex')
        item = deepcopy(self.receipts[self.app + '_' + self.mode])
        id_key = 'threadId' if self.app == 'codex' else 'sessionId'
        item['metadata'][id_key] = session
        item['outcome'][id_key] = session
        self.calls.append(dict(argv=argv, prompt=prompt, session=session))
        write_json(argv[argv.index('--metadata') + 1], item['metadata'])
        if self.mode != 'missing':
            write_json(argv[argv.index('--outcome') + 1], item['outcome'])
        if item.get('exit_code'):
            raise Refused('DEPENDENCY_REFUSED', 'Fixture CLI failure, no retry.')
        return json.dumps(item['metadata'])


class Harness:
    def __init__(self, root, monkeypatch, app='codex', mode='accepted'):
        self.root, self.settings = root, configured(app)
        write_json(root / 'settings.json', self.settings)
        ask = root / 'ask.py'
        ask.write_text('# Never executed: the dependency runner is replaced.')
        monkeypatch.setenv('ASK_SCRIPT', str(ask))
        self.cli = CLI(app, mode)
        monkeypatch.setattr(integrations, 'run', self.cli)
        self.owned = {
            'role-a': dict(id='role-a', company_key='owned:company/A', company_revision='v1', site='workday'),
            'role-b': dict(id='role-b', company_key='owned:company/A', company_revision='v1', site='workday'),
            'role-c': dict(id='role-c', company_key='owned:company/B', company_revision='v1', site='workday')}
        self.events, self.actual, self.validations, self.verifications = [], {}, [], []
        self.workers = self.instance()

    def validate(self, request_id, application_id, action):
        self.validations.append((request_id, application_id, action))
        return deepcopy(self.owned[application_id])

    def verify(self, scope, result):
        self.verifications.append((deepcopy(scope), deepcopy(result)))
        # Actual receipt is a distinct parent's record, never the agent's completion claim.
        if scope['dispatch_id'] not in self.actual:
            raise Refused('ACTUAL_RECEIPT_MISSING', 'No guarded work receipt.')
        return deepcopy(self.actual[scope['dispatch_id']])

    def instance(self):
        return CompanyWorkers(self.root, validate_scope=self.validate, verify_result=self.verify,
                              journal=self.events.append)

    def dispatch(self, pid='role-a', request='opaque request / A?\nunchanged'):
        return self.workers.dispatch(self.owned[pid], current_request_id=request, action='fill')

    def finish(self, receipt, state='filled', **result):
        scope = receipt['scope']
        self.actual[scope['dispatch_id']] = dict(id=scope['application_id'], state=state, actual_receipt='guarded-work')
        return self.workers.record_result(scope, result)


def refused(code, operation):
    with pytest.raises(Refused) as error:
        operation()
    assert error.value.code == code


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_full_agent_sequential_roles_reuse_exact_session_and_scope(tmp_path, monkeypatch, app):
    h = Harness(tmp_path, monkeypatch, app)
    first = h.dispatch()
    assert first['state'] == 'queued' and first.get('verified') is not True
    scope = first['scope']
    assert scope['current_request_id'] == 'opaque request / A?\nunchanged'
    prompt = h.cli.calls[0]['prompt']
    assert 'FULL company agent' in prompt and 'same Q6 line' in prompt and 'current request final' in prompt
    tool_line = next(line for line in prompt.splitlines() if line.startswith('Public tool argv'))
    tool = json.loads(tool_line.split(': ', 1)[1])
    assert tool[-2:] == ['company-work', scope['dispatch_id']] and tool.count(scope['dispatch_id']) == 1
    assert '--home' in tool and str(tmp_path) in tool
    assert h.workers.scope(scope['dispatch_id']) == scope
    refused('COMPANY_BUSY', lambda: h.dispatch('role-b'))
    assert len(h.cli.calls) == 1
    result = dict(notes=['Company-specific control needs user answer.'], opencli_commands=[['opencli', 'fixture', 'inspect']])
    final = h.finish(first, **result)
    assert final['verified'] and final['state'] == 'completed'
    projected = [event for event in h.events if event['event'] == 'result']
    assert projected[0]['scope'] == scope and projected[0]['result'] == result
    assert projected[0]['work_receipt']['actual_receipt'] == 'guarded-work'
    h.workers = h.instance()  # Process-equivalent new object, persistence is the source of identity.
    second = h.dispatch('role-b')
    assert second['state'] == 'queued'
    assert h.cli.calls[1]['session'] == h.cli.calls[0]['session']
    assert '--start' not in h.cli.calls[1]['argv']
    assert second['scope']['dispatch_id'] != scope['dispatch_id']
    assert second['scope']['selection']['choices']['model'] == 'explicit-fixture-model'
    assert h.dispatch() == final and len(h.cli.calls) == 2


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_lost_ack_is_held_across_restart_without_auto_replay(tmp_path, monkeypatch, app):
    h = Harness(tmp_path, monkeypatch, app, 'ack_lost')
    first = h.dispatch()
    assert first['state'] == 'uncertain'
    owner = read_json(h.workers._file('companies', 'owned:company/A'))
    assert owner['session'] == h.cli.calls[0]['session'] and owner['active'] == first['scope']['dispatch_id']
    events = [event['transport']['event'] for event in h.events if event['event'] == 'transport']
    assert events == ['session-known', 'unknown', 'error']
    h.workers = h.instance()
    assert h.dispatch() == first and len(h.cli.calls) == 1
    refused('COMPANY_BUSY', lambda: h.dispatch('role-b'))
    refused('COMPANY_SCOPE_INACTIVE', lambda: h.workers.scope(first['scope']['dispatch_id']))
    final = h.finish(first)
    assert final['state'] == 'completed' and len(h.cli.calls) == 1


def test_two_companies_share_site_but_not_agent(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first, second = h.dispatch(), h.dispatch('role-c')
    assert first['state'] == second['state'] == 'queued'
    assert first['scope']['site'] == second['scope']['site'] == 'workday'
    assert h.cli.calls[0]['session'] != h.cli.calls[1]['session']
    assert read_json(h.workers._file('companies', 'owned:company/A'))['name'] != read_json(h.workers._file('companies', 'owned:company/B'))['name']
    # Capacity is deliberately owned by WorkerQueue/parent, not by this sidecar.
    assert not (tmp_path / '.private/worker-slots').exists()


def test_same_company_concurrent_dispatch_is_serialized_durably(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    gate, results = Barrier(2), []
    def dispatch(pid):
        gate.wait()
        try:
            results.append(h.instance().dispatch(h.owned[pid], current_request_id='one', action='fill')['state'])
        except Refused as error:
            results.append(error.code)
    threads = [Thread(target=dispatch, args=(pid,)) for pid in ('role-a', 'role-b')]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()
    assert sorted(results) == ['COMPANY_BUSY', 'queued'] and len(h.cli.calls) == 1


def test_no_company_key_is_inferred_from_shared_hostname_or_posting_id(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    h.owned['role-a'].pop('company_key')
    h.owned['role-a']['url'] = 'https://shared.workday.example/company-a'
    refused('COMPANY_SCOPE', h.dispatch)
    assert not h.cli.calls


@pytest.mark.parametrize('change', ['company_key', 'company_revision', 'site', 'preferences', 'role'])
def test_changed_scope_preferences_or_role_hold_public_tool_and_results(tmp_path, monkeypatch, change):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    if change in ('company_key', 'company_revision', 'site'):
        h.owned['role-a'][change] = 'changed'
        code = 'COMPANY_SCOPE_STALE'
    else:
        chosen = read_json(tmp_path / 'settings.json')
        if change == 'role':
            chosen['roles']['worker']['model'] = 'different-model'
        else:
            chosen['live_browser_writes'] = 'Disabled'
        write_json(tmp_path / 'settings.json', chosen)
        code = 'COMPANY_PREFERENCES_STALE'
    refused(code, lambda: h.workers.scope(first['scope']['dispatch_id']))
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'held'
    refused(code, lambda: h.finish(first))
    assert not h.verifications and len(h.cli.calls) == 1


def test_completed_claim_and_wrong_scope_cannot_mint_completion(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    refused('ACTUAL_RECEIPT_MISSING', lambda: h.workers.record_result(first['scope'], {'completed': True}))
    for key in ('company_key', 'company_revision', 'application_id', 'current_request_id', 'action'):
        wrong = dict(first['scope'], **{key: 'other'})
        refused('COMPANY_SCOPE', lambda: h.workers.record_result(wrong, {'completed': True}))
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'held'
    h.workers.verify_result = lambda scope, result: True
    refused('COMPANY_RESULT_UNVERIFIED', lambda: h.workers.record_result(first['scope'], {'completed': True}))
    assert len(h.cli.calls) == 1


def test_verified_uncertain_retains_company_and_duplicate_result_is_idempotent(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    final = h.finish(first, state='uncertain', notes=['Inspect actual receipt.'])
    assert final['state'] == 'uncertain' and final['verified']
    refused('COMPANY_BUSY', lambda: h.dispatch('role-b'))
    before = len(h.events)
    assert h.workers.record_result(first['scope'], final['result']) == final
    assert len(h.events) == before
    refused('COMPANY_RESULT_CONFLICT', lambda: h.workers.record_result(first['scope'], {'completed': True}))


def test_publication_failure_keeps_active_and_does_not_replay_event(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    count = []
    def fail(event):
        count.append(event)
        raise RuntimeError('fixture journal failure')
    h.workers.journal = fail
    refused('COMPANY_JOURNAL_CALLBACK', lambda: h.finish(first, notes=['Keep Q6 context.']))
    held = h.workers.receipt(first['scope']['dispatch_id'])
    assert held['state'] == 'held'
    refused('COMPANY_JOURNAL_CALLBACK', lambda: h.workers.record_result(first['scope'], held['result']))
    assert h.workers.receipt(first['scope']['dispatch_id']) == held
    assert len(count) == 1 and len(h.cli.calls) == 1
    refused('COMPANY_BUSY', lambda: h.dispatch('role-b'))


def test_preferences_changed_between_roles_do_not_start_fresh_agent(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    h.finish(h.dispatch())
    RoleCatalog(tmp_path).save('worker', dict(app='claude', model='chosen-new-model', reasoning_effort='high'), 'Changed prompt')
    refused('COMPANY_PREFERENCES_STALE', lambda: h.dispatch('role-b'))
    assert len(h.cli.calls) == 1


def test_unknown_context_is_metadata_and_known_small_capacity_is_configuration_error(tmp_path, monkeypatch):
    chosen = dict(app='claude', model='custom-provider-model')
    unknown = context_configuration(chosen)
    assert unknown['availability'] == 'unknown'
    assert unknown['model_context_tokens'] is None
    assert unknown['configured_auto_compact_tokens'] == 400000
    assert context_configuration(dict(chosen, model_context_tokens=1000000))['availability'] == 'supported'
    refused('ROLE_CONTEXT_CAPACITY', lambda: context_configuration(dict(chosen, model_context_tokens=200000)))
    refused('ROLE_CONTEXT_CONFIG', lambda: context_configuration(dict(chosen, model_context_tokens=True)))
    assert context_configuration({'app': 'codex', 'model': 'explicit'})['context_env'] == {}
    h = Harness(tmp_path, monkeypatch, 'claude')
    h.settings['roles']['worker']['model_context_tokens'] = 200000
    write_json(tmp_path / 'settings.json', h.settings)
    refused('ROLE_CONTEXT_CAPACITY', h.dispatch)
    assert not h.cli.calls


def test_unconfigured_model_is_refused_and_custom_tool_cannot_escape_scope(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    h.settings['roles']['worker']['model'] = None
    write_json(tmp_path / 'settings.json', h.settings)
    refused('ROLE_INCOMPLETE', h.dispatch)
    assert not h.cli.calls
    refused('COMPANY_TOOL', lambda: CompanyWorkers(tmp_path, validate_scope=h.validate,
        verify_result=h.verify, journal=h.events.append, tool_argv=['unscoped', 'submit']))


def test_agent_session_cannot_be_bound_to_another_company(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    original = h.cli
    def wrong_session(argv, **kwargs):
        raw = original(argv, **kwargs)
        metadata = argv[argv.index('--metadata') + 1]
        outcome = argv[argv.index('--outcome') + 1]
        meta, receipt = read_json(metadata), read_json(outcome)
        meta['threadId'] = receipt['threadId'] = h.cli.calls[0]['session']
        write_json(metadata, meta)
        write_json(outcome, receipt)
        return raw
    monkeypatch.setattr(integrations, 'run', wrong_session)
    second = h.dispatch('role-c')
    assert second['state'] == 'held' and second['error']['code'] == 'COMPANY_SESSION_REUSE'
    assert first['scope']['company_key'] != second['scope']['company_key']


@pytest.mark.parametrize('relative', ['../escape.json', '/tmp/escape.json', '.private/../escape.json', '.private//escape.json'])
def test_named_identity_rejects_unsafe_private_paths(tmp_path, relative):
    agents = Agents(configured(), root=tmp_path)
    refused('AGENT_IDENTITY', lambda: agents.named_message('test', role='worker', identity={'state_path': relative, 'name': 'chosen'}))


@pytest.mark.parametrize('component', ['.private', '.private/agents', '.private/agents/company.json', '.private/agents/company.json.lock'])
def test_named_identity_and_lock_reject_symlinks(tmp_path, component):
    outside = tmp_path / 'outside'
    outside.mkdir()
    path = tmp_path / component
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(outside, target_is_directory=True)
    refused('AGENT_IDENTITY', lambda: Agents(configured(), root=tmp_path).named_message(
        'test', role='worker', identity={'state_path': '.private/agents/company.json', 'name': 'chosen'}))


@pytest.mark.parametrize('app,override', [('codex', {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '400000'}),
    ('claude', {'CLAUDE_CODE_MAX_OUTPUT_TOKENS': '400000'}), ('claude', {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '500000'})])
def test_named_context_whitelist_rejects_unapproved_overrides(tmp_path, app, override):
    refused('ROLE_CONTEXT_CONFIG', lambda: Agents(configured(app), root=tmp_path).named_message(
        'test', role='worker', identity={'state_path': '.private/agents/company.json', 'name': 'chosen'}, context_env=override))


def test_named_receipt_has_full_choices_and_context_change_holds_existing_agent(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch, 'claude')
    identity = {'state_path': '.private/agents/company.json', 'name': 'chosen'}
    agents = Agents(h.settings, root=tmp_path)
    first = agents.named_message('first', role='worker', identity=identity,
        context_env={'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '400000'})
    assert first['ok'] and first['app'] == 'claude' and first['name'] == 'chosen'
    assert first['model'] == 'explicit-fixture-model' and first['effort'] == first['reasoning_effort'] == 'high'
    assert first['acceptance']['kind'] == 'accepted' and first['session']
    refused('AGENT_IDENTITY_STALE', lambda: agents.named_message('second', role='worker', identity=identity))
    assert len(h.cli.calls) == 1


def test_corrupt_outcome_preserves_known_session_and_journals_failure(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    original = h.cli
    def malformed(argv, **kwargs):
        raw = original(argv, **kwargs)
        Path(argv[argv.index('--outcome') + 1]).write_text('not JSON')
        return raw
    monkeypatch.setattr(integrations, 'run', malformed)
    first = h.dispatch()
    assert first['state'] == 'uncertain'
    assert read_json(h.workers._file('companies', 'owned:company/A'))['session'] == h.cli.calls[0]['session']
    assert any(e['event'] == 'transport' and e['transport']['event'] == 'unknown' for e in h.events)
    assert len(h.cli.calls) == 1 and h.dispatch() == first


@pytest.mark.parametrize('damage', ['missing', 'wrong-session', 'corrupt-metadata'])
def test_bad_cli_evidence_never_claims_acceptance_and_keeps_known_identity(tmp_path, monkeypatch, damage):
    h = Harness(tmp_path, monkeypatch)
    original = h.cli
    def damage_receipt(argv, **kwargs):
        raw = original(argv, **kwargs)
        outcome = Path(argv[argv.index('--outcome') + 1])
        metadata = Path(argv[argv.index('--metadata') + 1])
        if damage == 'missing':
            outcome.unlink()
        elif damage == 'wrong-session':
            evidence = read_json(outcome)
            evidence['threadId'] = 'another-company-session'
            write_json(outcome, evidence)
        else:
            metadata.write_text('broken JSON')
        return raw  # Even valid JSON stdout is not acceptance evidence.
    monkeypatch.setattr(integrations, 'run', damage_receipt)
    first = h.dispatch()
    assert first['state'] == 'uncertain'
    assert read_json(h.workers._file('companies', 'owned:company/A'))['session'] == h.cli.calls[0]['session']
    assert not any(event['event'] == 'accepted' for event in h.events)
    assert len(h.cli.calls) == 1 and h.dispatch() == first


def test_named_lock_file_symlink_is_refused(tmp_path):
    gate = tmp_path / '.private/agents/company.json.lock'
    gate.mkdir(parents=True)
    outside = tmp_path / 'outside'
    outside.write_text('preserve')
    (gate / '.workflow.lock').symlink_to(outside)
    refused('AGENT_IDENTITY', lambda: Agents(configured(), root=tmp_path).named_message(
        'test', role='worker', identity={'state_path': '.private/agents/company.json', 'name': 'chosen'}))
    assert outside.read_text() == 'preserve'


@pytest.mark.parametrize('section,content', [('companies', {}), ('dispatches', {'version': 1}), ('requests', {})])
def test_corrupt_persistent_journal_is_a_typed_hold_not_a_fresh_start(tmp_path, monkeypatch, section, content):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    key = {'companies': 'owned:company/A', 'dispatches': first['scope']['dispatch_id'],
           'requests': [first['scope']['current_request_id'], 'role-a', 'fill']}[section]
    write_json(h.workers._file(section, key), content)
    refused('COMPANY_JOURNAL', (lambda: h.dispatch('role-b')) if section == 'companies' else h.dispatch)
    assert len(h.cli.calls) == 1


def test_interrupt_after_start_saves_identity_before_propagating(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    original = h.cli
    def interrupt(argv, **kwargs):
        original(argv, **kwargs)
        raise KeyboardInterrupt()
    monkeypatch.setattr(integrations, 'run', interrupt)
    events = []
    with pytest.raises(KeyboardInterrupt):
        Agents(h.settings, root=tmp_path).named_message('fixture', role='worker',
            identity={'state_path': '.private/agents/interrupted.json', 'name': 'interrupted'}, journal=events.append)
    assert read_json(tmp_path / '.private/agents/interrupted.json')['session'] == h.cli.calls[0]['session']
    assert [event['event'] for event in events] == ['session-known', 'acceptance', 'error']


def test_custom_message_template_cannot_bypass_stock_acceptance_contract(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    h.settings['message_command'] = ['fictional-command', '{model}', '{reasoning_effort}']
    write_json(tmp_path / 'settings.json', h.settings)
    first = h.dispatch()
    assert first['state'] == 'uncertain' and first['error']['code'] == 'AGENT_CONFIG'
    assert not h.cli.calls


def test_cross_company_saved_session_is_refused_before_any_message(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    h.finish(first)
    second = h.dispatch('role-c')
    h.finish(second)
    owner_a = read_json(h.workers._file('companies', 'owned:company/A'))
    agent_path = h.workers._agent_path(read_json(h.workers._file('companies', 'owned:company/B')))
    agent_b = read_json(agent_path)
    agent_b['session'] = owner_a['session']
    write_json(agent_path, agent_b)
    refused('COMPANY_SESSION_CHANGED', lambda: h.dispatch('role-c', request='new user request'))
    assert len(h.cli.calls) == 2


def test_missing_saved_session_never_starts_replacement_agent(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    h.finish(h.dispatch())
    h.workers._agent_path(read_json(h.workers._file('companies', 'owned:company/A'))).unlink()
    refused('COMPANY_SESSION_CHANGED', lambda: h.dispatch('role-b'))
    assert len(h.cli.calls) == 1


def test_merged_user_role_and_chosen_name_are_persisted_without_model_fallback(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    RoleCatalog(tmp_path).save('worker', {'merged_into': 'company-runner'}, 'Worker delegates to chosen role.')
    RoleCatalog(tmp_path).save('company-runner', dict(app='codex', model='explicit-fixture-model',
        reasoning_effort='high', session_name='chosen-agent'), 'User custom company role prompt.')
    first = h.dispatch()
    choices = first['scope']['selection']['choices']
    assert choices['requested_role'] == 'worker' and choices['name'] == 'company-runner'
    assert choices['merged_roles'] == ['worker'] and choices['session_name'] == 'chosen-agent'
    owner = read_json(h.workers._file('companies', 'owned:company/A'))
    assert owner['name'].startswith('chosen-agent-')
    assert h.cli.calls[0]['prompt'].startswith('User custom company role prompt.')


def test_interrupted_dispatch_does_not_start_again(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    path = h.workers._file('dispatches', first['scope']['dispatch_id'])
    interrupted = read_json(path)
    interrupted['state'] = 'dispatching'
    write_json(path, interrupted)
    h.workers = h.instance()
    assert h.dispatch()['state'] == 'dispatching' and len(h.cli.calls) == 1
    refused('COMPANY_BUSY', lambda: h.dispatch('role-b'))


def test_codex_launch_removes_inherited_claude_context_overrides_without_mutating_parent(tmp_path, monkeypatch):
    names = ('CLAUDE_CODE_AUTO_COMPACT_WINDOW', 'CLAUDE_CODE_MAX_CONTEXT_TOKENS',
             'CLAUDE_CODE_DISABLE_1M_CONTEXT', 'DISABLE_COMPACT', 'DISABLE_AUTO_COMPACT',
             'CLAUDE_AUTOCOMPACT_PCT_OVERRIDE', 'CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT')
    for name in names:
        monkeypatch.setenv(name, '123456')
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    assert first['state'] == 'queued'
    argv = h.cli.calls[0]['argv']
    for name in names:
        assert argv[argv.index(name) - 1] == '-u'
        assert not any(arg.startswith(name + '=') for arg in argv)
    import os
    assert all(os.environ[name] == '123456' for name in names)


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_actual_completion_before_ack_reconciles_session_for_next_role(tmp_path, monkeypatch, app):
    h = Harness(tmp_path, monkeypatch, app)
    original = h.cli
    finished = False

    def fast_actual_worker(argv, **kwargs):
        nonlocal finished
        raw = original(argv, **kwargs)
        if not finished:
            finished = True
            record = read_json(next((tmp_path / '.private/company-workers/dispatches').glob('*.json')))
            assert h.workers.scope(record['scope']['dispatch_id']) == record['scope']
            h.finish(record, notes=['Actual guarded work completed before ACK readback.'])
        return raw

    monkeypatch.setattr(integrations, 'run', fast_actual_worker)
    first = h.dispatch()
    assert first['state'] == 'completed' and first['verified'] is True
    assert len(h.cli.calls) == 1
    owner = read_json(h.workers._file('companies', 'owned:company/A'))
    assert owner['session'] == h.cli.calls[0]['session'] and owner['active'] is None
    binding = read_json(h.workers._file('sessions', [app, owner['session']]))
    assert binding['company_key'] == first['scope']['company_key']
    second = h.dispatch('role-b')
    assert second['state'] == 'queued' and len(h.cli.calls) == 2
    assert h.cli.calls[1]['session'] == h.cli.calls[0]['session']
    assert '--start' not in h.cli.calls[1]['argv']
    assert h.dispatch()['state'] == 'completed' and len(h.cli.calls) == 2


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_late_ack_preserves_newer_active_dispatch_while_binding_same_session(tmp_path, monkeypatch, app):
    from threading import Event

    h = Harness(tmp_path, monkeypatch, app)
    original = h.cli
    admitted, second_results, threads, observed = Event(), [], [], []
    first_id = None

    def journal(event):
        h.events.append(event)
        if event['event'] == 'dispatch' and event['scope']['application_id'] == 'role-b':
            admitted.set()
        if event['event'] == 'transport' and event['scope']['dispatch_id'] == first_id:
            observed.append(read_json(h.workers._file('companies', 'owned:company/A'))['active'])

    h.workers.journal = journal

    def next_role():
        try:
            second_results.append(h.dispatch('role-b'))
        except BaseException as error:
            second_results.append(error)

    def fast_actual_worker(argv, **kwargs):
        nonlocal first_id
        raw = original(argv, **kwargs)
        if first_id is None:
            record = read_json(next((tmp_path / '.private/company-workers/dispatches').glob('*.json')))
            first_id = record['scope']['dispatch_id']
            h.finish(record)
            # Admit the next role before Agents reads the first metadata/outcome.
            # It waits on the same named transport lock, not on completion/ACK.
            thread = Thread(target=next_role)
            threads.append(thread)
            thread.start()
            assert admitted.wait(5), 'The next role was not admitted after actual completion.'
        return raw

    monkeypatch.setattr(integrations, 'run', fast_actual_worker)
    first = h.dispatch()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()
    assert first['state'] == 'completed' and first['verified']
    assert len(second_results) == 1 and isinstance(second_results[0], dict)
    second = second_results[0]
    assert second['state'] == 'queued'
    second_id = second['scope']['dispatch_id']
    assert observed and all(active == second_id for active in observed)
    owner = read_json(h.workers._file('companies', 'owned:company/A'))
    assert owner['active'] == second_id
    assert owner['session'] == h.cli.calls[0]['session'] == h.cli.calls[1]['session']
    assert len(h.cli.calls) == 2 and '--start' not in h.cli.calls[1]['argv']


@pytest.mark.parametrize('app', ['claude', 'codex'])
@pytest.mark.parametrize('phase', ['active', 'idle'])
@pytest.mark.parametrize('limits', [{'count': 5}, {'per_site': 2}, {'count': 2, 'per_site': None}])
def test_configured_parallelism_change_keeps_scope_policy_and_same_company_agent(tmp_path, monkeypatch, app, phase, limits):
    h = Harness(tmp_path, monkeypatch, app)
    first = h.dispatch()
    before = deepcopy(first['scope']['selection'])
    if phase == 'idle':
        h.finish(first)
    RoleCatalog(tmp_path).configure('worker', limits, confirmed=True)
    if phase == 'active':
        assert h.workers.scope(first['scope']['dispatch_id']) == first['scope']
        h.finish(first)
    assert h.workers.receipt(first['scope']['dispatch_id'])['scope']['selection'] == before
    assert before['choices']['editable_settings']['count'] == 3
    assert before['choices']['editable_settings']['per_site'] == 1
    h.workers = h.instance()
    second = h.dispatch('role-b')
    assert second['state'] == 'queued'
    captured = second['scope']['selection']['choices']['editable_settings']
    assert all(captured[key] == value for key, value in limits.items())
    assert len(h.cli.calls) == 2 and h.cli.calls[1]['session'] == h.cli.calls[0]['session']
    assert '--start' not in h.cli.calls[1]['argv']


@pytest.mark.parametrize('source', ['settings-role', 'legacy-role', 'legacy-workers', 'legacy-same-site'])
def test_settings_parallelism_changes_allow_active_completion_and_same_session(tmp_path, monkeypatch, source):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    settings = read_json(tmp_path / 'settings.json')
    if source == 'settings-role':
        settings['roles']['worker'].update(count=6, per_site=2)
    elif source == 'legacy-role':
        settings['worker'] = {'count': 6}
    else:
        settings['workers' if source == 'legacy-workers' else 'same_site_workers'] = 6
    write_json(tmp_path / 'settings.json', settings)
    assert h.workers.scope(first['scope']['dispatch_id']) == first['scope']
    h.finish(first)
    second = h.dispatch('role-b')
    assert second['state'] == 'queued' and len(h.cli.calls) == 2
    assert h.cli.calls[1]['session'] == h.cli.calls[0]['session']
    assert '--start' not in h.cli.calls[1]['argv']


@pytest.mark.parametrize('change', ['model', 'app', 'reasoning_effort', 'session_name', 'prompt', 'context', 'other-preference', 'other-role-count'])
def test_parallelism_exception_does_not_hide_execution_or_other_preference_changes(tmp_path, monkeypatch, change):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    options = {'count': 5, 'per_site': 2}
    if change in ('model', 'app', 'reasoning_effort', 'session_name'):
        options[change] = {'model': 'different-model', 'app': 'claude', 'reasoning_effort': 'low',
                           'session_name': 'different-name'}[change]
    elif change == 'context':
        options['model_context_tokens'] = 1000000
    prompt = 'A changed execution prompt.' if change == 'prompt' else None
    RoleCatalog(tmp_path).configure('worker', options, confirmed=True, prompt=prompt)
    if change in ('other-preference', 'other-role-count'):
        settings = read_json(tmp_path / 'settings.json')
        if change == 'other-preference':
            settings['unrelated_preference'] = {'count': 42, 'per_site': 7}
        else:
            settings['roles']['reviewer'] = {'count': 2}
        write_json(tmp_path / 'settings.json', settings)
    refused('COMPANY_PREFERENCES_STALE', lambda: h.workers.scope(first['scope']['dispatch_id']))
    refused('COMPANY_PREFERENCES_STALE', lambda: h.finish(first))
    assert len(h.cli.calls) == 1 and not h.verifications


def test_merged_worker_role_parallelism_changes_keep_same_session(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    RoleCatalog(tmp_path).save('worker', {'merged_into': 'company-runner'}, 'Use the selected company role.')
    RoleCatalog(tmp_path).save('company-runner', dict(app='codex', model='explicit-fixture-model',
        reasoning_effort='high', count=3, per_site=1), 'Persistent company role prompt.')
    first = h.dispatch()
    RoleCatalog(tmp_path).configure('company-runner', {'count': 7, 'per_site': 2}, confirmed=True)
    assert h.workers.scope(first['scope']['dispatch_id']) == first['scope']
    h.finish(first)
    second = h.dispatch('role-b')
    assert second['state'] == 'queued'
    assert second['scope']['selection']['choices']['editable_settings']['count'] == 7
    assert first['scope']['selection']['choices']['editable_settings']['count'] == 3
    assert h.cli.calls[1]['session'] == h.cli.calls[0]['session'] and '--start' not in h.cli.calls[1]['argv']


@pytest.mark.parametrize('app', ['claude', 'codex'])
def test_named_transport_fingerprint_reuses_session_after_parallelism_only_edit(tmp_path, monkeypatch, app):
    h = Harness(tmp_path, monkeypatch, app)
    agents = Agents(h.settings, root=tmp_path)
    identity = {'state_path': '.private/agents/scheduling.json', 'name': 'persistent-agent'}
    context_env = {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '400000'} if app == 'claude' else {}
    first = agents.named_message('first', role='worker', identity=identity, context_env=context_env)
    RoleCatalog(tmp_path).configure('worker', {'count': 5, 'per_site': 2}, confirmed=True)
    second = agents.named_message('second', role='worker', identity=identity, context_env=context_env)
    assert first['session'] == second['session'] and second['ok']
    assert len(h.cli.calls) == 2 and '--start' not in h.cli.calls[1]['argv']


def test_scheduling_change_does_not_allow_rewriting_captured_result_scope(tmp_path, monkeypatch):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    RoleCatalog(tmp_path).configure('worker', {'count': 5, 'per_site': 2}, confirmed=True)
    altered = deepcopy(first['scope'])
    altered['selection']['choices']['editable_settings'].update(count=5, per_site=2)
    refused('COMPANY_SCOPE', lambda: h.workers.record_result(altered, {'completed': True}))
    assert h.workers.scope(first['scope']['dispatch_id']) == first['scope']
    assert h.finish(first)['state'] == 'completed'
    assert len(h.cli.calls) == 1


@pytest.mark.parametrize('app', ['claude', 'codex'])
@pytest.mark.parametrize('paused_role', ['worker', 'merged-worker', 'company-runner'])
def test_count_zero_pauses_new_work_while_owned_scope_and_actual_result_finish(tmp_path, monkeypatch, app, paused_role):
    from worker_queue import WorkerQueue

    h = Harness(tmp_path, monkeypatch, app)
    if paused_role != 'worker':
        RoleCatalog(tmp_path).save('worker', {'merged_into': 'company-runner'}, 'Use the chosen company role.')
        RoleCatalog(tmp_path).save('company-runner', dict(app=app, model='explicit-fixture-model',
            reasoning_effort='high', count=3, per_site=1), 'Persistent company role prompt.')
    first = h.dispatch()
    target = 'worker' if paused_role == 'merged-worker' else paused_role
    RoleCatalog(tmp_path).configure(target, {'count': 0}, confirmed=True)
    assert h.workers.scope(first['scope']['dispatch_id']) == first['scope']
    final = h.finish(first)
    assert final['state'] == 'completed' and final['verified']
    assert len(h.verifications) == 1 and len(h.cli.calls) == 1
    assert h.workers.receipt(first['scope']['dispatch_id'])['scope'] == first['scope']
    refused('ROLE_DISABLED', lambda: h.dispatch('role-b'))
    refused('ROLE_DISABLED', lambda: Agents(h.settings, root=tmp_path).named_message('new work', role='worker',
        identity={'state_path': '.private/agents/paused.json', 'name': 'paused-agent'}))
    actions = []
    queue = WorkerQueue(tmp_path, action_callback=lambda *args, **kwargs: actions.append(args))
    refused('ROLE_DISABLED', lambda: queue.run([h.owned['role-b']], action='fill', current_request_id='new-request'))
    assert not actions and len(h.cli.calls) == 1
    RoleCatalog(tmp_path).configure(target, {'count': 3}, confirmed=True)
    second = h.dispatch('role-b')
    assert second['state'] == 'queued' and len(h.cli.calls) == 2
    assert h.cli.calls[1]['session'] == h.cli.calls[0]['session'] and '--start' not in h.cli.calls[1]['argv']


@pytest.mark.parametrize('disabled_role', ['worker', 'merged-worker', 'company-runner'])
def test_count_zero_does_not_ignore_explicit_role_disable_for_owned_work(tmp_path, monkeypatch, disabled_role):
    h = Harness(tmp_path, monkeypatch)
    if disabled_role != 'worker':
        RoleCatalog(tmp_path).save('worker', {'merged_into': 'company-runner'}, 'Use the chosen company role.')
        RoleCatalog(tmp_path).save('company-runner', dict(app='codex', model='explicit-fixture-model',
            reasoning_effort='high', count=3), 'Persistent company role prompt.')
    first = h.dispatch()
    target = 'worker' if disabled_role == 'merged-worker' else disabled_role
    RoleCatalog(tmp_path).configure(target, {'count': 0, 'enabled': False}, confirmed=True)
    refused('ROLE_DISABLED', lambda: h.workers.scope(first['scope']['dispatch_id']))
    refused('ROLE_DISABLED', lambda: h.finish(first))
    assert not h.verifications and len(h.cli.calls) == 1
    assert h.workers.receipt(first['scope']['dispatch_id'])['state'] == 'held'


@pytest.mark.parametrize('model,code', [(None, 'ROLE_INCOMPLETE'), ('changed-model', 'COMPANY_PREFERENCES_STALE')])
def test_count_zero_keeps_complete_explicit_model_and_stale_preference_guards(tmp_path, monkeypatch, model, code):
    h = Harness(tmp_path, monkeypatch)
    first = h.dispatch()
    RoleCatalog(tmp_path).configure('worker', {'count': 0, 'model': model}, confirmed=True)
    refused(code, lambda: h.workers.scope(first['scope']['dispatch_id']))
    refused(code, lambda: h.finish(first))
    assert not h.verifications and len(h.cli.calls) == 1
