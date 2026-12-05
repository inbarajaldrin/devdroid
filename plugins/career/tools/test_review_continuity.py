"""Review continuity: synthetic dependencies and workspace data."""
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
from test_workflow import Agents, Browser, Text, MATERIAL, ready, seed, system
from workflow import Workflow
from integrations import run as dependency_run
from testing.workflow_fakes import paths, profile_answer

def test_approving_typed_correction_keeps_it_and_requires_readback(system):
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    updated = 'This is the reply the person actually approved.'
    review = system.dispatch('box', 'job-one', name='Why this role?', decision='approve', value=updated, by='phone')
    box = next(box for box in review['boxes'] if box['name'] == 'Why this role?')
    assert box['value'] == updated and box['needs_apply']
    assert system.gate('job-one')
    system.dispatch('apply-edits', 'job-one')
    system.dispatch('approve-submit', 'job-one', fill_digest=system.review('job-one')["fill_digest"])
    from current_requests import CurrentRequests
    requests=CurrentRequests(system.root)
    current=requests.issue(system,[requests.snapshot(system,'job-one')],by='web')
    system.dispatch('submit', 'job-one',current_request_id=current['id'])
    assert next(field['value'] for field in system.browser.fields if field['name'] == 'Why this role?') == updated


def test_refill_reuses_drafts_and_the_one_agent_review(system):
    ready(system)
    system.dispatch('release', 'job-one')
    system.dispatch('fill', 'job-one')
    roles = [role for role, context in system.agents.tasks]
    assert roles.count('reviewer') == 1 and roles.count('drafter') == 1


def test_each_missing_fact_is_a_plain_question_after_review(system):
    missing = ['Missing fact A', 'Missing fact B', 'Missing fact C']
    for name in missing:
        system.browser.fields.append({'name': name, 'type': 'text', 'required': True, 'value': ''})
    original = system.agents.task
    def task(role, context):
        if role == 'drafter' and context['field']['name'] in missing:
            system.agents.tasks.append((role, copy.deepcopy(context)))
            return {'value': None, 'evidence': []}
        return original(role, context)
    system.agents.task = task
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused): system.dispatch('fill', 'job-one')
    assert [role for role, context in system.agents.tasks].count('reviewer') == 1
    inbox = questions.list_q(paths(system), 'open')
    assert len(inbox) == 3
    for q in inbox: questions.answer(paths(system),q['id'],'Confirmed fact',by='phone')
    system.dispatch('fill', 'job-one')
    assert len(questions.list_q(paths(system))) == 3
    assert [role for role, context in system.agents.tasks].count('reviewer') == 1
    assert len([c for role,c in system.agents.tasks if role == 'drafter' and c['field']['name'] == 'Why this role?']) == 1


def test_changed_form_boxes_need_the_person_but_no_new_reviewer(system):
    ready(system)
    system.dispatch('release', 'job-one')
    label = 'New short standard answer'
    profile_answer(system, label, 'Yes')
    system.browser.fields.append({'name': label, 'type': 'text', 'required': True, 'value': ''})
    review = system.dispatch('fill', 'job-one')
    assert [role for role,c in system.agents.tasks].count('reviewer') == 1
    assert next(b for b in review['boxes'] if b['name'] == label)['state'] == 'pending'


@pytest.mark.parametrize('flags',['invalid',['invalid'],[None],None])
def test_malformed_reviewer_flags_refuse_as_typed_output(system,flags):
    system.agents.flags={'Why this role?':flags}
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code=='REVIEW_OUTPUT' and not system.browser.clicks


def test_reviewer_cannot_mark_its_own_block_as_internal_workflow_metadata(system):
    system.agents.flags={'Why this role?':[{'severity':'block','text':'Unsupported claim','source':'workflow'}]}
    system.dispatch('pick','job-one',decision='approved');review=system.dispatch('fill','job-one')
    box=next(b for b in review['boxes'] if b['name']=='Why this role?')
    assert any(f['severity']=='block' for f in box['flags']) and system.gate('job-one')
