"""Durable account-asset lifecycle, borrowed from an owned application browser.

StoredFileAssets(root).ensure(application_browser, path, descriptor,
expected_sha256=engine_hash) returns a normal StoredFiles account receipt after
closing only the confirmed asset lease. inspect(browser, attempt_id, descriptor,
expected_sha256=engine_hash) reads the retained exact lease without uploading,
closing or creating receipts. Action refusals expose attempt_id after an attempt is recorded.
The lock covers the actual registered site/account/context across applications;
only the original five-field application lease may rebind a retained asset tab.
A reserved application-pending parent may prepare assets before its first load;
its phase must remain reserved while the browser lends the account surface.

An upload-possible record is durable before native dispatch. Missing byte/card
acknowledgements remain uncertain; inspection never promotes historical evidence
or filenames into receipts. Recovery of an interrupted upload requires its
recorded byte/card acknowledgement and an already-owned receipt for that exact
asset. Uncertain close outcomes require explicit reconciliation; no close or
upload is retried.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid
from urllib.parse import urlsplit

from integrations import OpenCLIBrowser
from runtime import Refused, assert_writable, locked, write_json
from site_adapters import validate_observer_descriptor
from stored_file_browser import StoredFileBrowser
from stored_files import StoredFiles, _material

KEYS = StoredFileBrowser.KEYS
STATES = {'opening', 'opened', 'upload-possible', 'evidence-received', 'confirmed', 'closed'}
MAX_JOURNAL = 4 * 1024 * 1024


def _hold(code, message, attempt=None):
    error = Refused('STORED_FILE_ASSETS_' + code, message)
    error.attempt_id = attempt
    raise error


def _identity(browser):
    state = browser.state
    if (not isinstance(state, dict) or state.get('guest_probe') or
            any(not isinstance(state.get(k), str) or not state[k] for k in KEYS)):
        _hold('PARENT', 'Use the current owned application lease.')
    return {k: state[k] for k in KEYS}


def _private(path, *, directory=False, shared_parent=False):
    if path.is_symlink():
        _hold('JOURNAL', 'The assets journal cannot follow symlinks.')
    if path.exists():
        info = path.stat()
        kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
        if not kind or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & (0o022 if shared_parent else 0o077):
            _hold('JOURNAL', 'The assets journal must be private to its owner.')
        if not directory and info.st_size > MAX_JOURNAL:
            _hold('JOURNAL', 'The assets journal exceeds its bounded size.')


class _ReadOnly:
    def __init__(self, facade):
        self.context, self.observe = facade.context, facade.observe

    def upload(self, path):
        _hold('UNVERIFIED', 'Inspection cannot create a missing owned upload receipt.')


class _JournalUpload:
    def __init__(self, owner, journal, row, path, facade, app):
        self.context, self.observe = facade.context, facade.observe
        self.owner, self.journal, self.row = owner, journal, row
        self.path, self.facade, self.app = path, facade, app

    def upload(self, path):
        row = self.row
        if row['state'] != 'opened' or _material(path) != row['material']:
            _hold('UNCERTAIN', 'Do not dispatch another upload for this attempt.', row['id'])
        self.owner._parent(self.app, row)
        row['before'] = self.facade.observe()
        row['state'] = 'upload-possible'
        self.owner._save(self.path, self.journal)  # Before any native upload work.
        evidence = self.facade.upload(path)
        self.owner._parent(self.app, row)
        row['evidence'] = {k: deepcopy(evidence[k]) for k in ('native', 'card_id')}
        row['state'] = 'evidence-received'
        self.owner._save(self.path, self.journal)
        return evidence


class StoredFileAssets:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.store = StoredFiles(self.root)

    def _inputs(self, browser, descriptor, expected):
        if not isinstance(browser, OpenCLIBrowser) or browser.root.absolute() != self.root:
            _hold('PARENT', 'The browser and receipt registry must belong to the same engine root.')
        parent = _identity(browser)
        purpose = browser.state.get('purpose', 'application')
        if purpose != 'application' and not (purpose == 'application-pending' and browser.state.get('phase') == 'reserved'):
            _hold('PARENT', 'Borrow an application or its exact reserved pending parent.')
        descriptor = validate_observer_descriptor(descriptor, expected)
        try:
            origin = urlsplit(browser.state.get('origin', ''))
        except (TypeError, ValueError):
            _hold('PARENT', 'The application URL is not a valid owned HTTPS origin.')
        if origin.scheme + '://' + origin.netloc != descriptor['origin'] or origin.username or origin.password:
            _hold('PARENT', 'The application must share the validated account-surface origin.')
        scope = {k: parent[k] for k in ('account', 'site', 'context')}
        digest = hashlib.sha256(json.dumps(scope, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        directory = self.root / '.private' / 'stored-file-assets' / digest
        return parent, descriptor, scope, directory

    def _safe(self, directory, *, create):
        assert_writable(directory)
        if self.root.is_symlink():
            _hold('JOURNAL', 'The engine root cannot be a symlink.')
        for path in (self.root / '.private', directory.parent, directory):
            _private(path, directory=True, shared_parent=path == self.root / '.private')
            if create and not path.exists():
                path.mkdir(mode=0o700, exist_ok=True)
                _private(path, directory=True)
                fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        for name in ('.workflow.lock', 'journal.json'):
            _private(directory / name)
        if create:
            try:
                fd = os.open(directory / '.workflow.lock', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
            _private(directory / '.workflow.lock')
        if not create and not directory.is_dir():
            _hold('ATTEMPT', 'There is no journal in this exact account/site/context.')

    def _read(self, path, scope):
        _private(path)
        try:
            value = json.loads(path.read_text())
        except FileNotFoundError:
            return dict(version=1, scope=scope, active=None, attempts={})
        except (ValueError, OSError) as error:
            raise Refused('STORED_FILE_ASSETS_JOURNAL', 'Preserve the unreadable assets journal for repair.') from error
        valid = (isinstance(value, dict) and set(value) == {'version', 'scope', 'active', 'attempts'} and
                 type(value['version']) is int and value['version'] == 1 and value['scope'] == scope and
                 isinstance(value['attempts'], dict) and len(value['attempts']) <= 128 and
                 (value['active'] is None or isinstance(value['active'], str) and value['active'] in value['attempts']))
        if not valid:
            _hold('JOURNAL', 'The assets journal has an unsupported format.')
        if bool(value['attempts']) != (value['active'] is not None):
            _hold('JOURNAL', 'A nonempty assets journal must identify its active attempt.')
        for key, row in value['attempts'].items():
            if (not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key) or not isinstance(row, dict) or
                    set(row) != {'id','parent','handle','material','descriptor','state','asset','before',
                                 'evidence','receipt','close_started','error'} or row['id'] != key or
                    not isinstance(row['parent'], dict) or set(row['parent']) != set(KEYS) or
                    any(not isinstance(v, str) or not v for v in row['parent'].values()) or
                    any(row['parent'][k] != scope[k] for k in scope) or row['handle'] != 'asset-' + key or
                    not isinstance(row['descriptor'], str) or not re.fullmatch('[a-f0-9]{64}', row['descriptor']) or
                    not isinstance(row['state'], str) or row['state'] not in STATES or
                    not isinstance(row['material'], dict) or set(row['material']) != {'path','name','size','sha256'} or
                    any(not isinstance(row['material'][k], str) or not row['material'][k] for k in ('path','name','sha256')) or
                    type(row['material']['size']) is not int or not 0 < row['material']['size'] <= 32*1024*1024 or
                    not re.fullmatch('[a-f0-9]{64}', row['material']['sha256']) or
                    type(row['close_started']) is not bool or
                    any(row[k] is not None and not isinstance(row[k], dict) for k in ('asset','before','evidence')) or
                    row['receipt'] is not None and not isinstance(row['receipt'], str) or
                    row['error'] is not None and not isinstance(row['error'], str)):
                _hold('JOURNAL', 'An assets journal attempt is malformed.')
            if row['state'] != 'closed' and key != value['active']:
                _hold('JOURNAL', 'An unfinished attempt cannot be bypassed by another active attempt.')
            asset = row['asset']
            if (asset is not None and (set(asset) != set(KEYS) or asset.get('handle') != row['handle'] or
                    not isinstance(asset.get('tab'), str) or not asset['tab'] or asset['tab'] == row['parent']['tab'] or
                    any(asset.get(k) != scope[k] for k in scope)) or
                    row['state'] != 'opening' and asset is None or
                    row['state'] in ('upload-possible','evidence-received') and
                    (row['before'] is None or row['before'].get('scope') != 'account' or
                     not isinstance(row['before'].get('cards'), list) or len(row['before']['cards']) > 1000 or
                     any(not isinstance(card, dict) or card.get('id') is not None and
                         not isinstance(card['id'], str) for card in row['before']['cards'])) or
                    row['state'] == 'evidence-received' and row['evidence'] is None or
                    row['state'] in ('confirmed','closed') and
                    (row['receipt'] is None or not re.fullmatch('[a-f0-9]{32}', row['receipt'])) or
                    row['state'] == 'closed' and not row['close_started'] or
                    row['close_started'] and row['state'] not in ('confirmed','closed')):
                _hold('JOURNAL', 'An assets journal state is inconsistent with its retained effect.')
            evidence = row['evidence']
            if evidence is not None and (set(evidence) != {'native','card_id'} or
                    not isinstance(evidence['card_id'], str) or not evidence['card_id'] or
                    evidence['native'] != {k:row['material'][k] for k in ('name','size','sha256')}):
                _hold('JOURNAL', 'Historical upload evidence differs from the journaled material.')
        return value

    def _save(self, path, journal):
        _private(path)
        if len(json.dumps(journal).encode()) > MAX_JOURNAL:
            _hold('JOURNAL', 'The assets journal is full; preserve it for explicit archival.', journal['active'])
        try:
            write_json(path, journal)
            # write_json fsyncs the temporary file. Persist the directory entry too.
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError as error:
            refusal = Refused('STORED_FILE_ASSETS_JOURNAL',
                              'The durable assets journal could not be saved; inspect the retained attempt before retrying.')
            refusal.attempt_id = journal['active']
            raise refusal from error

    @staticmethod
    def _parent(app, row):
        if _identity(app) != row['parent']:
            _hold('PARENT_CHANGED', 'The retained asset lease belongs to another application.', row['id'])

    def _surface(self, app, row):
        self._parent(app, row)
        surface = app.bind_surface(row['handle'])
        self._check_surface(app, row, surface)
        return surface

    def _check_surface(self, app, row, surface):
        self._parent(app, row)
        lease = _identity(surface)
        if (surface is app or surface.root.absolute() != self.root or surface.state.get('purpose') != 'account-assets' or
                surface.state.get('parent_lease') != row['parent'] or lease['handle'] != row['handle'] or
                lease['tab'] == row['parent']['tab'] or
                any(lease[k] != row['parent'][k] for k in ('account','site','context')) or
                row['asset'] is not None and lease != row['asset']):
            _hold('LEASE', 'The account surface is not the exact retained detached lease.', row['id'])

    def _known(self, row, facade):
        if _material(row['material']['path']) != row['material']:
            _hold('MATERIAL_CHANGED', 'The local material changed since this attempt.', row['id'])
        if row['state'] == 'upload-possible':
            _hold('UNCERTAIN', 'No upload acknowledgement was recorded for this attempt; a prior receipt cannot resolve it.', row['id'])
        try:
            receipt = self.store.ensure(row['material']['path'], facade.context(), _ReadOnly(facade))
        except Refused as error:
            if error.code != 'STORED_FILE_BYTES_CHANGED':
                raise
            _hold('MATERIAL_CHANGED', 'The local bytes changed during the current receipt observation.', row['id'])
        if row['state'] == 'evidence-received':
            before = row['before']
            if (not isinstance(before, dict) or not isinstance(before.get('cards'), list) or
                    receipt['card']['id'] in {c.get('id') for c in before['cards']} or
                    not isinstance(row['evidence'], dict) or receipt['card']['id'] != row['evidence'].get('card_id')):
                _hold('UNCERTAIN', 'The existing receipt does not resolve this possible upload.', row['id'])
        if row['receipt'] is not None and receipt['id'] != row['receipt']:
            _hold('UNCERTAIN', 'The retained receipt differs from the current owned asset.', row['id'])
        if receipt['material'] != row['material'] or _material(row['material']['path']) != receipt['material']:
            _hold('MATERIAL_CHANGED', 'The local bytes changed during the current receipt observation.', row['id'])
        return receipt

    def ensure(self, application_browser, path, descriptor, *, expected_sha256):
        parent, descriptor, scope, directory = self._inputs(application_browser, descriptor, expected_sha256)
        material = _material(path)
        self._safe(directory, create=True)
        journal_path = directory / 'journal.json'
        with locked(directory, blocking=False):
            journal = self._read(journal_path, scope)
            row = journal['attempts'].get(journal['active'])
            if row is None or row['state'] == 'closed':
                if len(journal['attempts']) >= 128:
                    _hold('JOURNAL', 'Archive completed account attempts explicitly before opening another surface.')
                attempt = uuid.uuid4().hex
                row = dict(id=attempt, parent=parent, handle='asset-'+attempt, material=material,
                           descriptor=expected_sha256, state='opening', asset=None, before=None,
                           evidence=None, receipt=None, close_started=False, error=None)
                journal['attempts'][attempt] = row
                journal['active'] = attempt
                self._save(journal_path, journal)  # Stable recovery handle BEFORE opening.
                opening = True
            else:
                opening = False
            try:
                self._parent(application_browser, row)
                if row['material'] != material or row['descriptor'] != expected_sha256:
                    _hold('PENDING', 'Inspect the pending account upload before changing material or descriptor.', row['id'])
                if row['close_started']:
                    _hold('CLOSE_UNCERTAIN', 'Inspect the retained close outcome; do not retry native closure.', row['id'])
                if opening:
                    surface = application_browser.open_surface(descriptor['config']['SETTINGS_URL'], row['handle'])
                    self._check_surface(application_browser, row, surface)
                else:
                    surface = self._surface(application_browser, row)
                row['asset'] = _identity(surface)
                if row['state'] == 'opening':
                    row['state'] = 'opened'
                self._save(journal_path, journal)
                facade = StoredFileBrowser(surface, descriptor, expected_sha256=expected_sha256, scope='account')
                if row['state'] == 'opened':
                    receipt = self.store.ensure(path, facade.context(),
                        _JournalUpload(self, journal, row, journal_path, facade, application_browser))
                else:
                    try:
                        receipt = self._known(row, facade)
                    except Refused as error:
                        if error.code == 'STORED_FILE_ASSETS_UNVERIFIED':
                            _hold('UNCERTAIN', 'Upload may have occurred without an owned receipt; inspect without retrying.', row['id'])
                        raise
                self._parent(application_browser, row)
                if receipt['material'] != row['material'] or _material(path) != material:
                    _hold('MATERIAL_CHANGED', 'The returned receipt belongs to different local bytes.', row['id'])
                row.update(state='confirmed', receipt=receipt['id'], error=None)
                self._save(journal_path, journal)
                row['close_started'] = True
                self._save(journal_path, journal)
                surface.close()
                self._parent(application_browser, row)
                row['state'] = 'closed'
                self._save(journal_path, journal)
                return receipt
            except BaseException as error:
                # No finally-close: an uncertain native action keeps its exact lease.
                row['error'] = error.code if isinstance(error, Refused) else type(error).__name__
                self._save(journal_path, journal)
                if isinstance(error, Refused):
                    error.attempt_id = row['id']
                raise

    def inspect(self, application_browser, attempt_id, descriptor, *, expected_sha256):
        _, descriptor, scope, directory = self._inputs(application_browser, descriptor, expected_sha256)
        self._safe(directory, create=False)
        with locked(directory, blocking=False):
            journal = self._read(directory / 'journal.json', scope)
            row = journal['attempts'].get(attempt_id) if isinstance(attempt_id, str) else None
            if row is None:
                _hold('ATTEMPT', 'No such attempt exists in this account/site/context.')
            self._parent(application_browser, row)
            if row['descriptor'] != expected_sha256:
                _hold('PENDING', 'Inspect with the same engine-validated observer descriptor.', row['id'])
            report = dict(attempt_id=row['id'], state=row['state'], lease=deepcopy(row['asset']),
                          planned_handle=row['handle'], close_started=row['close_started'],
                          historical_evidence=deepcopy(row['evidence']), receipt=None, observed=None)
            if row['state'] == 'closed':
                return report  # Historical only; a missing closed tab is never recreated.
            surface = self._surface(application_browser, row)
            facade = StoredFileBrowser(surface, descriptor, expected_sha256=expected_sha256, scope='account')
            report['observed'] = facade.observe()
            try:
                if _material(row['material']['path']) != row['material']:
                    _hold('MATERIAL_CHANGED', 'The local bytes changed since the attempt.', row['id'])
                report['receipt'] = self._known(row, facade)
            except Refused as error:
                report['hold'] = error.code
            return report
