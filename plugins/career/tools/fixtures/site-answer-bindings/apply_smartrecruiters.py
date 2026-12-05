# Frozen source fixture: AST input only; original module initialization must never run.
from __future__ import annotations

import argparse

import json

import re

import sys

import time

import urllib.request

from pathlib import Path

import apply as A

import custom_apply as C

import smartrecruiters_page as SR

import session as S

MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')

def mm_yy(text: str, label: str) -> str | None:
    """'December 2027' → '12/27' when the question asks (MM/YY)."""
    if 'mm/yy' not in label.lower():
        return None
    m = re.search('\\b(' + '|'.join(MONTHS) + ')\\s+(20\\d\\d)\\b', str(text or ''), re.I)
    return f'{MONTHS.index(m.group(1).lower()) + 1:02d}/{m.group(2)[2:]}' if m else None

GPA_Q = re.compile('\\bgpa\\b|grade point', re.I)

DEGREE_Q = re.compile('current degree|degree (that )?you are (obtaining|pursuing|working)|class standing|year in school', re.I)

def gpa_band(options: list[str], gpa: float) -> str | None:
    """'3.5 - 4.0', '3.50-4.00', 'Above 3.5' → the band holding his GPA."""
    for o in options:
        nums = [float(x) for x in re.findall('\\d\\.\\d+|\\d+', o)]
        if len(nums) >= 2 and nums[0] <= gpa <= nums[1]:
            return o
        if len(nums) == 1 and re.search('above|over|\\+|or (more|higher)', o, re.I) and (gpa >= nums[0]):
            return o
    return None

def answer(ctx: dict, q: str, widget: str, options: list[str]) -> dict:
    if re.search('please check one of the boxes', q, re.I):
        q = 'Disability status'
    if re.search('start and end dates?', q, re.I):
        return {'needs': 'both dates of the internship: his own call (the profile names only the start)'}
    if GPA_Q.search(q) and options:
        g = A.pget(ctx['profile'], 'answers.gpa')[0]
        band = gpa_band(options, float(g)) if g else None
        if band:
            return {'value': band, 'alternatives': [], 'confirm': False, 'profile_key': 'answers.gpa', 'profile_value': g, 'source': 'profile: answers.gpa (the band holding it)'}
    if re.search('class standing', q, re.I) and options and (not any((re.search('grad|master|ph\\.?d|doctor', o, re.I) for o in options))):
        other = next((o for o in options if re.fullmatch('other', o.strip(), re.I)), None)
        if other:
            return {'value': other, 'alternatives': [], 'confirm': False, 'profile_key': 'answers.degree_level', 'profile_value': A.pget(ctx['profile'], 'answers.degree_level')[0], 'source': 'profile: answers.degree_level (a PhD student; the list has undergraduate years only)'}
    if DEGREE_Q.search(q):
        v, meta = A.pget(ctx['profile'], 'answers.degree_level')
        alts = list(meta.get('alternatives') or []) + ['Graduate', 'Graduate Student', 'Doctoral Student', 'PhD Student', 'Masters/PhD']
        if v and (not options or A.choose_option(options, v, alts) is not None):
            return {'value': v, 'alternatives': alts, 'confirm': False, 'profile_key': 'answers.degree_level', 'profile_value': v, 'source': 'profile: answers.degree_level'}
    res = C.resolve_reuse(q, widget, options, ctx)
    if 'needs' not in res:
        alt = mm_yy(res['value'], q)
        if alt:
            res = dict(res, value=alt, note=f'{res.get('note') or ''} (as MM/YY)'.strip())
    return res

raise RuntimeError("Original source fixture must never execute")
