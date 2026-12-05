"""The final public action consumes only the user's current exact request."""
import pytest
from current_requests import CurrentRequests
from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from test_workflow import make_system, ready


def request(workflow):
    requests=CurrentRequests(workflow.root)
    record=requests.issue(workflow,[requests.snapshot(workflow,'job-one')],by='web')
    return requests,record['id']


def test_old_saved_approval_has_no_submit_authority(tmp_path):
    workflow=make_system(tmp_path);ready(workflow)
    with pytest.raises(Refused) as error:workflow.dispatch('submit','job-one')
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'
    assert not workflow.browser.clicks
    assert not (workflow.adir('job-one')/'submit-intent.json').exists()


def test_exact_current_request_submits_once_and_keeps_receipt(tmp_path):
    workflow=make_system(tmp_path);ready(workflow);requests,rid=request(workflow)
    result=workflow.dispatch('submit','job-one',current_request_id=rid)
    assert result['status']=='applied'
    assert workflow.browser.clicks==['Submit application']
    assert requests.read(rid)['applications']['job-one']['state']=='completed'
    assert read_json(workflow.adir('job-one')/'submit-intent.json')['current_request_id']==rid
    with pytest.raises(Refused):workflow.dispatch('submit','job-one',current_request_id=rid)
    assert workflow.browser.clicks==['Submit application']


@pytest.mark.parametrize('change',['review','fill','terms','new-tap'])
def test_recheck_after_preflight_refuses_changed_current_request(tmp_path,change):
    workflow=make_system(tmp_path);ready(workflow);requests,rid=request(workflow)
    def preflight(*args,**kwargs):
        if change=='review':
            review=workflow.review('job-one');review['note']='Changed reviewer evidence'
            write_json(workflow.adir('job-one')/'review.json',review)
        elif change=='new-tap':request(workflow)
        else:
            fill=workflow.fill('job-one')
            if change=='terms':fill['submission_terms']='Different consent terms'
            else:fill['rows'][0]['value']='changed@example.org'
            write_json(workflow.adir('job-one')/'form_fill.json',fill)
    workflow.browser.preflight_submit=preflight
    with pytest.raises(Refused):workflow.dispatch('submit','job-one',current_request_id=rid)
    assert not workflow.browser.clicks
    assert not (workflow.adir('job-one')/'submit-intent.json').exists()


def test_uncertain_click_never_replays_after_restart(tmp_path):
    workflow=make_system(tmp_path);ready(workflow);requests,rid=request(workflow)
    workflow.browser.show_confirmation=False
    with pytest.raises(Refused):workflow.dispatch('submit','job-one',current_request_id=rid)
    assert requests.read(rid)['applications']['job-one']['state']=='uncertain'
    with pytest.raises(Refused):workflow.dispatch('submit','job-one',current_request_id=rid)
    assert len(workflow.browser.clicks)==1


def test_native_browser_entrance_refuses_bare_approval(tmp_path):
    browser=OpenCLIBrowser({},root=tmp_path)
    with pytest.raises(Refused) as error:browser.submit('Submit',approved=([],None,'https://example.invalid',{}))
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'
