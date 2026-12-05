"""The agent CLI and authenticated clients use the same interview and role APIs."""
import json
import career
from test_workflow import system,api
from runtime import read_json
from test_onboarding import values


def test_setup_read_and_answer_share_revision_across_http_and_cli(system,api,capsys):
    before=read_json(system.root/'settings.json')
    status,plan=api('GET','/onboarding')
    assert status==200 and plan['next_step']=='intake_resume'
    assert not (system.root/'.private/onboarding.json').exists()
    assert career.main(['--home',str(system.root),'onboarding','plan'])==0
    assert json.loads(capsys.readouterr().out)==plan
    status,answered=api('POST','/onboarding/answer',{'step_id':'intake_resume','values':values('intake_resume'),'revision':plan['revision']})
    assert status==200 and answered['next_step']=='intake_roles'
    assert api('POST','/onboarding/answer',{'step_id':'intake_resume','values':values('intake_resume'),'revision':0})[0]==409
    assert read_json(system.root/'settings.json')==before
    status,changed=api('POST','/onboarding/review-mode',{'mode':'one_tap','revision':answered['revision']})
    assert status==200 and changed['review_mode']=='one_tap'
    assert read_json(system.root/'settings.json')['review_mode']=='one_tap'
    assert changed['configuration']['applied_steps']==['review_mode']
    assert not (system.root/'.private/current-requests').exists()


def test_six_roles_are_available_through_both_public_entrances(system,api,capsys):
    status,result=api('GET','/roles')
    assert status==200
    assert {row['requested_role']for row in result['roles']}=={'coordinator','run-agent','worker','drafter','reviewer','curator'}
    assert career.main(['--home',str(system.root),'roles'])==0
    assert json.loads(capsys.readouterr().out)==result
    assert not (system.root/'.private/agent-runs').exists()


def test_explicit_http_configuration_applies_only_the_reviewed_proposal(system,api):
    plan=api('GET','/onboarding')[1]
    answer=values('intake_resume')|{'resume':str(system.root/'resume.txt'),'update_resume':False}
    status,answered=api('POST','/onboarding/answer',dict(revision=plan['revision'],step_id='intake_resume',values=answer))
    assert status==200
    original=read_json(system.root/'settings.json')
    status,proposed=api('GET','/onboarding/proposal?revision='+str(answered['revision']))
    assert status==200 and proposed['changes']
    assert read_json(system.root/'settings.json')==original
    status,result=api('POST','/onboarding/configure',dict(revision=answered['revision'],digest='changed'))
    assert status==409 and read_json(system.root/'settings.json')==original
    status,result=api('POST','/onboarding/configure',dict(revision=answered['revision'],digest=proposed['digest']))
    assert status==200 and result['ok'] and result['submission_authority'] is False
    selected=read_json(system.root/'settings.json')['resume']
    from pathlib import Path
    assert Path(selected).is_relative_to(system.root/'resume')
    assert Path(selected).read_bytes()==(system.root/'resume.txt').read_bytes()
    assert system.browser.clicks==[] and system.agents.tasks==[]


def test_daily_reminder_reopens_named_coordinator_without_submission_authority(system):
    from daily_run import remind
    from datetime import datetime,timezone
    result=remind(system,{'_instant':datetime(2026,12,4,7,tzinfo=timezone.utc).isoformat()})
    assert result['coordinator']['state']=='queued'
    assert not (system.root/'.private/current-requests').exists()
    assert not system.browser.writes and not system.browser.clicks
    before=len(system.agents.messages)
    assert remind(system,{'_instant':datetime(2026,12,4,7,tzinfo=timezone.utc).isoformat()})['state']=='already_recorded'
    assert len(system.agents.messages)==before


def test_requested_proposals_share_the_real_http_cli_entrance_without_nested_locks(system,api,monkeypatch,capsys):
    from test_workflow import ready,seed
    import workflow
    ready(system)
    seed(system,'job-two')
    writes=list(system.browser.writes);clicks=list(system.browser.clicks)
    status,result=api('POST','/postings/job-two/propose',{'template_id':'job-one'})
    assert status==200 and result['state']=='proposed',result
    assert result['live_verified'] is False and result['approved_content']['rows']
    assert result['approved_content']['url']==system.record('job-two')['url']
    assert system.browser.writes==writes and system.browser.clicks==clicks
    monkeypatch.setattr(workflow,'Agents',lambda settings,root=None:system.agents)
    assert career.main(['--home',str(system.root),'propose','job-two','--template-id','job-one'])==0
    assert json.loads(capsys.readouterr().out)['state']=='proposed'
    assert not (system.root/'.private/current-requests').exists()


def test_role_edits_require_confirmation_and_preserve_the_requested_source_prompt(system,api):
    from roles import RoleCatalog
    roles=RoleCatalog(system.root)
    roles.save('drafter',{'app':'codex','model':'prior','reasoning_effort':'high','count':1},'User drafter wording.')
    roles.save('worker',{'merged_into':'drafter'},'User worker source prompt.')
    source=next(row for row in api('GET','/roles')[1]['roles']if row['requested_role']=='worker')
    assert source['name']=='drafter' and source['source_prompt']=='User worker source prompt.'
    assert source['editable_settings']['merged_into']=='drafter'
    assert source['editable_settings']['model'] is None
    body={'settings':{'app':'claude','model':'chosen-model','reasoning_effort':'medium','count':3,'merged_into':None}}
    assert api('POST','/roles/worker',body)[0]==409
    status,updated=api('POST','/roles/worker',{**body,'confirmed':True})
    assert status==200 and updated['name']=='worker' and updated['model']=='chosen-model'
    assert updated['source_prompt']=='User worker source prompt.'
    assert RoleCatalog(system.root).get('worker')['reasoning_effort']=='medium'
    assert RoleCatalog(system.root).get('drafter')['model']=='prior'
    assert not (system.root/'.private/agent-runs').exists()
