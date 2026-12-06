"""Build proposed source-material metadata from trusted importer observations.

No copies, scans, source execution, activation or prepared files. The importer
captures actual copy observations; this module checks their correspondence.
"""
from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
import functools
import hashlib
import json
from pathlib import PurePosixPath
import posixpath

import migration
from runtime import Refused
from source_materials import _Root, validate_binding


_LAYOUT = dict(here='source-module-parent', harness='here.parent', career='harness.parent',
               cwd='explicit-context-or-unbound', home='explicit-context-or-unbound')
_FIELDS = ('resume_pdf', 'portfolio_pdf', 'resume_source')


def _fail(message):
    raise Refused('SOURCE_MATERIAL_BUILD', message)


def _checked(operation):
    @functools.wraps(operation)
    def checked(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError) as error:
            raise Refused('SOURCE_MATERIAL_BUILD', 'The reviewed material copy evidence is missing or malformed.') from error
    return checked


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _relative(value):
    if (not isinstance(value, str) or not value or '\\' in value or '\0' in value
            or value.startswith('/') or any(p in ('', '.', '..') for p in value.split('/'))):
        _fail('Use exact root-relative source and artifact paths.')
    return value


def _plan(plan):
    if (not isinstance(plan, dict) or plan.get('version') != 1 or plan.get('layout') not in ('career', 'harness')
            or plan.get('digest') != migration.digest({k:v for k,v in plan.items() if k != 'digest'})):
        _fail('Use the unchanged reviewed migration plan.')
    source = plan['source']
    if not isinstance(source, str) or not source.startswith('/') or posixpath.normpath(source) != source or source == '/':
        _fail('The reviewed source must have an explicit original absolute namespace.')
    rows = plan['files']
    if not isinstance(rows, list) or len({row['path'] for row in rows}) != len(rows):
        _fail('Original inventory paths must be distinct.')
    for row in rows:
        _relative(row['path'])
    for mapping in plan['mappings']:
        _relative(mapping['source']); _relative(mapping['target'])
    # This is the importer's collision rule, including overlapping destinations.
    migration._check_destination_paths(rows, plan['mappings'])
    for row in rows:
        if row['kind'] not in ('file', 'directory') and migration._mapped_relative(plan, row['path']) is not None:
            _fail('An opaque original entry cannot belong to an active mapping; resolve it before importing.')
    return {row['path']:row for row in rows}


@dataclass(frozen=True)
class CopyObservation:
    """Immutable correspondence receipt, not independent filesystem attestation."""
    _payload: bytes


@_checked
def verified_copy(plan, *, backup_path, source_observation, backup_observation, mapped_observations):
    """Consume inventories already observed by migration._verify/_native.

    A mapped row is {source, target, source_row, files}. Directory files are the
    existing inventory(copied) rows. A singleton uses one actual target row with
    path='', kind='file', mode, size, sha256. No path is read by this function.
    """
    known = _plan(plan)
    _relative(backup_path)
    if not backup_path.startswith('.private/backups/') or len(PurePosixPath(backup_path).parts) < 4:
        _fail('The verified source copy must remain in the private import backup.')
    if source_observation != plan['files'] or backup_observation != plan['files']:
        _fail('Source and backup observations must exactly match the reviewed inventory.')
    if not isinstance(mapped_observations, list) or len(mapped_observations) != len(plan['mappings']):
        _fail('Every reviewed mapping needs its actual copy observation.')
    observed = {}
    for row in mapped_observations:
        if not isinstance(row, dict) or set(row) != {'source', 'target', 'source_row', 'files'}:
            _fail('Mapped observations must retain the original row and actual target inventory.')
        key = (row['source'], row['target'])
        if key in observed or row['source_row'] != known.get(row['source']):
            _fail('A mapped observation must identify one exact original inventory row.')
        source_row = row['source_row']
        if not isinstance(row['files'], list):
            _fail('Observe actual target file metadata before material normalization.')
        actual = {item['path']:item for item in row['files']}
        if len(actual) != len(row['files']):
            _fail('Copied inventory paths must be distinct.')
        if source_row['kind'] == 'file':
            expected = dict(source_row, path='')
            if row['files'] != [expected]:
                _fail('A copied singleton must retain its observed mode, size and raw SHA256.')
        elif source_row['kind'] == 'directory':
            prefix = row['source']+'/'
            for name, original in known.items():
                if name.startswith(prefix) and actual.get(name[len(prefix):]) != dict(original, path=name[len(prefix):]):
                    _fail('A copied directory differs from its exact forward source inventory.')
        else:
            _fail('Linked or special active sources need explicit importer resolution.')
        observed[key] = row
    if set(observed) != {(m['source'], m['target']) for m in plan['mappings']}:
        _fail('Copy observations cannot substitute another mapping.')
    return CopyObservation(_encoded(dict(version=1, plan_digest=plan['digest'], backup_path=backup_path,
        source_inventory_digest=_sha(_encoded(source_observation)), backup_inventory_digest=_sha(_encoded(backup_observation)),
        mapped_observations=mapped_observations)))


def _read(root, relative, expected=None):
    raw, current = root.read(_relative(relative))
    if expected is not None and {k:current[k] for k in ('sha256', 'size')} != {k:expected[k] for k in ('sha256', 'size')}:
        _fail('The bounded source evidence differs from its verified inventory entry.')
    return raw, dict(path=relative, sha256=_sha(raw), size=len(raw))


def _roots(plan, module):
    required = 'harness/tools/apply.py' if plan['layout'] == 'harness' else 'tools/apply.py'
    if module != required:
        _fail('The recognized root layout requires its original plan-relative tools/apply.py.')
    harness = str(PurePosixPath(plan['source'])/PurePosixPath(module).parent.parent)
    career = str(PurePosixPath(harness).parent)
    if career == '/':
        _fail('A source material namespace cannot bind the filesystem root.')
    return dict(career=dict(namespace=career, state='bound'), harness=dict(namespace=harness, state='bound'),
        cwd=dict(namespace='/unbound-original-cwd/'+plan['digest'], state='unbound'),
        home=dict(namespace='/unbound-original-home/'+plan['digest'], state='unbound'))


def _policy(plan, policy, readset, module_raw):
    if policy != plan.get('adapters', {}).get('conversion', {}).get('proposed_source_policy') or not isinstance(policy, dict):
        _fail('Use the source policy already bound into this reviewed adapter plan.')
    if (policy.get('source_files', {}).get('apply.py') != _sha(module_raw)
            or not isinstance(readset, (str, bytes))):
        _fail('The original module must match both the source index and reviewed policy bytes.')
    raw = readset.encode() if isinstance(readset, str) else readset
    reference = policy['readset']
    if _sha(raw) != reference['sha256'] or policy['files'].get(reference['path']) != _sha(raw):
        _fail('The source readset must match the exact reviewed raw artifact hash.')
    data = json.loads(raw)
    if (data.get('version') != 1 or data.get('filesystem_version') != 2 or data.get('helper') != 'select-material'
            or data.get('root_layout') != _LAYOUT or set(data['operations']) != set(policy['operations'])):
        _fail('Use the gated filesystem-v2 material root layout.')
    # AST only: these anchors and symbol hashes must be those in the raw module,
    # not caller-supplied labels detached from the compiled source readset.
    tree = ast.parse(module_raw)
    assignments = {target.id:node.value for node in tree.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    for name, expression in [('HERE', 'Path(__file__).resolve().parent'), ('HARNESS', 'HERE.parent'), ('CAREER', 'HARNESS.parent')]:
        if name not in assignments or ast.dump(assignments[name]) != ast.dump(ast.parse(expression, mode='eval').body):
            _fail('The raw source no longer has the recognized root layout.')
    nodes = {node.name:node for node in tree.body if isinstance(node, ast.FunctionDef)}
    for kind in policy['operations']:
        source = data['sources'][kind]
        node = nodes.get(source['symbol'])
        if source['source'] != 'apply.py' or node is None or _sha(ast.unparse(node).encode()) != source['source_sha256']:
            _fail('The source readset no longer matches its original material symbol.')
    return data


@_checked
def preview(home, plan, *, copy_observation, source_module, policy, readset, records=()):
    """Return proposed metadata artifacts and honest pending links; write nothing.

    records contains {source: exact plan-relative raw JSON, active: actual
    normalized root-relative JSON}. The active path must be its forward mapping.
    Material bytes are not read here; runtime SourceMaterials owns current reads.
    """
    known = _plan(plan)
    if not isinstance(copy_observation, CopyObservation):
        _fail('Use verified_copy with the existing importer observations.')
    observed = json.loads(copy_observation._payload)
    if observed['plan_digest'] != plan['digest']:
        _fail('Copy evidence belongs to another reviewed plan.')
    backup = observed['backup_path']
    root = _Root(home)
    _relative(source_module)
    module_raw, module_evidence = _read(root, backup+'/'+source_module, known[source_module])
    _policy(plan, policy, readset, module_raw)
    roots = _roots(plan, source_module)
    career = roots['career']['namespace']
    prefix = '' if plan['layout'] == 'harness' else PurePosixPath(plan['source']).name+'/'
    index = dict(version=1, root_namespace=career, files={}, directories=[''])
    for path, row in known.items():
        name = prefix+path
        if row['kind'] == 'file':index['files'][name] = {k:row[k] for k in ('sha256', 'size')}
        elif row['kind'] == 'directory':index['directories'].append(name)
    if prefix:index['directories'].append(prefix.rstrip('/'))
    index['directories'] = sorted(set(index['directories']))
    mounts = []
    for mapping in plan['mappings']:
        if mapping['target'].startswith('.'):
            continue
        mounts.append(dict(id='map-'+str(len(mounts)), virtual_prefix=career+'/'+prefix+mapping['source'],
            source_prefix=prefix+mapping['source'], logical_prefix=mapping['target'], lookup=True,
            glob_patterns=['*.pdf'] if known[mapping['source']]['kind'] == 'directory' else []))
    origins = []
    for path, row in known.items():
        if row['kind'] != 'file':continue
        target = migration._mapped_relative(plan, path)
        if target is None or target.as_posix().startswith('.'):continue
        candidates = [m for m in mounts if prefix+path == m['source_prefix'] or (prefix+path).startswith(m['source_prefix']+'/')]
        if not candidates:continue
        mount = max(candidates, key=lambda m:len(PurePosixPath(m['source_prefix']).parts))
        identity = 'origin-'+_sha((prefix+path).encode())
        origins.append(dict(id=identity, original_relative=prefix+path, virtual_path=career+'/'+prefix+path,
            logical_path=target.as_posix(), mapping_id=mount['id'], canonical_origin=identity,
            imported={k:row[k] for k in ('sha256', 'size')}))
    virtuals = {row['virtual_path']:row for row in origins}
    opaque = [copy.deepcopy(row) for row in known.values() if row['kind'] not in ('file', 'directory')]
    links, evidence = [], []
    pending = [dict(code='SOURCE_MATERIAL_NEGATIVE_COVERAGE_HELD', source=row['path'], kind=row['kind'],
        reason='The source index cannot represent this opaque original identity; copied-source negative coverage is withheld.')
        for row in opaque]
    posting_ids, source_records = set(), set()
    for reference in records:
        if not isinstance(reference, dict) or set(reference) != {'source', 'active'}:
            _fail('Record references need their original and actual normalized paths.')
        source, active = _relative(reference['source']), _relative(reference['active'])
        mapped = migration._mapped_relative(plan, source)
        if (source in source_records or mapped is None or mapped.as_posix() != active
                or PurePosixPath(active).parent != PurePosixPath('data/postings') or not active.endswith('.json')):
            _fail('An actual normalized record must retain its explicit forward source path.')
        source_records.add(source)
        raw, raw_proof = _read(root, backup+'/'+source, known[source])
        current, current_proof = _read(root, active)
        before, after = json.loads(raw), json.loads(current)
        posting_id = before['id']
        if not isinstance(posting_id, str) or not posting_id or after['id'] != posting_id or posting_id in posting_ids:
            _fail('Original and normalized posting identities must match exactly once.')
        posting_ids.add(posting_id)
        old, new = before.get('materials') or {}, after.get('materials') or {}
        if not isinstance(old, dict) or not isinstance(new, dict):_fail('Record materials must remain explicit objects.')
        fields = []
        for key in _FIELDS:
            if key not in old and key not in new:continue
            literal, active_value = old.get(key), new.get(key)
            if literal is not None and not isinstance(literal, str):_fail('Original material literals must be strings or null.')
            origin = virtuals.get(posixpath.normpath(literal)) if literal and literal.startswith('/') else None
            if origin:
                active_spellings = [literal, origin['logical_path']]
                mount = next(m for m in mounts if m['id'] == origin['mapping_id'])
                # _native preserves the workspace's applications/ record alias.
                # Derive it forward from this original, never from a destination.
                if (plan['layout'] == 'harness' and mount['source_prefix'] == 'applications'
                        and mount['logical_prefix'] == 'data/applications'
                        and origin['original_relative'].startswith('applications/')):
                    active_spellings.append(origin['original_relative'])
                if active_value not in active_spellings:origin = None
            field = dict(field='materials.'+key, source_literal=literal, active_value=copy.deepcopy(active_value),
                         origin_id=origin['id'] if origin else None)
            fields.append(field)
            if origin is None and (literal or active_value):
                pending.append(dict(code='SOURCE_MATERIAL_RECORD_UNRESOLVED', posting_id=posting_id,
                    field=field['field'], source=source, reason='This record reference has no proven absolute forward origin; relative resolution remains with the compiled source policy.'))
        links.append(dict(posting_id=posting_id, fields=fields))
        evidence.append(dict(posting_id=posting_id, source=dict(path=source, version=before.get('version'),
            **{k:raw_proof[k] for k in ('sha256', 'size')}),
            backup_path=raw_proof['path'], active=current_proof, fields=[dict(field,
                forward_origin=copy.deepcopy(next((o for o in origins if o['id'] == field['origin_id']), None))) for field in fields]))
    identity = 'import-'+_sha(_encoded(dict(plan=plan['digest'], backup=backup)))[:24]
    directory = str(PurePosixPath(backup).parent)
    index_path = directory+'/source-index.json'
    index_raw = _encoded(index)
    binding = dict(version=1, id=identity,
        provenance=dict(kind='reviewed-import', plan_digest=plan['digest'], source_index_digest=_sha(index_raw)),
        source_index=dict(path=index_path, sha256=_sha(index_raw)), roots=roots, mounts=mounts,
        origins=origins, record_links=links, negative_capabilities=[] if opaque else [dict(id='copied-source',
            virtual_prefix=plan['source'], source_prefix=prefix.rstrip('/'), logical_prefix=backup)])
    binding = validate_binding(binding, index)
    binding_path = '.private/material-source-bindings/'+identity+'.json'
    proof = dict(version=1, plan_digest=plan['digest'], copy_observation_sha256=_sha(copy_observation._payload),
        source_module=dict(source=source_module, **module_evidence), readset=copy.deepcopy(policy['readset']),
        opaque_entries=opaque, records=evidence)
    artifacts = {index_path:index_raw.decode(), binding_path:_encoded(binding).decode(),
                 directory+'/material-binding-evidence.json':_encoded(proof).decode()}
    return dict(files={path:_sha(text.encode()) for path,text in artifacts.items()}, artifacts=artifacts,
                proposed_binding=dict(path=binding_path, sha256=_sha(artifacts[binding_path].encode())), pending=pending)
