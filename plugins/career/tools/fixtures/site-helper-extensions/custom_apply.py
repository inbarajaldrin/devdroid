"""Synthetic aliases and literal regex/spec knowledge."""
raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import re
import apply
import answers_index as AI
A = apply
COMPLETED_LEVEL_RX = r'^completed education$'
LEVELS = [(1, 'high school'), (2, 'bachelor'), (3, 'master'), (4, 'doctor')]


def level_of(value):
    return next((level for level, pattern in reversed(LEVELS) if re.search(pattern, value, re.I)), None)


def spec_value(ctx, label, key=None, value=None, alternatives=None, source=None):
    answer = A.find_answer(ctx.get('answers'), label)
    if answer is not None:
        return {'value': answer, 'source': 'answers file', 'confirm': False}
    previous, meta = A.pget(ctx['profile'], key) if key else (None, {})
    return {'value': previous if value is None else value, 'alternatives': list(alternatives or []) + list(meta.get('alternatives') or []), 'source': source or key, 'profile_key': key, 'confirm': bool(meta.get('confirm'))}


def resolve_reuse(ctx):
    return AI.short_answers(ctx)
