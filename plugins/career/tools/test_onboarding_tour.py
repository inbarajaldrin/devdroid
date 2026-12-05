"""The actual saved interview can start its first requested application."""
import environment
import pytest

import onboarding
import onboarding_apply
import tap_actions
import work_requests
from runtime import read_json, write_json
from test_onboarding import values
from test_workflow import system
from workflow import Workflow
from testing.company_cli import company_cli


@pytest.mark.parametrize('disabled', [False, True])
def test_explicit_tour_choices_then_today_request_reach_real_fill(system, disabled, monkeypatch):
    settings = read_json(system.root / 'settings.json')
    settings.pop('application_assistance')
    if disabled:
        settings['application_assistance'] = 'Disabled'
    write_json(system.root / 'settings.json', settings)
    view = onboarding.plan(system.root)
    while view['next_step'] != 'tour_result':
        step = view['next_step']
        answer = values(step)
        if step == 'intake_resume':
            answer['resume'] = str(system.root / 'resume.txt')
            answer.update(update_resume=False,convert_latex=False)
        elif step == 'cv_curation':
            answer=dict(strategy='as-is',instructions='')
        elif step == 'tour_job':
            answer['job'] = system.record('job-one')['url']
        view = onboarding.answer(system.root, step, answer, expected_revision=view['revision'])
    proposal = onboarding_apply.proposal(system.root, expected_revision=view['revision'])
    onboarding_apply.configure(system.root, expected_revision=view['revision'], by='web', expected_digest=proposal['digest'])
    assert read_json(system.root / 'settings.json').get('application_assistance') == ('Disabled' if disabled else None)
    workflow = Workflow(system.root, browser=system.browser, agents=system.agents, text=system.text)
    receipt = tap_actions.today(workflow, ['job-one'], by='web', dispatcher=lambda *a, **kw: {'ok': True, 'state': 'queued'})
    assert not workflow.browser.opened  # A request alone does not act before coordinator execution.
    factory=lambda app:Workflow(system.root, posting_id=app['id'], browser=system.browser, agents=system.agents, text=system.text)
    result = work_requests.execute(system.root, receipt['request_id'], workflow_factory=factory,
        agent_runner=company_cli(system.root,monkeypatch,workflow_factory=factory))
    if disabled:
        assert result['state'] == 'held' and not system.browser.opened
    else:
        assert result['state'] == 'completed', result
        assert result['applications'][0]['state'] == 'filled'
        assert workflow.fill('job-one')['complete'] and workflow.review('job-one')['boxes']
        assert system.record('job-one')['status'] == 'ready'
    assert not system.browser.clicks and not (workflow.adir('job-one') / 'submit-intent.json').exists()


def test_tour_cannot_treat_existing_pdf_as_completed_per_application_curation(system, monkeypatch):
    view=onboarding.plan(system.root)
    while view['next_step']!='tour_result':
        step=view['next_step'];answer=values(step)
        if step=='intake_resume':answer['resume']=str(system.root/'resume.txt')
        elif step=='tour_job':answer['job']=system.record('job-one')['url']
        view=onboarding.answer(system.root,step,answer,expected_revision=view['revision'])
    proposal=onboarding_apply.proposal(system.root,expected_revision=view['revision'])
    onboarding_apply.configure(system.root,expected_revision=view['revision'],by='web',expected_digest=proposal['digest'])
    workflow=Workflow(system.root,browser=system.browser,agents=system.agents,text=system.text)
    receipt=tap_actions.today(workflow,['job-one'],by='web',dispatcher=lambda *args,**kwargs:{'ok':True,'state':'queued'})
    factory=lambda app:Workflow(system.root,posting_id=app['id'],browser=system.browser,agents=system.agents,text=system.text)
    result=work_requests.execute(system.root,receipt['request_id'],workflow_factory=factory,
        agent_runner=company_cli(system.root,monkeypatch,workflow_factory=factory))
    assert result['state']=='held' and result['applications'][0]['error']['code']=='MATERIAL_POLICY_UNPROVEN'
    assert not system.browser.opened and not system.browser.clicks
