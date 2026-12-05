raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import re
import apply
import custom_apply
A = apply
C = custom_apply


def _line1(profile):
    line = A.pget(profile, 'location.address_line1')[0] or ''
    match = re.match(r'\s*(\d+[A-Za-z]?)\s+(.+)$', line)
    return (match.group(1), match.group(2).strip()) if match else (None, line or None)


def street(ctx, field):
    return C.spec_value(ctx, field['label'], 'location.address_line1', value=_line1(ctx['profile'])[1])


def house_number(ctx, field):
    return C.spec_value(ctx, field['label'], 'location.address_line1', value=_line1(ctx['profile'])[0])
