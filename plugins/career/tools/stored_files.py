"""Owned upload and exact saved-card selection receipts, with no submit authority."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

from runtime import Refused, assert_writable, locked, now, write_json, write_text

MAX_BYTES = 32 * 1024 * 1024


def load_registry(path):
    """Legacy data read only: missing/unreadable/invalid JSON means an empty registry."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def save_registry(channel, entry, path):
    """Preserve other legacy channels; legacy entries never become upload receipts."""
    path = Path(path)
    with locked(path.parent):
        registry = load_registry(path)
        registry[channel] = entry
        write_text(path, json.dumps(registry, indent=2) + '\n')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _hold(code, message):
    raise Refused('STORED_FILE_' + code, message)


def _context(value):
    if (not isinstance(value, dict) or set(value) != {'site', 'account', 'proof'} or
            any(not isinstance(v, str) or not v.strip() or len(v) > 4096 for v in value.values())):
        _hold('CONTEXT', 'Supply the current engine-owned site, account and opaque browser proof.')
    return deepcopy(value)


def _material(path):
    path = Path(path).absolute()
    try:
        if path.is_symlink() or not path.is_file():
            _hold('MATERIAL', 'Use a regular local file with exact approved bytes.')
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
    except OSError as error:
        raise Refused('STORED_FILE_MATERIAL', 'The requested local file cannot be read.') from error
    if not data or len(data) > MAX_BYTES:
        _hold('MATERIAL', 'The file must contain between 1 byte and 32 MiB.')
    return dict(path=str(path), name=path.name, size=len(data), sha256=hashlib.sha256(data).hexdigest())


def _identity(card):
    return {key: card.get(key) for key in ('id', 'name', 'when')}


class StoredFiles:
    """Run a bounded adapter through one upload/selection entrance.

    The engine supplies the trusted adapter, not an observation or receipt from a
    page/CLI argument. context() proves its current owned browser context;
    observe() reads cards; upload(path) returns native file readback and the new
    immutable server asset id; select(card) operates on the freshly observed ref.
    Only a completed upload through this instance can create an owned receipt.
    """

    def __init__(self, root):
        self.root = Path(root).absolute()
        self.private = self.root / '.private'
        self.path = self.private / 'stored-files.json'

    def _safe(self):
        assert_writable(self.path)
        for path in [self.root, self.private, self.path]:
            if path.is_symlink():
                _hold('REGISTRY', 'The receipt registry cannot use symlinks.')
        if self.path.exists():
            info = self.path.stat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                    stat.S_IMODE(info.st_mode) & 0o077 or info.st_size > 4 * MAX_BYTES):
                _hold('REGISTRY', 'The receipt registry must be an owner-only regular file.')

    def _read(self):
        self._safe()
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return dict(version=1, receipts={})
        except (OSError, ValueError) as error:
            raise Refused('STORED_FILE_REGISTRY', 'The receipt registry cannot be read; preserve it for repair.') from error
        if (not isinstance(data, dict) or data.get('version') != 1 or
                not isinstance(data.get('receipts'), dict) or len(data['receipts']) > 10000):
            _hold('REGISTRY', 'The receipt registry has an unsupported format.')
        for key, row in data['receipts'].items():
            if (not isinstance(row, dict) or row.get('id') != key or row.get('version') != 1 or
                    not isinstance(row.get('material'), dict) or not isinstance(row.get('card'), dict) or
                    not isinstance(row.get('context'), dict) or row.get('verified_upload') is not True):
                _hold('REGISTRY', 'The receipt registry contains an invalid upload record.')
        return data

    @staticmethod
    def _bound(adapter, context):
        if _context(adapter.context()) != context:
            _hold('CONTEXT_CHANGED', 'The account or browser proof changed; reupload in the current context.')

    def _observe(self, adapter, context):
        self._bound(adapter, context)
        value = adapter.observe()
        self._bound(adapter, context)
        if (not isinstance(value, dict) or not isinstance(value.get('cards'), list) or
                len(value['cards']) > 1000):
            _hold('OBSERVATION', 'The adapter did not return a bounded card observation.')
        value = deepcopy(value)
        if value.get('scope') not in ('account', 'application', 'dialog'):
            _hold('OBSERVATION', 'The adapter must name its observed account or application scope.')
        if value.get('truncated'):
            _hold('LIST_TRUNCATED', 'Expand the saved-file list explicitly before selecting or uploading.')
        ids = []
        for card in value['cards']:
            if (not isinstance(card, dict) or not isinstance(card.get('name'), str) or
                    not card['name'] or type(card.get('selected')) is not bool or
                    not isinstance(card.get('when'), (str, type(None)))):
                _hold('OBSERVATION', 'A saved card is missing its observed identity or selection state.')
            asset = card.get('id')
            if asset is not None:
                if not isinstance(asset, str) or not asset.strip() or len(asset) > 4096:
                    _hold('OBSERVATION', 'A card asset id must be a stable immutable server identity.')
                ids.append(asset)
        if len(ids) != len(set(ids)):
            _hold('AMBIGUOUS', 'Multiple cards expose the same immutable asset id; no card was chosen.')
        return value

    def _record(self, material, context, card, saved_in):
        receipt = dict(version=1, id=uuid.uuid4().hex, material=material, context=context,
                       card=_identity(card), verified_upload=True, verified_at=now(), saved_in=saved_in)
        self._safe()
        with locked(self.private):
            data = self._read()
            if len(data['receipts']) >= 10000:
                _hold('REGISTRY_FULL', 'The receipt registry needs explicit archival before another upload.')
            data['receipts'][receipt['id']] = receipt
            write_json(self.path, data)
        return deepcopy(receipt)

    def _upload(self, path, material, context, adapter, before, saved_in):
        self._bound(adapter, context)
        # No retry: an uncertain upload may already have created a remote asset.
        evidence = adapter.upload(str(path))
        self._bound(adapter, context)
        if not isinstance(evidence, dict) or not isinstance(evidence.get('native'), dict):
            _hold('UPLOAD_UNVERIFIED', 'Upload returned no native byte readback; verify or reupload explicitly.')
        expected = {key: material[key] for key in ('name', 'size', 'sha256')}
        if (type(evidence['native'].get('size')) is not int or
                evidence['native'] != expected or _material(path) != material):
            _hold('BYTES_CHANGED', 'The native uploaded bytes do not equal the requested local file.')
        after = self._observe(adapter, context)
        if after['scope'] != before['scope']:
            _hold('CONTEXT_CHANGED', 'The file surface changed during upload; no receipt was created.')
        asset = evidence.get('card_id')
        matches = [card for card in after['cards'] if card.get('id') and card['id'] == asset and card['name'] == material['name']]
        if len(matches) != 1 or asset in {card.get('id') for card in before['cards']}:
            _hold('UPLOAD_UNVERIFIED', 'No uniquely new immutable uploaded asset was observed; filename/date alone cannot verify bytes.')
        return self._record(material, context, matches[0], saved_in), after

    def _known(self, material, context, cards, *, saved_in=None):
        receipts = self._read()['receipts'].values()
        matches = [(row, card) for row in receipts if row['material'] == material and row['context'] == context
                   and (saved_in is None or row.get('saved_in') == saved_in)
                   for card in cards if card.get('id') and _identity(card) == row['card']]
        # Distinct uploads with the same filename are never resolved by list order.
        assets = {card['id'] for _, card in matches}
        if len(assets) > 1:
            _hold('AMBIGUOUS', 'Several verified assets match these bytes; supply an exact receipt id.')
        return matches[-1] if matches else None

    def ensure(self, path, context, adapter):
        """Ensure an account asset; upload once if no current owned receipt exists."""
        context, material = _context(context), _material(path)
        before = self._observe(adapter, context)
        if before['scope'] != 'account':
            _hold('ACCOUNT_SCOPE', 'Ensure requires an observed account file surface; an application attachment is not an account asset.')
        known = self._known(material, context, before['cards'], saved_in='account')
        if known:
            if _material(path) != material:
                _hold('BYTES_CHANGED','The local material changed during the account observation.')
            return deepcopy(known[0])
        return self._upload(path, material, context, adapter, before, 'account')[0]

    def choose(self, path, context, adapter, *, allow_upload=False, receipt_id=None):
        """Select one exact verified asset and return its current selection receipt."""
        if type(allow_upload) is not bool or (receipt_id is not None and
                (not isinstance(receipt_id, str) or not receipt_id or len(receipt_id) > 128)):
            _hold('INPUT', 'Use an explicit upload boolean and an exact core receipt id.')
        context, material = _context(context), _material(path)
        before = self._observe(adapter, context)
        if receipt_id is None:
            known = self._known(material, context, before['cards'])
        else:
            row = self._read()['receipts'].get(receipt_id)
            cards = [card for card in before['cards'] if row and _identity(card) == row['card']]
            known = (row, cards[0]) if (row and row['context'] == context and row['material'] == material and len(cards) == 1) else None
        if known is None:
            if not allow_upload or receipt_id is not None:
                _hold('REUPLOAD_REQUIRED', 'No owned upload receipt binds these bytes to this exact card in the current site/account/proof.')
            receipt, before = self._upload(path, material, context, adapter, before,
                                          'account' if before['scope'] == 'account' else 'application')
            card = next(card for card in before['cards'] if _identity(card) == receipt['card'])
        else:
            receipt, card = known
        if not card['selected']:
            self._bound(adapter, context)
            adapter.select(deepcopy(card))
        after = self._observe(adapter, context)
        if after['scope'] != before['scope']:
            _hold('CONTEXT_CHANGED', 'The file surface changed during selection; choose again on the current application surface.')
        selected = [card for card in after['cards'] if card['selected']]
        if len(selected) != 1 or _identity(selected[0]) != receipt['card']:
            _hold('SELECTION_MISMATCH', 'The selected asset differs from the exact verified upload receipt.')
        if _material(path) != material:
            _hold('BYTES_CHANGED', 'The local material changed during selection.')
        self._bound(adapter, context)
        result = deepcopy(receipt)
        result['selection'] = dict(card=_identity(selected[0]), context=context,
                                   scope=after['scope'], observed_at=now())
        return result

    def owned_upload(self, receipt, path, context):
        """Read-only registry and local-byte proof; this does not observe a browser."""
        if not isinstance(receipt, dict) or not isinstance(receipt.get('id'), str):
            _hold('RECEIPT', 'Supply a core-owned upload receipt id.')
        owned = self._read()['receipts'].get(receipt['id'])
        if not owned or any(receipt.get(key) != value for key, value in owned.items()):
            _hold('RECEIPT', 'The upload receipt is not owned by this workspace.')
        context, material = _context(context), _material(path)
        if owned['context'] != context or owned['material'] != material:
            _hold('REUPLOAD_REQUIRED', 'This upload receipt belongs to different bytes or browser context.')
        return deepcopy(owned)

    def owned_selection(self, receipt, path, context):
        """Validate choose's stored scope, without claiming current DOM selection."""
        owned=self.owned_upload(receipt,path,context)
        context=_context(context)
        selection = receipt.get('selection')
        if (not isinstance(selection, dict) or selection.get('scope') not in ('account', 'application', 'dialog') or
                selection.get('context') != context or selection.get('card') != owned['card']):
            _hold('RECEIPT', 'Supply the selection evidence from choose, including its observed scope.')
        return owned

    def verify_selection(self, receipt, path, context, adapter):
        """Fresh readback for the caller's current file guard; grants no submit authority."""
        owned=self.owned_selection(receipt,path,context)
        context=_context(context)
        selection=receipt['selection']
        observed = self._observe(adapter, context)
        if observed['scope'] != selection['scope']:
            _hold('CONTEXT_CHANGED', 'The file surface differs from the recorded selection scope; choose again on the current application surface.')
        selected = [card for card in observed['cards'] if card['selected']]
        if len(selected) != 1 or _identity(selected[0]) != owned['card']:
            _hold('SELECTION_MISMATCH', 'The current selected card differs from the owned upload receipt.')
        return self.owned_selection(receipt,path,context)
