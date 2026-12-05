"""Bounded dismiss actions on owned observations and real disposable Chrome."""
import environment

from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from dismiss_controls import dismiss, observer_source
from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from test_form_reader import reader
from test_workflow import make_system


FIXTURES = Path(__file__).with_name('fixtures') / 'dismiss-controls'


def captured():
    return dict(version=1, id='explicit-policy', url='https://fixture.invalid/application',
        surface=dict(selector='#surface', tag='div', role='', text='Known surface Dismiss', visible=True),
        control=dict(selector='#dismiss', tag='button', type='button', name='Dismiss', visible_name='Dismiss',
            accessible_name='Dismiss', enabled=True, non_submitting=True, evidence='Reviewed source/hash + explicit fixture policy'),
        completion=dict(visible=False, timeout_seconds=.03))


class Observations:
    """A boundary fixture; native safety validation remains the production method."""
    _safe = staticmethod(OpenCLIBrowser._safe)

    def __init__(self, *, lost=False, closes=True, denied=False):
        self.action = captured()
        self.state = dict(account='fixture', site='fixture', context='owned', handle='owned', tab='owned-tab', origin=self.action['url'])
        self.visible, self.lost, self.closes, self.denied = True, lost, closes, denied
        self.clicks, self.grants = 0, 0

    def timing(self, key):
        assert key == 'poll_seconds'
        return .001

    def authorize_write(self):
        self.grants += 1
        if self.denied:raise Refused('BROWSER_CONTEXT', 'Fixture site grant denied')

    def _raw_read(self):
        return dict(url=self.action['url'], ready=True, fields=[], safety_fields=[], unreadable=[],
            blocked=self.visible, blocking_surfaces=['#surface'] if self.visible else [],
            dismiss_controls=[deepcopy(self.action)] if self.visible else [])

    def _command(self, operation, *arguments):
        if operation == 'eval':
            return dict(surface=deepcopy(self.action['surface']) if self.visible else None,
                control=dict(self.action['control'], visible=True, contained=True) if self.visible else None,
                fields=[], other_blocking=False, blocking_matches=self.visible)
        assert operation == 'click' and arguments == ('#dismiss',)
        self.clicks += 1
        if self.closes:self.visible = False
        if self.lost:raise Refused('FIXTURE_LOST_REPLY', 'The one fixture reply was lost')


@pytest.mark.parametrize('change', ['unproven', 'anchor', 'submit', 'password', 'accessible-auth', 'empty-evidence', 'rooted', 'no-completion', 'infinite-timeout'])
def test_unproven_or_unsupported_action_never_reaches_a_write(change):
    browser = Observations()
    action = deepcopy(browser.action)
    if change == 'unproven':action['control']['non_submitting'] = False
    elif change == 'anchor':action['control']['tag'] = 'a'
    elif change == 'submit':action['control']['type'] = 'submit'
    elif change == 'password':action['control']['name'] = 'Password'
    elif change == 'accessible-auth':action['control']['accessible_name'] = 'Authentication code'
    elif change == 'empty-evidence':action['control']['evidence'] = ' '
    elif change == 'rooted':action['surface']['selector'] = {'roots': [], 'selector': '#surface'}
    elif change == 'no-completion':action['completion']['visible'] = True
    else:action['completion']['timeout_seconds'] = float('inf')
    with pytest.raises(Refused):dismiss(browser, action)
    assert browser.clicks == 0 and browser.grants == 0


def test_lost_receipt_completes_only_from_hidden_observation_without_state_mutation_or_replay():
    browser = Observations(lost=True)
    state, action = deepcopy(browser.state), deepcopy(browser.action)
    result = dismiss(browser, action)
    assert result['state'] == 'dismissed' and result['click_receipt_lost']
    assert browser.clicks == 1 and browser.state == state and action == browser.action
    assert dismiss(browser, action)['state'] == 'already-hidden'
    assert browser.clicks == 1


@pytest.mark.parametrize('lost', [False, True])
def test_unresolved_effect_never_repeats_the_click(lost):
    browser = Observations(lost=lost, closes=False)
    with pytest.raises(Refused) as error:dismiss(browser, browser.action)
    assert error.value.code == 'DISMISS_OUTCOME_UNCERTAIN' and browser.clicks == 1
    assert error.value.dismiss_click_attempted is True


def test_denied_grant_refuses_before_click():
    browser = Observations(denied=True)
    with pytest.raises(Refused) as error:dismiss(browser, browser.action)
    assert error.value.code == 'BROWSER_CONTEXT' and browser.clicks == 0
    assert error.value.dismiss_click_attempted is False


@pytest.mark.parametrize('hidden', [False, True])
def test_pending_reconciliation_observes_hidden_or_holds_without_grant_or_click(hidden):
    browser = Observations(denied=True)
    action = deepcopy(browser.action)
    browser.visible = not hidden
    browser.action['control']['visible_name'] = 'Changed after the captured intent'
    if hidden:
        assert dismiss(browser, action, allow_click=False)['state'] == 'already-hidden'
    else:
        with pytest.raises(Refused) as error:dismiss(browser, action, allow_click=False)
        assert error.value.code == 'DISMISS_OUTCOME_UNCERTAIN'
        assert error.value.dismiss_click_attempted is False
    assert browser.grants == 0 and browser.clicks == 0


@pytest.mark.parametrize('allowance', [None, 0, 1, 'False'])
def test_readonly_reconciliation_flag_cannot_be_a_truthy_string_or_number(allowance):
    browser = Observations()
    with pytest.raises(Refused) as error:dismiss(browser, browser.action, allow_click=allowance)
    assert error.value.code == 'DISMISS_CONTRACT' and browser.grants == 0 and browser.clicks == 0


@pytest.fixture
def native(tmp_path, monkeypatch, reader):
    home = tmp_path / 'adapter-home'
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    root = tmp_path / 'workspace'
    root.mkdir()
    owner = make_system(root)
    entry = tmp_path / 'sign-in.mjs'
    entry.write_text('// Owned fixture context receipts are supplied by the process boundary.')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    directory = home / '.opencli/clis/dismiss-fixture'
    directory.mkdir(parents=True)
    calls = []

    def install(surface, *, extra='', fields='', proven=True, surface_selector='#surface', denied=False, timeout=2):
        html = (FIXTURES / 'banner.html').read_text().replace('__SURFACE__', surface).replace('__EXTRA__', extra).replace('__FIELDS__', fields)
        reader(html)
        source = ((FIXTURES / 'reader.js').read_text().replace('__OBSERVER__', observer_source())
            .replace('__SURFACE_SELECTOR__', json.dumps(surface_selector)).replace('__PROVEN__', json.dumps(proven))
            .replace('__EVIDENCE__', json.dumps('Fixture reviewed bounded handler SHA256 ' + hashlib.sha256(surface.encode()).hexdigest()))
            .replace('__TIMEOUT__', json.dumps(timeout)))
        (directory / 'reader.js').write_text(source)
        write_json(directory / 'career.json', dict(version=1, site='dismiss-fixture', platform=dict(version=1,
            commands={}, reader=dict(path='reader.js', sha256=hashlib.sha256(source.encode()).hexdigest()))))
        settings = read_json(root / 'settings.json')
        settings.update(live_browser_writes=None, notifications='Disabled')
        settings.setdefault('timing', {})['poll_seconds'] = .01
        write_json(root / 'settings.json', settings)
        record = owner.record('job-one')
        record.update(adapter='dismiss-fixture', url=reader.url)
        owner.save(record)
        calls.clear()
        def run(argv):
            calls.append(argv)
            raw = reader.runner(argv)
            if denied and '--action' in argv and argv[argv.index('--action') + 1] == 'fill':
                receipt = json.loads(raw);receipt['data']['granted'] = False
                return json.dumps(receipt)
            return raw
        browser = OpenCLIBrowser(settings, root=root, runner=run)
        browser.state = dict(account=settings['account'], site='dismiss-fixture', context='fixture-context',
            handle='owned-reader', tab=reader.env['CAREER_FIXTURE_TARGET'], origin=reader.url, posting_id='job-one')
        page = browser._raw_read()
        return browser, page['dismiss_controls'][0]
    install.reader, install.calls, install.root = reader, calls, root
    return install


def button(*, tag='div', role='', label='Deny', hide=False, button_type='button'):
    close = "document.querySelector('#surface').hidden=true" if hide else "document.querySelector('#surface').remove()"
    return ('<' + tag + ' id="surface"' + (' open' if tag == 'dialog' else '') +
            (' role="' + role + '" aria-modal="true"' if role else '') + '>Known surface '
            '<button id="dismiss" type="' + button_type + '" onclick="' + close + ';window.dismissals++">' + label + '</button></' + tag + '>')


def test_four_native_surfaces_dismiss_with_one_stock_click_each_and_no_submit(native):
    variants = [(button(), '#surface'), (button(tag='dialog', role='dialog', label='Decline all', hide=True), 'dialog[role=dialog]'),
        ('<section id="surface">Known surface <input id="dismiss" type="button" value="Use essential" onclick="document.querySelector(\'#surface\').remove();window.dismissals++"></section>', '#surface'),
        (button(role='alertdialog', label='Close preferences', hide=True), '#surface')]
    for html, selector in variants:
        browser, action = native(html, surface_selector=selector)
        state = deepcopy(browser.state)
        assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [0, 0]
        result = dismiss(browser, action)
        assert result['ok'] and result['state'] == 'dismissed'
        assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [1, 0]
        assert browser.state == state
        assert len([call for call in native.calls if 'click' in call]) == 1
        assert dismiss(browser, action)['state'] == 'already-hidden'
        assert len([call for call in native.calls if 'click' in call]) == 1
        assert not native.reader.posts and not (native.root / '.private/current-requests').exists()


def test_native_challenge_credentials_unreadable_unproven_changed_wrong_surface_and_denial_do_not_click(native):
    cases = ['challenge', 'credential', 'outside-credential', 'unknown', 'unproven', 'changed', 'wrong-surface', 'other-dialog', 'other-alertdialog', 'denied', 'submit-type', 'anchor', 'credential-control', 'accessible-auth']
    for case in cases:
        options = {}
        if case == 'challenge':options['extra'] = '<h2>Verify you are human</h2>'
        elif case == 'credential':options['fields'] = '<label>Password<input type="password"></label>'
        elif case == 'outside-credential':options['extra'] = '<label>Password<input type="password"></label>'
        elif case == 'unknown':options['fields'] = '<div contenteditable="true" role="textbox" aria-label="Unknown control"></div>'
        elif case == 'unproven':options['proven'] = False
        elif case == 'wrong-surface':options.update(extra='<aside id="other">Different surface</aside>', surface_selector='#other')
        elif case == 'other-dialog':options['extra'] = '<dialog open aria-modal="true">Unrelated blocking dialog</dialog>'
        elif case == 'other-alertdialog':options['extra'] = '<div role="alertdialog">Unrelated blocking alert</div>'
        elif case == 'denied':options['denied'] = True
        html = button(button_type='submit') if case == 'submit-type' else button()
        if case == 'anchor':html = '<div id="surface">Known surface <a id="dismiss" href="#">Deny</a></div>'
        if case == 'credential-control':html = '<div id="surface">Known surface <input id="dismiss" type="password" aria-label="Password" value="fixture-private-value"></div>'
        if case == 'accessible-auth':html = html.replace('id="dismiss"', 'id="dismiss" aria-label="Authentication code"')
        browser, action = native(html, **options)
        assert 'fixture-private-value' not in json.dumps(action)
        if case == 'changed':native.reader.command('eval', "document.querySelector('#dismiss').textContent='Changed control'")
        with pytest.raises(Refused):dismiss(browser, action)
        assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [0, 0], case
        assert not [call for call in native.calls if 'click' in call], case
        assert not native.reader.posts


def test_native_lost_click_reply_is_resolved_by_observation_without_a_second_click(native):
    browser, action = native(button())
    original = browser.runner
    def run(argv):
        raw = original(argv)
        if 'click' in argv:raise Refused('FIXTURE_LOST_REPLY', 'Lost response after the native click')
        return raw
    browser.runner = run
    result = dismiss(browser, action)
    assert result['state'] == 'dismissed' and result['click_receipt_lost']
    assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [1, 0]
    assert len([call for call in native.calls if 'click' in call]) == 1
    assert not native.reader.posts


def test_native_pending_reconciliation_never_clicks_visible_or_already_hidden_surface(native):
    browser, action = native(button(), denied=True)
    with pytest.raises(Refused) as error:dismiss(browser, action, allow_click=False)
    assert error.value.code == 'DISMISS_OUTCOME_UNCERTAIN'
    assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [0, 0]
    # Simulate the captured prior click completing independently of reconciliation.
    native.reader.command('click', '#dismiss')
    assert dismiss(browser, action, allow_click=False)['state'] == 'already-hidden'
    assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [1, 0]
    assert not [call for call in native.calls if 'click' in call or '--action' in call]
    assert not native.reader.posts


def test_native_exception_phase_distinguishes_denied_grant_from_nonclosing_click(native):
    browser, action = native(button(), denied=True)
    with pytest.raises(Refused) as denied:dismiss(browser, action)
    assert denied.value.dismiss_click_attempted is False
    assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [0, 0]
    assert not [call for call in native.calls if 'click' in call]
    html = button().replace("document.querySelector('#surface').remove();window.dismissals++", 'window.dismissals++')
    browser, action = native(html, timeout=.01)
    with pytest.raises(Refused) as attempted:dismiss(browser, action)
    assert attempted.value.code == 'DISMISS_OUTCOME_UNCERTAIN'
    assert attempted.value.dismiss_click_attempted is True
    assert native.reader.command('eval', '[window.dismissals,window.finalClicks]') == [1, 0]
    assert len([call for call in native.calls if 'click' in call]) == 1
    assert not native.reader.posts
