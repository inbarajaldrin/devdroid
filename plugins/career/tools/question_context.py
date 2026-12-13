#!/usr/bin/env python3
"""Context and proposals for Questions items, written where the questions are created.

Every application question carries `job`: the role, its location and its workplace (on-site, hybrid, remote) as
the record states them, so each item in Questions can say which job it belongs to.

A question whose answer already follows from the profile is never asked blank. Its value is derived and shown as
the U17 pre-filled pick (`proposed_answer`), with a one-line reason in `suggestion`:
- degree questions: the profile's education mapped to the form's own options (B.Tech is a bachelor's, PhD in
  progress is a doctorate), highest completed or in progress as the form asks;
- dates in the form's own format: his availability from the profile ("01/27 – 12/27"), or the season list.

Judgment questions (housing, relocation, transportation, availability, fit with the role) get the drafter's proposed
answer with its reason, through the normal role entrance (`Agents.task('drafter', {operation: 'suggest', ...})`), and
a deterministic context line about what the question asks:
- a question about the posting's own list ("the Required Specific Experience listed in the description") shows that
  list word for word, and the drafter weighs every item of it, not one line;
- a place question (housing, relocation, commute, on-site) shows the company, job location and workplace and where he
  lives; a transportation question adds the posting's own sentences about getting there and the profile's fact on it,
  and gets no proposal while the profile has no such fact (whether he has a car is his to say);
- other judgment questions show no line; the job line above the item names the job.
A drafter that is not configured, refuses or returns something unusable leaves the context line alone; nothing is
invented.

Every proposal is only a pick he confirms: untouched counts as accepted when he taps the company's Send (U17), and
nothing is sent without that Send.

CLI: `question_context.py --home WORKSPACE` enriches every open application question again (used after the
drafter is configured, or on a moved user's copy).
"""
from __future__ import annotations

import argparse
import calendar
import json
from pathlib import Path
import re

from runtime import Refused, now, read_json

VERSION = 1
MONTHS = {name.casefold(): i for i, name in enumerate(calendar.month_name) if name}
MONTHS.update({name.casefold(): i for i, name in enumerate(calendar.month_abbr) if name})
MONTH_YEAR = re.compile(r'\b(' + '|'.join(sorted(MONTHS, key=len, reverse=True)) + r')\.?\s+(\d{4})\b', re.I)
SEASONS = ('spring', 'summer', 'fall', 'autumn', 'winter')

DEGREE_LABEL = re.compile(r'\b(?:degree|education level|level of education|highest (?:level of )?education)\b', re.I)
NOT_DEGREE = re.compile(r'\b(?:major|field|discipline|school|university|college|gpa|date|year|graduat\w*|minor|concentration|'
                        r'institution|when|expected)\b', re.I)
DATES_LABEL = re.compile(r'\b(?:start|end|available|availability|time ?frame|season|semester|term|dates?|stay)\b', re.I)
NOT_DATES = re.compile(r'\b(?:graduat\w*|birth|degree|salary|pay|notice period)\b', re.I)
COMPLETED = re.compile(r'\b(?:completed|earned|obtained|received|attained|conferred|hold)\b', re.I)
PURSUING = re.compile(r'\b(?:pursuing|current(?:ly)?|in progress|enrolled|working towards?)\b', re.I)
# Questions only he can decide, where a short context line and a proposal help him choose.
JUDGMENT = re.compile(r'\b(?:housing|relocat\w*|transportation|commut\w*|on-?site|in[- ]person|travel|drive|car|'
                      r'available|availability|start|end|season|semester|time ?frame|stay|hours|full[- ]time|part[- ]time|'
                      r'excited|interest(?:ed)?|startup|fast|pace|comfortable|willing|experience|published|portfolio|'
                      r'access to|stable)\b', re.I)
QUIZ = re.compile(r'^\s*which of the following\b(?!.*\byou\b)', re.I)
NOT_JUDGMENT = re.compile(r'\b(?:legal name|full name|passport|government id|social security|ssn|password|(?:verification|security|access|one-time) code|'
                          r'gender|race|ethnic\w*|veteran|disabilit\w*|sponsor\w*|authori[sz]\w*|visa|citizen\w*)\b', re.I)
WORKPLACE = (('on-site', re.compile(r'\bon-?site\b|\bin[- ]office\b', re.I)), ('hybrid', re.compile(r'\bhybrid\b', re.I)),
             ('remote', re.compile(r'\bremote\b', re.I)))
# Questions about where the job is against where he lives: only these get the location line.
PLACE = re.compile(r'\b(?:housing|relocat\w*|transportation|commut\w*|on-?site|in[- ]person|travel|drive|driving|car|vehicle|'
                   r'locally|local|location|move|moving|office)\b', re.I)
# Getting to work: the profile rarely says whether he has a car, so no pick is proposed without that fact.
TRANSPORT = re.compile(r'\b(?:transportation|commut\w*|vehicle|car|drive|driving|driver\'?s licen[cs]e)\b', re.I)
TRANSPORT_FACT = ('transportation', 'reliable_transportation', 'has_car', 'car', 'vehicle', 'drivers_license', 'commute')
COMMUTE_TEXT = re.compile(r'\b(?:commut\w*|transit|rail|train|subway|parking|shuttle|bus|car is|charlie card|public transportation)\b', re.I)
# A question about the posting's own list ("the Required Specific Experience listed in the description"). Some forms
# join the words ("listedin"), so the verb has no closing word boundary.
LISTED = re.compile(r'\b(experience|qualifications?|requirements?|skills)\W+(?:\w+\W+){0,3}?(?:listed|stated|outlined|described|mentioned)', re.I)
HEADINGS = ('required specific experience', 'required experience', 'required qualifications', 'minimum qualifications',
            'basic qualifications', 'requirements', 'qualifications', 'required skills', 'what you will need', "what you'll need")


def flat(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def plain(text):
    """User-facing text without em dashes."""
    return flat(str(text or '').replace(' — ', ', ').replace('—', ', '))


def scalar(node):
    if isinstance(node, dict):
        return None if node.get('confirm') else node.get('value')
    return node


def alternatives(node):
    return [str(a) for a in (node.get('alternatives') or [])] if isinstance(node, dict) else []


def find_key(profile, names):
    """The first node named like one of `names`, anywhere in the profile (the profile's layout is the person's)."""
    stack = [profile]
    while stack:
        node = stack.pop(0)
        if isinstance(node, dict):
            for name in names:
                if name in node and node[name] is not None:
                    return node[name]
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
        elif isinstance(node, list):
            stack.extend(v for v in node if isinstance(v, (dict, list)))
    return None


# ── the job ─────────────────────────────────────────────────────────────────────────────────────────────────────

def workplace(rec):
    """On-site, hybrid or remote when the record says so plainly: its location, or the posting's own LinkedIn tag."""
    note = re.search(r'\(([^)]*)\)', flat(rec.get('location') or (rec.get('posting') or {}).get('location')))
    for name, pattern in WORKPLACE:
        if note and pattern.search(note.group(1)):
            return name
    text = str((rec.get('posting') or {}).get('description') or rec.get('description') or '')
    tag = re.search(r'#LI-(Onsite|Hybrid|Remote)\b', text, re.I)
    if tag:
        return {'onsite': 'on-site'}.get(tag.group(1).casefold(), tag.group(1).casefold())
    return None


def job(rec):
    location = flat(rec.get('location') or (rec.get('posting') or {}).get('location'))
    return dict(role=flat(rec.get('title')) or None, company=flat(rec.get('company')) or None,
                location=re.sub(r'\s*\([^)]*\)\s*$', '', location) or None, workplace=workplace(rec))


def home(profile):
    node = profile.get('location') if isinstance(profile.get('location'), dict) else {}
    display = flat(scalar(node.get('display')))
    if display:
        return re.sub(r',\s*(?:USA|US|United States)$', '', display)
    parts = [flat(scalar(node.get(k))) for k in ('city', 'state_code')]
    return ', '.join(p for p in parts if p) or None


def description(rec):
    return str((rec.get('posting') or {}).get('description') or rec.get('description') or '')


def commute_facts(rec, limit=2):
    """The posting's own sentences about getting to work (transit, parking, a commuting card), word for word."""
    out = []
    for line in description(rec).splitlines():
        for sentence in re.split(r'(?<=[.!?])\s+', line.strip()):
            if COMMUTE_TEXT.search(sentence) and len(sentence.split()) >= 6 and sentence not in out:
                out.append(sentence if len(sentence) <= 220 else sentence[:217].rstrip() + '...')
    return out[:limit]


def transport_fact(profile):
    node = find_key(profile, TRANSPORT_FACT)
    value = flat(scalar(node)) if node is not None and not isinstance(scalar(node), (dict, list)) else ''
    return value or None


def context_line(rec, profile, label=''):
    facts, place = job(rec), home(profile)
    where = ', '.join(x for x in (facts['location'], facts['workplace']) if x) or 'location not on record'
    line = f"{facts['company'] or 'This job'}, {where}." + (f' You live in {place}.' if place else '')
    if TRANSPORT.search(label):
        line += ''.join(f' The posting says: "{s}"' for s in commute_facts(rec))
        fact = transport_fact(profile)
        line += f' Your profile on getting to work: {fact}.' if fact else ''
    return plain(line)


def listed_requirements(rec, label):
    """(heading, items) the posting lists under the heading the question names, word for word, or None.

    "Do you have the Required Specific Experience listed in the description?" asks about that whole list, so the
    card shows the list itself, not the job's location or one line of it."""
    if not LISTED.search(label):
        return None
    named = re.search(r'((?:[A-Z][\w-]*\s+){0,3}(?:Experience|Qualifications?|Requirements?|Skills))\b', label)
    wanted = ([named.group(1).casefold()] if named else []) + [h for h in HEADINGS if h != (named.group(1).casefold() if named else None)]
    lines = [re.sub(r'\s+', ' ', ln).strip() for ln in description(rec).splitlines()]
    for heading in wanted:
        start = next((i for i, ln in enumerate(lines) if ln.rstrip(':').casefold() == heading), None)
        if start is None:
            continue
        i = start + 1
        while i < len(lines) and not lines[i]:
            i += 1
        items = []
        while i < len(lines) and lines[i] and lines[i].rstrip(':').casefold() not in HEADINGS and len(items) < 10:
            item = re.sub(r'^[-*•·]\s*', '', lines[i])
            items.append(item if len(item) <= 240 else item[:237].rstrip() + '...')
            i += 1
        if items:
            return lines[start].rstrip(':'), items
    posted = (rec.get('posting') or {}).get('requirements')
    if isinstance(posted, list) and posted:
        return 'Requirements', [flat(x)[:240] for x in posted[:10] if flat(x)]
    return None


def listed_line(rec, listed):
    heading, items = listed
    company = flat(rec.get('company')) or 'The posting'
    return plain(f'{company} lists under "{heading}": ' + '; '.join(f'({n}) {item.rstrip(".;")}' for n, item in enumerate(items, 1)) + '.')


# ── degree ──────────────────────────────────────────────────────────────────────────────────────────────────────

LEVEL_WORDS = ((5, re.compile(r'\b(?:ph\.? ?d|doctor\w*|d\.?sc|ed\.?d)\b', re.I)), (4, re.compile(r'\bmaster\w*|\bm\.?b\.?a\b', re.I)),
               (3, re.compile(r'\bbachelor\w*', re.I)), (2, re.compile(r'\bassociate\w*', re.I)),
               (1, re.compile(r'\bged\b|high school|secondary', re.I)))
COMPACT = {'phd': 5, 'dphil': 5, 'edd': 5, 'dsc': 5, 'ma': 4, 'ms': 4, 'msc': 4, 'mba': 4, 'meng': 4, 'mtech': 4, 'mfa': 4, 'mph': 4,
           'ba': 3, 'bs': 3, 'bsc': 3, 'bas': 3, 'bba': 3, 'bsba': 3, 'bcom': 3, 'btech': 3, 'be': 3, 'beng': 3, 'bfa': 3,
           'aa': 2, 'as': 2, 'aas': 2, 'ged': 1}
LAW = {'jd', 'llb', 'llm'}


def compact(text):
    return re.sub(r'[^a-z]', '', re.sub(r'\([^)]*\)', ' ', str(text)).casefold())


def degree_level(text):
    """5 doctorate, 4 master's, 3 bachelor's, 2 associate, 1 high school; None for law degrees and unknown text."""
    key = compact(text)
    if key in LAW:
        return None
    if key in COMPACT:
        return COMPACT[key]
    for level, pattern in LEVEL_WORDS:
        if pattern.search(str(text)):
            return level
    inner = re.search(r'\(([^)]*)\)', str(text))
    return COMPACT.get(compact(inner.group(1))) if inner else None


def degrees(profile):
    """Each education entry as (level, entry) with its degree's level, newest first as written."""
    out = []
    for entry in profile.get('education') or []:
        if not isinstance(entry, dict):
            continue
        node = entry.get('degree')
        names = [n for n in [scalar(node), *alternatives(node)] if n]
        level = next((degree_level(n) for n in names if degree_level(n)), None)
        if level:
            out.append((level, dict(entry, degree_name=flat(scalar(node)) or names[0], degree_names=names)))
    return out


def entry_text(entry):
    end = scalar(entry.get('end'))
    when = (f'in progress, ends {end}' if end else 'in progress') if entry.get('in_progress') else (f'finished {end}' if end else 'finished')
    return f"{entry['degree_name']}, {flat(entry.get('school'))} ({when})"


def pick_option(entry, level, options):
    """The form's option for this degree: its own wording first, then the same level (science before arts for STEM)."""
    names = {compact(n) for n in entry['degree_names']}
    exact = [o for o in options if compact(o) in names]
    if exact:
        return exact[0]
    same = [o for o in options if degree_level(o) == level]
    if not same:
        return None
    stem = re.search(r'engineer|science|robot|comput|math|physic|aero', flat(entry.get('field')), re.I)
    science = [o for o in same if re.match(r'^[bm]\.?\s?s', o.strip(), re.I)]
    return (science or same)[0] if stem else same[0]


def degree_proposal(label, options, profile):
    if not DEGREE_LABEL.search(label) or NOT_DEGREE.search(label):
        return None
    rows = degrees(profile)
    if not rows:
        return None
    done = [r for r in rows if not r[1].get('in_progress')]
    going = [r for r in rows if r[1].get('in_progress')]
    if COMPLETED.search(label) and done:
        pool, ambiguous = done, False
    elif PURSUING.search(label) and going:
        pool, ambiguous = going, False
    else:
        pool, ambiguous = rows, bool(going and done and max(going, key=lambda r: r[0])[0] > max(done, key=lambda r: r[0])[0])
    level, entry = max(pool, key=lambda r: r[0])
    value = pick_option(entry, level, options) if options else entry['degree_name']
    if not value:
        return None
    reason = 'Your highest degree: ' + entry_text(entry)
    if options and compact(value) not in {compact(n) for n in entry['degree_names']}:
        reason += f'; "{value}" is the closest option'
    reason += '.'
    if ambiguous:
        level2, entry2 = max(done, key=lambda r: r[0])
        other = pick_option(entry2, level2, options) if options else entry2['degree_name']
        if other and other != value:
            reason += f' If they mean completed, pick {other}' + ('.' if other == entry2['degree_name'] else f' ({entry2["degree_name"]}).')
    return value, plain(reason)


# ── dates ───────────────────────────────────────────────────────────────────────────────────────────────────────

def month_year(text):
    match = MONTH_YEAR.search(str(text or ''))
    return (int(match.group(2)), MONTHS[match.group(1).casefold().rstrip('.')]) if match else None


def availability(profile, rec):
    """(start, end, source text) from the profile's availability, its 'any term in YEAR' and the degree's end."""
    names = ['fulltime_start_availability', 'start_availability'] if rec.get('track') == 'fulltime' else ['start_availability']
    node = find_key(profile, names + ['availability', 'available_from'])
    text = flat(scalar(node))
    if not text:
        return None
    start = month_year(text)
    if not start:
        return None
    end, why = None, [f'Your profile: available from {calendar.month_name[start[1]]} {start[0]}']
    term = re.search(r'\bany (?:term|time|semester) in (\d{4})\b', text, re.I)
    if term:
        end = (int(term.group(1)), 12)
        why.append(f'any term in {term.group(1)}' + (' through CPT' if re.search(r'\bCPT\b', text) else ''))
    through = re.search(r'\b(?:through|until|till|to)\s+(' + MONTH_YEAR.pattern + r')', text, re.I)
    if not end and through:
        end = month_year(through.group(1))
    grad = find_key(profile, ['expected_graduation'])
    grad_at = month_year(scalar(grad)) if grad is not None else None
    if not grad_at:
        going = [e for _, e in degrees(profile) if e.get('in_progress') and re.fullmatch(r'\d{4}', flat(scalar(e.get('end'))))]
        grad_at = (int(flat(scalar(going[0].get('end')))), 12) if going else None
    if grad_at:
        if not end or grad_at < end:
            end = grad_at
        why.append(f'your degree ends {calendar.month_name[grad_at[1]]} {grad_at[0]}')
    seasons = [a for a in alternatives(node) if ';' in a and any(s in a.casefold() for s in SEASONS)]
    return dict(start=start, end=end, text=text, seasons=seasons[0] if seasons else None, reason='; '.join(why) + '.')


def fmt(at, style, last=False):
    year, month = at
    if style == 'MM/YY':
        return f'{month:02d}/{year % 100:02d}'
    if style == 'MM/YYYY':
        return f'{month:02d}/{year}'
    if style == 'MM/DD/YYYY':
        return f'{month:02d}/{calendar.monthrange(year, month)[1] if last else 1:02d}/{year}'
    if style == 'YYYY-MM':
        return f'{year}-{month:02d}'
    return f'{calendar.month_name[month]} {year}'


def date_style(label):
    text = label.upper().replace(' ', '')
    for style in ('MM/DD/YYYY', 'MM/YYYY', 'MM/YY', 'YYYY-MM'):
        if style in text:
            return style
    return 'Month YYYY'


def dates_proposal(label, options, profile, rec):
    if not DATES_LABEL.search(label) or NOT_DATES.search(label):
        return None
    known = availability(profile, rec)
    if not known:
        return None
    lower = label.casefold()
    if re.search(r'\b(?:season|semester|term)\b', lower) and not re.search(r'\bdates?\b', lower):
        names = [s.strip() for s in (known['seasons'] or '').split(';') if s.strip()]
        if options:
            chosen = [o for o in options if any(n.casefold() in o.casefold() or o.casefold() in n.casefold() for n in names)]
            if not chosen:
                return None
            return chosen[0], plain(known['reason'] + (' Any of ' + ', '.join(chosen) + ' works.' if len(chosen) > 1 else ''))
        return (', '.join(names), plain(known['reason'])) if names else None
    style = date_style(label)
    start, end = fmt(known['start'], style), fmt(known['end'], style, last=True) if known['end'] else None
    both = re.search(r'\bstart\b.*\bend\b|\bfrom\b.*\bto\b|time ?frame|\bdates\b', lower)
    end_only = re.search(r'\bend\b|\blatest\b|\bstay\b', lower) and not re.search(r'\bstart\b', lower)
    if options:
        return None  # A date list the form chose is matched by the engine, never guessed here.
    if end_only and end:
        value = end
        if re.search(r'\blatest\b', lower):
            known = dict(known, reason=known['reason'] + ' That is also the latest end it allows.')
    elif both and end:
        joiner = ' to ' if style == 'Month YYYY' and re.search(r'\bfrom\b.*\bto\b', lower) else ' – '
        value = start + joiner + end
    else:
        value = start
    return value, plain(known['reason'])


# ── the drafter's proposal ──────────────────────────────────────────────────────────────────────────────────────

def is_judgment(label):
    return bool(JUDGMENT.search(label)) and not NOT_JUDGMENT.search(label) and not QUIZ.search(label)


def person(profile):
    answers = find_key(profile, ['answers'])
    return dict(lives_in=home(profile),
                education=[entry_text(e) for _, e in degrees(profile)],
                answers={k: scalar(v) for k, v in (answers or {}).items() if scalar(v) is not None and not isinstance(scalar(v), (dict, list))},
                work=[dict(title=w.get('title'), employer=w.get('employer') or w.get('company'), start=w.get('start'), end=w.get('end'),
                           description=str(w.get('description') or '')[:1500])
                      for w in profile.get('work_history') or [] if isinstance(w, dict)])


def drafter_proposal(workflow, rec, q, profile, line, listed=None):
    posting = rec.get('posting') or {}
    payload = dict(operation='suggest', question=q.get('question'), kind=q.get('kind'), options=q.get('options') or [],
                   context_line=line, job=dict(job(rec), description=description(rec)[:6000],
                                               requirements=posting.get('requirements'), duration=posting.get('duration'),
                                               term=posting.get('term'), summary=rec.get('summary_ai')),
                   person=person(profile))
    if listed:
        payload['listed_requirements'] = dict(heading=listed[0], items=listed[1])
    try:
        out = workflow.agents.task('drafter', payload)
    except Refused:
        return None
    value, reason = out.get('value') if isinstance(out, dict) else None, out.get('reason') if isinstance(out, dict) else None
    if not isinstance(value, str) or not value.strip() or not isinstance(reason, str) or not reason.strip():
        return None
    value = value.strip()
    options = q.get('options') or []
    if options:
        value = next((o for o in options if o.casefold() == value.casefold()), None)
        if value is None:
            return None
    return value, plain(reason)[:300]


# ── one question ────────────────────────────────────────────────────────────────────────────────────────────────

def enrich(workflow, rec, q, *, profile=None, drafter=True):
    """Add `job`, and for a known or judgment question its proposal, to one open application question. Returns q."""
    import questions
    from workflow import confirmed_material
    target = q.get('applies_to') or {}
    if q.get('topic') != 'application' or not target.get('form_question') or target.get('human_step') or q.get('kind') == 'confirm':
        return q
    profile = confirmed_material(workflow.profile()) if profile is None else profile
    label = flat(q.get('question') or target['form_question'])
    options = q.get('options') or []
    q['job'] = job(rec)
    proposal, by, line = degree_proposal(label, options, profile), 'profile', None
    if not proposal:
        proposal = dates_proposal(label, options, profile, rec)  # its reason already names his availability
    if not proposal and is_judgment(label):
        # The line is about what the question asks: the posting's own list for "the experience listed in the
        # description", where the job is for a place question, and nothing for other judgment questions.
        listed = listed_requirements(rec, label)
        line = listed_line(rec, listed) if listed else context_line(rec, profile, label) if PLACE.search(label) else None
        # Whether he has a way to get to work is his own fact; without it on record nothing is proposed.
        guess = drafter and not (TRANSPORT.search(label) and not transport_fact(profile))
        proposal, by = (drafter_proposal(workflow, rec, q, profile, line, listed) if guess else None), 'drafter'
    if proposal or line:
        value, reason = proposal or (None, None)
        q['suggestion'] = dict(version=VERSION, context=line, value=value, reason=reason, by=by if proposal else None, at=now())
        if value is not None:
            q['proposed_answer'] = value
        else:
            q.pop('proposed_answer', None)
    else:
        q.pop('suggestion', None)
        q.pop('proposed_answer', None)
    questions.write_q(workflow.question_paths(), q)
    return q


def enrich_open(root, *, drafter=True):
    """Every open application question again, for example once the drafter is configured."""
    import questions
    from workflow import Workflow, confirmed_material
    from integrations import Agents
    from proposals import PlanningBrowser
    root = Path(root)
    settings = read_json(root / 'settings.json', {}) or {}
    workflow = Workflow(root, browser=PlanningBrowser({'fields': []}), agents=Agents(settings, root))
    profile = confirmed_material(workflow.profile())
    rows = []
    for q in questions.list_q(workflow.question_paths(), 'open'):
        pid = q.get('posting_id') or (q.get('applies_to') or {}).get('posting_id')
        rec = read_json(root / 'data/postings' / (str(pid) + '.json'), None) if pid else None
        if not isinstance(rec, dict):
            continue
        q = enrich(workflow, rec, q, profile=profile, drafter=drafter)
        if q.get('suggestion'):
            rows.append(dict(id=q['id'], question=q.get('question'), **{k: q['suggestion'].get(k) for k in ('context', 'value', 'reason', 'by')}))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--no-drafter', action='store_true', help='only the deterministic context and profile proposals')
    args = parser.parse_args(argv)
    print(json.dumps(enrich_open(args.home, drafter=not args.no_drafter), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
