"""Workday apply adapter: walk a Workday application in the `jobs` bridge through OpenCLI, stop on Review.

    uv run apply_workday.py <posting-id> [--dry-run] [--resume PDF] [--answers MD] [--allow-status S]
                                         [--stop-after STEP] [--background] [--profile YML]
    uv run apply_workday.py <posting-id> --close     # same as `apply.py close <id>` (one OpenCLI session per posting)

Every browser action is an `opencli --profile jobs browser --session <session> …` command (see workday_page.py). Opens the
posting, Apply → "Apply Manually", then per step: fill → screenshot workday-step-N.png → required check →
"Save and Continue". Stops on Review, writes form_fill.json in apply.py's row schema, sets status ready.
It never clicks Submit. The one Submit click is workday_submit(), reached only from `apply.py submit` after its gates.

Exit codes (as apply.py): 0 ready on Review · 1 refused · 2 signed out / blocked · 3 needs the user.
"""
from __future__ import annotations
raise RuntimeError('Original source fixture must never execute')
import argparse
import difflib
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlparse
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import apply as A
import session as S
import workday_page as WP
HARNESS, CAREER = (A.HARNESS, A.CAREER)
RULES_PATH = HARNESS / 'screening_rules.yaml'
POSTINGS = A.POSTINGS
DEFAULT_RESUME = CAREER / 'base' / 'cv' / 'flavors' / 'Aldrin Inbaraj - CV (2-page).pdf'
EXP_DIR = CAREER / 'base' / 'cv' / 'flavors' / 'robotics'
CV_DRIVER = CAREER / 'base' / 'cv' / 'flavors' / 'two-page.tex'
SKILLS_TEX = CAREER / 'base' / 'cv' / 'common' / 'skills-core.tex'
EXIT_OK, EXIT_REFUSED, EXIT_BLOCKED, EXIT_NEEDS_USER = (A.EXIT_OK, A.EXIT_REFUSED, A.EXIT_BLOCKED, A.EXIT_NEEDS_USER)
NEEDS_USER = A.NEEDS_USER
MAX_STEPS = 12
NEXT_OK = re.compile('^(save and continue|next|continue)$', re.I)
ALLOWED = {'adventureButton': re.compile('^apply( now)?$', re.I), 'applyManually': re.compile('^apply manually$', re.I), 'legalNoticeDeclineButton': re.compile('^decline', re.I), 'continueApplication': re.compile('^continue application$', re.I), 'pageFooterNextButton': NEXT_OK, 'bottom-navigation-next-button': NEXT_OK}
APPLY_METHOD = ('Apply Manually', "Autofill with Resume pre-fills My Information / My Experience from Workday's parse of the PDF; every parsed value would need checking and parsers often duplicate or mis-date work entries. Apply Manually starts blank, so every value on the form comes from a source named in form_fill.json; the resume is still uploaded on My Experience. 'Use My Last Application' copies old answers unchecked and is never used.")

class Blocked(RuntimeError):
    pass

def now_iso() -> str:
    return A.now_iso()

def tenant_info(url: str) -> dict:
    """…myworkdayjobs.com/en-US/<site>/job/<location>/<slug>_<jobid> → tenant, site, careers URL, job id."""
    u = urlparse(url)
    host = (u.hostname or '').lower()
    tenant = host.split('.')[0] if host else ''
    segs = [unquote(s) for s in u.path.split('/') if s]
    rest = [s for s in segs if not re.fullmatch('[a-z]{2}-[A-Z]{2}', s)]
    site = rest[0] if rest and rest[0] not in ('job', 'wday') else ''
    job_id = ''
    if 'job' in segs:
        for seg in segs[segs.index('job') + 1:]:
            m = re.search('_([A-Za-z0-9.-]+)$', seg)
            if m:
                job_id = m.group(1)
    careers = f'https://{host}/{site}' if host and site else f'https://{host}' if host else ''
    return {'host': host, 'tenant': tenant, 'site': site, 'careers_url': careers, 'job_id': job_id, 'session': f'workday-{tenant}' if tenant else 'workday'}

def login_command(info: dict) -> str:
    return f'uv run harness/tools/session.py login {info['session']} --url {info['careers_url']}'

def is_workday(url: str) -> bool:
    u = (url or '').lower()
    return 'myworkdayjobs.com' in u or 'myworkdaysite.com' in u
MONTHS = {m: i for i, m in enumerate(['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'], 1)}

def latex_text(s: str) -> str:
    s = re.sub('(?<!\\\\)%.*$', '', s, flags=re.M)
    s = re.sub('\\\\href\\{[^}]*\\}\\{([^}]*)\\}', '\\1', s)
    for _ in range(3):
        s = re.sub('\\\\(?:textit|textbf|emph|underline|textsc)\\{([^{}]*)\\}', '\\1', s)
    s = s.replace('\\&', '&').replace('\\%', '%').replace('\\_', '_').replace('~', ' ').replace('\\\\', ' ')
    s = re.sub('\\\\[a-zA-Z]+\\*?(\\[[^\\]]*\\])?', '', s)
    return re.sub('\\s+', ' ', s.replace('{', '').replace('}', '')).strip()

def parse_month_year(s: str) -> str | None:
    m = re.match('\\s*([A-Za-z]+)\\s+(\\d{4})', s or '')
    if not m or m.group(1).lower() not in MONTHS:
        return None
    return f'{m.group(2)}-{MONTHS[m.group(1).lower()]:02d}'

def parse_exp_tex(path: Path) -> dict:
    """One CV experience module → {title, company, start, end, current, description, source}. Text verbatim."""
    raw = Path(path).read_text()
    m = re.search('\\\\entry\\{([^}]*)\\}\\{([^}]*)\\}', raw)
    if not m:
        raise ValueError(f'no \\entry{{title}}{{dates}} in {path}')
    title, dates = (latex_text(m.group(1)), latex_text(m.group(2)))
    after = raw[m.end():]
    head = re.split('\\\\begin\\{(?:expbullets|bullets|subentries)\\}', after)[0]
    lines = [ln for ln in (latex_text(x) for x in re.split('\\\\\\\\|\\n', head)) if ln]
    parts, pos = ([], len(head))
    for bm in re.finditer('\\\\begin\\{(expbullets|bullets)\\}(.*?)\\\\end\\{\\1\\}', after, flags=re.S):
        gap = after[pos:bm.start()]
        gap = re.sub('\\\\(?:begin|end)\\{subentries\\}', '', gap)
        gap = re.sub('\\\\entry\\{([^}]*)\\}\\{[^}]*\\}', '\\1', gap)
        heading = latex_text(re.sub('^\\s*\\\\item\\s+', '', gap.strip()))
        items = [latex_text(b) for b in re.findall('\\\\item\\s+(.*?)(?=\\\\item|$)', bm.group(2), flags=re.S)]
        parts.append((heading, [b for b in items if b]))
        pos = bm.end()
    start_s, _, end_s = dates.partition(' - ')
    current = end_s.strip().lower() in ('present', 'current', 'now')
    project = ' '.join(lines[1:])
    desc = [project] if project else []
    for heading, items in parts:
        if heading:
            desc.append(heading + ':')
        desc += [f'- {b}' for b in items]
    return {'title': title, 'company': lines[0] if lines else '', 'start': parse_month_year(start_s), 'end': None if current else parse_month_year(end_s), 'current': current, 'dates': dates, 'description': '\n'.join(desc), 'source': A.rel_career(Path(path))}

def work_history(paths: list[Path] | None=None, profile: dict | None=None) -> list[dict]:
    default = [p for p in cv_inputs() if p.name.startswith('exp-')]
    jobs = [prefer_profile_description(parse_exp_tex(p), profile) for p in (paths if paths is not None else default)]
    return sorted(jobs, key=lambda j: j['start'] or '', reverse=True)

def prefer_profile_description(job: dict, profile: dict | None) -> dict:
    """The role description written for forms (profile.yml `work_history`, matched by the CV file name) replaces the
    CV-derived dump of sub-headings and bullets (user, 2026-11-01: "is that how a role description is meant to be
    written?"). Title, company and dates stay from the CV entry."""
    name = Path(job.get('source') or '').name
    for w in (profile or {}).get('work_history') or []:
        if not isinstance(w, dict) or Path(str(w.get('cv_source') or '')).name != name:
            continue
        if w.get('leave_empty'):
            return dict(job, description='', description_source='profile: work_history (left empty)')
        if w.get('description'):
            return dict(job, description=str(w['description']).strip(), description_source='profile: work_history')
    return job

def cv_inputs(driver: Path=CV_DRIVER) -> list[Path]:
    """The snippet files the CV driver \\input{}s (commented-out lines skipped), in order."""
    out = []
    for line in Path(driver).read_text().splitlines():
        code = re.sub('(?<!\\\\)%.*$', '', line)
        for name in re.findall('\\\\input\\{([^}]+)\\}', code):
            path = (Path(driver).parent / name).with_suffix('.tex')
            if path.exists():
                out.append(path.resolve())
    return out

def skills_from_tex(path: Path | None=None) -> list[str]:
    """Skills from the CV's skills block. Two layouts: `\\item \\textbf{Area} a, b` (skills-core) and
    `\\item[\\textbf{Area}] **tools**, methods` (skills-1p): there only the bold tools are taken, or the whole line when
    it has no bold part (lines that are all tools)."""
    if path is None:
        path = next((p for p in cv_inputs() if 'skills' in p.name), SKILLS_TEX)
    out, seen = ([], set())
    text = Path(path).read_text()
    items = re.findall('\\\\item\\s+\\\\textbf\\{[^}]*\\}\\s*(.*)', text)
    for line in re.findall('\\\\item\\[\\\\textbf\\{[^}]*\\}\\]\\s*(.*)', text):
        bold = re.findall('\\\\textbf\\{([^}]*)\\}', line)
        items.append(', '.join(bold) if bold else line)
    for item in items:
        for part in re.split(',(?![^()]*\\))', latex_text(item)):
            for s in re.split('\\s+and\\s+', part.strip()):
                s = s.strip().rstrip('.')
                if s and s.lower() not in seen:
                    seen.add(s.lower())
                    out.append(s)
    return out
LEVEL_NAMES = {'doctorate': ['Doctor of Philosophy (PhD)', 'Doctor of Philosophy', 'Doctorate', 'Ph.D.', 'PhD', 'Doctoral Degree'], 'master': ["Master's Degree", "Master's", 'Masters', 'Masters Degree'], 'bachelor': ["Bachelor's Degree", "Bachelor's", 'Bachelors', 'Bachelors Degree']}
SCIENCE_NAMES = {'master': ['Master of Science (MS)', 'Master of Science (M.S.)', 'Master of Science', 'M.S.', 'MS'], 'bachelor': ['Bachelor of Science (BS)', 'Bachelor of Science (B.S.)', 'Bachelor of Science', 'B.S.', 'BS']}
FIELD_NAMES = {'aerospace engineering': ['Aerospace Engineering', 'Aerospace', 'Aerospace, Aeronautical and Astronautical Engineering', 'Aeronautical and Astronautical Engineering', 'Aeronautical Engineering'], 'robotics and autonomous systems': ['Robotics and Autonomous Systems', 'Robotics', 'Robotics Engineering']}

def degree_level(raw: str) -> str:
    r = raw.lower()
    if 'doctor' in r or 'ph.d' in r or 'phd' in r:
        return 'doctorate'
    if 'master' in r or r.strip() in ('ms', 'm.s.', 'msc'):
        return 'master'
    if 'bachelor' in r or 'b.tech' in r or r.strip() in ('bs', 'b.s.', 'be', 'b.e.'):
        return 'bachelor'
    return r

def degree_candidates(value: str, alternatives: list | None) -> list[str]:
    """The profile's wording first, then same-level names. Science names only for a science degree: a B.Tech is
    never offered as 'Bachelor of Science'."""
    lvl = degree_level(value)
    science = 'science' in value.lower() or value.strip().upper() in ('MS', 'BS', 'M.S.', 'B.S.')
    extra = SCIENCE_NAMES.get(lvl, []) + LEVEL_NAMES.get(lvl, []) if science else LEVEL_NAMES.get(lvl, [])
    low = value.lower().replace(' ', '')
    if 'b.tech' in low or 'bachauloroftechnology' in low or 'bacheloroftechnology' in low:
        extra = ['BTECH', 'B.Tech.', 'B. Tech.', 'Bachelor of Technology'] + extra
    if 'm.tech' in low or 'masteroftechnology' in low:
        extra = ['MTECH', 'M.Tech.', 'M. Tech.', 'Master of Technology'] + extra
    out, seen = ([], set())
    for c in [value, *(alternatives or []), *extra]:
        if c and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out

def field_candidates(value: str, alternatives: list | None) -> list[str]:
    base = value.split('(')[0].strip()
    out, seen = ([], set())
    for c in [value, base, *(alternatives or []), *FIELD_NAMES.get(base.lower(), [])]:
        if c and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out

def first_word(value: str) -> str:
    stop = {'and', 'of', 'the', 'in', 'for', 'a', 'science', 'sciences', 'studies', 'general'}
    return next((w for w in value.lower().split() if len(w) > 2 and w not in stop), value.split()[0] if value.split() else value)
SENSITIVE_RX = re.compile('sponsor|authori[sz]ed to work|legally (authori[sz]ed|eligible)|eligible (to work|for employment)|right to work|work authori[sz]ation|authori[sz]ation to work|work permit|employer support|citizen|permanent resident|green card|visa|immigration|refugee|asylum|u\\.? ?s\\.? person|export control|\\bitar\\b|gender|\\brace\\b|ethnic|hispanic|latin[oax]|veteran|disabilit', re.I)
TEXT_KEYS = [(['graduation'], 'answers.expected_graduation'), (['gpa'], 'answers.gpa'), (['start', 'date'], 'answers.start_availability'), (['earliest', 'start'], 'answers.start_availability'), (['signature'], 'name.full_name'), (['certify', 'name'], 'name.full_name')]

def load_rules(path: Path | None=None) -> list[dict]:
    import yaml
    p = Path(path or RULES_PATH)
    if not p.exists():
        return []
    out = []
    for r in (yaml.safe_load(p.read_text()) or {}).get('rules', []):
        match = [r['match']] if isinstance(r.get('match'), str) else r.get('match') or []
        ans = r.get('answer')
        ans = ('Yes' if ans else 'No') if isinstance(ans, bool) else str(ans or '').strip()
        kws = [str(k).strip().lower() for k in match if str(k).strip()]
        if kws and ans:
            out.append({'match': kws, 'answer': ans, 'confirm': bool(r.get('confirm')), 'note': r.get('note') or ''})
    return out

def rule_for(question: str, rules: list[dict], company: str | None=None) -> dict | None:
    """First rule whose keywords all appear; "{company}" stands for the posting's company (or its first word)."""
    q = re.sub('\\s+', ' ', (question or '').lower())
    names = [n for n in {(company or '').lower().strip(), (company or '').lower().split(' ')[0]} if len(n) > 1]
    for r in rules:
        if all((any((n in q for n in names)) if k == '{company}' else k in q for k in r['match'])):
            return r
    return None

def text_key_for(question: str) -> str | None:
    q = (question or '').lower()
    return next((key for kws, key in TEXT_KEYS if all((k in q for k in kws))), None)

def pval(profile: dict, key: str):
    return A.pget(profile, key)

def education_entries(profile: dict) -> list[dict]:
    out = []
    for i, ed in enumerate(profile.get('education') or []):

        def g(k):
            return pval(profile, f'education.{i}.{k}')
        deg, dmeta = g('degree')
        field, fmeta = g('field')
        gpa, _ = g('gpa')
        scale, _ = g('gpa_scale')
        end, emeta = g('end')
        school, smeta = g('school')
        out.append({'i': i, 'school': school, 'degree': deg, 'degree_alternatives': dmeta.get('alternatives'), 'field': field, 'field_alternatives': fmeta.get('alternatives'), 'gpa': (gpa if not scale or scale in ('4.0', '4') else f'{gpa}/{scale}') if gpa else None, 'start': g('start')[0], 'end': end, 'search_term': ed.get('search_term') if isinstance(ed, dict) else None, 'workday_name': ed.get('workday_name') if isinstance(ed, dict) else None, 'confirm': {k: bool(m.get('confirm')) for k, m in (('degree', dmeta), ('end', emeta), ('school', smeta), ('field', fmeta))}})
    return out

def my_information_specs(profile: dict, company: str, rules: list[dict]) -> list[dict]:
    """My Information fields by automation id, each with its value and source."""

    def spec(key, label, aid, profile_key=None, value=None, alternatives=None, source=None, confirm=False, note=None, **kw):
        if profile_key:
            v, meta = pval(profile, profile_key)
            value = v if value is None else value
            alternatives = (alternatives or []) + list(meta.get('alternatives') or [])
            confirm = confirm or bool(meta.get('confirm'))
            note = note or meta.get('note')
            source = source or f'profile: {profile_key}'

        def sub(a):
            if '{company}' not in str(a):
                return a
            return str(a).replace('{company}', company) if company else None
        alts = [sub(a) for a in alternatives or [] if a]
        return {'key': key, 'label': label, 'aid': aid, 'value': sub(value) if value is not None else None, 'alternatives': [a for a in alts if a], 'source': source, 'profile_key': profile_key, 'confirm': confirm, 'note': note, **kw}
    prev = rule_for(f'have you previously worked for {company}', rules, company)
    phone, _ = pval(profile, 'contact.phone')
    ptype, _ = pval(profile, 'contact.phone_type')
    code, _ = pval(profile, 'location.state_code')
    plus1 = (phone or '').strip().startswith('+1')
    return [spec('previous_worker', 'Previously worked here?', 'formField-candidateIsPreviousWorker', value=prev['answer'] if prev else None, confirm=bool(prev and prev['confirm']), note=prev and prev['note'], source=f'screening_rules.yaml: {' + '.join(prev['match'])}' if prev else None, rule=prev), spec('how_did_you_hear', 'How Did You Hear About Us?', 'formField-source', profile_key='answers.how_heard', cascade=True), spec('first_name', 'First Name', 'formField-legalName--firstName', profile_key='name.first_name'), spec('last_name', 'Last Name', 'formField-legalName--lastName', profile_key='name.last_name'), spec('country', 'Country', 'formField-country', profile_key='location.country'), spec('address1', 'Address Line 1', 'formField-addressLine1', profile_key='location.address_line1'), spec('city', 'City', 'formField-city', profile_key='location.city'), spec('state', 'State', 'formField-countryRegion', profile_key='location.state', alternatives=[code]), spec('postal_code', 'Postal Code', 'formField-postalCode', profile_key='location.postal_code'), spec('email', 'Email Address', 'formField-emailAddress', profile_key='contact.email', only_if_empty=True), spec('phone_type', 'Phone Device Type', 'formField-phoneType', profile_key='contact.phone_type') if ptype else spec('phone_type', 'Phone Device Type', 'formField-phoneType', value='Mobile', alternatives=['Cell', 'Mobile Phone'], source='default: Mobile (profile.yml has no contact.phone_type)', confirm=True, note='set contact.phone_type in profile.yml to clear this', confirm_via='contact.phone_type'), spec('country_phone_code', 'Country Phone Code', 'formField-countryPhoneCode', value='United States of America (+1)' if plus1 else None, alternatives=['United States (+1)', 'United States of America', '+1'], source='profile: contact.phone (+1 prefix)' if plus1 else None), spec('phone_number', 'Phone Number', 'formField-phoneNumber', profile_key='contact.phone_national')]
LABEL_EXTRA = [('\\bu\\.? ?s\\.? citizen\\b|\\bcitizen of the united states|\\bpermanent resident\\b|\\bgreen card\\b', 'answers.citizenship_status'), ("\\b(employer|company)('s)? support to (obtain|maintain|secure)|\\brequire\\b.{0,40}\\b(work permit|visa)\\b", 'answers.requires_sponsorship'), ('\\bwhen (are|would) you (be )?available\\b|\\bavailable for\\b.{0,60}\\b(internship|co-?op)\\b', 'answers.start_availability')]
APPLY_KIND = {'dropdown': 'select', 'radio': 'radio', 'multiselect': 'combobox', 'checkbox': 'checkbox', 'checkbox_group': 'checkbox_group', 'text': 'text', 'textarea': 'textarea', 'date': 'text'}
PROFILE_PREFIXES = ('answers.', 'name.', 'contact.', 'location.', 'education.')

def aid_words(aid: str | None) -> str:
    """formField-disabilityStatus → 'disability status' (a CC-305 legend only says 'check one of the boxes')."""
    a = re.sub('^formField-', '', aid or '')
    if not a or re.fullmatch('[0-9a-f-]{8,}', a):
        return ''
    return re.sub('(?<=[a-z])(?=[A-Z])', ' ', a).replace('--', ' ').replace('-', ' ').lower()

def first_clause(label: str) -> str:
    m = re.match('(.+?[?.])(\\s|$)', label or '')
    return m.group(1) if m else label or ''

def yes_no(options: list[str]) -> bool:
    low = {o.strip().lower() for o in options or [] if o.strip()}
    return bool(low) and low <= {'yes', 'no', 'select one'}

def resolve(label: str, widget: str, options: list[str], ctx: dict, aid: str | None=None) -> dict:
    """answers file → profile.yml (apply.py's label map, first sentence first) → screening rules → nothing.
    Sensitive questions never reach the rules."""
    ans = A.find_answer(ctx.get('answers'), label)
    if ans is not None:
        return {'value': ans, 'alternatives': [], 'source': 'answers file', 'confirm': False}
    key = None
    for text in (first_clause(label), label, aid_words(aid)):
        if not text:
            continue
        k = A.match_rule(text, APPLY_KIND.get(widget, 'text'))
        if k == '@location' and widget in ('text', 'textarea', 'typeahead'):
            k = 'location.display'
        if k and k.startswith(PROFILE_PREFIXES):
            key = k
            break
        k = next((kk for rx, kk in LABEL_EXTRA if re.search(rx, text, re.I)), None)
        if k:
            key = k
            break
    if not key and widget in ('text', 'textarea'):
        key = text_key_for(label)
    if key:
        raw, meta = pval(ctx['profile'], key)
        v = raw
        if v is not None and key == 'answers.citizenship_status' and yes_no(options):
            v = 'No' if re.search('not a u\\.?s\\.? citizen', v, re.I) else None
        if v is not None and key == 'answers.visa_status' and yes_no(options):
            v = None
        if v is not None:
            note = meta.get('note')
            if widget == 'checkbox_group' and key == 'answers.start_availability':
                multi = next((a for a in meta.get('alternatives') or [] if ';' in str(a)), None)
                if multi:
                    v = multi
                    note = "select-all question: every term the profile lists (alternative with ';') is ticked"
                else:
                    note = "select-all question: only the box matching the profile's availability is ticked; any other term the user is free for goes in the answers file"
            return {'value': v, 'alternatives': list(meta.get('alternatives') or []), 'source': f'profile: {key}', 'profile_key': key, 'profile_value': raw, 'confirm': bool(meta.get('confirm')), 'note': note}
        return {'needs': f'profile {key} is empty' if raw is None else f'profile {key} does not answer the yes/no form'}
    if SENSITIVE_RX.search(label or ''):
        return {'needs': 'sensitive question (work authorization / citizenship / EEO) with no profile.yml answer'}
    r = rule_for(label, ctx['rules'], ctx.get('company'))
    if r:
        return {'value': r['answer'], 'alternatives': [], 'source': f'screening_rules.yaml: {' + '.join(r['match'])}', 'confirm': r['confirm'], 'note': r['note'], 'rule': r}
    return {'needs': 'no answer in the answers file, profile.yml or screening_rules.yaml'}

def make_row(step, label, widget, required, value, source, ok, note, field_key=None, profile_key=None, profile_value=None, confirm=False, rule=None, question=False, confirm_via=None, wanted=None) -> dict:
    if ok:
        status = 'filled'
    elif ok is None:
        status = f'left blank — {NEEDS_USER} ({note})' if required else f'left blank — optional ({note})'
    else:
        status = f'fill failed — {NEEDS_USER}: {note}' if required else f'left blank — optional (fill failed: {note})'
    row = {'label': label, 'type': widget, 'required': bool(required), 'field_key': field_key, 'section': step, 'step': step, 'value': value if ok else None, 'wanted': wanted if wanted is not None else value, 'source': source, 'how': widget, 'status': status, 'verified': bool(ok), 'confirm': bool(confirm), 'note': note, 'profile_key': profile_key, 'question': bool(question), 'options': []}
    if profile_key:
        row['profile_value'] = profile_value
    if rule:
        row['rule'] = {'match': rule['match'], 'answer': rule['answer'], 'confirm': rule['confirm']}
    if confirm_via:
        row['confirm_via'] = confirm_via
    return row
_PROFILE_CACHE: dict = {}

def _profile() -> dict:
    if 'p' not in _PROFILE_CACHE:
        try:
            _PROFILE_CACHE['p'] = A.load_profile(A.PROFILE_PATH)
        except Exception:
            _PROFILE_CACHE['p'] = {}
    return _PROFILE_CACHE['p']
PRESENT = {'present', 'current', 'currently', 'now', 'ongoing', 'i currently work here', 'currently work here', 'i currently attend', 'currently attending', 'in progress'}

def prefill_source(label: str, value, profile: dict | None=None) -> tuple[str, str] | None:
    """(profile key, why) when a value the site pre-filled is one profile.yml already holds, so it is sourced, not
    unsourced (lead, 2026-11-17: MERL Data Collection was held for Indeed's correct pre-fills): his phone, a job's
    title or employer from work_history, 'Present' as an end date while a job or degree is current, or one of his
    schools. None otherwise."""
    prof = profile if profile is not None else _profile()
    v, lab = (A.norm(str(value or '')), A.norm_label(label or ''))
    if not v or not prof:
        return None
    digits = re.sub('\\D', '', str(value))
    if re.search('phone|mobile|cell', lab) and len(digits) >= 10 and (not re.search('\\b(secondary|alternate|alternative|other|second|additional)\\b', lab)):
        for k in ('contact.phone_national', 'contact.phone'):
            mine = re.sub('\\D', '', str(A.pget(prof, k)[0] or ''))
            if mine and digits[-10:] == mine[-10:]:
                return (k, 'his phone number')
    jobs = [j for j in prof.get('work_history') or [] if isinstance(j, dict)]
    schools = [e for e in prof.get('education') or [] if isinstance(e, dict)]

    def same_org(name: str) -> bool:
        n = A.norm(name)
        return bool(n) and (v == n or v in [A.norm(x) for x in name.split(',')])
    if re.search('title|position|role|job', lab):
        for i, j in enumerate(jobs):
            if v == A.norm(str(j.get('title') or '')):
                return (f'work_history.{i}.title', f'the title of {j.get('employer')}')
    if re.search('company|employer|organi[sz]ation', lab):
        for i, j in enumerate(jobs):
            if same_org(str(j.get('employer') or '')):
                return (f'work_history.{i}.employer', 'his employer')
    if re.search('school|institution|university|college', lab):
        for i, e in enumerate(schools):
            if same_org(str(e.get('school') or '')):
                return (f'education.{i}.school', 'one of his schools')
    if re.search('\\b(end|to)\\b|until|graduat', lab) and v in PRESENT:
        if jobs or any((e.get('in_progress') for e in schools)):
            return ('work_history' if jobs else 'education', 'a current job or degree (no end date yet)')
    return None

def unsourced_row(step, f: dict, why: str, profile: dict | None=None) -> dict:
    """A value on the page that no harness source explains (typed by hand, or kept in the Workday draft). It counts
    as filled; submit refuses until the value is in the answers file or profile.yml. A value profile.yml already
    holds (prefill_source) is a sourced row instead."""
    hit = prefill_source(f['label'], f.get('value'), profile)
    if hit:
        key, what = hit
        return make_row(step, f['label'], f['widget'], f['required'], f['value'], f'profile: {key} (pre-filled by the site; matches {what})', True, f'the site pre-filled {str(f['value'])[:60]!r}, which matches profile.yml ({what})', field_key=f.get('aid') or f'#{f['key']}', profile_key=key, profile_value=None if key in ('work_history', 'education') else f['value'], question=f['widget'] in ('text', 'textarea'))
    r = make_row(step, f['label'], f['widget'], f['required'], f['value'], 'on the page — not from apply_workday', True, f'{why}; the page holds {f['value'][:60]!r} — put it in the answers file or profile.yml', field_key=f.get('aid') or f'#{f['key']}', confirm=True, question=f['widget'] in ('text', 'textarea'))
    r['unsourced'] = True
    return r

def fill_field(p: WP.Page, f: dict, value: str, alternatives=None, *, cascade=False, only_if_empty=False) -> tuple[bool, str]:
    w = f['widget']
    alts = [a.strip() for a in str(value).split('|')[1:]] + list(alternatives or [])
    value = str(value).split('|')[0].strip()
    if w in ('text', 'textarea'):
        return WP.set_text(p, f, value, only_if_empty)
    if w == 'dropdown':
        return WP.pick_cascade(p, f, value, alts) if cascade or len(f.get('buttons') or []) > 1 else WP.pick_dropdown(p, f, value, alts)
    if w == 'multiselect':
        return WP.pick_multiselect(p, f, value, alts)
    if w == 'radio':
        return WP.pick_radio(p, f, value, alts)
    if w == 'checkbox':
        return WP.set_checkbox(p, f, value.lower() in ('yes', 'true', 'check', 'checked', 'agree', 'i agree'))
    if w == 'checkbox_group':
        return WP.check_in_group(p, f, value, alts)
    if w == 'date':
        return WP.set_date(p, f, value)
    return (False, f'no filler for widget {w!r}')

def shown(p: WP.Page, f: dict, fallback):
    v = (p.read(f) or {}).get('value')
    return v if v else fallback

def answer(p: WP.Page, f: dict, ctx: dict, step: str) -> dict:
    res = resolve(f['label'], f['widget'], [o['text'] for o in f.get('options') or []], ctx, f.get('aid'))
    if res.get('profile_key') in ('answers.citizenship_status', 'answers.visa_status') and f['widget'] == 'dropdown':
        res = resolve(f['label'], 'dropdown', read_dropdown(p, f), ctx, f.get('aid'))
    key = f.get('aid') or f'#{f['key']}'
    if 'needs' in res:
        if (f.get('value') or '').strip():
            return unsourced_row(step, f, res['needs'])
        row = make_row(step, f['label'], f['widget'], f['required'], None, None, None, res['needs'], field_key=key, question=f['widget'] in ('text', 'textarea'))
        row['options'] = read_dropdown(p, f) if f['widget'] == 'dropdown' else [o['text'] for o in f.get('options') or []]
        return row
    if f['widget'] == 'checkbox_group' and (res['source'] == 'answers file' or ';' in str(res.get('value') or '')):
        ok, note = WP.set_boxes(p, f, res['value'])
    else:
        ok, note = fill_field(p, f, res['value'], res.get('alternatives'))
    return make_row(step, f['label'], f['widget'], f['required'], shown(p, f, res['value']) if ok else None, res['source'], ok, res.get('note') or note if ok else note, field_key=key, profile_key=res.get('profile_key'), profile_value=res.get('profile_value'), confirm=res.get('confirm'), rule=res.get('rule'), wanted=res['value'])

def read_dropdown(p: WP.Page, f: dict) -> list[str]:
    """Open a dropdown, read its options, close it (Escape) — only the dropdown's own button is clicked."""
    try:
        p.close_lists()
        p.click(f['refs']['button'])
        got = p.poll(lambda: p.options().get('options'), timeout=5) or []
        p.keys('Escape')
        return [o['text'] for o in got]
    except WP.DriverError:
        return []

def fill_my_information(p: WP.Page, ctx: dict, step: str) -> list[dict]:
    rows, fields = ([], p.fields())
    by_aid = {f['aid']: f for f in fields if f['aid'] and f['aidNth'] == 0}
    done = set()
    for s in my_information_specs(ctx['profile'], ctx.get('company') or '', ctx['rules']):
        f = by_aid.get(s['aid'])
        if not f:
            continue
        done.add(s['aid'])
        label = f['label'] or s['label']
        common = dict(field_key=s['aid'], profile_key=s.get('profile_key'), profile_value=s['value'] if s.get('profile_key') else None, confirm=s['confirm'], rule=s.get('rule'), confirm_via=s.get('confirm_via'), wanted=s['value'])
        if s['value'] in (None, ''):
            why = f'profile {s['profile_key']} is empty' if s.get('profile_key') else 'no source for this field'
            rows.append(unsourced_row(step, f, why) if (f.get('value') or '').strip() else make_row(step, label, f['widget'], f['required'], None, s.get('source'), None, why, **common))
            continue
        ok, note = fill_field(p, f, s['value'], s['alternatives'], cascade=s.get('cascade', False), only_if_empty=s.get('only_if_empty', False))
        rows.append(make_row(step, label, f['widget'], f['required'], shown(p, f, s['value']) if ok else None, s['source'], ok, s.get('note') or note if ok else note, **common))
    rows += fill_leftovers(p, ctx, step, done)
    return rows

def fill_leftovers(p: WP.Page, ctx: dict, step: str, done: set) -> list[dict]:
    """Required fields no spec covered: answer each by its question text, else flag it."""
    return [answer(p, f, ctx, step) for f in p.fields() if f['required'] and f['widget'] not in ('file', 'unknown') and ((f['aid'] or f'#{f['key']}') not in done) and (not (f.get('value') or '').strip())]

def fill_questions(p: WP.Page, ctx: dict, step: str) -> list[dict]:
    rows = []
    for f in p.fields():
        if f['widget'] in ('file', 'unknown'):
            continue
        if f['widget'] == 'date' and step == 'self_id' and re.search('date', f['label'], re.I):
            today = time.strftime('%m/%d/%Y')
            ok, note = WP.set_date(p, f, today)
            rows.append(make_row(step, f['label'], 'date', f['required'], today if ok else None, "today's date (signature)", ok, note, field_key=f['aid'] or f'#{f['key']}'))
            continue
        rows.append(answer(p, f, ctx, step))
    return rows

def short_org(name: str) -> str:
    """'Digitally Integrated Manufacturing Environment (DIME) Laboratory, Arizona State University' -> 'DIME Laboratory';
    otherwise the part before the first comma."""
    m = re.search('\\(([A-Z][A-Za-z0-9&]{1,})\\)\\s*(Laborator(?:y|ies)|Lab)\\b', name or '')
    return f'{m.group(1)} {m.group(2)}' if m else (name or '').split(',')[0].strip()

def short_degree(degree: str) -> str:
    """'Doctor of Philosophy (PhD)' -> 'PhD'; a degree without an abbreviation stays as is."""
    m = re.search('\\(([^)]+)\\)\\s*$', degree or '')
    return m.group(1) if m else degree or ''

def job_label(i: int, job: dict, name: str) -> str:
    """Review-box label a person can read: 'Job 1 (DIME Laboratory): job title' (user, 2026-11-01: 'what what is
    currently work here' about the old 'work[0] currently work here')."""
    return f'Job {i + 1} ({short_org(job.get('company') or '')}): {name}'

def edu_label(i: int, edu: dict, name: str) -> str:
    """'Education 1 (PhD, Arizona State University): degree'."""
    who = ', '.join((x for x in (short_degree(str(edu.get('degree') or '')), str(edu.get('school') or '').split(',')[0].strip()) if x))
    return f'Education {i + 1} ({who}): {name}'

def _row_from(step, name, f, value, ok, note, source, **kw) -> dict:
    return make_row(step, name, f['widget'] if f else 'section', (f or {}).get('required', False), value, source, ok, note, field_key=f'{f['aid']}#{f['aidNth']}' if f else None, **kw)

def fill_my_experience(p: WP.Page, ctx: dict, step: str) -> list[dict]:
    rows = []
    neutral = p.state().get('neutral')
    files = [f for f in p.fields() if f['widget'] == 'file']
    if files:
        ok, note = WP.replace_upload(p, files[0], str(ctx['resume']), neutral, fresh=True) if ctx['resume'] else (False, 'no resume')
        rows.append(make_row(step, 'Resume/CV', 'file', True, Path(str(ctx['resume'])).name if ok else None, f'resume ({ctx['resume_how']})', ok, note, field_key=files[0]['aid'] or 'input[type=file]'))
    else:
        rows.append(make_row(step, 'Resume/CV', 'file', True, None, f'resume ({ctx['resume_how']})', False, 'no file input on My Experience'))

    def by(aid, n):
        return next((f for f in p.fields() if f['aid'] == aid and f['aidNth'] == n), None)
    jobs = ctx['jobs']
    if jobs and (p.count(['formField-jobTitle']) or any(('work' in a['ctx'] or 'experience' in a['ctx'] for a in p.adds()))):
        have, why = WP.ensure_blocks(p, ['formField-jobTitle'], len(jobs), ['work', 'experience', 'employment'])
        if have < len(jobs):
            rows.append(make_row(step, 'work history', 'section', False, None, 'CV', False, f'only {have} of {len(jobs)} blocks: {why}'))
        for i, j in enumerate(jobs[:have]):
            src = f'CV: {j['source']}'
            for aid, name, val, vsrc in (('formField-jobTitle', 'job title', j['title'], src), ('formField-companyName', 'company', j['company'], src), ('formField-roleDescription', 'role description', j['description'], j.get('description_source') or src)):
                f = by(aid, i)
                if f:
                    ok, note = WP.set_text(p, f, val)
                    rows.append(_row_from(step, job_label(i, j, name), f, val if ok else None, ok, note, vsrc, wanted=val))
            if j['current'] and (f := by('formField-currentlyWorkHere', i)):
                ok, note = WP.set_checkbox(p, f, True)
                rows.append(_row_from(step, job_label(i, j, 'I currently work here'), f, 'Yes (ticked)' if ok else None, ok, note, src))
            end_nth = sum((1 for k in jobs[:i] if not k['current']))
            for aid, name, val, nth in (('formField-startDate', 'start date', j['start'], i), ('formField-endDate', 'end date', None if j['current'] else j['end'], end_nth)):
                f = by(aid, nth)
                if f and val:
                    ok, note = WP.set_date(p, f, val)
                    rows.append(_row_from(step, job_label(i, j, name), f, shown(p, f, val) if ok else None, ok, note, src, wanted=val))
    edus = ctx['education']
    anchors = ['formField-school', 'formField-schoolName']
    if edus and (p.count(anchors) or any(('education' in a['ctx'] for a in p.adds()))):
        have, why = WP.ensure_blocks(p, anchors, len(edus), ['education', 'school'])
        if have < len(edus):
            rows.append(make_row(step, 'education', 'section', False, None, 'profile: education', False, f'only {have} of {len(edus)} blocks: {why}'))
        for i, e in enumerate(edus[:have]):
            prof = ctx['profile']

            def erow(name, k, f, val, ok, note, shown_val):
                pk = f'education.{i}.{k}'
                differs = ok and shown_val != val
                return _row_from(step, edu_label(i, e, name), f, shown_val if ok else None, ok, f'{note} (profile says {val!r})' if differs else note, f'profile: {pk}', profile_key=pk if k != 'gpa' else None, profile_value=pval(prof, pk)[0], confirm=e['confirm'].get(k, False), wanted=val)
            school = by('formField-school', i) or by('formField-schoolName', i)
            if school and e['school']:
                if school['widget'] == 'multiselect':
                    cands = [c for c in (e.get('workday_name'), e['school'], e['school'].split(',')[0].strip()) if c]
                    ok, note = WP.pick_multiselect(p, school, cands[0], query=e.get('search_term') or e['school'].split(',')[0].strip(), strict=cands)
                else:
                    ok, note = WP.set_text(p, school, e['school'])
                rows.append(erow('school', 'school', school, e['school'], ok, note, shown(p, school, e['school'])))
            if e['degree'] and (f := by('formField-degree', i)):
                cands = degree_candidates(e['degree'], e.get('degree_alternatives'))
                ok, note = pick_strict_dropdown(p, f, cands)
                rows.append(erow('degree', 'degree', f, e['degree'], ok, note, shown(p, f, e['degree'])))
            fos = A.find_answer(ctx.get('answers'), 'Field of Study') if i == 0 else None
            if fos and (f := by('formField-fieldOfStudy', i)):
                ok, note = WP.pick_multiselect(p, f, fos, query=first_word(fos), strict=[fos])
                rows.append(_row_from(step, edu_label(i, e, 'field of study'), f, shown(p, f, fos) if ok else None, ok, note, 'answers file', wanted=fos))
            elif e['field'] and (f := by('formField-fieldOfStudy', i)):
                cands = field_candidates(e['field'], e.get('field_alternatives'))
                ok, note = WP.pick_multiselect(p, f, cands[0], query=first_word(e['field']), strict=cands)
                rows.append(erow('field of study', 'field', f, e['field'], ok, note, shown(p, f, e['field'])))
            if e['gpa'] and (f := by('formField-gradeAverage', i)):
                ok, note = WP.set_text(p, f, e['gpa'])
                rows.append(erow('GPA', 'gpa', f, e['gpa'], ok, note, e['gpa']))
            for aid, name, k in (('formField-firstYearAttended', 'first year attended', 'start'), ('formField-lastYearAttended', 'last year attended (or expected)', 'end')):
                if e[k] and (f := by(aid, i)):
                    y = str(e[k])[:4]
                    ok, note = WP.set_date(p, f, y)
                    rows.append(erow(name, k, f, y, ok, note, y))
    sk = by('formField-skills', 0)
    if sk:
        want = {x.lower() for x in ctx['skills']}
        for chip in WP.chips_of(sk):
            if not WP.skill_matches_any(chip, want):
                ok, note = WP.remove_chip(p, sk, chip)
                rows.append(make_row(step, f'skill removed: {chip}', 'multiselect', False, None if ok else chip, f'CV: {A.rel_career(SKILLS_TEX)}', ok, f'not on the sent CV; {note}', field_key='formField-skills'))
                sk = by('formField-skills', 0) or sk
    for s in ctx['skills'] if sk else []:
        ok, note = WP.skill(p, by('formField-skills', 0), s)
        rows.append(make_row(step, f'skill: {s}', 'multiselect', False, s if ok else None, f'CV: {A.rel_career(SKILLS_TEX)}', ok, note, field_key='formField-skills'))
    rows += fill_links(p, ctx, step)
    rows += fill_leftovers(p, ctx, step, {(r.get('field_key') or '').split('#')[0] for r in rows})
    return rows

@WP.guarded
def pick_strict_dropdown(p: WP.Page, f: dict, candidates: list[str]) -> tuple[bool, str]:
    """A dropdown where only an exact candidate may be picked (degree)."""
    cur = f.get('value') or ''
    if cur and cur.lower() in [c.lower() for c in candidates]:
        return (True, f'already set ({cur})')
    p.close_lists()
    p.click(f['refs']['button'])
    picked, seen = WP._pick_from_open_list(p, candidates[0], None, strict=candidates)
    if not picked:
        p.keys('Escape')
        return (False, f'no option among {candidates[:4]}…; list has {seen[:12]}')
    now = p.poll(lambda: (p.read(f) or {}).get('value') == picked or None, timeout=4)
    return (True, f'selected {picked}') if now else (False, f'field shows {(p.read(f) or {}).get('value')!r}')

def fill_links(p: WP.Page, ctx: dict, step: str) -> list[dict]:
    rows = []
    links = [(n, pval(ctx['profile'], f'contact.{n.lower()}')[0]) for n in ('LinkedIn', 'GitHub', 'Website')]
    links = [(n, u) for n, u in links if u]
    li = next((f for f in p.fields() if f['aid'] == 'formField-linkedInAccount'), None)
    if li and links and (links[0][0] == 'LinkedIn'):
        ok, note = WP.set_text(p, li, links[0][1])
        rows.append(make_row(step, 'LinkedIn', 'text', li['required'], links[0][1] if ok else None, 'profile: contact.linkedin', ok, note, field_key='formField-linkedInAccount', profile_key='contact.linkedin', profile_value=links[0][1]))
        links = links[1:]
    url_aids = ('formField-websiteAddress', 'formField-websiteUrl', 'formField-url')
    if not links or not (any((f['aid'] in url_aids for f in p.fields())) or any(('website' in a['ctx'] or 'link' in a['ctx'] for a in p.adds()))):
        return rows
    for name, url in links:
        fs = [f for f in p.fields() if f['aid'] in url_aids]
        if any((f['value'] == url for f in fs)):
            rows.append(make_row(step, name, 'text', False, url, f'profile: contact.{name.lower()}', True, 'already set', profile_key=f'contact.{name.lower()}', profile_value=url))
            continue
        empty = next((f for f in fs if not f['value']), None)
        if empty is None:
            ok, why = WP.add_block(p, ['website', 'link', 'social'])
            if not ok or not p.poll(lambda n=len(fs): len([f for f in p.fields() if f['aid'] in url_aids]) > n or None, timeout=10):
                rows.append(make_row(step, name, 'text', False, None, f'profile: contact.{name.lower()}', False, f'no URL field after Add ({why})' if ok else why))
                continue
            empty = [f for f in p.fields() if f['aid'] in url_aids][-1]
        ok, note = WP.set_text(p, empty, url)
        rows.append(make_row(step, name, 'text', empty['required'], url if ok else None, f'profile: contact.{name.lower()}', ok, note, field_key=f'{empty['aid']}#{empty['aidNth']}', profile_key=f'contact.{name.lower()}', profile_value=url))
    return rows
FILLERS = {'my_information': fill_my_information, 'my_experience': fill_my_experience, 'questions': fill_questions, 'disclosures': fill_questions, 'self_id': fill_questions, 'unknown': fill_questions}
STEP_KINDS = [('create account|sign in', 'sign_in'), ('my information|personal information|contact information', 'my_information'), ('experience', 'my_experience'), ('questions|questionnaire', 'questions'), ('disclosures', 'disclosures'), ('self[- ]identif|disability', 'self_id'), ('^review', 'review')]

def page_kind(st: dict) -> str:
    if st.get('sign_in_wall'):
        return 'sign_in'
    if st.get('apply_manually'):
        return 'apply_popup'
    if (st.get('next_text') or '').strip().lower() == 'submit':
        return 'review'
    name = (st.get('step') or '').lower()
    for rx, kind in STEP_KINDS:
        if re.search(rx, name):
            return kind
    if st.get('apply') or st.get('continue_application'):
        return 'posting'
    if any(('assessment' in e.lower() for e in st.get('errors') or [])):
        return 'assessment'
    return 'unknown'

def settle(p: WP.Page, timeout: float=25) -> dict:

    def ready():
        st = p.state()
        if st.get('loading'):
            return None
        if st.get('sign_in_wall') or st.get('apply') or st.get('apply_manually') or st.get('continue_application') or st.get('form_fields') or st.get('next') or st.get('popup'):
            return st
        return None
    st = p.poll(ready, timeout=timeout, interval=0.6)
    time.sleep(0.5)
    return p.state() if st else p.state()

def wait_fields(p: WP.Page, timeout: float=10, steady: float=4) -> list[dict]:
    """A step's questions render after its footer (NVIDIA Application Questions 1 of 2, 2026-10-20: read with 0 fields
    and passed only because the draft already held the answers, leaving no read-back rows). Wait for fields, then
    for their count to hold across two reads."""
    got = p.poll(lambda: p.fields(), timeout=timeout) or []
    end = time.time() + steady
    while got and time.time() < end:
        time.sleep(0.6)
        again = p.fields()
        if len(again) == len(got):
            return again
        got = again
    return got

def nav(p: WP.Page, ref: dict | None, aid: str) -> str:
    """Click one allow-listed navigation control after checking its automation id and its visible text."""
    if not ref:
        raise Blocked(f'control {aid} is not on the page')
    text = ((ref.get('facts') or {}).get('text') or (ref.get('facts') or {}).get('aria') or '').strip()
    if not ALLOWED[aid].match(text) or WP.SUBMIT_WORD.search(text):
        raise WP.Refused(f'refused to click {aid} with text {text!r} (not on the allow-list)')
    p.click(ref, allow=ALLOWED[aid])
    return text

def start_application(p: WP.Page) -> dict:
    """From the posting into the wizard: decline optional cookies if asked, then Continue Application, or Apply →
    Apply Manually."""
    st = settle(p)
    st = A.reveal(p, st)
    if st.get('visibility') == 'hidden':
        raise Blocked("the bridge tab is hidden (document.visibilityState 'hidden') and selecting it in its window did not make it visible; OpenCLI refuses native input to a hidden tab")
    if st.get('legal_notice_decline'):
        nav(p, st['legal_notice_decline'], 'legalNoticeDeclineButton')
        st = settle(p, 5)
    if page_kind(st) == 'posting':
        if st.get('continue_application'):
            nav(p, st['continue_application'], 'continueApplication')
        else:
            nav(p, st['apply'], 'adventureButton')
            p.poll(lambda: (lambda s: s if s.get('apply_manually') or s.get('form_fields') or s.get('sign_in_wall') else None)(p.state()), timeout=20)
    st = p.state()
    if st.get('apply_manually'):
        nav(p, st['apply_manually'], 'applyManually')
        p.poll(lambda: not p.state().get('apply_manually') or None, timeout=10)
    return settle(p, 30)

def walk(p: WP.Page, ctx: dict) -> dict:
    """Current page → Review, or the first step that needs the user. Never clicks Submit."""
    adir: Path = ctx['adir']
    out = {'outcome': None, 'reason': '', 'steps': [], 'rows': [], 'review': None}
    prev = None
    for _ in range(MAX_STEPS):
        st = settle(p, 30)
        kind = page_kind(st)
        m = re.search('step (\\d+) of (\\d+)', st.get('step_pos') or '')
        n = int(m.group(1)) if m else len(out['steps']) + 1
        name = st.get('step') or kind
        if kind == 'sign_in':
            out.update(outcome='signed_out', reason='Workday shows its Sign In / Create Account page')
            return out
        if st.get('popup') and kind != 'apply_popup':
            out['steps'].append({'n': n, 'kind': kind, 'name': name, 'screenshot': p.screenshot(adir / f'workday-step-{n}.png')})
            out.update(outcome='blocked', reason=f'a Workday popup is open: {st['popup']['text'][:160]!r} — handle it in the bridge window')
            return out
        if kind == 'assessment':
            out.update(outcome='blocked', reason='assessment page — an external test the user must take')
            return out
        if st.get('crashed'):
            out['steps'].append({'n': n, 'kind': kind, 'name': name, 'screenshot': p.screenshot(adir / f'workday-step-{n}.png')})
            out.update(outcome='blocked', crashed=True, reason=f"Workday shows 'Something went wrong' on {name!r}")
            return out
        if kind == 'review':
            shot = p.screenshot(adir / f'workday-step-{n}.png')
            t = p.text()
            (adir / 'review.txt').write_text(f'{t['url']}\n\n{t['text']}\n')
            out['steps'].append({'n': n, 'kind': 'review', 'name': name, 'screenshot': shot})
            out.update(outcome='review', review={'url': t['url'], 'text_sha256': review_digest(t['text']), 'text_file': A.rel_career(adir / 'review.txt'), 'screenshot': shot, 'submit_text': st.get('next_text')})
            return out
        if kind in ('posting', 'apply_popup'):
            out.update(outcome='blocked', reason=f'still on the {kind.replace('_', ' ')} — the wizard did not open')
            return out
        here = (st.get('step_pos'), st.get('step'), st.get('url'))
        if prev is not None and here == prev:
            out.update(outcome='blocked', reason=f"'Save and Continue' did not leave {name!r}")
            return out
        if not wait_fields(p):
            out['rows'].append(make_row(kind, f'{name}: no fields', 'section', False, None, None, None, 'no fields rendered within 10 s — check the step screenshot'))
        rows = FILLERS.get(kind, fill_questions)(p, ctx, kind)
        out['rows'] += rows
        out['steps'].append({'n': n, 'kind': kind, 'name': name, 'fields': len(rows), 'screenshot': p.screenshot(adir / f'workday-step-{n}.png')})
        if p.state().get('crashed'):
            out.update(outcome='blocked', crashed=True, reason=f"Workday showed 'Something went wrong' while {name!r} was being filled; nothing on that step was saved")
            return out
        empty = [f for f in p.fields() if f['required'] and f['widget'] != 'file' and (not (f.get('value') or '').strip())]
        if empty or any((NEEDS_USER in (r.get('status') or '') for r in rows)):
            known = {r['label'] for r in out['rows']}
            out['rows'] += [make_row(kind, f['label'] or f['aid'], f['widget'], True, None, None, None, 'required and still empty') for f in empty if (f['label'] or f['aid']) not in known]
            out.update(outcome='needs_user', reason=f'{name}: required fields need the user — the wizard stops here')
            return out
        if ctx.get('stop_after') == kind:
            out.update(outcome='stopped', reason=f'--stop-after {kind}')
            return out
        st = p.state()
        aid = ((st.get('next') or {}).get('facts') or {}).get('aid') or 'pageFooterNextButton'
        if not st.get('next'):
            body = ''
            try:
                body = str(p.b.run('eval', "document.body ? document.body.innerText.slice(0, 2000) : ''", timeout=30) or '')
            except Exception:
                pass
            if re.search('page you are looking for doesn.t exist|no longer (accepting|available)|job (is )?closed', body, re.I):
                out.update(outcome='blocked', reason="the posting is closed: Workday says the page doesn't exist (Axiom, 2026-11-17)")
            else:
                out.update(outcome='blocked', reason=f'no Save and Continue button on {name!r}')
            return out
        prev = here
        nav(p, st['next'], aid if aid in ALLOWED else 'pageFooterNextButton')
        moved = p.poll(lambda: (lambda s: s if not s.get('loading') and ((s.get('step_pos'), s.get('step'), s.get('url')) != here or s.get('errors')) else None)(p.state()), timeout=25)
        if moved and moved.get('errors') and ((moved.get('step_pos'), moved.get('step'), moved.get('url')) == here):
            out['rows'] += [make_row(kind, f'Workday error: {e[:80]}', 'error', True, None, None, None, e) for e in moved['errors']]
            out.update(outcome='needs_user', reason=f'Workday rejected {name!r}: {'; '.join(moved['errors'])[:200]}')
            return out
    out.update(outcome='blocked', reason=f'hit the {MAX_STEPS}-page limit without reaching Review')
    return out
AGO_RX = re.compile('\\b\\d+\\s+(seconds?|minutes?|hours?|days?)\\s+ago\\b', re.I)

def review_digest(text: str) -> str:
    return hashlib.sha256(re.sub('\\s+', ' ', AGO_RX.sub('', text or '')).strip().encode()).hexdigest()
SKILLS_PREVIEW = re.compile('^Skills\\n(?:.*\\n){0,8}?(MORE \\(\\d+\\))$', re.M)

def canon_review(text: str, rows: list[dict]) -> list[str]:
    """Review's lines with what a page load changes made neutral: the skills preview, the ticks of a checkbox group the
    fill holds ("Summer 2027 / Spring 2027 / Fall 2027" comes back in another order), the page header above the form, and
    the upload's screen-reader status line. The file's own name and size lines stay and must match."""
    lines = [ln.strip() for ln in AGO_RX.sub('', SKILLS_PREVIEW.sub('Skills\\n\\1', text or '')).splitlines() if ln.strip()]
    if 'Back to Job Posting' in lines:
        lines = lines[lines.index('Back to Job Posting') + 1:]
    lines = [ln for ln in lines if not ln.endswith(' successfully uploaded')]
    for r in rows or []:
        parts = sorted(A.split_choices(r.get('value'))) if r.get('type') == 'checkbox_group' and r.get('status') == 'filled' else []
        for i in range(len(lines) - len(parts) + 1) if len(parts) > 1 else ():
            if sorted(lines[i:i + len(parts)]) == parts:
                lines[i:i + len(parts)] = parts
    return lines

def same_review(fill: dict, text: str) -> bool:
    """This Review page is the approved one: the digest matches, or only what a page load reorders differs from the
    approved review.txt (itself checked against the stored digest). The number of skills still has to match."""
    want = (fill.get('review') or {}).get('text_sha256')
    if review_digest(text) == want:
        return True
    path = A.resolve_path((fill.get('review') or {}).get('text_file'))
    if not path or not path.is_file():
        return False
    approved = path.read_text().split('\n', 2)[-1]
    if review_digest(approved) != want:
        return False
    return canon_review(approved, fill.get('rows')) == canon_review(text, fill.get('rows'))

def review_settles(p: WP.Page, fill: dict, tries: int=16, every: float=1.5) -> tuple[bool, str]:
    """(the Review page is the approved one, its text). Review draws its skills after the footer (the section was
    empty on two of three walks, 2026-11-02), so a page that differs is read again for up to 24 s. A real difference
    never matches, whichever read it is."""
    text = ''
    for i in range(tries):
        if i:
            time.sleep(every)
        text = p.text()['text']
        if same_review(fill, text):
            return (True, text)
    return (False, text)

def review_diff(fill: dict, text: str, adir: Path) -> list[str]:
    """Save the page's Review text as review-walked.txt; the lines that differ from the approved review.txt."""
    (adir / 'review-walked.txt').write_text(text)
    path = A.resolve_path((fill.get('review') or {}).get('text_file'))
    approved = path.read_text().split('\n', 2)[-1] if path and path.is_file() else ''
    rows = fill.get('rows')
    return [ln for ln in difflib.unified_diff(canon_review(approved, rows), canon_review(text, rows), lineterm='', n=0) if not ln.startswith(('---', '+++', '@@'))]

def ats_session_tabs(p: WP.Page) -> list:
    """This posting's OpenCLI session tabs (`tab list`; reads nothing inside a page)."""
    try:
        tabs = p.b.run('tab', 'list', timeout=30)
    except (A.BrowserError, WP.DriverError):
        return []
    return [t for t in tabs if isinstance(t, dict)] if isinstance(tabs, list) else []
CONFIRM_RX = re.compile("(application (has been |was )?submitted|thank you for (applying|your application)|successfully (submitted|applied)|you have (successfully )?applied (for|to) (this|the)\\b|we('| ha)ve received your application)", re.I)

def home_url(url: str) -> str:
    """The tenant's Candidate Home from a posting URL."""
    m = re.match('(https://[^/]+/(?:[a-z]{2}-[A-Z]{2}/)?[^/]+)', url or '')
    return f'{m.group(1)}/userHome' if m else ''

def application_status(p: WP.Page, url: str, title: str | None=None) -> str | None:
    """"<status>, <date>" for this posting in My Applications (matched by its Job Req, else its exact title), or None.
    Read-only: it opens Candidate Home and turns the table's pages."""
    req = tenant_info(url).get('job_id')
    p.b.run('open', home_url(url), *(['--window', p.b.window] if hasattr(p.b, 'window') else []), timeout=120)
    t = p.poll(lambda: (lambda a: a if a.get('rows') else None)(p.ev(WP.APPLICATIONS)), timeout=20)
    for _ in range(10):
        if not t:
            return None
        for r in t['rows']:
            if req and (req in r['cells'] or r['href'].endswith(req)) or (title and r['title'] == title):
                cells = [c for c in r['cells'] if c and c != req]
                return ', '.join(cells) or None
        if not t.get('next'):
            return None
        first = t['rows'][0]['title']
        p.click(t['next'])
        t = p.poll(lambda: (lambda a: a if a.get('rows') and a['rows'][0]['title'] != first else None)(p.ev(WP.APPLICATIONS)), timeout=10)
    return None

def workday_submit(p: WP.Page, screenshot_path: Path | None=None, timeout_s: int=60, url: str | None=None, title: str | None=None) -> str:
    """Click Submit on the Review page through OpenCLI, wait for Workday's confirmation, screenshot it, return its
    text. The one place in the harness that clicks a Workday Submit. After the click the page can go blank or land on
    Candidate Home with no message (ASPIRE, GEAR, 2026-11-02), so with no message on the page within `timeout_s`, or
    once it has left Review, My Applications decides: the posting's row must show a status other than Not Submitted."""
    st = p.state()
    if page_kind(st) != 'review':
        raise WP.Refused(f'not on the Review page (step {st.get('step')!r}, footer {st.get('next_text')!r})')
    ref = st['next']
    if ((ref.get('facts') or {}).get('text') or '').strip().lower() != 'submit':
        raise WP.Refused(f'the footer button says {st.get('next_text')!r}, not Submit')
    p.actions.append(f'SUBMIT {ref['sel']}')
    p.b.run('click', *p._target(ref))
    end, line, left_at = (time.time() + timeout_s, None, None)
    while time.time() < end and (not line):
        time.sleep(1.5)
        try:
            t = p.text()
            st = p.state()
        except (WP.DriverError, A.BrowserError):
            continue
        line = next((ln.strip() for ln in (t.get('text') or '').splitlines() if CONFIRM_RX.search(ln)), None)
        if st.get('errors'):
            raise Blocked('Workday reported errors after Submit: ' + '; '.join(st['errors'][:5]))
        if page_kind(st) != 'review':
            left_at = left_at or time.time()
            if time.time() - left_at >= 6:
                break
    if not line and url:
        status = application_status(p, url, title)
        if status and (not re.match('not submitted', status, re.I)):
            line = f'Workday My Applications: {status}'
    if screenshot_path:
        p.screenshot(screenshot_path)
    if not line:
        raise Blocked(f'no confirmation on the page or in My Applications within {timeout_s} s — check the bridge window and Gmail')
    return line

def workday_blockers(fill: dict, rules_path: Path | None=None, profile: dict | None=None, approved: list[dict] | None=None) -> list[str]:
    """What Workday adds to apply.py's gate: confirm-flagged rules and defaults, unsourced values, the Review record.
    A `confirm: true` rule asks the user to confirm per application: its row passes once its review box is among
    `approved` (apply.user_approved_boxes: approved by the user himself, value unchanged since)."""
    b, rules = ([], load_rules(rules_path))
    confirmed = {x.get('key') for x in approved or []}
    if confirmed:
        import review
    for r in fill.get('rows') or []:
        if r.get('status') != 'filled':
            continue
        if r.get('rule'):
            cur = next((x for x in rules if x['match'] == r['rule']['match']), None)
            if cur is None:
                b.append(f'screening rule {' + '.join(r['rule']['match'])} is gone from screening_rules.yaml — re-run apply')
            elif cur['answer'] != r['rule']['answer']:
                b.append(f'screening rule {' + '.join(cur['match'])} now answers {cur['answer']!r}, the form has {r['rule']['answer']!r} — re-run apply')
            elif cur['confirm'] and (not (confirmed and review.field_box_key(r) in confirmed)):
                b.append(f'screening_rules.yaml rule {' + '.join(cur['match'])} ("{r['label'][:60]}" → {cur['answer']}) has confirm: true and the user has not approved its review box')
        if r.get('unsourced'):
            b.append(f'"{r['label'][:60]}" holds {str(r.get('value'))[:40]!r}, which no harness source explains — add it to the answers file or profile.yml and re-run apply')
        if r.get('confirm_via') and profile is not None and (pval(profile, r['confirm_via'])[0] is None):
            b.append(f'"{r['label']}" used a default ({r.get('value')}); set {r['confirm_via']} in profile.yml and re-run apply')
    if not (fill.get('review') or {}).get('text_sha256'):
        b.append('form_fill.json has no Review page record — the wizard did not reach Review')
    return b

def retick_approved(p: WP.Page, approved: set) -> list[str]:
    """Workday's draft does not keep a ticked checkbox (NVIDIA's Terms box comes back empty, 2026-11-02). Tick a box
    again only when the approved fill has it ticked; no other field is ever written here."""
    done = []
    for f in p.fields():
        if f.get('widget') == 'checkbox' and (not f.get('value')) and (f.get('aid') in approved):
            ok, note = WP.set_checkbox(p, f, True)
            if not ok:
                raise Blocked(f'could not tick the approved box {f.get('label')[:60]!r}: {note}')
            done.append(f.get('label') or f.get('aid'))
    return done

def wait_experience(p: WP.Page, rows: list[dict] | None, timeout: float=20) -> None:
    """My Experience draws its skill chips and resume after its other fields. Leaving before they are drawn leaves
    Review's Skills section empty, and saving a half-drawn step is not something to risk on an approved form. Wait
    until the skills and the resume show and the skills hold across two reads; otherwise stop before saving."""
    if not any((str(r.get('label') or '').startswith('skill: ') and r.get('status') == 'filled' for r in rows or [])):
        return
    last = None

    def ready():
        nonlocal last
        fs = p.fields()
        sk = next((f.get('value') for f in fs if f.get('aid') == 'formField-skills'), '')
        upload = any((f.get('widget') == 'file' and f.get('value') for f in fs))
        steady = bool(sk) and upload and (sk == last)
        last = sk
        return True if steady else None
    if not p.poll(ready, timeout=timeout, interval=1.0):
        raise Blocked('My Experience did not draw its skills and resume; nothing was saved on that step')

def resume_draft_to_review(p: WP.Page, url: str, rows: list[dict] | None=None) -> dict:
    """The filled tab is gone: Workday holds the application as a saved draft. Open the posting, Continue Application,
    and press only Save and Continue up to Review. The one write is a checkbox the approved `rows` hold ticked, which the
    draft drops. Nothing else is written or uploaded, and no file changes, so filled_at, the approval and the agent
    review stand; the caller compares the Review digest. Returns the state on Review. Raises Blocked at anything
    else: signed out, no draft, a popup, an error, a stuck step. Stops before Submit: page_kind says review when the
    footer button reads Submit, and nav() refuses that button."""
    approved = {r.get('field_key') for r in rows or [] if r.get('type') == 'checkbox' and r.get('status') == 'filled'}
    p.b.run('open', url, *(['--window', p.b.window] if hasattr(p.b, 'window') else []), timeout=120)
    st = settle(p)
    st = A.reveal(p, st)
    if st.get('visibility') == 'hidden':
        raise Blocked('the bridge tab is hidden; Chrome drops native clicks to hidden tabs')
    if st.get('legal_notice_decline'):
        nav(p, st['legal_notice_decline'], 'legalNoticeDeclineButton')
        st = settle(p, 5)
    if st.get('header_sign_in'):
        raise Blocked(f'signed out of this Workday tenant; sign in once in the jobs bridge window: {login_command(tenant_info(url))}')
    if page_kind(st) in ('posting', 'apply_popup'):
        if not st.get('continue_application'):
            raise Blocked('Workday shows Apply, not Continue Application: there is no saved draft to resume')
        nav(p, st['continue_application'], 'continueApplication')
    prev, retried = (None, False)
    for _ in range(MAX_STEPS):
        st = settle(p, 30)
        kind, name = (page_kind(st), st.get('step') or page_kind(st))
        if kind == 'review':
            return st
        if kind in ('sign_in', 'posting', 'apply_popup', 'assessment'):
            raise Blocked(f'the draft did not reach Review: Workday shows the {kind.replace('_', ' ')} page')
        if st.get('popup'):
            raise Blocked(f'a Workday popup is open: {st['popup']['text'][:160]!r}')
        if st.get('errors'):
            raise Blocked(f'Workday shows errors on {name!r}: {'; '.join(st['errors'])[:200]}')
        if st.get('crashed'):
            raise Blocked(f"Workday shows 'Something went wrong' on {name!r}")
        here = (st.get('step_pos'), st.get('step'), st.get('url'))
        if here == prev:
            if retried:
                raise Blocked(f"'Save and Continue' did not leave {name!r}")
            retried = True
        else:
            retried = False
        wait_fields(p, timeout=6, steady=2)
        st = p.poll(lambda: (lambda s: s if s.get('next') else None)(p.state()), timeout=10) or st
        if not st.get('next'):
            raise Blocked(f'no Save and Continue button on {name!r}')
        if kind == 'my_experience':
            wait_experience(p, rows)
        retick_approved(p, approved)
        aid = (st['next'].get('facts') or {}).get('aid') or 'pageFooterNextButton'
        prev = here
        nav(p, st['next'], aid if aid in ALLOWED else 'pageFooterNextButton')
        p.poll(lambda: (lambda s: s if not s.get('loading') and ((s.get('step_pos'), s.get('step'), s.get('url')) != here or s.get('errors')) else None)(p.state()), timeout=25)
    raise Blocked(f'hit the {MAX_STEPS}-page limit without reaching Review')

def submit_after_gate(rec: dict, fill: dict, adir: Path, profile: dict, page: WP.Page | None=None) -> int:
    """apply.py submit's Workday branch. Re-checks apply.py's gates, adds Workday's, then needs the approved Review page:
    the posting's OpenCLI tab, or Workday's saved draft walked back to Review when the tab is gone (tabs are closed
    between forms). The Review digest must equal the approved one; then workday_submit."""
    blockers = A.submit_blockers(rec, fill, profile, adir / 'form_fill.json') + workday_blockers(fill, profile=profile, approved=A.user_approved_boxes(rec, fill, adir / 'form_fill.json'))
    if blockers:
        print(f'submit refused for {rec['id']} — missing:')
        for x in blockers:
            print(f'- {x}')
        return EXIT_REFUSED
    p = page or WP.Page(A.Browser(fill.get('session') or A.session_name(rec['id']), 'background'))
    try:
        st = p.state()
    except (WP.DriverError, A.BrowserError):
        st = {}
    if page_kind(st) != 'review':
        print(f"the posting's tab is not on Review ({st.get('step')!r}): opening Workday's saved draft …")
        if page is None and ats_session_tabs(p):
            import apply_meta as AM
            print(AM.close_tab(rec['id'], p.b))
        try:
            st = resume_draft_to_review(p, A.apply_url(A.form_url(rec)), fill.get('rows'))
            how = "Workday's saved draft was walked back to Review"
        except (Blocked, WP.Refused, WP.DriverError, A.BrowserError) as e:
            print(f'no saved draft to reopen ({e}); re-filling the wizard from the approved sources …')
            ctx = build_ctx(rec, argparse.Namespace(id=rec['id'], dry_run=True, resume=None, answers=None, profile=None, stop_after=None))
            ctx['adir'] = adir / 'submit-walk'
            ctx['adir'].mkdir(parents=True, exist_ok=True)
            try:
                if page is None and ats_session_tabs(p):
                    import apply_meta as AM
                    print(AM.close_tab(rec['id'], p.b))
                res = fill_from_posting(p, A.apply_url(A.form_url(rec)), ctx)
            except (Blocked, WP.Refused, WP.DriverError, A.BrowserError) as e2:
                print(f'the re-fill did not reach Review; nothing was clicked: {e2}')
                return EXIT_REFUSED
            import custom_apply as CA
            bad = CA.rows_differ(fill.get('rows') or [], res.get('rows') or [])
            if res.get('outcome') != 'review' or bad:
                print(f'the re-fill did not reproduce the approved form ({res.get('outcome')}: {res.get('reason')}); nothing was clicked:')
                for x in bad[:10]:
                    print(f'- {x}')
                return EXIT_REFUSED
            st = p.state()
            how = 'the wizard was re-filled from the approved sources (every value matched)'
        p.screenshot(adir / 'workday-draft-review.png')
        A.update_record(rec['id'], lambda r: r.setdefault('history', []).append({'at': now_iso(), 'event': f'the filled tab was gone: {how} for the submit'}), postings=POSTINGS)
    same, text = review_settles(p, fill)
    cv = Path((fill.get('resume') or {}).get('path') or '').name
    if same and (not cv or cv not in [ln.strip() for ln in text.splitlines()]):
        print(f'the Review page does not list the resume {cv!r}: nothing was clicked (re-run apply, then approve again)')
        return EXIT_REFUSED
    if not same:
        print('the Review page differs from the one approved (compare review.txt with the tab) — re-run apply, then approve again')
        for ln in review_diff(fill, text, adir)[:40]:
            print(f'  {ln[:240]}')
        return EXIT_REFUSED
    clicked = now_iso()
    A.update_record(rec['id'], lambda r: (r.__setitem__('submission', {**(r.get('submission') or {}), 'clicked_at': clicked}), r.setdefault('history', []).append({'at': clicked, 'event': 'Submit clicked by apply.py submit (workday)'})), postings=POSTINGS)
    shot = adir / 'confirmation.png'
    try:
        line = workday_submit(p, shot, url=A.apply_url(A.form_url(rec)), title=rec.get('title'))
    except (Blocked, WP.Refused) as e:
        print(str(e))
        return EXIT_BLOCKED
    except (A.BrowserError, WP.DriverError) as e:
        if not A.not_dispatched(e):
            raise
        import custom_apply as C
        C.unmark_clicked(rec['id'], clicked, str(e), POSTINGS)
        print(f'the Submit click was not dispatched ({e}); nothing was sent and clicked_at is cleared: run submit again')
        return EXIT_BLOCKED
    t = p.text()
    (adir / 'confirmation.txt').write_text(f'{t['url']}\n{t['title']}\n\n{t['text']}\n')

    def upd(r):
        r['status'] = 'applied'
        m = r.setdefault('materials', {})
        m['confirmation_png'] = A.rel_career(shot)
        m['confirmation_txt'] = A.rel_career(adir / 'confirmation.txt')
        r.setdefault('submission', {}).update({'confirmed_at': now_iso(), 'confirmation': line, 'url': t['url']})
        r.setdefault('history', []).append({'at': now_iso(), 'event': f'applied — submitted on Workday; confirmation: {line[:120]}'})
    A.update_record(rec['id'], upd, postings=POSTINGS)
    print(f'status → applied. Confirmation: {line}')
    print('\nPost to the Jobs WhatsApp group (not sent):')
    print(f'  "{A.WA}" send "Jobs" "Applied: {rec.get('title')} — {rec.get('company')}. {line}" --image "{shot}"')
    return EXIT_OK

def pick_resume(arg: str | None, rec: dict) -> tuple[Path | None, str, str | None]:
    """apply.py's choice (--resume, materials.resume_pdf, the 2-page CV), copied under the submission name
    (Aldrin_Inbaraj_CV_<Company>.pdf) into the application folder: (copy to upload, how, original)."""
    return A.pick_submission_resume(arg, rec)

def build_ctx(rec: dict, args) -> dict:
    profile = A.load_profile(Path(getattr(args, 'profile', None) or A.PROFILE_PATH))
    resume, how, source = pick_resume(getattr(args, 'resume', None), rec)
    ans_arg = getattr(args, 'answers', None) or (rec.get('materials') or {}).get('form_answers_md')
    if not ans_arg and (A.app_dir(rec) / 'form_answers.md').is_file():
        ans_arg = str(A.app_dir(rec) / 'form_answers.md')
    ans_path = A.resolve_path(ans_arg) if ans_arg else None
    if ans_arg and (not ans_path):
        raise SystemExit(f'answers file not found: {ans_arg}')
    return {'profile': profile, 'rules': load_rules(), 'company': rec.get('company'), 'answers': A.parse_answers_md(ans_path.read_text()) if ans_path else None, 'answers_path': ans_path, 'resume': resume, 'resume_how': how, 'resume_source': source, 'jobs': work_history(profile=profile), 'skills': skills_from_tex(), 'education': education_entries(profile), 'adir': A.app_dir(rec), 'stop_after': getattr(args, 'stop_after', None)}

def fill_from_posting(p: WP.Page, url: str, ctx: dict, tries: int=2) -> dict:
    """Open the posting, start or continue the application, and walk it to Review. Workday's 'Something went wrong'
    page asks for a reload, so a crashed walk starts once more from the posting: the steps saved before the crash are
    in the draft, and the step that crashed is filled again from the start."""
    for attempt in range(1, tries + 1):
        try:
            p.b.run('open', url, *(['--window', p.b.window] if hasattr(p.b, 'window') else []), timeout=120)
            start_application(p)
            result = walk(p, ctx)
        except WP.Refused as e:
            return {'outcome': 'blocked', 'reason': f'refused click: {e}', 'steps': [], 'rows': [], 'review': None}
        except (Blocked, WP.DriverError, A.BrowserError) as e:
            return {'outcome': 'blocked', 'reason': str(e), 'steps': [], 'rows': [], 'review': None}
        if not result.get('crashed') or attempt == tries:
            return result
        print(f'{result['reason']}; opening the posting again (attempt {attempt + 1} of {tries})')
    return result

def run(args, page: WP.Page | None=None) -> int:
    """`apply.py apply`'s Workday branch takes apply.py's own args namespace. `page` is for tests."""
    rec = A.read_record(args.id, POSTINGS)
    url = A.apply_url(A.form_url(rec))
    if not is_workday(url):
        print(f'{rec['id']} is not a Workday posting ({url})')
        return EXIT_REFUSED
    why = A.apply_refusal(rec, args.dry_run, getattr(args, 'allow_status', None))
    if why:
        print(f'apply refused for {rec['id']}: {why}')
        return EXIT_REFUSED
    info = tenant_info(url)
    ctx = build_ctx(rec, args)
    if not ctx['resume']:
        print(f'no resume: {ctx['resume_how']}')
        return EXIT_REFUSED
    print(f'resume: {ctx['resume']}  ({ctx['resume_how']})')
    print(f'apply method: {APPLY_METHOD[0]}')
    session = A.session_name(rec['id'])
    if page is None:
        S.ensure_bridge()
        window = 'foreground' if getattr(args, 'foreground', False) else 'background'
        page = WP.Page(A.Browser(session, window))
    print(f'tenant {info['tenant']} · job {info['job_id']} · OpenCLI session {session}')
    result = fill_from_posting(page, url, ctx)
    try:
        final_url = page.state().get('url', url)
    except (WP.DriverError, A.BrowserError):
        final_url = url
    return finish(rec, ctx, info, result, final_url, args, session, page.actions)

def finish(rec, ctx, info, result, final_url, args, session, actions=None) -> int:
    adir, rows = (ctx['adir'], result['rows'])
    if result['outcome'] == 'signed_out':
        print(f"\nsigned out of {info['tenant']}'s Workday ({result['reason']}). Sign in once in the jobs bridge window, then re-run:")
        print(f'\n    {login_command(info)}\n')
        print('(create the account there if you have none; the session stays in the bridge profile)')
        return EXIT_BLOCKED
    adir.mkdir(parents=True, exist_ok=True)
    qs = A.open_questions(rows)
    qpath = adir / 'form_questions.md'
    if qs and (not (qpath.is_file() and A.parse_answers_md(qpath.read_text()))):
        qpath.write_text(A.questions_md(rec, qs))
    review = result.get('review')
    fill = {'posting_id': rec['id'], 'company': rec.get('company'), 'title': rec.get('title'), 'url': final_url, 'ats': 'workday', 'driver': 'opencli', 'tenant': info, 'filled_at': now_iso(), 'dry_run': bool(args.dry_run), 'session': session, 'apply_method': {'choice': APPLY_METHOD[0], 'why': APPLY_METHOD[1]}, 'resume': {'path': str(ctx['resume']), 'how': ctx['resume_how'], 'source': ctx.get('resume_source')}, 'answers_file': A.rel_career(ctx['answers_path']) if ctx.get('answers_path') else None, 'questions_file': A.rel_career(qpath) if qs else None, 'outcome': result['outcome'], 'reason': result['reason'], 'steps': result['steps'], 'screenshot': (review or {}).get('screenshot') or (result['steps'][-1]['screenshot'] if result['steps'] else None), 'submit_control': {'text': review.get('submit_text') or 'Submit', 'visible': True, 'aid': 'pageFooterNextButton'} if review else None, 'review': review, 'actions': actions or [], 'rows': rows}
    pending = workday_blockers(fill, profile=ctx['profile']) if review else []
    fill['ready_to_submit'] = A.ready_to_submit(fill) and (not pending)
    fpath = A.write_fill(adir, fill)
    kept = A.kept_note(fpath)
    print()
    A.print_rows(rows)
    nu = A.needs_user(rows)
    steps_txt = ' → '.join((f'{s['n']}. {s['name']}' for s in result['steps'])) or '—'
    shots = ', '.join((Path(s['screenshot']).name for s in result['steps'] if s.get('screenshot'))) or '—'
    conf = pending + [f'profile.yml {k} has confirm: true' for k in A.confirm_pending(fill, ctx['profile'])]
    print('\n| Item | Value |\n|---|---|')
    print(f'| Outcome | {result['outcome']} — {result['reason'] or 'Review page reached'} |')
    print(f'| Steps | {steps_txt} |')
    print(f'| Filled + read back | {sum((1 for r in rows if r.get('status') == 'filled'))} of {len(rows)} |')
    print(f'| Needs the user | {len(nu)} |')
    print(f'| To confirm before submit | {len(conf)} |')
    print(f'| Submit (never clicked) | {('on the Review page' if review else 'not reached')} |')
    print(f'| Screenshots | {shots} |')
    print(f'| form_fill.json | {A.rel_career(fpath)} |')
    if qs:
        print(f'| Questions | {A.rel_career(qpath)} ({len(qs)}) |')
    print(f'| Tab | OpenCLI session {session}; closed after the fill (Meta and Amazon keep theirs for the submit) |')
    if kept:
        print(f'\n{kept}')
    if conf:
        print('\nconfirm before submit:')
        for x in conf:
            print(f'- {x}')
    code = EXIT_OK if result['outcome'] == 'review' and (not nu) else EXIT_BLOCKED if result['outcome'] == 'blocked' else EXIT_NEEDS_USER
    if args.dry_run:
        print('\ndry run: the posting record was not changed; nothing was submitted.' + (' Workday saved the steps walked as a draft on the tenant.' if len(result['steps']) > 1 else ''))
        return code

    def upd(r):
        if kept:
            r.setdefault('history', []).append({'at': now_iso(), 'event': f'Workday wizard stopped ({result['outcome']}: {result['reason'][:120]}); status unchanged; {kept}'})
            return
        m = r.setdefault('materials', {})
        m['application_dir'] = A.rel_career(adir)
        m['form_screenshot'] = fill['screenshot']
        m['form_fill_json'] = A.rel_career(adir / 'form_fill.json')
        m['workday_steps'] = [s['screenshot'] for s in result['steps'] if s.get('screenshot')]
        m['resume_pdf'] = A.rel_career(Path(ctx['resume']))
        m['resume_source'] = ctx.get('resume_source')
        if ctx.get('answers_path'):
            m['form_answers_md'] = A.rel_career(ctx['answers_path'])
        if review and review.get('text_file'):
            m['review_txt'] = review['text_file']
        if qs:
            m['form_questions_md'] = A.rel_career(qpath)
        if code == EXIT_OK:
            A.mark_filled(r, f'Workday wizard filled by apply_workday.py via OpenCLI ({len(rows)} fields, all read back) — on Review, ready for submit approval')
        else:
            r.setdefault('history', []).append({'at': now_iso(), 'event': f'Workday wizard stopped ({result['outcome']}: {result['reason'][:120]}) — status unchanged'})
    A.update_record(rec['id'], upd, postings=POSTINGS)
    if code == EXIT_OK:
        print(f'\nstatus → ready. Review {fill['screenshot']}, then: uv run harness/tools/apply.py approve-submit {rec['id']}')
    return code

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='apply_workday.py', description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument('id')
    ap.add_argument('--dry-run', action='store_true', help='walk and fill, but leave the posting record unchanged')
    ap.add_argument('--resume', help='resume PDF (default: materials.resume_pdf, else the 2-page CV)')
    ap.add_argument('--answers', help='answers markdown (### <question> + answer); default materials.form_answers_md')
    ap.add_argument('--allow-status', action='append', help='with --dry-run only: also accept this record status')
    ap.add_argument('--stop-after', choices=['my_information', 'my_experience', 'questions', 'disclosures', 'self_id'], help='stop after filling this step (no Save and Continue past it)')
    ap.add_argument('--background', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--profile', default=str(A.PROFILE_PATH))
    ap.add_argument('--close', action='store_true', help="close this posting's OpenCLI tab and exit")
    args = ap.parse_args(argv)
    if args.close:
        try:
            print(A.Browser(A.session_name(args.id)).close())
            return EXIT_OK
        except A.BrowserError as e:
            print(f'close: {e}')
            return EXIT_REFUSED
    return run(args)
if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
