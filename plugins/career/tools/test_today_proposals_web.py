"""Explicit preview preparation through the shipped client and real HTTP routes."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
from contextlib import contextmanager
import hashlib
from http.server import ThreadingHTTPServer
import json
import subprocess
import threading
import time
from urllib.parse import quote

import pytest
import questions
import serve
import yaml

from current_requests import CurrentRequests
from runtime import read_json, write_json
from test_form_reader import reader
from test_onboarding_web import SetupUI
from test_proposals import observed, options
from test_workflow import seed, system


@contextmanager
def allow_fixture_downloads(reader, browser_dependencies, tmp_path):
    downloads = tmp_path / 'downloads'; downloads.mkdir()
    command = tmp_path / 'allow-downloads.mjs'
    command.write_text('''import {pathToFileURL} from 'node:url';
      const [pkg,endpoint,target,directory]=process.argv.slice(2);
      const {CDPBridge}=await import(pathToFileURL(pkg+'/dist/src/browser/cdp.js').href);
      const tabs=await (await fetch(endpoint+'/json/list')).json();
      const tab=tabs.find(tab=>tab.id===target);if(!tab)throw Error('Missing fixture target');
      const bridge=new CDPBridge();await bridge.connect({cdpEndpoint:tab.webSocketDebuggerUrl});
      await bridge.send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:directory});
      console.log('ready');process.stdin.resume();await new Promise(resolve=>process.stdin.on('end',resolve));
      await bridge.close();
      process.stdin.destroy();
    ''')
    process = subprocess.Popen(['node', str(command), browser_dependencies['opencli'], reader.env['CAREER_FIXTURE_CDP'],
        reader.env['CAREER_FIXTURE_TARGET'], str(downloads)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline().strip() == 'ready'
        yield downloads
    finally:
        process.stdin.close()
        try: process.wait(timeout=10)
        except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5)
        process.stdout.close(); process.stderr.close()


class TodayUI(SetupUI):
    def __init__(self, browser, origin):
        self.browser = browser
        browser.command('open', origin + '/web/#/jobs')
        self.eval("localStorage.setItem('careerapp.token','synthetic-setup-token');location.reload();true")
        self.wait("['fresh','fresh-two','unselected'].every(id=>document.querySelector('[data-job-select='+id+']'))")
        self.eval("['fresh','fresh-two','unselected'].forEach(id=>document.querySelector('[data-job-select='+id+']').click());true")
        self.wait("!!document.querySelector('.today-propose:not(:disabled)')")


@pytest.mark.parametrize('outcome', ['proposed', 'missing-template', 'missing-fact'])
def test_today_prepares_only_selected_plans_and_requires_a_separate_personal_tap(reader, system, outcome, browser_dependencies, tmp_path):
    if outcome == 'proposed':
        from PIL import Image, ImageDraw
        page = Image.new('RGB', (500, 300), 'white')
        ImageDraw.Draw(page).text((20, 20), 'Synthetic CV: confirmed engineering work.', fill='black')
        selected_pdf = system.root / 'CV & portfolio #1.pdf'
        page.save(selected_pdf, 'PDF')
        options(system, resume_pdf=str(selected_pdf))
    if outcome != 'missing-template': observed(system)
    else: seed(system, 'fresh')
    if outcome == 'missing-fact':
        profile = yaml.safe_load((system.root / 'profile.yml').read_text())
        profile['standard_answers'].pop('Start date')
        (system.root / 'profile.yml').write_text(yaml.safe_dump(profile))
    seed(system, 'fresh-two'); seed(system, 'unselected')
    options(system, review_mode='one_tap')
    system.dispatch('batch', operation='set', items=[dict(id=pid, why='Fixture match')
        for pid in ('fresh', 'fresh-two', 'unselected')])
    # Public dispatch selects this adapter's posting context without browser IO.
    before_browser = deepcopy({key: value for key, value in vars(system.browser).items() if key != 'posting_id'})
    deliveries = []
    def deliver(event, payload, *, current_request_id):
        deliveries.append(CurrentRequests(system.root).read(current_request_id))
        return dict(ok=True, state='queued')
    class Handler(serve.Handler):
        token = 'synthetic-setup-token'
        files_root = system.root
        action_dispatcher = staticmethod(deliver)
        def log_message(self, *args): pass
    Handler.store = serve.Store(system.root / 'data/postings', system.root / 'data/applications')
    Handler.store._workflow = system
    Handler.qpaths = questions.Paths(questions=system.root / 'data/questions', postings=Handler.store.dir,
        profile=system.root / 'profile.yml', applications=Handler.store.applications)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        ui = TodayUI(reader, f'http://127.0.0.1:{server.server_port}')
        assert not any((system.adir(pid) / 'plan.json').exists() for pid in ('fresh', 'fresh-two', 'unselected'))
        assert not deliveries and not (system.root / '.private/current-requests').exists()
        ui.click('[data-job-select=unselected]')
        ui.wait("document.querySelector('.today-apply')?.textContent==='Apply to 2' && !document.querySelector('.today-apply').disabled")
        ui.click('.today-propose')
        ui.wait("document.querySelector('.today-selection')?.textContent.includes('fresh-two:') && !document.querySelector('.today-apply').disabled")
        assert not (system.adir('unselected') / 'plan.json').exists()
        assert {key: value for key, value in vars(system.browser).items() if key != 'posting_id'} == before_browser
        assert not deliveries and not (system.root / '.private/current-requests').exists()
        for pid in ('fresh', 'fresh-two'):
            plan = read_json(system.adir(pid) / 'plan.json')
            assert plan['state'] == ('proposed' if outcome == 'proposed' else 'needs_preview'), plan
            assert system.record(pid)['status'] == 'new' and not system.fill(pid)
        if outcome == 'proposed':
            ui.wait("document.querySelectorAll('.today-plan').length===2")
            plans = [read_json(system.adir(pid) / 'plan.json')['approved_content'] for pid in ('fresh', 'fresh-two')]
            for index, plan in enumerate(plans):
                shown = ui.eval(f"[...document.querySelectorAll('.today-plan')][{index}].textContent")
                assert plan['url'] in shown and plan['submission_terms'] in shown
                assert ui.eval(f"[...document.querySelectorAll('.today-plan')][{index}].querySelectorAll('.today-answer').length") == len(plan['rows'])
                for row in plan['rows']:
                    assert row['name'] in shown
                    assert (row.get('upload_name') if row['type'] == 'file' else row['value']) in shown
            assert not ui.eval("document.querySelector('.today-plans').textContent.includes('approved_content')")
            assert str(system.root) not in ui.eval("document.querySelector('.today-plans').textContent")
            upload = next(row for row in plans[0]['rows'] if row.get('file_link'))
            artifact = system.root / 'data' / upload['file_link']
            expected = hashlib.sha256(artifact.read_bytes()).hexdigest()
            assert expected == upload['upload_sha256']
            url = '/web/api/files/' + '/'.join(quote(part,safe='') for part in upload['file_link'].split('/'))
            assert ui.eval('(async()=> (await fetch('+json.dumps(url)+')).status)()') == 401
            # Observe the real authenticated blob without fetching its URL, which
            # the page's connect-src policy deliberately excludes.
            ui.eval('''window.fixtureFileBlobs=new Map();
              const create=URL.createObjectURL.bind(URL);
              URL.createObjectURL=blob=>{const url=create(blob);window.fixtureFileBlobs.set(url,blob);return url;};true''')
            ui.click('.today-plan .mat button[aria-expanded]')
            ui.wait("document.querySelector('.today-plan .preview iframe')?.src.startsWith('blob:')")
            preview = ui.eval('''(async()=>{const url=document.querySelector('.today-plan .preview iframe').src;
              const blob=window.fixtureFileBlobs.get(url),bytes=await blob.arrayBuffer();
              const digest=await crypto.subtle.digest('SHA-256',bytes);
              return {url,type:blob.type,sha256:Array.from(new Uint8Array(digest)).map(v=>v.toString(16).padStart(2,'0')).join('')};})()''')
            assert preview['url'].startswith('blob:') and preview['type'] == 'application/pdf' and preview['sha256'] == expected
            with allow_fixture_downloads(reader, browser_dependencies, tmp_path) as downloads:
                try: reader.command('click', '.today-plan:first-of-type .mat button[aria-label^="Download "]')
                except subprocess.CalledProcessError as error: raise AssertionError(error.stdout + error.stderr) from error
                downloaded = downloads / upload['upload_name']
                deadline = time.monotonic() + 10
                while not downloaded.exists() and time.monotonic() < deadline: time.sleep(.025)
                assert downloaded.is_file() and hashlib.sha256(downloaded.read_bytes()).hexdigest() == expected
            assert not deliveries and not (system.root / '.private/current-requests').exists()
            # A legacy or unavailable preview never turns its absolute value into a link.
            saved_plan = read_json(system.adir('fresh') / 'plan.json')
            no_link = deepcopy(saved_plan)
            next(row for row in no_link['approved_content']['rows'] if row['type'] == 'file')['file_link'] = None
            write_json(system.adir('fresh') / 'plan.json', no_link)
            ui.click('[data-select-application=fresh-two]')
            ui.wait("document.querySelectorAll('.today-plan').length===1 && document.querySelector('.today-plan').textContent.includes('File preview unavailable')")
            assert not ui.eval("!!document.querySelector('.today-plan .mat')")
            assert upload['upload_name'] in ui.eval("document.querySelector('.today-plan').textContent")
            assert str(system.root) not in ui.eval("document.querySelector('.today-plan').textContent")
            assert not ui.eval("[...document.querySelectorAll('.today-plan a')].some(a=>a.getAttribute('href').includes('/files/') || a.getAttribute('href').startsWith('file:'))")
            write_json(system.adir('fresh') / 'plan.json', saved_plan)
            ui.click('[data-select-application=fresh-two]')
            ui.wait("document.querySelectorAll('.today-plan').length===2 && !!document.querySelector('.today-plan .mat')")
            assert ui.eval("document.querySelector('.today-apply').textContent") == 'Apply and submit 2 as previewed'
            assert not ui.eval("!!document.querySelector('.today-propose')")
            ui.click('.today-apply')
            ui.wait("!!document.querySelector('.request-status')")
            assert len(deliveries) == 1 and deliveries[0]['intent'] == 'apply' and deliveries[0]['by'] == 'web'
            assert list(deliveries[0]['applications']) == ['fresh', 'fresh-two']
        else:
            assert ui.eval("document.querySelector('.today-selection').textContent.includes('guided two-tap application first')")
            assert not ui.eval("document.querySelectorAll('.today-plans pre').length")
            assert ui.eval("document.querySelector('.today-apply').textContent") == 'Apply to 2'
        assert not system.browser.clicks
    finally:
        reader.command('open', 'about:blank')
        server.shutdown(); server.server_close(); thread.join()
