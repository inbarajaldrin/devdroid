"""Read-only client views derived from the application workflow, never a second submit gate."""
from pathlib import Path
import re
from runtime import Refused


def reference(rec):
    return f"job: {rec['id']} · {rec.get('company', '')} · {rec.get('title', '')}"


def action(workflow, rec):
    pid = rec['id']
    review = workflow.review(pid)
    comments = [m for m in workflow.messages() if m.get('posting_id') == pid and
                m.get('from') == 'user' and not m.get('resolved_at')]
    try:
        gate = workflow.gate(pid)
    except (Refused, OSError, ValueError) as error:
        gate = [str(error)]
    boxes = review.get('boxes', [])
    if comments:
        state, why = 'hold', 'Your comment: being fixed by your agent'
    elif any(b.get('needs_apply') for b in boxes):
        state, why = 'hold', 'Your agent is applying your edit'
    elif any(b.get('state') != 'approved' for b in boxes):
        state, why = 'answer', 'Review the highlighted replies'
    elif gate:
        state, why = 'hold', gate[0]
    elif (rec.get('ruling') or {}).get('submit_digest') == review.get('fill_digest') and (rec.get('ruling') or {}).get('submit_approved_at'):
        state, why = 'submitting', 'Your agent is submitting it'
    else:
        state, why = 'submit', 'Ready to submit'
    questions = []
    from runtime import read_json
    for path in (workflow.root / 'data/questions').glob('*.json'):
        q = read_json(path,{})
        target = q.get('applies_to') or {}
        if q.get('status') == 'open' and (q.get('posting_id') or target.get('posting_id')) == pid and (target.get('form_facts') or target.get('form_question')):
            questions.append(q['id'])
    return dict(action=state, why=why, gate=gate, questions=questions), comments


def posting(workflow, rec):
    """Project fields only into the response; never persist projections to posting files."""
    rec = dict(rec, ref=reference(rec))
    summary, comments = action(workflow, rec) if rec.get('status') == 'ready' else ({}, [])
    rec['review_summary'] = summary or None
    status = rec.get('status')
    attempted = bool((rec.get('submission') or {}).get('attempted_at'))
    if status in ('applied', 'under_review', 'interview', 'offer', 'rejected', 'closed') or attempted or summary.get('action') == 'submitting':
        state = ('submitting' if summary.get('action') == 'submitting' else
                 'unconfirmed' if status == 'submission_unconfirmed' else 'submitted' if status == 'applied' else status)
        labels = {'submitting':'Submitting', 'unconfirmed':'Sending unconfirmed', 'submitted':'Submitted',
                  'under_review':'Under review', 'interview':'Interview', 'offer':'Offer', 'rejected':'Rejected', 'closed':'Closed'}
        sub = rec.get('submission') or {}
        rec['application'] = dict(state=state, label=labels.get(state, state), active=state not in ('rejected','closed'),
                                  submitted_at=sub.get('confirmed_at') or sub.get('attempted_at'),
                                  timeline=list(reversed(rec.get('history') or [])))
    else:
        rec['application'] = None
    return rec


def preview(workflow, pid):
    rec = workflow.record(pid)
    fill = workflow.fill(pid) or {}
    review = workflow.review(pid)
    summary, comments = action(workflow, rec)
    attempted = bool((rec.get('submission') or {}).get('attempted_at'))
    submitted = rec.get('status') in ('applied','under_review','interview','offer','rejected','closed')
    fields = {b['name']: b for b in review.get('boxes', [])}
    boxes = []
    for row in fill.get('rows', []):
        box = dict(row, **{k:v for k,v in fields.get(row['name'], {}).items() if k != 'value'})
        box['label'] = re.sub(r'\s*\*\s*$','',str(box.get('label') or box['name']))
        box['edit_value'] = fields.get(row['name'], row).get('value', '')
        if box.get('type') == 'file':
            box['value'] = row.get('upload_name') or Path(str(row.get('value') or '')).name
            box['edit_value'] = box['value']
        box['comments'] = [m for m in comments if m.get('field_name') == row['name']]
        boxes.append(box)
    return dict(posting_id=pid, company=rec.get('company'), title=rec.get('title'), ref=reference(rec),
                warnings=list(dict.fromkeys([str(value) for value in (rec.get('preview_notes') or []) +
                    ((rec.get('summary_ai') or {}).get('flags') or [])])),
                info_notes=review.get('info_notes',[]) + [dict(label=box.get('label',box['name']),text=flag['text']) for box in boxes for flag in box.get('flags',[]) if flag.get('severity') == 'info'],
                screenshots=[step['screenshot'] for step in fill.get('steps',[]) if step.get('screenshot')] +
                    ([dict(file=rec['materials']['confirmation_png'],caption='Confirmation')] if (rec.get('materials') or {}).get('confirmation_png') else []),
                status=rec.get('status'), boxes=boxes, fill_digest=review.get('fill_digest', ''), destinations=review.get('destinations', []),
                submission_terms=fill.get('submission_terms'), gate=summary['gate'], action=summary['action'],
                can_submit=not attempted and not submitted and summary['action'] == 'submit', submitted=submitted,
                read_only=attempted or submitted,
                status_line='What was sent' if submitted else 'Sending is unconfirmed. Inspect the existing tab; never repeat Submit.' if attempted
                    else ('On hold: ' if summary['action']=='hold' else '') + summary['why'], open_comments=comments)
