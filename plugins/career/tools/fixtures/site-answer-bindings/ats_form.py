# Frozen source fixture: AST input only; original module initialization must never run.
from __future__ import annotations

import hashlib

import json

import random

import re

import time

from dataclasses import dataclass, field

from pathlib import Path

from typing import Callable

import apply as A

import ask as Q

import custom_apply as C

import form_page as FP

ADDRESS_SPECS = [('^(street )?address( line)? ?1$|^street( address)?$|^address line one$', 'location.address_line1'), ('^address( line)? ?2$|^apartment|\\bsuite\\b|^address line two$', '@blank:no second address line in the profile'), ('^(current )?city$|^city ?/ ?town$|^town ?/ ?city$', 'location.city'), ('^state$|^state ?/ ?province$|^province$|^state or province$|^state ?\\(us\\)$', 'location.state'), ('^(zip|postal)( ?code)?$|^zip ?/ ?postal code$|^postcode$', 'location.postal_code'), ('^country( of residence)?$', 'location.country'), ('^middle (name|initial)s?$', '@blank:no middle name in the profile (the name ruling: first Aldrin, last Inbaraj A)')]

SEASON_RX = re.compile('\\b(season|semester|term)\\b', re.I)

SEASON_VALUE = re.compile('\\b(spring|summer|fall|autumn|winter)\\b\\s*\\d{4}', re.I)

def spec_key(site: Site, f: dict) -> str | None:
    aid = f.get('aid') or ''
    for rx, key in site.specs:
        if aid and re.search(rx, aid):
            return key
    lab = A.norm_label(f['label'])
    return next((key for rx, key in ADDRESS_SPECS if re.search(rx, lab)), None)

def season_value(res: dict, label: str, widget: str) -> dict:
    """"Which season are you available?" asks for a term, not a date: use the profile's first alternative that names
    one ("Summer 2027" for "May 2027 (flexible)")."""
    if widget not in ('text', 'textarea') or res.get('profile_key') != 'answers.start_availability' or (not SEASON_RX.search(label)):
        return res
    if SEASON_VALUE.search(str(res.get('value') or '')):
        return res
    alt = next((a for a in res.get('alternatives') or [] if SEASON_VALUE.search(str(a))), None)
    if alt:
        res = dict(res, value=alt, note=f'the question asks for a season: alternative {alt!r} of answers.start_availability')
    return res

def decide(site: Site, ctx: dict, f: dict) -> dict:
    """{value, alternatives, source, …}, or {needs: why}, or {blank: why} (left empty on purpose)."""
    key = spec_key(site, f)
    if key and key.startswith('@blank'):
        ans = A.find_answer(ctx.get('answers'), f['label'])
        if ans is not None:
            return {'value': ans, 'alternatives': [], 'source': 'answers file', 'confirm': False}
        return {'blank': key.split(':', 1)[1] if ':' in key else 'left blank on purpose'}
    if key == '@city' and site.location_candidates:
        cands, query = site.location_candidates(ctx['profile'])
        res = C.spec_value(ctx, f['label'], 'location.display', value=cands[0] if cands else None, alternatives=cands[1:], source='profile: location.city + state + country')
        res.update(query=query, strict=True)
    elif key and (not key.startswith('@')):
        res = C.spec_value(ctx, f['label'], key)
    elif key and key in site.special:
        res = site.special[key](ctx, f)
    else:
        res = C.resolve_reuse(f['label'], f['widget'], [o['text'] for o in f.get('options') or []], ctx)
    if 'needs' in res or 'blank' in res:
        return res
    if res.get('value') in (None, ''):
        return {'needs': f'profile {res.get('profile_key')} is empty' if res.get('profile_key') else 'no source for this field'}
    return season_value(res, f['label'], f['widget'])

raise RuntimeError("Original source fixture must never execute")
