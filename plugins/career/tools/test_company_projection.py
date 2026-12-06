"""Ordinary finish cannot release admission after actual result projection fails."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy

import pytest

from company_workers import CompanyWorkers
from runtime import Refused, read_json
from test_company_work import company, dispatch
from test_work_requests import search, picked
from worker_queue import company_reservations


@pytest.mark.parametrize('failure', ['publisher', 'result-callback'])
def test_actual_finish_repeat_after_projection_error_keeps_reservation_and_evidence(company, search, failure):
    workflow = picked(search)
    broker, cli = company
    _, did = dispatch(company, workflow)
    attempt = broker.engine(did)
    assert attempt['state'] == 'filled'
    attempt_path = broker._attempt(did, 'initial')
    attempt_bytes = attempt_path.read_bytes()
    before = broker.workers.receipt(did)
    scope = before['scope']
    callbacks = []
    original = broker.workers.journal
    def unavailable(event):
        if event['event'] == 'result':
            callbacks.append(deepcopy(event))
            raise OSError('Fixture actual result projection unavailable.')
        if failure == 'result-callback':
            return original(event)
    if failure == 'publisher':
        broker.publisher = unavailable
    else:
        broker.workers.journal = unavailable
    result = {'attempt_nonce': 'initial', 'notes': ['Retain actual guarded receipt.']}
    with pytest.raises(Refused) as error:
        broker.finish(did, result)
    assert error.value.code == 'COMPANY_JOURNAL_CALLBACK'
    held = broker.workers.receipt(did)
    assert held['verified'] is True and held['state'] == 'held'
    assert held['error']['code'] == 'COMPANY_JOURNAL_CALLBACK'
    assert held['scope'] == scope and held['actor_epoch'] == before['actor_epoch']
    assert held['work_receipt']['state'] == 'filled'
    owner_path = broker.workers._file('companies', scope['company_key'])
    owner = read_json(owner_path)
    reservation = company_reservations(workflow.root)
    assert owner['active'] == did and reservation[0]['state'] == 'active'
    browser_before = deepcopy(workflow.browser.opened), deepcopy(workflow.browser.writes)

    for restart in (False, True):
        if restart:
            broker.workers = CompanyWorkers(workflow.root, validate_scope=broker.owned,
                verify_result=broker.verify_result, journal=unavailable)
        caught = None
        try:
            broker.finish(did, result)
        except Refused as error:
            caught = error
        # Assert the real effect first: the unfixed duplicate path closes this reservation.
        assert company_reservations(workflow.root) == reservation, 'Duplicate ordinary finish closed durable admission.'
        assert caught is not None and caught.code == 'COMPANY_JOURNAL_CALLBACK'
        assert broker.workers.receipt(did) == held and read_json(owner_path) == owner

    assert len(callbacks) == 1 and len(cli.calls) == 1
    assert attempt_path.read_bytes() == attempt_bytes
    assert browser_before == (workflow.browser.opened, workflow.browser.writes)
    assert not workflow.browser.clicks
