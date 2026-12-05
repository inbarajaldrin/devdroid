import re

def norm_label(s) -> str:
    s = str(s or '').replace('\xa0', ' ').lower()
    s = re.sub('\\(required\\)|\\(optional\\)|\\*', ' ', s)
    return re.sub('\\s+', ' ', s).strip()

def detect_ats(url: str, dom_ats: str | None=None) -> str:
    u = (url or '').lower()
    if re.search('linkedin\\.com/jobs/', u):
        return 'linkedin'
    if re.search('(^|//|\\.)indeed\\.com/(viewjob|m/viewjob|rc/clk|applystart)|smartapply\\.indeed\\.com', u):
        return 'indeed'
    if 'ashbyhq.com' in u:
        return 'ashby'
    if 'greenhouse.io' in u or 'gh_jid=' in u:
        return 'greenhouse'
    if 'lever.co' in u:
        return 'lever'
    if re.search('(^|[/.])workable\\.com/', u):
        return 'workable'
    if re.search('//[a-z0-9-]+\\.jobtoolz\\.com/', u):
        return 'jobtoolz'
    if re.search('//(www\\.)?realhand\\.com/careers/', u):
        return 'realhand'
    if re.search('//[a-z0-9-]+\\.bamboohr\\.com/careers/', u):
        return 'bamboohr'
    if 'jobs.smartrecruiters.com/' in u:
        return 'smartrecruiters'
    if 'myworkdayjobs.com' in u or 'workday' in u:
        return 'workday'
    if 'metacareers.com' in u:
        return 'meta'
    if 'amazon.jobs' in u:
        return 'amazon'
    return dom_ats if dom_ats in ('ashby', 'greenhouse', 'lever', 'workday', 'workable') else 'other'

def form_url(rec: dict) -> str:
    """Where this record is applied to. A LinkedIn posting whose `posting.apply_url` points off LinkedIn (the
    "Apply on company website" target) is applied on that company site; any other record on its own `url`.
    A LinkedIn posting without such a link stays on LinkedIn: apply_linkedin.py fills Easy Apply when the page has it."""
    url = rec.get('url') or ''
    posting = rec.get('posting') or {}
    ext = (posting.get('apply_url') or '').strip()
    if detect_ats(url) == 'linkedin' and ext.startswith('http') and (detect_ats(ext) != 'linkedin'):
        return ext
    if detect_ats(url) == 'indeed' and ext.startswith('http') and (detect_ats(ext) != 'indeed'):
        return ext
    if 'joinhandshake.com' in url and ext.startswith('http') and ('joinhandshake.com' not in ext):
        return ext
    if detect_ats(url) == 'other' and ext.startswith('http') and (detect_ats(ext) in ('lever', 'workable')) and (posting.get('apply_ats') == detect_ats(ext)):
        return ext
    return url

def css_id(i: str) -> str:
    """'#<id>' as a valid CSS selector, escaped like CSS.escape: React ids such as ':r6:' (Ashby's Location options,
    Reliable Robotics 2026-11-17) are not valid bare."""
    out = []
    for k, ch in enumerate(str(i)):
        if ch.isdigit() and k == 0:
            out.append(f'\\3{ch} ')
        elif re.match('[A-Za-z0-9_\\-]', ch) or ord(ch) > 127:
            out.append(ch)
        else:
            out.append('\\' + ch)
    return '#' + ''.join(out)

def greenhouse_api_misses(fields: list[dict], rows: list[dict]) -> list[dict]:
    """Fields whose options came from the API but contain no option for the planned answer — re-read on the page."""
    by_key = {f.get('key'): f for f in fields}
    return [by_key[r['field_key']] for r in rows if r.get('field_key') in by_key and by_key[r['field_key']].get('options_source') == 'api' and ('no option matches' in (r.get('status') or ''))]

def required_gaps(defined: list[dict], rows: list[dict]) -> list[str]:
    """One line per field the definition requires that the fill does not hold: no row for it, or a row not filled."""
    key = lambda k: re.sub('\\[\\]$', '', str(k or ''))
    by_key = {key(r.get('field_key')): r for r in rows if r.get('field_key')}
    by_label = {norm_label(r.get('label')): r for r in rows if r.get('label')}
    out = []
    for d in defined:
        if not d.get('required'):
            continue
        r = by_key.get(key(d.get('key'))) or by_label.get(norm_label(d.get('label')))
        if r is None:
            out.append(f'{d.get('label') or d.get('key')}: not in the fill')
        elif r.get('status') != 'filled' or r.get('value') in (None, ''):
            out.append(f'{d.get('label') or d.get('key')}: {r.get('status') or 'not filled'}')
    return out

raise RuntimeError("Original source must never execute")

def apply_url(url: str) -> str:
    u = (url or '').split('#')[0]
    ats = detect_ats(u)
    if ats == 'ashby' and (not re.search('/application/?(\\?|$)', u)):
        base, _, q = u.partition('?')
        return base.rstrip('/') + '/application' + (f'?{q}' if q else '')
    if ats == 'lever' and (not re.search('/apply/?(\\?|$)', u)):
        return u.split('?')[0].rstrip('/') + '/apply'
    if ats == 'workday':
        return re.sub('(myworkday(?:jobs|site)\\.com)/[a-z]{2}-[A-Z]{2}/', '\\1/en-US/', u, count=1)
    return u
