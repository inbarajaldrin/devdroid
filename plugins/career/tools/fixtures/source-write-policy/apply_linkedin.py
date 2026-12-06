# Frozen source AST fixture only; never execute original module initialization.
raise RuntimeError("Source fixture must never execute")
from __future__ import annotations
import argparse
import json
import random
import re
import sys
import time
from pathlib import Path
import apply as A
import ask as Q
import custom_apply as C
import form_page as FP
import linkedin_page as LP
import session as S
SPECS = [('^e-?mail( address)?$', 'contact.email'), ('^(phone )?country code$', '@phone_code'), ('^(primary |mobile |cell )?(mobile |cell )?phone( number)?$', 'contact.phone_national'), ('^(secondary|alternate|alternative|other|second) phone( number)?$', '@blank'), ('^(phone )?type$', '@phone_type'), ('^(street )?address( line)?( 1)?$|^street( address)?( line 1)?$|^address 1$', 'location.address_line1'), ('^address( line)? 2$|^apt|^suite', '@blank'), ('^(state|province)( or province| or region|/province)?$', 'location.state'), ('^(zip|postal)( code)?(/postal code| or postal code)?$|^zip/postal( code)?$|^post ?code$', 'location.postal_code'), ('^city,? (and |or )?state$|^city,? state,? (or )?zip( code)?$', '@citystate'), ('^(location|location \\(city\\)|city|current (city|location)|city of residence|home city|enter (a |your )?(city|location)( or (city|location))?)$', '@city'), ('^middle (name|initial)s?$', '@blank:no middle name in the profile (the name ruling: first Aldrin, last Inbaraj A)'), (C.COMPLETED_LEVEL_RX, '@completed_level'), ('^first name$', 'name.first_name'), ('^last name$', 'name.last_name'), ("^(today'?s|current) date$|^date( signed)?$", '@today'), ('^(first and last|full|your full) name$', 'name.full_name'), ('how many (days|weeks)\\b.{0,40}\\b(start|available|availability|begin|join)', '@days_to_start'), ('\\b(earliest|first|possible) (start )?date\\b.{0,40}\\b(start|available|availability|begin|join)|^(available|availability|earliest) start date$', '@start_date')]
ADDRESS_STEP = re.compile('^(state|province|zip|postal|street)', re.I)
LOCATION_BOX = re.compile('\\blocation\\b', re.I)

def spec_for(label: str) -> str | None:
    lab = A.norm_label(label)
    return next((k for rx, k in SPECS if re.search(rx, lab)), None)
JOB_START = re.compile('^(company( name)?|employer( name)?|name of (your )?(company|employer)|organization( name)?)$')
SCHOOL_START = re.compile('^(school( name)?|school or institution|institution( name)?|university|college|name of (school|university))$')
BLOCK_LABELS = {'job': re.compile("^(company( name| phone)?|employer( name| phone)?|organization( name)?|(street )?address( line 1)?|address line 2|city|state( or province)?|province|zip( ?/ ?postal code)?|postal code|zip code|country|location|position( title)?|job title|title|description.*|duties.*|(start|end|from|to) date|start|end|supervisor'?s?( name| title| phone)?|reason for leaving|may we contact.*|currently work.*)$"), 'school': re.compile('^(school( name)?|school or institution|institution( name)?|university|college|degree|major( ?/ ?discipline)?|discipline|field of study|minor|location|city|state( or province)?|country|gpa|grade point average|did you graduate\\??|graduat.*date|(start|end|from|to) date|start|end)$')}

def block_of(ctx: dict, f: dict) -> str | None:
    """'job' or 'school' when the field sits in a past-employment or education block of this step (after a Company
    Name / School anchor and within that block's labels), else None. MERL on Indeed, 2026-11-17: the job block's
    Address/City/State got his home address and the education Location his home city."""
    blk = None
    fields = list(ctx.get('step_fields') or [])
    if all((isinstance(g.get('pos'), int) for g in fields)):
        fields.sort(key=lambda g: g['pos'])
    for g in fields:
        lab = A.norm_label(g.get('label') or '')
        if JOB_START.match(lab):
            blk = 'job'
        elif SCHOOL_START.match(lab):
            blk = 'school'
        elif blk and (not BLOCK_LABELS[blk].match(lab)):
            blk = None
        if g.get('fid') == f.get('fid'):
            return blk
    return None

def entry_place(entry: dict, lab: str) -> dict | None:
    """City / state / country / one-line location of a profile education or work entry."""
    loc = (entry or {}).get('location') or {}
    if not loc:
        return None
    if re.match('^city$', lab):
        v, alts = (loc.get('city'), [])
    elif re.match('^(state( or province)?|province)$', lab):
        v, alts = (loc.get('state'), [x for x in [loc.get('state_code')] if x])
    elif lab == 'country':
        v, alts = (loc.get('country'), ['USA', 'United States of America', 'US'] if loc.get('country') == 'United States' else [])
    elif lab == 'location':
        v = ', '.join((x for x in (loc.get('city'), loc.get('state'), loc.get('country')) if x))
        alts = [', '.join((x for x in (loc.get('city'), loc.get('state_code') or loc.get('state')) if x))]
    else:
        return None
    return {'value': v, 'alternatives': alts, 'confirm': False, 'source': "profile: the entry's location"} if v else None
END_DATE = re.compile('^(end|to) date$|^end$|^date (ended|to)$')

def present_end(entry: dict | None, f: dict, lab: str, current: bool) -> dict | None:
    """An End Date choice of 'Choose date' / 'Present' in a job block is 'Present' when that job is current (the DIME
    job has no end). MERL Data Collection on Indeed, 2026-11-17: the job block's End Date was left blank while its
    answers file said Present, and the fill was held. Not for a degree (user, 2026-11-23: not Present)."""
    if not (entry and current and END_DATE.match(lab) and (f.get('widget') in ('radio', 'checkbox', 'select', 'combobox'))):
        return None
    opts = [str(o.get('text') if isinstance(o, dict) else o) for o in f.get('options') or []]
    if opts and (not any((A.norm(o) == 'present' for o in opts))):
        return None
    return {'value': 'Present', 'alternatives': [], 'confirm': False, 'source': 'profile: the entry is current (no end date / in progress)'}
START_DATE = re.compile('^(start|from) date$|^start$|^date (started|from)$')
BLOCK_NAME = {'job': 'Employment History', 'school': 'Education'}

def month_date(v) -> tuple[str, list[str]] | None:
    """'2025-01' / 'December 2027' as ('01/01/2025', ['01/2025', 'January 2025', '2025-01']): the box's MM/DD/YYYY
    form first (Indeed's date boxes show that placeholder), the month forms as alternatives."""
    import apply as _A
    d = _A.as_date(v) if not re.fullmatch('\\s*20\\d\\d-\\d{1,2}\\s*', str(v or '')) else None
    m = re.fullmatch('\\s*(20\\d\\d)-(\\d{1,2})\\s*', str(v or ''))
    if m:
        d = f'{int(m.group(2)):02d}/01/{m.group(1)}'
    if not d:
        return None
    mm, _, yy = d.split('/')
    names = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')
    return (d, [f'{mm}/{yy}', f'{names[int(mm) - 1]} {yy}', f'{yy}-{mm}'])

def date_choice(f: dict) -> str | None:
    """The 'Choose date' option of a 'Choose date' / 'Present' pair, as the page writes it."""
    for o in f.get('options') or []:
        t = str(o.get('text') if isinstance(o, dict) else o)
        if re.search('choose|select|pick|enter', t, re.I) and re.search('date', t, re.I):
            return t
    return None

def block_value(ctx: dict, f: dict, blk: str) -> dict | None:
    """A field of a past-job or education block: from the matching profile entry, never his home address.
    A `### <Label> (Employment History)` or `### <Label> (Education)` header in the answers file wins (per-block)."""
    lab = A.norm_label(f['label'])
    prof = ctx['profile']
    per_block = A.find_answer(ctx.get('answers'), f'{f['label']} ({BLOCK_NAME[blk]})')
    if per_block is not None:
        return {'value': per_block, 'alternatives': [], 'source': f'answers file ({BLOCK_NAME[blk]})', 'confirm': False}
    labels = [A.norm_label(x) for x in ctx.get('step_labels') or []]
    if labels.count(lab) <= 1:
        ans = A.find_answer(ctx.get('answers'), f['label'])
        if ans is not None:
            return {'value': ans, 'alternatives': [], 'source': 'answers file', 'confirm': False}
    if blk == 'school':
        entries = prof.get('education') or []
        names = [A.norm(str(g.get('value') or '')) for g in ctx.get('step_fields') or [] if SCHOOL_START.match(A.norm_label(g.get('label') or ''))]
        entry = next((e for e in entries if A.norm(str(e.get('school') or '')) in names), entries[0] if entries else None)
        if entry and re.match('^(did you graduate|have you graduated|graduated)\\??$', lab):
            return {'value': 'No' if entry.get('in_progress') else 'Yes', 'alternatives': [], 'confirm': False, 'profile_key': 'education', 'source': f'profile: education ({entry.get('school')}, ' + ('in progress)' if entry.get('in_progress') else 'finished)')}
        if entry and entry.get('in_progress') and END_DATE.match(lab):
            grad = A.pget(prof, 'answers.expected_graduation')[0]
            if f.get('widget') in ('radio', 'checkbox', 'select', 'combobox'):
                pick = date_choice(f)
                if pick:
                    return {'value': pick, 'alternatives': [], 'confirm': False, 'profile_key': 'answers.expected_graduation', 'source': f'profile: answers.expected_graduation ({grad}): the degree is in progress, so a date'}
                return None
            md = month_date(grad)
            if md:
                return {'value': md[0], 'alternatives': md[1], 'confirm': False, 'profile_key': 'answers.expected_graduation', 'source': f'profile: answers.expected_graduation ({grad})'}
        res = entry_place(entry, lab)
        if res:
            res['source'] = f'profile: education ({entry.get('school')}) location'
        return res
    entries = prof.get('work_history') or []
    entry = entries[0] if entries else None
    if not entry:
        return None
    if JOB_START.match(lab):
        return {'value': entry.get('employer'), 'alternatives': [], 'confirm': False, 'source': 'profile: work_history.0.employer'}
    current = str(entry.get('end') or 'present').lower() == 'present'
    present = present_end(entry, f, lab, current=current)
    if present:
        return present
    if START_DATE.match(lab) and f.get('widget') in ('text', 'typeahead') and entry.get('start'):
        md = month_date(entry['start'])
        if md:
            return {'value': md[0], 'alternatives': md[1], 'confirm': False, 'profile_key': 'work_history.0.start', 'source': f'profile: work_history.0.start ({entry['start']})'}
    if END_DATE.match(lab) and f.get('widget') in ('text', 'typeahead') and (not current):
        md = month_date(entry.get('end'))
        if md:
            return {'value': md[0], 'alternatives': md[1], 'confirm': False, 'profile_key': 'work_history.0.end', 'source': f'profile: work_history.0.end ({entry.get('end')})'}
    res = entry_place(entry, lab)
    if res:
        res['source'] = "profile: work_history.0 location (the employer's, not his home)"
        return res
    if re.match('^((street )?address( line [12])?|zip.*|postal code|company phone|employer phone|supervisor.*|reason for leaving|description.*|duties.*)$', lab):
        why = "the past job's employer details are not in profile.yml (no street address, phone or supervisor)"
        return {'needs': why} if f['required'] else {'needs': f'optional; {why}', 'blank': True}
    return None
JOB_DATE = re.compile('^(start|end|from|to) date$|^(start|end)$|^date (started|ended|from|to)$')
JOB_BLOCK = re.compile("^(company name|employer( name)?|position title|job title|supervisor'?s? name|reason for leaving)$")

def decide(ctx: dict, f: dict) -> dict:
    """What to put in one field: {value, alternatives, source, …} or {needs: why}."""
    key = spec_for(f['label'])
    prof = ctx['profile']
    if key and key.startswith('@blank'):
        ans = A.find_answer(ctx.get('answers'), f['label'])
        if ans is not None:
            return {'value': ans, 'alternatives': [], 'source': 'answers file', 'confirm': False}
        why = key.split(':', 1)[1] if ':' in key else 'the profile has no second phone or address line'
        if f['required']:
            return {'needs': f'required, but {why}'}
        return {'needs': f'optional; {why}', 'blank': True}
    lab = A.norm_label(f['label'])
    blk = None if _editor_title(ctx) else block_of(ctx, f)
    if blk:
        res = block_value(ctx, f, blk)
        if res is not None:
            return res
    if JOB_DATE.match(lab) and (not _editor_title(ctx)) and any((JOB_BLOCK.search(A.norm_label(x)) for x in ctx.get('step_labels') or [])):
        ans = A.find_answer(ctx.get('answers'), f['label'])
        if ans is not None:
            return {'value': ans, 'alternatives': [], 'source': 'answers file', 'confirm': False}
        why = "a past job's date in the employment-history block, not the internship start"
        return {'needs': why} if f['required'] else {'needs': f'optional; {why}', 'blank': True}
    if _editor_title(ctx) and re.search('\\bdegree\\b', lab) and (education_entry(ctx) is not None):
        return education_value(ctx, f, 'degree')
    if _editor_title(ctx) and re.search('field of study|major', lab) and (education_entry(ctx) is not None):
        return education_value(ctx, f, 'field')
    if A.norm_label(f['label']) in ('description', 'job description', 'role description') and _editor_title(ctx):
        return entry_description(ctx, _editor_title(ctx))
    if key == '@completed_level':
        res = C.completed_level(prof, f['label'])
        if 'needs' not in res:
            return res
        key = None
    if key == '@today':
        from datetime import date
        d = date.today()
        return {'value': f'{d.month:02d}/{d.day:02d}/{d.year}', 'alternatives': [d.isoformat()], 'source': "today's date", 'confirm': False}
    if key == '@days_to_start':
        days = days_to_start(prof)
        if days is None:
            return {'needs': 'answers.start_availability names no month and year to count the days to'}
        unit = 'weeks' if re.search('how many weeks', f['label'], re.I) else 'days'
        n = days if unit == 'days' else max(0, round(days / 7))
        return {'value': str(n), 'alternatives': [], 'confirm': False, 'profile_key': 'answers.start_availability', 'profile_value': A.pget(prof, 'answers.start_availability')[0], 'source': f'profile: answers.start_availability (first day of its month, counted in {unit} from today)'}
    if key == '@start_date':
        days = days_to_start(prof)
        if days is None:
            return {'needs': 'answers.start_availability names no month and year to start on'}
        from datetime import date, timedelta
        d = date.today() + timedelta(days=days)
        v = A.pget(prof, 'answers.start_availability')[0] or ''
        month = re.search('\\b(' + '|'.join(MONTHS) + ')\\s+20\\d\\d\\b', v, re.I).group(0)
        return {'value': f'{d.month:02d}/{d.day:02d}/{d.year}', 'alternatives': [str(days), f'{d.month}/{d.day}/{d.year}', d.isoformat(), f'{d.month:02d}/{d.year}', month], 'confirm': False, 'note': 'a date box; when LinkedIn accepts only a number, the days from today to that date', 'profile_value': v, 'profile_key': 'answers.start_availability', 'source': 'profile: answers.start_availability (first day of its month, as a date)'}
    if key == 'contact.phone_national' and ctx.get('channel') == 'linkedin':
        res = C.spec_value(ctx, f['label'], key)
        if res.get('value'):
            digits = re.sub('\\D', '', str(res['value']))
            res = dict(res, value=digits, alternatives=[x for x in [str(res['value'])] + list(res.get('alternatives') or []) if x != digits])
        return res
    if key == '@phone_type':
        if not f['required']:
            return {'needs': 'optional phone type (of the optional second phone)', 'blank': True}
        return C.spec_value(ctx, f['label'], 'contact.phone_type')
    if key == '@city' and f['widget'] == 'text' and (not LOCATION_BOX.search(A.norm_label(f['label']))) and any((ADDRESS_STEP.search(A.norm_label(x)) for x in ctx.get('step_labels') or [])):
        res = C.spec_value(ctx, f['label'], 'location.city')
        res['required'] = True
        return res
    if key == 'location.state' and f['widget'] in ('select', 'combobox', 'radio'):
        res = C.spec_value(ctx, f['label'], key)
        res['alternatives'] = [A.pget(prof, 'location.state_code')[0]] + list(res.get('alternatives') or [])
        return res
    if key == '@citystate':
        city, code, state = (A.pget(prof, f'location.{k}')[0] for k in ('city', 'state_code', 'state'))
        res = C.spec_value(ctx, f['label'], 'location.display', value=f'{city}, {code}' if city else None, alternatives=[f'{city}, {state}', f'{city}, {code}, US', f'{city}, {state}, United States'], source='profile: location.city + state_code')
        res.update(query=city if f['widget'] == 'typeahead' else None, strict=f['widget'] == 'typeahead')
        if not res.get('query'):
            res.pop('query')
        return res
    if key == '@phone_code':
        plus1 = (A.pget(prof, 'contact.phone')[0] or '').strip().startswith('+1')
        res = C.spec_value(ctx, f['label'], 'contact.phone', value='United States (+1)' if plus1 else None, alternatives=['United States +1', 'United States of America (+1)', '+1 United States'], source='profile: contact.phone (+1 prefix)')
        if not plus1:
            res['value'] = None
    elif key == '@city':
        city, state, code = (A.pget(prof, f'location.{k}')[0] for k in ('city', 'state', 'state_code'))
        country = A.pget(prof, 'location.country')[0]
        res = C.spec_value(ctx, f['label'], 'location.display', value=f'{city}, {state}, {country}' if city else None, alternatives=[f'{city}, {code}', f'{city}, {state}', f'{city}, {state}, USA'], source='profile: location.city + state + country')
        res.update(query=city, strict=True, required=True)
    elif key:
        res = C.spec_value(ctx, f['label'], key)
    else:
        return C.resolve_reuse(f['label'], f['widget'], [o['text'] for o in f.get('options') or []], ctx)
    if res.get('value') in (None, ''):
        return {'needs': f'profile {res.get('profile_key')} is empty' if res.get('profile_key') else 'no source for this field'}
    return res
MONTHS = {m: i for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'), 1)}

def days_to_start(profile: dict) -> int | None:
    """Days from today to the first day of the month answers.start_availability names ("January 2027 …" → 2027-01-01)."""
    from datetime import date
    v = A.pget(profile, 'answers.start_availability')[0] or ''
    m = re.search('\\b(' + '|'.join(MONTHS) + ')\\s+(20\\d\\d)\\b', v, re.I)
    if not m:
        return None
    return max(0, (date(int(m.group(2)), MONTHS[m.group(1).lower()], 1) - date.today()).days)

def _editor_title(ctx: dict) -> str:
    """The name of the entry editor open on this step: its 'Your title' (Work experience) or its 'School'
    (Education), else ''."""
    return next((str(f.get('value') or '') for f in ctx.get('step_fields') or [] if A.norm_label(f['label']) in ('your title', 'title', 'job title', 'school') and f.get('value')), '')

def _editor_years(ctx: dict) -> list[int]:
    return [int(v) for f in ctx.get('step_fields') or [] for v in [str(f.get('value') or '')] if re.fullmatch('(19|20)\\d\\d', v)]

def education_entry(ctx: dict) -> dict | None:
    """The profile education entry the open Education editor stands for: same school (a shared word), and the start
    year when the editor shows one (ASU holds the PhD from 2025 and the MS from 2022)."""
    school = next((str(f.get('value') or '') for f in ctx.get('step_fields') or [] if A.norm_label(f['label']) == 'school' and f.get('value')), '')
    if not school:
        return None
    words = {w.lower() for w in re.findall('[A-Za-z]{4,}', school)} - {'university', 'institute', 'college', 'school'}
    years = _editor_years(ctx)
    hits = [e for e in ctx['profile'].get('education') or [] if words & {w.lower() for w in re.findall('[A-Za-z]{4,}', str(e.get('school') or ''))}]
    if years and len(hits) > 1:
        hits = [e for e in hits if int(str(e.get('start') or '0')[:4] or 0) in years] or hits
    return hits[0] if len(hits) == 1 else None

def education_value(ctx: dict, f: dict, kind: str) -> dict:
    e = education_entry(ctx)
    if not e:
        return {'needs': 'an Education entry the profile cannot tell apart (school and years)'}
    v = e.get('degree') if kind == 'degree' else e.get('field')
    v, alts = (v.get('value'), list(v.get('alternatives') or [])) if isinstance(v, dict) else (v, [])
    if kind == 'field':
        bare = re.sub('\\s*\\(.*?\\)', '', str(v)).strip()
        alts += ([bare] if bare != v else []) + (['Robotics'] if 'robotics' in str(v).lower() else [])
    return {'value': v, 'alternatives': alts, 'confirm': False, 'profile_key': f'education ({e.get('school')})', 'source': f'profile: education ({str(e.get('school')).split(',')[0]}, {e.get('start')})'}

def entry_description(ctx: dict, title: str) -> dict:
    """An entry editor's Description: '### Description (<entry>)' in the answers file ('RISE Laboratory' from the
    title 'Research Assistant, RISE Laboratory', or the whole title), else the profile's work_history description of
    the employer the title names. A plain '### Description' is never used here: it cannot say which entry it means
    (Campbell's, 2026-11-17: the RISE line would have gone into the DIME entry too)."""
    entry = title.split(',', 1)[1].strip() if ',' in title else title
    exact = {A.norm(k): v for k, v in (ctx.get('answers') or {}).items()}
    for key in (f'Description ({entry})', f'Description ({title})'):
        ans = exact.get(A.norm(key))
        if ans is not None:
            return {'value': ans, 'alternatives': [], 'confirm': False, 'source': f'answers file ({key})'}
    tokens = [w for w in re.findall('[A-Z]{3,}|[A-Za-z]{4,}', entry) if w.lower() not in ('laboratory', 'research', 'assistant', 'university')]
    for job in ctx['profile'].get('work_history') or []:
        emp = str(job.get('employer') or '')
        if tokens and all((tok.lower() in emp.lower() for tok in tokens)):
            if str(job.get('description') or '').strip():
                return {'value': job['description'].strip(), 'alternatives': [], 'confirm': False, 'source': f'profile: work_history ({emp.split(',')[0]})', 'profile_key': 'work_history'}
            break
    return {'needs': f"no description for the entry {entry!r}: add '### Description ({entry})' to the answers file"}

# Inert source evidence for the UI channel default; never part of the executable closure.
def run(args, page: LP.LinkedInPage | None=None, ask_paths: Q.Paths | None=None, notify: bool=True) -> int:
    postings = C.args_postings(args)
    rec = A.read_record(args.id, postings)
    if A.competition_refusal(rec):
        print(f'{rec['id']}: {A.COMPETITION_REFUSAL}')
        return C.EXIT_REFUSED
    url = LP.job_url(rec.get('url', ''))
    if not url:
        print(f'{rec['id']} is not a LinkedIn job page ({rec.get('url')})')
        return C.EXIT_REFUSED
    why = A.apply_refusal(rec, args.dry_run, getattr(args, 'allow_status', None))
    if why:
        print(f'apply refused for {rec['id']}: {why}')
        return C.EXIT_REFUSED
    paths = ask_paths or Q.Paths(postings=postings)
    fixture = getattr(args, 'fixture', None)
    if not args.dry_run:
        for qid in apply_answered(rec, paths):
            print(f"applied the app's answer {qid} to the answers file")
        rec = A.read_record(args.id, postings)
    ctx = C.build_ctx(rec, args, channel='linkedin')
    if not ctx['resume']:
        print(f'no resume: {ctx['resume_how']}')
        return C.EXIT_REFUSED
    print(f'resume: {ctx['resume']}  ({ctx['resume_how']})')
    session = A.session_name(rec['id'])
    plan_only = bool(args.dry_run and (not fixture) and (page is None)) or bool(getattr(args, 'plan_only', False))
    live = page is None and (not fixture)
    if fixture and page is None:
        import linkedin_fixture as LF
        with LF.Session(LF.fixture_url(fixture, getattr(args, 'fixture_query', '') or '')) as fb:
            return _run(args, rec, ctx, LP.LinkedInPage(fb, pause=0), session, url, paths, plan_only, False, notify)
    if page is None:
        S.ensure_bridge()
        page = LP.LinkedInPage(A.Browser(session, 'background'))
        if not plan_only and ctx.get('channel') == 'linkedin':
            ok, note = LP.ensure_account_resume(page.b, str(ctx['resume']), ctx.get('resume_registry'))
            print(f'resume on the account: {note}')
            if not ok:
                try:
                    page.b.run('close', timeout=30)
                except A.BrowserError:
                    pass
                return C.EXIT_REFUSED
    return _run(args, rec, ctx, page, session, url, paths, plan_only, live, notify)

def fit(f: dict, res: dict) -> dict:
    """A text box with a character limit (maxlength or a drawn "n/N" counter) gets the first of the value and its
    alternatives that fits; none fits: needs the user (Akoncagua, 2026-11-14: a 71-character availability in a 20-character
    box, and LinkedIn refused Next without a message)."""
    lim = f.get('maxlen')
    if not lim or f['widget'] not in ('text', 'textarea', 'typeahead') or 'needs' in res:
        return res
    for v in [str(res['value'])] + [str(a) for a in res.get('alternatives') or []]:
        if len(v) <= lim:
            return res if v == str(res['value']) else dict(res, value=v, note=f'shortest fitting form ({lim}-character box)')
    return {'needs': f"every answer the sources give is longer than the box's {lim} characters"}

def write(p: LP.LinkedInPage, f: dict, res: dict) -> tuple[bool, str]:
    if f['widget'] == 'checkbox_group':
        import ats_form as AF
        return AF.pick_checks(p, f, str(res['value']), res.get('alternatives'))
    if f['widget'] == 'typeahead' or res.get('query'):
        if f['widget'] in ('typeahead', 'text'):
            return LP.pick_typeahead(p, f, str(res['value']), res.get('alternatives'), query=res.get('query'))
    return FP.fill_field(p, f, res['value'], res.get('alternatives'), query=res.get('query'), strict=res.get('strict', False))

def retry_format(p: LP.LinkedInPage, ctx: dict, rows: list[dict], errors: list[str], tried: dict) -> bool:
    """LinkedIn refused a value it was given for its form ("Invalid input" under "earliest date ... start", Akoncagua
    2026-11-17): write the next of that field's alternatives that was not tried yet. True when something was rewritten;
    the row then holds the value that went in."""
    changed = False
    fields = None
    for e in errors:
        if not FORMAT_ERR.search(e):
            continue
        r = next((r for r in rows if r.get('status') == 'filled' and r.get('label') and e.startswith(r['label'])), None)
        if not r:
            continue
        fields = fields if fields is not None else p.fields()
        f = next((f for f in fields if f['label'] == r['label']), None)
        if not f or f['widget'] not in ('text', 'textarea'):
            continue
        res = fit(f, decide(ctx, f))
        if 'needs' in res:
            continue
        seen = tried.setdefault(r['label'], {str(r.get('value'))})
        nxt = next((str(a) for a in [res['value']] + list(res.get('alternatives') or []) if str(a) not in seen and (not f.get('maxlen') or len(str(a)) <= f['maxlen'])), None)
        if nxt is None:
            continue
        seen.add(nxt)
        ok, note = write(p, f, dict(res, value=nxt, alternatives=[]))
        if ok:
            r.update(value=nxt, note=f'{note}; LinkedIn refused {sorted(seen - {nxt})} ({e.split(': ')[-1][:60]})')
            changed = True
    return changed

FORMAT_ERR = re.compile('invalid|digits only|not valid|format', re.I)

def plan(f: dict, res: dict) -> tuple[bool, str]:
    """What write() would do, without touching the page."""
    w, value = (f['widget'], str(res['value']).split('|')[0].strip())
    alts = [a.strip() for a in str(res['value']).split('|')[1:]] + list(res.get('alternatives') or [])
    if w in ('text', 'textarea', 'typeahead'):
        if FP.same_text(f.get('value'), value) or (res.get('strict') and FP.exact_index([f.get('value') or ''], [value] + alts) == 0):
            return (True, 'already set')
        return (True, f'would type {value!r}' + (f' and pick the suggestion named {value!r}' if w == 'typeahead' or res.get('query') else ''))
    if w in ('select', 'radio', 'combobox'):
        texts = [o['text'] for o in f.get('options') or []]
        idx = FP.exact_index(texts, [value] + alts) if res.get('strict') else A.choose_option(texts, value, alts)
        if idx is None:
            return (False, f'no option matches {value!r}; options {texts[:12]}')
        return (True, 'already set' if FP.same(f.get('value'), texts[idx]) else f'would pick {texts[idx]!r}')
    if w == 'checkbox':
        on = value.lower() in ('yes', 'true', 'check', 'checked', 'agree', 'i agree')
        return (True, 'already set' if bool(f.get('value')) == on else f'would {('check' if on else 'uncheck')}')
    return (False, f'no filler for widget {w!r}')
