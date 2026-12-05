"""Reading chat is explicit, content-bound and shared by every paired client."""
import environment
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import pytest

from runtime import Refused, read_json, write_json
from test_workflow import system, api


def reply(system, text='Agent reply'):
    return system.dispatch('chat', text=text, reply=True)


def mark(system, target, by='web'):
    return system.dispatch('chat-read', **target, by=by)


def test_fetch_is_readonly_and_server_read_state_is_shared_across_clients(system, api):
    first = reply(system)
    before = {p: p.read_bytes() for p in system.root.rglob('*') if p.is_file()}
    page = api('GET', '/chat/page')[1]
    assert page['unread'] == 1 and page['read_through'] == 0
    assert api('GET', '/chat')[1] == system.messages()
    assert before == {p: p.read_bytes() for p in before}
    assert not (system.root / '.private/chat-read.json').exists()
    notifications = deepcopy(read_json(system.root / 'data/notifications.json'))
    stamp = api('GET', '/stamp')[1]['stamp']
    assert api('POST', '/chat/read', dict(page['read_target'], by='phone'))[0] == 200
    after = api('GET', '/chat/page')[1]
    assert after['read_through'] == first['n'] and after['unread'] == 0
    assert after['read_revision'] == 1 and api('GET', '/stamp')[1]['stamp'] != stamp
    assert read_json(system.root / 'data/notifications.json') == notifications
    assert system.messages() == page['messages']
    assert all(p.read_bytes() == data for p, data in before.items())


def test_new_reply_between_fetch_and_acknowledgement_remains_unread(system):
    first = reply(system)
    observed = system.chat_page()['read_target']
    second = reply(system, 'Arrived after the displayed snapshot')
    result = mark(system, observed)
    assert result['read_through'] == first['n'] and result['unread'] == 1
    assert system.chat_page()['read_target']['through'] == second['n']


def test_late_older_ack_cannot_move_the_workspace_cursor_backwards(system):
    reply(system)
    older = system.chat_page()['read_target']
    reply(system, 'Newer reply')
    newer = system.chat_page()['read_target']
    mark(system, newer, 'phone')
    path = system.root / '.private/chat-read.json'
    before = path.read_bytes()
    result = mark(system, older)
    assert result['read_through'] == newer['through'] and result['unread'] == 0
    assert path.read_bytes() == before


def test_simultaneous_clients_do_not_lose_accepted_read_progress(system):
    reply(system)
    older = system.chat_page()['read_target']
    reply(system, 'Second reply')
    newer = system.chat_page()['read_target']
    barrier = Barrier(2)
    def acknowledge(target):
        barrier.wait(timeout=5)
        try:
            return mark(system, target)
        except Refused as error:
            assert error.code == 'BUSY'
            return None  # The client keeps its target for the next poll.
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(acknowledge, [older, newer]))
    accepted = [result for result in results if result is not None]
    assert accepted
    assert system.chat_page()['read_through'] >= max(result['read_through'] for result in accepted)
    mark(system, newer)
    assert system.chat_page()['unread'] == 0


def test_changed_displayed_text_refuses_old_token_without_hiding_new_content(system):
    reply(system)
    target = system.chat_page()['read_target']
    rows = system.messages()
    rows[0]['text'] = 'Changed before the acknowledgement'
    system.save_messages(rows)
    with pytest.raises(Refused) as error:
        mark(system, target)
    assert error.value.code == 'CHAT_CHANGED'
    assert system.chat_page()['unread'] == 1
    assert not (system.root / '.private/chat-read.json').exists()


def test_delivery_metadata_updates_do_not_resurrect_read_messages(system):
    reply(system)
    mark(system, system.chat_page()['read_target'])
    rows = system.messages()
    rows[0].update(delivery_error='Updated routing metadata', resolved_at='2027-01-01T00:00:00Z')
    system.save_messages(rows)
    assert system.chat_page()['unread'] == 0


def test_replaced_thread_does_not_inherit_a_read_marker_for_different_content(system):
    reply(system)
    mark(system, system.chat_page()['read_target'])
    system.save_messages([dict(n=1, text='Different conversation', **{'from': 'agent'})])
    page = system.chat_page(since=1)
    assert page['reset'] and page['read_stale'] and page['read_through'] == 0 and page['unread'] == 1
    assert page['messages'][0]['text'] == 'Different conversation'
    mark(system, page['read_target'])
    assert not system.chat_page()['read_stale'] and system.chat_page()['unread'] == 0


def test_known_thread_token_refreshes_edited_history_without_marking_it_read(system):
    reply(system)
    before = system.chat_page()
    rows = system.messages()
    rows[0]['text'] = 'Edited history while the panel was closed'
    system.save_messages(rows)
    page = system.chat_page(since=before['last'], known=before['thread_token'])
    assert page['reset'] and page['messages'] == rows and page['unread'] == 1


@pytest.mark.parametrize('through', [True, False, -1, 1.0, '1', None, 999])
def test_invalid_or_future_read_numbers_cannot_clear_a_reply(system, through):
    reply(system)
    target = system.chat_page()['read_target']
    with pytest.raises(Refused):
        mark(system, dict(target, through=through))
    assert system.chat_page()['unread'] == 1 and not (system.root / '.private/chat-read.json').exists()


def test_user_messages_are_not_unread_agent_replies_or_valid_read_targets(system):
    message = system.dispatch('chat', text='My message')
    page = system.chat_page()
    assert page['unread'] == 0 and page['read_target']['through'] == 0
    with pytest.raises(Refused):
        mark(system, dict(page['read_target'], through=message['n']))


def test_bad_token_wrong_origin_and_unauthenticated_requests_do_not_write_cursor(system, api):
    reply(system)
    target = system.chat_page()['read_target']
    assert api('POST', '/chat/read', target, token='wrong')[0] == 401
    assert api('POST', '/chat/read', dict(target, seen='0' * 64))[0] == 409
    assert api('POST', '/chat/read', dict(target, by='agent'))[0] == 409
    assert api('POST', '/chat/read', [target])[0] == 400
    assert not (system.root / '.private/chat-read.json').exists()


@pytest.mark.parametrize('state', [None, [], {}, dict(version=1, through=True, revision=0),
                                  dict(version=True, through=0, revision=0, anchor=None)])
def test_corrupt_saved_read_state_is_not_treated_as_read(system, state):
    reply(system)
    write_json(system.root / '.private/chat-read.json', state)
    with pytest.raises(Refused) as error:
        system.chat_page()
    assert error.value.code == 'CHAT_READ_STATE'


def test_read_cursor_refuses_a_link_outside_its_workspace(system, tmp_path):
    reply(system)
    outside = tmp_path / 'outside.json'
    outside.write_text('{}')
    (system.root / '.private').mkdir(exist_ok=True)
    (system.root / '.private/chat-read.json').symlink_to(outside)
    with pytest.raises(Refused):
        system.chat_page()
    assert outside.read_text() == '{}'


def test_cli_uses_the_same_content_bound_cursor_without_message_delivery(system, capsys):
    import career
    reply(system)
    assert career.main(['--home', str(system.root), 'chat-page']) == 0
    target = json.loads(capsys.readouterr().out)['read_target']
    assert career.main(['--home', str(system.root), 'chat-read', '--through', str(target['through']), '--seen', target['seen']]) == 0
    assert json.loads(capsys.readouterr().out)['unread'] == 0


@pytest.mark.parametrize('messages', [[dict(n=True, text='Reply', **{'from':'agent'})],
                                   [dict(n=1, text='A'), dict(n=1, text='B')],
                                   [dict(n=1, text='Reply', metadata=float('nan'))]])
def test_malformed_message_snapshots_do_not_create_a_read_cursor(system, messages):
    system.save_messages(messages)
    with pytest.raises(Refused) as error:
        system.chat_page()
    assert error.value.code == 'CHAT_MESSAGES'
    assert not (system.root / '.private/chat-read.json').exists()
