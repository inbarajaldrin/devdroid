"""Synthetic profile helpers; this module must never be imported."""
raise RuntimeError('ORIGINAL_FIXTURE_MUST_NOT_EXECUTE')
import re
import difflib

_MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')


def pnode(profile, key):
    current = profile
    for part in key.split('.'):
        if isinstance(current, list):
            current = current[int(part)]
        elif isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def pget(profile, key):
    node = pnode(profile, key)
    meta = {}
    if isinstance(node, dict) and 'value' in node:
        meta = {key: node[key] for key in ('alternatives', 'confirm', 'note') if key in node}
        node = node['value']
    return (str(node) if node is not None and not isinstance(node, (dict, list)) else None, meta)


def norm(value):
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower())).strip()


def norm_label(value):
    return re.sub(r'\s+', ' ', str(value or '').lower()).strip()


def find_answer(answers, label):
    for question, answer in (answers or {}).items():
        if difflib.SequenceMatcher(None, norm(question), norm(label)).ratio() >= .9:
            return answer
    return None


def as_date(value):
    match = re.search(r'\b(' + '|'.join(_MONTHS) + r')\s+(20\d\d)\b', str(value or ''), re.I)
    if match:
        return f'{_MONTHS.index(match.group(1).lower()) + 1:02d}/01/{match.group(2)}'
    return None


def split_choices(value):
    return [item.strip() for item in re.split(r'[;\n]', str(value or '')) if item.strip()]
