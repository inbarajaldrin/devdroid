raise AssertionError("SOURCE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE")

def oneclick_url(url: str) -> str | None:
    """jobs.smartrecruiters.com/<Company>/<id>-<slug> → …/oneclick-ui/company/<Company>/publication/<uuid> (public API)."""
    m = re.search(r"jobs\.smartrecruiters\.com/oneclick-ui/company/[^/]+/publication/[0-9a-f-]{36}", url or "")
    if m:
        return "https://" + m.group(0)
    m = re.search(r"jobs\.smartrecruiters\.com/([^/?#]+)/(\d+)", url or "")
    if not m:
        return None
    req = urllib.request.Request(f"https://api.smartrecruiters.com/v1/companies/{m.group(1)}/postings/{m.group(2)}",
                                 headers={"User-Agent": "career-harness/apply_smartrecruiters.py"})
    with urllib.request.urlopen(req, timeout=15) as r:
        uuid = json.loads(r.read().decode()).get("uuid")
    return f"https://jobs.smartrecruiters.com/oneclick-ui/company/{m.group(1)}/publication/{uuid}" if uuid else None
