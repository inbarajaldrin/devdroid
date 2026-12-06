"""Application capability extraction uses real requests and saved workflow evidence."""
import environment
from copy import deepcopy
from types import SimpleNamespace

import pytest

from current_requests import CurrentRequests
from native_final import ApplicationFinalCapability, resolve_final
from runtime import Refused, now, read_json, write_json
from test_workflow import make_system, ready
from workflow import Workflow


@pytest.fixture
def owned(tmp_path):
    workflow = make_system(tmp_path)
    ready(workflow)
    browser = SimpleNamespace(root=tmp_path, state={'posting_id': 'job-one', 'handle': 'owned',
        'tab': 'one', 'account': 'demo', 'site': 'example-company', 'context': 'fixture-context'})
    workflow.browser = browser
    requests = CurrentRequests(tmp_path)
    request = requests.issue(workflow, [requests.snapshot(workflow, 'job-one')], by='phone')
    context = workflow.submit_context('job-one', request['id'])
    return workflow, browser, requests, request['id'], context


def approved(workflow):
    saved = workflow.fill('job-one')['steps'][-1]
    return deepcopy((saved['rows'], saved.get('prefix'), saved['url'], saved))


def claim(owned):
    workflow, browser, requests, rid, context = owned
    requests.claim(workflow, rid, 'job-one', browser=context['browser'])
    rec = workflow.record('job-one')
    rec['submission'] = {'attempted_at': now(), 'current_request_id': rid}
    rec['status'] = 'submission_unconfirmed'
    write_json(workflow.adir('job-one') / 'submit-intent.json', rec['submission'])
    workflow.save(rec)


def test_only_contextless_dry_run_has_no_capability(tmp_path):
    browser = SimpleNamespace(root=tmp_path, state={})
    assert resolve_final(browser, None, dry_run=True) is None
    with pytest.raises(Refused) as error:
        resolve_final(browser, None, dry_run=False)
    assert error.value.code == 'CURRENT_REQUEST_REQUIRED'


@pytest.mark.parametrize('kind', ['assessment', 'future', None, False, {}, ''])
def test_unknown_explicit_kind_never_falls_through_to_application(owned, kind):
    _, browser, _, _, context = owned
    with pytest.raises(Refused) as error:
        resolve_final(browser, dict(context, kind=kind), dry_run=True)
    assert error.value.code == 'FINAL_KIND'


def test_legacy_context_is_unchanged_and_extra_application_metadata_is_not_stripped(owned):
    _, browser, _, _, context = owned
    before = deepcopy(context)
    capability = resolve_final(browser, context, dry_run=True)
    assert type(capability) is ApplicationFinalCapability
    capability.validate_context()
    assert context == before
    extra = resolve_final(browser, dict(context, kind='application'), dry_run=True)
    with pytest.raises(Refused) as error:
        extra.validate_context()
    assert error.value.code == 'STALE_REQUEST'


def test_dry_run_validates_without_claim_intent_or_consumption(owned):
    workflow, browser, requests, rid, context = owned
    capability = resolve_final(browser, context, dry_run=True)
    capability.validate_context()
    capability.validate_approved(approved(workflow))
    capability.pre_execute(workflow.fill('job-one')['steps'][-1]['url'])
    capability.before_dispatch(context['browser'])
    entry = requests.read(rid)['applications']['job-one']
    assert entry['state'] == 'pending' and not entry.get('execution_started_at')
    assert not (workflow.adir('job-one') / 'submit-intent.json').exists()


def test_actual_claimed_request_and_existing_intent_are_required(owned):
    workflow, browser, requests, rid, context = owned
    capability = resolve_final(browser, context, dry_run=False)
    with pytest.raises(Refused):
        capability.validate_context()
    requests.claim(workflow, rid, 'job-one', browser=context['browser'])
    with pytest.raises(Refused) as error:
        capability.validate_context()
    assert error.value.code == 'CURRENT_REQUEST_REQUIRED'
    assert not requests.read(rid)['applications']['job-one'].get('execution_started_at')


def test_claimed_native_boundary_rechecks_and_consumes_once_without_confirming(owned):
    workflow, browser, requests, rid, context = owned
    claim(owned)
    capability = resolve_final(browser, context, dry_run=False)
    capability.validate_context()
    capability.validate_approved(approved(workflow))
    capability.pre_execute(workflow.fill('job-one')['steps'][-1]['url'])
    with pytest.raises(Refused):
        capability.before_dispatch(dict(context['browser'], tab='another'))
    assert not requests.read(rid)['applications']['job-one'].get('execution_started_at')
    capability.before_dispatch(context['browser'])
    assert requests.read(rid)['applications']['job-one']['execution_started_at']
    assert requests.read(rid)['applications']['job-one']['state'] == 'claimed'
    assert workflow.record('job-one')['status'] == 'submission_unconfirmed'
    with pytest.raises(Refused):
        capability.before_dispatch(context['browser'])


@pytest.mark.parametrize('change', ['rows', 'terms', 'control'])
def test_approved_argument_must_be_exact_saved_step(owned, change):
    workflow, browser, _, _, context = owned
    capability = resolve_final(browser, context, dry_run=True)
    rows, prefix, url, contract = approved(workflow)
    if change == 'rows':
        rows[0]['value'] = 'changed'
    elif change == 'terms':
        contract['submission_terms'] = 'Changed terms'
    else:
        contract['submit_control']['name'] = 'Different final'
    with pytest.raises(Refused) as error:
        capability.validate_approved((rows, prefix, url, contract))
    assert error.value.code == 'STALE_REQUEST'


def test_schema_failure_stops_before_second_validation_gate_or_begin(owned, monkeypatch):
    workflow, browser, requests, rid, context = owned
    capability = resolve_final(browser, context, dry_run=True)
    events = []
    validate = CurrentRequests.validate
    def checked(self, *args, **kwargs):
        events.append('validate:' + kwargs['state'])
        return validate(self, *args, **kwargs)
    def schema(self, *args, **kwargs):
        events.append('schema')
        raise Refused('FIXTURE_SCHEMA_IO', 'Definition read-back refused')
    monkeypatch.setattr(CurrentRequests, 'validate', checked)
    monkeypatch.setattr(Workflow, 'application_schema', schema)
    with pytest.raises(Refused) as error:
        capability.pre_execute(workflow.fill('job-one')['steps'][-1]['url'])
    assert error.value.code == 'FIXTURE_SCHEMA_IO'
    assert events == ['validate:pending', 'schema']
    assert not requests.read(rid)['applications']['job-one'].get('execution_started_at')


def test_late_question_holds_before_begin_action(owned):
    workflow, browser, requests, rid, context = owned
    claim(owned)
    capability = resolve_final(browser, context, dry_run=False)
    capability.validate_context()
    write_json(workflow.root / 'data/questions/late.json', {'id': 'late', 'posting_id': 'job-one',
        'status': 'open', 'title': 'Late coordinator question', 'applies_to': {'note': True}})
    with pytest.raises(Refused) as error:
        capability.before_dispatch(context['browser'])
    assert error.value.code == 'GATE'
    assert not requests.read(rid)['applications']['job-one'].get('execution_started_at')


def test_pre_execute_delegates_schema_between_actual_request_validations(owned, monkeypatch):
    workflow, browser, _, _, context = owned
    capability = resolve_final(browser, context, dry_run=True)
    events = []
    validate, schema, gate = CurrentRequests.validate, Workflow.application_schema, Workflow.gate
    def checked(self, *args, **kwargs):
        events.append(('validate', kwargs['state']))
        return validate(self, *args, **kwargs)
    def definition(self, *args, **kwargs):
        events.append(('schema', kwargs))
        return schema(self, *args, **kwargs)
    def gated(self, *args, **kwargs):
        events.append(('gate', kwargs['attempt_request']))
        return gate(self, *args, **kwargs)
    monkeypatch.setattr(CurrentRequests, 'validate', checked)
    monkeypatch.setattr(Workflow, 'application_schema', definition)
    monkeypatch.setattr(Workflow, 'gate', gated)
    filled = workflow.fill('job-one')
    capability.pre_execute(filled['steps'][-1]['url'])
    assert events == [('validate', 'pending'), ('schema', {'saved': filled.get('schema'),
        'compare': True, 'definition_url': filled['url']}), ('validate', 'pending'), ('gate', None)]
