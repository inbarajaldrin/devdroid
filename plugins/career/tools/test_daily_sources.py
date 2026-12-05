"""Chosen saved searches flow through OpenCLI, intake and the shared Today batch."""
import environment
import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

import daily_run
import integrations
import intake
from runtime import CODE, Refused, read_json, write_json
from site_adapters import OPENCLI_VERSION
from test_daily_run import AT, enable
from test_site_companies import public_runtime
from test_workflow import system


@pytest.fixture
def chosen_source(system, tmp_path, monkeypatch):
    home = tmp_path / 'adapter-home'
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(CODE.parent / 'sign-in/scripts/sign-in.mjs'))
    adapter = home / '.opencli/clis/fixture-source'
    write_json(adapter / 'career.json', dict(version=1, opencli=OPENCLI_VERSION, site='fixture-source',
        platform=dict(version=1, login='jobs-source', searches='queries.json', notes=['NOTES.md'],
            commands={'search': dict(name='search', site='fixture-source', browser=False, transport='public', help='Find observed fixture jobs.')},
            capabilities={'search': {'status': 'implemented'}})))
    write_json(adapter / 'queries.json', ['robot learning', 'controls'])
    (adapter / 'NOTES.md').write_text('Use saved keyword searches for internships.')
    enable(system, gather=True, intake=True, filter=True, curate=True, target=10)
    settings = read_json(system.root / 'settings.json')
    settings.update(sources=[{'name': 'Chosen source', 'adapter': 'fixture-source'}],
        source_cadence={'platforms': 'every 3 days'}, target_roles=['robotics intern'],
        roles={'run-agent': {'app': 'codex', 'model': 'chosen-model', 'reasoning_effort': 'high'}},
        agent_commands={'codex': {'argv': ['fixture-run-agent', '{model}', '{reasoning_effort}']}})
    write_json(system.root / 'settings.json', settings)
    intake.configure(system, 'search', enabled=True, quota=None)
    return adapter


def role_result(argv, **kwargs):
    context = json.loads(kwargs['input'].rsplit('\n', 1)[-1])
    assert context['target_roles'] == ['robotics intern']
    assert context['source_cadence'] == {'platforms': 'every 3 days'}
    assert context['profile']
    if context['sources'][0]['enabled']:
        assert context['sources'][0]['knowledge']['notes'][0]['text']
    if context['stage'] == 'gather':
        return json.dumps({'links': []})
    if context['stage'] == 'filter':
        return json.dumps({'ids': [item['id'] for item in context['candidates']]})
    return json.dumps({'items': [dict(id=item['id'], summary=item['title'], company_info=item['company']) for item in context['candidates']]})


def test_saved_queries_use_real_public_opencli_and_curate_observed_metadata(chosen_source, system, monkeypatch, public_runtime):
    write_json(chosen_source / 'package.json', {'type': 'module'})
    (chosen_source / 'search.js').write_text("""import {cli} from '@jackwener/opencli/registry';
cli({site:'fixture-source',name:'search',browser:false,access:'read',description:'Fixture search',
args:[{name:'query',positional:true,required:true}],
func:async(args)=>[{title:args.query,company:'Observed Co',url:'https://jobs.example.invalid/'+encodeURIComponent(args.query),status:'applied',ruling:{submit_digest:'untrusted'}}]});
""")
    calls = []
    def run(argv, **kwargs):
        if argv[0] == 'fixture-run-agent':
            return role_result(argv, **kwargs)
        calls.append(argv)
        result = subprocess.run(argv, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        return result.stdout
    monkeypatch.setattr(integrations, 'run', run)
    monkeypatch.setattr(intake, 'check_link', lambda url: dict(status=200, url=url))
    result = daily_run.run_daily(system.root, workflow=system, instant=AT)
    assert len(calls) == 2 and all('site-adapter-public.mjs' in call[1] for call in calls)
    assert result['steps'][0]['result']['sources'][0]['state'] == 'completed'
    records = [system.record(path.stem) for path in (system.root / 'data/postings').glob('forwarded-*.json')]
    assert {row['title'] for row in records} == {'robot learning', 'controls'}
    assert all(row['company'] == 'Observed Co' and row['status'] == 'new' and not row.get('ruling') for row in records)
    import tap_actions
    assert {item['id'] for item in tap_actions.preview(system)['items']} >= {row['id'] for row in records}
    assert not system.browser.opened and not system.browser.clicks and not (system.root / '.private/current-requests').exists()
    daily_run.run_daily(system.root, workflow=system, instant=AT + timedelta(days=1))
    assert len(calls) == 2
    daily_run.run_daily(system.root, workflow=system, instant=AT + timedelta(days=3))
    assert len(calls) == 4 and len(read_json(system.root / 'data/intake.json')) == 2


@pytest.mark.parametrize('source_disabled,channel_disabled', [(True, False), (False, True)])
def test_unselected_or_disabled_intake_never_executes_adapter(chosen_source, system, monkeypatch, source_disabled, channel_disabled):
    settings = read_json(system.root / 'settings.json')
    settings['sources'][0]['enabled'] = not source_disabled
    if channel_disabled:
        settings['intake_channels']['search']['enabled'] = False
    write_json(system.root / 'settings.json', settings)
    monkeypatch.setattr(integrations, 'run', lambda argv, **kw: role_result(argv, **kw) if argv[0] == 'fixture-run-agent' else pytest.fail('unselected search ran'))
    result = daily_run.run_daily(system.root, workflow=system, instant=AT)
    assert result['steps'][0]['result']['sources'][0]['state'] == ('disabled' if source_disabled else 'intake_disabled')
    assert not (system.root / '.private/search-sources.json').exists()


def test_partial_failed_source_is_durable_and_retry_obeys_shared_cadence(chosen_source, system, monkeypatch):
    attempts = []
    def run(argv, **kwargs):
        if argv[0] == 'fixture-run-agent':
            return role_result(argv, **kwargs)
        attempts.append(argv)
        if len(attempts) == 2:
            raise Refused('FIXTURE_SOURCE_DOWN', 'Fixture source unavailable')
        return json.dumps({'ok': True, 'data': [{'title': 'Observed job', 'url': 'https://jobs.example.invalid/one'}]})
    monkeypatch.setattr(integrations, 'run', run)
    with pytest.raises(Refused, match='unavailable'):
        daily_run.run_daily(system.root, workflow=system, instant=AT)
    state = read_json(system.root / '.private/search-sources.json')
    assert next(iter(state.values()))['error']['code'] == 'FIXTURE_SOURCE_DOWN'
    assert len(daily_run.forwarded_queue(system.root)) == 1
    # The pending intake can proceed independently while the failed source waits.
    monkeypatch.setattr(intake, 'check_link', lambda url: dict(status=200, url=url))
    result = daily_run.run_daily(system.root, workflow=system, instant=AT + timedelta(minutes=1))
    assert result['steps'][0]['result']['sources'][0]['state'] == 'not_due' and len(attempts) == 2
    daily_run.run_daily(system.root, workflow=system, instant=AT + timedelta(hours=1))
    assert len(attempts) == 4


def test_unknown_source_and_ambiguous_cadence_refuse_without_invented_search(chosen_source, system, monkeypatch):
    settings = read_json(system.root / 'settings.json')
    settings['source_cadence']['platforms'] = 'when convenient'
    write_json(system.root / 'settings.json', settings)
    monkeypatch.setattr(integrations, 'run', lambda *a, **kw: pytest.fail('invalid source started'))
    with pytest.raises(Refused) as error:
        daily_run.run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'SOURCES_CADENCE'
    settings['sources'] = ['Missing site']
    write_json(system.root / 'settings.json', settings)
    with pytest.raises(Refused) as error:
        daily_run.run_daily(system.root, workflow=system, instant=AT)
    assert error.value.code == 'ADAPTER_MISSING'


@pytest.mark.parametrize('name', ['forwarded', 'Forwarded links'])
def test_forwarded_only_source_does_not_require_an_installed_adapter(system, monkeypatch, name):
    enable(system, filter=True, curate=True, target=1)
    settings = read_json(system.root / 'settings.json')
    settings.update(sources=[name], roles={'run-agent': {'app': 'codex', 'model': 'chosen-model', 'reasoning_effort': 'high'}},
                    agent_commands={'codex': {'argv': ['fixture-run-agent', '{model}', '{reasoning_effort}']}})
    write_json(system.root / 'settings.json', settings)
    def run(argv, **kwargs):
        assert argv == ['fixture-run-agent', 'chosen-model', 'high']
        context = json.loads(kwargs['input'].rsplit('\n', 1)[-1])
        assert context['sources'] == [{'name': name, 'kind': 'intake', 'channel': 'forwarded', 'enabled': True}]
        if context['stage'] == 'filter':
            return json.dumps({'ids': ['job-one']})
        return json.dumps({'items': [dict(id='job-one', summary='Known role', company_info='Known company')]})
    monkeypatch.setattr(integrations, 'run', run)
    result = daily_run.run_daily(system.root, workflow=system, instant=AT)
    assert result['completed_at'] == AT.isoformat()
    assert system.dispatch('batch')['open'] == 1


def test_source_manifest_disabled_choice_is_inherited_without_a_duplicate_setting(chosen_source, system, monkeypatch):
    manifest = read_json(chosen_source / 'career.json')
    manifest['platform']['enabled'] = False
    write_json(chosen_source / 'career.json', manifest)
    monkeypatch.setattr(integrations, 'run', lambda argv, **kwargs: role_result(argv, **kwargs) if argv[0] == 'fixture-run-agent' else pytest.fail('disabled source ran'))
    result = daily_run.run_daily(system.root, workflow=system, instant=AT)
    assert result['steps'][0]['result']['sources'][0]['state'] == 'disabled'
    assert not (system.root / '.private/search-sources.json').exists()
