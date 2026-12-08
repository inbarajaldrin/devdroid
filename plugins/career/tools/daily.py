"""Bounded personal approval of the exact daily application previews."""
import shutil
import tempfile
from pathlib import Path
import json

from runtime import PERSON_BY, Refused, locked, read_json, slug, write_text
from workflow import Workflow, digest


def _ids(workflow, ids):
    if ids is None:
        from batch import load
        ids = [item['id'] for item in load(workflow.root)['items']
               if workflow.record(item['id']).get('status') == 'ready']
    if (not isinstance(ids, list) or len(ids) > 100 or any(not isinstance(pid, str) for pid in ids)
            or len(set(ids)) != len(ids)):
        raise Refused('DAILY_SELECTION', 'Choose at most 100 distinct application ids.')
    return [slug(pid) for pid in ids]


def _holds(workflow, pid, rec, fill, review):
    from review_policy import configuration, selection
    policy = configuration(workflow.settings)
    reviewer_enabled = selection(workflow.root)['enabled']
    reasons = [str(value) for value in (rec.get('preview_notes') or []) +
               ((rec.get('summary_ai') or {}).get('flags') or [])]
    for box in review.get('boxes', []):
        acknowledged = (box.get('state') == 'approved' and box.get('approved_by') in PERSON_BY
                        and not any(box.get(key) for key in ('needs_apply', 'requires_person', 'missing')))
        if reviewer_enabled and policy['reviewer_flags'] and any(flag.get('severity') != 'info' and not (
                flag.get('severity') == 'warn' and flag.get('source') == 'workflow' and acknowledged)
               for flag in box.get('flags', [])):
            reasons.append('Review flagged answer individually: ' + box['name'])
        if box.get('needs_apply'):
            reasons.append('Apply the edited answer: ' + box['name'])
    from field_policy import personal_control
    stops = read_json(workflow.root / '.private/auth-stops.json', [])
    for row in (fill or {}).get('rows', []):
        personal = personal_control({**row, **workflow.field_rule(row)}) or row.get('field_name', row['name']) in stops
        if personal and (row.get('type') != 'checkbox' or not row.get('human_completed')):
            reasons.append('Complete this personal action in its form: ' + row['name'])
    for path in sorted((workflow.root / 'data/questions').glob('*.json')):
        question = read_json(path)
        if (question.get('posting_id') or (question.get('applies_to') or {}).get('posting_id')) == pid and (
                question.get('status') == 'open' or question.get('needs_reading')):
            reasons.append('Read and resolve the coordinator question: ' + question.get('title', question['id']))
    if any(m.get('posting_id') == pid and m.get('from') == 'user' and not m.get('resolved_at')
           for m in workflow.messages()):
        reasons.append('Resolve the application comment in chat')
    return list(dict.fromkeys(reasons))


def holds(workflow, pid):
    """Warnings and unanswered coordination hold daily review and scheduled submit."""
    rec, fill, review = workflow.record(pid), workflow.fill(pid), workflow.review(pid)
    return _holds(workflow, pid, rec, fill, review)


def _item(workflow, pid):
    rec, fill, review = workflow.record(pid), workflow.fill(pid), workflow.review(pid)
    client = workflow.preview(pid)
    data = dict(id=pid, record=rec, fill=fill, review=review, preview=client,
                gate=workflow.gate(pid), holds=_holds(workflow, pid, rec, fill, review),
                material_digest=workflow.material_digest(rec),
                answers_digest=digest(read_json(workflow.answer_path('saved.json'), {})))
    return dict(data, seen=digest(data), fill_digest=digest(fill))


def _preview(workflow, ids):
    items = [_item(workflow, pid) for pid in _ids(workflow, ids)]
    return dict(items=items, batch_digest=digest([dict(id=i['id'], seen=i['seen']) for i in items]))


def preview(workflow, ids=None):
    with locked(workflow.root, blocking=False), locked(workflow.root / '.application', blocking=False):
        return _preview(workflow, ids)


def submit(workflow, items, batch_digest, by='web', *, dispatcher=None):
    """Validate the displayed list and dispatch its current exact submission request."""
    import tap_actions
    return tap_actions.submit(workflow, items, batch_digest, by=by, dispatcher=dispatcher)


def approve(workflow, items, batch_digest, by='web'):
    if by not in PERSON_BY:
        raise Refused('PERSON_APPROVAL', 'The person must approve the displayed daily list.')
    if not isinstance(items, list) or not items or any(not isinstance(i, dict) for i in items):
        raise Refused('DAILY_SELECTION', 'Supply the exact displayed application ids and seen digests.')
    ids = [i.get('id') for i in items]
    _ids(workflow, ids)
    given = [dict(id=i.get('id'), seen=i.get('seen')) for i in items]
    with (locked(workflow.root, blocking=False), locked(workflow.root / '.application', blocking=False),
          locked(workflow.root / '.answers', blocking=False), locked(workflow.root / '.records', blocking=False)):
        current = _preview(workflow, ids)
        expected = [dict(id=i['id'], seen=i['seen']) for i in current['items']]
        if given != expected or batch_digest != current['batch_digest']:
            raise Refused('STALE_APPROVAL', 'The daily list changed. Reload and review every application again.')
        # The posting's own notes are shown in this preview and covered by approving it (its seen digest
        # includes the record); every other hold must be resolved first.
        from tap_actions import posting_notes
        if any(set(i['holds']) - set(posting_notes(i['record'])) for i in current['items']):
            raise Refused('DAILY_HOLD', 'Resolve flagged answers, edits and personal actions individually.')
        # Run the existing box and application gates against a private copy first.
        # No dependency entrance, wake, browser action or notification is invoked.
        with tempfile.TemporaryDirectory(prefix='career-daily-') as directory:
            staged_root = Path(directory) / 'workspace'
            from workspace import Workspace
            source_workspace = Workspace(workflow.root)
            staged_root.mkdir(mode=0o700)
            for name in ('settings.json', 'profile.yml', 'writing.md', 'rulings.md', 'WRITING.md', 'field-rules.json', 'companies.yml'):
                source = source_workspace.material / name
                if source.is_file():
                    shutil.copy2(source, staged_root / name)
            def copy_state(source, target):
                for path in source.rglob('*'):
                    if path.is_file() and path.suffix in ('.json', '.md') and not any(
                            part.startswith('.') for part in path.relative_to(source).parts):
                        destination = target / path.relative_to(source)
                        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                        shutil.copy2(path, destination)
            copy_state(source_workspace.data, staged_root / 'data')
            copy_state(source_workspace.material / 'answers', staged_root / 'answers')
            originals = {rec['id']: rec for rec in source_workspace.records('postings')}
            for pid, rec in originals.items():
                copy_state(workflow.adir(pid), staged_root / 'data/applications' / slug(pid))
                # The disposable workflow uses its ordinary application layout.
                staged_rec = {**workflow.record(pid), 'materials': {**rec.get('materials', {}), 'application_dir':'applications/' + pid}}
                from runtime import write_json
                write_json(staged_root / 'data/postings' / (pid + '.json'), staged_rec)
            tracker = source_workspace.applications / 'TRACKER.md'
            if tracker.is_file():
                destination = staged_root / 'data/applications/TRACKER.md'
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                shutil.copy2(tracker, destination)
            stops = workflow.root / '.private/auth-stops.json'
            if stops.is_file():
                (staged_root / '.private').mkdir(mode=0o700)
                shutil.copy2(stops, staged_root / '.private/auth-stops.json')
            class NoExternal:
                def __getattr__(self, name):
                    raise Refused('DAILY_PREVIEW_REQUIRED', 'Finish form preparation before daily approval.')
            staged = Workflow(staged_root, browser=NoExternal(), agents=NoExternal(), text=NoExternal())
            # Material remains at its chosen workspace paths; only decisions are staged.
            staged.material_digest = workflow.material_digest
            staged.verified_materials = lambda rec, *, roles=None: workflow.verified_materials(workflow.record(rec['id']), roles=roles)
            baseline = {p:p.read_bytes() for directory in ('data','answers') for p in (staged_root / directory).rglob('*') if p.is_file()}
            for item in current['items']:
                for box in item['review'].get('boxes', []):
                    if box.get('state') != 'approved':
                        staged.box(staged.record(item['id']), box['name'], 'approve', by=by, seen=digest(box))
            for item in current['items']:
                staged.approve(staged.record(item['id']), by=by, fill_digest=item['fill_digest'])
            # Cross-form answer reuse must still agree after every decision.
            for pid in ids:
                missing = staged.gate(pid)
                if missing:
                    raise Refused('GATE', '; '.join(missing))
            # A refusal above leaves every original record and review untouched.
            updates = []
            for path in sorted((staged_root / 'data').rglob('*')):
                if not path.is_file() or path.read_bytes() == baseline.get(path):
                    continue
                relative = path.relative_to(staged_root / 'data')
                text = path.read_text()
                if relative.parts[0] == 'applications':
                    parts = relative.parts[1:]
                    target = (source_workspace.applications / parts[0] if len(parts) == 1 else
                              workflow.adir(parts[0]).joinpath(*parts[1:]))
                else:
                    target = source_workspace.data / relative
                    if relative.parts[0] == 'postings':
                        rec = json.loads(text)
                        original = originals[rec['id']]
                        if 'materials' in original:
                            rec['materials'] = original['materials']
                        else:
                            rec.pop('materials', None)
                        text = json.dumps(rec, indent=2, ensure_ascii=False) + '\n'
                updates.append((target, text))
            for path in sorted((staged_root / 'answers').rglob('*')):
                if path.is_file() and path.read_bytes() != baseline.get(path):
                    updates.append((workflow.root / path.relative_to(staged_root),path.read_text()))
            if _preview(workflow, ids)['batch_digest'] != batch_digest:
                raise Refused('STALE_APPROVAL', 'The workspace changed during review. Reload the daily list.')
            for target, text in updates:
                write_text(target, text)
        return dict(approved=ids, batch_digest=batch_digest)
