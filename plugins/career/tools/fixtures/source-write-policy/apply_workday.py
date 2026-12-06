# Frozen source fixture: AST input only; original module initialization must never run.
from __future__ import annotations

import argparse

import difflib

import hashlib

import json

import re

import sys

import time

from pathlib import Path

from urllib.parse import unquote, urlparse

import apply as A

import session as S

import workday_page as WP

SENSITIVE_RX = re.compile('sponsor|authori[sz]ed to work|legally (authori[sz]ed|eligible)|eligible (to work|for employment)|right to work|work authori[sz]ation|authori[sz]ation to work|work permit|employer support|citizen|permanent resident|green card|visa|immigration|refugee|asylum|u\\.? ?s\\.? person|export control|\\bitar\\b|gender|\\brace\\b|ethnic|hispanic|latin[oax]|veteran|disabilit', re.I)

TEXT_KEYS = [(['graduation'], 'answers.expected_graduation'), (['gpa'], 'answers.gpa'), (['start', 'date'], 'answers.start_availability'), (['earliest', 'start'], 'answers.start_availability'), (['signature'], 'name.full_name'), (['certify', 'name'], 'name.full_name')]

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

raise RuntimeError("Original source fixture must never execute")
