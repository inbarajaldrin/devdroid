"""Captured source AST; never imported or executed."""
raise RuntimeError("ORIGINAL_BOOTSTRAP_MUST_NOT_EXECUTE")

OPEN_FORM = "() => { const b = [...document.querySelectorAll('button, a')].filter(VIS).find(x => /^apply for this job$/i.test(T(x)));\n  return b ? REF(b) : null; }"

class BambooPage(FP.FormPage):
    SITE_JS = BAMBOO_JS
    _opened = False

    def state(self) -> dict:
        st = self.ev(STATE)
        if st and (not st.get('on_form')) and (not self._opened) and self.ev(OPEN_FORM):
            self._opened = True
            open_form(self, st)
            st = self.ev(STATE)
        return st

    def form_text(self) -> dict:
        return self.ev("() => { const r = ROOT(); return { url: location.href, text: r ? (r.innerText || '') : '' }; }")

    def menu(self, menu_id: str) -> dict:
        return self.ev(MENU, menu_id)

    def menu_value(self, menu_id: str) -> str | None:
        return (self.ev(MENU_VALUE, menu_id) or {}).get('v')

@FP.guarded
def open_form(p: BambooPage, st: dict) -> str | None:
    """The posting page shows the form after "Apply for This Job" (text-pinned; never a submit)."""
    if st.get('on_form'):
        return None
    ref = p.ev(OPEN_FORM)
    if not ref:
        return 'no Apply for This Job button'
    p.click(ref)
    p.poll(lambda: p.state().get('on_form') or None, timeout=15)
    return 'opened the form (Apply for This Job)'
