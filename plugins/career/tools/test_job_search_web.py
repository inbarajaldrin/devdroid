"""Drive the shipped screens and real local HTTP actions with synthetic records only."""
import environment
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer

import pytest
import questions
import serve
from isolated_home import REAL_HOME
from runtime import read_json, write_json
from test_workflow import seed, system


def test_base_screens_and_company_send_use_actual_api(system, tmp_path, monkeypatch):
    _screen_case(system, tmp_path, monkeypatch)


def test_failed_answers_and_settings_reply_order_keep_person_choices(system, tmp_path, monkeypatch):
    _screen_case(system, tmp_path, monkeypatch, regressions=True)


def test_failed_confirmation_reopens_with_its_proposed_text(system, tmp_path, monkeypatch):
    _screen_case(system, tmp_path, monkeypatch, regressions='confirm')


def _screen_case(system, tmp_path, monkeypatch, *, regressions=False):
    chrome = os.environ.get('CAREER_TEST_CHROME') or '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    if not Path(chrome).is_file():
        chrome = shutil.which('google-chrome') or shutil.which('chromium')
    if not chrome or not shutil.which('node'):
        pytest.skip('The local screen fixture needs Chrome and Node')
    example = ('I built a sensor calibration tool for a lab robot. I checked repeatability across several runs, '
               'documented the error sources, and used those results to improve the test procedure. '
               'I would bring that same practical approach to this role.')
    monkeypatch.setattr('test_workflow.MATERIAL', example)
    (system.root / 'resume.txt').write_text(example)
    seed(system, 'job-two')
    record = system.record('job-two')
    record.update(title='Research engineer', location='Remote', posting=dict(role='Research', term='Summer',
        pay='$40 an hour', description='Saved full posting text.', responsibilities=['Build useful tools.'], requirements=['Python.']))
    system.save(record)
    # Jobs' New for you holds only the run agent's curated batch.
    write_json(system.root / 'data/batch.json', {'created_at': None, 'note': None,
        'items': [{'id': 'job-one', 'why': 'Fixture pick'}, {'id': 'job-two', 'why': 'Fixture pick'}]})
    from test_daily import filled
    for pid in ('ready-role', 'sent-role'):
        seed(system, pid)
        filled(system, pid)
    review = system.review('ready-role')
    flagged = next(box for box in review['boxes'] if box['name'] == 'Why this role?')
    flagged.update(state='pending', flags=[{'severity': 'warn', 'source': 'reviewer', 'text': 'Please check this example before sending.'}])
    write_json(system.adir('ready-role') / 'review.json', review)
    sent = system.record('sent-role')
    sent.update(status='applied', submission={'confirmed_at': '2026-12-01T12:00:00+00:00'},
                history=[{'at': '2026-12-01T12:00:00+00:00', 'text': 'Synthetic submitted application'}])
    system.save(sent)
    import app_state
    from runtime import Refused, now
    original_signins = app_state.signins
    def signin_list(argv):
        if argv[-1] != 'list':
            raise Refused('SYNTHETIC_PREVIEW', 'This fixture never opens a login.')
        return json.dumps({'ok': True, 'data': [{'account': 'demo', 'sites': [{'site': 'example-company', 'identityRecorded': True}],
            'permissions': [{'site': 'example-company', 'action': 'fill', 'resource': 'https://careers.example.org/apply', 'userWords': 'Ask before filling'}]}]})
    monkeypatch.setattr(app_state, 'signins', lambda root: original_signins(root, runner=signin_list))
    monkeypatch.setattr('integrations.script', lambda *args: '/fixture/sign-in.mjs')
    write_json(system.root / '.private/mail.json', dict(cursor=None, seen=[], events=[dict(outcome='matched',
        candidates=['sent-role'], category='viewed', subject='Application viewed', at=now())]))
    paths = system.question_paths()
    ids = {}
    markdown = ('## Where you would work\n- **Remote** keeps your schedule\\n- On site is `Northport`\n'
                '<img src=x onerror="window.pwned=1"> [bad](javascript:window.pwned=1) [good](https://careers.example.org/)')
    for name, kind, context in [('choice', 'choice', markdown), ('draft', 'confirm', 'A useful agent-written draft.'), ('note', 'text', None), ('unmarked', 'yesno', None)]:
        q = questions.add(paths, topic='application', title=name.title(), question=name.title() + ' question?',
            kind=kind, options=['Remote', 'On site'] if kind == 'choice' else None, context=context,
            posting_id='job-two' if name == 'note' else 'job-one', applies_to={'note': True})
        ids[name] = q['id']
    failed = []
    if regressions:
        retry_id = ids['draft' if regressions == 'confirm' else 'unmarked']
        original_effect = questions._effect
        def fail_first(paths, question):
            if question['id'] == retry_id and not failed:
                failed.append(question['id'])
                raise questions.AskError('The saved answer could not be applied. Try Send again.')
            return original_effect(paths, question)
        monkeypatch.setattr(questions, '_effect', fail_first)
    store = serve.Store(system.root / 'data/postings', system.root / 'data/applications'); store._workflow = system
    deliveries = []
    class Handler(serve.Handler):
        token = 'synthetic-web-token'
        files_root = system.root
        deliver = False
        def log_message(self, *args): pass
        action_dispatcher = staticmethod(lambda kind, payload, **kwargs: deliveries.append((kind, payload, kwargs)) or dict(ok=True, state='queued'))
    Handler.store, Handler.qpaths = store, paths
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    profile = tmp_path / 'ui-profile'
    proof = Path(os.environ.get('CAREER_WEB_PROOF', tmp_path / 'screens')); proof.mkdir(parents=True, exist_ok=True)
    args = [chrome, '--headless=new', '--use-mock-keychain', '--password-store=basic', '--no-first-run',
        '--disable-background-networking', '--disable-extensions', '--disable-sync', '--disable-component-update',
        '--disable-breakpad', '--disable-crash-reporter', '--remote-debugging-port=0', '--user-data-dir=' + str(profile),
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
        '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=127.0.0.1', 'about:blank']
    with (tmp_path / 'chrome.log').open('w') as log:
        process = subprocess.Popen(args, env=dict(os.environ, HOME=str(REAL_HOME), TMPDIR=str(tmp_path)), stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 20
            while True:
                assert process.poll() is None and time.monotonic() < deadline, 'UI browser did not start'
                try:
                    port = (profile / 'DevToolsActivePort').read_text().splitlines()[0]
                    if port.isdigit(): break
                except (OSError, IndexError): pass
                time.sleep(.025)
            driver = ('job_search_confirm_retry.mjs' if regressions == 'confirm' else
                      'job_search_regressions.mjs' if regressions else 'job_search_web.mjs')
            result = subprocess.run(['node', str(Path(__file__).parent / 'testing' / driver),
                'http://127.0.0.1:' + port, f'http://127.0.0.1:{server.server_port}', json.dumps(ids), str(proof)],
                text=True, capture_output=True, timeout=120)
            (proof / 'ui-driver.log').write_text(result.stdout + result.stderr)
            assert result.returncode == 0, result.stdout + result.stderr
            if regressions:
                retried = questions.read_q(paths, retry_id)
                assert failed == [retry_id] and retried['answer'] == ('Confirmed' if regressions == 'confirm' else 'Yes') and retried['applied']
                assert not retried.get('apply_error')
                if regressions is True:
                    assert read_json(system.root / 'settings.json')['daily_target'] == 18
                assert system.browser.clicks == [] and not deliveries
                return
            assert questions.read_q(paths, ids['choice'])['answer'] == 'Remote'
            assert questions.read_q(paths, ids['draft'])['answer'] == 'Confirmed'
            note = questions.read_q(paths, ids['note'])
            assert note['answer'] is None and note['needs_reading'] is True
            assert questions.read_q(paths, ids['unmarked'])['status'] == 'open'
            flagged = next(box for box in system.review('ready-role')['boxes'] if box['name'] == 'Why this role?')
            assert flagged['state'] == 'approved' and flagged['approved_by'] == 'web'
            assert any(message.get('posting_id') == 'ready-role' and message.get('field_name') == 'Why this role?' and
                       message.get('text') == 'Please double-check the example.' for message in system.messages())
            assert read_json(system.root / 'settings.json')['daily_target'] == 16
            assert len(deliveries) == 1 and deliveries[0][0] == 'apply-request'
            assert deliveries[0][1]['intent'] == 'fill'
            assert system.browser.clicks == []
        finally:
            process.terminate()
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5)
            server.shutdown(); server.server_close(); thread.join()
