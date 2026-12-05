"""Only a current exact request, never a saved approval/grant, permits one attempt."""
import copy
import pytest

from current_requests import CurrentRequests
from runtime import Refused


class Application:
    def __init__(self):
        self.fills = {pid:{'complete':True,'rows':[{'name':'Consent','value':'Yes'}],'submission_terms':'Shown terms'} for pid in ('one','two')}
        self.reviews = {pid:{'boxes':[]} for pid in self.fills}
    def fill(self,pid):return self.fills[pid]
    def review(self,pid):return self.reviews[pid]
    def record(self,pid):return {'id':pid,'url':'https://example.invalid/'+pid}
    def material_digest(self,rec):return 'exact-material'
    def approval_content(self,fill):return copy.deepcopy(fill)


def test_current_request_is_exact_named_and_one_shot(tmp_path):
    workflow=Application();requests=CurrentRequests(tmp_path)
    shown=[requests.snapshot(workflow,'one'),requests.snapshot(workflow,'two')]
    record=requests.issue(workflow,shown,by='web')
    requests.validate(workflow,record['id'],'one')
    with pytest.raises(Refused):requests.validate(workflow,record['id'],'other')
    requests.claim(workflow,record['id'],'one')
    with pytest.raises(Refused):requests.claim(workflow,record['id'],'one')
    requests.finish(record['id'],'one',state='completed')
    requests.validate(workflow,record['id'],'two')


@pytest.mark.parametrize('change',['fill','review','terms','material'])
def test_changed_preview_cannot_use_request(tmp_path,change):
    workflow=Application();requests=CurrentRequests(tmp_path)
    record=requests.issue(workflow,[requests.snapshot(workflow,'one')],by='phone')
    if change=='fill':workflow.fills['one']['rows'][0]['value']='No'
    elif change=='review':workflow.reviews['one']['boxes'].append({'warning':'new'})
    elif change=='terms':workflow.fills['one']['submission_terms']='Different terms'
    else:workflow.material_digest=lambda rec:'different'
    with pytest.raises(Refused) as error:requests.validate(workflow,record['id'],'one')
    assert error.value.code=='STALE_REQUEST'


def test_saved_approval_or_grant_cannot_manufacture_a_current_request(tmp_path):
    workflow=Application();requests=CurrentRequests(tmp_path)
    with pytest.raises(Refused):requests.issue(workflow,[requests.snapshot(workflow,'one')],by='agent')
    with pytest.raises(Refused):requests.validate(workflow,None,'one')
    fill=requests.issue(workflow,[{'id':'one'}],by='web',intent='fill')
    with pytest.raises(Refused):requests.validate(workflow,fill['id'],'one')


def test_new_tap_supersedes_pending_request_but_never_a_claimed_attempt(tmp_path):
    workflow=Application();requests=CurrentRequests(tmp_path);shown=[requests.snapshot(workflow,'one')]
    first=requests.issue(workflow,shown,by='web');second=requests.issue(workflow,shown,by='web')
    with pytest.raises(Refused):requests.validate(workflow,first['id'],'one')
    requests.claim(workflow,second['id'],'one')
    with pytest.raises(Refused):requests.issue(workflow,shown,by='phone')


def test_one_tap_binds_the_proposed_content_before_fill(tmp_path):
    workflow=Application();requests=CurrentRequests(tmp_path)
    shown={'id':'one','approved_content':workflow.approval_content(workflow.fill('one')),'material_digest':'exact-material'}
    record=requests.issue(workflow,[shown],by='web',intent='apply')
    requests.validate(workflow,record['id'],'one')
    workflow.fills['one']['rows'].append({'name':'New vague question','value':''})
    with pytest.raises(Refused):requests.validate(workflow,record['id'],'one')


def test_claimed_final_action_is_bound_to_one_browser_and_consumed_once(tmp_path):
    workflow=Application();requests=CurrentRequests(tmp_path)
    record=requests.issue(workflow,[requests.snapshot(workflow,'one')],by='phone')
    browser={'handle':'owned','tab':'tab-one','account':'jobs','site':'example','context':'context-one'}
    requests.claim(workflow,record['id'],'one',browser=browser)
    with pytest.raises(Refused):requests.begin_action(workflow,record['id'],'one',browser={**browser,'tab':'another-tab'})
    requests.begin_action(workflow,record['id'],'one',browser=browser)
    with pytest.raises(Refused):requests.begin_action(workflow,record['id'],'one',browser=browser)
    assert requests.read(record['id'])['applications']['one']['execution_started_at']
