"""Pure site-parser fixture input."""
import re
from urllib.parse import unquote, urlparse
def parse_greenhouse(url: str, board: str | None=None) -> tuple[str, str] | None:
    """(board token, job id) from a Greenhouse job URL; ?gh_jid= custom-domain URLs need `board`."""
    from urllib.parse import parse_qs, urlparse
    try:
        u = urlparse(url or '')
    except ValueError:
        return None
    q = parse_qs(u.query)
    if re.search('(^|\\.)greenhouse\\.io$', u.hostname or '', re.I):
        m = re.search('/([^/]+)/jobs/(\\d+)', u.path)
        if m:
            return (m.group(1), m.group(2))
        if q.get('for') and q.get('token'):
            return (q['for'][0], q['token'][0])
        return None
    if board and q.get('gh_jid') and q['gh_jid'][0].isdigit():
        return (board, q['gh_jid'][0])
    return None
def ashby_fields(job: dict) -> list[dict]:
    """The definition as page-shaped fields (key = data-field-path, label, required, options[{label}])."""
    out = []
    for sec in (job.get('applicationForm') or {}).get('sections') or []:
        for e in sec.get('fieldEntries') or []:
            fd = e.get('field') or {}
            if e.get('isHidden') or not fd.get('path'):
                continue
            out.append({'key': fd['path'], 'label': re.sub('\\s+', ' ', fd.get('title') or '').strip(), 'type': fd.get('type'), 'required': bool(e.get('isRequired')), 'value': '', 'section': '', 'selector': None, 'options': [{'label': str(v.get('label')).strip(), 'selector': None, 'nth': None} for v in fd.get('selectableValues') or [] if v.get('label')]})
    return out
