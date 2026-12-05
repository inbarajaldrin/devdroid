"""Versioned, declarative client extensions. Loading never rewrites user files."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from runtime import Refused

API_VERSION = 1
ID = re.compile(r'^[a-z][a-z0-9-]{0,63}$')
FIELDS = {'company', 'title', 'status', 'location', 'first_seen', 'id'}
SLOTS = {'tabs', 'panels', 'columns', 'actions', 'grouping'}


def _text(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 4000:
        raise ValueError('Invalid ' + name)
    return value


def validate(doc):
    if not isinstance(doc, dict) or type(doc.get('api_version')) is not int or doc['api_version'] != API_VERSION:
        raise ValueError('Incompatible mod API; supported version is 1')
    if not isinstance(doc.get('id'), str) or not ID.fullmatch(doc['id']):
        raise ValueError('Invalid mod id')
    if set(doc) - (SLOTS | {'id', 'api_version', 'label', 'enabled'}):
        raise ValueError('Unknown mod property')
    if 'enabled' in doc and type(doc['enabled']) is not bool:
        raise ValueError('enabled must be boolean')
    _text(doc.get('label', doc['id']), 'label')
    for slot in SLOTS - {'grouping'}:
        rows = doc.get(slot, [])
        if not isinstance(rows, list) or len(rows) > 50:
            raise ValueError('Invalid ' + slot)
        ids = set()
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not ID.fullmatch(row['id']) or row['id'] in ids:
                raise ValueError('Invalid or duplicate extension id')
            ids.add(row['id'])
            _text(row.get('label'), 'label')
            allowed = {'id', 'label'}
            if slot in ('tabs', 'panels'):
                allowed |= {'text', 'tab'}
                _text(row.get('text'), 'text')
                if 'tab' in row and row['tab'] not in ('today', 'inbox', 'questions', 'applied'):
                    raise ValueError('Unknown panel tab')
            if slot == 'columns':
                allowed.add('field')
                if row.get('field') not in FIELDS:
                    raise ValueError('Unknown column field')
            if slot == 'actions':
                allowed.add('href')
                href = _text(row.get('href'), 'href')
                target = urlsplit(href.replace('{id}', 'application'))
                if not ((target.scheme == 'https' and target.netloc and not target.username and not target.password)
                        or (not target.scheme and not target.netloc and href.startswith('#/'))):
                    raise ValueError('Actions require an HTTPS link or app fragment')
            if set(row) - allowed:
                raise ValueError('Unknown ' + slot + ' property')
    grouping = doc.get('grouping')
    if grouping is not None and (not isinstance(grouping, dict) or set(grouping) != {'field'} or grouping['field'] not in FIELDS):
        raise ValueError('Invalid grouping field')
    return doc


def load(root, client='web'):
    if client not in ('web', 'phone'):
        raise Refused('MOD_CLIENT', 'Choose web or phone.')
    root = Path(root).resolve() / 'mods'
    enabled, disabled, ids = [], [], set()
    if root.is_symlink():
        return dict(api_version=API_VERSION, enabled=[], disabled=[dict(file='mods', reason='Mod directory must stay inside the workspace')])
    # The phone displays the web base and its mods; phone-specific additions are optional.
    directories = [root / 'web'] + ([root / 'phone'] if client == 'phone' else [])
    for directory in directories:
        if directory.is_symlink():
            disabled.append(dict(file=directory.name, reason='Mod directory must stay inside the workspace'))
            continue
        for path in sorted(directory.glob('*.json')):
            name = str(path.relative_to(root))
            try:
                if path.is_symlink() or not path.resolve().is_relative_to(root) or path.stat().st_size > 256_000:
                    raise ValueError('Mod must be a local JSON file under 256 KB')
                doc = validate(json.loads(path.read_text()))
                if doc['id'] in ids:
                    raise ValueError('Duplicate mod id')
                ids.add(doc['id'])
                if doc.get('enabled', True):
                    enabled.append(doc)
                else:
                    disabled.append(dict(file=name, reason='Disabled by user'))
            except (ValueError, OSError) as error:
                disabled.append(dict(file=name, reason=str(error)))
    return dict(api_version=API_VERSION, enabled=enabled, disabled=disabled)
