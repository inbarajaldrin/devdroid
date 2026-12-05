# Frozen source fixture: AST input only; original module initialization must never run.
from __future__ import annotations

import argparse

import difflib

import hashlib

import json

import os

import re

import shutil

import sys

import time

from datetime import datetime, timezone

from pathlib import Path

import session as S

def norm(s) -> str:
    """Lowercase, straight quotes, punctuation to spaces — for comparing labels and option text."""
    s = str(s or '').replace('\xa0', ' ').replace('’', "'").replace('“', '"').replace('”', '"').lower()
    s = re.sub('\\(required\\)|\\(optional\\)', ' ', s)
    s = re.sub('[^a-z0-9]+', ' ', s)
    return re.sub('\\s+', ' ', s).strip()

def norm_label(s) -> str:
    s = str(s or '').replace('\xa0', ' ').lower()
    s = re.sub('\\(required\\)|\\(optional\\)|\\*', ' ', s)
    return re.sub('\\s+', ' ', s).strip()

def pnode(profile: dict, key: str):
    cur = profile
    for part in key.split('.'):
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
        if cur is None:
            return None
    return cur

def pget(profile: dict, key: str) -> tuple[str | None, dict]:
    """A profile value plus its meta (confirm / note / alternatives / query)."""
    node = pnode(profile, key)
    meta: dict = {}
    if isinstance(node, dict) and 'value' in node:
        meta = {k: node[k] for k in ('confirm', 'note', 'alternatives', 'query') if node.get(k) not in (None, False)}
        node = node.get('value')
    if node is None or isinstance(node, (dict, list)):
        return (None, meta)
    return (str(node), meta)

LABEL_RULES: list[tuple[str, str, set | None]] = [('@resume', '\\b(resume|cv|curriculum vitae)\\b', {'file'}), ('@cover_letter', 'cover letter', {'file'}), ('@portfolio', '\\bportfolio\\b|work samples?', {'file'}), ('@links', 'linkedin.*(github|website|portfolio)|(github|website|portfolio).*linkedin', None), ('@never', 'social security|\\bssn\\b|\\bsin number\\b|national insurance', None), ('@never', 'application verification|submitted directly by the applicant|please select .option [a-z]\\b|which of the following (is|are|best)\\b|codesignal|hackerrank|coding (test|assessment|challenge)', None), ('name.legal_name_passport', 'passport', None), ('name.preferred_name', 'preferred (first )?name|nickname', None), ('name.first_name', '^(legal )?first name|given name|^first$', None), ('name.last_name', '^(legal )?last name|family name|surname|^last$', None), ('name.full_name', '^(your )?(full |legal )*name$|^candidate name$', None), ('contact.email', '^(your )?e-?mail( address)?$', None), ('@phone', '^(primary |mobile |cell |your )?(phone|mobile|cell)( number| phone)?$', None), ('contact.linkedin', 'linkedin', None), ('contact.github', 'github', None), ('contact.website', 'website|portfolio|personal (site|page|url)|^url$', None), ('contact.current_company', '^current (company|employer)|^(present|current) organi[sz]ation', None), ('answers.us_person_export_control', 'u\\.? ?s\\.? persons?|\\bitar\\b|export control', None), ('answers.security_clearance', 'security clearance|\\bclearance\\b', None), ('answers.salary_expectation', 'salary|compensation (expectation|requirement)|desired (pay|compensation|rate)|expected (pay|compensation|rate)', None), ('answers.notice_period', 'notice period|how (much|long)[^?]*\\bnotice\\b', None), ('answers.over_18', '(over|above|at least|older than) (the )?age of 18|\\b18 (years|\\+)|18 or older|of legal (working )?age', None), ('answers.previously_applied', '(have|did) you\\b.*\\bapplied\\b|previously applied', None), ('answers.previously_employed_here', 'ever worked|(have|did) you\\b.*\\bworked (for|at)\\b|previously (been )?(worked|employed)|been employed (by|at|with)|former employee', None), ('answers.related_to_employee', 'related to\\b.*\\b(employee|anyone|someone|staff|team member)|relatives? (who )?work', None), ('answers.referral', 'employee referral|who referred|referred (you|by)|referral (code|name|email|contact)', None), ('answers.us_resident', '(live|reside|located|based) (with)?in the (continental |contiguous )?(u\\.? ?s\\.?|united states)|u\\.? ?s\\.? resident', None), ('answers.years_experience', '^(?!.*\\b(with|in|using|on)\\b)(.*how many years|.*years? of (work |relevant |professional )?experience)', None), ('answers.pronouns', 'pronoun', None), ('answers.authorized_without_sponsorship', '(authori[sz]ed|eligible|able) to work.*(without|not require).*sponsor|\\b(for|with) any employers?\\b|any (u\\.?s\\.? )?employers?\\b', None), ('answers.requires_sponsorship', 'sponsor', None), ('answers.work_authorized_us', '^(?!.*\\bany employers?\\b)(.*((authori[sz]ed|eligible|permitted) to work|work authori[sz]ation|right to work))', None), ('answers.visa_status', 'visa (status|type)|immigration status|current (work )?visa', None), ('answers.citizenship_status', 'citizenship', None), ('answers.start_availability', 'start date|available to start|availabilit(y|ies)|earliest (start|date|you can start)|when (can|could) you start', None), ('answers.relocation', 'relocat', None), ('answers.onsite_ok', '^(?!.*\\b(require|need)\\b.*\\b(transportation|housing|car|vehicle)\\b)(.*(on-?site|in[- ]office|in[- ]person|commut))', None), ('answers.remote_preference', '\\bremote\\b|\\bhybrid\\b', None), ('answers.how_heard', '(how|where) did you (first )?(hear|find|learn|see)|^source$|referral source|source of (hire|application)|how .*hear about', None), ('answers.hispanic_latino', 'hispanic|latin[oax]', None), ('answers.race', '\\brace\\b|ethnicit', None), ('answers.gender', '^gender|gender identity', None), ('answers.veteran', 'veteran', None), ('answers.disability', 'disabilit', None), ('answers.peer_reviewed_publications', 'peer.?reviewed publications?|do you have (any )?(published )?publications|published (papers|research)', None), ('answers.lgbtq', '\\blgbtq?\\b|lesbian, gay, bisexual|sexual orientation', None), ('education.0.school', '^(school|university|college|institution)( name)?$|name of (your )?(school|university)', None), ('answers.degree_level', 'highest (level of )?(education|degree)|education level|degree level|level of (education|study)', None), ('education.0.degree', '^degree( type)?$', None), ('education.0.field', 'discipline|major|field of study|area of study', None), ('answers.expected_graduation', 'graduat|completion date|expected (end|finish)', None), ('answers.areas_of_interest', 'area\\(?s\\)? of interest|areas? of (research )?interest|research interests?\\b', None), ('answers.gpa', '\\bgpa\\b|grade point', None), ('@location', '^(current )?location|\\bcity\\b|where are you (currently )?(based|located)|^address|current address|^what is your (current )?location\\??$', None), ('location.country', '^country( of residence)?$', None)]

KEY_RULES: list[tuple[str, str]] = [('_systemfield_name$', 'name.full_name'), ('_systemfield_email$', 'contact.email'), ('_systemfield_resume$', '@resume'), ('_systemfield_location$', '@location'), ('_systemfield_eeoc_gender$', 'answers.gender'), ('_systemfield_eeoc_race$', 'answers.race'), ('_systemfield_eeoc_veteran_status$', 'answers.veteran'), ('_systemfield_eeoc_disability_status$', 'answers.disability'), ('_systemfield_(data_consent|recording_consent)', '@consent'), ('^gdpr_\\w*consent', '@consent'), ('^(gender|race|veteran_status|disability_status|hispanic_ethnicity)$', None), ('^school--0$', 'education.0.school'), ('^degree--0$', 'education.0.degree'), ('^discipline--0$', 'education.0.field'), ('^candidate-location$', '@location')]

def match_key(field_key: str | None, kind: str) -> str | None:
    for rx, key in KEY_RULES:
        if field_key and re.search(rx, field_key):
            return key
    return None

def match_field(f: dict) -> str | None:
    """Profile key for a form field: its ATS-fixed name first, then its label."""
    return match_key(f.get('key'), f['kind']) or match_rule(f['label'], f['kind'])

NOT_THIS_COMPANY_RX = re.compile('start-?ups?\\b|early[- ]stage|\\bseed\\b|series [a-d]\\b|similar (company|role|environment)|(a|an) (company|organi[sz]ation|lab|team) (like|that|where)', re.I)

NOT_RESUME_FILE_RX = re.compile('\\bportfolio\\b|work samples?|do not (re-?)?upload (your )?(resume|cv|cover letter)', re.I)

FILE_KEYS = ('@resume', '@cover_letter', '@portfolio')

def match_rule(label: str, kind: str) -> str | None:
    lab = norm_label(label)
    if not lab:
        return None
    for key, rx, kinds in LABEL_RULES:
        if kinds is not None and kind not in kinds:
            continue
        if kind == 'file' and key not in FILE_KEYS:
            continue
        if key == 'answers.previously_employed_here' and NOT_THIS_COMPANY_RX.search(lab):
            continue
        if key in ('@resume', '@cover_letter') and NOT_RESUME_FILE_RX.search(lab) and (not re.match('(resume|cv)\\b', lab)):
            continue
        if re.search(rx, lab):
            return key
    return None

def find_answer(answers: dict[str, str] | None, label: str) -> str | None:
    if not answers:
        return None
    nl = norm(label)
    if not nl:
        return None
    by_norm = {norm(q): a for q, a in answers.items()}
    if nl in by_norm:
        return by_norm[nl]
    best, score = (None, 0.0)
    for q, a in by_norm.items():
        r = difflib.SequenceMatcher(None, nl, q).ratio()
        if r > score:
            best, score = (a, r)
    if score >= 0.9:
        return best
    for q, a in by_norm.items():
        if len(q) >= 20 and len(nl) >= 20 and (q in nl or nl in q):
            return a
    return None

PLACEHOLDER = {'', 'select', 'select one', 'please select', 'choose', 'choose one', 'none selected', 'select an option', 'choose an option', 'please choose'}

DECLINE_RX = re.compile('decline|don t wish|do not wish|prefer not|not (wish|want) to (answer|disclose|say|self)|choose not|i choose not to (identify|disclose)')

DIAL_CODE_RX = re.compile('\\s*\\+\\d{1,4}\\s*$')

def norm_option(o) -> str:
    """norm() for an option label, minus a trailing phone dial code ("United States +1" → "united states")."""
    return norm(DIAL_CODE_RX.sub('', str(o or '')))

def unique(hits: list[int]) -> int | None:
    return hits[0] if len(hits) == 1 else None

def choose_option(options: list[str], desired: str | None, alternatives: list | None=None) -> int | None:
    """Index of the option for desired (then alternatives, in order), or None = leave it for the user.

    Ported from career-ops pickComboboxOption (web/src/lib/apply/option-match.mjs): an exact label wins;
    otherwise a match is accepted only when exactly ONE option has it. The old "shortest containing option
    wins" and "candidate contains the option" fallbacks are gone: "US" must never click "US Virgin Islands"
    when "United States (US)" is also offered, "Male" never "Female".
    """
    if not options or desired is None:
        return None
    opts = [norm_option(o) for o in options]
    live = [i for i, o in enumerate(opts) if o and o not in PLACEHOLDER]
    cands = [str(desired)] + [str(a) for a in alternatives or []]
    for c in cands:
        cn = norm_option(c)
        hit = next((i for i in live if opts[i] == cn), None)
        if hit is not None:
            return hit
    for c in cands:
        cn = norm(c)
        if cn in ('yes', 'no'):
            hit = unique([i for i in live if re.match(f'{cn}\\b', opts[i])])
            if hit is not None:
                return hit
    if DECLINE_RX.search(norm(desired)):
        hit = unique([i for i in live if DECLINE_RX.search(opts[i])])
        if hit is not None:
            return hit
    for c in cands:
        cn = norm(c)
        if cn in ('yes', 'no') or len(cn) < 2:
            continue
        hit = unique([i for i in live if re.search(f'(?<![a-z0-9]){re.escape(cn)}(?![a-z0-9])', opts[i])])
        if hit is not None:
            return hit
    return None

raise RuntimeError("Original source fixture must never execute")

_MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')

def as_date(value) -> str | None:
    """'January 2027 (any term …)' or '2027-01-15' or '01/15/2027' as MM/DD/YYYY (a month alone: its first day); None
    when the text names no date."""
    v = str(value or '')
    m = re.search('\\b(20\\d\\d)-(\\d{1,2})-(\\d{1,2})\\b', v)
    if m:
        return f'{int(m.group(2)):02d}/{int(m.group(3)):02d}/{m.group(1)}'
    m = re.search('\\b(\\d{1,2})/(\\d{1,2})/(20\\d\\d)\\b', v)
    if m:
        return f'{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}'
    m = re.search('\\b(' + '|'.join(_MONTHS) + ')\\s+(20\\d\\d)\\b', v, re.I)
    if m:
        return f'{_MONTHS.index(m.group(1).lower()) + 1:02d}/01/{m.group(2)}'
    return None
