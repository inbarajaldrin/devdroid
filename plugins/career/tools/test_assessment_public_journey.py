"""One public CLI/HTTP journey through the default broker and actual local browser."""
import environment
import json
import traceback
from pathlib import Path

import pytest

import career
import company_work
import integrations
from integrations import OpenCLIBrowser
from runtime import Refused
from assessment_work import AssessmentWork
from test_assessment_journey import journey, ANSWER
from test_assessment_work import source_definition
from test_assessment_native import EngineEvidence
from test_followups import app, source, message
from test_followups_public import http_api
from test_form_reader import reader
from test_site_companies import public_runtime
from worker_queue import company_reservations


@pytest.mark.parametrize('definition_state',['valid','missing','context'])
def test_task_context_uses_source_definition_and_never_neutral_step_fallback(source_definition,monkeypatch,definition_state):
    native,record,declared=source_definition
    browser=EngineEvidence(native.root,record)
    browser.page.update(step={'id':'reasoning'},assessment_definition=declared)
    owner=AssessmentWork(native.root,record['id'],browser=browser)
    monkeypatch.setattr(owner.owner,'knowledge',lambda:{'reader':{'sha256':'a'*64}})
    if definition_state=='missing':browser.page.pop('assessment_definition')
    if definition_state=='context':browser.page['assessment_definition']['context_digest']='b'*64
    before=browser.state.copy()
    if definition_state!='valid':
        with pytest.raises(Refused) as error:owner.task_context()
        assert error.value.code==('ASSESSMENT_COVERAGE_REQUIRED' if definition_state=='missing' else 'ASSESSMENT_SOURCE_CHANGED')
    else:
        task=owner.task_context()
        assert set(task)=={'step_id','definition','reasoning_fields'}
        assert task['step_id']=='reasoning' and task['reasoning_fields']==['Explain binary search']
        assert task['definition']['step_ids']==['reasoning']
    assert browser.state==before


def test_missing_terminal_lease_cannot_open_or_navigate_replacement(source_definition,monkeypatch):
    native,record,_=source_definition
    browser=OpenCLIBrowser({},root=native.root,runner=lambda argv:pytest.fail('Missing lease reached native IO.'))
    owner=AssessmentWork(native.root,record['id'],browser=browser)
    monkeypatch.setattr(browser,'open_assessment',lambda *args:pytest.fail('Terminal verification opened a replacement.'))
    with pytest.raises(Refused) as error:owner.bind_existing()
    assert error.value.code=='ASSESSMENT_BROWSER_CHANGED' and browser.state is None


def checked(api,method,path,body=None):
    status,result=api(method,path,body)
    assert status==200,result
    return result


@pytest.mark.parametrize('auth_after_task',[False,True],ids=['complete','late-credential'])
def test_cli_fill_and_http_final_use_default_company_queue_and_observed_task_contract(journey,http_api,monkeypatch,capsys,auth_after_task):
    h=journey
    original_init=OpenCLIBrowser.__init__
    def process_boundary(self,settings,*,root=None,runner=None):
        assert Path(root).resolve()==h.root
        original_init(self,settings,root=root,runner=runner or h.reader.runner)
    monkeypatch.setattr(OpenCLIBrowser,'__init__',process_boundary)
    if auth_after_task:
        task_context=AssessmentWork.task_context
        def late_credential(self):
            task=task_context(self)
            h.reader.command('eval',"(() => {const e=document.createElement('input');e.type='password';e.value='NEVER_EXPOSE_TASK_SECRET';document.querySelector('form').append(e);return true;})()")
            return task
        monkeypatch.setattr(AssessmentWork,'task_context',late_credential)
    results=[];observations=[];failures=[]
    def ask_boundary(argv,**kwargs):
        # This is the actual stock /ask process seam. The broker/domain/queue are not replaced.
        assert str(h.root/'fixture-ask.py') in argv and not kwargs
        output=h.cli(argv)
        prompt=h.cli.calls[-1]['prompt']
        scope=json.loads(next(line for line in prompt.splitlines() if line.startswith('Scope data ')).split(': ',1)[1])
        assert 'assessment_task.step_id' in prompt
        if scope['action']=='fill':
            if auth_after_task:
                with pytest.raises(Refused) as error:
                    company_work.run(h.root,scope['dispatch_id'],operation='observe')
                assert error.value.code in ('SENSITIVE_FIELD','HUMAN_SIGN_IN')
                assert 'NEVER_EXPOSE_TASK_SECRET' not in str(error.value) and h.counters()==[0,0]
                actual=company_work.run(h.root,scope['dispatch_id'])
                assert actual['state']=='held',actual
                company_work.run(h.root,scope['dispatch_id'],operation='finish',result={'attempt_nonce':actual['nonce']})
                return output
            view=company_work.run(h.root,scope['dispatch_id'],operation='observe')
            observations.append(view)
            task=view['assessment_task']
            assert task['step_id']!=view['observation']['step']['id']
            assert task['reasoning_fields']==['Explain binary search']
            assert h.counters()==[0,0]
            name=next(field['name'] for field in view['observation']['fields'] if field['name'] in task['reasoning_fields'])
            payload={'version':1,'step_id':task['step_id'],'values':{name:ANSWER}}
        else:payload=None
        actual=company_work.run(h.root,scope['dispatch_id'],payload=payload)
        results.append(actual)
        assert actual['state']==('filled' if scope['action']=='fill' else 'submitted'),actual
        company_work.run(h.root,scope['dispatch_id'],operation='finish',result={'attempt_nonce':actual['nonce']})
        return output
    def recorded_ask(*args,**kwargs):
        try:return ask_boundary(*args,**kwargs)
        except BaseException:
            failures.append(traceback.format_exc())
            raise
    monkeypatch.setattr(integrations,'run',recorded_ask)
    original=h.followups.read_assessment_source(h.aid)
    native_source=checked(http_api,'POST','/web/api/followups/record-assessment',{
        'observation':original['source'],'request':'Help me take this exact assessment','context':original['assessment']})
    aid=native_source['id']
    binding=checked(http_api,'POST','/web/api/assessments/'+aid+'/bind',{'binding':h.record['binding']})
    assert binding['by']=='web'
    plan=checked(http_api,'POST','/web/api/assessments/'+aid+'/preview-fill',{})
    fill=checked(http_api,'POST','/web/api/followups/request',{'plan_id':plan['id'],
        'displayed_digest':plan['digest'],'request_nonce':'public-fill'})
    assert career.main(['--home',str(h.root),'followups','execute',fill['id']])==0
    filled=json.loads(capsys.readouterr().out)
    if auth_after_task:
        assert filled['state']=='held' and h.counters()==[0,0] and len(h.cli.calls)==1
        assert 'NEVER_EXPOSE_TASK_SECRET' not in json.dumps(filled) and not h.reader.posts
        assert all(record['state']=='closed' for record in company_reservations(h.root))
        assert h.followups.status(fill['id'])['state']=='held'
        assert not h.followups.status(fill['id']).get('execution_started_at')
        return
    assert filled['state']=='completed' and filled['applications'][0]['state']=='filled',json.dumps(filled)+'\n'+'\n'.join(failures)
    assert h.counters()==[1,0] and len(h.cli.calls)==1 and observations
    snapshot=checked(http_api,'GET','/api/assessments/'+aid+'/snapshot')
    assert snapshot['complete'] is True and snapshot['rows'][0]['value']==ANSWER
    final_plan=checked(http_api,'POST','/api/assessments/'+aid+'/preview-submit',{})
    final=checked(http_api,'POST','/api/followups/request',{'plan_id':final_plan['id'],
        'displayed_digest':final_plan['digest'],'request_nonce':'public-final'})
    assert final['by']=='phone' and final['target']['assessment_id']==aid
    submitted=checked(http_api,'POST','/api/followups/requests/'+final['id']+'/execute',{})
    assert submitted['state']=='completed' and submitted['applications'][0]['state']=='submitted',json.dumps(submitted)+'\n'+'\n'.join(failures)
    actual=checked(http_api,'GET','/web/api/followups/requests/'+final['id'])
    assert actual['state']=='completed' and actual['execution_started_at']
    assert actual['receipt']['career_submit'] is True and actual['receipt']['click_method']=='guarded-dom'
    assert h.counters()==[1,1] and len(h.cli.calls)==2 and not h.reader.posts
    assert h.cli.calls[0]['session']==h.cli.calls[1]['session'] and '--start' not in h.cli.calls[1]['argv']
    assert all(record['state']=='closed' for record in company_reservations(h.root))
    assert not (h.root/'data/postings').exists() and not (h.root/'.private/current-requests').exists()
    assert checked(http_api,'POST','/api/followups/requests/'+final['id']+'/execute',{})==submitted
    assert h.counters()==[1,1] and len(h.cli.calls)==2
