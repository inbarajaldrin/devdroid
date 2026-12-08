"""Versioned client extensions; loading reads data/source but never executes it."""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from runtime import Refused

API_VERSION = 3
SUPPORTED_VERSIONS = (1, 2, 3)
# Versions 2 and 3 share the manifest shape; 3 adds presentation vocabulary checked in the web runtime.
CODE_VERSIONS = (2, 3)
ID = re.compile(r'^[a-z][a-z0-9-]{0,63}$')
FIELDS = {'company', 'title', 'status', 'location', 'first_seen', 'id'}
SLOTS = {'tabs', 'panels', 'columns', 'actions', 'grouping'}


def _text(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 4000:
        raise ValueError('Invalid ' + name)
    return value


def validate(doc):
    if not isinstance(doc, dict) or type(doc.get('api_version')) is not int or doc['api_version'] not in SUPPORTED_VERSIONS:
        raise ValueError('Incompatible mod API; supported versions are 1, 2 and 3')
    if not isinstance(doc.get('id'), str) or not ID.fullmatch(doc['id']):
        raise ValueError('Invalid mod id')
    if doc['api_version'] in CODE_VERSIONS:
        if set(doc) - {'id', 'api_version', 'label', 'enabled', 'module', 'tabs'}:
            raise ValueError('Unknown mod property')
        if 'enabled' in doc and type(doc['enabled']) is not bool:
            raise ValueError('enabled must be boolean')
        _text(doc.get('label', doc['id']), 'label')
        module = _text(doc.get('module'), 'module')
        if (Path(module).is_absolute() or '\\' in module or '\0' in module or
                any(part in ('', '.', '..') for part in module.split('/')) or not module.endswith('.js')):
            raise ValueError('Choose a relative JavaScript module inside its mod directory')
        tabs = doc.get('tabs', [])
        if not isinstance(tabs, list) or len(tabs) > 50:
            raise ValueError('Invalid tabs')
        ids = set()
        for tab in tabs:
            if (not isinstance(tab, dict) or set(tab) != {'id', 'label'} or
                    not isinstance(tab['id'], str) or not ID.fullmatch(tab['id']) or tab['id'] in ids):
                raise ValueError('Invalid or duplicate extension id')
            ids.add(tab['id'])
            _text(tab['label'], 'label')
        return doc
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
    enabled, disabled, ids, routes = [], [], set(), set()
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
                    own_routes = {doc['id'] + '--' + tab['id'] for tab in doc.get('tabs', [])}
                    if routes.intersection(own_routes):
                        raise ValueError('Duplicate mod tab route')
                    if doc['api_version'] in CODE_VERSIONS:
                        module = directory / doc['module']
                        if (not module.resolve().is_relative_to(directory.resolve()) or
                                any(part.is_symlink() for part in (module, *module.parents)) or
                                not module.is_file() or module.stat().st_size > 256_000):
                            raise ValueError('Mod module must be a local regular file under 256 KB without links')
                        raw = module.read_bytes()
                        if not raw or len(raw) > 256_000:
                            raise ValueError('Mod module must be nonempty and under 256 KB')
                        doc['runtime'] = dict(source=raw.decode('utf-8'), sha256=hashlib.sha256(raw).hexdigest(), file=name)
                    routes.update(own_routes)
                    enabled.append(doc)
                else:
                    disabled.append(dict(file=name, reason='Disabled by user'))
            except (ValueError, OSError) as error:
                disabled.append(dict(file=name, reason=str(error)))
    return dict(api_version=API_VERSION, enabled=enabled, disabled=disabled)
