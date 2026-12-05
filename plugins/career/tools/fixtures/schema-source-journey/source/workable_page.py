raise AssertionError("SCHEMA_JOURNEY_SOURCE_MUST_NOT_EXECUTE")

API = "https://apply.workable.com/api/v1/jobs/{sc}/form"

def shortcode(url: str) -> str | None:
    """apply.workable.com/j/<sc>, …/<account>/j/<sc>[/apply], <account>.workable.com/j/<sc> → <sc>."""
    m = re.search(r"workable\.com/(?:[^/?#]+/)?j/([0-9A-F]{6,12})\b", url or "", re.I)
    return m.group(1).upper() if m else None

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

WORKABLE_JS = r"""
const ROOT = () => document.querySelector('form[data-ui="application-form"]');
const AID = el => (el && (el.getAttribute('name') || el.getAttribute('data-ui'))) || null;
// never fields: the resume import ("Autofill application"), the phone country list, the cookie dialog
const SKIP = el => !!(el.closest('[data-ui="autofill-button"]') || el.closest('[id$="__country-selector"]') ||
  el.closest('[data-ui="cookie-consent"]') || (el.getAttribute('type') || '').toLowerCase() === 'file');
"""
