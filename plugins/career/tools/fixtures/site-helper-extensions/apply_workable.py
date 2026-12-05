raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import apply as A
import custom_apply as C


def phone_us(ctx, field):
    if not str(A.pget(ctx['profile'], 'contact.phone')[0] or '').startswith('+1'):
        return {'needs': 'country prefix'}
    if ctx['state']['phone_country'] != 'United States':
        return {'needs': 'picker country'}
    return C.spec_value(ctx, field['label'], 'contact.phone_national')
