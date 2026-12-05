"""Activate or retire /jobs as the sole harness writer on the chosen switch-over day."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import runtime
from runtime import Refused, harness_root, locked, now, read_json, write_json

RETIRED_JOBS = ('com.aldrin.career-daily-run', 'com.aldrin.career-serve', 'com.aldrin.career-gmail-watch')


def workspace(root):
    root = Path(root).expanduser().resolve()
    if harness_root(root) != root:
        raise Refused('SWITCH_WORKSPACE', 'Choose the Career folder containing harness/data/postings.')
    return root


def checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def backup(root, destination):
    """Create an exclusive, private archive outside Career; never mutate source files."""
    root = workspace(root)
    destination = Path(destination).expanduser().resolve()
    if destination.is_relative_to(root):
        raise Refused('SWITCH_BACKUP', 'Save the backup outside the Career folder.')
    manifest = destination.with_name(destination.name + '.json')
    if destination.exists() or manifest.exists():
        raise Refused('SWITCH_BACKUP', 'Choose a new backup filename; backups are never replaced.')
    from workspace import Workspace
    Workspace(root).inspect()
    try:
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            with tarfile.open(fileobj=stream, mode='w:gz') as archive:
                archive.add(root, arcname='Career')
            stream.flush()
            os.fsync(stream.fileno())
        data = {'version': 1, 'workspace': str(root), 'archive': str(destination),
                'sha256': checksum(destination), 'created_at': now()}
        fd = os.open(manifest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, indent=2)
            stream.write('\n')
        return data
    except OSError as error:
        raise Refused('SWITCH_BACKUP', 'Backup failed; choose a fresh destination and complete it before enabling.') from error


def verify_backup(root, path):
    path = Path(path).expanduser().resolve()
    try:
        data = read_json(path.with_name(path.name + '.json'), {})
        valid = (not path.is_relative_to(root) and data.get('version') == 1 and
                 data.get('workspace') == str(root) and data.get('archive') == str(path) and
                 data.get('sha256') == checksum(path))
    except (OSError, ValueError, AttributeError) as error:
        raise Refused('SWITCH_BACKUP', 'Complete a verified switch_over.py backup before enabling.') from error
    if not valid:
        raise Refused('SWITCH_BACKUP', 'Complete a verified switch_over.py backup before enabling.')
    return data


def enable(root, jobs, *, backup_path, quiesced=False, run=subprocess.run):
    root = workspace(root)
    if not quiesced:
        raise Refused('SWITCH_QUIESCE', 'Stop manual sessions and old browser, app and mail writers before enabling.')
    if (not set(RETIRED_JOBS).issubset(jobs) or
            any(not isinstance(j, str) or not j or '/' in j or j.startswith('-') for j in jobs)):
        raise Refused('SWITCH_JOBS', 'List all retired launchd writers, including daily-run, serve and gmail-watch.')
    snapshot = verify_backup(root, backup_path)
    for job in jobs:
        try:
            result = run(['launchctl', 'print', f'gui/{os.getuid()}/{job}'], text=True, capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Refused('WRITER_STILL_ACTIVE', f'{job} state is unproven; writer remains disabled.') from error
        if result.returncode == 0 or 'Could not find service' not in result.stderr:
            raise Refused('WRITER_STILL_ACTIVE', f'{job} is loaded or its state is unproven. Retire it before enabling /jobs.')
    with locked(runtime.WRITER_CONFIG.parent / '.career-writer'):
        runtime.writer_enabled(root)  # Refuse a malformed registry before changing ownership.
        data = read_json(runtime.WRITER_CONFIG, {'version':1, 'workspaces':{}})
        if data['workspaces'].get(str(root), {}).get('writer') == 'career':
            raise Refused('WRITER_ENABLED', 'Career is already the writer; disable it before a new switch-over.')
        data['workspaces'][str(root)] = {'writer':'career', 'enabled_at':now(), 'retired_jobs':list(jobs),
                                        'backup': snapshot, 'manual_writers_quiesced': True}
        write_json(runtime.WRITER_CONFIG, data)
    return {'workspace':str(root), 'writer':'career', 'shared_lock':False}


def disable(root):
    root = workspace(root)
    with locked(runtime.WRITER_CONFIG.parent / '.career-writer'):
        runtime.writer_enabled(root)
        data = read_json(runtime.WRITER_CONFIG, {'version':1, 'workspaces':{}})
        data['workspaces'].pop(str(root), None)
        write_json(runtime.WRITER_CONFIG, data)
    return {'workspace':str(root), 'writer':'disabled', 'services_started':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('backup','enable','disable'))
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--retired-job', action='append', default=[])
    parser.add_argument('--backup', type=Path, help='Archive path for backup or verified archive required for enable')
    parser.add_argument('--quiesced', action='store_true', help='Personally attest all manual and browser writers have stopped')
    args = parser.parse_args()
    if args.action == 'backup':
        if not args.backup:
            parser.error('backup requires --backup')
        print(json.dumps(backup(args.workspace, args.backup), indent=2))
        return
    if args.action == 'enable' and not args.backup:
        parser.error('enable requires --backup')
    if not sys.stdin.isatty() or input(f'Type {args.action} to change the writer for {args.workspace}: ') != args.action:
        raise Refused('PERSON_APPROVAL', 'The person must choose the writer switch in their terminal.')
    result = enable(args.workspace, args.retired_job, backup_path=args.backup, quiesced=args.quiesced) if args.action == 'enable' else disable(args.workspace)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Refused as error:
        print(json.dumps({'ok':False,'code':error.code,'error':str(error)}), file=sys.stderr)
        sys.exit(1)
