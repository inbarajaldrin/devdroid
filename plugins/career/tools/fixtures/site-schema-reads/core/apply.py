raise AssertionError("CORE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE")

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

def ashby_prefill(page_fields: list[dict], url: str) -> str:
    """Merge the definition into the page read: required flags, and a row for any field the page reader did not see
    (kind "unknown": it cannot be filled, so it stops the application). Returns a one-line note for the log."""
    job = fetch_ashby_form(url)
    if not job:
        return 'ashby form definition: unavailable; the page read stands (submit will refuse until it can be read)'
    by_key = {f.get('key'): f for f in page_fields}
    defined = ashby_fields(job)
    added = []
    for d in defined:
        f = by_key.get(d['key'])
        if f:
            f['required'] = bool(f.get('required')) or d['required']
            f['label'] = f.get('label') or d['label']
            f['ats_type'] = d.get('type')
        else:
            page_fields.append({**d, 'kind': 'unknown'})
            added.append(d['label'])
    return f'ashby form definition: {len(defined)} fields, {sum((1 for d in defined if d['required']))} required' + (f'; NOT on the page: {'; '.join((a[:60] for a in added))}' if added else '')
