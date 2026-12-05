# Source AST fixture only. Module execution is forbidden.
raise RuntimeError("Original source must never execute")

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
