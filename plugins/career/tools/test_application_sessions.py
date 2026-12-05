"""Parallel applications retain separate owned browser and checkpoint state."""
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from runtime import Refused, read_json
from test_workflow import make_system, seed, Agents, Browser, Text
from workflow import Workflow


def test_application_contexts_keep_independent_active_forms(tmp_path):
    base=make_system(tmp_path)
    seed(base,'job-two')
    contexts=[Workflow(tmp_path,browser=Browser(),agents=Agents(),text=Text(),posting_id=pid)for pid in ('job-one','job-two')]
    for workflow in contexts:workflow.dispatch('pick',workflow.posting_id,decision='approved')
    barrier=threading.Barrier(2)
    for workflow in contexts:
        original=workflow.browser.open
        def open_form(*args,_original=original):
            barrier.wait(timeout=5)
            return _original(*args)
        workflow.browser.open=open_form
    with ThreadPoolExecutor(max_workers=2)as pool:
        futures=[pool.submit(workflow.dispatch,'fill',workflow.posting_id)for workflow in contexts]
        results=[future.result()for future in futures]
    assert len(results)==2
    for workflow in contexts:
        state=read_json(workflow.session_path())
        assert state['posting_id']==workflow.posting_id
        assert workflow.browser.posting_id==workflow.posting_id
        workflow.active(workflow.posting_id)
        with pytest.raises(Refused) as error:workflow.dispatch('fill','other-job')
        assert error.value.code=='APPLICATION_CONTEXT'
    assert contexts[0].session_path()!=contexts[1].session_path()


def test_legacy_active_state_is_read_without_erasing_its_evidence(tmp_path):
    base=make_system(tmp_path)
    from runtime import write_json
    legacy={'posting_id':'job-one','handle':'original-owned-tab','extra':'retain'}
    write_json(tmp_path/'data/active.json',legacy)
    workflow=Workflow(tmp_path,browser=Browser(),agents=Agents(),text=Text(),posting_id='job-one')
    assert workflow.active_state()==legacy
    write_json(workflow.session_path(),{})
    assert workflow.active_state()=={}
    assert read_json(tmp_path/'data/active.json')==legacy
