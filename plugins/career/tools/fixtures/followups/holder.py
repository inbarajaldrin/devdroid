#!/usr/bin/env python3
"""Fake SSH boundary: parse the real sign-in delegation without running its shell."""
import json
import os
from pathlib import Path
import shlex
import sys

words = shlex.split(sys.argv[-1])
assert words[:2] == ['node', '/fixture/holder/sign-in.mjs']
assert words[words.index('--on-holder') + 1] == 'f' * 64
index = words.index('google')
route, account = words[index + 1:index + 3]
assert route in ('call', 'read') and account == 'fixture-mail'
expected = words[words.index('--expect') + 1]
service = words[words.index('--service') + 1]
native = words[words.index('--') + 1:]
mode = os.environ.get('FOLLOWUP_FIXTURE_MODE', '')
log = Path(os.environ['FOLLOWUP_FIXTURE_LOG'])
with log.open('a') as stream:
    stream.write(json.dumps({'route': route, 'service': service, 'args': native}) + '\n')
if mode == 'lost-reply':
    print(json.dumps({'ok': False, 'code': 'GOOGLE_OUTCOME_UNCERTAIN', 'error': 'fixture lost reply'}))
    sys.exit(2)
if route == 'read':
    assert service == 'gmail' and native[:3] == ['users', 'messages', 'get']
    params = json.loads(native[native.index('--params') + 1])
    assert params == {'userId': 'me', 'id': 'incoming-1', 'format': 'full'}
    result = json.loads(Path(os.environ['FOLLOWUP_FIXTURE_MESSAGE']).read_text())
elif service == 'gmail':
    assert native[:3] == ['users', 'messages', 'send']
    assert json.loads(native[native.index('--params') + 1]) == {'userId': 'me'}
    body = json.loads(native[native.index('--json') + 1])
    assert body['threadId'] == 'thread-1' and set(body) == {'threadId', 'raw'}
    result = {'id': 'sent-1', 'threadId': 'thread-1'}
else:
    assert service == 'calendar' and native[:2] == ['events', 'insert']
    assert json.loads(native[native.index('--params') + 1])['calendarId'] == 'private-fixture'
    result = {'id': 'event-1'}
if mode == 'wrong-thread':
    result['threadId'] = 'another-thread'
if mode == 'bad-contract':
    expected = '0' * 64
if mode == 'missing-id':
    result.pop('id', None)
print(json.dumps({'holdingMachine': 'f' * 64, 'result': {'googleContract': expected, 'result': result}}))
