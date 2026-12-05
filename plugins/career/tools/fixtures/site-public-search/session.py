"""Synthetic anonymous query normalization fixture; original module cannot execute."""
raise RuntimeError("ORIGINAL_SESSION_MUST_NOT_EXECUTE")
import json,re
import html as htmllib
from datetime import datetime,timezone
def clean(s):
    if s is None:
        return ''
    s = re.sub('<[^>]+>', ' ', str(s))
    return re.sub('\\s+', ' ', htmllib.unescape(s)).strip()

def to_date(v):
    if v is None or v == '':
        return ''
    if isinstance(v, (int, float)):
        secs = v / 1000 if v > 100000000000.0 else v
        return datetime.fromtimestamp(secs, tz=timezone.utc).strftime('%Y-%m-%d')
    m = re.match('(\\d{4}-\\d{2}-\\d{2})', str(v))
    return m.group(1) if m else str(v)

def norm(title='', url='', company='', location='', posted='', direct=''):
    return {'title': clean(title), 'url': url, 'company': clean(company), 'location': clean(location), 'posted': posted or '', 'direct': direct or ''}
UUID = re.compile('[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')

def company_name(c):
    c = clean(c)
    return 'Confidential (Indeed)' if UUID.fullmatch(c) else c
LINKEDIN_VIEW = 'https://www.linkedin.com/jobs/view/{}'
INDEED_VIEW = 'https://www.indeed.com/viewjob?jk={}'

def linkedin_canon(url):
    m = re.search('/jobs/view/(?:[^/?#]*-)?(\\d{6,})', url or '') or re.search('currentJobId=(\\d{6,})', url or '')
    return LINKEDIN_VIEW.format(m.group(1)) if m else (url or '').split('?')[0]
HEX_RUN = '0123456789abcdef' * 3

def is_decoy_jk(jk):
    jk = (jk or '').lower()
    return len(jk) == 16 and (jk in HEX_RUN or len(set(jk)) == 16)

def indeed_canon(url):
    m = re.search('[?&]jk=([0-9a-f]{16})', url or '')
    return INDEED_VIEW.format(m.group(1)) if m else url or ''
JOBSPY_CODE = '\nimport json, sys\nfrom jobspy import scrape_jobs\na = json.loads(sys.stdin.read())\ndf = scrape_jobs(site_name=[a["site"]], search_term=a["query"], location=a["location"] or None,\n                 results_wanted=a["results"], hours_old=a["hours_old"], country_indeed="USA",\n                 linkedin_fetch_description=a["description"], description_format="markdown", verbose=0)\nprint(df.to_json(orient="records", date_format="iso"))\n'

def normalize_jobspy(rows):
    out = []
    for r in rows:
        site, url = (r.get('site'), r.get('job_url') or '')
        url = linkedin_canon(url) if site == 'linkedin' else indeed_canon(url) if site == 'indeed' else url
        if site == 'indeed' and is_decoy_jk(url.rsplit('jk=', 1)[-1]):
            continue
        if r.get('title') and url:
            out.append(norm(r.get('title'), url, company_name(r.get('company')), r.get('location'), to_date(r.get('date_posted')), r.get('job_url_direct') or ''))
    return out
