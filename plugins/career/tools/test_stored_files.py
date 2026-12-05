"""Exercise the real receipt entrance with only the external browser boundary injected."""
import environment

from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from runtime import Refused
from stored_files import StoredFiles, _sha, load_registry, save_registry

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures/stored-files'
CONTEXT = dict(site='fixture.invalid', account='fixture-account', proof='fixture-owned-context-1')


class BrowserBoundary:
    """The remote boundary: exact card/native readback shape used by the renderer."""
    def __init__(self):
        self.current = deepcopy(CONTEXT)
        self.cards = []
        self.actions = []
        self.wrong_bytes = False
        self.after_upload = None
        self.after_select = None

    def context(self):
        return deepcopy(self.current)

    def observe(self):
        return dict(cards=deepcopy(self.cards))

    def upload(self, path):
        data = Path(path).read_bytes()
        asset = 'urn:fixture:immutable-asset:' + str(len(self.cards) + 1)
        self.cards.append(dict(id=asset, name=Path(path).name, when='12/5/2026', selected=False,
                               ref=dict(selector='#new-card-radio', tag='input')))
        self.actions.append(('upload', path))
        native = dict(name=Path(path).name, size=len(data), sha256=hashlib.sha256(data).hexdigest())
        if self.wrong_bytes:
            native['sha256'] = '0' * 64
        if self.after_upload:
            self.after_upload(self)
        return dict(native=native, card_id=asset)

    def select(self, card):
        self.actions.append(('select', deepcopy(card)))
        for item in self.cards:
            item['selected'] = item['id'] == card['id']
        if self.after_select:
            self.after_select(self)


@pytest.fixture
def subject(tmp_path):
    material = tmp_path / 'CV.pdf'
    material.write_bytes((FIXTURES / 'sample.pdf').read_bytes())
    return StoredFiles(tmp_path / 'career'), material, BrowserBoundary()


def test_upload_ensure_choose_and_fresh_file_guard(subject):
    store, path, browser = subject
    owned = store.ensure(path, CONTEXT, browser)
    assert owned['verified_upload'] and owned['saved_in'] == 'account'
    assert not browser.cards[0]['selected']
    assert store.ensure(path, CONTEXT, browser) == owned
    selected = store.choose(path, CONTEXT, browser)
    assert selected['id'] == owned['id']
    assert store.verify_selection(selected, path, CONTEXT, browser) == owned
    assert [action[0] for action in browser.actions] == ['upload', 'select']
    assert store.path.relative_to(store.root).as_posix() == '.private/stored-files.json'
    assert store.path.stat().st_mode & 0o777 == 0o600


def test_legacy_registry_never_becomes_current_upload_proof(subject):
    store, path, browser = subject
    legacy = store.root / '.private/resume-uploads.json'
    save_registry('linkedin', dict(name=path.name, sha256=_sha(path), saved_in='account'), legacy)
    browser.cards = [dict(id='legacy-server-id', name=path.name, when='12/5/2026', selected=True)]
    with pytest.raises(Refused, match='No owned upload receipt') as error:
        store.choose(path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_REUPLOAD_REQUIRED'
    assert not browser.actions and not store.path.exists()


@pytest.mark.parametrize('key,value', [('proof', 'different-proof'), ('account', 'other-account'), ('site', 'other.invalid')])
def test_carry_or_account_changes_do_not_rebind_old_receipts(subject, key, value):
    store, path, browser = subject
    owned = store.ensure(path, CONTEXT, browser)
    changed = {**CONTEXT, key: value}
    browser.current = changed
    with pytest.raises(Refused) as error:
        store.choose(path, changed, browser)
    assert error.value.code == 'STORED_FILE_REUPLOAD_REQUIRED'
    with pytest.raises(Refused) as error:
        store.verify_selection(owned, path, changed, browser)
    assert error.value.code == 'STORED_FILE_REUPLOAD_REQUIRED'
    assert len(browser.actions) == 1


def test_exact_card_identity_survives_same_filename_and_date(subject):
    store, path, browser = subject
    store.ensure(path, CONTEXT, browser)
    browser.cards.insert(0, dict(id='old-different-bytes', name=path.name, when='12/5/2026', selected=True))
    selected = store.choose(path, CONTEXT, browser)
    assert selected['selection']['card']['id'] == 'urn:fixture:immutable-asset:1'
    assert browser.actions[-1][1]['id'] == selected['card']['id']


def test_same_name_readback_cannot_hide_wrong_selected_asset(subject):
    store, path, browser = subject
    store.ensure(path, CONTEXT, browser)
    def wrong(boundary):
        boundary.cards[0]['selected'] = False
        boundary.cards.append(dict(id='wrong-server-id', name=path.name, when='12/5/2026', selected=True))
    browser.after_select = wrong
    with pytest.raises(Refused) as error:
        store.choose(path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_SELECTION_MISMATCH'


@pytest.mark.parametrize('effect,code', [
    ('wrong-bytes', 'BYTES_CHANGED'), ('no-stable-id', 'UPLOAD_UNVERIFIED'),
    ('duplicate-id', 'AMBIGUOUS'), ('changed-proof', 'CONTEXT_CHANGED'),
    ('changed-file', 'BYTES_CHANGED'),
])
def test_upload_uncertainty_is_never_retried_or_registered(subject, effect, code):
    store, path, browser = subject
    if effect == 'wrong-bytes':
        browser.wrong_bytes = True
    elif effect == 'no-stable-id':
        browser.after_upload = lambda b: b.cards[0].update(id=None)
    elif effect == 'duplicate-id':
        browser.after_upload = lambda b: b.cards.append(deepcopy(b.cards[0]))
    elif effect == 'changed-proof':
        browser.after_upload = lambda b: b.current.update(proof='changed')
    else:
        browser.after_upload = lambda b: path.write_bytes(b'changed')
    with pytest.raises(Refused) as error:
        store.choose(path, CONTEXT, browser, allow_upload=True)
    assert error.value.code == 'STORED_FILE_' + code
    assert len(browser.actions) == 1 and not store.path.exists()


def test_context_is_checked_before_selection_and_after_readback(subject):
    store, path, browser = subject
    store.ensure(path, CONTEXT, browser)
    browser.after_select = lambda b: b.current.update(proof='new')
    with pytest.raises(Refused) as error:
        store.choose(path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_CONTEXT_CHANGED'


def test_no_implicit_upload_and_no_submit_or_auth_entrance(subject):
    store, path, browser = subject
    with pytest.raises(Refused) as error:
        store.choose(path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_REUPLOAD_REQUIRED'
    assert browser.actions == []
    assert not any(hasattr(store, name) for name in ['submit', 'approve', 'password', 'captcha'])


def test_receipt_ownership_tampering_and_selection_drift(subject):
    store, path, browser = subject
    selected = store.choose(path, CONTEXT, browser, allow_upload=True)
    forged = deepcopy(selected); forged['material']['sha256'] = '0' * 64
    with pytest.raises(Refused) as error:
        store.verify_selection(forged, path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_RECEIPT'
    browser.cards[0]['id'] = 'replacement'
    with pytest.raises(Refused) as error:
        store.verify_selection(selected, path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_SELECTION_MISMATCH'


def test_corrupt_and_symlink_registries_hold_without_data_loss(subject, tmp_path):
    store, path, browser = subject
    store.choose(path, CONTEXT, browser, allow_upload=True)
    store.path.write_text('{corrupt')
    with pytest.raises(Refused) as error:
        store.choose(path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_REGISTRY' and store.path.read_text() == '{corrupt'
    store.path.unlink(); target = tmp_path / 'target.json'; target.write_text('{}')
    store.path.symlink_to(target)
    with pytest.raises(Refused) as error:
        store.choose(path, CONTEXT, browser)
    assert error.value.code == 'STORED_FILE_REGISTRY' and target.read_text() == '{}'


def test_legacy_json_and_hash_parity(tmp_path):
    path = tmp_path / 'registry.json'
    assert load_registry(path) == {}
    path.write_text('{broken'); assert load_registry(path) == {}
    save_registry('linkedin', {'name': 'CV.pdf', 'when': '12/5/2026'}, path)
    save_registry('indeed', {'name': 'Other.pdf'}, path)
    assert load_registry(path) == {'linkedin': {'name': 'CV.pdf', 'when': '12/5/2026'}, 'indeed': {'name': 'Other.pdf'}}
    assert _sha(FIXTURES / 'sample.pdf') == hashlib.sha256((FIXTURES / 'sample.pdf').read_bytes()).hexdigest()
    path.write_text('[]'); assert load_registry(path) == []
