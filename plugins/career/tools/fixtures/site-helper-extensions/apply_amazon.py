raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import re
import apply as A
import custom_apply as C
SPECS = [(r'^city$', 'location.city', None), (C.COMPLETED_LEVEL_RX, '@completed', 'degree only')]


def spec_for(label):
    normalized = A.norm_label(label)
    return next(((key, note) for pattern, key, note in SPECS if re.search(pattern, normalized)), None)
