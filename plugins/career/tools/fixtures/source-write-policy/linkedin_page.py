from __future__ import annotations
raise RuntimeError("Original choice source must never execute")
import form_page as FP
@FP.guarded
def pick_typeahead(p: LinkedInPage, f: dict, value: str, alternatives: list | None=None, query: str | None=None) -> tuple[bool, str]:
    """A search-as-you-type input (role=combobox): fill the query, read the list, click the option whose whole name is
    one of the candidates (no partial matches: "Costa Mesa" is never "Mesa"), read the input back."""
    cands = [value] + list(alternatives or [])
    if f.get('value') and FP.exact_index([f['value']], cands) == 0:
        return (True, f'already set ({f['value']})')
    ref = f['refs'].get('input')
    if not ref:
        return (False, 'no input in the field')
    p.fill(ref, query or value)
    lst = p.poll(lambda: (lambda l: l if l.get('options') else None)(p.list_of(f)), timeout=6)
    if not lst and f['widget'] != 'typeahead':
        p.fill(ref, value)
        shown = (p.read(f) or {}).get('value') or ''
        ok = FP.same(shown, value)
        return (ok, f'typed {value!r} (no suggestion list)' if ok else f'typed {value!r}, the field shows {shown!r}')
    if not lst:
        return (False, f'no suggestions appeared for {query or value!r}')
    texts = [o['text'] for o in lst['options']]
    idx = FP.exact_index(texts, cands)
    if idx is None:
        return (False, f'no suggestion matches {cands[:3]}; the list shows {texts[:8]}')
    p.click(lst['options'][idx]['ref'])
    shown = (p.read(f) or {}).get('value') or ''
    ok = FP.same(shown, texts[idx])
    return (ok, f'picked {texts[idx]}' if ok else f'clicked {texts[idx]!r}, the field shows {shown!r}')
