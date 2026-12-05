raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
from custom_apply import spec_value as value_for


def program(ctx, field):
    education = next((entry for entry in ctx['profile']['education'] if entry.get('in_progress')), None)
    if not education:
        return {'needs': 'education'}
    return value_for(ctx, field['label'], value=f"{education['school']}, {education['degree']} in {education['field']}")
