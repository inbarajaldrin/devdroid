"""Bounded personal approval of the exact daily application previews."""
import shutil
import tempfile
from pathlib import Path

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


def _holds(workflow, pid, rec, fill, review, client):
    reasons = list(client.get('warnings', []))
    for box in review.get('boxes', []):
        if any(flag.get('severity') != 'info' for flag in box.get('flags', [])):
            reasons.append('Review flagged answer individually: ' + box['name'])
        if box.get('needs_apply'):
            reasons.append('Apply the edited answer: ' + box['name'])
    from field_policy import personal_control
    stops = read_json(workflow.root / '.private/human-stops.json', [])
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
    return _holds(workflow, pid, rec, fill, review, workflow.preview(pid))


def _item(workflow, pid):
    rec, fill, review = workflow.record(pid), workflow.fill(pid), workflow.review(pid)
    client = workflow.preview(pid)
    data = dict(id=pid, record=rec, fill=fill, review=review, preview=client,
                gate=workflow.gate(pid), holds=_holds(workflow, pid, rec, fill, review, client),
                material_digest=workflow.material_digest(rec),
                answers_digest=digest(read_json(workflow.root / 'data/answers.json', {})))
    return dict(data, seen=digest(data), fill_digest=digest(fill))


def _preview(workflow, ids):
    items = [_item(workflow, pid) for pid in _ids(workflow, ids)]
    return dict(items=items, batch_digest=digest([dict(id=i['id'], seen=i['seen']) for i in items]))


def preview(workflow, ids=None):
    with locked(workflow.root, blocking=False), locked(workflow.root / '.application', blocking=False):
        return _preview(workflow, ids)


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
        if any(i['holds'] for i in current['items']):
            raise Refused('DAILY_HOLD', 'Resolve flagged answers, edits and personal actions individually.')
        # Run the existing box and application gates against a private copy first.
        # No dependency entrance, wake, browser action or notification is invoked.
        with tempfile.TemporaryDirectory(prefix='career-daily-') as directory:
            staged_root = Path(directory) / 'workspace'
            shutil.copytree(workflow.root, staged_root, ignore=shutil.ignore_patterns('.*'))
            stops = workflow.root / '.private/human-stops.json'
            if stops.is_file():
                (staged_root / '.private').mkdir(mode=0o700)
                shutil.copy2(stops, staged_root / '.private/human-stops.json')
            staged = Workflow(staged_root, browser=workflow.browser, agents=workflow.agents, text=workflow.text)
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
                if path.is_file() and not path.name.startswith('.'):
                    target = workflow.root / path.relative_to(staged_root)
                    text = path.read_bytes()
                    if not target.exists() or target.read_bytes() != text:
                        if path.suffix not in ('.json', '.md'):
                            raise Refused('DAILY_STORAGE', 'Daily decisions may only update workflow records.')
                        updates.append((target, text.decode()))
            if _preview(workflow, ids)['batch_digest'] != batch_digest:
                raise Refused('STALE_APPROVAL', 'The workspace changed during review. Reload the daily list.')
            for target, text in updates:
                write_text(target, text)
        return dict(approved=ids, batch_digest=batch_digest)
