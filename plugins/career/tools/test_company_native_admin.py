"""Native person requests share the actual company transition boundary; no browser IO."""
import environment
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from assessment_native import NativeAssessments
from company_admin import CompanyAdmin
from followups import Followups
from runtime import Refused
from test_assessment_native import EngineEvidence
from test_company_admin import idle, change
from test_company_work import company
from test_work_requests import search
from test_followups import message
from workflow import digest
from workspace import company as selected_company, company_identity


def native_plan(workflow, key, message, *, other=False):
    followups = Followups(workflow.root)
    observation = followups.record_message('fixture-mail', message)
    assistance = followups.record_assessment(observation, request='Help with this assessment', by='phone',
        context={'question':'Explain binary search'})
    rec = workflow.record('job-one')
    configured = selected_company(workflow.root, rec)
    identity = company_identity(rec, configured)
    assert identity == key
    binding = dict(version=1, company_key='other-company' if other else key,
        company_name='Other Company' if other else rec['company'],
        company_revision='other-revision' if other else digest(dict(company=identity, name=rec['company'],
            identity_revision=configured.get('identity_revision'))),
        account='browser-login', adapter_site='assessment-provider', proof_site='assessment-proof',
        url='https://assessment.example.invalid/task', context_digest=digest(assistance['assessment']))
    if not other:binding['owned_application_id'] = rec['id']
    owner = NativeAssessments(workflow.root)
    record = owner.bind(assistance['id'], binding, by='phone')
    return followups, owner, record, owner.preview_fill(record['id'])


def issue(followups, plan, nonce):
    return followups.request(plan['id'], by='phone', displayed_digest=plan['digest'], request_nonce=nonce)


@pytest.mark.parametrize('operation',['preview','apply'])
@pytest.mark.parametrize('stale',[False,True],ids=['current-source','historical-source'])
def test_pending_native_membership_blocks_transition_even_after_source_refresh(company,search,message,operation,stale):
    workflow,broker,transport,key = idle(company,search)
    change(workflow)
    admin = CompanyAdmin(workflow.root,broker=broker)
    transition = admin.transition_preview(key,choice='reuse')
    followups,_,_,plan = native_plan(workflow,key,message)
    request = issue(followups,plan,'native-before-transition')
    if stale:
        followups.record_message('fixture-mail',{**message,'historyId':'new-provider-history'})
    path = broker.workers._file('companies',key)
    before = path.read_bytes()
    with pytest.raises(Refused) as error:
        if operation=='preview':admin.transition_preview(key,choice='reuse')
        else:admin.transition_apply(transition,by='web')
    assert error.value.code=='COMPANY_TRANSITION_ACTIVE'
    assert path.read_bytes()==before and len(transport.calls)==1
    assert followups.status(request['id'])['state']=='pending'


@pytest.mark.parametrize('state',['claimed','dispatching','uncertain'])
def test_actual_native_final_lifecycle_without_admission_remains_unsettled(company,search,message,state):
    workflow,broker,transport,key = idle(company,search)
    change(workflow)
    followups,owner,record,plan = native_plan(workflow,key,message)
    request = issue(followups,plan,'native-fill')
    browser = EngineEvidence(workflow.root,record)
    owner = NativeAssessments(workflow.root,browser=browser)
    snapshot = owner.record_fill(record['id'],request['id'])
    owner.finalize(request['id'],record['id'],state='completed',receipt=dict(assessment_id=record['id'],
        snapshot_digest=snapshot['digest'],browser=snapshot['browser']))
    final = issue(followups,owner.preview_submit(record['id']),'native-final')
    owner.claim(final['id'],record['id'],browser_lease=snapshot['browser'])
    if state!='claimed':owner.begin_action(final['id'],record['id'],browser_lease=snapshot['browser'])
    if state=='uncertain':owner.finalize(final['id'],record['id'],state='uncertain',receipt={'state':'uncertain'})
    assert followups.status(final['id'])['state']==state
    with pytest.raises(Refused) as error:CompanyAdmin(workflow.root,broker=broker).transition_preview(key,choice='reuse')
    assert error.value.code=='COMPANY_TRANSITION_ACTIVE' and len(transport.calls)==1


def test_native_issuance_uses_company_gate_before_journal_and_other_company_can_progress(company,search,message,monkeypatch):
    workflow,broker,transport,key = idle(company,search)
    change(workflow)
    followups,_,_,plan = native_plan(workflow,key,message)
    _,_,_,other = native_plan(workflow,key,message,other=True)
    admin = CompanyAdmin(workflow.root,broker=broker)
    transition = admin.transition_preview(key,choice='reuse')
    entered,release = Event(),Event()
    confirmation = admin._confirmation
    def paused(*args):
        entered.set()
        assert release.wait(5)
        return confirmation(*args)
    monkeypatch.setattr(admin,'_confirmation',paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        applying = pool.submit(admin.transition_apply,transition,by='phone')
        assert entered.wait(5)
        try:
            with pytest.raises(Refused) as error:issue(followups,plan,'same-company-during-transition')
            assert error.value.code=='BUSY'
            assert issue(followups,other,'other-company-during-transition')['state']=='pending'
        finally:release.set()
        assert applying.result(timeout=5)['choice']=='reuse'
    assert len(transport.calls)==1


def test_cancelled_native_request_allows_transition_and_old_nonce_retry_stays_exact(company,search,message):
    workflow,broker,transport,key = idle(company,search)
    change(workflow)
    followups,_,_,plan = native_plan(workflow,key,message)
    request = issue(followups,plan,'native-person-action')
    cancelled = followups.cancel(request['id'],by='phone')
    followups.record_message('fixture-mail',{**message,'historyId':'later-mail-metadata'})
    assert issue(followups,plan,'native-person-action')==cancelled
    admin = CompanyAdmin(workflow.root,broker=broker)
    transition = admin.transition_preview(key,choice='reuse')
    assert admin.transition_apply(transition,by='web')['choice']=='reuse'
    assert len(transport.calls)==1
