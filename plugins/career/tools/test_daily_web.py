"""Shipped client, real tap routes and ledger, synthetic coordinator delivery only."""
if __package__:
    from . import environment
else:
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
from test_daily import filled
from test_workflow import seed, system
from runtime import read_json, write_json
from current_requests import CurrentRequests
from workflow import digest


@pytest.mark.parametrize('mode', ['approve', 'stale', 'single', 'apply', 'apply-phone', 'apply-one-tap', 'apply-no-preview'])
def test_web_daily_preview_and_personal_tap(system, tmp_path, mode):
    chrome = os.environ.get('CAREER_TEST_CHROME') or '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    if not Path(chrome).is_file():
        chrome = shutil.which('google-chrome') or shutil.which('chromium')
    if not chrome or not shutil.which('node'):
        pytest.skip('A disposable Chrome and Node are required for the web fixture')
    seed(system, 'job-two')
    if not mode.startswith('apply'):
        filled(system); filled(system, 'job-two')
        consent = dict(name='I accept the terms', label='I accept the terms', type='checkbox', value='Yes',
                       required=True, options=['Yes', 'No'], human_completed=True, verified=True,
                       disposition='ask', meaning='Acceptance of displayed terms', scope='application', source='person answer', state='pending', flags=[], needs_apply=False)
        fill = system.fill('job-two'); fill['rows'].append(consent)
        fill['submission_terms'] = 'Fixture terms accepted personally in the form.'
        write_json(system.adir('job-two') / 'form_fill.json', fill)
        review = system.review('job-two'); review['boxes'].append(consent); review['fill_digest'] = digest(fill)
        write_json(system.adir('job-two') / 'review.json', review)
        if mode == 'single':
            for box in system.review('job-one')['boxes']:
                if box['state'] != 'approved': system.dispatch('box', 'job-one', name=box['name'], decision='approve')
    if mode in ('apply-one-tap', 'apply-no-preview'):
        write_json(system.root / 'settings.json', {**read_json(system.root / 'settings.json'), 'review_mode': 'one_tap'})
        if mode == 'apply-one-tap':
            content = system.approval_content(dict(url=system.record('job-one')['url'], complete=True,
                rows=[dict(name='Email', type='email', value='person@example.org')], submission_terms='Exact proposed fixture terms'))
            write_json(system.adir('job-one') / 'plan.json', dict(approved_content=content,
                material_digest=system.material_digest(system.record('job-one'))))
    system.dispatch('batch', operation='set', items=[dict(id=pid, why='Fixture review') for pid in ('job-one', 'job-two')])
    store = serve.Store(system.root / 'data/postings', system.root / 'data/applications'); store._workflow = system
    requests = []
    def dispatch(event, payload, *, current_request_id):
        request = CurrentRequests(system.root).read(current_request_id)
        assert event == ('apply-request' if mode.startswith('apply') else 'submit-request')
        assert payload['ids'] == list(request['applications'])
        if request['intent'] == 'submit':
            for pid in payload['ids']: CurrentRequests(system.root).validate(system, current_request_id, pid)
        requests.append(request)
        return dict(ok=True, state='queued')
    class Handler(serve.Handler):
        token = 'synthetic-web-token'
        files_root = system.root
        deliver = False
        def log_message(self, *args):
            pass
        action_dispatcher = staticmethod(dispatch)
    Handler.store = store
    Handler.qpaths = questions.Paths(questions=system.root / 'data/questions', postings=store.dir,
                                    profile=system.root / 'profile.yml', applications=store.applications)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    profile = tmp_path / 'headless-profile'
    env = dict(os.environ, HOME=str(REAL_HOME), TMPDIR=str(tmp_path))
    args = [chrome, '--headless=new', '--use-mock-keychain', '--password-store=basic', '--no-first-run',
            '--disable-background-networking', '--disable-extensions', '--disable-sync', '--disable-component-update',
            '--disable-breakpad', '--disable-crash-reporter', '--metrics-recording-only', '--remote-debugging-port=0',
            '--user-data-dir=' + str(profile), '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
            '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=127.0.0.1', 'about:blank']
    with (tmp_path / 'chrome.log').open('w') as log:
        process = subprocess.Popen(args, env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 20
            while True:
                assert process.poll() is None and time.monotonic() < deadline, 'Headless fixture failed to start'
                try:
                    lines = (profile / 'DevToolsActivePort').read_text().splitlines()
                    if len(lines) >= 2 and lines[0].isdigit():
                        port = lines[0]
                        break
                except OSError:
                    pass
                time.sleep(.025)
            result = subprocess.run(['node', str(Path(__file__).parent / 'testing/daily_web.mjs'),
                'http://127.0.0.1:' + port, f'http://127.0.0.1:{server.server_port}', mode],
                text=True, capture_output=True, timeout=45)
            assert result.returncode == 0, result.stderr + result.stdout
            assert json.loads(result.stdout)['ok']
            if mode == 'stale':
                assert not requests
            else:
                assert len(requests) == 1 and requests[0]['by'] == ('phone' if mode == 'apply-phone' else 'web')
                assert list(requests[0]['applications']) == (['job-one'] if mode.startswith('apply') or mode == 'single' else ['job-one', 'job-two'])
                assert requests[0]['intent'] == ('apply' if mode in ('apply-one-tap', 'apply-no-preview') else 'fill' if mode.startswith('apply') else 'submit')
            if not mode.startswith('apply'):
                assert bool(system.record('job-one')['ruling'].get('submit_digest')) == (mode in ('approve', 'single'))
                assert bool(system.record('job-two')['ruling'].get('submit_digest')) == (mode == 'approve')
            else:
                assert system.record('job-one')['status'] == 'approved' and system.record('job-two')['status'] == 'new'
            assert not system.browser.clicks
        finally:
            process.terminate(); process.wait(timeout=10)
            server.shutdown(); server.server_close(); thread.join()
