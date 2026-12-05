"""A learning recommendation reaches the coordinator once, with no apply authority."""
import environment
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Event

import pytest

import onboarding
import integrations
from career import main
from runtime import Refused, read_json, write_json
from test_workflow import system


def clean(system, count=10):
    for number in range(count):
        onboarding.record_learning(system.root, str(number), needed_new_answers=False, reviewer_flagged=False)


def test_threshold_delivers_one_offer_without_changing_preference_or_requests(system):
    clean(system, 9)
    assert onboarding.deliver_learning_offer(system) == {'state':'not-eligible'}
    assert not system.agents.messages
    clean(system)
    settings = (system.root / 'settings.json').read_bytes()
    result = onboarding.deliver_learning_offer(system)
    assert result['state'] == 'queued' and len(system.agents.messages) == 1
    event = json.loads(system.agents.messages[0])
    assert event['kind'] == 'one-tap-offer' and event['current_request_id'] is None
    assert event['payload']['clean_applications'] == event['payload']['learning_window'] == 10
    assert onboarding.plan(system.root)['review_mode'] == 'two_tap'
    assert onboarding.deliver_learning_offer(system) == result and len(system.agents.messages) == 1
    assert (system.root / 'settings.json').read_bytes() == settings
    assert not (system.root / '.private/current-requests').exists()
    assert not system.browser.opened and not system.browser.writes and not system.browser.clicks


@pytest.mark.parametrize('fact,flag,mode', [(True,False,'two_tap'), (False,True,'two_tap'), (False,False,'one_tap')])
def test_questions_flags_or_chosen_one_tap_do_not_prompt_switch(system, fact, flag, mode):
    clean(system, 9)
    onboarding.record_learning(system.root, 'last', needed_new_answers=fact, reviewer_flagged=flag)
    if mode == 'one_tap':
        onboarding.set_review_mode(system.root, mode, requested_by_user=True)
    assert onboarding.deliver_learning_offer(system)['state'] == 'not-eligible'
    assert not system.agents.messages


@pytest.mark.parametrize('lost_reply', [False, True])
def test_delivery_failure_or_interruption_never_resends_offer(system, lost_reply):
    clean(system)
    calls = []
    def uncertain(message):
        calls.append(message)
        if lost_reply:
            raise KeyboardInterrupt()
        raise Refused('OFFLINE', 'Fixture delivery failure')
    system.agents.message = uncertain
    if lost_reply:
        with pytest.raises(KeyboardInterrupt):
            onboarding.deliver_learning_offer(system)
    else:
        assert onboarding.deliver_learning_offer(system)['state'] == 'delivery_failed'
    recovered = onboarding.deliver_learning_offer(system)
    assert recovered['state'] == ('dispatching' if lost_reply else 'delivery_failed')
    assert len(calls) == 1 and onboarding.plan(system.root)['review_mode'] == 'two_tap'


def test_simultaneous_completed_workers_deliver_only_one_recommendation(system):
    clean(system)
    started, release = Event(), Event()
    calls = []
    def deliver(message):
        calls.append(message); started.set()
        assert release.wait(5)
        return {'ok':True, 'state':'queued'}
    system.agents.message = deliver
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(onboarding.deliver_learning_offer, system)
        assert started.wait(3)
        try:
            assert workers.submit(onboarding.deliver_learning_offer, system).result(timeout=3)['state'] == 'dispatching'
        finally:
            release.set()
        assert first.result(timeout=3)['state'] == 'queued'
    assert len(calls) == 1


def test_user_window_is_used_without_time_based_switching(system):
    onboarding.set_learning_window(system.root, 2, requested_by_user=True)
    clean(system, 2)
    offer = onboarding.deliver_learning_offer(system)
    assert offer['payload']['learning_window'] == offer['payload']['clean_applications'] == 2
    assert read_json(system.root / '.private/onboarding.json')['review_mode'] == 'two_tap'


def test_pending_observations_count_only_at_first_complete_fill_and_keep_question_history(system):
    onboarding.set_learning_window(system.root, 1, requested_by_user=True)
    onboarding.record_learning(system.root, 'pending', needed_new_answers=True, reviewer_flagged=False, filled=False)
    assert onboarding.plan(system.root)['clean_applications'] == 0
    onboarding.record_learning(system.root, 'completed', needed_new_answers=False, reviewer_flagged=False)
    assert onboarding.plan(system.root)['clean_applications'] == 1
    onboarding.record_learning(system.root, 'pending', needed_new_answers=False, reviewer_flagged=False, filled=True)
    assert onboarding.plan(system.root)['clean_applications'] == 0
    rows = read_json(system.root / '.private/onboarding.json')['learning']
    assert [row['application_id'] for row in rows] == ['completed', 'pending']
    assert rows[-1]['filled'] and rows[-1]['needed_new_answers']
    onboarding.record_learning(system.root, 'completed', needed_new_answers=False, reviewer_flagged=False, filled=False)
    rows = read_json(system.root / '.private/onboarding.json')['learning']
    assert [row['application_id'] for row in rows] == ['completed', 'pending'] and rows[0]['filled']


def test_cli_offer_uses_actual_configured_coordinator_transport_once(system, monkeypatch, capsys):
    clean(system)
    settings = read_json(system.root / 'settings.json')
    settings['roles'] = {'coordinator':{'app':'codex', 'model':'fixture-model', 'reasoning_effort':'high'}}
    settings['message_command'] = ['fixture-message','--model','{model}','--effort','{reasoning_effort}','{prompt_file}']
    write_json(system.root / 'settings.json', settings)
    calls = []
    def transport(argv, **kwargs):
        assert argv[:5] == ['fixture-message','--model','fixture-model','--effort','high']
        calls.append(Path(argv[-1]).read_text())
        return ''
    monkeypatch.setattr(integrations, 'run', transport)
    main(['--home', str(system.root), 'onboarding', 'learning-offer'])
    assert json.loads(capsys.readouterr().out)['state'] == 'queued'
    assert len(calls) == 1 and '"kind": "one-tap-offer"' in calls[0]
    assert '"current_request_id": null' in calls[0] and 'Work-request argv prefix:' in calls[0]
    main(['--home', str(system.root), 'onboarding', 'learning-offer'])
    assert json.loads(capsys.readouterr().out)['state'] == 'queued' and len(calls) == 1
