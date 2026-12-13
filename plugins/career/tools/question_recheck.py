#!/usr/bin/env python3
"""Questions start clean after a harness move: answers move, old questions retire, live applications are re-checked.

A harness keeps what the person taught it in question threads, review boxes and its answers index. The move
carries those answers to where the engine reads them, retires every old question to private history, then runs
each live application's stored form through the engine's planning fill and asks only what is still needed.

- Approved wording: the answers index's submitted and approved texts become `answers/earlier.json`.
- Saved answers: a short answer he gave (a question he answered, a box he approved or edited himself) becomes an
  `answers/saved.json` entry with its meaning, scope and provenance, plus the label rule that maps the form label
  to it in `answers/labels.json`. Only unambiguous answers move; the rest are listed in the report for him.
- Chosen answers: answers he gave as import choices (`--choices` answers) are saved after the harvest with the
  scope he chose and a person label rule, replacing a carried answer to the same question.
- Label rules: a harness profile mapping that reproduces the filled value becomes a classifier label rule.
- Old questions: every record moves to `.private/history/imported-questions/<digest>/`, with a manifest.
- Live applications (picked or queued, filled, never submitted, not closed): each stored form runs through
  `Workflow._fill_page` on a planning browser, with no site, agent or submit. Required fields nothing covers
  become Questions through `Workflow.missing_questions`; drafts need his approval only in two-tap mode.

The receipt, with the before and after, is `.private/history/question-move.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from runtime import Refused, now, read_json, write_json

REPORT = '.private/history/question-move.json'
SENT = ('attempted_at', 'clicked_at', 'submitted_at', 'confirmed_at')
DONE = ('applied', 'submitted', 'interview', 'offer', 'rejected', 'closed', 'ended', 'skipped', 'variant', 'archived', 'withdrawn')
PERSON = ('phone', 'web', 'user')
# Consents and certifications are covered by the Approve tap for exactly what was previewed; never a saved answer.
CONSENT = re.compile(r'\b(certify|agree|consent|terms|acknowledge|attest|signature|declare|privacy notice|read and understand)\b', re.I)
TIME_BOUND = re.compile(r'\b(?:past|last|next)\s+(?:\d+|few|several|one|two|three|six|twelve)\s+(?:days?|weeks?|months?)\b|\bactively\b', re.I)
QUIZ = re.compile(r'^\s*which of the following\b(?!.*\byou\b)', re.I)
META_CHOICES = re.compile(r'^(?:approve as written|yes, use this|leave it empty|leave empty|fill it|change it|change to\b|other \(say)|\bleave\b.*\bempty\b', re.I)
APPROVED = ('approve as written', 'yes, use this')
# Harness chores that are not form questions: approvals, submits, mail, sign-ins and setup.
ASIDE = {'ruling', 'approve_submit', 'gmail_reply', 'human_step', 'setting', 'setup_object', 'followup', 'job_site', 'job_country'}
ONE_QUESTION = re.compile(r'^[^.?!:]{3,200}\?$')
FILE = re.compile(r'\.(?:pdf|docx?|txt|png|jpe?g)$', re.I)
# The harness reviewer's own words for a field only he can answer.
HIS_CALL = re.compile(r"\bhis to answer\b|\bhe types\b|\bonly he can answer\b|\bhis (?:own )?call\b", re.I)
# What a classifier would hand to the drafter rather than to the person (the engine's `draft` disposition).
ESSAY = re.compile(r'\b(?:why|tell us|describe|description|examples?|explain|interest(?:s|ed)?|excit\w*|reflect|share|motivat\w*|familiar|proficien\w*|'
                   r'cover letter|summary|about yourself|accomplish\w*|proud|problems?|passion\w*|anything else|additional information)\b', re.I)
# A check that a person, not a tool, is applying (the harness's own "@never" label rule, Reliable Robotics 2026-11-17).
# Q6: the agent never answers a bot check; the engine stops there and he completes it on the site.
BOT_CHECK = re.compile(r'application verification|submitted directly by the applicant|please select .option [a-z]\b', re.I)
# A question about one posting's own requirements has an answer per application, never per company.
POSITION = re.compile(r'(?=.*\b(?:required|requirements?|listed|qualifications?)\b)(?=.*\b(?:this|the) (?:position|role|job|posting)\b)', re.I)
YES_NO = re.compile(r'^\s*(?:do|does|did|are|is|was|were|will|would|have|has|can|could|should)\b', re.I)
US_STATES = set('AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH '
                'OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC'.split())


def flat(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


STATE_NAMES = {'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado', 'connecticut', 'delaware', 'florida', 'georgia',
               'hawaii', 'idaho', 'illinois', 'indiana', 'iowa', 'kansas', 'kentucky', 'louisiana', 'maine', 'maryland', 'massachusetts',
               'michigan', 'minnesota', 'mississippi', 'missouri', 'montana', 'nebraska', 'nevada', 'new hampshire', 'new jersey',
               'new mexico', 'new york', 'north carolina', 'north dakota', 'ohio', 'oklahoma', 'oregon', 'pennsylvania', 'rhode island',
               'south carolina', 'south dakota', 'tennessee', 'texas', 'utah', 'vermont', 'virginia', 'washington', 'west virginia',
               'wisconsin', 'wyoming', 'district of columbia'}
ABROAD = re.compile(r'\b(?:Canada|Mexico|United Kingdom|England|Ireland|Germany|France|Spain|Italy|Netherlands|Switzerland|Sweden|'
                    r'Denmark|Norway|Finland|Poland|Israel|India|China|Japan|Korea|Singapore|Taiwan|Australia|Brazil)\b')
PLACE = re.compile(r'\b[A-Z][a-zA-Z.]+(?: [A-Z][a-zA-Z.]+)*,\s*([A-Z]{2})\b')


def infer_country(rec):
    """The job's country when the record says so unambiguously; None otherwise. Returns (country, evidence)."""
    if rec.get('country'):
        return rec['country'], 'record'
    location = flat(rec.get('location') or (rec.get('posting') or {}).get('location'))
    parts = [part.strip() for part in re.sub(r'\s*\([^)]*\)', '', location).split(',') if part.strip()]  # "CA (On-site)"
    if location and not ABROAD.search(location) and (
            re.search(r'\b(?:United States(?: of America)?|USA|U\.S\.A?\.?)(?:\W|$)', location) or
            len(parts) > 1 and all(part in US_STATES | {'US'} or part.casefold() in STATE_NAMES for part in parts[1:])):
        return 'US', 'location: ' + location
    if not location:
        # No location on record: the saved posting text, when every place it names is in the United States.
        text = '\n'.join(str(value) for value in ((rec.get('posting') or {}).get('description'), rec.get('description')) if value)
        places = PLACE.findall(text)
        if places and all(code in US_STATES for code in places) and not ABROAD.search(text):
            return 'US', 'posting text places: ' + ', '.join(sorted(set(places)))
    return None, None


def harness_import(root):
    return (read_json(Path(root) / '.private/import.json', {}) or {}).get('layout') == 'harness'


def records(root):
    return {path.stem: read_json(path) for path in sorted((Path(root) / 'data/postings').glob('*.json'))}


def review_boxes(root, rec):
    """The stored form: the harness review boxes kept with the application (archived on import)."""
    value = ((rec or {}).get('materials') or {}).get('review_json')
    if not isinstance(value, str) or not value:
        return []
    path = Path(value)
    path = path if path.is_absolute() else Path(root) / ('data/' + value if value.startswith('applications/') else value)
    data = read_json(path, {}) if path.is_file() else {}
    return [box for box in data.get('boxes', []) if isinstance(box, dict) and isinstance(box.get('label'), str)] if isinstance(data, dict) else []


def live(rec):
    """Started (filled from a pick or queue), never submitted, not applied and not closed."""
    legacy = (rec.get('career_import') or {}).get('legacy_status')
    return (legacy in ('queued', 'approved') and bool((rec.get('materials') or {}).get('review_json'))
            and not any((rec.get('submission') or {}).get(key) for key in SENT)
            and rec.get('status') not in DONE and not rec.get('closed_at'))


# ── before: what the old questions were ─────────────────────────────────────────────────────────────────────────

def family(question, recs):
    """One plain label per old question, for the before table."""
    target = question.get('applies_to') if isinstance(question.get('applies_to'), dict) else {}
    options = question.get('options') or []
    text = flat(question.get('question')) + ' ' + flat(question.get('id'))
    pids = {question.get('posting_id'), target.get('posting_id'), (target.get('review_box') or {}).get('posting_id')} | \
           {ref.get('posting_id') for ref in target.get('review_boxes') or [] if isinstance(ref, dict)}
    pids.discard(None)
    if target.get('gmail_reply') or re.search(r'\breply\b|rejection', text, re.I):
        kind = 'mail matching'
    elif re.search(r'linkedin-\d|linkedin profile|\bheadline\b', text, re.I) and not pids:
        kind = 'LinkedIn profile draft'
    elif options[:1] == ['Leave it empty']:
        kind = 'Leave this empty?'
    elif options[:1] == ['Approve as written']:
        kind = 'approve a draft' if any(str(o).startswith('Change it') for o in options) else 'change to'
    elif target.get('human_step') or question.get('topic') == 'site' or re.search(r'sign in|sign-in', text, re.I):
        kind = 'sign-in'
    elif target.get('form_question') or target.get('review_box') or target.get('review_boxes') or pids:
        kind = 'form question'
    else:
        kind = 'other'
    states = {('live' if live(recs[pid]) else 'closed or applied') for pid in pids if pid in recs}
    return kind, ('live application' if 'live' in states else 'closed or applied' if states else 'no application')


def before(questions, recs):
    open_rows = [q for q in questions if q.get('status') == 'open']
    table = {}
    for q in open_rows:
        kind, scope = family(q, recs)
        table.setdefault(kind, {}).setdefault(scope, 0)
        table[kind][scope] += 1
    status = {}
    for q in questions:
        status[q.get('status')] = status.get(q.get('status'), 0) + 1
    return dict(records=len(questions), by_status=status, open=len(open_rows), open_by_kind=table)


# ── answers ─────────────────────────────────────────────────────────────────────────────────────────────────────

def approved_wording(root):
    """The answers index's submitted and approved texts, in the engine's earlier-answers shape."""
    index = read_json(Path(root) / 'answers/ANSWERS_INDEX.json', {}) or {}
    entries = [dict({k: e.get(k) for k in ('type', 'status', 'company', 'role', 'date', 'question', 'answer')},
                    imported_from=dict(file='answers/ANSWERS_INDEX.json', folder=e.get('folder')))
               for e in index.get('entries', []) if isinstance(e, dict) and e.get('status') in ('submitted', 'approved') and e.get('answer')]
    path = Path(root) / 'answers/earlier.json'
    current = read_json(path, {}) or {}
    kept = [e for e in current.get('entries', []) if isinstance(e, dict) and not e.get('imported_from')]
    known = {(e.get('company'), e.get('question'), e.get('answer')) for e in kept}
    added = [e for e in entries if (e['company'], e['question'], e['answer']) not in known]
    write_json(path, {'entries': kept + added})
    return added


def _edited(question):
    for note in [question.get('note'), *[(n or {}).get('text') if isinstance(n, dict) else n for n in question.get('notes') or []]]:
        match = re.match(r'^Edited it myself in the app:\s*(.+)$', flat(note))
        if match:
            return match.group(1).strip()
    return None


def _shown(question):
    first = str(question.get('context') or '').split('\n\n')[0].split('\n')[0]
    value = first[len('On the form: '):].strip() if first.startswith('On the form: ') else None
    return None if value in (None, '', '(empty)') else value


def candidates(root, questions, recs, threshold):
    """(label, value, posting id, provenance) for every short answer he gave himself, and why others were skipped."""
    found, skipped = [], []
    boxes = {}
    def box(pid, key):
        if pid not in boxes:
            boxes[pid] = {b.get('key'): b for b in review_boxes(root, recs.get(pid))}
        return boxes[pid].get(key)
    for q in questions:
        target = q.get('applies_to') if isinstance(q.get('applies_to'), dict) else {}
        refs = [target['review_box']] if isinstance(target.get('review_box'), dict) else \
            [r for r in target.get('review_boxes') or [] if isinstance(r, dict)]
        edited, answer = _edited(q), flat(q.get('answer'))
        if q.get('status') != 'answered' and not edited:
            continue
        options = [flat(o) for o in q.get('options') or []]
        if edited:
            value = edited
        elif answer.casefold() in APPROVED:
            value = _shown(q)
        elif q.get('kind') in ('yesno', 'choice') and answer and not META_CHOICES.match(answer) and (q.get('kind') == 'yesno' or answer in options):
            value = answer
        elif q.get('kind') == 'text' and answer:
            from answer_fields import instruction_only
            value = None if instruction_only(answer) else answer
        else:
            value = None
        pids = [r.get('posting_id') for r in refs] or [target.get('posting_id') or q.get('posting_id')]
        labels = {flat((box(r.get('posting_id'), r.get('key')) or {}).get('label')) for r in refs} - {''}
        if target.get('form_question'):
            labels = {flat(target['form_question'])}
        elif (not labels and q.get('posting_id') and q.get('kind') in ('choice', 'yesno') and not META_CHOICES.match(options[0] if options else '')
                and not set(target) & ASIDE and ONE_QUESTION.match(flat(q.get('question')))):
            # A form question asked in its own words (Meta's post-submit disclosure), not a harness chore.
            labels = {flat(q.get('question'))}
        provenance = dict(question=q.get('id'), at=q.get('answered_at') or q.get('asked_at'), by=q.get('answered_by') or q.get('answer_source'))
        if not value or not labels or not any(pids):
            continue
        if len(labels) != 1:
            skipped.append(dict(provenance, value=value, reason='one answer went to several different form questions'))
            continue
        for pid in dict.fromkeys(p for p in pids if p):
            found.append((labels.copy().pop(), value, pid, provenance))
    for pid, rec in recs.items():
        for b in review_boxes(root, rec):
            value = flat(b.get('value'))
            if (b.get('state') == 'approved' and str(b.get('approved_by') or '').startswith(PERSON[:2]) and value
                    and b.get('type') != 'file' and not str(b.get('source') or '').startswith(('resume', 'materials.'))):
                found.append((flat(b['label']), value, pid, dict(review_box=b.get('key'), at=b.get('approved_at'), by=b.get('approved_by'))))
    return found, skipped, threshold


def harvest(root, questions, recs):
    """Saved answers with meaning, scope and provenance, and the label rules that reach them."""
    from workflow import AUTH_FACT, Workflow, normalize
    from proposals import PlanningBrowser
    workflow = Workflow(root, browser=PlanningBrowser({'fields': []}), agents=NoAgents())
    threshold = workflow.threshold()
    found, skipped, _ = candidates(root, questions, recs, threshold)
    groups = {}
    for label, value, pid, provenance in found:
        rec = recs.get(pid) or {}
        reason = ('a consent or certification: the Approve tap covers it each time' if CONSENT.search(label) else
                  'a quiz answer, not a fact about him' if QUIZ.search(label) else
                  'a file, which comes from the CV step' if FILE.search(value) else
                  'not an answer (an instruction or a choice to leave it empty)' if META_CHOICES.search(value) else
                  'approved wording, kept with the earlier answers' if len(value.split()) >= threshold else
                  'a writing question: the drafter reuses approved wording instead' if ESSAY.search(label) else
                  'true only for a time window' if TIME_BOUND.search(label) else None)
        if reason:
            skipped.append(dict(provenance, label=label, value=value, posting_id=pid, reason=reason))
            continue
        auth = bool(AUTH_FACT.search(label))
        country, _ = infer_country(rec)
        if auth and not country:
            skipped.append(dict(provenance, label=label, value=value, posting_id=pid,
                                reason='a work-authorization answer whose job country is not on record'))
            continue
        scope, identity = ('country', country) if auth else ('employer', rec.get('company'))
        groups.setdefault((normalize(label), scope, identity), []).append((label, value, pid, provenance, country))
    saved_path, labels_path = workflow.answer_path('saved.json', write=True), workflow.answer_path('labels.json', write=True)
    saved, labels = read_json(saved_path, {}) or {}, read_json(labels_path, {}) or {}
    harvested = []
    for (_, scope, identity), rows in sorted(groups.items(), key=lambda item: str(item[0])):
        values = {normalize(value) for _, value, *_ in rows}
        if len(values) != 1:
            # What the form itself holds, in a box he approved, outranks a harness question's own option wording.
            boxes = [row for row in rows if row[3].get('review_box')]
            if boxes and len({normalize(row[1]) for row in boxes}) == 1:
                skipped.extend(dict(provenance, label=label, value=value, posting_id=pid,
                                    reason='superseded by the value he approved on the form') for label, value, pid, provenance, _ in rows
                               if not provenance.get('review_box'))
                rows, values = boxes, {normalize(boxes[0][1])}
        if len(values) != 1:
            skipped.extend(dict(provenance, label=label, value=value, posting_id=pid,
                                reason='he gave different answers to this question') for label, value, pid, provenance, _ in rows)
            continue
        label, value, pid, provenance, country = max(rows, key=lambda row: str(row[3].get('at') or ''))
        rule = labels.get(label) or {}
        if rule.get('origin') not in (None, 'person', 'classifier') or rule.get('scope') not in (None, scope) and rule.get('origin') == 'person':
            skipped.append(dict(provenance, label=label, value=value, posting_id=pid, reason='an existing label rule says otherwise'))
            continue
        labels[label] = dict(disposition='ask', scope=scope, meaning=label, origin='person',
                             imported_from='harness answer ' + str(provenance.get('question') or provenance.get('review_box')))
        write_json(labels_path, labels)
        rec = dict(recs[pid], country=country) if country else recs[pid]
        key = workflow.cache_key({'name': label, 'scope': scope, 'meaning': label}, rec, personal=True)
        saved[key] = dict(value=value, name=label, field_name=label, scope=scope, meaning=label,
                          approved_at=provenance.get('at') or now(), posting_id=pid, answer_source=provenance.get('by') or 'phone',
                          country=country, personal=True, imported_from=dict(provenance, posting_id=pid, harness=True),
                          **({'company': identity} if scope == 'employer' else {}))
        harvested.append(dict(label=label, value=value, scope=scope, applies_to=identity, posting_id=pid, provenance=provenance,
                              applications=sorted({row[2] for row in rows})))
    write_json(saved_path, saved)
    write_json(labels_path, labels)
    return harvested, skipped


def profile_rules(root, recs):
    """A harness label that it filled from a profile key, reproducing that key's value on every form it was seen on."""
    import yaml
    from answer_fields import profile_node, profile_value
    from workflow import confirmed_material, normalize
    profile = confirmed_material(yaml.safe_load((Path(root) / 'profile.yml').read_text()) or {})
    seen = {}
    for rec in recs.values():
        for b in review_boxes(root, rec):
            key, value = b.get('profile_key'), flat(b.get('value'))
            if not isinstance(key, str) or not key.strip() or not value:
                continue
            known = profile_value(profile, key)
            node = profile_node(profile, key)
            names = {normalize(known)} | {normalize(a) for a in (node.get('alternatives') or [] if isinstance(node, dict) else [])}
            ok = known is not None and not isinstance(known, (dict, list)) and normalize(value) in names
            seen.setdefault(flat(b['label']), set()).add(key if ok else None)
    path = Path(root) / 'answers/labels.json'
    labels = read_json(path, {}) or {}
    added = {}
    for label, keys in sorted(seen.items()):
        if len(keys) == 1 and None not in keys and label not in labels:
            key = keys.pop()
            labels[label] = added[label] = dict(disposition='profile', profile_key=key, scope='person', meaning=key,
                                                origin='classifier', imported_from='harness review box (profile: ' + key + ')')
    write_json(path, labels)
    return added


# ── retire the old questions ────────────────────────────────────────────────────────────────────────────────────

def retire(root):
    """Every imported question moves to private history; the active Questions folder starts empty."""
    folder = Path(root) / 'data/questions'
    paths = sorted(folder.glob('*.json')) if folder.is_dir() else []
    if not paths:
        return None
    fingerprint = hashlib.sha256(json.dumps({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
                                            sort_keys=True).encode()).hexdigest()
    history = Path(root) / '.private/history/imported-questions' / fingerprint
    history.mkdir(parents=True, exist_ok=True, mode=0o700)
    manifest = []
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        target = history / path.name
        path.rename(target)
        manifest.append({'file': path.name, 'history': target.relative_to(root).as_posix(), 'sha256': digest})
    write_json(history / 'manifest.json', {'version': 2, 'authority': 'historical only; nothing here is asked again. '
                                           'Answers moved to answers/; live applications were re-checked (' + REPORT + ').',
                                           'files': manifest})
    return history.relative_to(root).as_posix()


# ── re-check the live applications ──────────────────────────────────────────────────────────────────────────────

class NoAgents:
    """The re-check runs no agents: field meanings come from label rules and the stored form, drafts are written at fill."""
    def task(self, role, payload):
        if role == 'drafter':
            return {'value': None}
        raise Refused('RECHECK_AGENT', 'The re-check runs no ' + str(role) + '; this field needs a label rule.')


def _planner(workflow, pid, directory):
    from proposals import PlanningWorkflow
    class StoredForm(PlanningWorkflow):
        def verified_materials(self, rec, *, roles=None):
            return {}  # Uploads come from the CV step, never from Questions.
    return StoredForm(workflow, pid, directory)


def is_essay(box, label, value, flags, threshold):
    """A writing question the drafter answers (the engine's `draft` disposition), not a fact or a yes-or-no call."""
    return box.get('kind') == 'answer' and not HIS_CALL.search(flags) and (
        len(value.split()) >= threshold or bool(ESSAY.search(label)) and not YES_NO.match(label))


def stored_options(box):
    """The form's own options: the box's list, or the list the harness quoted when no option matched."""
    options = [flat(o) for o in box.get('options') or [] if flat(o)]
    if not options:
        import ast
        match = re.search(r"options (\[[^\]]*\])", str(box.get('fill_status') or ''))
        try:
            quoted = ast.literal_eval(match.group(1)) if match else []
        except (ValueError, SyntaxError):
            quoted = []
        options = [flat(o) for o in quoted if isinstance(o, str) and flat(o)]
    return [o for o in options if not re.match(r'^(?:select\b|please (?:choose|select)|choose\b|--)', o, re.I)]


def _upload(box):
    return box.get('type') == 'file' or str(box.get('source') or '').startswith(('resume', 'materials.'))


def _empty(box):
    return not flat(box.get('value')) or str(box.get('fill_status') or '').startswith(('left blank', 'fill failed'))


def form(rec, boxes, labels, threshold, profile):
    """The stored form as a planning page: field shapes, the classification the harness evidence gives, and its values.

    Returns (page, seeds, notes). A label rule decides a field exactly as on a live form; otherwise the harness box
    does: its profile key, a drafted text, or its stored value. Seeds are stored values the worker would refill as
    they are (CV entries, acknowledgements, screening-rule answers, the answers file, drafts); saved answers,
    profile facts and current replies still take precedence over a seed inside the engine. A profile fact is never
    seeded, so a fact the profile still marks for confirmation stays unknown.
    """
    from answer_fields import profile_value
    from field_policy import personal_control
    fields, seeds, notes, names, guarded = [], [], {}, {}, []
    for b in boxes:
        if _upload(b):
            continue
        label = flat(b['label'])
        names[label] = names.get(label, 0) + 1
        name = label if names[label] == 1 else f'{label} ({names[label]})'
        options = stored_options(b)
        field = dict(name=name, type=b.get('type') or 'text', required=bool(b.get('required')), options=options, value='',
                     write={'command': 'select' if options else 'fill'}, compare={'mode': 'exact'}, section=flat(b.get('step')))
        if personal_control(field) or BOT_CHECK.search(label) or (labels.get(label) or {}).get('human_only'):
            guarded.append(label)  # The engine stops here for him at fill; it is not a Question about a fact.
            continue
        value, flags = flat(b.get('value')), ' '.join(flat(f.get('text') or f.get('message')) for f in b.get('flags') or [] if isinstance(f, dict))
        essay = is_essay(b, label, value, flags, threshold)
        stored = labels.get(name) or labels.get(label)
        key = (stored or {}).get('profile_key') if (stored or {}).get('disposition') == 'profile' else None if stored else b.get('profile_key')
        known = profile_value(profile, key) if isinstance(key, str) and key.strip() else None
        if isinstance(known, (dict, list)):
            key = known = None  # A whole profile section (a repeater entry) is the worker's to lay out, not one fact.
        if stored:
            if name not in labels:
                field.update({k: stored[k] for k in ('disposition', 'profile_key', 'scope', 'meaning', 'value_map') if k in stored})
        elif key:
            field.update(disposition='profile', profile_key=key, scope='person', meaning=key)
        elif essay:
            field.update(disposition='draft', scope='application', meaning=label)
        elif _empty(b):
            field.update(disposition='ask' if field['required'] else 'profile', scope='employer', meaning=label)
        else:
            field.update(disposition='profile', scope='application', meaning=label)
        if key and options and value in options and known is not None and str(known) != value:
            # The option the stored form chose for this profile fact (a site's own wording, like "United States +1").
            field['value_map'] = {str(known): value}
        if value and not _empty(b) and not key and (stored or {}).get('disposition') != 'ask':
            source = 'draft' if essay else re.sub(r'\s*\(.*$', '', str(b.get('source') or 'the stored form')).strip() or 'the stored form'
            if options and value not in options:
                value = next((o for o in options if o.casefold() == value.casefold()), value)
            seeds.append(dict(name=name, value=value, source=source, material_dependent=False, missing=False, step_id='application'))
        notes[name] = dict(label=label, kind=b.get('kind'), harness_source=b.get('source'), flags=flags, essay=bool(essay))
        fields.append(field)
    url = (rec.get('posting') or {}).get('apply_url') or rec.get('url')
    page = dict(url=url, fields=fields, step={'id': 'application', 'label': 'Application'}, heading=rec.get('title') or '')
    return page, seeds, notes, guarded


def ask_rules(root, recs, threshold):
    """Label rules for the required fields of live forms that only he can answer, so his answer is kept per company."""
    import yaml
    from answer_fields import profile_value
    from workflow import confirmed_material
    path = Path(root) / 'answers/labels.json'
    labels = read_json(path, {}) or {}
    profile = confirmed_material(yaml.safe_load((Path(root) / 'profile.yml').read_text()) or {}) if (Path(root) / 'profile.yml').is_file() else {}
    added = {}
    for rec in recs.values():
        if not live(rec):
            continue
        for b in review_boxes(root, rec):
            label = flat(b['label'])
            flags = ' '.join(flat(f.get('text') or f.get('message')) for f in b.get('flags') or [] if isinstance(f, dict))
            essay = is_essay(b, label, '', flags, threshold)
            key = b.get('profile_key') if isinstance(b.get('profile_key'), str) and b['profile_key'].strip() else None
            # A key that names no single confirmed fact (the harness's "education (Hindustan ...)", a whole section) is
            # his to answer here, so his answer is kept per company like any other.
            known = profile_value(profile, key) if key else None
            fact = known is not None and not isinstance(known, (dict, list))
            if (_upload(b) or not b.get('required') or not _empty(b) or fact or essay or label in labels):
                continue
            labels[label] = added[label] = dict(disposition='ask', scope='application' if POSITION.match(label) else 'employer',
                                                meaning=label, origin='classifier',
                                                **({'human_only': True} if BOT_CHECK.search(label) else {}),
                                                imported_from='harness review box: required, ' + flat(b.get('fill_status'))[:80])
    write_json(path, labels)
    return added


def recheck(root):
    """Each live application's stored form through the planning fill; Questions only for what is still needed."""
    from proposals import PlanningBrowser
    from workflow import Workflow, normalize
    root = Path(root)
    workflow = Workflow(root, browser=PlanningBrowser({'fields': []}), agents=NoAgents())
    mode = workflow.settings.get('review_mode') or 'two_tap'
    threshold = workflow.threshold()
    labels = read_json(workflow.answer_path('labels.json'), {}) or {}
    from workflow import confirmed_material
    profile = confirmed_material(workflow.profile())
    earlier = {(e.get('company'), normalize(e.get('question')), normalize(e.get('answer'))) for e in workflow.earlier_answers(limit=10 ** 6)}
    results, asked = [], {}
    scratch = root / '.private/proposal-runs'
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path in sorted((root / 'data/postings').glob('*.json')):
        rec = read_json(path)
        if not live(rec):
            continue
        country, evidence = infer_country(rec)
        if country and not rec.get('country'):
            rec['country'] = country
            rec.setdefault('career_import', {})['country_from'] = dict(evidence=evidence, by='question move')
            write_json(path, rec)
        boxes = review_boxes(root, rec)
        page, seeds, notes, guarded = form(rec, boxes, labels, threshold, profile)
        outcome = dict(posting_id=rec['id'], company=rec.get('company'), title=rec.get('title'), fields=len(page['fields']),
                       uploads=sum(1 for b in boxes if _upload(b)), stops_for_him=guarded,
                       known={}, drafted_at_fill=[], asked=[], left_empty=[], approve=[])
        if not page['fields']:
            outcome['note'] = 'no stored form fields: the old fill stopped before the form, so the worker reads it fresh'
            results.append(outcome)
            continue
        try:
            with tempfile.TemporaryDirectory(dir=scratch, prefix='recheck-') as directory:
                planner = _planner(workflow, rec['id'], directory)
                write_json(Path(directory) / 'plan.json', {'rows': seeds, 'material_digest': planner.material_digest(rec)})
                # The stored values were filled for this job's country (its authorization answers stay valid).
                write_json(Path(directory) / 'form_fill.json', {'posting_id': rec['id'], 'country': workflow.country(rec),
                                                                'rows': [{'name': row['name']} for row in seeds]})
                browser = PlanningBrowser(page)
                planner.browser = browser
                rows, _ = planner._fill_page(rec, browser.read(), page['url'], None)
        except Refused as error:
            outcome.update(error=error.code, reason=str(error))
            results.append(outcome)
            continue
        asks = []
        for row in rows:
            note = notes.get(row['name'], {})
            if row.get('missing') and row.get('disposition') == 'draft':
                outcome['drafted_at_fill'].append(note.get('label') or row['name'])
            elif row.get('missing'):
                asks.append(row)
            elif row.get('source') == 'empty optional' or row.get('value') in ('', None):
                outcome['left_empty'].append(note.get('label') or row['name'])
            else:
                outcome['known'][row['source']] = outcome['known'].get(row['source'], 0) + 1
                if row['source'] in ('reused', 'person answer'):
                    outcome.setdefault('saved_answers_used', []).append(dict(label=note.get('label') or row['name'], value=row['value']))
                if (row.get('source') == 'draft' and mode == 'two_tap' and len(str(row['value']).split()) >= threshold and
                        (rec.get('company'), normalize(note.get('label')), normalize(row['value'])) not in earlier):
                    outcome['approve'].append(row)
        fresh = []
        for row in asks:
            group = (rec.get('company'), normalize(notes.get(row['name'], {}).get('label') or row['name']))
            if row.get('scope') == 'application':
                group += (rec['id'],)
            if group in asked:
                asked[group]['applications'].append(rec['id'])
                outcome['asked'].append(dict(label=row['name'], reason='asked once for ' + str(rec.get('company')), question=asked[group]['id']))
                continue
            options = row.get('options') or []
            if not options and row.get('type') in ('radio', 'yesno', 'select', 'dropdown') and YES_NO.match(row['name']):
                options = ['Yes', 'No']  # A yes-or-no form question whose options were not stored.
            kind = row.get('type') if row.get('type') == 'multiselect' and options else 'select' if options else 'text'
            fresh.append(dict(row, options=options, type=kind))
        if fresh:
            workflow.missing_questions(rec, fresh)
        import questions
        mine = {(q.get('applies_to') or {}).get('form_question'): q for q in questions.list_q(workflow.question_paths(), 'open')
                if (q.get('posting_id') or (q.get('applies_to') or {}).get('posting_id')) == rec['id']}
        for row in fresh:
            q = mine.get(row['name'])
            if not q:
                continue
            note = notes.get(row['name'], {})
            reason = ('required, and no saved answer, profile fact or approved wording covers it' +
                      ('; the harness reviewer said only he can answer it' if HIS_CALL.search(note.get('flags') or '') else ''))
            q['career_import'] = dict(version=2, recheck=True, reason=reason, harness_source=note.get('harness_source'))
            # The company card already names the company and the application; keep only the posting links.
            q['context'] = '\n'.join(line for line in str(q.get('context') or '').split('\n')
                                     if line.strip() != f"{rec['company']} · {rec['title']}").strip() or None
            questions.write_q(workflow.question_paths(), q)
            group = (rec.get('company'), normalize(note.get('label') or row['name'])) + ((rec['id'],) if row.get('scope') == 'application' else ())
            asked[group] = dict(id=q['id'], applications=[rec['id']])
            outcome['asked'].append(dict(label=row['name'], reason=reason, question=q['id']))
        for row in outcome.pop('approve'):
            q = questions.add(workflow.question_paths(), topic='application', title=row['name'][:questions.MAX_TITLE],
                              question=row['name'][:questions.MAX_QUESTION], kind='confirm', context=row['value'], posting_id=rec['id'],
                              applies_to={'posting_id': rec['id'], 'form_question': row['name'], 'country': workflow.country(rec)})
            q['career_import'] = dict(version=2, recheck=True, reason='a drafted answer, and two-tap mode asks for approval')
            questions.write_q(workflow.question_paths(), q)
            outcome['asked'].append(dict(label=row['name'], reason=q['career_import']['reason'], question=q['id']))
        results.append(outcome)
    # One answer covers a company's identical question on its other applications (employer-scoped label rule).
    import questions
    paths = workflow.question_paths()
    for group in asked.values():
        if len(group['applications']) > 1:
            q = questions.read_q(paths, group['id'])
            titles = [flat((read_json(root / 'data/postings' / (pid + '.json'), {}) or {}).get('title')) for pid in group['applications']]
            q['context'] = (f"One answer covers all {len(titles)} applications here: " + '; '.join(titles) + '.')
            q['career_import']['applications'] = group['applications']
            questions.write_q(paths, q)
    return dict(review_mode=mode, applications=results)


def after(root):
    import questions
    rows = []
    for q in questions.list_q(questions.Paths.for_workspace(root), 'open'):
        pid = q.get('posting_id') or (q.get('applies_to') or {}).get('posting_id')
        rec = read_json(Path(root) / 'data/postings' / (str(pid) + '.json'), {}) or {}
        rows.append(dict(company=rec.get('company'), application=rec.get('title'), posting_id=pid, kind=q.get('kind'),
                         question=q.get('question'), options=q.get('options'), reason=(q.get('career_import') or {}).get('reason'),
                         covers=len((q.get('career_import') or {}).get('applications') or [pid])))
    return sorted(rows, key=lambda r: (str(r['company']), str(r['application']), str(r['question'])))


def chosen_answers(root, answers):
    """Answers he chose for the move: saved with their scope and a person label rule, replacing a carried answer."""
    from workflow import Workflow, normalize
    workflow = Workflow(root, browser=_planning_browser(), agents=NoAgents())
    saved_path, labels_path = workflow.answer_path('saved.json', write=True), workflow.answer_path('labels.json', write=True)
    saved, labels = read_json(saved_path, {}) or {}, read_json(labels_path, {}) or {}
    recs, applied = records(root), []
    for row in answers or []:
        label, scope = row['question'], row['scope']
        # A narrower choice replaces only its own company's or posting's answer of the same scope, so two postings'
        # application answers to one question both stay.
        replaced = sorted(key for key, entry in saved.items() if normalize(entry.get('name')) == normalize(label)
                          and (scope == 'person' or entry.get('scope') != scope
                               or (entry.get('company') if scope == 'employer' else entry.get('posting_id'))
                               == row.get('company' if scope == 'employer' else 'posting_id')))
        for key in replaced:
            saved.pop(key)
        labels[label] = dict(disposition='ask', scope=scope, meaning=label, origin='person', imported_from='import choice')
        write_json(labels_path, labels)
        rec = recs.get(row.get('posting_id')) or {'id': 'import-choice', 'company': row.get('company')}
        key = workflow.cache_key({'name': label, 'scope': scope, 'meaning': label}, rec, personal=True)
        saved[key] = dict(value=row['value'], name=label, field_name=label, scope=scope, meaning=label, approved_at=now(),
                          posting_id=row.get('posting_id'), answer_source='import choice', country=None, personal=True,
                          imported_from=dict(choice='answers', given=row.get('given')),
                          **({'company': row['company']} if scope == 'employer' else {}))
        applied.append(dict(row, key=key, replaced=replaced))
    write_json(saved_path, saved)
    return applied


def move(root, answers=None):
    """The whole step for a harness import: answers move, old questions retire, live applications are re-checked."""
    root = Path(root)
    from workflow import Workflow
    recs = records(root)
    folder = root / 'data/questions'
    files = sorted(folder.glob('*.json')) if folder.is_dir() else []
    old = [q for q in (read_json(p) for p in files) if isinstance(q, dict)]
    report = dict(version=1, at=now(), before=before(old, recs), approved_wording=len(approved_wording(root)),
                  label_rules=sorted(profile_rules(root, recs)))
    report['harvested'], report['not_harvested'] = harvest(root, old, recs)
    # His explicit import choices come after the harvest, so they win, and before the re-check, so it uses them.
    report['chosen_answers'] = chosen_answers(root, answers)
    report['retired_to'] = retire(root)
    report['retired'] = len(files)
    report['ask_rules'] = sorted(ask_rules(root, recs, Workflow(root, browser=_planning_browser(), agents=NoAgents()).threshold()))
    report['recheck'] = recheck(root)
    report['after'] = after(root)
    write_json(root / REPORT, report)
    return report


def _planning_browser():
    from proposals import PlanningBrowser
    return PlanningBrowser({'fields': []})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--home', type=Path, required=True, help='an imported workspace')
    parser.add_argument('--recheck', action='store_true', help='only re-check the live applications (answers and history stay as they are)')
    args = parser.parse_args(argv)
    if not harness_import(args.home):
        raise SystemExit('Only a workspace imported from a harness has old questions to move.')
    print(json.dumps(recheck(args.home) if args.recheck else move(args.home), ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
