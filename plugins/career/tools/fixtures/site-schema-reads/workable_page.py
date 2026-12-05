raise AssertionError("SOURCE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE")

API = "https://apply.workable.com/api/v1/jobs/{sc}/form"

def api_fields(sc: str, timeout: float = 8.0, data: list | None = None) -> list[dict] | None:
    """The public form schema flattened: [{id, label, required, type, section, options, group}], or None."""
    if data is None:
        req = urllib.request.Request(API.format(sc=sc), headers={"Accept": "application/json", "User-Agent": "career-harness/apply_workable.py"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            return None
    out = []
    for sec in data or []:
        for f in sec.get("fields") or []:
            opts = [str(o.get("name") or o.get("label") or o.get("body") or o.get("value") or "").strip()
                    for o in (f.get("options") or f.get("choices") or []) if isinstance(o, dict)]
            if f.get("type") == "boolean" and not opts:
                opts = ["Yes", "No"]
            out.append({"id": f.get("id"), "label": (f.get("label") or "").strip(), "required": bool(f.get("required")),
                        "type": f.get("type"), "section": sec.get("name") or "", "options": [o for o in opts if o],
                        "group": [g.get("id") for g in f.get("fields") or []] if f.get("type") == "group" else None})
    return out
