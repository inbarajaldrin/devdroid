# Frozen source fixture: AST input only; original module initialization must never run.
from __future__ import annotations

import argparse

import json

import os

import re

import sys

import tempfile

from pathlib import Path

def flat(text) -> str:
    return re.sub('\\s+', ' ', str(text or '')).strip()

REUSE_RATIO = 0.93

NO_REUSE_RX = re.compile('\\b(certify|agree|consent|terms|acknowledge|attest|signature|sign)\\b', re.I)

def mask_company(text: str, company: str | None) -> str:
    t = re.sub('\\s+', ' ', str(text or '')).strip().lower().rstrip('*').strip()
    for name in sorted({(company or '').lower().strip(), (company or '').lower().split(' ')[0]}, key=len, reverse=True):
        if len(name) > 2:
            t = t.replace(name, '{company}')
    return t

def reuse(entries: list[dict], question: str, company: str | None=None, options: list[str] | None=None) -> dict | None:
    """The newest short answer he gave to this question (same words after masking the company, or 93 % alike).
    With `options`, only an answer that is one of them (or whose every ';'-part is) counts."""
    from difflib import SequenceMatcher
    key = mask_company(question, company)
    if not key or NO_REUSE_RX.search(key):
        return None
    opts = {flat(o).lower() for o in options or [] if flat(o)}
    for e in entries:
        if e['key'] != key and SequenceMatcher(None, e['key'], key).ratio() < REUSE_RATIO:
            continue
        if opts and (not all((flat(x).lower() in opts for x in str(e['answer']).split(';') if flat(x)))):
            continue
        return e
    return None

raise RuntimeError("Original source fixture must never execute")
