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
    assert not (system.root/'.private/current-requests').exists()


def test_six_roles_are_available_through_both_public_entrances(system,api,capsys):
    status,result=api('GET','/roles')
    assert status==200
    assert {row['requested_role']for row in result['roles']}=={'coordinator','run-agent','worker','drafter','reviewer','curator'}
    assert career.main(['--home',str(system.root),'roles'])==0
    assert json.loads(capsys.readouterr().out)==result
    assert not (system.root/'.private/agent-runs').exists()
