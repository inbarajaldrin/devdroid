raise AssertionError("SCHEMA_POLICY_SOURCE_MUST_NOT_EXECUTE")

def prepare(p, ctx: dict, st: dict) -> None:
    """The public form schema first (live runs fetch it; tests pass it in): its required flags win over the page's."""
    if ctx.get('api_fields') is None and ctx.get('live'):
        sc = WK.shortcode(st.get('url') or '')
        ctx['api_fields'] = WK.api_fields(sc) if sc else None
    ctx['api_required'] = {a['id'] for a in ctx.get('api_fields') or [] if a['required']}
