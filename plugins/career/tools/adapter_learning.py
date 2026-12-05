"""Publish user adapter layers without overwriting an installed command or note.

preview(clis, site, layer, edit, expected_revision=revision(...)) accepts
{files: {relative: UTF-8 text}, layer: {commands, notes, reader, ...}}. New file
references are relative to that generation. Omitted layer properties survive.
Commands need unique names, explicit site/browser/access/transport/help metadata
and matching static CLI declarations. Notes-only edits need no browser grant.

publish(clis, plan, context=opaque, execute=engine_callback) calls
execute(context, commit). The callback validates its existing lease/permission
scope and actually calls commit there. This module grants no browser authority,
executes no candidate code, clears no requests and produces no migration proof.

The atomic selector is career.json. Generation files and uniquely named root
import shims are prepared first; old paths stay untouched. Parent site
serialization also covers raw OpenCLI discovery during publication. Interrupted
preparation leaves only immutable, unselected artifacts. inspect() reconciles a
lost publication reply. rollback() prepares a new monotonically versioned layer
from a durable publication receipt; it never deletes artifacts or restores an
old approval/version. Runtime action permissions remain owned by sign-in.

The source revision covers all regular user files, including requirements and
generation content indexes, plus sign-in's current OpenCLI pin. Only .venv and
node_modules directories are opaque. Their literal location/link metadata is
historical preview inventory, never environment-byte or runtime verification.
Manifest source references and static imports cannot enter those directories.
Their actual executable dependencies still require the existing runtime checks
at use. Other symlinks, hidden candidate paths and unresolved source imports
are refused; no arbitrary folder is excluded from source freshness.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import secrets
import stat
import tempfile

from runtime import Refused, assert_writable
from site_adapters import SiteAdapters, identifier, opencli_version
from site_adapter_import import _js_imports
from site_port_protocol import javascript_knowledge, validate_port_artifacts


_LAYER_KEYS = {'commands', 'notes', 'reader', 'field_rules', 'field_resolver',
               'entry_resolver', 'schema_resolver', 'observer_descriptor',
               'stored_file_binding', 'searches', 'login', 'enabled', 'capabilities'}
_AUTHORITY = {'current_request_id', 'fill_digest', 'review_digest', 'material_digest',
              'grant', 'standinggrant', 'standing_grant', 'approved_at', 'approved_by',
              'authority', 'account', 'contextId'}
_OPERATIONS = {'search', 'detail', 'form', 'formfill', 'submit'}
_RUNTIME_DIRS = {'.venv', 'node_modules'}


def _fail(code, message):
    raise Refused('ADAPTER_LEARNING_' + code, message)


def _raw(value):
    try:
        return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()
    except (TypeError, ValueError) as error:
        raise Refused('ADAPTER_LEARNING_FORMAT', 'Learning plans contain JSON data only.') from error


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _signed(value):
    value = copy.deepcopy(value)
    value['digest'] = _sha(_raw(value))
    return value


def _verify(value):
    if not isinstance(value, dict) or not isinstance(value.get('digest'), str):
        _fail('PLAN', 'Use an exact previewed learning plan or receipt.')
    bare = {key: entry for key, entry in value.items() if key != 'digest'}
    if _sha(_raw(bare)) != value['digest']:
        _fail('PLAN', 'The previewed learning data changed.')


def _path(value):
    if (not isinstance(value, str) or not value or '\\' in value or '\0' in value or
            any(part in ('', '.', '..') for part in value.split('/')) or PurePosixPath(value).is_absolute()):
        _fail('PATH', 'Use a relative path inside the immutable adapter generation.')
    return value


def _source_path(value):
    if (not isinstance(value, str) or not value or '\\' in value or '\0' in value or
            PurePosixPath(value).is_absolute()):
        _fail('PATH', 'Source references must stay inside the adapter.')
    if _RUNTIME_DIRS.intersection(value.split('/')):
        _fail('SOURCE', 'Adapter source cannot resolve inside an opaque installed runtime directory.')
    return _path(posixpath.normpath(value))


def _candidate_path(value):
    _path(value)
    _source_path(value)
    if any(part.startswith('.') for part in PurePosixPath(value).parts) or value == 'generation.json':
        _fail('PATH', 'Candidate files cannot replace hidden paths, runtimes or the generated content index.')
    return value


def _site(clis, site):
    identifier(site)
    root = Path(clis).resolve()
    # Stock getCliManifestPath(root) selects this cache instead of scanning shims.
    cache = root.parent / 'cli-manifest.json'
    if cache.exists() or cache.is_symlink():
        _fail('DISCOVERY_CACHE', 'OpenCLI has a compiled discovery manifest; reconcile it through its owner before learning publication.')
    directory = root / site
    if directory.is_symlink() or not directory.is_dir():
        _fail('PATH', 'Learning requires an installed regular site directory.')
    return root, directory


def _files(directory):
    files, runtimes = {}, []

    def walk(fd, prefix=''):
        for name in sorted(os.listdir(fd)):
            relative = prefix + name
            mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
            if name in _RUNTIME_DIRS:
                if not (stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
                    _fail('PATH', 'Opaque runtime paths must be directories or literal directory links.')
                runtimes.append(dict(path=relative, kind='symlink' if stat.S_ISLNK(mode) else 'directory',
                    link_target=os.readlink(name, dir_fd=fd) if stat.S_ISLNK(mode) else None))
                continue
            if stat.S_ISDIR(mode):
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    walk(child, relative + '/')
                finally:
                    os.close(child)
            elif stat.S_ISREG(mode):
                child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
                with os.fdopen(child, 'rb') as stream:
                    files[relative] = stream.read()
            else:
                _fail('PATH', 'An adapter source closure requires regular files without symbolic links.')

    with _directory(directory) as fd:
        walk(fd)
    return files, runtimes


def _source_checks(files):
    """Resolve source references in the byte inventory, never in runtime trees."""
    try:
        manifest = json.loads(files['career.json'])
    except (KeyError, ValueError) as error:
        raise Refused('ADAPTER_LEARNING_SOURCE', 'The installed source manifest is unreadable.') from error
    layers = [manifest.get('platform')]
    selected = set()
    for kind in ('companies', 'applications'):
        group = manifest.get(kind, {})
        if not isinstance(group, dict):
            _fail('SOURCE', 'Layer collections must be source metadata objects.')
        layers.extend(group.values())
    for layer in layers:
        if not isinstance(layer, dict):
            _fail('SOURCE', 'A selected layer needs valid source metadata.')
        references = list(layer.get('notes', [])) if isinstance(layer.get('notes', []), list) else []
        references.extend(layer[key] for key in ('field_rules', 'searches') if isinstance(layer.get(key), str))
        for key in ('reader', 'observer_descriptor'):
            if isinstance(layer.get(key), dict) and 'path' in layer[key]:
                references.append(layer[key]['path'])
        for key in ('field_resolver', 'entry_resolver', 'schema_resolver'):
            if isinstance(layer.get(key), dict) and isinstance(layer[key].get('files'), dict):
                references.extend(layer[key]['files'])
        for name in references:
            name = _source_path(name)
            if name not in files:
                _fail('SOURCE', 'A manifest source dependency is absent from its byte inventory.')
            selected.add(name)
    roots = [name for name in files if '/' not in name and name.endswith('.js') and
             not name.endswith(('.d.js', '.test.js'))]
    queue, seen = [*roots, *selected], set()
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        if Path(name).suffix not in ('.js', '.mjs'):
            continue
        for dependency in _js_imports(files[name].decode()):
            path = _source_path(posixpath.join(posixpath.dirname(name), dependency))
            if path not in files:
                _fail('SOURCE', 'A static local import is absent from its byte inventory.')
            queue.append(path)
    for name, raw in files.items():
        parts = PurePosixPath(name).parts
        if len(parts) == 3 and parts[0] == 'revisions' and parts[-1] == 'generation.json':
            try:
                index = json.loads(raw)
            except ValueError as error:
                raise Refused('ADAPTER_LEARNING_SOURCE', 'The generation content index is unreadable.') from error
            prefix = str(PurePosixPath(name).parent) + '/'
            actual = {path[len(prefix):]: _sha(data) for path, data in files.items()
                      if path.startswith(prefix) and path != name}
            if (not isinstance(index, dict) or set(index) != {'version','kind','site','layer','files'} or
                    type(index['version']) is not int or index['version'] != 1 or
                    index['kind'] != 'adapter-learning-source' or index['site'] != manifest.get('site') or index['files'] != actual):
                _fail('SOURCE', 'The generation differs from its exact source content index.')
    return dict(entrypoints=sorted(roots), closure=sorted(seen),
        requirements=sorted(name for name in files if Path(name).name == 'package.json' or
                            Path(name).name.startswith('requirements') and name.endswith('.txt')),
        generations=sorted(name for name in files if len(PurePosixPath(name).parts) == 3 and
                           name.startswith('revisions/') and name.endswith('/generation.json')))


@contextmanager
def _directory(path, *, create=False):
    """Open each directory component without following a replaced link."""
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in Path(path).absolute().parts[1:]:
            if part in ('.', '..'):
                _fail('PATH', 'Publication directories must be canonical local paths.')
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _state(clis, site):
    root, directory = _site(clis, site)
    files, runtimes = _files(directory)
    sources = _source_checks(files)
    SiteAdapters(root).describe(site)
    hashes = {name: _sha(data) for name, data in files.items()}
    pin = opencli_version()
    return dict(files=files, hashes=hashes, runtime=pin, runtime_inventory=runtimes,
                source_cas=dict(version=1,files=hashes,runtime_pin=pin,**sources),
                revision=_sha(_raw(dict(files=hashes, runtime=pin))))


def revision(clis, site):
    """Hash non-runtime user files, the source manifest and the single tool pin."""
    return _state(clis, site)['revision']


def _layer(manifest, name, *, create=False):
    if name == 'platform':
        return manifest, 'platform'
    parts = name.split('/') if isinstance(name, str) else []
    if len(parts) != 2 or parts[0] not in ('companies', 'applications'):
        _fail('LAYER', 'Choose platform, companies/key or applications/key.')
    identifier(parts[1])
    if create:
        manifest.setdefault(parts[0], {})
    group = manifest.get(parts[0], {})
    if not isinstance(group, dict):
        _fail('LAYER', 'Adapter layer collections must be objects.')
    return group, parts[1]


def _no_authority(value):
    if isinstance(value, dict):
        if set(value) & _AUTHORITY:
            _fail('AUTHORITY', 'Adapter knowledge cannot supply grants or current-request authority.')
        for entry in value.values():
            _no_authority(entry)
    elif isinstance(value, list):
        for entry in value:
            _no_authority(entry)


def _selected(root, site, layer):
    kwargs = {}
    if layer.startswith('companies/'):
        kwargs['company'] = layer.split('/')[1]
    elif layer.startswith('applications/'):
        kwargs['application'] = layer.split('/')[1]
    return SiteAdapters(root).describe(site, **kwargs)


def _check_layers(root, site, manifest):
    adapter = SiteAdapters(root)
    adapter.describe(site)
    for company in manifest.get('companies', {}):
        adapter.describe(site, company=company)
    for application in manifest.get('applications', {}):
        adapter.describe(site, application=application)
        for company in manifest.get('companies', {}):
            adapter.describe(site, company=company, application=application)


def _prepare(clis, site, layer, current, manifest, additions, before_layer, kind, request):
    hashes = {name: _sha(raw) for name, raw in additions.items()}
    manifest_bytes = _raw(manifest)
    combined = {**current['files'], **additions, 'career.json': manifest_bytes}
    _source_checks(combined)
    combined_hashes = {name: _sha(raw) for name, raw in sorted(combined.items())}
    after = _sha(_raw(dict(files=combined_hashes, runtime=current['runtime'])))
    with tempfile.TemporaryDirectory(prefix='career-learning-preview-') as temporary:
        candidate = Path(temporary) / site
        for name, raw in combined.items():
            path = candidate / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        _check_layers(candidate.parent, site, manifest)
        knowledge = _selected(candidate.parent, site, layer)
    return _signed(dict(version=1, kind=kind, site=site, layer=layer, request=request,
        expected_revision=current['revision'], runtime=current['runtime'],
        source_cas=current['source_cas'],
        runtime_inventory=current['runtime_inventory'],
        before_files=current['hashes'], before_manifest=current['files']['career.json'].decode(),
        before_layer=before_layer, manifest=manifest,
        files={name: raw.decode() for name, raw in additions.items()}, file_hashes=hashes,
        revision_after=after, registration_needs=knowledge['registration_needs'],
        notes=[dict(layer=row['layer'], path=row['path'], sha256=_sha(row['text'].encode())) for row in knowledge['notes']],
        help={operation: spec['help'] for operation, spec in knowledge['commands'].items()}))


def preview(clis, site, layer, edit, *, expected_revision):
    """Validate a new logical layer in a private copy; never execute its code."""
    edit = json.loads(_raw(edit))
    current = _state(clis, site)
    if current['revision'] != expected_revision:
        _fail('STALE', 'The installed adapter changed; preview against its current revision.')
    if not isinstance(edit, dict) or set(edit) != {'files', 'layer'} or not isinstance(edit['layer'], dict):
        _fail('FORMAT', 'Supply a file map and an explicit layer metadata patch.')
    if set(edit['layer']) - _LAYER_KEYS:
        _fail('FORMAT', 'The learning patch contains unsupported layer metadata.')
    _no_authority(edit['layer'])
    patch = copy.deepcopy(edit['layer'])
    files = validate_port_artifacts(edit['files'])
    for name in files:
        _candidate_path(name)
    if not files and not patch:
        _fail('FORMAT', 'Learning needs a concrete code or notes change.')
    commands = patch.get('commands', {})
    if not isinstance(commands, dict) or set(commands) - _OPERATIONS:
        _fail('FORMAT', 'Use the existing career command operations.')
    declarations = []
    for name, text in files.items():
        if Path(name).suffix in ('.js', '.mjs'):
            declarations.extend(javascript_knowledge(text, 'commands'))
    if any('aliases' in row for row in declarations):
        _fail('COMMAND', 'Learned CLI declarations cannot add aliases or unknown metadata keys.')
    existing = []
    for name, raw in current['files'].items():
        if Path(name).suffix in ('.js', '.mjs'):
            existing.extend(javascript_knowledge(raw.decode(), 'commands'))
    existing_keys = set()
    if commands:
        for row in existing:
            if not isinstance(row.get('site'), str) or not isinstance(row.get('name'), str):
                _fail('COMMAND', 'The installed command keyspace needs static namespace and name metadata.')
            aliases = row.get('aliases', [])
            if not isinstance(aliases, list) or any(not isinstance(alias, str) for alias in aliases):
                _fail('COMMAND', 'The installed alias keyspace is not statically known.')
            existing_keys.add((row['site'], row['name']))
            existing_keys.update((row['site'], alias.strip()) for alias in aliases if alias.strip())
    names = set()
    for operation, spec in commands.items():
        if (not isinstance(spec, dict) or spec.get('site') != site or type(spec.get('browser')) is not bool or
                spec.get('access') != ('write' if operation in ('formfill', 'submit') else 'read') or
                spec.get('transport') != ('sign-in' if spec['browser'] else 'public') or
                not spec['browser'] and operation not in ('search', 'detail') or
                not isinstance(spec.get('help'), str) or not spec['help'].strip()):
            _fail('COMMAND', 'Declare exact namespace, browser, access, transport and command help.')
        if spec['browser'] and (not isinstance(spec.get('domain'), str) or
                not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+', spec['domain'])):
            _fail('COMMAND', 'Browser commands require their explicit HTTPS hostname.')
        identifier(spec.get('name'))
        identity = (site, spec['name'])
        if identity in names or identity in existing_keys:
            _fail('COMMAND', 'Learning commands need new unique names; installed command files are immutable.')
        names.add(identity)
        if any(row.get('site') == site and row.get('name') == spec['name'] and row.get('description') != spec['help'] for row in declarations):
            _fail('COMMAND', 'Command help must match its emitted CLI description.')
    if {(row.get('site'), row.get('name')) for row in declarations} != names:
        _fail('COMMAND', 'Every emitted CLI declaration must be selected by the layer command patch.')
    validate_port_artifacts(files, commands=commands)
    manifest = json.loads(current['files']['career.json'])
    group, key = _layer(manifest, layer, create=True)
    before = copy.deepcopy(group.get(key))
    target = copy.deepcopy(before or dict(version=0, commands={}, notes=[]))
    number = target.get('version')
    if type(number) is not int or number < 0:
        _fail('FORMAT', 'The existing layer needs a valid version.')
    generation = 'revisions/' + _sha(_raw(dict(expected_revision=expected_revision, layer=layer, edit=edit)))
    additions = {generation + '/' + name: text.encode() for name, text in files.items()}
    additions[generation + '/generation.json'] = _raw(dict(version=1, kind='adapter-learning-source', site=site,
        layer=layer, files={name:_sha(text.encode()) for name,text in files.items()}))

    def file_ref(name):
        _candidate_path(name)
        if name not in files:
            _fail('PATH', 'Changed metadata may reference only supplied generation files.')
        return generation + '/' + name

    for property_, value in patch.items():
        if property_ == 'commands':
            target['commands'] = {**target.get('commands', {}), **value}
        elif property_ == 'notes':
            if not isinstance(value, list):
                _fail('FORMAT', 'Declare short notes as a list of supplied files.')
            target[property_] = [file_ref(name) for name in value]
        elif property_ in ('reader', 'observer_descriptor'):
            if not isinstance(value, dict):
                _fail('FORMAT', 'Reader and observer metadata require a file path and digest.')
            target[property_] = {**value, 'path': file_ref(value.get('path'))}
        elif property_ in ('field_rules', 'searches'):
            target[property_] = file_ref(value)
        elif property_ in ('field_resolver', 'entry_resolver', 'schema_resolver'):
            if not isinstance(value, dict) or not isinstance(value.get('files'), dict):
                _fail('FORMAT', 'Data resolver metadata must declare its exact file closure.')
            target[property_] = {**value, 'files': {file_ref(name): digest for name, digest in value['files'].items()}}
        else:
            target[property_] = value
    target['version'] = number + 1
    group[key] = target
    if not target.get('notes'):
        _fail('NOTES', 'A learned layer needs short notes with its command guidance.')
    if commands:
        entries = [name for name, text in files.items() if Path(name).suffix in ('.js', '.mjs') and
                   javascript_knowledge(text, 'commands')]
        # Stock discovery scans root files for this token before importing them.
        shim = '// cli() declarations live in the immutable static import closure.\n'
        shim += '\n'.join('import ' + json.dumps('./' + generation + '/' + name) + ';' for name in entries) + '\n'
        additions['learned-' + generation.split('/')[1] + '.js'] = shim.encode()
    if any(name in current['files'] for name in additions):
        _fail('EXISTS', 'The generation is already installed; inspect its publication instead of overwriting it.')
    return _prepare(clis, site, layer, current, manifest, additions, before, 'publish', edit)


def _storage(root, site):
    base = root / '.career-learning' / site
    if (root / '.career-learning').is_symlink() or base.is_symlink():
        _fail('PATH', 'Learning receipts must stay in their private local directory.')
    return base


@contextmanager
def _lock(root, site):
    base = _storage(root, site)
    assert_writable(base)
    with _directory(base, create=True) as parent:
        fd = os.open('publish.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield base
        finally:
            os.close(fd)


def _atomic(path, data):
    with _directory(path.parent) as parent:
        name = '.learning-' + secrets.token_hex(16)
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            try:
                os.unlink(name, dir_fd=parent)
            except FileNotFoundError:
                pass


def _immutable_file(path, data):
    with _directory(path.parent, create=True) as parent:
        try:
            fd = os.open(path.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        except FileExistsError:
            return  # _before verifies the exact bytes again before switching.
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(parent)


def _before(clis, plan):
    state = _state(clis, plan['site'])
    if state['runtime'] != plan['runtime']:
        _fail('STALE', 'The installed runtime pin changed; preview again.')
    actual = dict(state['hashes'])
    for name, digest in plan['file_hashes'].items():
        if name in actual and name not in plan['before_files']:
            if actual[name] != digest:
                _fail('STALE', 'An unselected generation differs from the preview.')
            actual.pop(name)
    if actual != plan['before_files']:
        _fail('STALE', 'The adapter source, notes or manifest changed after preview.')


def _revalidate(root, plan):
    """A caller can recompute a digest; repeat validation rather than trusting it."""
    _before(root, plan)
    state = _state(root, plan['site'])
    with tempfile.TemporaryDirectory(prefix='career-learning-recheck-') as temporary:
        directory = Path(temporary) / plan['site']
        for name in plan['before_files']:
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(state['files'][name])
        if plan['kind'] == 'publish':
            checked = preview(directory.parent, plan['site'], plan['layer'], plan['request'],
                              expected_revision=plan['expected_revision'])
        else:
            receipt = plan['request']
            _verify(receipt)
            stored = _storage(root, plan['site']) / (receipt['digest'] + '.json')
            if stored.is_symlink() or not stored.is_file():
                _fail('RECEIPT', 'Rollback requires its durable publication receipt.')
            target = _storage(directory.parent, plan['site']) / stored.name
            target.parent.mkdir(parents=True)
            target.write_bytes(stored.read_bytes())
            checked = rollback(directory.parent, receipt, expected_revision=plan['expected_revision'])
    # These are historical diagnostics, not a claim about the current environment.
    checked['runtime_inventory'] = copy.deepcopy(plan['runtime_inventory'])
    checked = _signed({key:value for key,value in checked.items() if key != 'digest'})
    if _raw(checked) != _raw(plan):
        _fail('PLAN', 'The publication differs from a freshly validated preview.')


def _receipt(plan):
    return _signed(dict(version=1, kind='adapter-learning', site=plan['site'], layer=plan['layer'],
        plan_digest=plan['digest'], revision_before=plan['expected_revision'], revision_after=plan['revision_after'],
        before_layer=plan['before_layer'], manifest_sha256=_sha(_raw(plan['manifest'])),
        files=plan['file_hashes'], registration_needs=plan['registration_needs'], notes=plan['notes'], help=plan['help']))


def publish(clis, plan, *, context, execute):
    """Ask the owned engine to commit this exact plan in its current scope."""
    plan = json.loads(_raw(plan))
    _verify(plan)
    if plan.get('version') != 1 or plan.get('kind') not in ('publish', 'rollback') or not callable(execute):
        _fail('CONTEXT', 'Publication needs the existing engine execute callback.')
    root, directory = _site(clis, plan['site'])
    if {name: _sha(text.encode()) for name, text in plan['files'].items()} != plan['file_hashes']:
        _fail('PLAN', 'Generation files differ from their previewed hashes.')
    for name in plan['files']:
        _path(name)
    _revalidate(root, plan)
    called, receipt, active, failure = False, None, True, None

    def commit():
        nonlocal called, receipt, failure
        if not active or called:
            _fail('REPLAY', 'A publication callback may commit only once.')
        called = True
        with _lock(root, plan['site']) as base:
            _before(root, plan)
            prepared = _receipt(plan)
            for name, text in plan['files'].items():
                path = directory / name
                assert_writable(path)
                _immutable_file(path, text.encode())
            _before(root, plan)
            _atomic(base / (prepared['digest'] + '.json'), _raw(prepared))
            _atomic(directory / 'career.json', _raw(plan['manifest']))
            if revision(root, plan['site']) != plan['revision_after']:
                _fail('UNCERTAIN', 'Inspect the selected generation; its publication receipt is durable.')
            receipt = prepared
        return copy.deepcopy(receipt)

    def attempt():
        nonlocal failure
        try:
            return commit()
        except Exception as error:
            failure = error
            raise

    try:
        execute(context, attempt)
    finally:
        active = False
    if failure is not None:
        raise failure
    if not called or receipt is None:
        _fail('CONTEXT', 'The engine callback must perform the commit in its owned scope.')
    return copy.deepcopy(receipt)


def inspect(clis, plan):
    """Read selection after a lost reply; never publish or retry an action."""
    _verify(plan)
    plan = json.loads(_raw(plan))
    root, _ = _site(clis, plan['site'])
    state = _state(root, plan['site'])
    selected = state['revision'] == plan['revision_after']
    receipt = _receipt(plan)
    path = _storage(root, plan['site']) / (receipt['digest'] + '.json')
    durable = path.is_file() and not path.is_symlink() and path.read_bytes() == _raw(receipt)
    return dict(version=1, site=plan['site'], plan_digest=plan['digest'], selected=selected,
                revision=state['revision'], manifest_matches=state['hashes'].get('career.json') == _sha(_raw(plan['manifest'])),
                receipt=receipt if selected and durable else None)


def rollback(clis, receipt, *, expected_revision):
    """Preview restoration as a new version; caller publishes through execute."""
    _verify(receipt)
    root, _ = _site(clis, receipt['site'])
    stored = _storage(root, receipt['site']) / (receipt['digest'] + '.json')
    if stored.is_symlink() or not stored.is_file() or stored.read_bytes() != _raw(receipt):
        _fail('RECEIPT', 'Rollback requires the exact durable publication receipt.')
    current = _state(root, receipt['site'])
    if current['revision'] != expected_revision or current['revision'] != receipt['revision_after']:
        _fail('STALE', 'Rollback must start at the unchanged published revision.')
    manifest = json.loads(current['files']['career.json'])
    group, key = _layer(manifest, receipt['layer'], create=True)
    before = copy.deepcopy(group[key])
    prior = copy.deepcopy(receipt['before_layer'])
    if prior is None:
        prior = dict(commands={}, notes=[])
    prior['version'] = before['version'] + 1
    group[key] = prior
    return _prepare(root, receipt['site'], receipt['layer'], current, manifest, {}, before, 'rollback', receipt)
