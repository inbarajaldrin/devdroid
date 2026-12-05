if __package__:
    from . import environment
else:
    import environment
import pytest
from runtime import Refused, read_json, write_json
from test_workflow import system, ready


@pytest.mark.parametrize('change', ['warning','question','reply'])
def test_final_core_gate_rechecks_coordination_after_browser_preflight(system, change):
    ready(system)
    assert system.gate('job-one') == []
    from current_requests import CurrentRequests
    requests=CurrentRequests(system.root)
    current=requests.issue(system,[requests.snapshot(system,'job-one')],by='web')
    def preflight(*args, **kwargs):
        if change == 'warning':
            review = system.review('job-one')
            review['boxes'][0]['flags'].append({'severity':'warn','source':'reviewer','text':'Recheck this claim'})
            write_json(system.adir('job-one')/'review.json', review)
        else:
            write_json(system.root/'data/questions/coordination.json', {'id':'coordination','posting_id':'job-one',
                'title':'Coordinator reply','status':'open' if change == 'question' else 'answered',
                'needs_reading':change == 'reply','applies_to':{'note':True}})
        return {'career_preflight':True}
    system.browser.preflight_submit = preflight
    with pytest.raises(Refused, match='reviewer warning|coordinator question|differ from'):
        system.dispatch('submit','job-one',current_request_id=current['id'])
    assert not (system.record('job-one').get('submission') or {}).get('attempted_at')
    assert not (system.adir('job-one')/'submit-intent.json').exists()
    assert not system.browser.clicks
