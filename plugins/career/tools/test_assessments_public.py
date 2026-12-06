"""Assessment binding and personal-request protocol; no native browser execution."""
import environment
from copy import deepcopy
import json
import os
from pathlib import Path
import pty
import subprocess
import sys

import pytest

import career
from assessment_native import NativeAssessments
from runtime import Refused, read_json, write_json
from test_followups import app, source, message
from test_followups_public import http_api, cli as followup_cli
from test_assessment_native import EngineEvidence
from workflow import digest


@pytest.fixture
def assessment(app,source):
    assistance=app.record_assessment(source,request='Help me answer this assessment',by='phone',
        context={'version':'source-task-one','question':'Explain binary search'})
    binding={'version':1,'company_key':'chosen-company','company_name':'Chosen Company',
        'company_revision':'chosen-revision','account':'chosen-browser',
        'adapter_site':'assessment-provider','proof_site':'assessment-proof',
        'url':'https://assessment.example.invalid/task','context_digest':digest(assistance['assessment'])}
    return assistance,binding


def check(api,method,path,body=None):
    status,result=api(method,path,body)
    assert status==200,result
    return result


def bytes_under(root):
    return {str(path.relative_to(root)):path.read_bytes() for path in root.rglob('*') if path.is_file()}


@pytest.mark.parametrize('mount,origin',[('/api','phone'),('/web/api','web')])
def test_authenticated_bind_preview_person_request_stays_in_the_same_followups_journal(app,assessment,http_api,mount,origin):
    assistance,binding=assessment;aid=assistance['id'];base=mount+'/assessments/'+aid
    record=check(http_api,'POST',base+'/bind',{'binding':binding})
    assert record['id']==aid and record['by']==origin
    plan=check(http_api,'POST',base+'/preview-fill',{})
    assert plan['display']['binding']==record and plan['action']=='fill-assessment'
    assert not app._path('requests').exists()
    request=check(http_api,'POST',mount+'/followups/request',{'plan_id':plan['id'],
        'displayed_digest':plan['digest'],'request_nonce':'native-initial-person'})
    assert request['by']==origin and app.status(request['id'])==request
    assert request['target']['assessment_id']==aid and request['authority']=={'kind':'current-user-request'}
    before=bytes_under(app.root)
    assert check(http_api,'GET',base)==record
    assert check(http_api,'GET',mount+'/followups/assessments/'+aid)==assistance
    assert bytes_under(app.root)==before
    assert not (app.root/'data/postings').exists() and not (app.root/'.private/current-requests').exists()
    # This component entrance cannot fall through to Google's executor.
    status,error=http_api('POST',mount+'/followups/requests/'+request['id']+'/execute',{})
    assert status==409 and error['code']=='ASSESSMENT_NATIVE_EXECUTOR_REQUIRED'
    assert app.status(request['id'])==request


@pytest.mark.parametrize('mount,wrong',[('/api','web'),('/web/api','phone'),('/api','agent'),('/web/api','terminal-person')])
def test_origin_contradiction_refuses_before_binding_or_native_source_writes(app,assessment,source,http_api,mount,wrong):
    assistance,binding=assessment;before=bytes_under(app.root)
    status,error=http_api('POST',mount+'/assessments/'+assistance['id']+'/bind',{'binding':binding,'by':wrong})
    assert status==409 and error['code']=='CURRENT_REQUEST_REQUIRED'
    status,error=http_api('POST',mount+'/followups/record-assessment',{'observation':source,
        'request':'Help me with this task','context':{'question':'Search'},'by':wrong})
    assert status==409 and error['code']=='CURRENT_REQUEST_REQUIRED'
    assert bytes_under(app.root)==before


@pytest.mark.parametrize('path',['/api/assessments/'+'a'*32+'/bind','/web/api/assessments/'+'a'*32+'/preview-fill',
    '/api/followups/record-assessment'])
def test_authentication_precedes_assessment_parsing_or_owner_construction(app,http_api,monkeypatch,path):
    import assessment_native
    monkeypatch.setattr(assessment_native,'NativeAssessments',lambda *a,**k:pytest.fail('No owner before authentication'))
    before=bytes_under(app.root)
    assert http_api('POST',path,{'binding':True},authenticated=False)[0]==401
    assert bytes_under(app.root)==before


def test_native_source_public_record_needs_no_profile_model_or_browser(app,source,http_api):
    (app.root/'profile.yml').unlink()
    source_record=check(http_api,'POST','/web/api/followups/record-assessment',{'observation':source,
        'request':'Help me take this task','context':{'version':'declared-one','question':'Reason about search'}})
    assert source_record['kind']=='native-assessment-assistance' and source_record['by']=='web'
    assert 'facts_digest' not in source_record
    assert check(http_api,'GET','/api/followups/assessments/'+source_record['id'])==source_record
    assert not app._path('native-assessments').exists() and not app._path('requests').exists()


def test_current_saved_fill_and_submit_preview_are_local_and_do_not_claim_or_dispatch(app,assessment,http_api):
    assistance,binding=assessment;owner=NativeAssessments(app.root);aid=assistance['id']
    record=owner.bind(aid,binding,by='phone');browser=EngineEvidence(app.root,record)
    owner=NativeAssessments(app.root,browser=browser)
    plan=owner.preview_fill(aid)
    request=app.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='fill')
    fill=owner.record_fill(aid,request['id'])
    before=bytes_under(app.root)
    assert check(http_api,'GET','/web/api/assessments/'+aid+'/fill')==fill
    assert check(http_api,'GET','/web/api/assessments/'+aid+'/snapshot')==fill
    assert bytes_under(app.root)==before
    final=check(http_api,'POST','/api/assessments/'+aid+'/preview-submit',{})
    assert final['evidence']==fill and final['display']['answers']==fill['rows']
    assert final['display']['steps']==fill['steps'] and final['display']['files']==fill['files']
    assert not app.status(request['id']).get('execution_started_at') and not app.status(request['id']).get('intent')
    assert app.status(request['id'])==request


@pytest.mark.parametrize('operation,payload',[('bind',{'binding':{},'complete':True}),
    ('preview-fill',{'rows':[]}),('preview-submit',{'complete':True})])
def test_outer_payload_does_not_accept_caller_evidence_or_complete_flags(app,assessment,http_api,operation,payload):
    assistance,binding=assessment;before=bytes_under(app.root)
    status,error=http_api('POST','/api/assessments/'+assistance['id']+'/'+operation,payload)
    assert status==400 and bytes_under(app.root)==before


def cli(app,operation,aid,*,extra=(),personal=False):
    argv=[sys.executable,career.__file__,'--home',str(app.root),'assessments',operation,aid,*extra]
    if personal:
        master,slave=pty.openpty()
        try:
            process=subprocess.Popen(argv,stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            os.write(master,b'yes\n');out,err=process.communicate(timeout=20)
        finally:os.close(master);os.close(slave)
        result=subprocess.CompletedProcess(argv,process.returncode,out,err)
    else:result=subprocess.run(argv,input='',text=True,capture_output=True,timeout=20)
    if result.returncode==0:return json.loads(result.stdout[result.stdout.index('{'):])
    return result


def test_actual_cli_bind_preview_and_single_personal_request_use_the_canonical_plan(app,assessment,tmp_path):
    assistance,binding=assessment;aid=assistance['id'];path=tmp_path/'binding.json';write_json(path,binding)
    record=cli(app,'bind',aid,extra=['--input-file',str(path)])
    assert record['by']=='terminal-person'
    plan=cli(app,'preview-fill',aid)
    assert plan['display']['binding']==record and cli(app,'read',aid)==record
    refused=cli(app,'request-fill',aid,extra=['--request-nonce','native-cli'])
    assert refused.returncode==1 and not app._path('requests').exists()
    issued=cli(app,'request-fill',aid,extra=['--request-nonce','native-cli'],personal=True)
    request=issued['request']
    assert request==app.status(request['id']) and request['by']=='terminal-person'
    assert request['plan_digest']==plan['digest'] and issued['work_request_id']=='assessment-fill:'+request['id']
    assert cli(app,'request-fill',aid,extra=['--request-nonce','native-cli'],personal=True)==issued
    assert not (app.root/'data/postings').exists() and not (app.root/'.private/current-requests').exists()


def test_actual_cli_source_record_is_local_data_and_does_not_issue_native_authority(app,source,tmp_path):
    (app.root/'profile.yml').unlink()
    value=followup_cli(app,tmp_path,'record-assessment',data={'observation':source,
        'request':'Help me with this task','context':{'version':'one','question':'Reason about a search'}})
    assert value['kind']=='native-assessment-assistance' and value['by']=='terminal-person'
    assert app.assessment_request(value['id'])==value
    assert not app._path('requests').exists() and not app._path('native-assessments').exists()
