"""Park and exact approved restoration use only public workflow entrances."""
if __package__:
    from . import environment
else:
    import environment
import copy

import pytest

import career
import daily
from runtime import Refused, read_json, write_json
from test_workflow import seed, system
from testing.workflow_fakes import StrictBrowser
from workflow import digest


class Contexts(StrictBrowser):
    """A closed tab loses its fields; each verified open starts its own form."""
    def __init__(self, workflow):
        super().__init__()
        self.workflow = workflow
        self.blank = copy.deepcopy(self.fields)
        self.templates = {}
        self.terms = {}
        self.submitted = []
        self.after_open = None

    def open(self, url, account, site, handle):
        active = read_json(self.workflow.root / 'data/active.json')
        assert active['url'] == url and active['account'] == account and active['proof_site'] == site
        assert active['posting_id'] == handle.removeprefix('career-')
        self.fields = copy.deepcopy(self.templates.get(url, self.blank))
        result = super().open(url, account, site, handle)
        if self.after_open:
            self.after_open()
        return result

    def read(self):
        page = super().read()
        page['submission_terms'] = self.terms.get(self.url, '')
        return page

    def submit(self, name, approved=None):
        pid = read_json(self.workflow.root / 'data/active.json')['posting_id']
        assert self.url == self.workflow.record(pid)['url']
        self.submitted.append(pid)
        return super().submit(name, approved=approved)


def prepare_two(workflow, *, park_last=False):
    workflow.browser = Contexts(workflow)
    seed(workflow, 'job-two')
    rec = workflow.record('job-two'); rec.update(company='Second Company', site='second-login'); workflow.save(rec)
    for index, pid in enumerate(('job-one', 'job-two')):
        workflow.dispatch('pick', pid, decision='approved')
        workflow.dispatch('fill', pid)
        if index == 0 or park_last:
            workflow.dispatch('park', pid)
    return workflow.browser


def approve_two(workflow, *, park_last=False):
    browser = prepare_two(workflow, park_last=park_last)
    shown = daily.preview(workflow, ['job-one', 'job-two'])
    assert daily.approve(workflow, shown['items'], shown['batch_digest'], by='phone')['approved'] == ['job-one', 'job-two']
    return browser


def resume(workflow, pid='job-one'):
    return workflow.dispatch('resume-approved', pid, fill_digest=digest(workflow.fill(pid)), review_digest=digest(workflow.review(pid)))


def artifacts(workflow, pid):
    return {name: (workflow.adir(pid) / name).read_bytes() for name in ('form_fill.json', 'review.json')}


def test_park_preserves_complete_unapproved_ready_artifacts(system):
    system.browser = Contexts(system)
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    saved = artifacts(system, 'job-one')
    rec = system.record('job-one')
    system.dispatch('park', 'job-one')
    assert artifacts(system, 'job-one') == saved and system.record('job-one') == rec
    assert not read_json(system.root / 'data/active.json') and not system.browser.alive
    assert not rec['ruling'].get('submit_digest')


@pytest.mark.parametrize('change', ['incomplete', 'unreviewed', 'approval', 'intent', 'close'])
def test_park_refusals_keep_owned_slot(system, change):
    system.browser = Contexts(system)
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    if change == 'incomplete':
        fill = system.fill('job-one'); fill['complete'] = False; write_json(system.adir('job-one') / 'form_fill.json', fill)
    elif change == 'unreviewed':
        review = system.review('job-one'); review.pop('agent_reviewed_at'); write_json(system.adir('job-one') / 'review.json', review)
    elif change == 'approval':
        shown = daily.preview(system, ['job-one']); daily.approve(system, shown['items'], shown['batch_digest'])
    elif change == 'intent':
        write_json(system.adir('job-one') / 'submit-intent.json', {'attempted_at': '2027-01-01T00:00:00+00:00'})
    else:
        def close():
            raise Refused('CLOSE_UNCERTAIN', 'The fixture cannot verify its tab closed.')
        system.browser.close = close
    slot = read_json(system.root / 'data/active.json')
    saved = artifacts(system, 'job-one')
    with pytest.raises(Refused):
        system.dispatch('park', 'job-one')
    assert read_json(system.root / 'data/active.json') == slot and system.browser.alive
    assert artifacts(system, 'job-one') == saved and not system.browser.clicks


def test_exact_restore_preserves_review_fill_ruling_and_snapshot_bytes(system):
    browser = approve_two(system, park_last=True)
    saved = artifacts(system, 'job-one')
    ruling = system.record('job-one')['ruling']
    shots = {p: p.read_bytes() for p in system.adir('job-one').glob('filled-*.png')}
    tasks = list(system.agents.tasks)
    result = resume(system)
    assert digest(result) == digest(system.review('job-one'))
    assert artifacts(system, 'job-one') == saved and system.record('job-one')['ruling'] == ruling
    assert all(path.read_bytes() == content for path, content in shots.items())
    assert system.agents.tasks == tasks and not browser.clicks
    assert browser.opened[-1] == (system.record('job-one')['url'], 'demo', 'example-company')
    assert read_json(system.root / 'data/active.json')['posting_id'] == 'job-one'


@pytest.mark.parametrize('change', ['review', 'approval', 'material', 'identity', 'url', 'intent', 'duplicate'])
def test_stale_approved_restore_refuses_before_browser_open(system, change):
    browser = approve_two(system, park_last=True)
    expected = (digest(system.fill('job-one')), digest(system.review('job-one')))
    if change == 'review':
        review = system.review('job-one'); review['info_notes'].append({'label': 'Check', 'text': 'Changed review'})
        write_json(system.adir('job-one') / 'review.json', review)
    elif change == 'approval':
        rec = system.record('job-one'); rec['ruling'].pop('submit_digest'); system.save(rec)
    elif change == 'material':
        (system.root / 'resume.txt').write_text('Material changed after approval.')
    elif change == 'identity':
        settings = read_json(system.root / 'settings.json'); settings['account'] = 'other-account'; write_json(system.root / 'settings.json', settings)
    elif change == 'url':
        rec = system.record('job-one'); rec['url'] += '/changed'; system.save(rec)
    elif change == 'intent':
        write_json(system.adir('job-one') / 'submit-intent.json', {'attempted_at': '2027-01-01T00:00:00+00:00'})
    else:
        seed(system, 'alias'); rec = system.record('alias'); rec.update(url=system.record('job-one')['url'], submission={'attempted_at': '2027-01-01T00:00:00+00:00'}); system.save(rec)
    opens = list(browser.opened)
    with pytest.raises(Refused):
        system.dispatch('resume-approved', 'job-one', fill_digest=expected[0], review_digest=expected[1])
    assert browser.opened == opens and not browser.clicks
    assert not read_json(system.root / 'data/active.json')


@pytest.mark.parametrize('change', ['terms', 'context', 'value'])
def test_changed_live_context_revokes_approval_and_requires_review(system, change):
    browser = approve_two(system, park_last=True)
    url = system.record('job-one')['url']
    if change == 'terms':
        browser.terms[url] = 'A changed statement beside Submit.'
    else:
        browser.templates[url] = copy.deepcopy(browser.blank)
        browser.templates[url][0]['context' if change == 'context' else 'value'] = 'Changed question context.' if change == 'context' else 'changed@example.invalid'
    with pytest.raises(Refused) as error:
        resume(system)
    assert error.value.code == 'FORM_CHANGED'
    assert not system.record('job-one')['ruling'].get('submit_digest') and not browser.clicks
    assert read_json(system.root / 'data/active.json')['posting_id'] == 'job-one'


@pytest.mark.parametrize('change', ['review', 'decision'])
def test_restore_never_overwrites_concurrent_review_or_personal_decision(system, change):
    browser = approve_two(system, park_last=True)
    saved = artifacts(system, 'job-one')
    def edit():
        if change == 'review':
            review = system.review('job-one'); review['info_notes'].append({'label': 'New', 'text': 'Concurrent reviewer note'})
            write_json(system.adir('job-one') / 'review.json', review)
        else:
            rec = system.record('job-one'); system.invalidate(rec); system.save(rec)
    if change == 'review':
        browser.after_open = edit
    else:
        original = browser.fill
        def fill(*args):
            receipt = original(*args); edit(); return receipt
        browser.fill = fill
    with pytest.raises(Refused) as error:
        resume(system)
    assert error.value.code == 'STALE_APPROVAL' and not browser.clicks
    assert (system.adir('job-one') / 'form_fill.json').read_bytes() == saved['form_fill.json']
    if change == 'review':
        assert system.review('job-one')['info_notes'][-1]['text'] == 'Concurrent reviewer note'
    else:
        assert not system.record('job-one')['ruling'].get('submit_digest')


def test_cli_exposes_park_and_exact_restore_without_a_personal_approval_action(system, monkeypatch, capsys):
    import workflow
    browser = prepare_two(system)
    monkeypatch.setattr(workflow, 'Workflow', lambda root: system)
    assert career.main(['--home', str(system.root), 'park', 'job-two']) == 0
    shown = daily.preview(system, ['job-one', 'job-two']); daily.approve(system, shown['items'], shown['batch_digest'])
    assert career.main(['--home', str(system.root), 'resume-approved', 'job-one',
                        '--fill-digest', digest(system.fill('job-one')), '--review-digest', digest(system.review('job-one'))]) == 0
    assert not browser.clicks
