"""CV receipts feed the same personal profile/configuration/first-job entrances."""
import environment
from copy import deepcopy
import json
from pathlib import Path

import pytest

import cv_setup
import onboarding
import onboarding_apply
import tap_actions
import work_requests
from runtime import Refused, read_json, write_json
from roles import RoleCatalog
from test_cv_documents import tools, real_pdf, configured, synthetic_transport
from test_cv_setup import interview, snapshot, tool_options
from test_workflow import system, api, Agents, Text
from workflow import Workflow
from testing.company_cli import company_cli
from test_serve_web import srv, paths, _req


def proposals(system,tmp_path,tools):
    source=real_pdf(tmp_path,tools)
    view=interview(system,source,strategy='as-is')
    configured(system,tmp_path)
    technical=cv_setup.tools(system.root,**tool_options(tools))
    extraction=cv_setup.extract(system.root,tools_id=technical['id'])
    suggestion=cv_setup.suggest(system,extraction_id=extraction['id'])
    guidance=cv_setup.guidance(system.root,extraction_id=extraction['id'])
    selected=dict(suggestion_id=suggestion['id'],guidance_id=guidance['id'],accepted_paths=['work_history.0.summary'],
        seen={'suggestion':suggestion['seen'],'guidance':guidance['seen']})
    return view,extraction,suggestion,guidance,selected


def test_profile_and_strategy_commit_together_then_actual_company_worker_fills_first_job(system,tmp_path,tools,monkeypatch):
    view,extraction,suggestion,guidance,selected=proposals(system,tmp_path,tools)
    before=snapshot(system.root)
    view=onboarding.select_cv(system.root,selected,expected_revision=view['revision'],by='web')
    assert view['next_step']=='voice_claims' and len(view['ordered_steps'])==11
    assert (system.root/'profile.yml').read_bytes()==before['profile.yml']
    before=snapshot(system.root)
    plan=onboarding_apply.proposal(system.root,expected_revision=view['revision'],steps=['profile','cv_documents'],by='web')
    assert snapshot(system.root)==before
    assert plan['settings']['resume']==extraction['result']['text']['path']
    assert plan['settings']['application_materials']['resume']['mode']=='ready'
    done=onboarding_apply.configure(system.root,expected_revision=view['revision'],steps=['profile','cv_documents'],by='web',expected_digest=plan['digest'])
    assert done['ok'] and not done['pending']
    assert 'robot simulation' in system.profile()['work_history'][0]['summary']
    assert system.profile()['contact']['email']=='person@example.org'
    # Consumed profile proposals become stale, but an idempotent transaction is
    # readable without regenerating, rendering or applying facts again.
    after=snapshot(system.root)
    assert onboarding_apply.configure(system.root,expected_revision=view['revision'],steps=['profile','cv_documents'],by='web')['applied_steps']==[]
    assert snapshot(system.root)==after
    system.browser.fields=system.browser.fields[:2]
    system.browser.fields.append(dict(name='Project summary',type='text',required=True,value=''))
    actual=Workflow(system.root,posting_id='job-one',browser=system.browser,agents=Agents(),text=Text())
    write_json(actual.answer_path('labels.json',write=True),{'Project summary':dict(disposition='profile',
        profile_key='work_history.0.summary',origin='person',scope='person',meaning='project summary')})
    factory=lambda application:actual
    cli=company_cli(system.root,monkeypatch,workflow_factory=factory)
    request=tap_actions.today(actual,['job-one'],by='web',dispatcher=lambda *a,**k:{'ok':True,'state':'queued'})
    result=work_requests.execute(system.root,request['request_id'],workflow_factory=factory,agent_runner=cli)
    assert result['state']=='completed',result
    assert actual.fill('job-one')['complete'] and len(cli.calls)==1
    upload=next(row for row in actual.fill('job-one')['rows'] if row['type']=='file')
    assert Path(upload['value']).read_bytes()==Path(extraction['result']['pdf']['path']).read_bytes()
    summary=next(row for row in actual.fill('job-one')['rows'] if row['name']=='Project summary')
    assert summary['verified'] and summary['value']==system.profile()['work_history'][0]['summary']
    assert not actual.browser.clicks


def test_existing_profile_answer_accepts_quoted_selection_and_personal_edits(system,tmp_path,tools):
    view,_,_,_,selected=proposals(system,tmp_path,tools)
    view=onboarding.answer(system.root,'profile',{'facts':{'location':{'city':'Confirmed City'}}},
        expected_revision=view['revision'],cv_documents=selected,by='phone')
    facts=view['saved_answers']['profile']['facts']
    assert facts['location']['city']=='Confirmed City' and 'robot simulation' in facts['work_history'][0]['summary']
    assert not system.profile().get('work_history')


@pytest.mark.parametrize('change',['profile','source','selection','staged-role'])
def test_current_receipts_are_rechecked_before_any_configuration_write(system,tmp_path,tools,change):
    view,_,_,_,selected=proposals(system,tmp_path,tools)
    view=onboarding.select_cv(system.root,selected,expected_revision=view['revision'],by='web')
    if change=='profile':(system.root/'profile.yml').write_text('name: Concurrent confirmed edit\n')
    elif change=='source':Path(read_json(system.root/'settings.json')['resume_source']).write_bytes(b'%PDF changed bytes')
    elif change=='selection':
        state=read_json(system.root/'.private/onboarding.json');state['cv_documents']['settings']['resume_mode']='master'
        write_json(system.root/'.private/onboarding.json',state)
    else:
        state=read_json(system.root/'.private/onboarding.json')
        from test_onboarding import roles
        state['answers']['tour_job']={'job':'https://careers.example.org/job/1','roles':roles()}
        state['role_choices']=roles();write_json(system.root/'.private/onboarding.json',state)
    before=snapshot(system.root)
    with pytest.raises(Refused):
        onboarding_apply.configure(system.root,expected_revision=view['revision'],by='web')
    assert snapshot(system.root)==before


def test_http_auth_stored_receipt_read_and_selection_use_real_onboarding(system,tmp_path,tools,api):
    view,_,suggestion,_,selected=proposals(system,tmp_path,tools)
    assert api('GET','/cv-setup/'+suggestion['id'])[0]==200
    status,body=api('POST','/cv-setup/select',dict(selection=selected,revision=view['revision']))
    assert status==200 and body['next_step']=='voice_claims',(status,body)
    assert onboarding.plan(system.root)['cv_documents']['receipts']['suggestion']['id']==suggestion['id']
    assert not system.browser.opened and not system.browser.writes


def test_actual_cli_cv_operations_share_stored_receipts(system,tmp_path,tools,capsys):
    import career
    view,extraction,_,_,selected=proposals(system,tmp_path,tools)
    assert career.main(['--home',str(system.root),'cv-setup','verify',extraction['id']])==0
    assert json.loads(capsys.readouterr().out)['id']==extraction['id']
    packet=system.root/'selected-cv.json';write_json(packet,dict(selection=selected,revision=view['revision']))
    assert career.main(['--home',str(system.root),'cv-setup','select','--input-file',str(packet)])==0
    assert json.loads(capsys.readouterr().out)['next_step']=='voice_claims'


def test_actual_http_tools_extraction_model_guidance_then_profile_confirmation(system,tmp_path,tools,api):
    view=interview(system,real_pdf(tmp_path,tools),strategy='as-is')
    configured(system,tmp_path)
    status,technical=api('POST','/cv-setup/tools',tool_options(tools))
    assert status==200,(status,technical)
    status,extracted=api('POST','/cv-setup/extract',{'tools_id':technical['id']})
    assert status==200 and 'robot simulation' in extracted['result']['material']['texts']['source.txt']
    status,suggested=api('POST','/cv-setup/suggest',{'extraction_id':extracted['id']})
    assert status==200,(status,suggested)
    status,guided=api('POST','/cv-setup/guidance',{'extraction_id':extracted['id']})
    assert status==200 and guided['result']['ready'] is False
    selected=dict(suggestion_id=suggested['id'],guidance_id=guided['id'],accepted_paths=['work_history.0.summary'],
        seen={'suggestion':suggested['seen'],'guidance':guided['seen']})
    status,answer=api('POST','/onboarding/answer',dict(step_id='profile',values={'facts':{}},revision=view['revision'],cv_documents=selected))
    assert status==200 and answer['next_step']=='voice_claims',(status,answer)
    assert answer['cv_documents']['confirmed_by']=='web'
    assert not system.profile().get('work_history') and not system.browser.opened


def test_cv_endpoints_authenticate_before_processing_source_or_model_input(srv):
    for operation in ('tools','extract','suggest','guidance','select'):
        assert _req(srv,'POST','/web/api/cv-setup/'+operation,body={'source':'/never/read'})[0]==401
    assert _req(srv,'GET','/web/api/cv-setup/'+'0'*32)[0]==401


def test_omitting_guidance_does_not_discard_existing_document_policy(system,tmp_path,tools):
    view,_,suggested,_,_=proposals(system,tmp_path,tools)
    before=read_json(system.root/'settings.json')
    choice=dict(suggestion_id=suggested['id'],accepted_paths=[],seen={'suggestion':suggested['seen']})
    current=onboarding.select_cv(system.root,choice,expected_revision=view['revision'],by='web')
    plan=onboarding_apply.proposal(system.root,expected_revision=current['revision'],steps=['profile','cv_documents'])
    assert plan['settings'].get('application_materials')==before.get('application_materials')


@pytest.mark.parametrize('guidance_only',[False,True])
def test_profile_only_configuration_still_checks_its_original_cv_fact_dependency(system,tmp_path,tools,guidance_only):
    view,_,_,guidance,selected=proposals(system,tmp_path,tools)
    view=onboarding.select_cv(system.root,selected,expected_revision=view['revision'],by='web')
    if guidance_only:
        newer=dict(guidance_id=guidance['id'],accepted_paths=[],seen={'guidance':guidance['seen']})
        view=onboarding.select_cv(system.root,newer,expected_revision=view['revision'],by='web')
    Path(read_json(system.root/'settings.json')['resume_source']).write_bytes(b'%PDF Changed after fact selection')
    before=snapshot(system.root)
    with pytest.raises(Refused):
        onboarding_apply.configure(system.root,expected_revision=view['revision'],steps=['profile'],by='web')
    assert snapshot(system.root)==before


def test_current_profile_only_apply_is_idempotent_without_applying_document_choices(system,tmp_path,tools):
    view,_,_,_,selected=proposals(system,tmp_path,tools)
    view=onboarding.select_cv(system.root,selected,expected_revision=view['revision'],by='web')
    plan=onboarding_apply.proposal(system.root,expected_revision=view['revision'],steps=['profile'],by='web')
    assert plan['steps']==['profile'] and 'application_materials' not in plan['settings']
    assert onboarding_apply.configure(system.root,expected_revision=view['revision'],steps=['profile'],by='web',expected_digest=plan['digest'])['applied_steps']==['profile']
    before=snapshot(system.root)
    assert onboarding_apply.configure(system.root,expected_revision=view['revision'],steps=['profile'],by='web')['applied_steps']==[]
    assert snapshot(system.root)==before


def test_guided_recipe_installs_exact_definition_without_rewriting_other_roles(system,tmp_path,tools):
    # Configure an unrelated role before producing current guidance, so the
    # receipt binds the actual old configuration being reviewed.
    source=real_pdf(tmp_path,tools)
    view=interview(system,source,strategy='latex');configured(system,tmp_path)
    old_recipe=dict(tools[1],dependencies={'old-support.txt':'f'*64})
    settings=read_json(system.root/'settings.json')
    settings['application_materials']={'recipes':{'chosen-cv':old_recipe},
        'portfolio':{'mode':'generate','source':'portfolio.txt','recipe':'chosen-cv'}}
    write_json(system.root/'settings.json',settings)
    extraction=cv_setup.extract(system.root,tools_id=cv_setup.tools(system.root,**tool_options(tools))['id'])
    guidance=cv_setup.guidance(system.root,extraction_id=extraction['id'],recipe=tools[1])
    selection=dict(guidance_id=guidance['id'],accepted_paths=[],seen={'guidance':guidance['seen']})
    view=onboarding.select_cv(system.root,selection,expected_revision=view['revision'],by='web')
    plan=onboarding_apply.proposal(system.root,expected_revision=view['revision'],steps=['cv_documents'],by='web')
    proposed=plan['settings']['application_materials']
    new_name=proposed['resume']['recipe']
    assert new_name!='chosen-cv'
    assert proposed['recipes'][new_name]==guidance['result']['settings']['application_materials']['recipes']['chosen-cv']
    assert proposed['recipes'][new_name]['dependencies']=={}
    assert proposed['portfolio']==settings['application_materials']['portfolio']
    assert proposed['recipes']['chosen-cv']==old_recipe
    assert onboarding_apply.configure(system.root,expected_revision=view['revision'],steps=['cv_documents'],by='web',expected_digest=plan['digest'])['ok']
    assert read_json(system.root/'settings.json')['application_materials']==proposed
