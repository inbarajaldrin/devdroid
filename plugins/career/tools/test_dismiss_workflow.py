"""Source-selected dismissal uses the public application workflow and durable intent."""
import environment

import pytest

from runtime import Refused, read_json
from workflow import Workflow
from test_dismiss_controls import native, button
from test_form_reader import reader
from test_workflow import Agents, Text


def owner(native,surface,**options):
    browser,action=native(surface,**options)
    return Workflow(native.root,browser=browser,agents=Agents(),text=Text()),action


@pytest.mark.parametrize('role',['','dialog'])
def test_requested_fill_dismisses_only_source_selected_surface_and_never_submits(native,role):
    workflow,action=owner(native,button(role=role))
    workflow.dispatch('pick','job-one',decision='approved')
    workflow.dispatch('fill','job-one')
    assert workflow.fill('job-one')['complete']
    assert native.reader.command('eval','[window.dismissals,window.finalClicks]')==[1,0]
    assert not native.reader.posts and not (workflow.root/'.private/current-requests').exists()
    journal=read_json(workflow.adir('job-one')/'dismissals.json')
    assert len(journal['actions'])==1 and next(iter(journal['actions'].values()))['state']=='completed'
    assert workflow.dispatch('dismiss','job-one')['actions']==[]
    assert workflow.dispatch('dismiss','job-one',action_id=action['id'])['state']=='already-hidden'
    assert native.reader.command('eval','window.dismissals')==1


def test_uncertain_source_dismissal_is_not_replayed_by_explicit_workflow_resume(native):
    surface=button().replace("document.querySelector('#surface').remove()",'window.unchanged=true')
    workflow,action=owner(native,surface)
    workflow.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:workflow.dispatch('fill','job-one')
    assert error.value.code=='DISMISS_OUTCOME_UNCERTAIN'
    journal=read_json(workflow.adir('job-one')/'dismissals.json')
    assert next(iter(journal['actions'].values()))['state']=='uncertain'
    assert native.reader.command('eval','[window.dismissals,window.finalClicks]')==[1,0]
    with pytest.raises(Refused) as error:workflow.dispatch('dismiss','job-one',action_id=action['id'])
    assert error.value.code=='DISMISS_OUTCOME_UNCERTAIN'
    assert native.reader.command('eval','[window.dismissals,window.finalClicks]')==[1,0]
    assert not native.reader.posts


def test_dismiss_intent_is_durable_before_native_click_and_lost_reply_is_read_back(native):
    workflow,action=owner(native,button(role='dialog'))
    run=workflow.browser.runner
    before=[]
    def boundary(argv):
        if 'click' in argv and '#dismiss' in argv:
            journal=read_json(workflow.adir('job-one')/'dismissals.json')
            before.append(next(iter(journal['actions'].values()))['state'])
            run(argv)
            raise Refused('FIXTURE_LOST_REPLY','The external native reply was lost')
        return run(argv)
    workflow.browser.runner=boundary
    workflow.dispatch('pick','job-one',decision='approved')
    workflow.dispatch('fill','job-one')
    assert before==['pending'] and workflow.fill('job-one')['complete']
    assert native.reader.command('eval','[window.dismissals,window.finalClicks]')==[1,0]
    assert next(iter(read_json(workflow.adir('job-one')/'dismissals.json')['actions'].values()))['state']=='completed'
    assert not native.reader.posts


def attach(workflow):
    from runtime import write_json
    rec=workflow.record('job-one');rec.update(site='dismiss-fixture',login='dismiss-fixture');workflow.save(rec)
    state=workflow.browser.state
    write_json(workflow.browser._path(state['handle']),state)
    write_json(workflow.session_path('job-one'),dict(posting_id='job-one',url=rec['url'],account=state['account'],
        site=state['site'],proof_site=state['site'],handle=state['handle']))
    return workflow


@pytest.fixture
def system(native):
    workflow,_=owner(native,button(role='dialog'))
    return attach(workflow)


from test_workflow import api


def test_http_uses_server_observation_and_cannot_accept_a_forged_action(system,api,native):
    code,listed=api('POST','/postings/job-one/dismiss',{})
    assert code==200 and len(listed['actions'])==1
    action=listed['actions'][0]
    assert native.reader.command('eval','window.dismissals')==0
    assert api('POST','/postings/job-one/dismiss',dict(action_id=action['id'],non_submitting=True))[0]==400
    assert native.reader.command('eval','window.dismissals')==0
    code,result=api('POST','/postings/job-one/dismiss',dict(action_id=action['id']))
    assert code==200 and result['state']=='dismissed'
    assert api('POST','/postings/job-one/dismiss',dict(action_id=action['id']))[1]['state']=='already-hidden'
    assert native.reader.command('eval','[window.dismissals,window.finalClicks]')==[1,0] and not native.reader.posts


def test_denied_site_grant_is_not_an_attempt_and_new_requested_fill_can_proceed(native):
    import json
    browser,_=native(button(role='dialog'),denied=True)
    workflow=Workflow(native.root,browser=browser,agents=Agents(),text=Text())
    workflow.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:workflow.dispatch('fill','job-one')
    assert error.value.code=='BROWSER_CONTEXT'
    journal=read_json(workflow.adir('job-one')/'dismissals.json')
    assert next(iter(journal['actions'].values()))['state']=='not-attempted'
    assert native.reader.command('eval','window.dismissals')==0
    boundary=browser.runner
    def granted(argv):
        raw=boundary(argv)
        if '--action' in argv and argv[argv.index('--action')+1]=='fill':
            receipt=json.loads(raw);receipt['data']['granted']=True
            return json.dumps(receipt)
        return raw
    browser.runner=granted  # The external fixture now observes a newly granted site permission.
    workflow.dispatch('fill','job-one')
    assert workflow.fill('job-one')['complete']
    saved=next(iter(read_json(workflow.adir('job-one')/'dismissals.json')['actions'].values()))
    assert saved['state']=='completed' and len(saved['preflight_holds'])==1
    assert native.reader.command('eval','[window.dismissals,window.finalClicks]')==[1,0] and not native.reader.posts


def test_dismiss_list_and_reconciliation_never_inspect_an_unrelated_dropdown(native):
    widget='''<div class="select"><label id="choice-label" for="choice">Unrelated choice</label>
    <div class="select-shell"><div class="select__control" onclick="window.dropdownClicks++">
    <div class="select__value-container"><div class="select__placeholder">Choose</div>
    <input id="choice" class="select__input" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-labelledby="choice-label"></div></div>
    <div class="select__indicators"><button type="button" aria-label="Toggle unrelated options">Toggle unrelated options</button></div></div></div>
    <script>window.dropdownClicks=0;</script>'''
    workflow,action=owner(native,button(),fields=widget)
    attach(workflow)
    page=workflow.browser._raw_read()
    choice=next(field for field in page['fields'] if field['name']=='Unrelated choice')
    assert choice['choice']['inspected'] is False and choice['choice']['requires_search'] is False
    assert workflow.dispatch('dismiss','job-one')['actions']
    assert native.reader.command('eval','[window.dismissals,window.dropdownClicks]')==[0,0]
    workflow.dispatch('dismiss','job-one',action_id=action['id'])
    assert native.reader.command('eval','[window.dismissals,window.dropdownClicks]')==[1,0]
    workflow.dispatch('dismiss','job-one',action_id=action['id'])
    assert native.reader.command('eval','[window.dismissals,window.dropdownClicks,window.finalClicks]')==[1,0,0]
    assert not native.reader.posts
