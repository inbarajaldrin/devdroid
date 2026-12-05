# Synthetic detached source fixture. Parsed only; this initializer must never run.
raise RuntimeError("ORIGINAL_SOURCE_EXECUTED")

LI_JS = '\nconst DLGS = () => [...document.querySelectorAll(\'dialog, [role="dialog"]\')].filter(d => (d.open || d.getAttribute(\'role\') === \'dialog\') && VIS(d));\nconst APPLY_DLG = () => DLGS().find(d => d.querySelector(\'[data-sdui-screen*="easyapply" i], .jobs-easy-apply-content\') ||\n  /^apply to\\b/i.test(T(d.querySelector(\'#dialog-header, header, h2\'))));\nconst ROOT = () => {\n  const d = APPLY_DLG(); if (!d) return null;\n  // The step\'s scrolling body. Not simply the first scrolling div: a step can hold an inner scrolling box (MERL\'s\n  // Voluntary self identification, live 2026-11-14, read 0 fields that way). The tallest scrolling div that holds a\n  // form control, else the dialog itself.\n  const CTL = \'input, select, textarea, [role="radio"], [role="checkbox"], [role="combobox"], button\';\n  const sc = [...d.querySelectorAll(\'div\')].filter(x => x.scrollHeight > x.clientHeight + 20 &&\n    /auto|scroll/.test(getComputedStyle(x).overflowY) && x.querySelector(CTL))\n    .sort((a, b) => b.scrollHeight - a.scrollHeight)[0];\n  return sc || d;\n};\nconst AID = el => null;\n// LinkedIn\'s own radios (live, MERL Voluntary self identification 2026-11-14): <fieldset role=radiogroup> with no\n// legend; each option is a 0x0 <input type=radio aria-label="<group name>"> + an empty 24x20 <label for>, and the option\n// text in a sibling <p>. The group\'s visible heading ("Race/Ethnicity*") sits outside the fieldset.\nconst SITE_RVIS = el => VIS(el) || ((el.type === \'radio\' || el.type === \'checkbox\') && VIS(el.parentElement));\nconst ONE_RADIO = p => p.querySelectorAll(\'input[type="radio"], [role="radio"]\').length === 1;\n// a checkbox option\'s own wrapper holds one checkbox (Falcomm 2026-11-17: no label[for], options read as \'on\')\nconst ONE_BOX = (p, r) => r.type === \'checkbox\' ? p.querySelectorAll(\'input[type="checkbox"]\').length === 1 : ONE_RADIO(p);\nconst SITE_OPT = r => { const l = r.id && document.querySelector(\'label[for="\' + CSS.escape(r.id) + \'"]\');\n  if (l && T(l)) return T(l);\n  let p = r.parentElement; while (p && !T(p) && ONE_BOX(p, r)) p = p.parentElement;\n  if (p && T(p) && ONE_BOX(p, r)) return T(p);\n  const v = r.type === \'checkbox\' && r.value === \'on\' ? \'\' : r.value;      // \'on\' is the browser default, not a label\n  return (r.closest(\'label\') && T(r.closest(\'label\'))) || r.getAttribute(\'aria-label\') || v || \'\'; };\nconst SITE_OREF = r => { if (VIS(r)) return REF(r);\n  const l = r.id && document.querySelector(\'label[for="\' + CSS.escape(r.id) + \'"]\');\n  return l && VIS(l) ? REF(l) : REF(r); };\nconst SITE_GLABEL = g => { const a = [...g.querySelectorAll(\'input[type="radio"]\')].map(i => i.getAttribute(\'aria-label\') || \'\');\n  if (a.length && a.every(x => x && x === a[0])) return a[0];\n  // else the heading just above the group ("Disability *"): the nearest short previous sibling, up to 3 levels out\n  for (let p = g, i = 0; p && i < 4; p = p.parentElement, i++) {\n    // skipping long explanation blocks (Disability: the CC-305 text sits between the heading and the group)\n    for (let s = p.previousElementSibling, k = 0; s && k < 4; s = s.previousElementSibling, k++) {\n      const t = T(s); if (t && t.length < 120) return t;\n    }\n  }\n  return \'\'; };\nconst SITE_GREQ = (g, label) => { if (REQ(g, label)) return true;\n  const esc = (label || \'\').replace(/[.*+?^${}()|[\\]\\\\]/g, \'\\\\$&\');\n  return !!label && new RegExp(esc + \'\\\\s*\\\\*\').test(T(g.parentElement && g.parentElement.parentElement || g)); };\n// A drawn checkbox\'s empty label[for] (MERL signature block): the question above it ("Please confirm you read and\n// understand the above.*"), else its own option text ("I Agree").\nconst SITE_CLABEL = el => { const opt = SITE_OPT(el);\n  for (let q = el.parentElement, i = 0; q && i < 5; q = q.parentElement, i++)\n    for (let s = q.previousElementSibling, k = 0; s && k < 3; s = s.previousElementSibling, k++) { const t = T(s); if (t && t.length < 200) return t; }\n  return opt === el.getAttribute(\'aria-label\') ? \'\' : opt; };\n// role=alert toasts that are not errors (live 2026-11-14: "Resume uploaded successfully" stayed up a step later)\n// LinkedIn\'s own field errors are plain <p> leaves under the field (live 2026-11-14: "This field is required")\n// and the format errors (live 2026-11-17: Campbell\'s "Enter digits only. Do not include the country code or other symbols\n// like \'+\'" under a spaced phone, Akoncagua\'s "Invalid input" under a date box; neither was read, so the stop said nothing)\nconst REQ_MSG = /^(this field is required|please (enter|select|make a selection|provide)\\b.*|enter a (valid|whole|decimal) .*|.* is required|invalid input|enter digits only\\b.*|.*\\b(is|was) (invalid|not valid)\\b.*)\\.?$/i;\n// "This field is required" says nothing about which field: name the control it sits under (day 1, 2026-11-14:\n// TetraMem and Coinbase stopped on Contact info with an unidentified required field).\nconst ERR_OF = e => { for (let p = e.parentElement, i = 0; p && i < 5; p = p.parentElement, i++) {\n    const c = p.querySelector(\'input:not([type=hidden]), select, textarea, fieldset, [role="combobox"], [role="radiogroup"]\');\n    if (c) { const lab = c.matches(\'fieldset, [role="radiogroup"]\') ? (SITE_GLABEL(c) || T(c.querySelector(\'legend\'))) : LABEL(c);\n      const kind = c.tagName.toLowerCase() + (c.getAttribute(\'type\') ? \'[\' + c.getAttribute(\'type\') + \']\' : \'\') + (c.getAttribute(\'role\') ? \'[\' + c.getAttribute(\'role\') + \']\' : \'\');\n      return (CLEAN(lab) || \'(no label)\') + \' (\' + kind + \'): \' + T(e); } }\n  return T(e); };\nconst NOT_ERROR = /\\b(successfully|uploaded|saved)\\b/i;\nconst FILEISH = s => /[^\\s\\/\\\\]+\\.(pdf|docx?|rtf|txt)\\b/i.test(s || \'\');\nconst CARD = el => { let p = el; for (let i = 0; i < 6 && p && p !== document.body; i++) { if (FILEISH(T(p))) return p; p = p.parentElement; } return null; };\n// stored-resume cards: a radio per file; they are chosen by apply_linkedin\'s resume step, never answered as a question\nconst SKIP = el => { const rs = el.matches && el.matches(\'input[type="radio"], [role="radio"]\') ? [el] :\n  [...el.querySelectorAll(\'input[type="radio"], [role="radio"]\')]; return rs.length > 0 && rs.every(r => !!CARD(r)); };\n'

STATE = '() => {\n  const d = APPLY_DLG(), root = ROOT();\n  const NM = b => (T(b) || b.getAttribute(\'aria-label\') || \'\').trim();\n  const pick = (list, rx) => list.find(b => rx.test(T(b)) || rx.test((b.getAttribute(\'aria-label\') || \'\').trim()));\n  const outside = [...document.querySelectorAll(\'button, a, [role="button"]\')].filter(b => VIS(b) && !(d && d.contains(b)));\n  const inD = d ? [...d.querySelectorAll(\'button, [role="button"]\')].filter(VIS) : [];\n  const foot = d ? (d.querySelector(\'footer\') || d) : null;\n  const footBtns = foot ? [...foot.querySelectorAll(\'button, [role="button"]\')].filter(VIS) : [];\n  const submit = pick(inD, /^submit( application)?$/i);\n  const next = pick(footBtns, /^(next|continue|continue to next step)$/i);\n  const review = pick(footBtns, /^review( your application)?$/i);\n  const dismiss = inD.find(b => /^dismiss$/i.test(b.getAttribute(\'aria-label\') || \'\'));\n  const prompt = DLGS().find(x => x !== d && /save this application\\?/i.test(T(x)));\n  const discard = prompt ? [...prompt.querySelectorAll(\'button\')].find(b => /^discard$/i.test(T(b))) : null;\n  const easy = pick(outside, /^easy apply( to this job)?$/i);\n  const ext = outside.find(b => /^apply$/i.test(T(b)) && /company website/i.test(b.getAttribute(\'aria-label\') || \'\')) ||\n              outside.find(b => /externalApply|\\/jobs\\/view\\/\\d+\\/apply\\/\\?.*url=/i.test(b.getAttribute(\'href\') || \'\'));\n  const dtext = d ? T(d) : \'\';\n  const pages = (dtext.match(/(\\d+)\\s*\\/\\s*(\\d+)\\s*pages?/i) || []);\n  const bar = d ? d.querySelector(\'[role="progressbar"], progress\') : null;\n  const SKIPT = /^apply to\\b|\\bpages?$|percent complete|^\\d+ notifications$|^be sure to include/i;\n  const heads = d ? [...d.querySelectorAll(\'h3, h2, [data-testid="lazy-column"] > p, p\')].filter(h => VIS(h) && !h.closest(\'label, fieldset, footer, #dialog-header, header, section\'))\n    .map(h => ({ el: h, t: T(h) })).filter(h => h.t && h.t.length < 70 && !SKIPT.test(h.t)) : [];\n  const resumes = [];\n  if (root) for (const r of root.querySelectorAll(\'input[type="radio"], [role="radio"]\')) {\n    const c = CARD(r); if (!c) continue;\n    // the file name is the card\'s leaf element that holds it (a name may contain spaces: "Aldrin Inbaraj - CV.pdf")\n    const leaf = [...c.querySelectorAll(\'h3, h4, p, span, div\')].find(e => FILEISH(T(e)) && !e.querySelector(\'*\'));\n    const m = T(c).match(/\\S+\\.(pdf|docx?|rtf|txt)\\b/i);\n    const nm = leaf ? T(leaf) : (m ? m[0] : \'\');\n    // `when`: the rest of the card ("9/22/2024", "Uploaded on 11/14/2026"), which tells two copies of one name apart\n    const when = T(c).replace(nm, \'\').replace(/^\\s*(PDF|DOCX?)\\b/i, \'\').trim().slice(0, 60);\n    resumes.push({ name: nm, when, selected: r.checked === true || r.getAttribute(\'aria-checked\') === \'true\', ref: SITE_OREF(r) });\n  }\n  const upBtn = d ? [...d.querySelectorAll(\'button, [role="button"]\')].filter(VIS).find(b => /^upload resume$/i.test(T(b))) : null;\n  // "Show 3 more resumes" / "+3 more resumes" (aria-label "Show more resumes"): the saved list is cut after four cards\n  const moreBtn = d ? [...d.querySelectorAll(\'button, [role="button"]\')].filter(VIS).find(b =>\n    /^(show )?\\+?\\s*(\\d+ )?more resumes?$/i.test(T(b)) || /^show (\\d+ )?more resumes?$/i.test(b.getAttribute(\'aria-label\') || \'\')) : null;\n  const files = root ? [...d.querySelectorAll(\'input[type="file"]:not([data-harness-upload])\')].map(i => ({ label: LABEL(i) || i.getAttribute(\'aria-label\') || i.id || \'\',\n    accept: i.getAttribute(\'accept\') || \'\', ref: REF(i) })) : [];\n  // "This field is required" under a LinkedIn field is a plain element whose id the field\'s aria-describedby names\n  const errs = d ? [...d.querySelectorAll(\'[role="alert"], [aria-invalid="true"], [id^="error-message"], .artdeco-inline-feedback--error .artdeco-inline-feedback__message\')]\n    .filter(e => e.getAttribute(\'aria-invalid\') === \'true\' || T(e)).filter(e => VIS(e) || e.getAttribute(\'aria-invalid\') === \'true\')\n    .map(e => e.getAttribute(\'aria-invalid\') === \'true\' ? (LABEL(e) || (e.querySelector(\'legend\') ? T(e.querySelector(\'legend\')) : \'\')) + \': invalid\' : T(e))\n    .filter(Boolean).filter(t => !NOT_ERROR.test(t))\n    .concat(d ? [...d.querySelectorAll(\'p, span, div\')].filter(e => !e.querySelector(\'*\') && VIS(e) && REQ_MSG.test(T(e))).map(ERR_OF) : [])\n    .concat(d ? [...d.querySelectorAll(\'p, span, div\')].filter(e => !e.querySelector(\'*\') && VIS(e) && /^\\d[\\d,]*\\s*\\/\\s*\\d[\\d,]*$/.test(T(e))\n        && !/pages?/i.test(T(e.parentElement)) && +T(e).split(\'/\')[0].replace(/,/g, \'\') > +T(e).split(\'/\')[1].replace(/,/g, \'\'))\n      .map(e => ERR_OF(e).replace(/: [^:]*$/, \'\') + \': \' + T(e) + \' characters, over the limit\') : [])\n    .slice(0, 10) : [];\n  const body = document.body ? document.body.innerText : \'\';\n  const path = location.pathname;\n  return {\n    url: location.href, host: location.hostname, title: document.title, visibility: document.visibilityState,\n    signed_out: /^\\/(login|authwall|signup|uas\\/login)/.test(path) ||\n      (!!document.querySelector(\'a[href*="linkedin.com/login"], a[href^="/login"]\') && /\\bjoin now\\b/i.test(body) && !d),\n    challenge: /^\\/checkpoint\\//.test(path) || !!document.querySelector(\'iframe[src*="captcha" i], iframe[title*="captcha" i], iframe[src*="arkose" i], iframe[title*="challenge" i]\') ||\n      /quick security check|verify (that )?you(\'re| are) (a )?human|security verification/i.test(body),\n    applied: !d && !easy && /\\bapplied \\d+ \\w+ ago\\b|\\bapplication submitted\\b/i.test(body),\n    closed: /no longer accepting applications/i.test(body),\n    sent: !!d && /your application was sent|application sent\\b/i.test(dtext),\n    dialog: !!d, company: d ? T(d.querySelector(\'#dialog-header, header, h2\')).replace(/^apply to\\s*/i, \'\') : \'\',\n    step: heads.length ? heads[0].t : \'\', page_n: pages[1] ? +pages[1] : null, page_of: pages[2] ? +pages[2] : null,\n    progress: bar ? +(bar.getAttribute(\'aria-valuenow\') || bar.value || 0) : null,\n    next: next ? REF(next) : null, review: review ? REF(review) : null,\n    submit: submit ? REF(submit) : null, submit_text: submit ? NM(submit) : \'\',\n    dismiss: dismiss ? REF(dismiss) : null, discard_prompt: !!prompt, discard: discard ? REF(discard) : null,\n    easy_apply: easy ? REF(easy) : null, external_apply: ext ? REF(ext) : null,\n    external_href: ext ? (ext.getAttribute(\'href\') || \'\') : \'\',\n    resumes, files, errors: errs, upload_resume: upBtn ? REF(upBtn) : null, more_resumes: moreBtn ? REF(moreBtn) : null,\n    neutral: heads.length ? REF(heads[0].el) : (d ? REF(d.querySelector(\'#dialog-header, h2\')) : null),\n  };\n}'

SETTINGS_URL = 'https://www.linkedin.com/jobs/application-settings/'

SETTINGS_CARDS = "(() => { const more = [...document.querySelectorAll('button')].find(b => /show more resumes/i.test(b.getAttribute('aria-label') || ''));\n  if (more && more.getAttribute('aria-expanded') !== 'true' && !window.__harnessMore) { window.__harnessMore = 1; more.click(); }\n  return [...document.querySelectorAll('h3.jobs-resume-card__filedata')].map(h => ({ name: h.innerText.trim(),\n    when: ((h.closest('.jobs-resume-card__container') || h.parentElement).innerText || '').replace(h.innerText, '')\n      .replace(/Show options for.*$/s, '').replace(/\\s+/g, ' ').trim() })); })()"

SETTINGS_INPUT = '#resume-upload-button'

def load_registry(path: Path | None=None) -> dict:
    try:
        import json
        return json.loads(Path(path or REGISTRY).read_text())
    except (OSError, ValueError):
        return {}

def save_registry(channel: str, entry: dict, path: Path | None=None) -> None:
    import json
    p = Path(path or REGISTRY)
    reg = load_registry(p)
    reg[channel] = entry
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(reg, indent=2) + '\n')

def _sha(path) -> str:
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def select_card(p, ref: dict) -> None:
    """A saved-resume card: its radio, or (LinkedIn draws them) its label."""
    if (ref.get('facts') or {}).get('tag') == 'label':
        p.click(ref)
    else:
        p.check(ref)

def ensure_account_resume(b, path: str, registry: Path | None=None, wait: float=6) -> tuple[bool, str]:
    """LinkedIn: make sure the account's saved list (SETTINGS_URL) holds these bytes under this name, uploading them
    there once when the registry says otherwise. `b` is an apply.Browser on the jobs bridge (background window); the
    caller opens the job page afterwards in the same tab. Returns (ok, note)."""
    import datetime as _dt
    import time
    name, sha = (Path(path).name, _sha(path))
    reg = load_registry(registry).get('linkedin') or {}
    if reg.get('name') == name and reg.get('sha256') == sha and (reg.get('saved_in') == 'account'):
        return (True, f"{name} already in LinkedIn's saved resumes (uploaded {str(reg.get('uploaded_at'))[:10]})")
    b.run('open', SETTINGS_URL, *(['--window', b.window] if hasattr(b, 'window') else []), timeout=120)
    time.sleep(wait)
    b.run('eval', SETTINGS_CARDS)
    time.sleep(2)
    before = b.run('eval', SETTINGS_CARDS) or []
    if not isinstance(before, list):
        return (False, f"could not read LinkedIn's saved resumes ({str(before)[:120]})")
    b.run('upload', SETTINGS_INPUT, str(path), timeout=60)
    today = _dt.date.today()
    stamp_day = f'{today.month}/{today.day}/{today.year}'
    for _ in range(15):
        time.sleep(2)
        cards = b.run('eval', SETTINGS_CARDS) or []
        mine = [c for c in cards if isinstance(c, dict) and c.get('name') == name and (stamp_day in (c.get('when') or ''))]
        if len(cards) > len(before) and mine:
            stamp = _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            save_registry('linkedin', {'name': name, 'sha256': sha, 'uploaded_at': stamp, 'when': stamp_day, 'saved_in': 'account'}, registry)
            return (True, f"uploaded {name} once to LinkedIn's saved resumes ({mine[0]['when']})")
    return (False, f"uploaded {name} on {SETTINGS_URL}, but no new card with today's date appeared")

@FP.guarded
def choose_resume(p, path: str, neutral: dict | None, channel: str='linkedin', registry: Path | None=None) -> tuple[bool, str]:
    """Leave the harness's CV selected. When the registry says this channel already holds these exact bytes under this
    name, the saved card is selected (the one whose date text matches the registry, else the newest, listed first) and
    nothing is uploaded. Otherwise the file is uploaded once and the registry updated. The chosen card is left in
    `p.resume_card` {name, when, uploaded_at, how} for the fill row. Saved resumes are never deleted."""
    import datetime as _dt
    name, sha = (Path(path).name, _sha(path))
    p.resume_card = None
    st = p.state()
    reg = load_registry(registry).get(channel) or {}
    preview = [r for r in st['resumes'] if r.get('preview')]
    if preview:
        got = preview[0]
        if got['name'] == name and st.get('resume_sha') == sha:
            if not (reg.get('name') == name and reg.get('sha256') == sha):
                stamp = _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
                save_registry(channel, {'name': name, 'sha256': sha, 'uploaded_at': reg.get('uploaded_at') or stamp, 'when': got.get('when'), 'saved_in': 'account'}, registry)
                reg = load_registry(registry).get(channel) or {}
            p.resume_card = {'name': name, 'when': got.get('when'), 'uploaded_at': reg.get('uploaded_at'), 'how': 'saved copy'}
            return (True, f'saved copy in use ({name}, {got.get('when')}; same bytes, content hash checked); nothing uploaded')
        return (False, f"the resume on this step is {got['name']!r} (hash {str(st.get('resume_sha'))[:12]}), not {name} ({sha[:12]}); change it with 'Use a different resume' by hand")
    known = reg.get('name') == name and reg.get('sha256') == sha
    plain = [f for f in st['files'] if is_resume_box(f)]
    if channel == 'indeed' and plain and RESUME_WORD.search(plain[0]['label']) and (not st['resumes']):
        if neutral:
            p.click(neutral)
        r = p.upload(plain[0]['ref'], path)
        seen = p.poll(lambda: any((name in (f.get('names') or []) for f in p.state()['files'])) or p.ev(f"() => (document.body.innerText || '').includes({json.dumps(name)})"), timeout=15)
        if not seen:
            return (False, f"attached {name} to the question's file box, but the page does not show it (OpenCLI said {str(r)[:100]})")
        p.resume_card = {'name': name, 'when': None, 'uploaded_at': None, 'how': 'attached to this application'}
        return (True, f"attached {name} to this question's file box (no saved list on this step; the account copy is untouched)")
    mine = [r for r in st['resumes'] if r['name'] == name]
    if known and (not mine) and st.get('more_resumes'):
        p.click(st['more_resumes'])
        st = p.poll(lambda: (lambda s: s if any((r['name'] == name for r in s['resumes'])) else None)(p.state()), timeout=8) or p.state()
        mine = [r for r in st['resumes'] if r['name'] == name]
    if known and (not mine) and (reg.get('saved_in') == 'account') and (channel == 'linkedin'):
        return (False, f'{name} is not among the saved resumes on this step ({[r['name'] for r in st['resumes']]}); it was saved to the account on {str(reg.get('uploaded_at'))[:10]}: check {SETTINGS_URL}')
    if mine and known:
        pick = next((r for r in mine if reg.get('when') and reg['when'] in (r.get('when') or '')), mine[0])
        if not pick['selected']:
            select_card(p, pick['ref'])
            st = p.state()
        sel = [r for r in st['resumes'] if r['selected']]
        if not (len(sel) == 1 and sel[0]['name'] == name):
            return (False, f'selected the saved {name}, but the step shows {[r['name'] for r in sel]} selected')
        p.resume_card = {'name': name, 'when': sel[0].get('when'), 'uploaded_at': reg.get('uploaded_at'), 'how': 'saved copy'}
        return (True, f'saved copy selected ({name}{(', ' + sel[0]['when'] if sel[0].get('when') else '')}; uploaded {str(reg.get('uploaded_at'))[:10]}); nothing uploaded')
    up = next((f for f in st['files'] if is_resume_box(f)), None)
    if up:
        if neutral:
            p.click(neutral)
        target = up['ref']
    elif st.get('upload_resume'):
        p.ev(UPLOAD_HOOK)
        try:
            p.click(st['upload_resume'])
            caught = p.poll(lambda: p.ev(HOOKED_INPUT), timeout=8)
        finally:
            p.ev(UNHOOK)
        if not caught:
            return (False, 'clicked Upload resume, but no file input appeared to attach the file to')
        target = UPLOAD_TARGET
    else:
        return (False, f'no resume upload on this step; stored resumes {[r['name'] for r in st['resumes']]}')
    r = p.upload(target, path)
    got = p.poll(lambda: (lambda s: s if any((x['name'] == name for x in s['resumes'])) else None)(p.state()), timeout=25)
    if not got and channel == 'indeed' and p.ev(f"() => (document.body.innerText || '').includes({json.dumps(name)})"):
        p.resume_card = {'name': name, 'when': None, 'uploaded_at': None, 'how': 'attached to this application'}
        return (True, f'attached {name} to this application (Indeed shows it by name)')
    if not got:
        return (False, f'upload of {name} not confirmed (OpenCLI said {str(r)[:100]})')
    first = next((x for x in got['resumes'] if x['name'] == name))
    if not first['selected']:
        select_card(p, first['ref'])
        got = p.state()
        first = next((x for x in got['resumes'] if x['name'] == name), {})
    sel = [x for x in got['resumes'] if x['selected']]
    if [x['name'] for x in sel] != [name]:
        return (False, f'after the upload the selected resume is {[x['name'] for x in sel]}, expected [{name!r}]')
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    entry = {'name': name, 'sha256': sha, 'uploaded_at': stamp, 'when': sel[0].get('when')}
    if got.get('resume_sha') == sha:
        entry['saved_in'] = 'account'
    save_registry(channel, entry, registry)
    p.resume_card = {'name': name, 'when': sel[0].get('when'), 'uploaded_at': stamp, 'how': 'uploaded (first time on this channel, or the CV changed)'}
    return (True, 'uploaded once and selected; later fills pick this saved copy')
