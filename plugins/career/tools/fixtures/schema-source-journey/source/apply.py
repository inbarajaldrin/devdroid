raise AssertionError("SCHEMA_JOURNEY_SOURCE_MUST_NOT_EXECUTE")

GH_API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job}?questions=true"

GH_KIND = {"input_text": "text", "textarea": "textarea", "input_file": "file",
           "multi_value_single_select": "combobox", "single_select": "combobox", "boolean": "combobox",
           "multi_value_multi_select": "combobox", "multi_select": "combobox"}

GH_SKIP = {"resume_text", "cover_letter_text"}          # the "Enter manually" textarea behind each file field

GH_EEO_LABEL = {"gender": "Gender", "race": "Race", "veteran_status": "Veteran Status",
                "disability_status": "Disability Status", "hispanic_ethnicity": "Are you Hispanic/Latino?"}

OPTION_KINDS = {"yesno", "select", "radio", "combobox", "checkbox_group"}

def norm(s) -> str:
    """Lowercase, straight quotes, punctuation to spaces — for comparing labels and option text."""
    s = str(s or "").replace("\u00a0", " ").replace("’", "'").replace("“", '"').replace("”", '"').lower()
    s = re.sub(r"\(required\)|\(optional\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def norm_label(s) -> str:
    s = str(s or "").replace("\u00a0", " ").lower()
    s = re.sub(r"\(required\)|\(optional\)|\*", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def greenhouse_board_for(company: str | None, path: Path = COMPANIES_PATH) -> str | None:
    """The Greenhouse board token companies.yml records for a company (for custom-domain ?gh_jid= URLs)."""
    if not company or not path.is_file():
        return None
    import yaml
    for c in (yaml.safe_load(path.read_text()) or {}).get("companies") or []:
        if norm(c.get("name")) == norm(company) and c.get("ats") == "greenhouse" and c.get("board"):
            return str(c["board"])
    return None

def parse_greenhouse(url: str, board: str | None = None) -> tuple[str, str] | None:
    """(board token, job id) from a Greenhouse job URL; ?gh_jid= custom-domain URLs need `board`."""
    from urllib.parse import parse_qs, urlparse
    try:
        u = urlparse(url or "")
    except ValueError:
        return None
    q = parse_qs(u.query)
    if re.search(r"(^|\.)greenhouse\.io$", u.hostname or "", re.I):
        m = re.search(r"/([^/]+)/jobs/(\d+)", u.path)
        if m:
            return m.group(1), m.group(2)
        if q.get("for") and q.get("token"):                      # boards.greenhouse.io/embed/job_app?for=<board>&token=<id>
            return q["for"][0], q["token"][0]
        return None
    if board and q.get("gh_jid") and q["gh_jid"][0].isdigit():
        return board, q["gh_jid"][0]
    return None

def fetch_greenhouse_schema(token: str, job_id: str, timeout: float = 8.0) -> dict | None:
    """The job JSON with `questions` (+ `compliance`, `demographic_questions`), or None on any failure."""
    import urllib.error
    import urllib.request
    from urllib.parse import quote
    req = urllib.request.Request(GH_API.format(token=quote(token), job=quote(job_id)),
                                 headers={"Accept": "application/json", "User-Agent": "career-harness/apply.py"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    return data if isinstance(data, dict) and data.get("questions") else None

def greenhouse_fields(data: dict) -> list[dict]:
    """The API schema as page-shaped fields (key = DOM id, label, kind, required, options[{label}])."""
    out: list[dict] = []

    def add(name, label, ftype, required, values):
        if not name or name in GH_SKIP or ftype == "input_hidden" or any(f["key"] == name for f in out):
            return
        kind = GH_KIND.get(ftype or "", "text")
        if kind == "text" and name == "email":
            kind = "email"
        elif kind == "text" and name == "phone":
            kind = "tel"
        opts = [{"label": str(v).strip(), "selector": None, "nth": None} for v in values if str(v).strip()]
        if ftype == "boolean" and not opts:
            opts = [{"label": "Yes", "selector": None, "nth": None}, {"label": "No", "selector": None, "nth": None}]
        out.append({"key": name, "label": re.sub(r"\s*\*+\s*$", "", label or "").strip(), "kind": kind,
                    "required": bool(required), "selector": "#" + name, "options": opts, "value": "",
                    "section": "", "options_source": "api" if opts else None, "multi": "multi" in (ftype or "")})

    for q in data.get("questions") or []:
        for f in q.get("fields") or []:
            add(f.get("name"), q.get("label"), f.get("type"), q.get("required"),
                [v.get("label") for v in f.get("values") or []])
    for block in data.get("compliance") or []:
        for q in block.get("questions") or []:
            for f in q.get("fields") or []:
                add(f.get("name"), GH_EEO_LABEL.get(f.get("name"), q.get("label")), f.get("type"), q.get("required"),
                    [v.get("label") for v in f.get("values") or []])
    dq = data.get("demographic_questions") or {}
    for q in (dq.get("questions") if isinstance(dq, dict) else dq) or []:
        add(f"demographic_{q.get('id')}", q.get("label"), "multi_value_single_select", q.get("required"),
            [a.get("label") for a in q.get("answer_options") or []])
    return out

def merge_greenhouse_fields(page_fields: list[dict], gh: list[dict]) -> dict:
    """Fill the page's fields from the API (matched by DOM id, then label): options where the page has none,
    required where the API says so. Page values, selectors and labels stay. Returns what was merged."""
    by_key = {g["key"]: g for g in gh}
    by_label = {norm_label(g["label"]): g for g in gh if g["label"]}
    used, n_opts = set(), 0
    for f in page_fields:
        g = by_key.get(f.get("key")) or by_label.get(norm_label(f.get("label")))
        if not g:
            continue
        used.add(g["key"])
        f["required"] = bool(f.get("required")) or g["required"]
        if not f.get("label"):
            f["label"] = g["label"]
        if not f.get("options") and g["options"] and f.get("kind") in OPTION_KINDS:
            f["options"] = [dict(o) for o in g["options"]]
            f["options_source"] = "api"
            n_opts += 1
    return {"matched": len(used), "options_from_api": n_opts,
            "api_only": [g["label"] or g["key"] for g in gh if g["key"] not in used]}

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

ASHBY_GRAPHQL = "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPosting"

ASHBY_QUERY = ("query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) { jobPosting("
               "organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) { id title "
               "applicationForm { id sections { title fieldEntries { ... on FormFieldEntry { id field isRequired isHidden } } } } } }")

ASHBY_URL_RX = re.compile(r"https?://jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f]{8}-[0-9a-f-]{27})", re.I)

def fetch_ashby_form(url: str, timeout: float = 10.0) -> dict | None:
    """The posting's jobPosting JSON with applicationForm, or None on any failure."""
    import urllib.error
    import urllib.request
    m = ASHBY_URL_RX.match(url or "")
    if not m:
        return None
    body = json.dumps({"operationName": "ApiJobPosting", "query": ASHBY_QUERY,
                       "variables": {"organizationHostedJobsPageName": m.group(1), "jobPostingId": m.group(2)}}).encode()
    req = urllib.request.Request(ASHBY_GRAPHQL, data=body, headers={"Content-Type": "application/json",
                                                                    "User-Agent": "career-harness/apply.py"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    jp = ((data if isinstance(data, dict) else {}).get("data") or {}).get("jobPosting")
    return jp if isinstance(jp, dict) and jp.get("applicationForm") else None

def ashby_fields(job: dict) -> list[dict]:
    """The definition as page-shaped fields (key = data-field-path, label, required, options[{label}])."""
    out = []
    for sec in (job.get("applicationForm") or {}).get("sections") or []:
        for e in sec.get("fieldEntries") or []:
            fd = e.get("field") or {}
            if e.get("isHidden") or not fd.get("path"):
                continue
            out.append({"key": fd["path"], "label": re.sub(r"\s+", " ", fd.get("title") or "").strip(), "type": fd.get("type"),
                        "required": bool(e.get("isRequired")), "value": "", "section": "", "selector": None,
                        "options": [{"label": str(v.get("label")).strip(), "selector": None, "nth": None}
                                    for v in fd.get("selectableValues") or [] if v.get("label")]})
    return out

def ashby_prefill(page_fields: list[dict], url: str) -> str:
    """Merge the definition into the page read: required flags, and a row for any field the page reader did not see
    (kind "unknown": it cannot be filled, so it stops the application). Returns a one-line note for the log."""
    job = fetch_ashby_form(url)
    if not job:
        return "ashby form definition: unavailable; the page read stands (submit will refuse until it can be read)"
    by_key = {f.get("key"): f for f in page_fields}
    defined = ashby_fields(job)
    added = []
    for d in defined:
        f = by_key.get(d["key"])
        if f:
            f["required"] = bool(f.get("required")) or d["required"]
            f["label"] = f.get("label") or d["label"]
            f["ats_type"] = d.get("type")           # "Date": a date picker the page reads as a text box
        else:
            page_fields.append({**d, "kind": "unknown"})
            added.append(d["label"])
    return (f"ashby form definition: {len(defined)} fields, {sum(1 for d in defined if d['required'])} required"
            + (f"; NOT on the page: {'; '.join(a[:60] for a in added)}" if added else ""))

def form_definition(rec: dict, fill: dict) -> list[dict] | None:
    """[{key, label, required}] for the fill's ATS; None for an ATS with no public definition (Workday, Meta, Amazon,
    LinkedIn), whose own steps refuse to advance. Raises DefinitionUnavailable when there is one and it cannot be read."""
    ats, url = fill.get("ats"), fill.get("url") or form_url(rec)
    if ats == "ashby":
        job = fetch_ashby_form(url) or fetch_ashby_form(form_url(rec))
        if not job:
            raise DefinitionUnavailable(f"Ashby's form definition could not be read for {url}")
        return ashby_fields(job)
    if ats == "greenhouse":
        ref = parse_greenhouse(url, greenhouse_board_for(rec.get("company"))) or \
            parse_greenhouse(rec.get("url"), greenhouse_board_for(rec.get("company")))
        data = fetch_greenhouse_schema(*ref) if ref else None
        if not data:
            raise DefinitionUnavailable(f"Greenhouse's question list could not be read for {url}")
        return greenhouse_fields(data)
    if ats == "lever":
        import apply_lever
        html = apply_lever.fetch_form(url)
        if not html:
            raise DefinitionUnavailable(f"Lever's form page could not be read for {url}")
        return [{"key": f["aid"], "label": f["label"], "required": f["required"]} for f in apply_lever.public_fields(html)]
    if ats == "workable":
        import workable_page
        sc = workable_page.shortcode(url)
        api = workable_page.api_fields(sc) if sc else None
        if api is None:
            raise DefinitionUnavailable(f"Workable's form could not be read for {url}")
        return [{"key": a["id"], "label": a.get("label") or a["id"], "required": a["required"]} for a in api]
    return None

def required_gaps(defined: list[dict], rows: list[dict]) -> list[str]:
    """One line per field the definition requires that the fill does not hold: no row for it, or a row not filled."""
    key = lambda k: re.sub(r"\[\]$", "", str(k or ""))
    by_key = {key(r.get("field_key")): r for r in rows if r.get("field_key")}
    by_label = {norm_label(r.get("label")): r for r in rows if r.get("label")}
    out = []
    for d in defined:
        if not d.get("required"):
            continue
        r = by_key.get(key(d.get("key"))) or by_label.get(norm_label(d.get("label")))
        if r is None:
            out.append(f"{d.get('label') or d.get('key')}: not in the fill")
        elif r.get("status") != "filled" or r.get("value") in (None, ""):
            out.append(f"{d.get('label') or d.get('key')}: {r.get('status') or 'not filled'}")
    return out

def definition_blockers(rec: dict, fill: dict) -> list[str]:
    """Why Submit must not be clicked, from the form's own definition. A definition that cannot be read refuses too."""
    try:
        defined = form_definition(rec, fill)
    except DefinitionUnavailable as e:
        return [f"{e}, so its required fields cannot be checked; try again when it is reachable"]
    if defined is None:
        return []
    return [f"required by the form, missing from the fill: {g}" for g in required_gaps(defined, fill.get("rows") or [])]

def as_date(value) -> str | None:
    """'January 2027 (any term …)' or '2027-01-15' or '01/15/2027' as MM/DD/YYYY (a month alone: its first day); None
    when the text names no date."""
    v = str(value or "")
    m = re.search(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", v)
    if m:
        return f"{int(m.group(2)):02d}/{int(m.group(3)):02d}/{m.group(1)}"
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b", v)
    if m:
        return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}"
    m = re.search(r"\b(" + "|".join(_MONTHS) + r")\s+(20\d\d)\b", v, re.I)
    if m:
        return f"{_MONTHS.index(m.group(1).lower()) + 1:02d}/01/{m.group(2)}"
    return None

def greenhouse_api_misses(fields: list[dict], rows: list[dict]) -> list[dict]:
    """Fields whose options came from the API but contain no option for the planned answer — re-read on the page."""
    by_key = {f.get("key"): f for f in fields}
    return [by_key[r["field_key"]] for r in rows
            if r.get("field_key") in by_key and by_key[r["field_key"]].get("options_source") == "api"
            and "no option matches" in (r.get("status") or "")]

def probe_options(b: Browser, fields: list[dict]) -> None:
    """Open each dropdown whose options load on click, read them, close it. Clicks only the dropdown input."""
    neutral = gesture_target([{"type": f["kind"], "selector": f.get("selector"), "field_key": f.get("key")} for f in fields])
    for f in fields:
        if f["kind"] != "combobox" or f.get("options") or not (f.get("selector") or "").startswith("#"):
            continue
        if re.search(r"location|city|school|university", f["label"], re.I):
            continue                              # search-as-you-type: options appear after typing
        try:
            opts = open_dropdown(b, f["selector"], neutral)
        except (BrowserError, Refused) as e:
            f["options_error"] = str(e)
            continue
        f["options"] = [{"label": o["text"], "selector": css_id(o["id"]) if o.get("id") else "[role=option]",
                         "nth": None if o.get("id") else o["nth"]} for o in opts]
    try:
        safe_click(b, neutral)                    # close the last menu
    except (BrowserError, Refused):
        pass

def form_url(rec: dict) -> str:
    """Where this record is applied to. A LinkedIn posting whose `posting.apply_url` points off LinkedIn (the
    "Apply on company website" target) is applied on that company site; any other record on its own `url`.
    A LinkedIn posting without such a link stays on LinkedIn: apply_linkedin.py fills Easy Apply when the page has it."""
    url = rec.get("url") or ""
    posting = rec.get("posting") or {}
    ext = (posting.get("apply_url") or "").strip()
    if detect_ats(url) == "linkedin" and ext.startswith("http") and detect_ats(ext) != "linkedin":
        return ext
    # An Indeed posting whose "Apply on company site" was resolved (apply_indeed.route_company_site) is applied there.
    if detect_ats(url) == "indeed" and ext.startswith("http") and detect_ats(ext) != "indeed":
        return ext
    # A Handshake listing whose employer form is elsewhere (posting.apply_url off Handshake): apply on the employer
    # page. Handshake-native applications (no off-Handshake link) stay on Handshake. (2026-11-01: Relling's Ashby form.)
    if "joinhandshake.com" in url and ext.startswith("http") and "joinhandshake.com" not in ext:
        return ext
    # A company page whose form lives on Lever or Workable (posting.apply_ats names it): apply on the ATS page.
    if detect_ats(url) == "other" and ext.startswith("http") and detect_ats(ext) in ("lever", "workable") \
            and posting.get("apply_ats") == detect_ats(ext):
        return ext
    return url
