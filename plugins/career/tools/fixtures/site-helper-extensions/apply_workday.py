raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import re
import difflib
from pathlib import Path
import apply as A
MONTHS = {month: index for index, month in enumerate(['january', 'february', 'march'], 1)}
AGO_RX = re.compile(r'\b\d+ minutes? ago\b', re.I)
SKILLS_PREVIEW = re.compile(r'^Skills\n(?:.*\n)?(MORE \(\d+\))$', re.M)
LABEL_EXTRA = [(r'^city$', 'location.city')]


def parse_month_year(value):
    match = re.match(r'([A-Za-z]+) (\d{4})', value)
    return f'{match.group(2)}-{MONTHS[match.group(1).lower()]:02d}' if match and match.group(1).lower() in MONTHS else None


def pval(profile, key):
    return A.pget(profile, key)


def education_entries(profile):
    entries = []
    for index, entry in enumerate(profile['education']):
        def get(key):
            return pval(profile, f'education.{index}.{key}')[0]
        entries.append({'school': get('school'), 'degree': get('degree')})
    return entries


def my_information_specs(profile, company, rules):
    def spec(key):
        value, meta = pval(profile, key)
        return {'key': key, 'value': value, 'confirm': bool(meta.get('confirm'))}
    return [spec('name.first_name'), spec('location.city')]


def resolve(label, widget, options, ctx, aid=None):
    answer = A.find_answer(ctx.get('answers'), label)
    if answer is not None:
        return {'value': answer}
    key = next((key for pattern, key in LABEL_EXTRA if re.search(pattern, label, re.I)), None)
    return {'value': pval(ctx['profile'], key)[0]} if key else {'needs': 'answer'}


def _profile():
    return Path('profile.yml').read_text()


def prefill_source(label, value, profile=None):
    profile = profile if profile is not None else _profile()
    return A.pget(profile, label)[0]


def shown(page, field, fallback):
    return page.read(field).get('value') or fallback


def answer(page, field, ctx, step):
    return page.fill(field, resolve(field['label'], field['widget'], [], ctx)['value'])


def canon_review(text, rows):
    lines = [line.strip() for line in AGO_RX.sub('', SKILLS_PREVIEW.sub('Skills\n\\1', text)).splitlines() if line.strip()]
    return [line for line in lines if not line.endswith(' successfully uploaded')]


def same_review(fill, text):
    return canon_review(Path(fill['file']).read_text(), []) == canon_review(text, [])


def review_diff(fill, text, directory):
    (directory / 'review.txt').write_text(text)
    return list(difflib.unified_diff(Path(fill['file']).read_text().splitlines(), text.splitlines()))
