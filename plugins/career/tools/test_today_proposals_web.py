"""Explicit preview preparation through the shipped client and real HTTP routes."""
if __package__:
    from . import environment
else:
    import environment

from copy import deepcopy
from http.server import ThreadingHTTPServer
import json
import threading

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


class TodayUI(SetupUI):
    def __init__(self, browser, origin):
        self.browser = browser
        browser.command('open', origin + '/web/#/today')
        self.eval("localStorage.setItem('careerapp.token','synthetic-setup-token');location.reload();true")
        self.wait("!!document.querySelector('.today-propose:not(:disabled)')")


@pytest.mark.parametrize('outcome', ['proposed', 'missing-template', 'missing-fact'])
def test_today_prepares_only_selected_plans_and_requires_a_separate_personal_tap(reader, system, outcome):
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
        ui.click('[data-select-application=unselected]')
        ui.wait("document.querySelector('.today-apply')?.textContent.includes('2 selected') && !document.querySelector('.today-apply').disabled")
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
            ui.wait("document.querySelectorAll('.today-plans pre').length===2")
            content = ui.eval("[...document.querySelectorAll('.today-plans pre')].map(node=>JSON.parse(node.textContent))")
            assert content == [read_json(system.adir(pid) / 'plan.json')['approved_content'] for pid in ('fresh', 'fresh-two')]
            assert 'person@example.org' in json.dumps(content)
            assert ui.eval("document.querySelector('.today-apply').textContent") == 'Apply and submit 2 as previewed'
            assert not ui.eval("!!document.querySelector('.today-propose')")
            ui.click('.today-apply')
            ui.wait("!!document.querySelector('.request-status')")
            assert len(deliveries) == 1 and deliveries[0]['intent'] == 'apply' and deliveries[0]['by'] == 'web'
            assert list(deliveries[0]['applications']) == ['fresh', 'fresh-two']
        else:
            assert ui.eval("document.querySelector('.today-selection').textContent.includes('guided two-tap application first')")
            assert not ui.eval("document.querySelectorAll('.today-plans pre').length")
            assert ui.eval("document.querySelector('.today-apply').textContent") == 'Apply to 2 selected applications'
        assert not system.browser.clicks
    finally:
        reader.command('open', 'about:blank')
        server.shutdown(); server.server_close(); thread.join()
