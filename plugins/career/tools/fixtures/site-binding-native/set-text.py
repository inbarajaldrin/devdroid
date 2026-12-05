# Static source operation evidence; never execute this module.
raise RuntimeError("Original function must never execute")

@guarded
def set_text(p: Page, f: dict, value: str, only_if_empty: bool=False) -> tuple[bool, str]:
    ref = f['refs'].get('input')
    if not ref:
        return (False, 'no input in the field')
    if only_if_empty and (f.get('value') or '').strip():
        return (True, 'left the value already there')
    r = p.fill(ref, str(value))
    if r.get('verified'):
        return (True, 'filled')
    got = (p.read(f) or {}).get('value', '')
    return (got.strip() == str(value).strip(), 'filled' if got.strip() == str(value).strip() else f'field shows {got!r}')
