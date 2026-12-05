raise AssertionError("SOURCE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE")

OPTION_KINDS = {"yesno", "select", "radio", "combobox", "checkbox_group"}

def norm_label(s) -> str:
    s = str(s or "").replace("\u00a0", " ").lower()
    s = re.sub(r"\(required\)|\(optional\)|\*", " ", s)
    return re.sub(r"\s+", " ", s).strip()

GH_API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job}?questions=true"

GH_KIND = {"input_text": "text", "textarea": "textarea", "input_file": "file",
           "multi_value_single_select": "combobox", "single_select": "combobox", "boolean": "combobox",
           "multi_value_multi_select": "combobox", "multi_select": "combobox"}

GH_SKIP = {"resume_text", "cover_letter_text"}

GH_EEO_LABEL = {"gender": "Gender", "race": "Race", "veteran_status": "Veteran Status",
                "disability_status": "Disability Status", "hispanic_ethnicity": "Are you Hispanic/Latino?"}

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
