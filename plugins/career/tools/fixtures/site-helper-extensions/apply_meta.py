raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import apply as A
import custom_apply as C


def spec_res(ctx, field, spec):
    if spec['key'] == '@location':
        city, code = (A.pget(ctx['profile'], 'location.' + key)[0] for key in ('city', 'state_code'))
        return C.spec_value(ctx, field['label'], 'location.display', value=f'{city}, {code}')
    return C.spec_value(ctx, field['label'], spec['key'])
