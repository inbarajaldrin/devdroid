raise AssertionError("SCHEMA_POLICY_SOURCE_MUST_NOT_EXECUTE")

def greenhouse_board_for(company: str | None, path: Path=COMPANIES_PATH) -> str | None:
    """The Greenhouse board token companies.yml records for a company (for custom-domain ?gh_jid= URLs)."""
    if not company or not path.is_file():
        return None
    import yaml
    for c in (yaml.safe_load(path.read_text()) or {}).get('companies') or []:
        if norm(c.get('name')) == norm(company) and c.get('ats') == 'greenhouse' and c.get('board'):
            return str(c['board'])
    return None

def greenhouse_prefill(page_fields: list[dict], url: str, company: str | None) -> str:
    """API first: merge the public question schema into the page read. Returns a one-line note for the log."""
    ref = parse_greenhouse(url, greenhouse_board_for(company))
    if not ref:
        return 'greenhouse API: no board/job id in the URL — reading options from the page'
    data = fetch_greenhouse_schema(*ref)
    if not data:
        return f'greenhouse API: {ref[0]}/{ref[1]} unavailable — reading options from the page'
    st = merge_greenhouse_fields(page_fields, greenhouse_fields(data))
    extra = f'; API-only (not on the page): {', '.join(st['api_only'][:6])}' if st['api_only'] else ''
    return f"greenhouse API {ref[0]}/{ref[1]}: {st['matched']} questions matched, {st['options_from_api']} dropdowns' options from the API{extra}"

def form_definition(rec: dict, fill: dict) -> list[dict] | None:
    """[{key, label, required}] for the fill's ATS; None for an ATS with no public definition (Workday, Meta, Amazon,
    LinkedIn), whose own steps refuse to advance. Raises DefinitionUnavailable when there is one and it cannot be read."""
    ats, url = (fill.get('ats'), fill.get('url') or form_url(rec))
    if ats == 'ashby':
        job = fetch_ashby_form(url) or fetch_ashby_form(form_url(rec))
        if not job:
            raise DefinitionUnavailable(f"Ashby's form definition could not be read for {url}")
        return ashby_fields(job)
    if ats == 'greenhouse':
        ref = parse_greenhouse(url, greenhouse_board_for(rec.get('company'))) or parse_greenhouse(rec.get('url'), greenhouse_board_for(rec.get('company')))
        data = fetch_greenhouse_schema(*ref) if ref else None
        if not data:
            raise DefinitionUnavailable(f"Greenhouse's question list could not be read for {url}")
        return greenhouse_fields(data)
    if ats == 'lever':
        import apply_lever
        html = apply_lever.fetch_form(url)
        if not html:
            raise DefinitionUnavailable(f"Lever's form page could not be read for {url}")
        return [{'key': f['aid'], 'label': f['label'], 'required': f['required']} for f in apply_lever.public_fields(html)]
    if ats == 'workable':
        import workable_page
        sc = workable_page.shortcode(url)
        api = workable_page.api_fields(sc) if sc else None
        if api is None:
            raise DefinitionUnavailable(f"Workable's form could not be read for {url}")
        return [{'key': a['id'], 'label': a.get('label') or a['id'], 'required': a['required']} for a in api]
    return None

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

def definition_blockers(rec: dict, fill: dict) -> list[str]:
    """Why Submit must not be clicked, from the form's own definition. A definition that cannot be read refuses too."""
    try:
        defined = form_definition(rec, fill)
    except DefinitionUnavailable as e:
        return [f'{e}, so its required fields cannot be checked; try again when it is reachable']
    if defined is None:
        return []
    return [f'required by the form, missing from the fill: {g}' for g in required_gaps(defined, fill.get('rows') or [])]
