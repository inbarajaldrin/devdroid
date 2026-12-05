"""Preview, copy, verify and switch legacy jobs data into the standard career home.

No source code is executed. Side effects outside storage are explicit operations,
reviewed with the plan and journaled before invocation. Failed homes are retained.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import uuid

import runtime
from runtime import CODE, Refused, locked, now, read_json, write_json, write_text


def standard_home():
    return _safe_root(Path.home() / '.devdroid/career')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory(root):
    """All bytes, including unknown evidence; never traverse a link or special file."""
    root = Path(root)
    rows = []
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        row = {'path': path.relative_to(root).as_posix(), 'mode': stat.S_IMODE(info.st_mode)}
        if stat.S_ISLNK(info.st_mode) or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise Refused('MIGRATION_LINK', 'Resolve links and special files in the source before importing: ' + row['path'])
        row['kind'] = 'directory' if path.is_dir() else 'file'
        if row['kind'] == 'file':
            row.update(size=info.st_size, sha256=checksum(path))
        rows.append(row)
    return rows


def _safe_root(path):
    path = Path(path).expanduser().absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise Refused('MIGRATION_PATH', 'Migration paths must not traverse symbolic links.')
    return path.resolve()


def _roots(source, destination):
    source, destination = _safe_root(source), _safe_root(destination)
    if destination != standard_home():
        raise Refused('MIGRATION_HOME', 'Import into ~/.devdroid/career; custom homes are not a per-plugin setup choice.')
    if (not source.is_dir() or source == destination or source.is_relative_to(destination)
            or destination.is_relative_to(source) or source == CODE or source.is_relative_to(CODE)
            or CODE.is_relative_to(source)):
        raise Refused('MIGRATION_PATH', 'Choose a legacy data folder outside the plugin and standard home.')
    return source, destination


def _mappings(source, harness):
    pairs = [('harness/data', 'data'), ('applications', 'data/applications'),
             ('harness/profile.yml', 'profile.yml'), ('harness/settings.json', 'settings.json'),
             ('harness/companies.yml', 'companies.yml'), ('harness/WRITING.md', 'writing.md'),
             ('harness/STATE.md', 'rulings.md'), ('harness/resume', 'resume'),
             ('base/cv', 'resume/legacy'), ('_templates', 'resume/templates'),
             ('harness/answers', 'answers'), ('harness/screening_rules.yaml', 'answers/screening_rules.yaml'),
             ('applications/ANSWERS_INDEX.json', 'answers/ANSWERS_INDEX.json'),
             ('applications/ANSWERS_INDEX.md', 'answers/ANSWERS_INDEX.md'),
             ('harness/.private', '.private'), ('harness/roles', 'roles'), ('harness/mods', 'mods')]
    if not harness:
        pairs = [(name, name) for name in ('data', 'profile.yml', 'settings.json', 'companies.yml',
                  'writing.md', 'rulings.md', 'resume', 'answers', 'roles', 'mods', '.private')]
        pairs += [('WRITING.md', 'writing.md'), ('STATE.md', 'rulings.md')]
        pairs += [(p.name, 'resume/' + p.name) for p in source.glob('resume.*') if p.is_file()]
    selected = []
    for old, new in pairs:
        if (source / old).exists():
            if any(item['target'] == new for item in selected):
                raise Refused('MIGRATION_COLLISION', 'Two source paths map to ' + new)
            selected.append({'source': old, 'target': new})
    return selected


def preview(source, *, destination=None, require_phone=True, operations=None, mail_account=None, mail_query=None):
    source, destination = _roots(source, destination or standard_home())
    harness = (source / 'harness/data/postings').is_dir()
    from workspace import Workspace
    counts = Workspace(source).inspect()['counts']
    files = inventory(source)
    plan = {'version': 1, 'source': str(source), 'destination': str(destination),
            'layout': 'harness' if harness else 'career', 'files': files,
            'counts': counts, 'mappings': _mappings(source, harness),
            'require_phone': require_phone, 'operations': operations,
            'mail_account': mail_account, 'mail_query': mail_query,
            'archive_paths': ['harness', 'applications'] if harness else [m['source'] for m in _mappings(source, False)],
            'preservation': 'All source bytes backed up; non-job projects stay in the original folder.'}
    if type(require_phone) is not bool:
        raise Refused('MIGRATION_CHOICE', 'Confirm whether the existing paired phone must switch with the web app.')
    if harness and (source / 'harness/tools').is_dir():
        from site_adapter_import import plan_import
        plan['adapters'] = plan_import(source / 'harness/tools')
    plan['digest'] = digest(plan)
    return plan


@dataclass
class MigrationOperations:
    """Every external effect has a rollback entrance; callbacks receive context only.

    Results are JSON objects with ok=True (readiness uses the screens contract).
    Rollback must retain new mail/submit/browser evidence and never replay effects.
    """
    quiesce: object
    carry: object
    switch: object
    health: object
    rollback: object
    readiness: object = None


def _copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        shutil.copy2(source, target)


def _verify(source, backup, expected):
    # Compare bytes and directory counts, not just a tarball's checksum.
    if inventory(source) != expected or inventory(backup) != expected:
        raise Refused('MIGRATION_BYTES', 'Source or backup bytes changed; preserve this attempt and preview again.')


def _native(stage, plan, raw):
    for mapping in plan['mappings']:
        original, copied = raw / mapping['source'], stage / mapping['target']
        _copy(original, copied)
        copied_rows = {r['path']: r for r in inventory(copied)} if original.is_dir() else {}
        if (any(copied_rows.get(r['path']) != r for r in inventory(original)) if original.is_dir()
                else checksum(original) != checksum(copied)):
            raise Refused('MIGRATION_BYTES', 'Imported material differs from the verified backup.')
    from setup import prepare
    services = stage / '.private/services'
    if services.exists():
        services.rename(stage / '.private/imported-services')
    prepare(stage, service_home=plan['destination'])
    _resume_paths(stage, plan)
    if plan['layout'] != 'harness':
        return
    from workspace import Workspace, submission_record
    source = Path(plan['source'])
    for path in (stage / 'data/postings').glob('*.json'):
        rec = submission_record(source, read_json(path))
        # Absolute artifact links become portable; raw records stay byte-exact in the backup.
        materials = rec.get('materials') or {}
        for key, value in materials.items():
            if isinstance(value, str) and Path(value).is_absolute():
                old = Path(value)
                if old.is_relative_to(source / 'applications'):
                    materials[key] = old.relative_to(source).as_posix()
                elif old.is_relative_to(source / 'harness'):
                    materials[key] = old.relative_to(source / 'harness').as_posix()
                else:
                    raise Refused('MIGRATION_PATH', 'An application artifact points outside the source; review it before importing.')
        # Saved approvals are evidence, never a current request.
        ruling = rec.get('ruling') or {}
        for key in ('submit_digest', 'submit_approved_at', 'submit_approved_by', 'submit_request'):
            ruling.pop(key, None)
        write_json(path, rec)
    write_json(stage / 'data/chat.json', Workspace(source).listing('chat'))
    write_json(stage / '.private/import.json', {'version': 1, 'layout': 'harness', 'source': str(source)})


def _resume_paths(stage, plan):
    path = stage / 'settings.json'
    settings = read_json(path, {})
    source = Path(plan['source'])
    material = source / 'harness' if plan['layout'] == 'harness' else source
    known = {row['path'] for row in plan['files'] if row['kind'] == 'file'}
    for key in ('resume', 'resume_pdf'):
        value = settings.get(key)
        if not value:
            continue
        if not isinstance(value, str):
            raise Refused('MIGRATION_RESUME', 'Review the selected resume path before importing.')
        old = Path(value).expanduser()
        candidates = [old] if old.is_absolute() else [material / old, source / old]
        copied = None
        for candidate in candidates:
            candidate = candidate.resolve()
            if not candidate.is_relative_to(source) or candidate.relative_to(source).as_posix() not in known:
                continue
            for mapping in sorted(plan['mappings'], key=lambda m: len(m['source']), reverse=True):
                original = source / mapping['source']
                if candidate == original or candidate.is_relative_to(original):
                    copied = Path(mapping['target']) / candidate.relative_to(original)
                    break
            if copied is not None:
                break
        if copied is None or not (stage / copied).is_file():
            raise Refused('MIGRATION_RESUME', 'Selected resume is outside the import mappings; review its source before importing.')
        settings[key] = copied.as_posix()
    write_json(path, settings)


def _watcher(stage, plan):
    watcher = stage / 'data/gmail-watch-state.json'
    if not watcher.exists():
        return
    settings = read_json(stage / 'settings.json', {})
    account = plan.get('mail_account') or settings.get('mail', {}).get('account')
    if not account:
        raise Refused('MIGRATION_MAIL_ACCOUNT', 'Confirm the sign-in mail account before importing the existing watcher.')
    from mail import import_watcher
    import_watcher(stage, watcher, account=account, query=plan.get('mail_query') or settings.get('mail', {}).get('query'))


def _archive(context, modes, *, restore=False):
    source = Path(context['source'])
    for entry in sorted(modes, key=lambda row: len(Path(row['path']).parts), reverse=not restore):
        path = source / entry['path']
        mode = entry['mode'] if restore else entry['mode'] & ~0o222
        path.chmod(mode)


def _effect(operations, name, context, journal, save):
    journal['effects'].append({'name': name, 'state': 'started', 'at': now()})
    save()
    result = getattr(operations, name)(dict(context))
    if not isinstance(result, dict) or result.get('ok') is not True:
        raise Refused('MIGRATION_' + name.upper(), 'Migration ' + name + ' did not report success.')
    journal['effects'][-1].update(state='complete', result=result)
    save()
    return result


def _readiness(operations, context, require_phone):
    if operations.readiness is None:
        from screens import readiness
        result = readiness(Path(context['home']), require_phone=require_phone)
    else:
        result = operations.readiness(dict(context))
    if (not isinstance(result, dict) or result.get('ready') is not True
            or result.get('protocol') != 1 or result.get('web_ready') is not True
            or (require_phone and result.get('phone_ready') is not True)):
        raise Refused('MIGRATION_CLIENTS', 'Web and the selected phone shell must be ready together; switch-over waits.')
    return result


def migrate(plan, *, confirmation, operations):
    """A confirmed, exclusive transaction. Failure retains data and a rollback journal."""
    unsigned = {k: v for k, v in plan.items() if k != 'digest'}
    if plan.get('version') != 1 or plan.get('digest') != digest(unsigned) or confirmation != plan['digest']:
        raise Refused('MIGRATION_CONFIRM', 'Confirm the exact migration preview digest.')
    source, destination = _roots(plan['source'], plan['destination'])
    if preview(source, destination=destination, require_phone=plan['require_phone'],
               operations=plan['operations'], mail_account=plan.get('mail_account'),
               mail_query=plan.get('mail_query')) != plan:
        raise Refused('MIGRATION_STALE', 'Source changed after preview; review a fresh plan.')
    parent = _safe_root(destination.parent)
    context = {'source': str(source), 'destination': str(destination),
               'home': str(source / 'harness' if plan['layout'] == 'harness' else source),
               'require_phone': plan['require_phone']}
    _readiness(operations, context, plan['require_phone'])
    with locked(parent / '.career-migration', blocking=False):
        return _migrate(plan, source, destination, operations)


def _migrate(plan, source, destination, operations):
    if destination.exists():
        raise Refused('MIGRATION_EXISTS', 'The standard home already exists; retain and reconcile it before importing.')
    attempts = destination.parent / 'career-migrations'
    _safe_root(attempts)
    # Unknown effects from an interrupted process must be reconciled before another attempt.
    for path in attempts.glob('*/receipt.json'):
        previous = read_json(path, {})
        if previous.get('status') not in ('rolled_back', 'complete'):
            raise Refused('MIGRATION_RECOVERY', 'Reconcile the retained interrupted attempt before starting another: ' + str(path))
    attempt = attempts / uuid.uuid4().hex
    stage = attempt / 'home'
    attempts.mkdir(parents=True, exist_ok=True, mode=0o700)
    attempt.mkdir(mode=0o700)
    stage.mkdir(mode=0o700)
    raw = stage / '.private/backups' / attempt.name / 'source'
    context = {'source': str(source), 'destination': str(destination), 'home': str(stage),
               'attempt': str(attempt), 'require_phone': plan['require_phone'],
               'evidence': str(attempt / 'receipt.json')}
    journal = {'version': 1, **context, 'plan': plan, 'status': 'started', 'effects': [], 'created_at': now()}
    pointer = runtime.WORKSPACE_CONFIG
    _safe_root(pointer)
    previous_pointer = pointer.read_text() if pointer.exists() else None
    journal['previous_pointer'] = previous_pointer
    modes = [row for row in plan['files'] if any(
        row['path'] == prefix or row['path'].startswith(prefix + '/') for prefix in plan['archive_paths'])]
    journal['archive_modes'] = modes
    save = lambda: write_json(attempt / 'receipt.json', journal)
    save()
    promoted = False
    archived = False
    verified_home = None
    adapter_changes = []
    try:
        _effect(operations, 'quiesce', context, journal, save)
        _copy(source, raw)
        _verify(source, raw, plan['files'])
        _native(stage, plan, raw)
        _watcher(stage, plan)
        from workspace import Workspace
        if Workspace(stage).inspect()['counts'] != plan['counts']:
            raise Refused('MIGRATION_COUNTS', 'Imported record counts differ from the preview.')
        if 'adapters' in plan:
            from site_adapter_import import convert
            adapter_stage = stage / '.private/opencli-stage'
            adapter_stage.mkdir(mode=0o700)
            receipt = convert(source / 'harness/tools', adapter_stage)
            staged = {row['path']: row['sha256'] for row in inventory(adapter_stage) if row['kind'] == 'file'}
            journal['adapters'] = receipt
            save()
            if not isinstance(receipt, dict) or receipt.get('files') != staged or receipt.get('complete') is not True:
                raise Refused('MIGRATION_ADAPTERS', 'Adapter conversion has pending evidence; retain and resolve every item before switching.')
            journal['adapters'] = receipt
            save()
        journal['readiness'] = _readiness(operations, context, plan['require_phone'])
        save()
        _verify(source, raw, plan['files'])
        verified_home = inventory(stage)
        journal['verified_home'] = verified_home
        save()
        _effect(operations, 'carry', context, journal, save)
        # Copy verification precedes any publication, browser handover or service switch.
        if 'adapters' in plan:
            adapter_changes = _publish_adapters(adapter_stage, attempt, journal, save)
        journal['promotion_started'] = True
        save()
        stage.rename(destination)
        promoted = True
        context['home'] = str(destination)
        journal['home'] = str(destination)
        journal['promoted'] = True
        write_json(pointer, {'version': 1, 'workspace': str(destination)})
        _effect(operations, 'switch', context, journal, save)
        _readiness(operations, context, plan['require_phone'])
        _effect(operations, 'health', context, journal, save)
        _verify(source, destination / '.private/backups' / attempt.name / 'source', plan['files'])
        journal['status'] = 'archiving'
        save()
        archived = True
        _archive(context, modes)
        journal['status'] = 'complete'
        save()
        write_json(destination / '.private/backups' / attempt.name / 'receipt.json', journal)
        return {'ok': True, 'workspace': str(destination), 'attempt': str(attempt),
                'receipt': str(attempt / 'receipt.json'), 'counts': plan['counts'], 'source_retained': True}
    except BaseException as error:
        journal['failure'] = {'type': type(error).__name__, 'code': getattr(error, 'code', 'MIGRATION_FAILED')}
        journal['status'] = 'rolling_back'
        save()
        rollback_errors = []
        try:
            _effect(operations, 'rollback', context, journal, save)
        except BaseException:
            rollback_errors.append('external operations; inspect journal before restarting writers')
        try:
            _restore_adapters(adapter_changes or journal.get('adapter_changes', []), attempt)
            if archived:
                _archive(context, modes, restore=True)
            if promoted:
                journal['reconciliation_required'] = inventory(destination) != verified_home
                # Retain every new submit/mail/browser attempt; never overwrite with a snapshot.
                destination.rename(attempt / 'retained-home')
                journal['home'] = str(attempt / 'retained-home')
            if previous_pointer is not None:
                write_text(pointer, previous_pointer)
            elif pointer.exists() and promoted:
                pointer.rename(attempt / 'rolled-back-pointer.json')
        except BaseException:
            rollback_errors.append('storage restoration; inspect retained home and source modes')
        journal['rollback_errors'] = rollback_errors
        journal['status'] = ('rollback_failed' if rollback_errors else
                             'reconciliation_required' if journal.get('reconciliation_required') else 'rolled_back')
        save()
        raise Refused('MIGRATION_FAILED', 'Migration stopped; evidence retained at ' + str(attempt)
                      + ('; rollback needs recovery.' if rollback_errors else '; rollback completed.')) from error


def _publish_adapters(staged, attempt, journal, save):
    root = _safe_root(Path.home() / '.opencli/clis')
    changes = journal['adapter_changes'] = []
    for row in inventory(staged):
        if row['kind'] != 'file':
            continue
        target = _safe_root(root / row['path'])
        if not target.is_relative_to(root):
            raise Refused('MIGRATION_ADAPTERS', 'Adapter path escapes the OpenCLI root.')
        backup = attempt / 'adapters-before' / row['path']
        existed = target.exists()
        if existed:
            if not target.is_file():
                raise Refused('MIGRATION_ADAPTERS', 'Adapter destination is not a file.')
            _copy(target, backup)
            if checksum(target) != checksum(backup):
                raise Refused('MIGRATION_BYTES', 'Existing adapter backup differs.')
        changes.append({'path': str(target), 'relative': row['path'], 'existed': existed})
        save()  # An interruption before publication is recoverable too.
        _copy(staged / row['path'], target)
        if checksum(target) != row['sha256']:
            raise Refused('MIGRATION_BYTES', 'Published adapter differs from verified staging.')
    return changes


def _restore_adapters(changes, attempt):
    for change in reversed(changes):
        target = Path(change['path'])
        if target.exists():
            retained = attempt / 'adapters-after' / change['relative']
            retained.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            target.rename(retained)
        if change['existed']:
            _copy(attempt / 'adapters-before' / change['relative'], target)


def command_operations(commands):
    """Reviewed argv arrays, no shell or ambient source scripts. Results stay private."""
    required = ('quiesce', 'carry', 'switch', 'health', 'rollback')
    for name in (*required, 'readiness'):
        if name == 'readiness' and name not in commands:
            continue
        argv = commands.get(name)
        if not isinstance(argv, list) or not argv or any(not isinstance(s, str) or '\0' in s for s in argv):
            raise Refused('MIGRATION_OPERATIONS', 'Provide a reviewed command array for ' + name)
    def command(name):
        def invoke(context):
            argv = list(commands[name])
            for key, value in context.items():
                argv = [part.replace('{' + key + '}', str(value)) for part in argv]
            result = subprocess.run(argv, text=True, capture_output=True, timeout=600,
                                    env=dict(os.environ, CAREER_HOME=context['home']))
            if result.returncode:
                raise Refused('MIGRATION_OPERATION', name + ' failed; output is not a health verdict.')
            return json.loads(result.stdout)
        return invoke
    return MigrationOperations(**{name: command(name) for name in required},
                               readiness=command('readiness') if 'readiness' in commands else None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('preview', 'apply'))
    parser.add_argument('--source', type=Path)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--confirm')
    parser.add_argument('--operations', type=Path, help='JSON of reviewed argv arrays, included in the preview')
    parser.add_argument('--mail-account', help='Explicit sign-in mail account for the existing watcher')
    parser.add_argument('--mail-query', help='Reviewed mail query retained with the import')
    parser.add_argument('--web-only', action='store_true', help='Explicitly confirm no existing paired phone needs switching')
    args = parser.parse_args(argv)
    if args.action == 'preview':
        if not args.source:
            parser.error('preview requires --source')
        result = preview(args.source, require_phone=not args.web_only,
                         operations=read_json(args.operations) if args.operations else None,
                         mail_account=args.mail_account, mail_query=args.mail_query)
    else:
        if not args.plan or not args.confirm:
            parser.error('apply requires --plan and --confirm DIGEST')
        plan = read_json(args.plan)
        result = migrate(plan, confirmation=args.confirm, operations=command_operations(plan.get('operations') or {}))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (Refused, OSError, ValueError) as error:
        print(json.dumps({'ok': False, 'code': getattr(error, 'code', 'MIGRATION_INPUT'),
                          'error': str(error)}), file=sys.stderr)
        sys.exit(1)
