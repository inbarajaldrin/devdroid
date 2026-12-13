"""Import a private review copy and keep its server's effects inside that copy."""
import argparse
import json
import os
from pathlib import Path
import sys
import uuid

import migration
from runtime import Refused, read_json, write_json


def copy_for_review(source, destination, choices=None):
    """Reuse the data importer without carrying logins, changing pointers or services."""
    source = migration._safe_root(source)
    destination = migration._safe_root(destination)
    if (not source.is_dir() or destination.exists() or source == destination
            or source.is_relative_to(destination) or destination.is_relative_to(source)
            or destination == migration.standard_home()):
        raise Refused('REVIEW_COPY', 'Choose a new review folder separate from the original and active workspace.')
    files = migration.inventory(source)
    harness = (source / 'harness/data/postings').is_dir()
    mappings = migration._mappings(source, harness, files)
    migration._check_destination_paths(files, mappings)
    for row in files:
        if row['kind'] == 'symlink' and any(row['path'] == item['source'] or row['path'].startswith(item['source'] + '/') for item in mappings):
            raise Refused('MIGRATION_LINK', 'Review data must not follow an active source link: ' + row['path'])
    raw = destination.with_name(destination.name + '-source-' + uuid.uuid4().hex)
    migration._copy(source, raw)
    migration._verify(source, raw, files)
    choices = migration._choices(choices)
    from workspace import Workspace
    records = Workspace(source).records('postings') if harness else []
    unknown = set(choices.get('locations', {})) - {rec['id'] for rec in records}
    if unknown:
        raise Refused('MIGRATION_OPTIONS', 'Location corrections name postings the source does not have: ' + ', '.join(sorted(unknown)))
    plan = dict(source=str(source), destination=str(destination), files=files, mappings=mappings,
                layout='harness' if harness else 'career', choices=choices,
                settings_choices=migration._settings_choices(source, source / 'harness' if harness else source, harness,
                                                             files, mappings, records, choices))
    # As in the full move, competitions stay in the original folder and never reach Jobs.
    plan['record_transformations'] = {'competitions_retained': sorted(rec['id'] for rec in records if migration._is_competition(rec))}
    destination.mkdir(parents=True, mode=0o700)
    migration._native(destination, plan, raw)
    # These are retained history, never active review integrations or permissions.
    for name in ('mods', '.private/phone', '.private/services'):
        path = destination / name
        if path.exists():
            retained = destination / '.private/review-retained' / name
            retained.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.rename(retained)
    for name in ('mods/web', 'mods/phone'):
        (destination / name).mkdir(parents=True, exist_ok=True, mode=0o700)
    receipt = dict(version=1, workspace=str(destination), source=str(source), backup=str(raw),
                   source_sha256=migration.digest(files), source_files=len(files),
                   external_effects=False, services_started=False, pointer_changed=False,
                   settings_choices=plan['settings_choices'])
    write_json(destination / '.private/review-copy.json', receipt)
    return receipt


def marker(root):
    root = Path(root).resolve()
    receipt = read_json(root / '.private/review-copy.json', {})
    return (isinstance(receipt, dict) and receipt.get('version') == 1 and
            receipt.get('workspace') == str(root) and receipt.get('external_effects') is False)


def contain(root):
    """Install irreversible process-local containment before serving a marked copy."""
    root = Path(root).resolve()
    if not marker(root):
        raise Refused('REVIEW_COPY', 'The review server requires an imported, marked review copy.')
    sys.dont_write_bytecode = True
    source = read_json(root / '.private/review-copy.json').get('source')
    original = Path(source).resolve() if isinstance(source, str) else None
    def inside(path):
        if isinstance(path, int) or path is None:
            return
        value = Path(os.fsdecode(path)).absolute().resolve()
        if value != root and not value.is_relative_to(root):
            raise Refused('REVIEW_COPY', 'This review can change only its own copied workspace.')
    def owner_socket(event, args):
        # The one outbound path a review copy keeps: its registered chat owner's local inbox socket (chat_owner.py).
        if event not in ('socket.connect', 'socket.connect_ex') or len(args) < 2 or not isinstance(args[1], str):
            return False
        from chat_owner import sockets
        return os.path.realpath(args[1]) in sockets(root)
    def audit(event, args):
        if owner_socket(event, args):
            return
        if event in ('subprocess.Popen', 'os.system', 'os.exec', 'os.posix_spawn', 'socket.connect', 'socket.connect_ex'):
            raise Refused('REVIEW_COPY', 'Websites, agents, mail and sending are paused in this review copy.')
        if event == 'open':
            mode, flags = args[1:3]
            if not isinstance(args[0], int) and original:
                selected = Path(os.fsdecode(args[0])).absolute().resolve()
                if selected == original or selected.is_relative_to(original):
                    raise Refused('REVIEW_COPY', 'The review server reads only its imported copy, never the original harness.')
            if isinstance(mode, str) and any(item in mode for item in 'wax+') or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                inside(args[0])
        if event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.utime', 'os.truncate'):
            inside(args[0])
        if event in ('os.rename', 'os.link', 'os.symlink'):
            inside(args[0]); inside(args[1])
    sys.addaudithook(audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--choices', type=Path, help='JSON import choices: daily_target, resume_pdf, resume, resume_mode, review_mode, daily_run, mail, locations, answers')
    args = parser.parse_args()
    print(json.dumps(copy_for_review(args.source, args.destination, read_json(args.choices) if args.choices else None), indent=2))


if __name__ == '__main__':
    main()
