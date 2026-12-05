raise AssertionError("SOURCE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE")

def application_url(url: str) -> str | None:
    """jobs.lever.co/<board>/<uuid>[/apply] (also jobs.eu.lever.co) → the /apply page."""
    m = re.search(r"https?://(jobs\.(?:eu\.)?lever\.co)/([^/?#]+)/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
                  url or "", re.I)
    return f"https://{m.group(1)}/{m.group(2)}/{m.group(3)}/apply" if m else None
