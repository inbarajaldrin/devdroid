"""Personal mail contract changes archive cursors without real Google access."""
if __package__:
    from . import environment
else:
    import environment
import json

import pytest

import career
import mail
from runtime import Refused, read_json, write_json
from test_workflow import system
from workflow import digest


@pytest.fixture(autouse=True)
def no_google(monkeypatch):
    monkeypatch.setattr(mail, 'run', lambda *a, **k:pytest.fail('Config acceptance must never call Google'))


def configure(system, account, query='in:inbox', enabled=True):
    settings = read_json(system.root / 'settings.json')
    settings['mail'] = dict(enabled=enabled, account=account, query=query)
    write_json(system.root / 'settings.json', settings)


def saved(system, *, legacy=False):
    events = [dict(account='account-a', message_id='shared-id', outcome='uncertain'),
              dict(account='account-b', message_id='b-only', outcome='uncertain')]
    state = dict(contract=digest(['account-a', 'in:inbox']), cursor='old-page', seen=['shared-id', 'a-extra'],
                 events=events, error={'code':'fixture'}, extension={'keep':True})
    if not legacy:
        state['config'] = dict(account='account-a', query='in:inbox')
    write_json(system.root / '.private/mail.json', state)
    return state


def accept(system, previous, account='account-b', query='in:inbox', by='web'):
    return mail.accept_config(system.root, old_contract=previous, account=account, query=query, by=by)


def test_changed_contract_requires_personal_acceptance_and_archives_exact_prior_state(system):
    original = saved(system)
    configure(system, 'account-b', enabled=False)
    settings = (system.root / 'settings.json').read_bytes()
    result = accept(system, original['contract'])
    assert result['contract'] == digest(['account-b', 'in:inbox'])
    assert result['config'] == dict(account='account-b', query='in:inbox')
    assert result['cursor'] is None and result['error'] is None
    assert result['reviewed_by'] == 'web'
    assert result['events'] == original['events'] and result['extension'] == original['extension']
    archive = result['archives'][0]
    for key in ('contract', 'config', 'cursor', 'seen', 'error'):
        assert archive[key] == original[key]
    assert archive['accepted_by'] == 'web'
    assert result['seen_by_account']['account-a'] == ['shared-id', 'a-extra']
    assert result['seen'] == ['b-only']
    assert (system.root / 'settings.json').read_bytes() == settings
    assert mail.poll(system.root)['state'] == 'disabled'


@pytest.mark.parametrize('refusal', ['old-contract', 'new-account', 'new-query'])
def test_stale_or_nonpersonal_choices_preserve_state(system, refusal):
    original = saved(system)
    configure(system, 'account-b')
    before = (system.root / '.private/mail.json').read_bytes()
    args = dict(old_contract=original['contract'], account='account-b', query='in:inbox', by='web')
    expected = 'MAIL_CONFIG_CHANGED'
    if refusal == 'old-contract':
        args['old_contract'] = 'stale'; expected = 'MAIL_CONTRACT_MISMATCH'
    elif refusal == 'new-account':
        args['account'] = 'account-c'
    else:
        args['query'] = 'in:anywhere'
    with pytest.raises(Refused) as error:
        mail.accept_config(system.root, **args)
    assert error.value.code == expected
    assert (system.root / '.private/mail.json').read_bytes() == before
    with pytest.raises(Refused) as error:
        mail.poll(system.root)
    assert error.value.code == 'MAIL_CONFIG_CHANGED'


def test_legacy_digest_never_invents_previous_account_or_query(system):
    original = saved(system, legacy=True)
    configure(system, 'account-b')
    result = accept(system, original['contract'])
    assert result['archives'][0]['config'] is None
    assert result['archives'][0]['seen'] == original['seen']
    # Only explicitly recorded event accounts can scope old observations.
    assert result['seen_by_account']['account-a'] == ['shared-id']
    assert result['seen'] == ['b-only']
    assert 'a-extra' not in result['seen_by_account']['account-a']
    assert result['events'] == original['events']
    assert result['config'] == dict(account='account-b', query='in:inbox')


def test_account_and_query_changes_resume_with_account_scoped_dedup(system, monkeypatch):
    original = saved(system)
    configure(system, 'account-b')
    with pytest.raises(Refused):
        mail.poll(system.root)
    accept(system, original['contract'])
    calls = []
    def read(account, method, params, runner):
        calls.append((account, method, params))
        if method == 'list':
            assert 'pageToken' not in params
            return dict(messages=[dict(id='shared-id'), dict(id='b-only')])
        return dict(id=params['id'], labelIds=['INBOX'], payload=dict(headers=[dict(name='From', value='fixture@example.invalid')]))
    monkeypatch.setattr(mail, '_read', read)
    assert [event['message_id'] for event in mail.poll(system.root)['events']] == ['shared-id']
    assert [(account, params['id']) for account, method, params in calls if method == 'get'] == [('account-b', 'shared-id')]
    previous = mail.status(system.root)
    configure(system, 'account-a', query='in:anywhere')
    accept(system, previous['contract'], account='account-a', query='in:anywhere')
    calls.clear()
    assert [event['message_id'] for event in mail.poll(system.root)['events']] == ['b-only']
    assert [(account, params['id']) for account, method, params in calls if method == 'get'] == [('account-a', 'b-only')]
    previous = mail.status(system.root)
    configure(system, 'account-a', query='in:inbox')
    result = accept(system, previous['contract'], account='account-a', query='in:inbox')
    assert len(result['archives']) == 3 and len(result['events']) == 4
    assert set(result['seen']) == {'shared-id', 'a-extra', 'b-only'}
    calls.clear()
    assert mail.poll(system.root)['events'] == []
    assert all(method == 'list' for _, method, _ in calls)


def test_cli_requires_interactive_yes_and_prints_previous_and_requested_config(system, monkeypatch, capsys):
    original = saved(system)
    configure(system, 'account-b', enabled=False)
    argv = ['--home', str(system.root), 'mail', 'accept-config', '--old-contract', original['contract'],
            '--account', 'account-b', '--query', 'in:inbox']
    before = (system.root / '.private/mail.json').read_bytes()
    monkeypatch.setattr('sys.stdin.isatty', lambda:False)
    with pytest.raises(Refused) as error:
        career.main(argv)
    assert error.value.code == 'PERSON_APPROVAL'
    assert (system.root / '.private/mail.json').read_bytes() == before
    monkeypatch.setattr('sys.stdin.isatty', lambda:True)
    monkeypatch.setattr('builtins.input', lambda _: 'no')
    with pytest.raises(Refused):
        career.main(argv)
    assert (system.root / '.private/mail.json').read_bytes() == before
    capsys.readouterr()
    monkeypatch.setattr('builtins.input', lambda _: 'yes')
    assert career.main(argv) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)['reviewed_by'] == 'terminal-person'
    review = json.loads(output.err)
    assert review['previous']['config']['account'] == 'account-a'
    assert review['previous']['cursor'] == 'old-page'
    assert review['requested'] == dict(account='account-b', query='in:inbox')



def test_matching_legacy_poll_keeps_unknown_metadata_archived_and_records_current_config(system, monkeypatch):
    original = saved(system, legacy=True)
    configure(system, 'account-a')
    monkeypatch.setattr(mail, '_read', lambda *a, **k: {})
    assert mail.poll(system.root)['state'] == 'complete'
    state = mail.status(system.root)
    assert state['config'] == dict(account='account-a', query='in:inbox')
    assert state['archives'][0]['config'] is None
    assert state['archives'][0]['cursor'] == original['cursor']
    assert state['archives'][0]['seen'] == original['seen']
    assert state['archives'][0]['error'] == original['error']
    assert state['events'] == original['events']



def test_unreadable_dedup_state_refuses_without_replacing_or_archiving_it(system):
    original = saved(system)
    original['seen_by_account'] = {'account-a': 'not an id list'}
    write_json(system.root / '.private/mail.json', original)
    configure(system, 'account-b')
    before = (system.root / '.private/mail.json').read_bytes()
    with pytest.raises(Refused) as error:
        accept(system, original['contract'])
    assert error.value.code == 'MAIL_STATE'
    assert (system.root / '.private/mail.json').read_bytes() == before


def test_configuration_is_a_user_choice_not_a_person_only_policy_gate(system):
    original = saved(system)
    configure(system, 'account-b')
    result = accept(system, original['contract'], by='agent')
    assert result['reviewed_by'] == 'agent' and result['config']['account'] == 'account-b'
    assert result['archives'][0]['cursor'] == 'old-page'
