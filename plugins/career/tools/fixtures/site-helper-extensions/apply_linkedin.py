raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import re
import apply as A
import custom_apply as C
SPECS = [(r'^city$', 'location.city'), (C.COMPLETED_LEVEL_RX, '@completed')]
JOB_START = re.compile(r'^company$')
SCHOOL_START = re.compile(r'^school$')
BLOCK_LABELS = {'job': re.compile(r'^(company|city|start date|end date)$'), 'school': re.compile(r'^(school|degree|field)$')}
END_DATE = re.compile(r'^end date$')
MONTHS = {month: index for index, month in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'), 1)}


def spec_for(label):
    return next((key for pattern, key in SPECS if re.search(pattern, A.norm_label(label))), None)


def block_of(ctx, field):
    block = None
    for other in ctx['step_fields']:
        label = A.norm_label(other['label'])
        if JOB_START.match(label):
            block = 'job'
        elif SCHOOL_START.match(label):
            block = 'school'
        elif block and not BLOCK_LABELS[block].match(label):
            block = None
        if other['fid'] == field['fid']:
            return block
    return None


def home_in(profile, value):
    value = A.norm(value)
    return any(value and value in A.norm(A.pget(profile, key)[0]) for key in ('location.address_line1', 'location.postal_code'))


def present_end(entry, field, label, current):
    if entry and current and END_DATE.match(label) and 'Present' in field['options']:
        return {'value': 'Present'}
    return None


def month_date(value):
    import apply as _A
    match = re.fullmatch(r'(20\d\d)-(\d{1,2})', str(value))
    return f'{int(match.group(2)):02d}/01/{match.group(1)}' if match else _A.as_date(value)


def block_value(ctx, field, block):
    entry = ctx['profile']['work_history' if block == 'job' else 'education'][0]
    return {'value': month_date(entry['start'])}


def days_to_start(profile):
    from datetime import date
    value = A.pget(profile, 'answers.start_availability')[0]
    match = re.search(r'([a-z]+) (\d{4})', value, re.I)
    return max(0, (date(int(match.group(2)), MONTHS[match.group(1).lower()], 1) - date.today()).days)


def _editor_title(ctx):
    return next((field['value'] for field in ctx['step_fields'] if A.norm_label(field['label']) in ('title', 'school')), '')


def education_entry(ctx):
    school = _editor_title(ctx)
    return next((entry for entry in ctx['profile']['education'] if entry['school'] == school), None)


def education_value(ctx, field, kind):
    entry = education_entry(ctx)
    return {'value': entry[kind]} if entry else {'needs': 'entry'}


def entry_description(ctx, title):
    return {'value': A.find_answer(ctx['answers'], 'Description (' + title + ')')}
