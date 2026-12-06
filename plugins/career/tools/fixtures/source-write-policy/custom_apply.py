# Frozen source fixture: AST input only; original module initialization must never run.
from __future__ import annotations

import hashlib

import json

import re

import time

from pathlib import Path

import apply as A

import apply_workday as AW

import form_page as FP

EXTRA_KEYS = [('\\bhow (many|long)\\b.{0,40}\\bweeks?\\b|\\b(length|duration)\\b.{0,30}\\b(internship|co-?op)|\\b(internship|co-?op)\\b.{0,40}\\b(length|duration)\\b|\\b\\d+\\s*(to|-)\\s*\\d+\\s*weeks?\\b', 'answers.internship_duration'), ('\\b(start|begin)\\b.{0,30}\\b(term|semester|season)\\b|\\b(term|semester|season)\\b.{0,40}\\b(start|begin|available)\\b|\\bwhich (term|semester|season)\\b', 'answers.start_availability'), ('\\bwhen (do|will) you (expect to )?graduat|\\bexpected graduation\\b|\\bgraduation (date|year)\\b|\\b(expected to |will )?receive your (phd|ph\\.d\\.?|degree|doctorate)\\b', 'answers.expected_graduation'), ('\\b(link|url)s? to (your )?(code )?repositor(y|ies)\\b|\\brepositor(y|ies) (link|url)s?\\b', 'contact.github'), ('\\b(degree|program) (are you|you are) (currently )?(pursuing|enrolled)|\\bcurrent(ly)? (pursuing|enrolled in)\\b.{0,30}\\bdegree', 'answers.degree_level')]

WIDGET_KIND = {'combobox': 'dropdown', 'select': 'dropdown', 'typeahead': 'text'}

HEARD_RX = re.compile('(how|where) did you (first )?(hear|find|learn|see)|^source$|referral source|source of (hire|application)', re.I)

ACK_RX = re.compile('\\bI (have )?(read|understand|acknowledge|agree)\\b', re.I)

TOOL_YEARS_RX = re.compile('(how many|number of)\\s+years\\b.*\\b(with|in|using)\\s+(?P<tool>.+?)\\s*\\??$|years? of (work |relevant |professional )?experience\\s+(with|in|using)\\s+(?P<tool2>.+?)\\s*\\??$', re.I)

def tool_years(profile: dict, label: str) -> dict | None:
    """"How many years of work experience do you have with Python (Programming Language)?" from profile.tool_years
    (user, 2026-11-17: python 5, c++ 5, pytorch 2). A tool the profile does not list is a question for him, the
    overall answers.years_experience given as a hint. None when the label is not a years-with-a-tool question."""
    m = TOOL_YEARS_RX.search(str(label or '').strip())
    if not m:
        return None
    tool = (m.group('tool') or m.group('tool2') or '').casefold()
    tool = re.sub('^(work |professional |relevant )?experience\\s+(with|in|using)\\s+', '', tool)
    if not tool or re.match('^(experience|work|the (industry|field)|this (role|field)|total)\\b', tool):
        return None
    table = profile.get('tool_years') or {}
    for name, years in table.items():
        n = str(name).casefold()
        if re.search('(?<![a-z0-9+#])' + re.escape(n) + '(?![a-z0-9+#])', tool):
            return {'value': str(years), 'alternatives': [], 'confirm': False, 'profile_key': f'tool_years.{name}', 'profile_value': years, 'source': f'profile: tool_years.{name}'}
    v, meta = A.pget(profile, 'answers.years_experience')
    return {'needs': f'{tool!r} is not in profile tool_years' + (f' (overall experience: {v} years)' if v is not None else '')}

SALARY_Q = re.compile('salary|compensation|desired (pay|rate|wage)|expected (pay|rate|wage|hourly)|pay (expectation|requirement|range)|hourly (rate|wage)|rate expectation', re.I)

HOURS_A_YEAR = 2080

TARGET_HOURLY = (45.0, 55.0)

_NUM = '\\$?\\s*(\\d{1,3}(?:,\\d{3})+|\\d+(?:\\.\\d+)?)\\s*(k)?'

def _amount(num: str, k: str | None) -> float:
    return float(num.replace(',', '')) * (1000 if k else 1)

def _unit(text: str, lo: float, hi: float) -> str:
    """'hour' or 'year' from the words around a range, else from its size (under 300 is an hourly figure)."""
    t = text.casefold()
    if re.search('/\\s*h(ou)?r|per hour|an hour|hourly|/\\s*hour|\\bhr\\b', t):
        return 'hour'
    if re.search('/\\s*y(ea)?r|per year|a year|annual|yearly|\\byr\\b|salary', t) and hi >= 1000:
        return 'year'
    return 'hour' if hi < 300 else 'year'

def parse_band(text: str) -> tuple[float, float, str] | None:
    """'$40 - $50/hr', '$80k-$100k', '$100,000+ per year', 'Under $40/hr', '45 to 55' → (low, high, unit) in that unit."""
    s = str(text or '')
    m = re.search(_NUM + '\\s*(?:/\\s*\\w+\\s*)?(?:-|–|—|to)\\s*' + _NUM, s, re.I)
    if m:
        lo, hi = (_amount(m.group(1), m.group(2)), _amount(m.group(3), m.group(4)))
        if m.group(4) and (not m.group(2)) and (lo < 1000):
            lo *= 1000
        return (lo, hi, _unit(s, lo, hi))
    m = re.search(_NUM, s)
    if not m or not re.search('\\d', s):
        return None
    v = _amount(m.group(1), m.group(2))
    if re.search('under|less than|below|up to|<', s, re.I):
        return (0.0, v, _unit(s, 0, v))
    if re.search('\\+|or more|and above|above|over|more than|>', s, re.I):
        return (v, float('inf'), _unit(s, v, v))
    return (v, v, _unit(s, v, v))

def _hourly(b: tuple[float, float, str]) -> tuple[float, float]:
    lo, hi, unit = b
    return (lo / HOURS_A_YEAR, hi / HOURS_A_YEAR) if unit == 'year' else (lo, hi)

def posted_range(text: str) -> tuple[float, float, str] | None:
    """The pay range a posting states ("$32 - $44 an hour", "$94,000 - $114,000 a year"), or None."""
    for m in re.finditer('\\$' + _NUM + '\\s*(?:/\\s*\\w+\\s*)?(?:-|–|—|to)\\s*' + _NUM + '[^\\n]{0,25}', str(text or ''), re.I):
        b = parse_band(m.group(0))
        if b and b[1] >= b[0] > 0 and (b[2] == 'year' and b[0] >= 10000 or (b[2] == 'hour' and 10 <= b[0] <= 300)):
            return b
    return None

def salary_answer(profile: dict, label: str, widget: str, options: list[str], posting_text: str) -> dict | None:
    """profile.salary_policy: within the posted range when the posting states one; a dropdown takes the band that
    covers the most of the target (the posted range, else about $45 to $55 an hour); free text gets his sentence,
    with a number as the fallback form for a box that takes only a number. None when the label is not about pay."""
    if not SALARY_Q.search(label or ''):
        return None
    policy = profile.get('salary_policy') or {}
    posted = posted_range(posting_text)
    target = _hourly(posted) if posted else TARGET_HOURLY
    why = f'the posted range (${posted[0]:,.0f} to ${posted[1]:,.0f} an {posted[2]})' if posted else 'about $45 to $55 an hour (about $94k to $114k a year)'
    opts = [o for o in options or [] if A.norm(o) not in A.PLACEHOLDER]
    if widget in ('select', 'radio', 'combobox') and opts:
        best, score = (None, 0.0)
        mid = sum(target) / 2
        for o in opts:
            b = parse_band(o)
            if not b:
                continue
            lo, hi = _hourly(b)
            over = max(0.0, min(hi, target[1]) - max(lo, target[0]))
            s = over + (0.001 if lo <= mid <= hi else 0.0)
            if s > score:
                best, score = (o, s)
        if best is None:
            return {'needs': f'no pay band among {opts[:6]} covers {why}'}
        return {'value': best, 'alternatives': [], 'confirm': False, 'profile_key': 'salary_policy.dropdown', 'source': f'profile: salary_policy (the band covering {why})'}
    if widget in ('select', 'radio', 'combobox'):
        return None
    text = policy.get('free_text') or 'Open to the posted range; flexible for the right role.'
    if posted:
        num = round((posted[0] + posted[1]) / 2, -3 if posted[2] == 'year' else 0)
    else:
        num = 50
    return {'value': text, 'alternatives': [f'{num:g}'], 'confirm': False, 'profile_key': 'salary_policy.free_text', 'source': 'profile: salary_policy.free_text' + (f' ({why})' if posted else '')}

TERM_Q = re.compile('\\bavailable\\b.{0,40}\\b(time ?frame|timeline|dates?|term|period|duration|internship (period|dates))\\b', re.I)

def available_for_term(profile: dict, label: str, options: list[str], posting_text: str) -> dict | None:
    """"Are you available for the pre-determined timeframe of this internship?" (Yes/No): Yes when the posting's
    term is in a year his start availability covers whole ("any term in 2027", user 2026-11-01)."""
    if not TERM_Q.search(label or '') or not options or A.choose_option(options, 'Yes', []) is None:
        return None
    avail = str(A.pget(profile, 'answers.start_availability')[0] or '')
    m = re.search('any term in (20\\d\\d)', avail, re.I)
    if not m or not re.search(f'\\b{m.group(1)}\\b', posting_text or ''):
        return None
    return {'value': 'Yes', 'alternatives': [], 'confirm': False, 'profile_key': 'answers.start_availability', 'profile_value': avail, 'source': f"profile: answers.start_availability (any term in {m.group(1)}; the posting's term is in {m.group(1)})"}

MONTHS = {m: i + 1 for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'))}

SEASON_OF = {12: 'winter', 1: 'winter', 2: 'winter', 3: 'spring', 4: 'spring', 5: 'spring', 6: 'summer', 7: 'summer', 8: 'summer', 9: 'fall', 10: 'fall', 11: 'fall'}

def season_option(options: list[str], value) -> str | None:
    """'December 2027' against season options ('Spring/Summer 2027', 'Fall/Winter 2027', …): the one option naming
    the month's season (Dec-Feb winter, Mar-May spring, Jun-Aug summer, Sep-Nov fall; 'autumn' is fall) and its year.
    Reliable Robotics, 2026-11-17: expected graduation date. None unless exactly one option fits."""
    m = re.search('\\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\\.?\\s+(20\\d\\d)\\b', str(value or ''), re.I)
    if not m:
        return None
    season, year = (SEASON_OF[MONTHS[m.group(1).lower()]], m.group(2))
    hits = [o for o in options if year in o and re.search(f'\\b{season}\\b', o.lower().replace('autumn', 'fall'))]
    return hits[0] if len(hits) == 1 else None

def _fits(options: list[str], value, alternatives, group: bool=False) -> bool:
    """The value or an alternative (a 'a|b' value counts as both) matches one of the options; for a checkbox group
    every option the value names ('A; B') must exist."""
    if group:
        want = [w.strip() for w in re.split('[;|\\n]', str(value)) if w.strip()]
        return bool(want) and all((A.choose_option(options, w, []) is not None for w in want))
    parts = [x.strip() for x in str(value).split('|')] + [str(a) for a in alternatives or []]
    return A.choose_option(options, parts[0], parts[1:]) is not None

def resolve(label: str, widget: str, options: list[str], ctx: dict) -> dict:
    """answers file → tool_years → EXTRA_KEYS → apply_workday.resolve (profile label map → screening rules → flagged)."""
    ans = A.find_answer(ctx.get('answers'), label)
    if ans is not None:
        return {'value': ans, 'alternatives': [], 'source': 'answers file', 'confirm': False}
    ty = tool_years(ctx['profile'], label) if widget in ('text', 'typeahead', 'number', 'select', 'combobox') else None
    if ty is not None:
        return ty
    sal = salary_answer(ctx['profile'], label, widget, options, ctx.get('posting_text') or '')
    if sal is not None:
        return sal
    term = available_for_term(ctx['profile'], label, options, ctx.get('posting_text') or '')
    if term is not None:
        return term
    for rx, key in EXTRA_KEYS:
        if re.search(rx, label or '', re.I):
            v, meta = A.pget(ctx['profile'], key)
            if v is None:
                return {'needs': f'profile {key} is empty' + (f' ({meta['note']})' if meta.get('note') else '')}
            return {'value': v, 'alternatives': list(meta.get('alternatives') or []), 'source': f'profile: {key}', 'profile_key': key, 'profile_value': v, 'confirm': bool(meta.get('confirm')), 'note': meta.get('note')}
    return AW.resolve(label, WIDGET_KIND.get(widget, widget), options, ctx)

COMPLETED_LEVEL_RX = "\\b(have you|did you) (completed|earned|obtained|attained|finished)\\b.{0,30}\\b(level of education|degree)\\b|^(do you have|do you hold|have you (completed|earned|obtained)) (a|an) (high school|associate|bachelor|master|doctor|doctoral|phd|ph\\.d)[a-z'’. ]{0,30}(degree|diploma)?\\??$"

LEVELS = [(1, 'high school|secondary|ged\\b'), (2, 'associate'), (3, 'bachelor|b\\.? ?tech|b\\.?s\\.?\\b|b\\.?a\\.?\\b|b\\.?e\\.?\\b|undergrad'), (4, 'master|m\\.?s\\.?\\b|m\\.?sc|mba|m\\.?eng'), (5, 'doctor|ph\\.? ?d|doctoral')]

def level_of(text: str) -> int | None:
    """1 high school … 5 doctorate, from a degree name or a question's level ("Bachelor's Degree")."""
    t = str(text or '').lower()
    return next((n for n, rx in reversed(LEVELS) if re.search(rx, t)), None)

def completed_level(profile: dict, label: str) -> dict:
    """'Have you completed the following level of education: Bachelor's Degree?' from profile.education: Yes when a
    finished degree is at that level or above (BTech 2022, MS 2024), No for the PhD (in progress until December 2027)."""
    asked = level_of(label.split(':', 1)[1] if ':' in label else label)
    if asked is None:
        return {'needs': 'a degree-level question whose level the harness cannot read'}
    done = [e for e in profile.get('education') or [] if not e.get('in_progress')]
    names = [str((e.get('degree') or {}).get('value') if isinstance(e.get('degree'), dict) else e.get('degree')) for e in done]
    best = max([level_of(n) or 0 for n in names] or [0])
    yes = best >= asked
    held = next((n for n in names if level_of(n) == asked), None) or next((n for n in names if (level_of(n) or 0) >= asked), None)
    return {'value': 'Yes' if yes else 'No', 'alternatives': [], 'confirm': False, 'profile_key': 'education', 'source': 'profile: education (' + (f'completed {held}' if yes else 'no finished degree at that level; the PhD is in progress until December 2027') + ')'}

ENROLLED_RX = re.compile('\\b(currently enrolled|are you enrolled|enrolled in|currently pursuing|are you pursuing)\\b', re.I)

_DOCTORAL = re.compile('\\b(ph\\.?\\s?d|doctor(al|ate)?|graduate (program|degree|student))\\b', re.I)

_OTHER_LEVEL = re.compile("\\b(bachelor'?s?|undergrad(uate)?|master'?s?|associate'?s?|b\\.?s\\.?|m\\.?s\\.?)\\b", re.I)

_FIELD_IN = re.compile('\\b(?:degree|program|major)?\\s*in ([a-z][a-z /&,-]{3,80}?)(?:\\?|$| or a related| or related|,)', re.I)

def enrolled_answer(profile: dict, label: str) -> dict | None:
    """'Are you currently enrolled in a Bachelor's or Master's in Biomedical Engineering?' from profile.education: the
    'currently enrolled' screening rule said Yes to it (Lila Sciences, 2026-11-23), true only for the PhD in Robotics
    and Autonomous Systems. None when the label names no level and no field (the screening rule then answers)."""
    if not ENROLLED_RX.search(label or ''):
        return None
    cur = next((e for e in profile.get('education') or [] if e.get('in_progress')), None)
    if not cur:
        return None
    field = str(cur.get('field') or '')
    asks_other = bool(_OTHER_LEVEL.search(label)) and (not _DOCTORAL.search(label))
    fm = _FIELD_IN.search(label)
    named = (fm.group(1) if fm else '').strip()
    field_words = {w for w in re.findall('[a-z]+', field.lower()) if len(w) > 3}
    field_miss = bool(named) and (not _DOCTORAL.search(named)) and (not _OTHER_LEVEL.fullmatch(named)) and re.search('engineering|science|studies|biology|chemistry|physics|design', named, re.I) and (not field_words & set(re.findall('[a-z]+', named.lower())))
    if not asks_other and (not field_miss):
        return None
    why = "asks for a bachelor's or master's program" if asks_other else f'asks for {named}'
    return {'value': 'No', 'alternatives': [], 'confirm': False, 'profile_key': 'education', 'source': f'profile: education (enrolled in a PhD in {field}; the question {why})'}

ID_BOX = re.compile('\\b(provide|enter|give|list|state)\\b.{0,80}\\b(id|identification|number|gid|employee (id|number)|name|e-?mail)\\b', re.I)

CONDITIONAL = re.compile('^\\s*if\\b|\\bif (you|yes|so|applicable)\\b', re.I)

def id_box_guard(label: str, widget: str, res: dict) -> dict:
    if widget not in ('text', 'textarea') or 'needs' in res or (not ID_BOX.search(label or '')):
        return res
    if not str(res.get('source') or '').startswith('screening_rules') or A.norm(str(res.get('value'))) not in ('yes', 'no'):
        return res
    if A.norm(str(res['value'])) == 'no' and CONDITIONAL.search(label):
        return dict(res, value='N/A', note=f"{res.get('note') or ''} (the condition does not apply: N/A, not the rule's 'No')".strip())
    return {'needs': 'a yes/no rule cannot fill a box that asks for an ID, a number or a name'}

def resolve_reuse(label: str, widget: str, options: list[str], ctx: dict) -> dict:
    """resolve(), then a short answer the user gave to the same question on another application (answers_index.reuse;
    volume applying, 2026-11-14). The reused answer is marked `reused` so the daily list shows it as a new answer for
    this application. Sensitive questions (work authorization, EEO) only ever come from profile.yml."""
    if A.match_field({'label': label, 'kind': widget, 'options': []}) == '@never':
        return {'needs': 'never auto-filled: this question is his to answer'}
    enr = enrolled_answer(ctx['profile'], label)
    if enr is not None:
        return enr
    if re.search(COMPLETED_LEVEL_RX, A.norm_label(label)):
        lvl = completed_level(ctx['profile'], label)
        if 'needs' not in lvl:
            return lvl
    if HEARD_RX.search(A.norm_label(label)) and options and ctx.get('found_on'):
        i = A.choose_option(options, ctx['found_on'], [])
        if i is not None:
            return {'value': options[i], 'alternatives': [], 'confirm': False, 'source': f'where the harness found this posting ({ctx['found_on']})'}
    res = id_box_guard(label, widget, resolve(label, widget, options, ctx))
    if AW.SENSITIVE_RX.search(label or ''):
        if len(options) == 1 and ACK_RX.search(options[0]) and ('needs' in res or not _fits(options, res['value'], res.get('alternatives'))):
            return {'value': options[0], 'alternatives': [], 'confirm': True, 'source': 'the only option, an acknowledgement', 'note': 'a notice with one acknowledgement option; the user confirms it on the review card'}
        return res
    if 'needs' not in res and options and (widget in ('select', 'radio', 'combobox', 'checkbox_group')) and (not _fits(options, res['value'], res.get('alternatives'), group=widget == 'checkbox_group')):
        s = season_option(options, res['value']) if widget != 'checkbox_group' else None
        if s:
            return {'value': s, 'alternatives': [], 'source': f'{res.get('source')} ({res['value']!r} read as a season)', 'confirm': False, 'profile_key': res.get('profile_key'), 'profile_value': res.get('profile_value'), 'note': f'{res['value']!r} falls in {s!r}'}
        r = AW.rule_for(label, ctx.get('rules') or [], ctx.get('company'))
        if r and _fits(options, r['answer'], []):
            return {'value': r['answer'], 'alternatives': [], 'source': f'screening_rules.yaml: {' + '.join(r['match'])}', 'confirm': r['confirm'], 'note': f"{r.get('note') or ''} (the profile's {res['value']!r} fits no option)".strip(), 'rule': r}
        res = {'needs': f'{res.get('source')} gives {res['value']!r}, which fits none of the options {options[:6]}'}
    if 'needs' in res and str(res['needs']).startswith('profile ') and (' is empty' in str(res['needs'])):
        r = AW.rule_for(label, ctx.get('rules') or [], ctx.get('company'))
        if r and (not options or _fits(options, r['answer'], [])):
            return {'value': r['answer'], 'alternatives': [], 'source': f'screening_rules.yaml: {' + '.join(r['match'])}', 'confirm': r['confirm'], 'note': r.get('note'), 'rule': r}
    real = [o for o in options if A.norm(o) not in A.PLACEHOLDER]
    if 'needs' in res and widget in ('select', 'radio', 'combobox') and (len(real) == 1) and ACK_RX.search(real[0]):
        return {'value': real[0], 'alternatives': [], 'confirm': True, 'source': 'the only option, an acknowledgement', 'note': 'a notice with one acknowledgement option; the user confirms it on the review card'}
    if 'needs' not in res:
        return res
    import answers_index as AI
    if 'reuse' not in ctx:
        try:
            ctx['reuse'] = AI.short_answers()
        except (OSError, ValueError) as e:
            ctx['reuse'] = []
            print(f'answers index unreadable ({e}); no reuse this run')
    hit = AI.reuse(ctx['reuse'], label, ctx.get('company'), options if widget in ('select', 'radio', 'combobox') else None)
    if not hit:
        return res
    return {'value': hit['answer'], 'alternatives': [], 'confirm': False, 'source': f'answers index: {hit['how']} for {hit['company']} ({str(hit['at'])[:10]})', 'reused': {'question': hit['question'], 'company': hit['company'], 'at': hit['at'], 'folder': hit['folder']}}

def spec_value(ctx: dict, label: str, key: str | None=None, value=None, alternatives=None, source=None) -> dict:
    """A known field's value: the answers file wins, then the profile key (or the given value)."""
    ans = A.find_answer(ctx.get('answers'), label)
    if ans is not None:
        return {'value': ans, 'alternatives': [], 'source': 'answers file', 'confirm': False}
    if key:
        v, meta = A.pget(ctx['profile'], key)
        if value is None:
            value = v
        return {'value': value, 'alternatives': list(alternatives or []) + list(meta.get('alternatives') or []), 'source': source or f'profile: {key}', 'profile_key': key, 'profile_value': v, 'confirm': bool(meta.get('confirm')), 'note': meta.get('note')}
    return {'value': value, 'alternatives': list(alternatives or []), 'source': source, 'confirm': False}

raise RuntimeError("Original source fixture must never execute")
