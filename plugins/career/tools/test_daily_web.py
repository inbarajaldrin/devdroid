"""Real daily preview in headless Chrome with a synthetic coordinator dispatch boundary."""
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
from runtime import Refused, write_json
from workflow import digest


@pytest.mark.parametrize('mode', ['approve', 'stale'])
def test_web_daily_preview_and_personal_tap(system, tmp_path, mode):
    chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    if not Path(chrome).is_file():
        chrome = shutil.which('google-chrome') or shutil.which('chromium')
    if not chrome or not shutil.which('node'):
        pytest.skip('A disposable Chrome and Node are required for the web fixture')
    filled(system); seed(system, 'job-two'); filled(system, 'job-two')
    consent = dict(name='I accept the terms', label='I accept the terms', type='checkbox', value='Yes',
                   required=True, options=['Yes', 'No'], human_completed=True, verified=True,
                   source='person answer', state='pending', flags=[], needs_apply=False)
    fill = system.fill('job-two'); fill['rows'].append(consent)
    fill['submission_terms'] = 'Fixture terms accepted personally in the form.'
    write_json(system.adir('job-two') / 'form_fill.json', fill)
    review = system.review('job-two'); review['boxes'].append(consent); review['fill_digest'] = digest(fill)
    write_json(system.adir('job-two') / 'review.json', review)
    system.dispatch('batch', operation='set', items=[dict(id=pid, why='Fixture review') for pid in ('job-one', 'job-two')])
    store = serve.Store(system.root / 'data/postings', system.root / 'data/applications'); store._workflow = system
    requests = []
    class Handler(serve.Handler):
        token = 'synthetic-web-token'
        files_root = system.root
        deliver = False
        def log_message(self, *args):
            pass
        def _api_post(self):
            if self.path != '/daily/submit':
                return super()._api_post()
            if not self._authed():
                return
            # The parent owns current-request dispatch. This boundary checks the UI's
            # exact displayed evidence using production daily validation, with no worker wake.
            body = self._read_body(); requests.append(body)
            import daily
            try:
                accepted = daily.approve(system, body['items'], body['batch_digest'], body['by'])
                return self._json(202, dict(request_id='synthetic-request',
                    applications=[dict(id=pid, state='queued') for pid in accepted['approved']], state='queued'))
            except Refused as error:
                return self._json(409, dict(error=str(error), code=error.code))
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
            assert len(requests) == 1 and requests[0]['by'] == 'web'
            assert [item['id'] for item in requests[0]['items']] == ['job-one', 'job-two']
            assert all(item['seen'] for item in requests[0]['items']) and requests[0]['batch_digest']
            assert bool(system.record('job-one')['ruling'].get('submit_digest')) == (mode == 'approve')
            assert bool(system.record('job-two')['ruling'].get('submit_digest')) == (mode == 'approve')
            assert not system.browser.clicks
        finally:
            process.terminate(); process.wait(timeout=10)
            server.shutdown(); server.server_close(); thread.join()
