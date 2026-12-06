"""Workday page driver on OpenCLI: every action is an `opencli --profile jobs browser --session <session> …` command.

Reading uses `browser eval` with read-only JavaScript (it changes nothing on the page). Writing uses only
OpenCLI's own commands: `click` (native CDP mouse events), `fill` (verified text set), `type`, `keys`, `check`,
`uncheck`, `upload` and `screenshot`. No Playwright, no CDP client of our own, no script that sets values.

The tab must be visible. OpenCLI clicks are native CDP mouse events, and Chrome drops them for a hidden tab
(a background bridge window gives document.visibilityState "hidden") while still reporting a hit. Checked on the
bridge 2026-10-20: background window → no events reached the page; foreground window → trusted pointer, mouse and
click events. Fixed at the source the same day: ext-bridge launches the bridge with
--disable-backgrounding-occluded-windows, so an occluded or off-screen window's tab stays "visible" and takes the
events. The adapter therefore opens a background window (the user's view is never taken) and still stops if the tab
reports hidden.

Each element is addressed the way OpenCLI takes it: a CSS selector plus `--nth` (its index in
querySelectorAll). The read-only JS returns that pair as `ref` = {sel, nth, facts}. `facts` feeds apply.py's
`is_submit_control` guard before every click.

Widget recipes, each followed by a read-back:
  text           fill <input>
  dropdown       click <button aria-haspopup=listbox> → read options → click <option> → read button text
  multiselect    click <searchBox> [→ type <query> → keys Enter] → read options → click <option> per cascade level → read chips
                 (a search with one hit: Workday makes the chip itself on Enter, no list — the chip is checked instead)
  add block      close any open list (it would swallow the click) → click <add-button> → wait for the new fields
  date           type <month-input> MM → type <day-input> DD → type <year-input> YYYY → keys Tab
  radio          check <input type=radio>
  checkbox       check / uncheck <input type=checkbox>
  file           click a neutral heading (user gesture) → upload <input type=file> <path>
                 (OpenCLI's upload touches the file input from script — the one untrusted event in a walk)
No case needed `eval` with a value setter; if one ever does, document it here and in apply_workday.md.
"""
from __future__ import annotations
raise RuntimeError('Original source fixture must never execute')
import json
import re
import time
from pathlib import Path
import apply as A
SUBMIT_WORD = re.compile('\\bsubmit\\b', re.I)
PLACEHOLDERS = {'', 'select one', '—', '--', 'no items.'}

class Refused(RuntimeError):
    """A click the harness never makes."""

class DriverError(RuntimeError):
    pass
PRELUDE = '\nconst T = el => (el ? (el.innerText || el.textContent || \'\') : \'\').replace(/\\s+/g, \' \').trim();\nconst VIS = el => { if (!el) return false; const r = el.getBoundingClientRect(), s = getComputedStyle(el);\n  return r.width > 0 && r.height > 0 && s.visibility !== \'hidden\' && s.display !== \'none\'; };\nconst ONSCREEN = el => { if (!VIS(el)) return false; const r = el.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; };\nconst FACTS = el => ({ tag: el.tagName.toLowerCase(), type: el.getAttribute(\'type\'), role: el.getAttribute(\'role\'),\n  in_form: !!el.closest(\'form\'), aria: el.getAttribute(\'aria-label\'), placeholder: el.getAttribute(\'placeholder\'),\n  text: T(el).slice(0, 160), value: (el.tagName === \'INPUT\' && /^(button|submit|reset)$/i.test(el.type)) ? el.value : null,\n  title: el.getAttribute(\'title\'), alt: el.getAttribute(\'alt\'), aid: el.getAttribute(\'data-automation-id\') });\nconst REF = el => {\n  if (!el) return null;\n  if (el.id) { const s = \'#\' + CSS.escape(el.id); if (document.querySelectorAll(s).length === 1) return { sel: s, nth: null, facts: FACTS(el) }; }\n  const aid = el.getAttribute(\'data-automation-id\');\n  const s = aid ? \'[data-automation-id="\' + aid + \'"]\' : el.tagName.toLowerCase();\n  const all = [...document.querySelectorAll(s)];\n  return { sel: s, nth: all.length > 1 ? all.indexOf(el) : null, facts: FACTS(el) };\n};\nconst CLEAN = s => (s || \'\').replace(/\\s+/g, \' \').replace(/\\s*\\*\\s*$/, \'\').replace(/\\s*\\(?required\\)?\\s*$/i, \'\').trim();\nconst LABEL_FOR = el => { if (!el || !el.id) return \'\'; const l = document.querySelector(\'label[for="\' + CSS.escape(el.id) + \'"]\'); return l ? T(l) : \'\'; };\nconst CHIP = c => { const k = c.cloneNode(true); k.querySelectorAll(\'button, [data-automation-id="DELETE_charm"]\').forEach(b => b.remove());\n  return (k.textContent || \'\').replace(/\\s+/g, \' \').trim(); };\nconst PLACE = new Set([\'\', \'select one\', \'—\', \'--\']);\nconst CONTAINERS = () => {\n  const out = [];\n  for (const f of document.querySelectorAll(\'[data-automation-id^="formField-"]\'))\n    if (!f.querySelector(\'[data-automation-id^="formField-"]\')) out.push(f);\n  for (const b of document.querySelectorAll(\'button[aria-haspopup="listbox"], input[type="radio"], textarea\')) {\n    if (out.some(x => x.contains(b))) continue;\n    let p = b.parentElement, c = null;\n    for (let d = 0; d < 8 && p; d++) { if (p.querySelector(\'label, legend\')) { c = p; break; } p = p.parentElement; }\n    if (c && !out.some(x => x.contains(c) || c.contains(x))) out.push(c);\n  }\n  return out;\n};\nconst FIELD = f => {\n  const q = s => f.querySelector(s), qa = s => [...f.querySelectorAll(s)];\n  const file = q(\'input[type="file"]\'), year = q(\'[data-automation-id="dateSectionYear-input"]\');\n  const search = q(\'[data-automation-id="searchBox"]\') || (q(\'[data-automation-id="multiselectInputContainer"]\') ? q(\'[data-automation-id="multiselectInputContainer"] input\') : null);\n  const radios = qa(\'input[type="radio"]\'), checks = qa(\'input[type="checkbox"]\');\n  const buttons = qa(\'button[aria-haspopup="listbox"]\'), ta = q(\'textarea\');\n  const inp = q(\'input[type="text"], input[type="email"], input[type="tel"], input[type="number"], input:not([type])\');\n  const o = { widget: \'unknown\', value: \'\', options: [], refs: {} };\n  if (file) {\n    o.widget = \'file\'; o.refs.file = REF(file);\n    // every uploaded file with its own trash control (NVIDIA: file-upload-item-name + delete-file "Delete <name>")\n    o.files = qa(\'[data-automation-id="file-upload-item"]\').map(it => {\n      const nm = it.querySelector(\'[data-automation-id="file-upload-item-name"]\'), del = it.querySelector(\'[data-automation-id="delete-file"]\');\n      return { name: nm ? T(nm) : T(it), del: del ? REF(del) : null }; });\n    o.value = o.files.length ? o.files.map(x => x.name).join(\', \') : [...(file.files || [])].map(x => x.name).join(\', \');\n  } else if (year) {\n    o.widget = \'date\';\n    const m = q(\'[data-automation-id="dateSectionMonth-input"]\'), d = q(\'[data-automation-id="dateSectionDay-input"]\');\n    o.refs = { month: REF(m), day: REF(d), year: REF(year) };\n    o.value = [m && m.value, d && d.value, year.value].filter(Boolean).join(\'/\');\n  } else if (search) {\n    o.widget = \'multiselect\'; o.refs.search = REF(search);\n    o.chips = qa(\'[data-automation-id="selectedItem"]\').map(CHIP).filter(Boolean);\n    o.value = o.chips.join(\', \');\n  } else if (radios.length) {\n    o.widget = \'radio\';\n    o.options = radios.map(r => ({ text: LABEL_FOR(r) || r.value, ref: REF(r), checked: r.checked }));\n    o.value = (o.options.find(x => x.checked) || {}).text || \'\';\n  } else if (checks.length > 1) {\n    o.widget = \'checkbox_group\';\n    o.options = checks.map(r => ({ text: LABEL_FOR(r), ref: REF(r), checked: r.checked }));\n    o.value = o.options.filter(x => x.checked).map(x => x.text).join(\'; \');\n  } else if (checks.length === 1) {\n    o.widget = \'checkbox\'; o.refs.box = REF(checks[0]);\n    o.options = [{ text: LABEL_FOR(checks[0]), ref: o.refs.box, checked: checks[0].checked }];\n    o.value = checks[0].checked ? (LABEL_FOR(checks[0]) || \'checked\') : \'\';\n  } else if (buttons.length) {\n    o.widget = \'dropdown\'; o.refs.button = REF(buttons[0]);\n    o.buttons = buttons.map(b => ({ ref: REF(b), text: T(b), empty: PLACE.has(T(b).toLowerCase()) }));\n    o.value = buttons.map(T).filter(t => !PLACE.has(t.toLowerCase())).join(\' > \');\n  } else if (ta) { o.widget = \'textarea\'; o.refs.input = REF(ta); o.value = ta.value; }\n  else if (inp) { o.widget = \'text\'; o.refs.input = REF(inp); o.value = inp.value; }\n  let label = \'\';\n  const leg = q(\'legend\');\n  if (leg && T(leg)) label = T(leg);\n  if (!label) { const main = ta || inp || buttons[0] || search; if (main && !(o.widget === \'checkbox\')) label = LABEL_FOR(main); }\n  if (!label) for (const l of qa(\'label\')) {\n    const fe = l.getAttribute(\'for\') && document.getElementById(l.getAttribute(\'for\'));\n    if (fe && (fe.type === \'radio\' || fe.type === \'checkbox\') && o.widget !== \'checkbox\') continue;\n    if (T(l)) { label = T(l); break; }\n  }\n  if (!label) label = f.getAttribute(\'aria-label\') || (buttons[0] && buttons[0].getAttribute(\'aria-label\')) || \'\';\n  o.required = !!(q(\'[aria-required="true"], abbr[title="required"], .requiredAsterisk\') || /\\*\\s*$/.test(label));\n  o.label = CLEAN(label).slice(0, 500);\n  return o;\n};\n'
STATE = '() => {\n  const q = s => document.querySelector(s);\n  const seen = new Set(), steps = [];\n  for (const li of document.querySelectorAll(\'[data-automation-id="progressBar"] > li, [data-automation-id^="progressBar"][data-automation-id$="Step"]\')) {\n    if (seen.has(li)) continue; seen.add(li);\n    const labels = [...li.querySelectorAll(\'label\')].map(T);\n    steps.push({ name: labels.length > 1 ? labels[labels.length - 1] : T(li), pos: labels[0] || \'\',\n                 active: li.getAttribute(\'data-automation-id\') === \'progressBarActiveStep\' });\n  }\n  const active = steps.find(s => s.active) || null;\n  const next = q(\'[data-automation-id="pageFooterNextButton"]\') || q(\'[data-automation-id="bottom-navigation-next-button"]\');\n  const glass = q(\'[data-automation-id="wd-popup-glass"]\');\n  const contApp = [...document.querySelectorAll(\'a, button\')].find(a => /^continue application$/i.test(T(a)));\n  const ref = s => { const e = q(s); return e && VIS(e) ? REF(e) : null; };\n  return {\n    url: location.href, title: document.title, visibility: document.visibilityState,\n    job_title: T(q(\'[data-automation-id="jobPostingHeader"], [data-automation-id="jobTitleHeading"]\')),\n    header_sign_in: !!q(\'[data-automation-id="utilityButtonSignIn"]\'),\n    sign_in_wall: !!(q(\'[data-automation-id="signInContent"]\') || q(\'[data-automation-id="SignInWithEmailButton"]\') ||\n                     q(\'[data-automation-id="signInSubmitButton"]\') || q(\'[data-automation-id="createAccountLink"]\') ||\n                     q(\'[data-automation-id="createAccountSubmitButton"]\')),\n    apply: ref(\'[data-automation-id="adventureButton"]\'),\n    apply_manually: ref(\'[data-automation-id="applyManually"]\'),\n    continue_application: contApp && VIS(contApp) ? REF(contApp) : null,\n    legal_notice_decline: ref(\'[data-automation-id="legalNoticeDeclineButton"]\'),\n    steps, step: active ? active.name : \'\', step_pos: active ? active.pos : \'\',\n    next: next && VIS(next) ? REF(next) : null, next_text: T(next),\n    errors: [...document.querySelectorAll(\'[data-automation-id="errorMessage"]\')].filter(VIS).map(T).filter(Boolean).slice(0, 10),\n    popup: glass && VIS(glass) ? { text: T(glass).slice(0, 300) } : null,\n    // Workday\'s own error page in place of a step\'s form (NVIDIA My Experience, 2026-11-02): the step\'s fields are gone\n    crashed: /something went wrong[\\s\\S]{0,120}refresh the page/i.test(T(document.body)),\n    loading: !!q(\'[data-automation-id="loadingSpinner"], .wd-LoadingIndicator, [aria-label="Loading"]\'),\n    form_fields: document.querySelectorAll(\'[data-automation-id^="formField-"]\').length,\n    neutral: REF(q(\'[data-automation-id="jobTitleHeading"], h2, h1, h3\')),\n  };\n}'
FIELDS = "() => {\n  const counts = {};\n  return CONTAINERS().map((f, key) => {\n    const aid = f.getAttribute('data-automation-id') || '';\n    const aidNth = counts[aid] = (counts[aid] === undefined ? 0 : counts[aid] + 1);\n    return Object.assign({ key, aid, aidNth, visible: VIS(f) }, FIELD(f));\n  }).filter(x => x.visible);\n}"
READ = "(arg) => {\n  const all = CONTAINERS();\n  let f = null;\n  if (arg.aid) f = all.filter(x => x.getAttribute('data-automation-id') === arg.aid)[arg.aidNth || 0];\n  else f = all[arg.key];\n  return f ? FIELD(f) : null;\n}"
CHIP_DELETES = '(arg) => {\n  const all = CONTAINERS();\n  const f = all.filter(x => x.getAttribute(\'data-automation-id\') === arg.aid)[arg.aidNth || 0];\n  if (!f) return [];\n  return [...f.querySelectorAll(\'[data-automation-id="selectedItem"]\')].map(c => {\n    const del = c.querySelector(\'[data-automation-id="DELETE_charm"]\') || c.parentElement.querySelector(\'[data-automation-id="DELETE_charm"]\');\n    return { text: CHIP(c), ref: del ? REF(del) : null };\n  });\n}'
OPTIONS = '() => {\n  const kinds = [\'[data-automation-id="promptLeafNode"]\', \'[data-automation-id="promptOption"]\', \'[data-automation-id="menuItem"]\', \'[role="option"]\'];\n  const best = new Map();\n  // Options live in an overlay that can run past the fold (NVIDIA\'s degree list: 16 rows, "PhD" the 9th), so VIS,\n  // not ONSCREEN, decides; OpenCLI\'s click scrolls the row into view. Chips already chosen in a multiselect render as\n  // [role=option] inside selectedItemList — they are not choices and are excluded (seen 2026-10-20: the degree read\n  // reported the field-of-study chips "Robotics Engineering" / "Aerospace" as its options).\n  kinds.forEach((sel, rank) => {\n    [...document.querySelectorAll(sel)].forEach((el, nth) => {\n      if (!VIS(el) || el.closest(\'[data-automation-id="selectedItemList"], [data-automation-id="selectedItem"]\')) return;\n      const text = T(el); if (!text || PLACE.has(text.toLowerCase()) || text === \'No Items.\') return;\n      const prev = best.get(text);\n      if (!prev || rank < prev.rank) best.set(text, { text, rank, top: el.getBoundingClientRect().top, ref: { sel, nth, facts: FACTS(el) } });\n    });\n  });\n  // "No Items." only says the list is empty (never clicked), so visible anywhere is enough; it can sit below the fold.\n  const noItems = [...document.querySelectorAll(\'div, span, p\')].some(e => VIS(e) && e.children.length === 0 && T(e) === \'No Items.\');\n  return { options: [...best.values()].sort((a, b) => a.top - b.top), no_items: noItems };\n}'
ADDS = '() => [...document.querySelectorAll(\'[data-automation-id="add-button"]\')].filter(VIS).map(el => {\n  let ctx = (el.getAttribute(\'aria-label\') || \'\').toLowerCase();\n  let p = el;\n  for (let d = 0; d < 10 && p && !ctx.replace(/^add\\s*/, \'\'); d++) {\n    const h = p.querySelector(\'h2, h3, h4, [data-automation-id="sectionLabel"], legend\');\n    if (h && T(h)) { ctx = T(h).toLowerCase(); break; }\n    const prev = p.previousElementSibling;\n    if (prev) { const ph = prev.matches(\'h2, h3, h4\') ? prev : prev.querySelector(\'h2, h3, h4\'); if (ph) { ctx = T(ph).toLowerCase(); break; } }\n    p = p.parentElement;\n  }\n  return { ctx, ref: REF(el) };\n})'
COUNT = '(aids) => Math.max(0, ...aids.map(a => document.querySelectorAll(\'[data-automation-id="\' + a + \'"]\').length))'
HEADING = '() => { const h = [...document.querySelectorAll(\'h3, h4, h5\')].find(e => VIS(e) && T(e) &&\n  !e.closest(\'a, button, [role="button"], [role="listbox"], [role="option"], [data-automation-id="wd-popup-glass"]\'));\n  return h ? REF(h) : null; }'
TEXT = "() => ({ url: location.href, title: document.title, text: document.body ? document.body.innerText : '' })"

def js(body: str, arg=None) -> str:
    """One read-only eval: PRELUDE + `body` (a JS function) applied to `arg`, result JSON-stringified."""
    return '(() => {' + PRELUDE + f'return JSON.stringify(({body})({json.dumps(arg)}));' + '})()'
APPLICATIONS = '() => {\n  const rows = [...document.querySelectorAll(\'[data-automation-id="taskListRow"]\')].map(tr => ({\n    title: T(tr.querySelector(\'[data-automation-id="applicationTitle"]\')),\n    href: (tr.querySelector(\'a[href]\') || {getAttribute: () => \'\'}).getAttribute(\'href\') || \'\',\n    cells: [...tr.querySelectorAll(\'td\')].map(T) }));\n  const nav = document.querySelector(\'[data-automation-id="pagination"]\');\n  const next = nav ? nav.querySelector(\'button[aria-label="Next"]:not([aria-disabled="true"])\') : null;\n  return { rows, next: next ? REF(next) : null, heading: !!document.querySelector(\'[data-automation-id="applicationsSectionHeading"]\') };\n}'

class Page:
    """One Workday tab = one OpenCLI session. `browser` is apply.Browser (or a test double with the same `run`)."""

    def __init__(self, browser, pause: float=0.35):
        self.b, self.pause = (browser, pause)
        self.actions: list[str] = []

    def ev(self, body: str, arg=None):
        d = self._run('eval', js(body, arg), timeout=60)
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except json.JSONDecodeError as e:
                raise DriverError(f'eval returned {d[:200]!r}') from e
        return d

    def state(self) -> dict:
        return self.ev(STATE)

    def fields(self) -> list[dict]:
        return self.ev(FIELDS) or []

    def read(self, f: dict) -> dict | None:
        return self.ev(READ, {'aid': f.get('aid'), 'aidNth': f.get('aidNth', 0), 'key': f.get('key')})

    def options(self) -> dict:
        return self.ev(OPTIONS) or {'options': [], 'no_items': False}

    def adds(self) -> list[dict]:
        return self.ev(ADDS) or []

    def count(self, aids: list[str]) -> int:
        return int(self.ev(COUNT, aids) or 0)

    def text(self) -> dict:
        return self.ev(TEXT)

    def _run(self, *args, timeout: int=90):
        try:
            return self.b.run(*args, timeout=timeout)
        except A.BrowserError as e:
            raise DriverError(str(e)) from e

    def _target(self, ref: dict) -> list[str]:
        return [ref['sel']] + (['--nth', str(ref['nth'])] if ref.get('nth') is not None else [])

    def guard(self, ref: dict, allow: re.Pattern | None=None) -> None:
        """Refuse Submit controls: apply.py's is_submit_control on the element's facts, plus the word Submit in any
        of its names. `allow` (an allow-listed automation id's text pattern) only lifts the 'Apply in a form' rule."""
        f = ref.get('facts') or {}
        names = ' | '.join((str(f.get(k) or '') for k in ('text', 'aria', 'value', 'title', 'alt', 'placeholder')))
        if SUBMIT_WORD.search(names):
            raise Refused(f'refused to click {ref['sel']} ({names[:60]!r}): it names Submit')
        if allow is not None and allow.match((f.get('text') or f.get('aria') or '').strip()):
            return
        if A.is_submit_control(f):
            raise Refused(f"refused to click {ref['sel']} ({names[:60]!r}): apply.py's submit guard")

    def click(self, ref: dict, allow: re.Pattern | None=None):
        self.guard(ref, allow)
        out = self._run('click', *self._target(ref))
        hit = out.get('hit') if isinstance(out, dict) else None
        self.actions.append(f'click {ref['sel']}#{ref.get('nth')} {(ref.get('facts') or {}).get('text', '')[:30]!r}' + (f' hit={hit}' if hit and hit != 'target' else ''))
        time.sleep(self.pause)
        return out

    def fill(self, ref: dict, text: str) -> dict:
        self.actions.append(f'fill {ref['sel']}#{ref.get('nth')}')
        out = self._run('fill', *self._target(ref), '--', text)
        return out if isinstance(out, dict) else {}

    def type(self, ref: dict, text: str):
        self.actions.append(f'type {ref['sel']}#{ref.get('nth')}')
        return self._run('type', *self._target(ref), '--', text)

    def keys(self, key: str):
        self.actions.append(f'keys {key}')
        out = self._run('keys', key)
        time.sleep(self.pause)
        return out

    def check(self, ref: dict, on: bool=True):
        self.guard(ref)
        self.actions.append(f'{('check' if on else 'uncheck')} {ref['sel']}#{ref.get('nth')}')
        return self._run('check' if on else 'uncheck', *self._target(ref))

    def upload(self, ref: dict, path: str):
        self.actions.append(f'upload {ref['sel']}#{ref.get('nth')}')
        return self._run('upload', *self._target(ref), '--', path, timeout=60)

    def screenshot(self, path: Path) -> str | None:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.b.run('screenshot', str(path), '--full-page', timeout=90)
            return A.rel_career(path)
        except Exception as e:
            print(f'screenshot failed ({path.name}): {e}')
            return None

    def poll(self, fn, timeout: float=8.0, interval: float=0.4):
        end = time.time() + timeout
        while True:
            try:
                v = fn()
            except (DriverError, A.BrowserError):
                v = None
            if v or time.time() >= end:
                return v
            time.sleep(interval)

    def close_lists(self):
        """Close any open option list. Escape goes to the focused element, so a list whose input has lost focus
        (the skills typeahead after the LinkedIn field was filled, NVIDIA 2026-10-20) stays open after it and would
        swallow the next click. Then a plain section heading is clicked: Workday closes the list on that click."""
        if not self.options().get('options'):
            return
        self.keys('Escape')
        if self.poll(lambda: not self.options().get('options'), timeout=1.5):
            return
        h = self.ev(HEADING)
        if h:
            self.click(h)
            self.poll(lambda: not self.options().get('options'), timeout=2)

def guarded(fn):
    import functools

    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except DriverError as e:
            return (False, f'OpenCLI error: {str(e)[:160]}')
    return wrap

def choose(texts: list[str], want: str, alternatives: list | None=None) -> int | None:
    return A.choose_option(texts, want, alternatives)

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

def _pick_from_open_list(p: Page, value: str, alternatives: list | None, strict: list[str] | None=None) -> tuple[str | None, list[str]]:
    """Wait for options, choose one (apply.py's chooser, or exact match against `strict`), click it. Returns (text, shown)."""
    got = p.poll(lambda: (lambda o: o if o.get('options') or o.get('no_items') else None)(p.options()), timeout=6)
    opts = (got or {}).get('options') or []
    texts = [o['text'] for o in opts]
    if strict is not None:
        low = [t.lower() for t in texts]
        idx = next((low.index(c.lower()) for c in strict if c.lower() in low), None)
    else:
        idx = choose(texts, value, alternatives)
    if idx is None:
        return (None, texts)
    p.click(opts[idx]['ref'])
    return (texts[idx], texts)

@guarded
def pick_dropdown(p: Page, f: dict, value: str, alternatives: list | None=None) -> tuple[bool, str]:
    cur = f.get('value') or ''
    if cur and choose([cur], value, alternatives) == 0:
        return (True, f'already set ({cur})')
    p.close_lists()
    p.click(f['refs']['button'])
    picked, shown = _pick_from_open_list(p, value, alternatives)
    if not picked:
        p.keys('Escape')
        return (False, f'no option matches {value!r}; list has {shown[:12]}')
    now = p.poll(lambda: (p.read(f) or {}).get('value') == picked or None, timeout=4)
    return (True, f'selected {picked}') if now else (False, f'clicked {picked!r} but the field shows {(p.read(f) or {}).get('value')!r}')

@guarded
def pick_cascade(p: Page, f: dict, value: str, alternatives: list | None=None) -> tuple[bool, str]:
    """A field where each choice reveals the next dropdown (How Did You Hear on some tenants). Every level is chosen
    by value + alternatives; no level ever takes the first option by default."""
    chosen = []
    for _ in range(4):
        cur = p.read(f) or {}
        empty = next((b for b in cur.get('buttons') or [] if b.get('empty')), None)
        if not empty:
            break
        p.close_lists()
        p.click(empty['ref'])
        picked, shown = _pick_from_open_list(p, value, alternatives)
        if not picked:
            p.keys('Escape')
            return (False, f'level {len(chosen) + 1}: no option matches {value!r} or its alternatives; list has {shown[:12]}')
        chosen.append(picked)
    if not chosen:
        cur = (p.read(f) or {}).get('value', '')
        return (bool(cur) and choose([cur.split(' > ')[-1]], value, alternatives) == 0, f'already set ({cur})')
    return (True, ' > '.join(chosen))

def chips_of(f: dict | None) -> list[str]:
    """The chips a multiselect holds. FIELD reports them as a list; the joined `value` is the fallback (a chip's own
    text can contain ", ", e.g. "Aerospace, Aeronautical and Astronautical Engineering")."""
    f = f or {}
    if isinstance(f.get('chips'), list):
        return [c for c in f['chips'] if c]
    return [c for c in (f.get('value') or '').split(', ') if c]

def _accepts(chip: str, want: str, alternatives: list | None, strict: list[str] | None) -> bool:
    if strict is not None:
        return chip.lower() in [c.lower() for c in strict]
    return choose([chip], want, alternatives) == 0

def _after_search(p: Page, f: dict, before: int, timeout: float=6) -> dict | None:
    """After typing a search and pressing Enter: a result list, "No Items.", or a chip Workday chose by itself.
    Workday selects the only search hit on Enter and never shows a list (seen live 2026-10-20 on NVIDIA's Field of
    Study: "robotics" → chip "Robotics Engineering", "aerospace" → chip "Aerospace"), so waiting for options alone
    reports "no options appeared" for a field that was just filled."""

    def look():
        c = chips_of(p.read(f))
        if len(c) > before:
            return {'auto': c[before:]}
        o = p.options()
        return o if o.get('options') or o.get('no_items') else None
    return p.poll(look, timeout=timeout)

@guarded
def pick_multiselect(p: Page, f: dict, value: str, alternatives: list | None=None, query: str | None=None, strict: list[str] | None=None) -> tuple[bool, str]:
    """Typeahead / prompt list, possibly cascading ('A > B', or levels revealed one by one). `query` is typed first
    for search-only lists; `strict` = exact candidates only (schools, fields of study). A chip Workday picks by itself
    (the only search hit) counts only when it is one of the candidates; otherwise the row says which chip it holds."""
    have = chips_of(f)
    cur = ', '.join(have)
    levels = [s.strip() for s in str(value).split('>') if s.strip()]
    if have:
        if strict and any((_accepts(x, levels[-1], alternatives, strict) for x in have)) or (not strict and _accepts(have[-1], levels[-1], alternatives, None)):
            return (True, f'already set ({cur})')
        if strict:
            return (False, f'the field already holds {cur!r}; remove it in the tab or confirm it')
    before = len(have)
    p.close_lists()
    search = f['refs']['search']
    p.click(search)
    typed = None
    if query:
        typed = query
    elif not p.poll(lambda: p.options().get('options'), timeout=3):
        typed = levels[0]
    if typed:
        p.fill(search, '')
        p.type(search, typed)
        p.keys('Enter')
        got = _after_search(p, f, before)
        if got is None:
            p.keys('Escape')
            return (False, f'no options appeared for {typed!r}')
        if 'auto' in got:
            chip = got['auto'][-1]
            p.close_lists()
            if _accepts(chip, levels[-1], alternatives, strict):
                return (True, f"selected {chip} (Workday's only match for {typed!r})")
            return (False, f"Workday chose {chip!r} by itself (its only match for {typed!r}); it is not one of {(strict or [value])[:4]} — remove it in the tab, or add it to the profile's alternatives")
    path = []
    for depth in range(4):
        want = levels[min(depth, len(levels) - 1)]
        picked, shown = _pick_from_open_list(p, want, alternatives if depth >= len(levels) - 1 else None, strict)
        if not picked:
            p.keys('Escape')
            return (False, f'no option for {' > '.join(path + [want])}; list has {shown[:12]}' if shown else f'no options appeared for {query or want!r}')
        path.append(picked)
        chips = p.poll(lambda: chips_of(p.read(f)), timeout=2.5)
        if chips and len(chips) > before:
            p.close_lists()
            return (True, f'selected {' > '.join(path)}')
        if not p.options().get('options'):
            break
    p.close_lists()
    return (False, f'clicked {' > '.join(path)} but no selection appeared')

@guarded
def pick_radio(p: Page, f: dict, value: str, alternatives: list | None=None) -> tuple[bool, str]:
    texts = [o['text'] for o in f.get('options') or []]
    idx = choose(texts, value, alternatives)
    if idx is None:
        return (False, f'no option matches {value!r}; options {texts}')
    p.check(f['options'][idx]['ref'])
    now = (p.read(f) or {}).get('value')
    return (now == texts[idx], f'selected {texts[idx]}' if now == texts[idx] else f'field shows {now!r}')

@guarded
def set_checkbox(p: Page, f: dict, on: bool) -> tuple[bool, str]:
    ref = f['refs'].get('box') or (f.get('options') or [{}])[0].get('ref')
    if not ref:
        return (False, 'no checkbox')
    p.check(ref, on)
    now = bool((p.read(f) or {}).get('value'))
    return (now == on, ('checked' if on else 'unchecked') if now == on else 'state did not change')

@guarded
def check_in_group(p: Page, f: dict, value: str, alternatives: list | None=None) -> tuple[bool, str]:
    texts = [o['text'] for o in f.get('options') or []]
    idx = choose(texts, value, alternatives)
    if idx is None:
        return (False, f'no box labelled {value!r}; boxes {texts}')
    p.check(f['options'][idx]['ref'])
    now = (p.read(f) or {}).get('value') or ''
    return (texts[idx] in now, f'checked {texts[idx]}' if texts[idx] in now else f'field shows {now!r}')

def boxes_named(boxes: list[str], answer: str) -> list[int]:
    """The boxes a free-worded "select all that apply" answer names: "All three" / "all" → every box; otherwise every
    box whose words all appear in the answer ("Summer and Fall 2027" → "Summer 2027", "Fall 2027"; "Summer 2027 only"
    → "Summer 2027"). Words are compared whole, so "Fall" never matches "Fallback"."""
    a = (answer or '').strip().lower()
    if re.fullmatch('(all|all of (the|them)( above)?|all (two|three|four|five|of the above))\\.?', a):
        return list(range(len(boxes)))
    if ';' in a:
        named = {x.strip() for x in a.split(';') if x.strip()}
        exact = [i for i, b in enumerate(boxes) if b.strip().lower() in named]
        if exact:
            return exact
    words = set(re.findall('[a-z0-9]+', a))
    return [i for i, b in enumerate(boxes) if (bw := re.findall('[a-z0-9]+', b.lower())) and set(bw) <= words]

@guarded
def set_boxes(p: Page, f: dict, answer: str) -> tuple[bool, str]:
    """Tick exactly the boxes the answer names and untick the others (the answer lists all that apply)."""
    texts = [o['text'] for o in f.get('options') or []]
    want = boxes_named(texts, answer)
    if not want:
        return (False, f'the answer {answer!r} names none of the boxes {texts}')
    for i, o in enumerate(f['options']):
        if (i in want) != bool(o.get('checked')):
            p.check(o['ref'], i in want)
    now = (p.read(f) or {}).get('options') or []
    got = [i for i, o in enumerate(now) if o.get('checked')]
    names = '; '.join((texts[i] for i in want))
    return (got == want, f'checked {names}' if got == want else f'wanted {names}, the field shows {(p.read(f) or {}).get('value')!r}')

def _norm_date(s) -> str:
    return '/'.join((x.lstrip('0') or '0' for x in re.split('[/-]', str(s or '')) if x))

@guarded
def set_date(p: Page, f: dict, value: str) -> tuple[bool, str]:
    """'YYYY-MM', 'YYYY' or 'MM/DD/YYYY' into Workday's month / day / year sections."""
    v = str(value)
    if re.fullmatch('\\d{2}/\\d{2}/\\d{4}', v):
        m, d, y = v.split('/')
    else:
        parts = v.split('-')
        y, m, d = (parts[0], parts[1].zfill(2) if len(parts) > 1 else None, None)
    refs = f['refs']
    want = []
    for part, val in (('month', m), ('day', d), ('year', y)):
        if refs.get(part) and val:
            p.type(refs[part], val)
            want.append(val)
    p.keys('Tab')
    got = (p.read(f) or {}).get('value', '')
    return (_norm_date(got) == _norm_date('/'.join(want)), '/'.join(want) if _norm_date(got) == _norm_date('/'.join(want)) else f'typed {'/'.join(want)}, field shows {got!r}')

@guarded
def upload(p: Page, f: dict, path: str, neutral: dict | None) -> tuple[bool, str]:
    name = Path(path).name
    if name in (f.get('value') or ''):
        return (True, 'already uploaded')
    if neutral:
        p.click(neutral)
    r = p.upload(f['refs']['file'], path)
    ok = p.poll(lambda: name in ((p.read(f) or {}).get('value') or '') or None, timeout=15)
    if ok:
        return (True, 'uploaded (file name shown)')
    return (False, f'upload not confirmed (OpenCLI said {str(r)[:100]})')

@guarded
def replace_upload(p: Page, f: dict, path: str, neutral: dict | None, fresh: bool=False) -> tuple[bool, str]:
    """Make the upload list hold exactly one file, `path` under its own name: delete every other listed file with its
    own trash control (aria-label "Delete <that file name>", checked before the click), upload `path` if it is not
    there, then read back that exactly that one name is listed. Used when the submission file name changed after a
    draft was saved (user ruling 2026-10-20: no internal labels such as "(2-page)" in uploaded names).
    `fresh` also deletes a listed file that already has `path`'s name: a saved draft keeps the bytes of an earlier
    upload, so a CV rebuilt under the same submission name would otherwise never reach the form (2026-10-25)."""
    name = Path(path).name
    removed = []
    for _ in range(6):
        files = (p.read(f) or {}).get('files') or []
        other = next((x for x in files if x['name'] != name or fresh), None)
        if other is None:
            break
        ref = other.get('del')
        aria = ((ref or {}).get('facts') or {}).get('aria') or ''
        if not ref or aria.strip() != f'Delete {other['name']}':
            return (False, f"no trash control labelled 'Delete {other['name']}' (found {aria!r}); remove it in the tab")
        p.click(ref)
        gone = p.poll(lambda n=other['name'], k=len(files): (lambda fs: len(fs) < k and n not in [x['name'] for x in fs] or None)((p.read(f) or {}).get('files') or []), timeout=10)
        if not gone:
            return (False, f'clicked Delete on {other['name']!r} but it is still listed')
        removed.append(other['name'])
        if fresh and other['name'] == name:
            fresh = False
    names = [x['name'] for x in (p.read(f) or {}).get('files') or []]
    uploaded = name not in names
    if uploaded:
        if neutral:
            p.click(neutral)
        r = p.upload(f['refs']['file'], path)
        if not p.poll(lambda: name in [x['name'] for x in (p.read(f) or {}).get('files') or []] or None, timeout=20):
            return (False, f'upload of {name} not confirmed (OpenCLI said {str(r)[:100]})')
    names = [x['name'] for x in (p.read(f) or {}).get('files') or []]
    if names != [name]:
        return (False, f'the field lists {names}, expected exactly [{name!r}]')
    if removed:
        return (True, f'replaced {', '.join(removed)} with {name}; exactly one file listed')
    return (True, 'uploaded (file name shown)' if uploaded else 'already uploaded')

@guarded
def add_block(p: Page, keywords: list[str]) -> tuple[bool, str]:
    p.close_lists()
    for a in p.adds():
        if any((k in a['ctx'] for k in keywords)):
            p.click(a['ref'])
            return (True, a['ctx'])
    return (False, f'no Add button for {keywords[0]}')

def ensure_blocks(p: Page, anchors: list[str], needed: int, keywords: list[str]) -> tuple[int, str]:
    have = p.count(anchors)
    while have < needed:
        ok, why = add_block(p, keywords)
        if not ok:
            return (have, why)
        grown = p.poll(lambda h=have: p.count(anchors) > h or None, timeout=10)
        if not grown:
            return (p.count(anchors), 'Add did not create a block')
        have = p.count(anchors)
    return (have, 'ok')
SKILL_ALIASES = {'fusion 360': ['autodesk fusion 360', 'fusion360'], 'ros 2': ['ros', 'ros2', 'robot operating system', 'robot operating system (ros)'], 'nvidia isaac sim': ['isaac sim'], 'catia': ['catia v5', 'dassault catia'], 'siemens nx': ['nx', 'unigraphics'], 'c++': ['c++ programming language'], 'eagle': ['autodesk eagle']}

def skill_matches_any(chip: str, wanted: set[str]) -> bool:
    c = chip.lower().strip()
    base = c.split(' (')[0]
    for w in wanted:
        names = {w, *SKILL_ALIASES.get(w, [])}
        if c in names or base in names:
            return True
    return False

@guarded
def remove_chip(p: Page, f: dict, text: str) -> tuple[bool, str]:
    """Remove one chip from a multiselect by clicking its own delete control (DELETE_charm), then read back.
    Used when a saved Workday draft holds a value the sent CV no longer has (2026-11-01: MATLAB, 3D Printing and
    Soldering left in NVIDIA's skills from an earlier fill)."""
    for c in p.ev(CHIP_DELETES, {'aid': f.get('aid'), 'aidNth': f.get('aidNth', 0)}) or []:
        if c['text'].lower() == text.lower() and c.get('ref'):
            p.click(c['ref'])
            gone = p.poll(lambda: text.lower() not in [x.lower() for x in chips_of(p.read(f))] or None, timeout=4)
            return (bool(gone), 'removed' if gone else 'delete clicked but the chip is still there')
    return (False, 'no delete control found for that chip')

@guarded
def skill(p: Page, f: dict, name: str) -> tuple[bool, str]:
    """One skill chip: exact or 'name (…)' catalog match, or the typed text when the catalog has no items."""
    before = len(chips_of(f))
    sl = name.lower()
    if any((skill_matches_any(c, {sl}) for c in chips_of(f))):
        return (True, 'already set')
    p.close_lists()
    p.fill(f['refs']['search'], '')
    p.type(f['refs']['search'], name)
    p.keys('Enter')
    got = p.poll(lambda: (lambda o: o if o.get('options') or o.get('no_items') else None)(p.options()), timeout=8)
    how = None
    if got and got.get('options'):
        opts = got['options']
        pick = next((o for o in opts if o['text'].lower() == sl), None) or next((o for o in opts if o['text'].lower().startswith(sl + ' (')), None) or next((o for o in opts if skill_matches_any(o['text'], {sl})), None)
        if pick:
            p.click(pick['ref'])
            how = f'picked {pick['text']}'
    elif got and got.get('no_items'):
        p.keys('Enter')
        how = 'added as typed (the list has no catalog)'
    now = chips_of(p.read(f))
    if len(now) > before:
        p.close_lists()
        return (True, how or 'added')
    p.keys('Escape')
    p.close_lists()
    p.fill(f['refs']['search'], '')
    return (False, 'no exact catalog match — skipped' if got and got.get('options') else 'chip not added')
