def greenhouse_prefill(page_fields: list[dict], url: str, company: str | None, *more_urls: str) -> str:
    """API first: merge the public question schema into the page read. Returns a one-line note for the log.
    The form's own URL is tried first, then `more_urls` (the record's url): a LinkedIn record whose form is the
    Greenhouse embed (Waymo, 2026-12-05) has its board and job id only in the form URL."""
    board = greenhouse_board_for(company)
    ref = next((r for r in (parse_greenhouse(u, board) for u in (url, *more_urls) if u) if r), None)
    if not ref:
        return "greenhouse API: no board/job id in the URL — reading options from the page"
    data = fetch_greenhouse_schema(*ref)
    if not data:
        return f"greenhouse API: {ref[0]}/{ref[1]} unavailable — reading options from the page"
    st = merge_greenhouse_fields(page_fields, greenhouse_fields(data))
    extra = f"; API-only (not on the page): {', '.join(st['api_only'][:6])}" if st["api_only"] else ""
    return (f"greenhouse API {ref[0]}/{ref[1]}: {st['matched']} questions matched, "
            f"{st['options_from_api']} dropdowns' options from the API{extra}")
