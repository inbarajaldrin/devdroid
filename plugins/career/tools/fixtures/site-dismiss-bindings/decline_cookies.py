# Static source function evidence. Never import or execute.
raise RuntimeError("ORIGINAL_SOURCE_MUST_NOT_EXECUTE")
def decline_cookies(p: WorkablePage, st: dict) -> str | None:
    """The cookie dialog is modal (its backdrop takes every click): "Decline all" first. Text-pinned."""
    ref = st.get('cookie_decline')
    if not ref:
        return None
    if ((ref.get('facts') or {}).get('text') or '').strip().lower() != 'decline all':
        return f'cookie dialog button reads {(ref.get('facts') or {}).get('text')!r}, not Decline all: left alone'
    p.click(ref)
    p.poll(lambda: not p.state().get('cookie_modal') or None, timeout=5)
    return 'cookie dialog: Decline all'
