# Static source function evidence. Never import or execute.
raise RuntimeError("ORIGINAL_SOURCE_MUST_NOT_EXECUTE")
def deny_cookies(p: LeverPage, st: dict) -> str | None:
    """Click the cookie banner's Deny (optional cookies refused, as on Amazon). Text-pinned."""
    ref = st.get('cookie_deny')
    if not ref:
        return None
    if ((ref.get('facts') or {}).get('text') or '').strip().lower() != 'deny':
        return f'cookie banner button reads {(ref.get('facts') or {}).get('text')!r}, not Deny: left alone'
    p.click(ref)
    return 'cookie banner: Deny'
