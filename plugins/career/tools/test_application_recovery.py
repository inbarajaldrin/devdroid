"""Application recovery: synthetic dependencies and workspace data."""
if __package__:
    from . import environment
else:
    import environment
import copy
import json
from pathlib import Path
import pytest
import yaml
import questions
from runtime import Refused, read_json, write_json
from test_workflow import Agents, Browser, Text, MATERIAL, ready, seed, system, current_request
from workflow import Workflow
from integrations import run as dependency_run
from testing.workflow_fakes import StrictBrowser

def test_failed_open_can_release_without_binding_a_phantom_tab(system):
    system.browser = StrictBrowser(); system.browser.fail_open = True
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused): system.dispatch('fill', 'job-one')
    system.dispatch('release', 'job-one')
    assert not system.active_state('job-one')
    assert system.record('job-one')['status'] == 'approved'


def test_reboot_mid_fill_resumes_without_redrafting(system):
    system.browser = StrictBrowser(); system.browser.fail_fill = True
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused): system.dispatch('fill', 'job-one')
    drafts = [role for role,c in system.agents.tasks].count('drafter')
    system.browser.fail_fill = False
    system.dispatch('fill', 'job-one')
    assert [role for role,c in system.agents.tasks].count('drafter') == drafts
    assert [role for role,c in system.agents.tasks].count('reviewer') == 1
    assert len(system.browser.opened) == 2


def test_dead_review_tab_and_release_crash_are_recoverable(system):
    system.browser = StrictBrowser()
    ready(system)
    system.browser.alive = False
    system.dispatch('release', 'job-one')
    # Simulate a release that saved its record but died before/after clearing the slot.
    system.dispatch('fill', 'job-one')
    write_json(system.session_path('job-one'), {})
    system.dispatch('release', 'job-one')
    assert system.record('job-one')['status'] == 'approved'


def test_confirmed_record_with_stale_slot_needs_no_browser(system):
    system.browser = StrictBrowser(); ready(system)
    active = system.active_state('job-one')
    system.dispatch('submit', 'job-one',current_request_id=current_request(system))
    write_json(system.session_path('job-one'), active)
    system.browser.alive = False
    system.dispatch('release', 'job-one')
    assert system.record('job-one')['status'] == 'applied'
    assert not system.active_state('job-one')
    assert len(system.browser.clicks) == 1


@pytest.mark.parametrize('alias', [False, True])
def test_same_application_cannot_be_submitted_under_another_record(system, alias):
    ready(system); system.dispatch('submit', 'job-one',current_request_id=current_request(system))
    seed(system, 'job-two')
    record = system.record('job-two')
    if alias:
        record.update(url='https://careers.example.org/alias/2', variant_of=system.record('job-one')['url'])
    else:
        record['url'] = system.record('job-one')['url'] + '?utm_source=another-feed'
    system.save(record)
    with pytest.raises(Refused) as error:
        ready(system, 'job-two'); system.dispatch('submit', 'job-two',current_request_id=current_request(system,'job-two'))
    assert error.value.code == 'DUPLICATE_APPLICATION'
    assert len(system.browser.clicks) == 1
