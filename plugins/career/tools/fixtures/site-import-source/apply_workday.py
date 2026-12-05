"""Pure site-parser fixture input."""
import re
from urllib.parse import unquote, urlparse
def tenant_info(url: str) -> dict:
    """…myworkdayjobs.com/en-US/<site>/job/<location>/<slug>_<jobid> → tenant, site, careers URL, job id."""
    u = urlparse(url)
    host = (u.hostname or '').lower()
    tenant = host.split('.')[0] if host else ''
    segs = [unquote(s) for s in u.path.split('/') if s]
    rest = [s for s in segs if not re.fullmatch('[a-z]{2}-[A-Z]{2}', s)]
    site = rest[0] if rest and rest[0] not in ('job', 'wday') else ''
    job_id = ''
    if 'job' in segs:
        for seg in segs[segs.index('job') + 1:]:
            m = re.search('_([A-Za-z0-9.-]+)$', seg)
            if m:
                job_id = m.group(1)
    careers = f'https://{host}/{site}' if host and site else f'https://{host}' if host else ''
    return {'host': host, 'tenant': tenant, 'site': site, 'careers_url': careers, 'job_id': job_id, 'session': f'workday-{tenant}' if tenant else 'workday'}
def is_workday(url: str) -> bool:
    u = (url or '').lower()
    return 'myworkdayjobs.com' in u or 'myworkdaysite.com' in u
