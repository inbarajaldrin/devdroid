raise RuntimeError("Inert source fixture must never execute")
# Reference: harness/tools/workday_page.py — the OpenCLI-only page driver this module extends: Page (guard, click, fill,
#   type, keys, check, upload, screenshot, poll), the {sel, nth, facts} element refs and the read-only eval pattern.
# Reference: live Meta Careers create_application page read through the jobs bridge 2026-10-24
#   (fixtures/meta/meta_application_signed_out.html): label-wrapped inputs with no ids, button[role=combobox] with an
#   aria-controls popover (search input + ul[role=listbox] li[role=option] with aria-selected), [role=radiogroup]
#   with aria-labelledby, div[role=radio] with aria-checked.
"""Label-based form driver on OpenCLI for company careers sites that are not an ATS (Meta, Amazon).

The site modules (meta_page.py, amazon_page.py) subclass FormPage and add their own ROOT_JS (the part of the page
that is the form) and STATE (sign-in wall, navigation, Submit control). Everything here is site-neutral:

Reading is one read-only `browser eval` (nothing on the page changes). Each field comes back as
  {fid, label, widget, value, options, refs, required, aid}
where `fid` = widget + label + occurrence is stable across re-reads, because these forms carry no ids and the
element indexes shift (Meta's file input disappears after an upload). Every write re-reads the field first.

Writing uses only OpenCLI's own commands, each followed by a read-back:
  text, textarea   fill <input> -- <text>             (OpenCLI verifies the value)
  select           select <select> <option text>
  combobox         click <button> → [fill <search> -- query] → read options → click <option> → read value
                   (closing an open list: click its button again; Escape can commit the highlighted option)
  radio            check <input type=radio>, or click a [role=radio] that is not checked
  checkbox         check / uncheck
  file             click a neutral heading (user gesture) → upload <input type=file> -- <path> → read the listed name
Every click goes through workday_page.Page.guard (apply.py's is_submit_control + the word Submit).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import apply as A
import workday_page as WP

Refused, DriverError, guarded = WP.Refused, WP.DriverError, WP.guarded

# ── read-only page JavaScript ────────────────────────────────────────
BASE = r"""
const T = el => (el ? (el.innerText || el.textContent || '') : '').replace(/\s+/g, ' ').trim();
const VIS = el => { if (!el) return false; const r = el.getBoundingClientRect(), s = getComputedStyle(el);
  return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
const FACTS = el => ({ tag: el.tagName.toLowerCase(), type: el.getAttribute('type'), role: el.getAttribute('role'),
  in_form: !!el.closest('form'), aria: el.getAttribute('aria-label'), placeholder: el.getAttribute('placeholder'),
  text: T(el).slice(0, 160), value: (el.tagName === 'INPUT' && /^(button|submit|reset)$/i.test(el.type)) ? el.value : null,
  title: el.getAttribute('title'), alt: el.getAttribute('alt'), aid: el.id || null });
const REF = el => {
  if (!el) return null;
  if (el.id) { const s = '#' + CSS.escape(el.id); if (document.querySelectorAll(s).length === 1) return { sel: s, nth: null, facts: FACTS(el) }; }
  const tag = el.tagName.toLowerCase(), role = el.getAttribute('role'), type = el.getAttribute('type');
  let s = role ? tag + '[role="' + role + '"]' : type ? tag + '[type="' + type + '"]' : tag;
  // a combobox's search box (aria-controls → its list) mounts and unmounts with the list: never count it, or the
  // index of every input after it shifts between the read and the write (Meta, 2026-10-24)
  if (tag === 'input' && !el.hasAttribute('aria-controls')) s += ':not([aria-controls])';
  const all = [...document.querySelectorAll(s)];
  return { sel: s, nth: all.length > 1 ? all.indexOf(el) : null, facts: FACTS(el) };
};
const SHOWN = el => { if (!el) return ''; const k = el.cloneNode(true); k.querySelectorAll('[aria-hidden="true"]').forEach(x => x.remove());
  return (k.textContent || '').replace(/\s+/g, ' ').trim(); };
// Indeed's labels end in an aria-hidden " *" and a visually hidden "required" ("Country * required", live 2026-11-17)
const CLEAN = s => (s || '').replace(/\s+/g, ' ').replace(/\s*\*\s*required\s*$/i, '').replace(/\s*\*\s*$/, '')
  .replace(/\s*\(required\)\s*$/i, '').replace(/\s*\(not required\)\s*$/i, '').trim();
const BYIDS = ids => (ids || '').split(/\s+/).map(i => document.getElementById(i)).filter(Boolean).map(T).join(' ');
const LABEL = el => {
  if (!el) return '';
  if (el.getAttribute('aria-labelledby')) { const t = BYIDS(el.getAttribute('aria-labelledby')); if (t) return t; }
  if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l && T(l)) return T(l); }
  const w = el.closest('label'); if (w && T(w)) return T(w);
  if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
  const fs = el.closest('fieldset'); if (fs && fs.querySelector('legend')) return T(fs.querySelector('legend'));
  return el.getAttribute('placeholder') || el.getAttribute('name') || '';
};
const REQ = (el, label) => !!(el && (el.required || el.getAttribute('aria-required') === 'true')) || /\*\s*$/.test(label || '') ||
  /\(required\)/i.test(label || '');
// A search box inside an open combobox popover is part of that combobox, not a field of its own.
const IN_POPOVER = el => { const c = el.getAttribute('aria-controls'); const lb = c && document.getElementById(c);
  return !!(lb && (lb.getAttribute('role') === 'listbox' || lb.querySelector('[role="listbox"]')) && el.getAttribute('role') !== 'combobox'); };
const OPT_TEXT = o => { const l = o.id && document.querySelector('label[for="' + CSS.escape(o.id) + '"]');
  return T(l || o.closest('label')) || o.getAttribute('aria-label') || o.value || ''; };
"""

# The longest text a box takes: its maxlength, else a "n/N" character counter drawn beside it (LinkedIn shows "71/20"
# in red and keeps the extra text, then refuses Next without a message; Akoncagua, 2026-11-14).
BASE += r"""
const MAXLEN = el => { if (el.maxLength > 0 && el.maxLength < 100000) return el.maxLength;
  for (let p = el.parentElement, i = 0; p && i < 3; p = p.parentElement, i++) {
    // "0/2,000" carries a thousands comma (LinkedIn's Description box, 2026-11-17: read as the title's 35/200 before)
    const c = [...p.querySelectorAll('*')].find(x => !x.children.length && /^\d[\d,]*\s*\/\s*\d[\d,]*$/.test(T(x)) && !/pages?/i.test(T(x.parentElement)));
    if (c) return +T(c).split('/')[1].replace(/,/g, ''); }
  return null; };
"""

FIELDS = r"""() => {
  const root = ROOT(); if (!root) return [];
  const out = [], done = new Set(), seen = {}, els = [];
  // Site hooks for radio groups (defined in a site's SITE_JS; LinkedIn draws its own radios: a 0x0 input, an empty
  // label[for], the option text in a sibling and the group name only in each input's aria-label).
  const RVIS_ = typeof SITE_RVIS !== 'undefined' ? SITE_RVIS : VIS;
  const OPT_ = typeof SITE_OPT !== 'undefined' ? SITE_OPT : OPT_TEXT;
  const OREF_ = typeof SITE_OREF !== 'undefined' ? SITE_OREF : REF;
  const GLABEL_ = typeof SITE_GLABEL !== 'undefined' ? SITE_GLABEL : (g => '');
  const GREQ_ = typeof SITE_GREQ !== 'undefined' ? SITE_GREQ : REQ;
  const CLABEL_ = typeof SITE_CLABEL !== 'undefined' ? SITE_CLABEL : (el => '');
  const push = (widget, label, el, extra) => {
    const raw = label || '';
    label = CLEAN(label).slice(0, 500);
    const k = widget + '|' + label; seen[k] = (seen[k] === undefined ? 0 : seen[k] + 1);
    els.push(el);
    out.push(Object.assign({ fid: k + '#' + seen[k], label, widget, value: '', options: [], refs: {},
                             required: REQ(el, label) || /\*\s*(required\s*)?$/i.test(raw.replace(/\s+/g, ' ').trim()),
                             aid: AID(el) }, extra));
  };
  // radio groups: [role=radiogroup] (Meta), then fieldsets, then same-name inputs
  for (const g of root.querySelectorAll('[role="radiogroup"], fieldset')) {
    if ([...done].some(d => d.contains(g)) || SKIP(g)) continue;
    const ins = [...g.querySelectorAll('input[type="radio"]')].filter(RVIS_), divs = [...g.querySelectorAll('[role="radio"]')].filter(VIS);
    if (!ins.length && !divs.length) continue;
    done.add(g);
    const label = (g.getAttribute('aria-labelledby') ? BYIDS(g.getAttribute('aria-labelledby')) :
      (g.querySelector('legend') ? T(g.querySelector('legend')) : (g.getAttribute('aria-label') || ''))) || GLABEL_(g);
    const options = ins.length ? ins.map(r => ({ text: OPT_(r), ref: OREF_(r), checked: r.checked }))
                               : divs.map(r => ({ text: T(r), ref: REF(r), checked: r.getAttribute('aria-checked') === 'true' }));
    push('radio', label, g, { options, value: (options.find(o => o.checked) || {}).text || '', required: GREQ_(g, label) });
  }
  // checkbox groups: a fieldset (or role=group) holding two or more boxes is one question with options (LinkedIn's
  // "What is your availability to work during Spring 2027?" Part-time / Full-time, Falcomm 2026-11-17)
  for (const g of root.querySelectorAll('fieldset, [role="group"]')) {
    if ([...done].some(d => d.contains(g)) || SKIP(g)) continue;
    const boxes = [...g.querySelectorAll('input[type="checkbox"]')].filter(c => RVIS_(c) || VIS(c));
    if (boxes.length < 2 || g.querySelector('input[type="radio"], [role="radio"]')) continue;
    const label = (g.getAttribute('aria-labelledby') ? BYIDS(g.getAttribute('aria-labelledby')) :
      (g.querySelector('legend') ? T(g.querySelector('legend')) : (g.getAttribute('aria-label') || ''))) || GLABEL_(g);
    if (!label) continue;
    done.add(g);
    const options = boxes.map(c => ({ text: OPT_(c), ref: OREF_(c), checked: c.checked }));
    push('checkbox_group', label, g, { options, value: options.filter(o => o.checked).map(o => o.text).join('; '),
                                       required: GREQ_(g, label) });
  }
  const SHORT_BOX = /^(confirm(ed)?|i confirm|agree(d)?|i agree|accept(ed)?|i accept|acknowledged?|i acknowledge|i understand|yes)\.?$/i;
  const BOXQ = (el, boxText) => {
    for (let c = el.parentElement, i = 0; c && c !== root && i < 8; c = c.parentElement, i++) {
      if (c.querySelectorAll('input[type="checkbox"]').length > 1 ||
          c.querySelector('input:not([type="checkbox"]):not([type="hidden"]), textarea, select, [role="combobox"]')) return '';
      const t = T(c).replace(boxText, '').replace(/\s+/g, ' ').trim();
      if (t) return t;
    }
    return ''; };
  // a required star drawn by CSS (::after / ::before content '*') is not in innerText (Indeed, Bosch 2026-11-17)
  const CSS_STAR = el => {
    for (let c = el.parentElement, i = 0; c && c !== root && i < 8; c = c.parentElement, i++) {
      if (c.querySelectorAll('input[type="checkbox"]').length > 1) return false;
      for (const e of [c, ...c.querySelectorAll('*')].slice(0, 60))
        for (const ps of ['::after', '::before']) if (/\*/.test(getComputedStyle(e, ps).content || '')) return true;
    }
    return false; };
  const loose = [...root.querySelectorAll('input[type="radio"]')].filter(r => VIS(r) && !SKIP(r) && ![...done].some(d => d.contains(r)));
  const byName = {};
  loose.forEach(r => { const n = r.name || ('#' + Object.keys(byName).length); (byName[n] = byName[n] || []).push(r); });
  for (const rs of Object.values(byName)) {
    let c = rs[0].parentElement; while (c && c !== root && !rs.every(r => c.contains(r))) c = c.parentElement;
    const opts = rs.map(r => ({ text: OPT_TEXT(r), ref: REF(r), checked: r.checked }));
    let label = GLABEL_(c); if (!label) { label = T(c); for (const o of opts) label = label.replace(o.text, ''); }
    push('radio', label, rs[0], { options: opts, value: (opts.find(o => o.checked) || {}).text || '' });
  }
  for (const el of root.querySelectorAll('input, textarea, select, [role="combobox"]')) {
    if ([...done].some(d => d.contains(el)) || SKIP(el)) continue;
    const type = (el.getAttribute('type') || '').toLowerCase(), tag = el.tagName.toLowerCase();
    if (type === 'radio' || type === 'hidden' || type === 'password' || type === 'submit' || type === 'button' && el.getAttribute('role') !== 'combobox') continue;
    if (type === 'file') { push('file', LABEL(el) || 'Resume', el, { refs: { file: REF(el) }, value: [...(el.files || [])].map(f => f.name).join(', ') }); continue; }
    if (!(VIS(el) || (type === 'checkbox' && RVIS_(el))) || IN_POPOVER(el)) continue;
    const label = LABEL(el) || (type === 'checkbox' ? CLABEL_(el) : '');
    if (el.getAttribute('role') === 'combobox' && tag !== 'input') {
      push('combobox', label, el, { refs: { button: REF(el) }, value: SHOWN(el).replace(new RegExp('^' + (el.getAttribute('aria-label') || '\u0000').replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*'), ''),
                                    expanded: el.getAttribute('aria-expanded') === 'true', controls: el.getAttribute('aria-controls') });
    } else if (tag === 'select') {
      const opts = [...el.options].map(o => ({ text: T(o) || o.label, value: o.value, selected: o.selected }));
      push('select', label, el, { refs: { input: REF(el) }, options: opts, value: (opts.find(o => o.selected && o.value !== '') || {}).text || '' });
    } else if (type === 'checkbox') {
      // a box whose own text is only "Confirmed" / "I agree" answers the question above it (Bosch on Indeed,
      // 2026-11-17: "I certify that I am at least 18 years of age *" read as an optional box labelled "Confirmed")
      const q = SHORT_BOX.test(label) ? BOXQ(el, label) : '';
      push('checkbox', q || label, el, { refs: { box: OREF_(el) }, value: el.checked ? 'checked' : '', box_text: q ? label : '',
                                         required: REQ(el, q || label) || (!!q && CSS_STAR(el)) });
    } else if (tag === 'textarea') {
      push('textarea', label, el, { refs: { input: REF(el) }, value: el.value, maxlen: MAXLEN(el) });
    } else {
      push(el.getAttribute('role') === 'combobox' ? 'typeahead' : 'text', label, el, { refs: { input: REF(el) }, value: el.value,
            maxlen: MAXLEN(el) });
    }
  }
  // `pos`: the field's place in document order (radio groups are collected first, so list order is not page order;
  // MERL on Indeed, 2026-11-23: a job block's End Date radio was read outside its block)
  const order = els.map((e, i) => i).sort((a, b) => els[a] === els[b] ? 0 :
    (els[a].compareDocumentPosition(els[b]) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  order.forEach((i, rank) => { out[i].pos = rank; });
  return out;
}"""

READ = r"""(fid) => { const all = (""" + FIELDS + r""")(); return all.find(f => f.fid === fid) || null; }"""

# The open list of a combobox: its options (aria-selected marks the chosen one) and its search box.
LIST = r"""(controls) => {
  const pop = controls && document.getElementById(controls);
  const box = pop ? (pop.getAttribute('role') === 'listbox' ? pop : pop.querySelector('[role="listbox"]')) : null;
  const lb = box || [...document.querySelectorAll('[role="listbox"]')].find(VIS);
  if (!lb || !VIS(lb)) return { open: false, options: [], search: null };
  const search = (lb.id && document.querySelector('input[aria-controls="' + CSS.escape(lb.id) + '"]')) ||
                 (pop && pop.querySelector('input[type="text"], input[type="search"], input:not([type])'));
  const options = [...lb.querySelectorAll('[role="option"]')].filter(VIS).map(o => ({ text: T(o), selected: o.getAttribute('aria-selected') === 'true', ref: REF(o) }));
  return { open: true, options, search: search && VIS(search) ? REF(search) : null };
}"""

# The box that scrolls the form (Meta scrolls a div, not the window, so OpenCLI's --full-page returns one viewport):
# where it sits in the viewport, how far it is scrolled, the pinned bar over its bottom (Meta's Cancel / Submit), and
# elements to hover (OpenCLI `hover` scrolls its target into view) with their offsets inside the box.
SEG = r"""() => {
  const r = ROOT(); let sc = r;
  while (sc && sc !== document.body && !(sc.scrollHeight > sc.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
  if (!sc || sc === document.body) return null;
  const pinned = e => { for (; e && e !== sc; e = e.parentElement) if (/fixed|sticky/.test(getComputedStyle(e).position)) return e; return null; };
  const br = sc.getBoundingClientRect();
  let foot = br.top + sc.clientHeight, head = br.top;
  const rr = (r || sc).getBoundingClientRect();
  for (const b of sc.querySelectorAll('[role="button"], button, a, nav')) { const p = pinned(b); if (!p || !VIS(p)) continue;
    const pr = p.getBoundingClientRect();
    if (pr.right <= rr.left || pr.left >= rr.right) continue;                            // another column (Meta's AI chat)
    if (pr.top > br.top + sc.clientHeight / 2 && pr.top < foot) foot = pr.top;          // a bar pinned to the bottom
    if (pr.bottom < br.top + sc.clientHeight / 2 && pr.bottom > head) head = pr.bottom; } // a header pinned to the top
  const targets = [...sc.querySelectorAll('a, h1, h2, h3, label, li, strong, hr, [role="radiogroup"], [role="button"], span')]
    .filter(e => VIS(e) && !pinned(e)).map(e => ({ off: Math.round(e.getBoundingClientRect().top - br.top + sc.scrollTop), ref: REF(e) }))
    .sort((a, b) => a.off - b.off);
  return { top: Math.max(0, Math.round(br.top)), height: sc.clientHeight, head: Math.round(head), foot: Math.round(foot), scroll: Math.round(sc.scrollTop),
           total: sc.scrollHeight, dpr: devicePixelRatio || 1, width: innerWidth, targets };
}"""
TEXT = r"""() => ({ url: location.href, title: document.title, text: document.body ? document.body.innerText : '' })"""
ROOT_TEXT = r"""() => { const r = ROOT(); return { url: location.href, text: r ? (r.innerText || '') : '' }; }"""

DEFAULT_SITE_JS = r"""
const ROOT = () => document.querySelector('form') || document.body;
const AID = el => (el && el.id) || null;
const SKIP = el => false;                    // controls the harness never reads as fields (a site's account block)
"""


class FormPage(WP.Page):
    """One tab = one OpenCLI session. Subclasses set SITE_JS (ROOT, AID and their STATE helpers)."""
    SITE_JS = DEFAULT_SITE_JS
    _view = 0

    def js(self, body: str, arg=None) -> str:
        return "(() => {" + BASE + self.SITE_JS + f"return JSON.stringify(({body})({json.dumps(arg)}));" + "})()"

    def ev(self, body: str, arg=None):
        d = self._run("eval", self.js(body, arg), timeout=60)
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except json.JSONDecodeError as e:
                raise DriverError(f"eval returned {d[:200]!r}") from e
        return d

    def fields(self) -> list[dict]:
        return self.ev(FIELDS) or []

    def read(self, f: dict) -> dict | None:
        return self.ev(READ, f["fid"])

    def list_of(self, f: dict) -> dict:
        return self.ev(LIST, f.get("controls")) or {"open": False, "options": [], "search": None}

    def text(self) -> dict:
        return self.ev(TEXT)

    def root_text(self) -> dict:
        return self.ev(ROOT_TEXT)

    def screenshot(self, path, full_page: bool = True):
        """The whole form as one image. A form that scrolls inside a div (Meta) is shot one viewport at a time: hover an
        element to scroll the div (OpenCLI `hover` scrolls its target into view), take a viewport screenshot, read the
        div's scroll offset, and keep the rows not yet covered; ImageMagick stacks the pieces (header, the form,
        the pinned Cancel / Submit bar). Without ImageMagick the pieces stay as <name>-N.png. Plain pages use --full-page."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            info = self.ev(SEG)
            if not info:
                self.b.run("screenshot", str(path), "--full-page", timeout=90)
                return A.rel_career(path)
            return self._stitched(path, info)
        except Exception as e:  # noqa: BLE001
            print(f"screenshot failed ({path.name}): {e}")
            return None

    def _hover(self, ref: dict) -> int | None:
        """Hover, then wait for the box to stop scrolling (a smooth scroll reads mid-way); returns the scroll offset."""
        self.actions.append(f"hover {ref['sel']}#{ref.get('nth')}")
        self._run("hover", *self._target(ref))
        last = None
        for _ in range(12):
            time.sleep(0.15)
            cur = (self.ev(SEG) or {}).get("scroll")
            if cur == last:
                return cur
            last = cur
        return last

    def _advance(self, targets: list[dict], covered: int, s: int, hidden_top: int) -> bool:
        """Hover the furthest target that scrolls the box forward without skipping rows: after the hover the first
        unobstructed row (scroll + the pinned header) must not pass `covered`. Where hover lands its target (start,
        centre) is the browser's choice, so each candidate is checked by reading the scroll offset back."""
        # below the last covered row (so the hover scrolls) and close enough that the box cannot jump past `covered`
        # (Chrome centres a target that is out of view, so one about half a view past `covered` moves the furthest.)
        half = max(100, (self._view or 500) // 2)
        cands = sorted((t for t in targets if covered < t["off"] <= covered + half), key=lambda t: t["off"])
        cands = cands or sorted((t for t in targets if covered < t["off"]), key=lambda t: t["off"])[:1]
        rest = sorted((t for t in targets if t["off"] > covered and t not in cands), key=lambda t: t["off"])
        for t in list(reversed(cands[-15:])) + rest[:25]:   # then further ones: near the end the box cannot centre
            now = self._hover(t["ref"])
            now = s if now is None else now
            if s < now and now + hidden_top <= covered:
                return True
        return False

    def _stitched(self, path: Path, info: dict) -> str | None:
        if info["targets"]:
            self._hover(info["targets"][0]["ref"])         # the box's first element: back to the top
        pieces, covered, n, last_scroll, cur = [], None, 0, None, info
        while n < 20:
            cur = self.ev(SEG) or cur                      # fresh refs and bars: a list that just closed shifts them
            top, head, foot, s = cur["top"], cur["head"], cur["foot"], cur["scroll"]
            self._view = foot - head
            if covered is None:
                covered = head - top
            if last_scroll is not None and s <= last_scroll:
                break                                      # no progress: the end, or nothing left to hover
            n += 1
            seg = path.with_name(f"{path.stem}-{n}{path.suffix}")
            self.b.run("screenshot", str(seg), timeout=90)
            if n == 1:
                pieces.append((seg, 0, head))              # the page header (pinned at the top of the box)
            lo, hi = max(covered, s + head - top), s + foot - top     # content rows this shot shows unobstructed
            if hi > lo:
                pieces.append((seg, top + lo - s, hi - lo))
            covered, last_scroll = max(covered, hi), s
            if covered >= cur["total"]:
                break
            if not self._advance(cur["targets"], covered, s, head - top):
                break
        info = cur
        dpr, top, foot = info["dpr"], info["top"], info["foot"]
        last = pieces[-1][0] if pieces else None
        if last and foot < top + info["height"]:
            pieces.append((last, foot, top + info["height"] - foot))     # the pinned Cancel / Submit bar
        magick = shutil.which("magick")
        if not magick or not pieces:
            return A.rel_career(path.with_name(f"{path.stem}-1{path.suffix}"))
        w = int(info["width"] * dpr)
        args = [f"{p}[{w}x{max(1, int(h * dpr))}+0+{int(y * dpr)}]" for p, y, h in pieces if h > 0]
        subprocess.run([magick, *args, "-append", "+repage", str(path)], check=True, capture_output=True, timeout=120)
        for i in range(1, n + 1):
            path.with_name(f"{path.stem}-{i}{path.suffix}").unlink(missing_ok=True)
        return A.rel_career(path)

    def close_lists(self):                      # Workday's version reads Workday widgets; lists here close per field
        return None

    def select(self, ref: dict, option: str):
        self.guard(ref)
        self.actions.append(f"select {ref['sel']}#{ref.get('nth')}")
        return self._run("select", *self._target(ref), "--", option)


# ── widget operations: each returns (ok, note); an OpenCLI error fails that field, a Refused click propagates ──

def same(a, b) -> bool:
    return A.norm(a) == A.norm(b)


PHONEISH = re.compile(r"^[\d\s()+.-]{7,}$")


def same_text(shown, value) -> bool:
    """The page holds `value`: exactly, or as the same digits when the value is a phone number (Meta stores
    "480 749 6290" as "4807496290")."""
    shown, value = str(shown or ""), str(value or "")
    if shown == value:
        return True
    return bool(PHONEISH.match(value)) and re.sub(r"\D", "", shown) == re.sub(r"\D", "", value) != ""


@guarded
def set_text(p: FormPage, f: dict, value: str) -> tuple[bool, str]:
    ref = f["refs"].get("input")
    if not ref:
        return False, "no input in the field"
    if same_text(f.get("value"), value):
        return True, "already set" + ("" if f.get("value") == str(value) else f" (the page shows {f.get('value')!r})")
    try:
        p.fill(ref, str(value))
    except DriverError:
        # OpenCLI exits non-zero when its own read-back differs (the page reformatted the text) or when the page
        # re-rendered between the read and the write; read the field again and decide on what it shows.
        cur = p.read(f) or f
        if not same_text(cur.get("value"), value):
            p.fill(cur["refs"].get("input") or ref, str(value))
    got = (p.read(f) or {}).get("value", "")
    if got == str(value):
        return True, "filled"
    if same_text(got, value):
        return True, f"filled (the page reformats it as {got!r})"
    return False, f"field shows {got!r}"


@guarded
def pick_select(p: FormPage, f: dict, value: str, alternatives: list | None = None) -> tuple[bool, str]:
    texts = [o["text"] for o in f.get("options") or []]
    idx = A.choose_option(texts, value, alternatives)
    if idx is None:
        return False, f"no option matches {value!r}; options {texts[:15]}"
    if same(f.get("value"), texts[idx]):
        return True, f"already set ({texts[idx]})"
    p.select(f["refs"]["input"], texts[idx])
    now = (p.read(f) or {}).get("value")
    return (same(now, texts[idx])), (f"selected {texts[idx]}" if same(now, texts[idx]) else f"field shows {now!r}")


def _close(p: FormPage, f: dict):
    """Close an open list by clicking its own button again (a toggle). Escape is never used: on a combobox with a
    highlighted option it can commit that option."""
    cur = p.read(f) or {}
    if cur.get("expanded"):
        p.click(cur["refs"]["button"])
        p.poll(lambda: not (p.read(f) or {}).get("expanded") or None, timeout=3)


def read_options(p: FormPage, f: dict) -> list[str]:
    """Open a combobox whose options load on open (Indeed's single-selects, 2026-11-17), read the option texts, close
    it again. Nothing is picked. [] when the list does not open."""
    try:
        cur = p.read(f) or f
        if not cur.get("expanded"):
            p.click(cur["refs"]["button"])
        got = p.poll(lambda: (lambda l: l if l.get("options") else None)(p.list_of(f)), timeout=6) or {}
        _close(p, f)
        return [o["text"] for o in got.get("options") or []]
    except DriverError:
        return []


def selected_option(p: FormPage, f: dict) -> str | None:
    """Open the list, read the option marked aria-selected, close it again. For a combobox whose button shows less
    than the option (Meta's phone code shows '+1' for both '+1 United States' and '+1 American Samoa')."""
    try:
        cur = p.read(f) or f
        if not cur.get("expanded"):
            p.click(cur["refs"]["button"])
        got = p.poll(lambda: (lambda l: l if l.get("options") else None)(p.list_of(f)), timeout=5) or {}
        sel = next((o["text"] for o in got.get("options") or [] if o.get("selected")), None)
        _close(p, f)
        return sel
    except DriverError:
        return None


@guarded
def exact_index(options: list[str], cands: list[str]) -> int | None:
    """The first option whose whole text equals a candidate (case and spacing ignored); no partial matches."""
    norm = [A.norm(o) for o in options]
    return next((norm.index(A.norm(c)) for c in cands if c and A.norm(c) in norm), None)


def pick_combobox(p: FormPage, f: dict, value: str, alternatives: list | None = None, query: str | None = None,
                  exact_readback: bool = False, strict: bool = False) -> tuple[bool, str]:
    """Open → (type `query` in the list's search box) → choose with apply.py's chooser → click → read back.
    `exact_readback`: the button shows only part of the option, so the read-back opens the list and checks which
    option is marked selected."""
    cands = [value] + list(alternatives or [])
    if exact_readback:
        sel = selected_option(p, f)
        if sel and A.choose_option([sel], value, alternatives) == 0:
            return True, f"already set ({sel})"
    elif f.get("value") and (exact_index([f["value"]], cands) == 0 if strict else
                             A.choose_option([f["value"]], value, alternatives) == 0):
        return True, f"already set ({f['value']})"
    cur = p.read(f) or f
    if not cur.get("expanded"):
        p.click(cur["refs"]["button"])
    lst = p.poll(lambda: (lambda l: l if l.get("open") else None)(p.list_of(f)), timeout=6)
    if not lst:
        return False, "the list did not open"
    if query and lst.get("search"):
        before = [o["text"] for o in lst.get("options") or []]
        p.fill(lst["search"], query)
        p.poll(lambda: (lambda l: l if [o["text"] for o in l.get("options") or []] != before else None)(p.list_of(f)), timeout=6)
        time.sleep(0.6)                       # results arrive in batches; read once more after they settle
        lst = p.list_of(f)
    texts = [o["text"] for o in lst.get("options") or []]
    idx = exact_index(texts, cands) if strict else A.choose_option(texts, value, alternatives)
    if idx is None:
        _close(p, f)
        return False, f"no option matches {cands[:4]}; the list shows {texts[:12]}"
    picked = texts[idx]
    p.click(lst["options"][idx]["ref"])
    p.poll(lambda: not (p.read(f) or {}).get("expanded") or None, timeout=3)
    _close(p, f)
    if exact_readback:
        sel = selected_option(p, f)
        return (sel == picked), (f"selected {picked}" if sel == picked else f"clicked {picked!r}, the list marks {sel!r}")
    shown = (p.read(f) or {}).get("value") or ""
    ok = same(shown, picked) or (bool(shown) and A.norm(picked).startswith(A.norm(shown)))
    return ok, (f"selected {picked}" if ok else f"clicked {picked!r}, the field shows {shown!r}")


@guarded
def pick_radio(p: FormPage, f: dict, value: str, alternatives: list | None = None) -> tuple[bool, str]:
    texts = [o["text"] for o in f.get("options") or []]
    idx = A.choose_option(texts, value, alternatives)
    if idx is None:
        return False, f"no option matches {value!r}; options {texts}"
    o = f["options"][idx]
    if o.get("checked"):
        return True, f"already set ({texts[idx]})"
    ref = o["ref"]
    if (ref.get("facts") or {}).get("tag") == "input":
        p.check(ref)
    else:
        p.click(ref)                           # a [role=radio] div takes a click, never twice
    now = (p.read(f) or {}).get("value")
    return (now == texts[idx]), (f"selected {texts[idx]}" if now == texts[idx] else f"field shows {now!r}")


@guarded
def set_checkbox(p: FormPage, f: dict, on: bool) -> tuple[bool, str]:
    ref = f["refs"].get("box")
    if not ref:
        return False, "no checkbox"
    if bool(f.get("value")) == on:
        return True, "already " + ("checked" if on else "unchecked")
    if (ref.get("facts") or {}).get("tag") == "label":
        p.click(ref)                           # a drawn checkbox (LinkedIn): its 0x0 input toggles through its label
    else:
        p.check(ref, on)
    now = bool((p.read(f) or {}).get("value"))
    return (now == on), (("checked" if on else "unchecked") if now == on else "state did not change")


def fill_field(p: FormPage, f: dict, value: str, alternatives=None, query: str | None = None,
               exact_readback: bool = False, strict: bool = False) -> tuple[bool, str]:
    w = f["widget"]
    alts = [a.strip() for a in str(value).split("|")[1:]] + list(alternatives or [])
    value = str(value).split("|")[0].strip()
    if w in ("text", "textarea", "typeahead"):
        return set_text(p, f, value)
    if w == "select":
        return pick_select(p, f, value, alts)
    if w == "combobox":
        return pick_combobox(p, f, value, alts, query=query, exact_readback=exact_readback, strict=strict)
    if w == "radio":
        return pick_radio(p, f, value, alts)
    if w == "checkbox":
        return set_checkbox(p, f, value.lower() in ("yes", "true", "check", "checked", "agree", "i agree"))
    return False, f"no filler for widget {w!r}"


def wait_stable(p: FormPage, timeout: float = 25, settle: float = 2.0, need_value: float = 10) -> list[dict]:
    """Wait until the form's values stop changing (Meta fills fields from its parse of the uploaded resume a few
    seconds after the upload). Returns the last read. Waits at least `need_value` s for any value to appear."""
    start, last, same_since = time.time(), None, None
    while time.time() - start < timeout:
        cur = p.fields()
        sig = [(f["fid"], f.get("value")) for f in cur]
        if sig == last:
            if same_since and time.time() - same_since >= settle and \
                    (any(v for _, v in sig) or time.time() - start >= need_value):
                return cur
        else:
            last, same_since = sig, time.time()
        time.sleep(0.7)
    return p.fields()
