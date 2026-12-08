"""Visible setup uses the shipped client and actual onboarding HTTP entrances."""
if __package__:
    from . import environment
else:
    import environment

import json
import os
import subprocess
from http.server import ThreadingHTTPServer
import threading
import time

import pytest
import yaml

import onboarding
import serve
import questions
from runtime import read_json
from test_form_reader import reader
from test_onboarding import values


@pytest.fixture
def setup_server(tmp_path):
    root = tmp_path / 'career'; root.mkdir()
    (root / 'fixture-cv.txt').write_text('Confirmed fixture CV material.\n')
    deliveries = []
    class Handler(serve.Handler):
        token = 'synthetic-setup-token'
        files_root = root
        store = serve.Store(root / 'data/postings', root / 'data/applications')
        qpaths = questions.Paths(questions=root / 'data/questions', postings=root / 'data/postings',
            profile=root / 'profile.yml', applications=root / 'data/applications')
        action_dispatcher = staticmethod(lambda *args, **kwargs: deliveries.append((args, kwargs)) or dict(ok=True, state='queued'))
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    yield root, 'http://127.0.0.1:' + str(server.server_port), deliveries
    server.shutdown(); server.server_close(); thread.join()


class SetupUI:
    def __init__(self, browser, origin):
        self.browser = browser
        browser.command('open', origin + '/web/#/setup')
        self.eval("localStorage.setItem('careerapp.token','synthetic-setup-token');location.reload();true")
        self.wait("!!document.querySelector('[data-setup-step]')")

    def eval(self, script): return self.browser.command('eval', script)

    def wait(self, expression):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            if self.eval(expression): return
            time.sleep(.025)
        raise AssertionError([expression, self.eval('document.body.innerText.slice(0,6000)')])

    def set_fields(self, answers):
        script = '''for (const [name,value] of Object.entries(ANSWERS)) {
          const input=[...document.querySelectorAll('[data-setup-field]')].find(input=>input.dataset.setupField===name);
          if (!input) throw Error('No setup field: '+name);
          input.value=input.dataset.setupType==='texts' ? value.join('\\n') : typeof value==='object' ? JSON.stringify(value) : String(value);
          input.dispatchEvent(new Event('input',{bubbles:true}));
          input.dispatchEvent(new Event('change',{bubbles:true}));
        } true'''.replace('ANSWERS', json.dumps(answers))
        self.eval(script)

    def click(self, selector):
        self.eval('document.querySelector(' + json.dumps(selector) + ').click();true')

    def answer(self, step, answers, next_step):
        self.wait('document.querySelector("[data-setup-step]")?.dataset.setupStep===' + json.dumps(step))
        self.set_fields(answers); self.click('.setup-save')
        if next_step:
            self.wait('document.querySelector("[data-setup-step]")?.dataset.setupStep===' + json.dumps(next_step))
        else: self.wait("document.querySelector('.setup-revision')?.textContent.toLowerCase().includes('complete')")
        if os.environ.get('CAREER_WEB_PROOF'):
            from pathlib import Path
            proof = Path(os.environ['CAREER_WEB_PROOF']); proof.mkdir(parents=True, exist_ok=True)
            subprocess.run(['node', str(Path(__file__).with_name('testing') / 'capture_web.mjs'),
                self.browser.env['CAREER_FIXTURE_CDP'], self.browser.env['CAREER_FIXTURE_TARGET'],
                str(proof / ('setup-' + str(next_step or 'complete') + '.png'))], check=True)

    def preview(self):
        self.click('.setup-preview'); self.wait("!!document.querySelector('.setup-apply:not(:disabled)')")

    def apply(self):
        self.click('.setup-apply'); self.wait("!!document.querySelector('.setup-applied') && !document.querySelector('.setup-apply')")


def choices(step):
    chosen = values(step)
    if step == 'intake_resume': chosen['resume'] = 'fixture-cv.txt'
    if step in ('tour_job', 'review_policy'):
        for role, choice in chosen['roles'].items():
            choice.pop('effort', None)
            choice['reasoning_effort'] = 'high'
        chosen['roles']['worker']['count'] = chosen.get('workers', 2)
    if step == 'volume': chosen['daily_target'] = None
    return chosen


def test_visible_web_setup_saves_previews_applies_and_explicitly_confirms_roles(reader, setup_server):
    root, origin, deliveries = setup_server
    ui = SetupUI(reader, origin)
    try:
        assert ui.eval("[...document.querySelectorAll('[data-setup-field]')].map(input=>input.dataset.setupField)") == [q['name'] for q in onboarding.plan(root)['questions']]
        assert ui.eval("[...document.querySelectorAll('[data-setup-field]')].every(input=>input.value==='')")
        ui.click('.setup-save')
        ui.wait("document.querySelector('.setup-error').textContent.length>0")
        assert not (root / '.private/onboarding.json').exists()
        steps = ['intake_resume', 'intake_roles', 'intake_companies', 'cv_curation', 'profile', 'voice_claims', 'targets']
        for index, step in enumerate(steps):
            if step == 'profile':
                ui.set_fields({'facts':'{invalid JSON'})
                ui.click('.setup-save')
                ui.wait("document.querySelector('.setup-error').textContent.includes('valid JSON')")
                assert onboarding.plan(root)['next_step'] == 'profile'
            ui.answer(step, choices(step), steps[index + 1] if index + 1 < len(steps) else 'tour_offer')
            # Saving the CV step keeps a copy of the CV; nothing else is applied before Apply.
            assert set(read_json(root / 'settings.json', {})) <= {'resume_source', 'resume', 'resume_pdf'}
        ui.preview()
        text = ui.eval("document.querySelector('.setup-proposal').textContent")
        assert 'profile.yml' in text and 'settings.json' in text and 'Kenya' in text
        assert set(read_json(root / 'settings.json', {})) <= {'resume_source', 'resume', 'resume_pdf'}
        ui.apply()
        settings = read_json(root / 'settings.json')
        assert settings['target_roles'] == ['Engineering']
        assert yaml.safe_load((root / 'profile.yml').read_text())['location']['country'] == 'Kenya'
        assert not settings.get('roles') and not deliveries
        ui.answer('tour_offer', choices('tour_offer'), 'tour_job')
        assert ui.eval("document.querySelector('[data-setup-field=roles]').value") == ''
        invalid = choices('tour_job'); invalid['roles']['reviewer']['confirmed'] = False
        ui.set_fields(invalid); ui.click('.setup-save')
        ui.wait("document.querySelector('.setup-error').textContent.includes('Confirm app')")
        assert not onboarding.plan(root)['role_choices'] and not read_json(root / 'settings.json').get('roles')
        ui.answer('tour_job', choices('tour_job'), 'tour_result')
        ui.preview()
        assert 'Reasoning Effort' in ui.eval("document.querySelector('.setup-choices').textContent")
        assert 'high' in ui.eval("document.querySelector('.setup-choices').textContent")
        ui.apply()
        assert all(role['reasoning_effort'] == 'high' for role in read_json(root / 'settings.json')['roles'].values())
        ui.click('.setup-today'); ui.wait("location.hash==='#/jobs'")
        assert not deliveries and not (root / '.private/current-requests').exists()
        ui.eval("location.hash='#/setup';true")
        ui.answer('tour_result', {'outcome':'skipped', 'application_id':''}, 'continue_setup')
        ui.answer('continue_setup', {'continue':True}, 'sources')
        remaining = ['sources', 'volume', 'review_policy', 'notifications', 'daily_run', 'mail', 'phone']
        for index, step in enumerate(remaining):
            if step == 'review_policy':
                assert ui.eval("document.querySelector('[data-setup-field=workers]').value") == ''
                assert ui.eval("document.querySelector('[data-setup-field=roles]').value") == ''
            ui.answer(step, choices(step), remaining[index + 1] if index + 1 < len(remaining) else None)
        ui.preview()
        assert 'Choose daily stages' in ui.eval("document.querySelector('.setup-pending').textContent")
        ui.apply()
        settings = read_json(root / 'settings.json')
        assert settings['daily_target'] is None and settings['workers'] == 7
        assert settings['notifications'] == 'Disabled' and settings['phone']['choice'] == 'later'
        assert not deliveries and not (root / '.private/current-requests').exists()
        ui.eval("[...document.querySelectorAll('.setup-page summary')].find(summary=>summary.textContent==='Review preferences').click();true")
        revision = onboarding.plan(root)['revision']
        ui.click('.setup-mode')
        ui.wait("document.querySelector('.setup-error').textContent.includes('explicitly')")
        assert onboarding.plan(root)['revision'] == revision
        ui.eval("document.querySelector('[aria-label=\"Requested review mode\"]').value='one_tap';true")
        ui.click('.setup-mode')
        ui.wait("document.querySelector('.setup-page').dataset.revision==='" + str(revision + 1) + "'")
        assert read_json(root / 'settings.json')['review_mode'] == 'one_tap'
        assert ui.eval("document.querySelector('.setup-applied').textContent.toLowerCase().includes('review mode')")
        ui.eval("[...document.querySelectorAll('.setup-page summary')].find(summary=>summary.textContent==='Review preferences').click();true")
        assert ui.eval("document.querySelector('[aria-label=\"Requested learning window\"]').value") == ''
        revision = onboarding.plan(root)['revision']
        ui.eval("document.querySelector('[aria-label=\"Requested learning window\"]').value='6';true")
        ui.click('.setup-window')
        ui.wait("document.querySelector('.setup-page').dataset.revision==='" + str(revision + 1) + "'")
        assert read_json(root / 'settings.json')['learning_window'] == 6
        assert ui.eval("document.querySelector('.setup-applied').textContent.toLowerCase().includes('learning window')")
    finally: reader.command('open', 'about:blank')


def test_setup_refuses_stale_revision_and_changed_resume_proposal(reader, setup_server):
    root, origin, deliveries = setup_server
    ui = SetupUI(reader, origin)
    try:
        ui.set_fields(choices('intake_resume'))
        onboarding.answer(root, 'intake_resume', choices('intake_resume'), expected_revision=0)
        ui.click('.setup-save')
        ui.wait("document.querySelector('.setup-error').textContent.includes('changed')")
        assert onboarding.plan(root)['revision'] == 1 and not (root / 'settings.json').exists()
        ui.click('.setup-reload')
        ui.wait("document.querySelector('[data-setup-step]')?.dataset.setupStep==='intake_roles'")
        ui.answer('intake_roles', choices('intake_roles'), 'intake_companies')
        ui.preview()
        (root / 'fixture-cv.txt').write_text('Changed fixture CV after the preview.\n')
        ui.click('.setup-apply')
        ui.wait("document.querySelector('.setup-error').textContent.includes('changed')")
        assert not (root / 'settings.json').exists() and not (root / 'resume').exists()
        assert not ui.eval("!!document.querySelector('.setup-apply')")
        ui.preview(); ui.apply()
        from pathlib import Path
        assert Path(read_json(root / 'settings.json')['resume']).read_text() == 'Changed fixture CV after the preview.\n'
        assert not deliveries
    finally: reader.command('open', 'about:blank')
