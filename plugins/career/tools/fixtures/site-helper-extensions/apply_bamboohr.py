raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import re
from datetime import date
import apply as A
import custom_apply as C


def date_available(ctx, field):
    if field['label'] != 'Date available':
        return C.resolve_reuse(ctx)
    value = A.pget(ctx['profile'], 'answers.start_availability')[0]
    return {'value': date(int(value), 1, 1).isoformat()}


def highest_finished(profile, items):
    done = [entry for entry in profile.get('education') or [] if not entry.get('in_progress')]
    best = max([C.level_of(str(entry.get('degree'))) or 0 for entry in done] or [0])
    return next((item for item in items if C.level_of(item) == best), None)
