raise AssertionError("CORE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE")

def shortcode(url: str) -> str | None:
    """apply.workable.com/j/<sc>, …/<account>/j/<sc>[/apply], <account>.workable.com/j/<sc> → <sc>."""
    m = re.search('workable\\.com/(?:[^/?#]+/)?j/([0-9A-F]{6,12})\\b', url or '', re.I)
    return m.group(1).upper() if m else None
