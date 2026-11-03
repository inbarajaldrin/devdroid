// Career web app: Today, Listings, Questions, Applied and Pair, for a laptop or phone browser.
// Reference: icon paths "settings" and "rotate-cw" from Feather icons, https://github.com/feathericons/feather (MIT).
//
// Talks only to its own origin: GET/POST /web/api/<endpoint> with `Authorization: Bearer <token>` (serve.py strips
// the /web/api prefix and runs the same token-checked API the phone uses). The token lives in localStorage after
// a one-time paste on the Pair screen; it is never put in a URL. Record data is always inserted as text nodes.
(() => {
  'use strict';

  const API = '/web/api';
  // Where the page is published. The API is always this page's own origin, so either address works unchanged.
  const PUBLIC_WEB = new URL('/web/', location.origin).href;
  const TOKEN_KEY = 'careerapp.token';
  const BY = 'web';
  const ID_RE = /^[A-Za-z0-9][A-Za-z0-9-]{0,200}$/;
  const WIDE = window.matchMedia('(min-width: 920px)');

  // ---------- state ----------
  const S = {
    token: readToken(),
    authRefused: false,
    postings: [], byId: new Map(),
    questions: [], qById: new Map(),
    batch: null, showCleared: false,
    loaded: { postings: false, questions: false, batch: false },
    errors: { postings: null, questions: null },
    loading: false,
    lastRefreshed: null,
    query: '',
    opened: new Set(),            // inbox groups opened this session: "<section>|<company>"
    searchCollapsed: new Set(),   // while searching every group starts open; this tracks the ones closed
    actOpen: new Set(),           // folded Act-soon companies opened
    showAnswered: false,
    drafts: new Map(),            // question id -> {draft, comment, choice, editing, changing, contextOpen}
    reviews: new Map(),           // posting id -> {key, data|null, loading}
    previews: new Map(),          // "<posting id>|<path>" -> true when the inline preview is open
    route: { tab: 'today', id: null },
    view: null,                   // the list currently shown in the split view
    detailSig: null,
    busy: false,
    revealPending: false,
    blockedUntil: 0,              // after a 429: no token-checked request before this time (ms)
  };

  function readToken() { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; } }
  function saveToken(t) { try { localStorage.setItem(TOKEN_KEY, t); return true; } catch { return false; } }
  function dropToken() { try { localStorage.removeItem(TOKEN_KEY); } catch { /* storage blocked */ } }

  // ---------- DOM helpers ----------
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k === 'style') el.style.cssText = v;
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (v === true) el.setAttribute(k, '');
        else el.setAttribute(k, String(v));
      }
    }
    add(el, kids);
    return el;
  }
  function add(el, kids) {
    for (const k of kids.flat(Infinity)) {
      if (k == null || k === false || k === '') continue;
      el.append(k instanceof Node ? k : String(k));
    }
    return el;
  }
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const str = (v) => (typeof v === 'string' && v.trim() ? v.trim() : null);
  const arr = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === 'string' && x.trim()) : []);
  const safeUrl = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u.trim()) ? u.trim() : null);
  const noDash = (s) => String(s).replace(/\s*[\u2014\u2013]\s*/g, ': ');

  // ---------- icons (24x24 stroke paths) ----------
  const circ = (cx, cy, r) => `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`;
  const ICONS = {
    chevron: 'M9 6l6 6-6 6',
    check: 'M5 12.5l4.5 4.5L19 7',
    x: 'M6 6l12 12M18 6L6 18',
    flag: 'M5 21V4M5 4h11l-2 4 2 4H5',
    alarm: circ(12, 13, 8) + 'M12 9v4l2.5 2M5 3L2 6M19 3l3 3',
    alert: circ(12, 12, 9) + 'M12 7.5v5.5M12 16.5v.5',
    clock: circ(12, 12, 9) + 'M12 7v5l3 2',
    calendar: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4',
    pin: 'M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0113 0c0 5.4-6.5 11-6.5 11z' + circ(12, 10, 2.2),
    gear: circ(12, 12, 3) + 'M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z',
    refresh: 'M23 4v6h-6M20.49 15a9 9 0 1 1-2.12-9.36L23 10',
    keyboard: 'M3 6h18v12H3zM7 10h.01M11 10h.01M15 10h.01M19 10h.01M7 14h10',
    cpu: 'M7 7h10v10H7zM10 10h4v4h-4zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4',
    external: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
    doc: 'M6 3h9l4 4v14H6zM14 3v5h5M9 13h6M9 17h6',
    plane: 'M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z',
    seal: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5',
    tray: 'M3 13h5l2 3h4l2-3h5M5.5 5h13L21 13v6H3v-6z',
    bubble: 'M4 5h16v11H9l-5 4z',
    list: circ(5, 7, 1) + circ(5, 12, 1) + circ(5, 17, 1) + 'M9 7h11M9 12h11M9 17h11',
    checkCircle: circ(12, 12, 9) + 'M8 12.5l3 3 5-6',
    turn: 'M5 4v7a4 4 0 004 4h10M15 11l4 4-4 4',
    uturn: 'M9 14L4 9l5-5M4 9h11a5 5 0 010 10h-3',
    person: 'M4 5h16v14H4zM8 16c.6-1.6 1.8-2.5 3-2.5s2.4.9 3 2.5' + circ(11, 10, 2) + 'M16 9h2M16 12h2',
    globe: circ(12, 12, 9) + 'M3 12h18M12 3c2.6 3 2.6 15 0 18M12 3c-2.6 3-2.6 15 0 18',
    code: 'M9 7l-5 5 5 5M15 7l5 5-5 5',
    people: circ(9, 8, 3) + 'M3 20c0-3 2.7-5 6-5s6 2 6 5M16 5.5a3 3 0 010 5.5M18 15c2 .6 3 2.3 3 5',
    question: circ(12, 12, 9) + 'M9.5 9.5a2.5 2.5 0 114 2c-1 .6-1.5 1.2-1.5 2.5M12 17v.5',
    pencil: 'M4 20h4L19 9l-4-4L4 16zM14 6l4 4',
    expand: 'M4 10V4h6M20 14v6h-6M4 4l6 6M20 20l-6-6',
    download: 'M12 4v11M7 10l5 5 5-5M4 20h16',
    eye: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z' + circ(12, 12, 3),
    link: 'M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1',
    copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  };
  function icon(name, cls) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    if (cls) svg.setAttribute('class', cls);
    const p = document.createElementNS(ns, 'path');
    p.setAttribute('d', ICONS[name] || ICONS.question);
    svg.append(p);
    return svg;
  }
  const kbd = (k) => h('kbd', null, k);

  // ---------- API ----------
  class ApiError extends Error {
    constructor(msg, status, data) { super(msg); this.status = status; this.data = data; }
  }

  // serve.py answers 429 after 20 failed sign-ins from one address in 10 minutes. The page never feeds that counter:
  // after one refusal it sends nothing token-checked until the user pairs again, and after a 429 it waits it out.
  const blockedMessage = () => `Too many failed sign-ins from this network. Try again in ${Math.max(1, Math.ceil((S.blockedUntil - Date.now()) / 60000))} min.`;

  async function api(path, opts = {}) {
    const token = opts.token != null ? opts.token : S.token;
    if (!token) throw new ApiError('This browser is not paired yet.', 401);
    if (S.blockedUntil > Date.now()) throw new ApiError(blockedMessage(), 429);
    if (S.authRefused && opts.token == null) throw new ApiError('The server refused the saved token.', 401);
    const init = { method: opts.method || 'GET', headers: { Authorization: 'Bearer ' + token }, cache: 'no-store' };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    let r;
    try {
      r = await fetch(API + path, init);
    } catch {
      throw new ApiError("Can't reach the server. Is serve.py running?", 0);
    }
    if (r.ok && opts.raw) return r;
    let data = null;
    if ((r.headers.get('Content-Type') || '').includes('json')) {
      try { data = await r.json(); } catch { data = null; }
    }
    if (r.status === 429) {
      const wait = parseInt(r.headers.get('Retry-After') || '600', 10);
      S.blockedUntil = Date.now() + (Number.isFinite(wait) ? wait : 600) * 1000;
      throw new ApiError(blockedMessage(), 429, data);
    }
    if (!r.ok) {
      if (r.status === 401 && opts.token == null) onUnauthorized();
      const msg = (data && data.error) || `HTTP ${r.status}`;
      throw new ApiError(r.status === 401 ? 'The server refused the token.' : msg, r.status, data);
    }
    return data;
  }

  function onUnauthorized() {
    if (S.authRefused) return;
    S.authRefused = true;
    toast('The server refused the saved token. Paste a new pairing link.', 'error');
    render();
  }

  // Files come through the token-checked API, so <img>/<iframe> get blob: URLs made from an authorised fetch.
  const blobs = new Map();
  const filePath = (rel) => '/files/' + rel.split('/').map(encodeURIComponent).join('/');
  function fetchFile(rel, fresh) {
    if (!fresh && blobs.has(rel)) return blobs.get(rel);
    const p = api(filePath(rel), { raw: true }).then(async (r) => {
      const blob = await r.blob();
      return { blob, url: URL.createObjectURL(blob), type: blob.type || '' };
    });
    blobs.set(rel, p);
    p.catch(() => { if (blobs.get(rel) === p) blobs.delete(rel); });
    return p;
  }
  async function fileText(rel) { return (await fetchFile(rel, true)).blob.text(); }
  function dropBlobs() {
    for (const p of blobs.values()) p.then((f) => URL.revokeObjectURL(f.url)).catch(() => {});
    blobs.clear();
  }

  function remoteImg(rel, alt, cls, fresh) {
    const img = h('img', { class: cls, alt: alt || '', decoding: 'async' });
    if (rel) fetchFile(rel, fresh).then((f) => { img.src = f.url; }).catch(() => img.classList.add('failed'));
    return img;
  }

  // ---------- data ----------
  function setPostings(list) {
    S.postings = Array.isArray(list) ? list.filter((p) => p && typeof p.id === 'string') : [];
    S.byId = new Map(S.postings.map((p) => [p.id, p]));
  }
  function upsertPosting(rec) {
    const i = S.postings.findIndex((p) => p.id === rec.id);
    if (i >= 0) S.postings[i] = rec; else S.postings.push(rec);
    S.byId.set(rec.id, rec);
  }
  function setQuestions(list) {
    S.questions = Array.isArray(list) ? list.filter((q) => q && typeof q.id === 'string') : [];
    S.qById = new Map(S.questions.map((q) => [q.id, q]));
  }
  function upsertQuestion(q) {
    const i = S.questions.findIndex((x) => x.id === q.id);
    if (i >= 0) S.questions[i] = q; else S.questions.push(q);
    S.qById.set(q.id, q);
  }

  async function refreshAll(opts = {}) {
    if (!S.token || S.loading || S.authRefused || S.blockedUntil > Date.now()) return;
    S.loading = true;
    spin(true);
    const [p, q, b] = await Promise.allSettled([api('/postings'), api('/questions'), api('/batch')]);
    if (b.status === 'fulfilled') { S.batch = b.value; S.loaded.batch = true; S.errors.batch = null; }
    else S.errors.batch = b.reason.message;
    if (p.status === 'fulfilled') { setPostings(p.value); S.loaded.postings = true; S.errors.postings = null; }
    else S.errors.postings = p.reason.message;
    if (q.status === 'fulfilled') { setQuestions(q.value); S.loaded.questions = true; S.errors.questions = null; }
    else S.errors.questions = q.reason.message;
    if (p.status === 'fulfilled' || q.status === 'fulfilled') {
      S.lastRefreshed = new Date();
      S.authRefused = false;
      // Each refresh can change answers, comments or read-back fields on the same posting.
      S.reviews.clear();
    }
    S.loading = false;
    spin(false);
    if (opts.announce) {
      if (p.status === 'rejected' && q.status === 'rejected') toast(p.reason.message, 'error');
      else toast('Refreshed');
    }
    render({ data: true });
    chatPoll();
    return p.status === 'fulfilled' && q.status === 'fulfilled' && b.status === 'fulfilled';
  }

  function spin(on) { const b = $('#btn-refresh'); if (b) b.classList.toggle('spin', on); }

  // ---------- dates (port of Dates.swift) ----------
  const fmtShort = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
  const fmtLong = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  const fmtStamp = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const fmtTime = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' });
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });

  function parseDay(s) {
    if (typeof s !== 'string') return null;
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s.trim());
    if (!m) return null;
    const d = new Date(+m[1], +m[2] - 1, +m[3]);
    return isNaN(d) ? null : d;
  }
  const dayStart = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const daysUntil = (d) => Math.round((dayStart(d) - dayStart(new Date())) / 86400000);
  const shortDay = (d) => (d.getFullYear() === new Date().getFullYear() ? fmtShort : fmtLong).format(d);
  function stamp(iso) { const d = new Date(iso); return isNaN(d) ? String(iso) : fmtStamp.format(d); }
  function relative(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return null;
    const s = (d - new Date()) / 1000;
    const units = [['year', 31536000], ['month', 2592000], ['week', 7 * 86400], ['day', 86400], ['hour', 3600], ['minute', 60]];
    for (const [u, n] of units) if (Math.abs(s) >= n) return rtf.format(Math.round(s / n), u);
    return 'just now';
  }

  const LEVELS = ['now', 'week', 'soon', 'rolling', 'none'];
  function datesOf(p) {
    const u = (p.urgency && typeof p.urgency === 'object') ? p.urgency : {};
    const lv = String(u.level || '').toLowerCase();
    const level = LEVELS.includes(lv) ? lv : 'none';
    const body = p.posting || {};
    const rawDeadline = str(body.deadline);
    const deadline = parseDay(rawDeadline);
    const posted = parseDay(body.posted_on);
    const actBy = parseDay(u.by) || deadline;
    const daysLeft = actBy ? daysUntil(actBy) : (Number.isFinite(u.days_left) ? Math.round(u.days_left) : null);
    return { level, rawDeadline, deadline, posted, actBy, daysLeft, note: str(body.deadline_note), reason: str(u.reason) };
  }
  const actSoon = (d) => d.level === 'now' || d.level === 'week';
  function rowChipText(d) {
    if (d.deadline) return 'by ' + shortDay(d.deadline);
    if (d.posted) { const n = Math.max(0, -daysUntil(d.posted)); return n === 0 ? 'posted today' : `posted ${n} d ago`; }
    return null;
  }
  function actChipText(d) {
    const dt = d.actBy ? shortDay(d.actBy) : null;
    if (d.daysLeft == null) return dt || (d.level === 'now' ? 'act now' : 'this week');
    const n = d.daysLeft;
    const tail = n < 0 ? 'passed, still open' : n === 0 ? 'today' : `${n} d`;
    return dt ? `${dt} · ${tail}` : tail;
  }
  function detailLine(d) {
    if (d.deadline) {
      const n = daysUntil(d.deadline);
      const tail = n < 0 ? (d.level === 'now' ? 'passed, still open' : 'passed') : n === 0 ? 'today' : `${n} ${n === 1 ? 'day' : 'days'} left`;
      return { text: `Deadline ${fmtLong.format(d.deadline)} · ${tail}`, hard: true };
    }
    if (d.rawDeadline) return { text: 'Deadline ' + d.rawDeadline, hard: true };
    if (d.actBy && actSoon(d)) {
      const n = d.daysLeft;
      const tail = n == null ? '' : n < 0 ? ' · passed, still open' : n === 0 ? ' · today' : ` · ${n} ${n === 1 ? 'day' : 'days'} left`;
      return { text: `Act by ${fmtLong.format(d.actBy)}${tail}`, hard: true };
    }
    if (d.posted) return { text: `Posted ${shortDay(d.posted)} · rolling`, hard: false };
    return null;
  }
  const levelIcon = (lv) => (lv === 'now' ? 'alert' : lv === 'week' ? 'clock' : 'calendar');
  function dateChip(text, level) {
    const strong = level === 'now' || level === 'week' || level === 'soon';
    return h('span', { class: `chip num ${level === 'now' || level === 'week' ? level : ''} ${strong ? 'strong' : ''}` },
      icon(levelIcon(level)), text);
  }

  // ---------- small views ----------
  const FIT_RANK = { direct: 0, adjacent: 1, 'off-target': 2 };
  const fitOf = (p) => { const f = p.summary_ai && p.summary_ai.fit; return f in FIT_RANK ? f : null; };
  const fitBadge = (fit) => (fit ? h('span', { class: `chip fit-${fit}`, title: 'Fit' }, fit) : null);
  const statusBadge = (s) => h('span', { class: 'chip' }, s);

  function monogram(name) {
    const words = String(name || '?').split(/[^\p{L}\p{N}]+/u).filter(Boolean);
    if (words.length === 1 && words[0].length <= 3) return words[0].toUpperCase();
    return words.slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?';
  }
  function logoOf(p) {
    const l = p && p.company_info && p.company_info.logo;
    return l && typeof l === 'object' && str(l.file) ? l : null;
  }
  function logoView(logo, company, size = 40, radius = 8) {
    const box = h('span', { class: 'logo', 'aria-hidden': 'true' });
    box.style.cssText = `width:${size}px;height:${size}px;border-radius:${radius}px;font-size:${Math.round(size * 0.4)}px`;
    const mono = () => { box.className = 'logo'; box.replaceChildren(monogram(company)); };
    if (!logo) { mono(); return box; }
    const bg = String(logo.background || '').toLowerCase();
    const tile = bg === 'light' ? 'tile-light' : bg === 'dark' ? 'tile-dark' : 'tile-any';
    fetchFile('data/postings/' + str(logo.file)).then((f) => {
      const img = h('img', { alt: '' });
      img.addEventListener('error', mono);
      img.src = f.url;
      box.className = `logo ${tile} has-img`;
      box.replaceChildren(img);
    }).catch(mono);
    return box;
  }

  function linkify(text) {
    const out = [];
    const re = /https?:\/\/[^\s<>"'”)\]]+/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      let url = m[0].replace(/[.,;:!?]+$/, '');
      if (m.index > last) out.push(text.slice(last, m.index));
      out.push(h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, url));
      last = m.index + url.length;
      re.lastIndex = last;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }
  // Shell commands (skills/jobs/reference.md "Commands"). An ask's own `command`, and commands found in a context
  // (a fenced ``` block, or a line starting with "$ " plus its backslash continuations), become a monospace block
  // with a Copy button. Display only: the stored text never changes.
  function splitCommands(text) {
    const parts = [];
    const lines = String(text).replace(/\r\n?/g, '\n').split('\n');
    let buf = [];
    const flush = () => {
      const t = buf.join('\n').replace(/^\n+|\s+$/g, '');
      if (t.trim()) parts.push({ text: t });
      buf = [];
    };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      let body = null;
      if (/^\s*```/.test(line)) {
        body = [];
        while (i + 1 < lines.length && !/^\s*```/.test(lines[i + 1])) body.push(lines[++i]);
        i++;                                  // the closing fence (past the end when unclosed)
      } else if (/^\s*\$ /.test(line)) {
        body = [line.replace(/^\s*\$ /, '')];
        while (/\\$/.test(body[body.length - 1]) && i + 1 < lines.length) body.push(lines[++i]);
      }
      if (body == null) { buf.push(line); continue; }
      const cmd = body.join('\n').replace(/^\n+|\s+$/g, '');
      flush();
      if (cmd.trim()) parts.push({ cmd });
    }
    flush();
    return parts;
  }
  // The context as nodes: text keeps its links, commands get a Copy button.
  function richText(text) {
    return splitCommands(text).map((p) => (p.cmd != null ? commandBlock(p.cmd) : h('div', { class: 'pre' }, linkify(p.text))));
  }
  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
    } catch { /* denied or unavailable: fall back below */ }
    // Plain http (the tailnet IP) has no async clipboard; a selected off-screen textarea and execCommand still work.
    const ta = h('textarea', { class: 'clip-buffer', readonly: true, 'aria-hidden': 'true', tabindex: '-1' });
    ta.value = text;
    const back = document.activeElement;
    document.body.append(ta);
    ta.select();
    ta.setSelectionRange(0, text.length);
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    ta.remove();
    if (back && typeof back.focus === 'function') back.focus();
    return ok;
  }
  function commandBlock(cmd) {
    const code = h('code', null, cmd);
    const label = h('span', null, 'Copy');
    let timer = 0;
    const btn = h('button', { type: 'button', class: 'btn small cmd-copy', title: 'Copy the command', 'aria-label': 'Copy the command' },
      icon('copy'), label);
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      const ok = await copyText(cmd);
      if (!ok) {                                // let the user copy by hand: select the command
        const r = document.createRange();
        r.selectNodeContents(code);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
      }
      label.textContent = ok ? 'Copied' : 'Selected, press Cmd+C';
      btn.classList.toggle('done', ok);
      clearTimeout(timer);
      timer = setTimeout(() => { label.textContent = 'Copy'; btn.classList.remove('done'); }, ok ? 1600 : 4000);
    });
    return h('div', { class: 'cmd' }, h('pre', { class: 'cmd-text' }, code), btn);
  }

  function extLink(url, label) {
    const u = safeUrl(url);
    return u ? h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, label || u) : h('span', { class: 'muted' }, label || String(url));
  }
  const bullets = (items) => h('ul', { class: 'bullets' }, items.map((t) => h('li', null, t)));

  function firstSentences(text, n) {
    if (typeof Intl.Segmenter === 'function') {
      const seg = new Intl.Segmenter(undefined, { granularity: 'sentence' });
      const parts = Array.from(seg.segment(text), (s) => s.segment);
      return parts.length <= n ? text : parts.slice(0, n).join('').trim();
    }
    const parts = text.match(/[^.!?]+[.!?]+(\s|$)|[^.!?]+$/g) || [text];
    return parts.length <= n ? text : parts.slice(0, n).join('').trim();
  }

  // A small, safe Markdown renderer for form answers and cover letters: headings, paragraphs, lists, quotes,
  // fenced code, **bold**, *italic*, `code`, [text](https://...) and bare URLs. Everything becomes text nodes.
  function renderMarkdown(md) {
    const root = h('div', { class: 'md' });
    const lines = md.replace(/\r\n?/g, '\n').replace(/<!--[\s\S]*?-->/g, '').split('\n');
    let para = [], list = null, i = 0;
    const flush = () => {
      if (para.length) { root.append(h('p', null, inline(para.join(' ')))); para = []; }
      list = null;
    };
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if (/^```/.test(line)) {
        flush();
        const buf = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
        root.append(h('pre', null, h('code', null, buf.join('\n'))));
      } else if ((m = /^(#{1,6})\s+(.*)$/.exec(line))) {
        flush();
        root.append(h('h' + Math.min(4, m[1].length), null, inline(m[2])));
      } else if ((m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(line))) {
        const ordered = /\d/.test(m[1]);
        if (para.length) { root.append(h('p', null, inline(para.join(' ')))); para = []; }
        if (!list || list.ordered !== ordered) { list = { el: h(ordered ? 'ol' : 'ul'), ordered }; root.append(list.el); }
        list.el.append(h('li', null, inline(m[2])));
      } else if ((m = /^>\s?(.*)$/.exec(line))) {
        flush();
        root.append(h('blockquote', null, inline(m[1])));
      } else if (!line.trim()) {
        flush();
      } else {
        list = null;
        para.push(line.trim());
      }
      i++;
    }
    flush();
    return root;
  }
  function inline(text) {
    const out = [];
    const re = /(\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*([^*\s][^*]*)\*|https?:\/\/[^\s<>)]+)/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) out.push(text.slice(last, m.index));
      if (m[2]) out.push(h('strong', null, m[2]));
      else if (m[3]) out.push(h('code', null, m[3]));
      else if (m[4]) out.push(extLink(m[5], m[4]));
      else if (m[6]) out.push(h('em', null, m[6]));
      else out.push(extLink(m[0]));
      last = re.lastIndex;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }

  // ---------- toasts and dialogs ----------
  function toast(text, kind = 'ok', ms) {
    const el = h('div', { class: `toast ${kind}`, role: kind === 'error' ? 'alert' : 'status' },
      icon(kind === 'error' ? 'alert' : 'checkCircle'), h('span', null, text));
    $('#toasts').append(el);
    setTimeout(() => el.remove(), ms || (kind === 'error' ? 6000 : 2600));
  }

  // One modal at a time. Resolves {ok, value}. `field` adds a text box; `required` keeps Confirm disabled until filled.
  function ask({ title, message, field, confirm = 'OK', danger = false }) {
    const dlg = $('#dialog');
    return new Promise((resolve) => {
      let done = false;
      const finish = (ok) => {
        if (done) return;
        done = true;
        const value = input ? input.value.trim() : '';
        dlg.close();
        resolve({ ok, value });
      };
      const input = field ? h(field.multiline ? 'textarea' : 'input', {
        class: field.multiline ? '' : 'text', placeholder: field.placeholder || '', rows: field.multiline ? 4 : null,
        'aria-label': field.placeholder || title, autocomplete: 'off',
      }) : null;
      if (input && field.value) input.value = field.value;
      const ok = h('button', { type: 'button', class: `btn ${danger ? 'danger' : 'primary'}`, onclick: () => finish(true) }, confirm);
      const sync = () => { ok.disabled = !!(field && field.required && !input.value.trim()); };
      if (input) {
        input.addEventListener('input', sync);
        input.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' && (!field.multiline || e.metaKey || e.ctrlKey) && !ok.disabled) { e.preventDefault(); finish(true); }
        });
      }
      sync();
      dlg.replaceChildren(h('div', { class: 'dlg' },
        h('h2', { id: 'dialog-title' }, title),
        message ? h('p', null, message) : null,
        input,
        h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => finish(false) }, 'Cancel'), ok)));
      // `close` is queued as a task: a late one from the previous dialog must not close this one.
      dlg.onclose = () => { if (!dlg.open) finish(false); };
      dlg.showModal();
      (input || ok).focus();
    });
  }

  function showKeys() {
    const rows = [
      ['1', 'Today'], ['2', 'Listings'], ['3', 'Questions'], ['4','Applied'], ['j / k', 'Next / previous row'], ['Enter', 'Open the row or group'],
      ['/', 'Search the inbox'], ['Esc', 'Back to the list, or leave a text box'], ['r', 'Refresh'],
      ['a / s', 'Approve / Skip the open posting'], ['y / n', 'Yes / No on a yes-no question'],
      ['c', 'Write a comment on the open question'], ['Ctrl or Cmd + Enter', 'Send from a text box'],
      ['← / →', 'Previous / next image in the viewer'], ['?', 'This list'],
    ];
    const dlg = $('#dialog');
    dlg.replaceChildren(h('div', { class: 'dlg' }, h('h2', { id: 'dialog-title' }, 'Keyboard shortcuts'),
      h('div', { class: 'keys' }, rows.map(([k, t]) => [h('span', null, kbd(k)), h('span', null, t)])),
      h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn primary', onclick: () => dlg.close() }, 'Done'))));
    dlg.onclose = null;
    dlg.showModal();
  }

  // Full-screen image viewer: [{rel, caption, source_url, source, relevance}], arrows page, Esc closes.
  function openViewer(items, start = 0, opts = {}) {
    const dlg = $('#viewer');
    let i = start;
    const draw = () => {
      const it = items[i];
      const imgBox = h('div', { class: `vimg ${opts.tall ? 'tall' : ''}` }, remoteImg(it.rel, it.caption || 'Image', '', opts.fresh));
      const src = safeUrl(it.source_url);
      dlg.replaceChildren(h('div', { class: 'vwrap' },
        h('div', { class: 'vtop' },
          h('span', { class: 'small' }, items.length > 1 ? `${i + 1} of ${items.length}` : (opts.title || '')),
          h('span', { class: 'grow' }),
          items.length > 1 ? h('button', { type: 'button', class: 'vbtn', 'aria-label': 'Previous image', onclick: () => go(-1) }, '←') : null,
          items.length > 1 ? h('button', { type: 'button', class: 'vbtn', 'aria-label': 'Next image', onclick: () => go(1) }, '→') : null,
          h('button', { type: 'button', class: 'vbtn', onclick: () => dlg.close() }, 'Close')),
        imgBox,
        (it.caption || it.relevance || src) ? h('div', { class: 'vcap' },
          it.caption ? h('div', null, it.caption) : null,
          it.relevance ? h('div', { class: 'r' }, it.relevance) : null,
          src ? h('div', { class: 'r' }, 'Source: ', extLink(src, it.source || src)) : null) : null));
    };
    const go = (d) => { i = (i + d + items.length) % items.length; draw(); };
    dlg.onkeydown = (e) => {
      if (e.key === 'ArrowRight' && items.length > 1) { e.preventDefault(); go(1); }
      if (e.key === 'ArrowLeft' && items.length > 1) { e.preventDefault(); go(-1); }
    };
    draw();
    dlg.showModal();
  }

  // ---------- routing ----------
  function parseRoute() {
    const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent);
    const id = parts[1] && ID_RE.test(parts[1]) ? parts[1] : null;
    if (parts[0] === 'today') return {tab:'today', id};
    if (parts[0] === 'inbox') return {tab:'inbox', id};
    if (parts[0] === 'applied') return {tab:'applied', id};
    if (parts[0] === 'application') return {tab:S.previewOrigin || 'questions', id, application:true};
    if (parts[0] === 'questions') return { tab: 'questions', id };
    if (parts[0] === 'posting') return { tab: 'inbox', id };
    if (parts[0] === 'pair') return { tab: 'pair', id: null };
    return { tab: 'today', id: null };
  }
  const go = (hash) => { if (location.hash !== hash) location.hash = hash; else render(); };
  const postingHash = (id) => '#/application/' + encodeURIComponent(id);
  const questionHash = (id) => '#/questions/' + encodeURIComponent(id);

  // ---------- render ----------
  function render(opts = {}) {
    const prev = S.route;
    S.route = parseRoute();
    // A merged follow-up id (an old WhatsApp link) shows the thread that holds it; the URL is fixed in place.
    if (S.route.tab === 'questions' && S.route.id && S.loaded.questions) {
      const shown = displayId(S.route.id);
      if (shown !== S.route.id) { history.replaceState(null, '', questionHash(shown)); S.route.id = shown; }
    }
    const routeChanged = !prev || prev.tab !== S.route.tab || prev.id !== S.route.id;
    updateChrome();
    chatChrome();
    const main = $('#main');
    if (!S.token || S.authRefused || S.route.tab === 'pair') {
      S.view = 'pair';
      S.detailSig = null;
      return renderPair(main);
    }
    if (S.route.application) {
      S.view='preview';
      const posting=S.byId.get(S.route.id);
      if(!posting)return main.replaceChildren(h('p',{class:'empty'},S.loaded.postings?'Application not found.':'Loading the application…'));
      const doc=reviewFor(posting);
      main.replaceChildren(h('div',{class:'preview-page stack'},
        h('a',{class:'btn small',href:S.previewBack || '#/questions'},'Back'),postingHeader(posting),payLine(posting),
        reviewCard(posting,doc),posting.status==='submission_unconfirmed'?actionBar(posting,doc):null));
      return;
    }
    const kind = S.route.tab;
    let split = $('.split', main);
    const fresh = !split || S.view !== kind;
    if (fresh) {
      split = h('div', { class: 'split' }, h('section', { class: 'pane-list', 'aria-label': kind === 'inbox' ? 'Postings' : 'Questions' }),
        h('section', { class: 'pane-detail', 'aria-label': 'Detail' }));
      main.replaceChildren(split);
      S.view = kind;
      S.detailSig = null;
    }
    split.classList.toggle('has-detail', !!S.route.id);
    const list = $('.pane-list', split), detail = $('.pane-detail', split);
    if (fresh || opts.data || opts.list) {
      if (kind === 'today') renderToday(list); else if (kind === 'inbox') renderInbox(list); else if (kind === 'applied') renderApplied(list); else renderQuestionList(list);
    }
    if (routeChanged) S.revealPending = !!S.route.id;
    if (S.revealPending && S.route.id && !S.route.application) revealCurrent(list, kind);
    markCurrent(list);
    const sig = detailSignature(kind, S.route.id);
    if (fresh || opts.detail || sig !== S.detailSig || routeChanged) {
      S.detailSig = sig;
      const scroll = routeChanged ? 0 : (WIDE.matches ? detail.scrollTop : window.scrollY);
      if (kind === 'today' || kind === 'inbox' || kind === 'applied' || S.route.application) renderPostingDetail(detail, S.route.id); else renderQuestionDetail(detail, S.route.id);
      // A thread opens at its end (the latest ask, its controls and the composer), like any chat; so does a fresh reply.
      const toEnd = kind === 'questions' && !S.route.application && S.route.id && (routeChanged || S.scrollThreadEnd);
      S.scrollThreadEnd = false;
      if (toEnd) { if (WIDE.matches) detail.scrollTop = detail.scrollHeight; else window.scrollTo(0, document.documentElement.scrollHeight); }
      else if (WIDE.matches) detail.scrollTop = scroll; else if (routeChanged) window.scrollTo(0, 0);
    }
  }

  function detailSignature(kind, id) {
    if (!id) return `${kind}|none|${S.loaded.postings}|${S.loaded.questions}`;
    const rec = kind === 'today' || kind === 'inbox' || kind === 'applied' || S.route.application ? S.byId.get(id) : S.qById.get(id);
    const extra = kind === 'questions' && !S.route.application && rec ? JSON.stringify([conversation(rec).turns, rec.posting_id && S.byId.has(rec.posting_id)]) : '';
    const rv = S.reviews.get(id);
    return `${kind}|${id}|${rec ? JSON.stringify(rec) : 'missing'}|${extra}|${rv ? (rv.data ? 'r' : 'l') : ''}|${S.loaded.postings}|${S.loaded.questions}`;
  }

  function updateChrome() {
    const tab = S.route.tab;
    for (const a of $$('.tabs a')) a.toggleAttribute('aria-current', false);
    const cur = $(`.tabs a[data-tab="${tab}"]`);
    if (cur) cur.setAttribute('aria-current', 'page');
    const open = visibleQuestions().filter((q) => q.status === 'open').length +
      S.postings.filter(p=>!p.application && (p.review_summary?.action==='submit' || p.review_summary?.action==='answer' && !p.review_summary.questions?.length)).length;
    const todayBadge = $('#tbadge'), todayOpen = todayItems().filter(item=>openForBatch(item.record)).length;
    todayBadge.hidden = !todayOpen; todayBadge.textContent = String(todayOpen);
    const badge = $('#qbadge');
    badge.hidden = !open;
    badge.textContent = String(open);
    const appliedBadge=$('#abadge');appliedBadge.hidden=!S.postings.some(p=>p.application?.active);appliedBadge.textContent=String(S.postings.filter(p=>p.application?.active).length);
    $('#btn-pair').toggleAttribute('aria-current', tab === 'pair');
    document.title = open ? `(${open}) Career` : 'Career';
  }

  function markCurrent(list) {
    for (const el of $$('[data-id]', list)) el.setAttribute('aria-current', String(el.dataset.id === S.route.id));
  }

  // Deep links (WhatsApp, j/k) can land on a row inside a closed group: open that group so the row shows.
  function revealCurrent(list, kind) {
    if (kind === 'today') {
      const item=todayItems().find(item=>item.record.id===S.route.id);
      if(!item)return;
      S.revealPending=false;
      if(!openForBatch(item.record) && !S.showCleared){S.showCleared=true;renderToday(list);}
    } else if (kind === 'applied') {
      const posting=S.byId.get(S.route.id);
      if(!posting?.application)return;
      S.revealPending=false;
      const filter=posting.application.active?'active':'closed';
      if(S.appliedFilter!==filter){S.appliedFilter=filter;renderApplied(list);}
    } else if (kind === 'inbox') {
      const p = S.byId.get(S.route.id);
      if (!p) return;                         // not loaded yet: try again when the data arrives
      S.revealPending = false;
      if (!$(`.group [data-id="${CSS.escape(p.id)}"]`, list)) {
        const key = sectionOf(p.status) + '|' + p.company;
        if (S.query.trim()) S.searchCollapsed.delete(key); else S.opened.add(key);
        renderInbox(list);
      }
    } else {
      const q = S.qById.get(S.route.id);
      if (!q) return;
      S.revealPending = false;
      if (q.status !== 'open' && !S.showAnswered) { S.showAnswered = true; renderQuestionList(list); }
    }
    const row = $(`[data-id="${CSS.escape(S.route.id)}"]`, list);
    if (row && WIDE.matches) row.scrollIntoView({ block: 'nearest' });
  }

  function loadState(which, label) {
    if (S.errors[which] && !S.loaded[which]) {
      return h('div', { class: 'empty' }, h('div', { class: 'big' }, "Can't reach the server"), h('div', null, S.errors[which]),
        h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => refreshAll({ announce: true }) }, 'Retry'),
          h('a', { class: 'btn', href: '#/pair' }, 'Pairing')));
    }
    if (!S.loaded[which]) return h('div', { class: 'empty' }, `Loading ${label}…`);
    return null;
  }

  // ---------- inbox ----------
  const SECTIONS = [['review', 'To review'], ['approved', 'Approved'], ['skipped', 'Skipped'], ['applied', 'Applied'], ['other', 'Other']];
  function sectionOf(status) {
    if (status === 'new' || status === 'enriched') return 'review';
    if (status === 'approved' || status === 'tailored' || ['ready', 'submission_unconfirmed', 'filling'].includes(status)) return 'approved';
    if (status === 'skipped') return 'skipped';
    if (['applied', 'interview', 'offer', 'rejected', 'closed'].includes(status)) return 'applied';
    return 'other';
  }
  const cmp = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' });

  function groupByCompany(rows) {
    const m = new Map();
    for (const p of rows) { if (!m.has(p.company)) m.set(p.company, []); m.get(p.company).push(p); }
    const rank = (p) => { const f = fitOf(p); return f ? FIT_RANK[f] : 3; };
    return Array.from(m, ([company, list]) => ({
      company,
      rows: list.sort((a, b) => rank(a) - rank(b) || cmp(a.title, b.title)),
      direct: list.filter((p) => fitOf(p) === 'direct').length,
      logo: list.map(logoOf).find(Boolean) || null,
    })).sort((a, b) => b.direct - a.direct || cmp(a.company, b.company));
  }

  function renderInbox(pane) {
    let search = $('input.search', pane);
    let body = $('.list-body', pane);
    if (!search) {
      search = h('input', { class: 'search', type: 'search', placeholder: 'Company or title  ( / )', 'aria-label': 'Search postings', autocomplete: 'off' });
      search.value = S.query;
      search.addEventListener('input', () => {
        S.query = search.value;
        S.searchCollapsed.clear();
        renderInbox(pane);
        markCurrent(pane);
      });
      body = h('div', { class: 'list-body' });
      pane.replaceChildren(search, body);
    }
    const state = loadState('postings', 'postings');
    const all = S.postings.filter((p) => p.status !== 'variant' && !p.application && p.status !== 'ready');
    if (state) return body.replaceChildren(state);

    const q = S.query.trim().toLowerCase();
    const searching = !!q;
    const match = (p) => String(p.company).toLowerCase().includes(q) || String(p.title).toLowerCase().includes(q);
    const filtered = q ? all.filter(match) : all;
    const mine = filtered;
    const out = actionSections(q ? S.postings.filter(match) : S.postings);

    if (!all.length && !out.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, 'No postings yet'), 'The career agent has not found anything to review.'));
    }
    if (!mine.length && all.length) out.push(h('div', {class:'empty'}, 'No matching postings.'));
    {
      // Act soon: urgency now + week across companies, soonest first. Three or more from one company fold into one line.
      const urgent = mine.map((p) => [p, datesOf(p)]).filter(([, d]) => actSoon(d)).sort(([pa, a], [pb, b]) => {
        if (a.actBy && b.actBy && +a.actBy !== +b.actBy) return a.actBy - b.actBy;
        if (a.actBy && !b.actBy) return -1;
        if (!a.actBy && b.actBy) return 1;
        const da = a.daysLeft == null ? Infinity : a.daysLeft, db = b.daysLeft == null ? Infinity : b.daysLeft;
        return da - db || cmp(pa.company, pb.company);
      });
      if (urgent.length) {
        const dates = new Map(urgent);
        out.push(h('div', { class: 'sec-head' }, icon('alarm'), `Act soon · ${urgent.length}`));
        out.push(foldedGroup(urgent.map(([p]) => p), searching, pane, (p, indent) => actRow(p, dates.get(p), indent),
          (p) => dateChip(actChipText(dates.get(p)), dates.get(p).level), 'reqs'));
      }
      for (const [key, title] of SECTIONS) {
        const rows = mine.filter((p) => sectionOf(p.status) === key);
        if (!rows.length) continue;
        out.push(h('div', { class: 'sec-head' }, `${title} · ${rows.length}`));
        const box = h('div', { class: 'group' });
        for (const g of groupByCompany(rows)) {
          const gk = key + '|' + g.company;
          const open = searching ? !S.searchCollapsed.has(gk) : S.opened.has(gk);
          const hot = g.rows.map(datesOf).filter(actSoon);
          const level = hot.some((d) => d.level === 'now') ? 'now' : 'week';
          box.append(h('button', {
            type: 'button', class: 'company', 'aria-expanded': String(open), 'data-gk': gk,
            'aria-label': `${g.company}, ${g.rows.length} ${g.rows.length === 1 ? 'posting' : 'postings'}`,
            onclick: () => {
              if (searching) { if (open) S.searchCollapsed.add(gk); else S.searchCollapsed.delete(gk); }
              else if (open) S.opened.delete(gk); else S.opened.add(gk);
              renderInbox(pane);
              markCurrent(pane);
              const again = $$('button.company', pane).find((b) => b.dataset.gk === gk);
              if (again) again.focus();
            },
          }, logoView(g.logo, g.company, 40, 8), h('span', { class: 'name' }, g.company),
          hot.length ? h('span', { class: `chip strong ${level}`, title: 'Postings with urgency now or this week' }, icon('alarm'), `${hot.length} act soon`) : null,
          h('span', { class: 'pill' }, String(g.rows.length)), icon('chevron', 'chev')));
          if (open) for (const p of g.rows) box.append(postingRow(p));
        }
        out.push(box);
      }
    }
    if (S.lastRefreshed) out.push(h('div', { class: 'sec-foot' }, `Updated ${fmtTime.format(S.lastRefreshed)} · press r to refresh`));
    body.replaceChildren(...out);
  }

  // An Act-soon list where three or more rows from one company or organizer fold into one line that opens.
  function foldedGroup(rows, searching, pane, rowFor, chipFor, noun) {
    const byCo = new Map();
    for (const p of rows) { if (!byCo.has(p.company)) byCo.set(p.company, []); byCo.get(p.company).push(p); }
    const group = h('div', { class: 'group' });
    const done = new Set();
    for (const p of rows) {
      const mates = byCo.get(p.company);
      if (mates.length < 3) { group.append(rowFor(p, false)); continue; }
      if (done.has(p.company)) continue;
      done.add(p.company);
      const key = p.company;
      const open = searching || S.actOpen.has(key);
      group.append(h('button', { type: 'button', class: 'company', 'aria-expanded': String(open), 'data-gk': 'act|' + key,
        onclick: () => {
          if (S.actOpen.has(key)) S.actOpen.delete(key); else S.actOpen.add(key);
          renderInbox(pane);
          markCurrent(pane);
          const again = $$('button.company', pane).find((b) => b.dataset.gk === 'act|' + key);
          if (again) again.focus();
        },
      }, logoView(logoOf(p), p.company, 28, 6), h('span', { class: 'name' }, `${p.company} · ${mates.length} ${noun}`),
      chipFor(p), icon('chevron', 'chev')));
      if (open) for (const m of mates) group.append(rowFor(m, true));
    }
    return group;
  }

  function actRow(p, d, indent) {
    const row = h('a', { class: `row ${indent ? 'indent' : ''}`, href: '#/posting/'+encodeURIComponent(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' }, h('span', { class: 'title' }, p.title),
        h('span', { class: 'chips' }, dateChip(actChipText(d), d.level), h('span', { class: 'small muted' }, p.company))));
    return rowWithTools(p,row);
  }

  function postingRow(p) {
    const d = datesOf(p);
    const chip = rowChipText(d);
    const img = Array.isArray(p.company_info && p.company_info.images) && p.company_info.images.find((x) => x && str(x.file));
    const flags = arr(p.summary_ai && p.summary_ai.flags).length;
    const variants = (Array.isArray(p.variants) ? p.variants : []).map((v) => v && str(v.label || v.id)).filter(Boolean);
    const row = h('a', { class: 'row indent', href: '#/posting/'+encodeURIComponent(p.id), 'data-id': p.id },
      img ? remoteImg('data/postings/' + str(img.file), '', 'thumb') : null,
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        str(p.location) ? h('span', { class: 'sub' }, p.location) : null,
        variants.length ? h('span', { class: 'sub' }, 'Also posted as: ' + variants.join(', ')) : null,
        h('span', { class: 'chips' }, chip ? dateChip(chip, d.level) : null, fitBadge(fitOf(p)),
          flags ? h('span', { class: 'chip', title: `${flags} flags` }, icon('flag'), String(flags)) : null)));
    return rowWithTools(p,row);
  }

  // ---------- posting detail ----------
  function backButton(hash, label) {
    return h('button', { type: 'button', class: 'back', onclick: () => go(hash) }, icon('chevron'), label);
  }

  function renderPostingDetail(pane, id) {
    if (!id) {
      const n = S.postings.filter((p) => sectionOf(p.status) === 'review').length;
      return pane.replaceChildren(h('div', { class: 'placeholder' }, S.loaded.postings ? `Pick a posting. ${n} postings to review.` : ''));
    }
    const p = S.byId.get(id);
    if (!p) {
      return pane.replaceChildren(backButton(S.route.tab === 'today' ? '#/today' : '#/inbox', S.route.tab === 'today' ? 'Today' : 'Listings'),
        S.loaded.postings ? h('div', { class: 'empty' }, h('div', { class: 'big' }, 'Posting not found'), id) : h('div', { class: 'empty' }, 'Loading…'));
    }
    const images = (Array.isArray(p.company_info && p.company_info.images) ? p.company_info.images : []).filter((x) => x && str(x.file));
    const showReview = showsReview(p);
    const review = showReview ? reviewFor(p) : null;
    const inner = h('div', { class: 'detail-inner stack' },
      h('div', null, backButton(S.route.tab === 'today' ? '#/today' : '#/inbox', S.route.tab === 'today' ? 'Today' : 'Listings'), postingHeader(p), refButton(p), payLine(p)),
      showReview ? h('section',{class:'card'},h('p',null,p.review_summary?.why || p.application?.label || 'Application preview'),h('a',{class:'btn primary',href:postingHash(p.id)},p.application?'What was sent':'Open application preview')) : null,
      images.length ? imageGrid(images) : null,
      p.application ? applicationTimeline(p) : null,
      p.summary_ai ? summaryCard(p.summary_ai) : pendingCard('Summary not generated yet'),
      postingCard(p),
      p.company_info ? companyCard(p.company_info, p.company) : pendingCard('Company research not generated yet'),
      materialsCard(p),
      Array.isArray(p.history) && p.history.length ? historyCard(p.history) : null);
    pane.replaceChildren(inner, actionBar(p, review));
  }

  // Company homepage from the agent's company research, shown under the title.
  const websiteOf = (p) => safeUrl(p && p.company_info && p.company_info.website);

  function payLine(p) {
    const n=p.posting?.pay_normalized;
    if(!n)return p.posting?.pay ? h('p',null,p.posting.pay) : null;
    const span=(a,suffix)=>a[0]===a[1]?'$'+a[0]+suffix:'$'+a[0]+'-$'+a[1]+suffix;
    return h('p',{class:'pay'},(n.unit==='hour'?'':'≈')+span(n.hourly,'/hr')+' · '+(n.unit==='year'?'':'≈')+span(n.yearly,'/yr'),
      h('small',null,' · Posting says: '+p.posting.pay));
  }
  function postingHeader(p) {
    const d = datesOf(p);
    const line = detailLine(d);
    const variants = (Array.isArray(p.variants) ? p.variants : []).filter((v) => v && str(v.label || v.id));
    const r = p.ruling || {};
    return h('div', null,
      h('div', { class: 'd-company' }, logoView(logoOf(p), p.company, 28, 6), p.company),
      h('h1', { class: 'd-title' }, p.title),
      websiteOf(p) ? h('div', { class: 'line website' }, icon('globe'), extLink(websiteOf(p))) : null,
      str(p.location) ? h('div', { class: 'line' }, icon('pin'), p.location) : null,
      (line || d.note) ? h('div', { class: `datebox ${line && line.hard ? d.level : ''}` },
        line ? h('div', { class: `main ${line.hard ? 'hard' : 'soft'}` }, icon(levelIcon(d.level)), line.text) : null,
        d.note ? h('div', { class: 'note' }, d.note) : null,
        !d.note && d.reason && actSoon(d) ? h('div', { class: 'note' }, d.reason) : null) : null,
      variants.length ? h('div', { class: 'line' }, 'Also posted as: ',
        variants.map((v, i) => [i ? ', ' : '', safeUrl(v.url) ? extLink(v.url, str(v.label || v.id)) : str(v.label || v.id)])) : null,
      h('div', { class: 'hstack', style: 'margin-top:8px' }, statusBadge(p.status), fitBadge(fitOf(p)), h('span', { class: 'grow' }),
        safeUrl(p.url) ? h('a', { href: safeUrl(p.url), target: '_blank', rel: 'noopener noreferrer', class: 'small' }, 'Open posting ', icon('external', 'inline-icon')) : null),
      r.decision ? h('div', { class: 'small muted', style: 'margin-top:6px' },
        `Ruled ${r.decision}` + (str(r.reason) ? `: ${r.reason}` : '') + (r.by ? ` (${r.by})` : '')) : null);
  }

  function imageGrid(images) {
    const items = images.map((x) => ({ rel: 'data/postings/' + str(x.file), caption: str(x.caption), source_url: x.source_url, source: str(x.source), relevance: str(x.relevance) }));
    return h('div', { class: `images ${images.length === 1 ? 'one' : ''}` }, items.map((it, i) =>
      h('button', { type: 'button', class: 'imgcard', 'aria-label': it.caption || `Company image ${i + 1}`, onclick: () => openViewer(items, i) },
        h('div', { class: 'frame' }, remoteImg(it.rel, '', '')),
        it.caption ? h('div', { class: 'cap' }, it.caption) : null)));
  }

  function aiLabel(text) { return h('div', { class: 'ai-label' }, icon('cpu'), noDash(text)); }
  const pendingCard = (t) => h('div', { class: 'card muted' }, t);

  function summaryCard(s) {
    const reasons = arr(s.fit_reasons), flags = arr(s.flags);
    const fit = s.fit in FIT_RANK ? s.fit : null;
    return h('div', { class: 'card' },
      aiLabel(str(s.label) || 'AI-generated summary'),
      str(s.text) ? h('p', null, firstSentences(s.text.trim(), 3)) : null,
      fit || reasons.length ? h('div', { class: 'chips' }, fitBadge(fit), reasons.map((r) => h('span', { class: 'chip wrap' }, r))) : null,
      flags.length ? h('div', { class: 'chips' }, flags.map((f) => h('span', { class: 'chip wrap flag' }, /^F-?1/.test(f) ? icon('flag') : null, f))) : null,
      s.model ? h('div', { class: 'tiny faint' }, `model ${s.model}` + (s.generated_at ? ` · ${s.generated_at}` : '')) : null);
  }

  function companyCard(c, company) {
    const facts = [c.hq && `HQ ${c.hq}`, c.size && `size ${c.size}`, c.ats && `ATS ${c.ats}`].filter(Boolean);
    const links = arr(c.sources);
    if (str(c.careers_url) && !links.includes(c.careers_url)) links.push(c.careers_url);
    const recent = arr(c.recent), people = arr(c.people);
    const more = facts.length || recent.length || people.length || links.length;
    return h('div', { class: 'card' },
      aiLabel(str(c.label) || 'AI-researched'),
      safeUrl(c.website) ? h('div',{class:'line website'},icon('globe'),extLink(safeUrl(c.website))) : null,
      str(c.what_they_do) ? h('p', null, c.what_they_do) : null,
      str(c.robotics_work) ? h('p', null, c.robotics_work) : null,
      more ? h('details', null, h('summary', null, `More about ${company}`, icon('chevron', 'chev')),
        h('div', { class: 'inside' },
          facts.length ? h('div', { class: 'small muted' }, facts.join(' · ')) : null,
          recent.length ? [h('div', { class: 'sub-head' }, 'Recent'), bullets(recent)] : null,
          people.length ? [h('div', { class: 'sub-head' }, 'People'), bullets(people)] : null,
          links.length ? [h('div', { class: 'sub-head' }, 'Sources'), h('div', { class: 'linklist' }, links.map((u) => extLink(u)))] : null)) : null);
  }

  function postingCard(p) {
    const b = p.posting;
    let inside;
    if (b && typeof b === 'object') {
      const facts = [b.term && `Term ${b.term}`, b.duration, b.degree && `Degree ${b.degree}`, b.deadline ? `Deadline ${b.deadline}` : 'Deadline not stated', b.team].filter((x) => typeof x === 'string' && x);
      inside = [
        h('div', { class: 'small muted' }, facts.join(' · ')),
        str(b.description) ? h('div', { class: 'pre' }, b.description) : null,
        arr(b.responsibilities).length ? [h('div', { class: 'sub-head' }, 'Responsibilities'), bullets(arr(b.responsibilities))] : null,
        arr(b.requirements).length ? [h('div', { class: 'sub-head' }, 'Requirements'), bullets(arr(b.requirements))] : null,
        arr(b.preferred).length ? [h('div', { class: 'sub-head' }, 'Preferred'), bullets(arr(b.preferred))] : null,
        h('div', { class: 'sub-head' }, 'Work authorization'),
        str(b.work_authorization) ? h('blockquote', { class: 'quote' }, `“${b.work_authorization}”`) : h('div', { class: 'muted' }, 'Posting says nothing.'),
        str(b.pay) ? [h('div', { class: 'sub-head' }, 'Pay'), h('div', null, b.pay)] : null,
        b.fetched_at ? h('div', { class: 'tiny faint' }, `fetched ${b.fetched_at}`) : null,
      ];
    } else {
      inside = [h('div', { class: 'muted' }, 'Posting text not fetched yet.')];
    }
    return h('div', { class: 'card' }, h('details', {open:true},
      h('summary', null, icon('doc', 'inline-icon'), 'Posting text (from the company site)', icon('chevron', 'chev')),
      h('div', { class: 'inside' }, inside)));
  }

  const MATERIAL_ROWS = [
    ['resume_pdf', 'Resume (PDF)'], ['figure_png', 'Figure (PNG)'], ['clip_mp4', 'Clip (MP4)'],
    ['cover_letter_md', 'Cover letter'], ['form_answers_md', 'Form answers'],
  ];
  const APPLY_ROWS = [
    ['form_screenshot', 'Filled form (screenshot)'], ['form_fill_json', 'Form fill (JSON)'],
    ['confirmation_png', 'Confirmation page'], ['confirmation_txt', 'Confirmation text'],
  ];

  function materialsCard(p) {
    const m = (p.materials && typeof p.materials === 'object') ? p.materials : {};
    const rows = MATERIAL_ROWS.map(([k, n]) => [n, str(m[k])]).concat(APPLY_ROWS.filter(([k]) => str(m[k])).map(([k, n]) => [n, str(m[k])]));
    return h('div', { class: 'card' }, h('h2', null, 'Materials'), h('div', null, rows.map(([name, rel]) => materialRow(p, name, rel))));
  }

  function materialRow(p, name, rel) {
    if (!rel) return h('div', { class: 'mat' }, h('span', { class: 'name' }, name), h('span', { class: 'small faint' }, 'not yet generated'));
    const key = p.id + '|' + rel;
    const box = h('div', { class: 'preview', hidden: !S.previews.get(key) });
    const toggle = h('button', { type: 'button', class: 'btn small', 'aria-expanded': String(!!S.previews.get(key)) }, icon('eye'), S.previews.get(key) ? 'Hide' : 'Preview');
    const fill = () => { box.replaceChildren(h('div', { class: 'small muted', style: 'padding:12px' }, 'Loading…')); fillPreview(box, rel, name); };
    toggle.addEventListener('click', () => {
      const open = !S.previews.get(key);
      S.previews.set(key, open);
      box.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
      toggle.replaceChildren(icon('eye'), open ? 'Hide' : 'Preview');
      if (open) fill();
    });
    if (S.previews.get(key)) fill();
    const file = rel.split('/').pop();
    return h('div', { class: 'mat' },
      h('span', { class: 'name' }, name, h('span', { class: 'file' }, file)),
      toggle,
      h('button', { type: 'button', class: 'btn small', onclick: () => openBlob(rel, false) }, icon('external'), 'Open'),
      h('button', { type: 'button', class: 'btn small', 'aria-label': `Download ${file}`, onclick: () => openBlob(rel, true) }, icon('download')),
      box);
  }

  async function openBlob(rel, download) {
    try {
      const f = await fetchFile(rel, true);
      const a = h('a', { href: f.url, target: '_blank', rel: 'noopener' });
      if (download) a.setAttribute('download', rel.split('/').pop());
      document.body.append(a);
      a.click();
      a.remove();
    } catch (e) { toast(`Could not open ${rel.split('/').pop()}: ${e.message}`, 'error'); }
  }

  async function fillPreview(box, rel, title) {
    const ext = (rel.split('.').pop() || '').toLowerCase();
    try {
      const f = await fetchFile(rel, true);
      let el;
      if (ext === 'pdf') el = h('iframe', { src: f.url, title });
      else if (['png', 'jpg', 'jpeg', 'gif', 'webp'].includes(ext)) {
        el = h('img', { src: f.url, alt: title, style: 'cursor:zoom-in' });
        el.addEventListener('click', () => openViewer([{ rel, caption: title }], 0, { tall: true, title }));
      } else if (['mp4', 'mov', 'm4v', 'webm'].includes(ext)) el = h('video', { src: f.url, controls: true, preload: 'metadata' });
      else if (['md', 'markdown'].includes(ext)) el = renderMarkdown(await f.blob.text());
      else if (ext === 'json') {
        let t = await f.blob.text();
        try { t = JSON.stringify(JSON.parse(t), null, 2); } catch { /* show as is */ }
        el = h('div', { class: 'txt' }, t);
      } else if (['txt', 'yml', 'yaml', 'csv', 'log', 'tex'].includes(ext)) el = h('div', { class: 'txt' }, await f.blob.text());
      else el = h('div', { class: 'small muted', style: 'padding:12px' }, 'No inline preview for this file type. Use Open or Download.');
      box.replaceChildren(el);
    } catch (e) {
      box.replaceChildren(h('div', { class: 'warn-line', style: 'padding:12px' }, icon('alert'), `Could not load the file: ${e.message}`));
    }
  }

  function historyCard(items) {
    return h('div', { class: 'card' }, h('h2', null, 'History'),
      h('div', { class: 'history' }, items.map((it) => [h('span', { class: 'at' }, (it && it.at) || ''), h('span', { class: 'ev' }, (it && it.event) || '')])));
  }

  // ---------- review card (port of ApplicationReview.swift) ----------
  function showsReview(p) {
    if (p.status === 'ready' || p.application) return true;
    const m = p.materials || {};
    return sectionOf(p.status) === 'applied' && !!(m.confirmation_png || m.confirmation_txt || p.submission);
  }
  const reviewKey = (p) => [p.status, (p.ruling || {}).submit_approved_at || '', (p.materials || {}).form_fill_json || '', (p.materials || {}).confirmation_txt || ''].join('|');

  function reviewFor(p) {
    const key = reviewKey(p);
    const cur = S.reviews.get(p.id);
    if (cur && cur.key === key) return cur.data;
    const entry = { key, data: null };
    S.reviews.set(p.id, entry);
    loadReview(p).then((data) => {
      if (S.reviews.get(p.id) !== entry) return;
      entry.data = data;
      if (S.route.id === p.id) render({ detail: true });
    });
    return null;
  }

  async function loadReview(p) {
    try {
      const doc = await api('/postings/'+encodeURIComponent(p.id)+'/preview');
      return {...doc, fillDigest:doc.fill_digest, gate:{allowed:doc.can_submit,missing:doc.gate}, fill:{steps:doc.destinations || [],submission_terms:doc.submission_terms}};
    } catch(e) { return {boxes:[], gate:{allowed:false,missing:[e.message]},error:e.message}; }
  }

  function jobRef(p) { return p.ref || 'job: '+p.id+' · '+p.company+' · '+p.title; }
  function rowFacts(p) {
    const url=safeUrl(p.company_info?.website);
    return h('span',{class:'chips row-facts'},url?extLink(url,new URL(url).hostname.replace(/^www\./,'')):null,
      p.posting?.pay_normalized?h('span',{class:'chip'},payLabel(p.posting.pay_normalized)):null);
  }
  function payLabel(n) {
    const range=(a,suffix)=>a?.length?'$'+a[0]+(a[0]===a[1]?'':'-$'+a[1])+suffix:'';
    return (n.unit==='hour'?'':'≈')+range(n.hourly,'/hr')+' · '+(n.unit==='year'?'':'≈')+range(n.yearly,'/yr');
  }

  function rowWithTools(p,row) {
    return h('div',{class:'posting-row-wrap'},row,h('div',{class:'row-tools'},rowFacts(p),refButton(p)));
  }
  function questionRefButton(q) {
    return h('button',{type:'button',class:'btn small',onclick:()=>copyText('question: '+q.id+' · '+q.title)},'Copy ref');
  }
  function refButton(p, compact=false) {
    return h('button',{type:'button',class:'btn small','aria-label':'Copy job reference',title:'Copy job reference',onclick:e=>{e.preventDefault();e.stopPropagation();copyText(jobRef(p));}},compact?icon('copy'):'Copy job reference');
  }

  async function refreshApplication(p) {
    upsertPosting(await api('/postings/'+encodeURIComponent(p.id)));
    S.reviews.delete(p.id); render({data:true,detail:true});
  }

  function enterSends(input, send) {
    input.addEventListener('keydown', e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send();}});
  }

  function reviewCard(p, doc) {
    const card=h('section',{class:'card application-preview','aria-label':'Application preview'},h('h2',null,doc?.submitted ? 'What was sent' : 'Application preview'),refButton(p));
    if(!doc) {card.append(h('p',null,'Loading the application…'));return card;}
    if(doc.error){card.append(h('p',{class:'warn'},doc.error));return card;}
    card.append(h('p',{class:doc.submitted?'green':doc.action==='hold'?'warn':'muted',role:'status'},doc.status_line));
    if(doc.warnings?.length)card.append(h('section',{class:'warn-card'},h('h3',null,'Read before you submit'),h('ul',null,doc.warnings.map(w=>h('li',null,w)))));
    card.append(commentComposer(p,null));
    if(!doc.boxes?.length)card.append(h('p',{class:'muted'},'Nothing was filled for this posting yet.'));
    for(const step of doc.destinations || []) card.append(h('p',null,step.heading),extLink(step.url,step.url));
    let step;
    for(const box of doc.boxes || []) {
      const heading=box.section || box.step_id || 'Application';
      if(heading!==step){step=heading;card.append(h('h3',{class:'preview-section'},heading));}
      card.append(reviewBox(p,box,doc));
    }
    if(doc.info_notes?.length)card.append(h('details',null,h('summary',null,'Reviewer notes ('+doc.info_notes.length+')'),doc.info_notes.map(n=>h('p',{class:'small muted'},n.label+': '+n.text))));
    if(doc.screenshots?.length)card.append(h('section',{class:'preview-shots'},h('h3',null,'Screenshots of the filled form'),doc.screenshots.map((shot,index)=>h('button',{type:'button',class:'btn shot-button',onclick:()=>openViewer(doc.screenshots.map(s=>({rel:s.file,caption:s.caption})),index,{fresh:true})},remoteImg(shot.file,shot.caption,'shot-thumb'),h('span',null,shot.caption)))));
    if(doc.submission_terms)card.append(h('p',null,doc.submission_terms));
    for(const comment of doc.open_comments || [])card.append(h('blockquote',null,(comment.field_name ? comment.field_name+': ' : '')+comment.text));
    if(!doc.read_only) {
      card.append(h('p',{class:'small muted'},'You have reached the end of the application.'));
      if(!doc.can_submit && doc.action!=='submitting')card.append(h('p',{class:'warn'},'Not ready to submit yet: '+(doc.gate?.missing || []).join('; ')));
      card.append(commentComposer(p,null));
      const submit=h('button',{type:'button',class:'btn primary',disabled:!doc.can_submit,onclick:()=>approveSubmit(p,doc.fill_digest)},'Approve submit');
      card.append(submit);
    }
    if(doc.read_only)card.append(commentComposer(p,null));
    if(p.submission?.confirmation) card.append(h('p',null,p.submission.confirmation));
    const confirmation=p.materials?.confirmation_png;
    if(confirmation)card.append(h('button',{type:'button',class:'btn',onclick:()=>openViewer([{rel:confirmation,caption:'Confirmation'}],0,{fresh:true})},'View confirmation'));
    return card;
  }

  function commentComposer(p,box) {
    const area=h('textarea',{'aria-label':box?'Comment on '+box.label:'Comment on this application',rows:2});
    const send=async()=>{
      if(!area.value.trim())return;
      try{await api('/chat',{method:'POST',body:{text:area.value,posting_id:p.id,field_name:box?.name,by:BY}});area.value='';await refreshApplication(p);}
      catch(e){toast(e.message,'error');}
    };
    enterSends(area,send);
    return h('details',{class:'application-comment'},h('summary',null,box?'Comment on '+box.label:'Comment on this application'),area,
      h('p',{class:'small muted'},'Enter sends. Shift+Enter starts a new line.'),h('button',{type:'button',class:'btn',onclick:send},'Send to your agent'));
  }

  function reviewBox(p,box,doc) {
    const field=h('section',{class:'preview-field '+(box.state==='pending'?'needs':''),'data-name':box.name},h('h3',null,box.label+(box.required?' *':'')),
      previewFieldValue(box));
    for(const comment of box.comments || [])field.append(h('p',{class:'your-note'},'Your note: '+comment.text));
    for(const flag of box.flags || [])field.append(h('p',{class:'warn'},flag.text));
    if(box.needs_apply)field.append(h('p',{class:'muted'},'Your agent is applying your text; the read-back value above has not changed yet.'));
    if(doc.read_only)return field;
    const editor=h('div',{hidden:true,class:'field-editor'});
    const input=box.type==='multiselect' ? h('div',{'aria-label':'Edit '+box.label},box.options.map(option=>h('label',null,h('input',{type:'checkbox',value:option,checked:String(box.edit_value ?? box.value ?? '').split('; ').includes(option)}),option))) : box.options?.length ? h('select',{'aria-label':'Edit '+box.label},(!box.required?['',...box.options]:box.options).map(v=>h('option',{value:v},v || 'Leave empty'))) : h('textarea',{'aria-label':'Edit '+box.label,rows:4});
    if(box.type!=='multiselect') input.value=String(box.edit_value ?? box.value ?? '');
    const save=async decision=>{
      try{await api('/postings/'+encodeURIComponent(p.id)+'/review',{method:'POST',body:{name:box.name,decision,value:box.type==='multiselect'?Array.from(input.querySelectorAll('input:checked')).map(el=>el.value).join('; '):input.value,by:BY}});await refreshApplication(p);}
      catch(e){toast(e.message,'error');}
    };
    enterSends(input,()=>save('edit'));
    editor.append(input,h('button',{type:'button',class:'btn primary',onclick:()=>save('edit')},'Use my text'));
    field.append(h('div',{class:'btn-row'},
      !['file','password','checkbox'].includes(box.type)&&!box.human_completed ? h('button',{type:'button',class:'btn',onclick:()=>{editor.hidden=!editor.hidden;if(!editor.hidden)(input.querySelector('input') || input).focus();}},'Edit') : null,
      h('button',{type:'button',class:'btn','aria-label':'Comment on '+box.label,onclick:()=>{const d=field.querySelector('details');d.open=true;d.querySelector('textarea').focus();}},icon('bubble'),'Comment'),
      box.state!=='approved' ? h('button',{type:'button',class:'btn',disabled:box.needs_apply,onclick:()=>save('approve')},!box.required && box.value===''?'Leave it empty':'Approve reply') : null),editor,commentComposer(p,box));
    return field;
  }

  function previewFieldValue(box) {
    const value=String(box.value ?? '');
    if(box.type==='file' && !value)return h('p',{class:'muted'},'No file attached');
    if(box.type==='file' && box.file_link)return h('button',{type:'button',class:'btn',onclick:()=>openViewer([{rel:box.file_link,caption:box.label}],0,{fresh:true})},icon('doc'),value);
    if(box.type==='checkbox')return h('div',{class:'preview-choice'},h('input',{type:'checkbox',checked:value==='Yes',disabled:true}),box.label);
    if(['multiselect','radio'].includes(box.type))return h('div',{class:'preview-choices'},(box.options || []).map(option=>h('label',null,
      h('input',{type:box.type==='radio'?'radio':'checkbox',checked:box.type==='radio'?value===option:value.split('; ').includes(option),disabled:true}),option)));
    return h('div',{class:'preview-value'+(box.type==='textarea'?' essay':'')},value || (box.intentional_empty?'Left empty on purpose':'Empty'),box.type==='select'?icon('chevron'):null);
  }

  function actionSections(rows = S.postings) {
    const out = [];
    for (const [action, title] of [['submit','Ready to submit'],['answer','Needs your answer'],['hold','On hold']]) {
      const matches = rows.filter(p => !p.application && p.review_summary?.action === action);
      if (!matches.length) continue;
      out.push(h('h2', {class:'sec-head'}, title), h('div', {class:'group review-actions'}, matches.map(p =>
        h('div', {class:'review-action'},
          h('a', {class:'row', href:postingHash(p.id), 'data-id':p.id}, h('span', {class:'body'},
            h('strong',null,p.title), h('p',null,p.company), h('span',{class:'small muted'},p.review_summary.why))),
          refButton(p,true),
          action === 'submit' ? h('button',{type:'button',class:'btn primary',onclick:()=>approveFromRow(p)},'Approve submit') : null))));
    }
    return out;
  }

  async function approveFromRow(p) {
    const doc = await loadReview(p);
    S.reviews.set(p.id,{key:reviewKey(p),data:doc});
    S.previewBack=location.hash || '#/questions';S.previewOrigin=S.route.tab;
    history.replaceState(null,'',postingHash(p.id));
    render({data:true,detail:true});
    if (doc.can_submit) await approveSubmit(p,doc.fill_digest);
    else toast(doc.status_line || doc.error || 'The application needs attention.','error');
  }

  const openForBatch = p => ['new','enriched'].includes(p.status);
  function todayItems() {
    return (Array.isArray(S.batch?.items) ? S.batch.items : []).filter(it=>it?.record?.id).map(it=>({
      why:it.why, record:S.byId.get(it.record.id) || it.record
    }));
  }
  function todayRow(item) {
    const p=item.record, dates=datesOf(p);
    const row = h('a',{class:'row'+(openForBatch(p)?'':' cleared'),href:'#/today/'+encodeURIComponent(p.id),'data-id':p.id},
      logoView(logoOf(p),p.company,28,6),h('span',{class:'body'},h('strong',null,p.title),h('p',null,p.company),
        item.why ? h('p',{class:'today-why'},item.why):null,fitBadge(fitOf(p)),
        rowChipText(dates)?dateChip(rowChipText(dates),dates.level):null,h('span',{class:'small muted'},p.status)));
    return rowWithTools(p,row);
  }
  function renderToday(pane) {
    const out=actionSections();
    const state=loadState('batch','the batch');
    if(state)return pane.replaceChildren(...out,state);
    const items=todayItems(), open=items.filter(it=>openForBatch(it.record)), cleared=items.filter(it=>!openForBatch(it.record));
    if(items.length) {
      out.push(h('div',{class:'card today-progress'},h('strong',null,`${cleared.length} of ${items.length} cleared`),
        h('progress',{max:items.length,value:cleared.length,'aria-label':'Batch cleared'}),S.batch.note ? h('p',null,S.batch.note):null));
      if(open.length)out.push(h('h2',{class:'sec-head'},`To clear · ${open.length}`),h('div',{class:'group'},open.map(todayRow)));
      else out.push(h('p',{class:'card'},'Batch cleared. Ask your agent for the next batch.'));
      if(cleared.length)out.push(h('button',{type:'button',class:'company cleared-toggle','aria-expanded':String(S.showCleared),onclick:()=>{
        S.showCleared=!S.showCleared;renderToday(pane);markCurrent(pane);
      }},`${S.showCleared?'Hide':'Show'} cleared · ${cleared.length}`),S.showCleared?h('div',{class:'group'},cleared.map(todayRow)):null);
    } else out.push(h('p',{class:'empty'},'No batch. Ask your agent for the next batch.'));
    if(S.batch?.missing?.length)out.push(h('p',{class:'warn'},'Missing postings: '+S.batch.missing.join(', ')));
    pane.replaceChildren(...out);
  }

  function renderApplied(pane) {
    const all=S.postings.filter(p=>p.application).sort((a,b)=>applicationTime(b)-applicationTime(a));
    const filter=h('select',{'aria-label':'Application filter',onchange:e=>{S.appliedFilter=e.target.value;try{localStorage.setItem('careerapp.applied.filter',S.appliedFilter);}catch{}renderApplied(pane);}},
      h('option',{value:'active'},'Active · '+all.filter(p=>p.application.active).length),h('option',{value:'closed'},'Closed · '+all.filter(p=>!p.application.active).length));
    if(!S.appliedFilter)try{S.appliedFilter=localStorage.getItem('careerapp.applied.filter');}catch{}
    filter.value=S.appliedFilter || 'active';
    const rows=all.filter(p=>p.application.active === (filter.value==='active'));
    pane.replaceChildren(h('h2',null,'Applied'),filter,...rows.map(p=>h('div',{class:'group'},rowWithTools(p,
      h('a',{class:'row applied-row',href:'#/applied/'+encodeURIComponent(p.id),'data-id':p.id},logoView(logoOf(p),p.company,28,6),
        h('span',{class:'body'},h('strong',null,p.title),h('p',null,p.company),h('span',{class:'chip state'},p.application.label),
        p.application.submitted_at?h('p',{class:'small muted'},'Submitted '+turnTime(p.application.submitted_at)):null,
        p.application.timeline?.length?h('p',{class:'small muted'},p.application.timeline[0].event):null))),
      h('a',{class:'btn small',href:postingHash(p.id)},p.application.state==='unconfirmed'?'Inspect attempt':'What was sent'))));
    if(!rows.length)pane.append(h('p',null,all.length?(filter.value==='active'?'No active applications.':'No closed applications.'):'Nothing submitted yet. Applications appear after you approve submit.'));
  }
  function applicationTime(p) { return Date.parse(p.application.timeline?.[0]?.at || p.application.submitted_at || '') || 0; }
  function applicationTimeline(p) {
    const a=p.application;
    return h('section',{class:'card application-timeline'},h('h2',null,'Application'),h('p',{class:'chip'},a.label),
      h('a',{class:'btn',href:postingHash(p.id)},a.state==='unconfirmed'?'Inspect attempt':'What was sent'),
      a.submitted_at?h('p',{class:'small muted'},'Submitted '+turnTime(a.submitted_at)):null,
      h('ol',{class:'timeline'},(a.timeline || []).map(event=>h('li',null,h('time',null,turnTime(event.at)),h('span',null,event.event)))));
  }

  // ---------- action bar ----------
  function actionBar(p, review) {
    const bar = h('div', { class: 'actionbar' });
    const inner = h('div', { class: 'inner' });
    bar.append(inner);
    if (p.coordination_pending) inner.append(h('p', {class:'warn'}, 'Saved; delivery to your agent is pending. Ask your agent to inspect career.py events and read this application.'));
    const st = p.status;
    if (['new', 'enriched', 'approved', 'skipped'].includes(st)) {
      inner.append(h('div', { class: 'btns' },
        h('button', { type: 'button', class: 'btn danger', 'data-key': 's', disabled: st === 'skipped', onclick: () => rule(p, 'skipped') }, icon('x'), 'Skip ', kbd('s')),
        h('button', { type: 'button', class: 'btn primary', 'data-key': 'a', disabled: st === 'approved', onclick: () => rule(p, 'approved') }, icon('check'), 'Approve ', kbd('a'))));
    } else if (st === 'submission_unconfirmed') {
      inner.append(h('button',{type:'button',class:'btn',onclick:()=>confirmApplied(p)},'Confirm applied'));
      inner.append(h('p',{class:'warn'},'Sending is unconfirmed. Inspect the existing tab before resolving the outcome.'),h('button',{type:'button',class:'btn',onclick:async()=>{
        const choice=await ask({title:'Release this uncertain form?',message:'Inspect the existing tab first. If you verify nothing was sent and still want to apply, submit manually there and ask your agent to run confirm. Otherwise record your resolution; the agent will not automatically click Submit again.',field:{placeholder:'What did you verify?',required:true},confirm:'Keep unconfirmed and release'});
        if(!choice.ok)return;
        try{upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}/resolve-uncertain`,{method:'POST',body:{reason:choice.value,by:BY}}));render({data:true});}catch(e){toast(e.message,'error');}
      }},'Release uncertain form'));
    } else if (st === 'ready') {
      inner.append(h('p',null,'Open the application preview to review every field and approve submit.'));
    } else {
      inner.append(h('div', { class: 'status' }, `Status: ${st}`));
    }
    return bar;
  }

  async function rule(p, decision) {
    const skip = decision === 'skipped';
    const res = await ask({
      title: skip ? 'Skip posting' : 'Approve posting',
      message: skip ? 'The reason is stored in the record so the career agent stops surfacing similar postings.' : 'Optional note. It goes into ruling.reason; your agent can read it.',
      field: { placeholder: skip ? 'Why skip? One line.' : 'Note for your agent (optional)', required: skip },
      confirm: skip ? 'Skip' : 'Approve', danger: skip,
    });
    if (!res.ok) return;
    try {
      const rec = await api(`/postings/${encodeURIComponent(p.id)}/ruling`, { method: 'POST', body: { decision, reason: res.value || null, by: BY } });
      upsertPosting(rec);
      toast(skip ? `Skipped: ${p.title}` : `Approved: ${p.title}`);
      if (S.route.tab === 'today') {
        const ordered = todayItems(), index = ordered.findIndex(it=>it.record.id===p.id);
        const next = [...ordered.slice(index+1),...ordered.slice(0,index)].find(it=>openForBatch(it.record));
        go(next ? '#/today/'+encodeURIComponent(next.record.id) : '#/today');
      }
      render({ data: true });
    } catch (e) { toast(e.message, 'error'); }
  }

  async function confirmApplied(p) {
    const result=await ask({title:'Confirm this application was sent?',message:'Only after you submit it yourself. Your agent verifies the confirmation in the existing tab; this never presses Submit.',confirm:'Confirm applied'});
    if(!result.ok)return;
    try { upsertPosting(await api('/postings/'+encodeURIComponent(p.id)+'/confirm',{method:'POST',body:{by:BY}}));render({data:true,detail:true}); }
    catch(e){toast(e.message,'error');}
  }

  async function approveSubmit(p, displayedDigest) {
    const res = await ask({ title: `Submit the application to ${p.company}?`, message: 'Your agent will press Submit.', confirm: 'Approve submit' });
    if (!res.ok) return;
    S.busy = true;
    try {
      upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}/approve-submit`, { method: 'POST', body: { by: BY, fill_digest: displayedDigest } }));
      S.reviews.delete(p.id);
      toast('Submit approval saved. Coordinator delivery is recorded locally.');
    } catch (e) {
      const missing = e.data && Array.isArray(e.data.missing) && e.data.missing.length ? e.data.missing.join('; ') : e.message;
      toast(`Not approved: ${missing}`, 'error', 9000);
      S.reviews.delete(p.id);
    } finally {
      S.busy = false;
      render({ data: true, detail: true });
    }
  }

  // ---------- questions ----------
  // are read as a chain (`follow_up_of` / `superseded_by`) plus their `events`, so both shapes render the same way.
  const TOPICS = [
    ['application', 'Applications', 'plane'], ['profile', 'Profile', 'person'], ['site', 'Website', 'globe'],
    ['github', 'GitHub', 'code'], ['referral', 'Referrals', 'people'], ['other', 'Other', 'question'],
  ];
  const topicOf = (q) => TOPICS.find((t) => t[0] === q.topic) || TOPICS[5];
  const KIND_ICON = { choice: 'list', multiselect:'list', yesno: 'checkCircle', text: 'bubble', confirm: 'seal' };
  const kindOf = (q) => (q && q.kind in KIND_ICON ? q.kind : 'text');
  const answeredByComment = (q) => q.needs_reading === true && q.answer == null;

  // Merged follow-ups are hidden. The server leaves `merged_into` records out of the list and names them in the
  // thread's `merged_from`; until a pair is merged, an original whose follow-up is still listed stands for it.
  function mergedInto(q) {
    const t = str(q.merged_into);
    if (t && t !== q.id) return t;
    if (q.superseded_by && q.superseded_by !== q.id && S.qById.has(q.superseded_by)) return q.superseded_by;
    return null;
  }
  // The record an id stands for: a merged id resolves through `merged_from`, then along the chain to the visible end.
  function displayId(id) {
    let cur = id;
    if (!S.qById.has(cur)) {
      const holder = S.questions.find((q) => Array.isArray(q.merged_from) && q.merged_from.includes(cur));
      if (holder) cur = holder.id;
    }
    for (let i = 0; i < 20; i++) {
      const q = S.qById.get(cur);
      const next = q && mergedInto(q);
      if (!next || !S.qById.has(next)) return cur;
      cur = next;
    }
    return cur;
  }
  const visibleQuestions = () => S.questions.filter((q) => !mergedInto(q));

  // Follow-up contexts written before threads quote the earlier question and the reply; the thread shows both already.
  const stripEcho = (ctx) => (ctx ? ctx.replace(/^Earlier question:[\s\S]*?You said:\s*“[\s\S]*?”\s*/, '').trim() || null : null);

  function userTurnsOf(q) {
    const out = [];
    if (Array.isArray(q.events) && q.events.length) {
      for (const e of q.events) {
        if (!e || (e.answer == null && !str(e.note))) continue;
        out.push({ role: 'user', at: e.at, by: e.by, answer: e.answer == null ? null : String(e.answer), note: str(e.note) });
      }
    } else {
      const notes = Array.isArray(q.notes) ? q.notes.filter((n) => n && str(n.text)) : [];
      for (const n of notes) out.push({ role: 'user', at: n.at, by: n.by, answer: n.with_answer || null, note: n.text });
      if (q.answer != null && !notes.some((n) => n.with_answer === q.answer)) {
        out.push({ role: 'user', at: q.answered_at, by: q.answer_source, answer: String(q.answer), note: null });
      }
      if (!notes.length && q.answer == null && str(q.note)) out.push({ role: 'user', at: q.note_at, by: q.note_by, answer: null, note: q.note });
    }
    if (q.status === 'dismissed') out.push({ role: 'system', at: q.dismissed_at, text: 'Dismissed' });
    return out.sort((a, b) => String(a.at || '').localeCompare(String(b.at || '')));
  }

  // {target, turns, latestAsk}: `target` is the record answers go to and whose status counts. A record that still
  // points at an unmerged original (`follow_up_of`) shows that original's turns first.
  function conversation(q, depth = 0) {
    let turns;
    if (Array.isArray(q.thread) && q.thread.length) {
      turns = q.thread.filter((t) => t && typeof t === 'object').map((t) => {
        if (t.role === 'ask') return { role: 'ask', at: t.at, by: t.by, text: str(t.text) || '', kind: t.kind || q.kind, options: t.options, context: str(t.context), title: str(t.title), command: str(t.command) };
        if (t.role === 'user') {
          const answer = t.answer == null ? null : String(t.answer);
          const note = str(t.note) || str(t.text);
          return { role: 'user', at: t.at, by: t.by, answer, note: note && note !== answer ? note : (answer == null ? note : null) };
        }
        return { role: 'system', at: t.at, text: str(t.text) || String(t.role || '') };
      });
      if (q.status === 'dismissed' && !turns.some((t) => t.role === 'system')) turns.push({ role: 'system', at: q.dismissed_at, text: 'Dismissed' });
    } else {
      turns = [askOf(q, false), ...userTurnsOf(q)];
    }
    const orig = q.follow_up_of && depth < 10 && S.qById.get(q.follow_up_of);
    if (orig && orig.id !== q.id && !(Array.isArray(q.merged_from) && q.merged_from.includes(orig.id))) {
      const first = turns.find((t) => t.role === 'ask');
      if (first) { first.context = stripEcho(first.context); if (!first.title) first.title = q.title; }
      turns = conversation(orig, depth + 1).turns.concat(turns);
    }
    const asks = turns.filter((t) => t.role === 'ask');
    return { target: q, turns, latestAsk: asks[asks.length - 1] || askOf(q, false) };
  }
  function askOf(rec, followUp) {
    return { role: 'ask', at: rec.asked_at, by: rec.by, text: rec.question || '', kind: rec.kind, options: rec.options,
      context: followUp ? stripEcho(str(rec.context)) : str(rec.context), title: followUp ? rec.title : null, command: str(rec.command) };
  }

  function whoAsked(by) {
    if (by === 'career agent') return 'The career agent';
    if (by === 'session' || !str(by)) return 'A session';
    return by.startsWith('agent:') ? 'Agent ' + by.slice(6) : by;
  }
  const fmtClock = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' });
  function turnTime(iso) {
    const d = new Date(iso);
    if (!iso || isNaN(d)) return '';
    return dayStart(d).getTime() === dayStart(new Date()).getTime() ? fmtClock.format(d) : fmtStamp.format(d);
  }
  const via = (by) => (by === 'web' ? 'web' : by === 'phone' ? 'phone' : by === 'session' ? 'a session' : str(by) || '');

  function renderQuestionList(pane) {
    const state = loadState('questions', 'questions');
    if (state) return pane.replaceChildren(state);
    const shown = visibleQuestions();
    const open = shown.filter((q) => q.status === 'open');
    const closed = shown.filter((q) => q.status !== 'open');
    const out = [];
    const answers = h('div');
    out.push(h('details', null, h('summary', {onclick:async()=>{
      try {
        const rows=await api('/answers');
        answers.replaceChildren(...rows.map(row=>{
          const input=h('input',{value:row.value,'aria-label':row.name || 'Saved answer'});
          const error=h('p',{class:'warn'});
          return h('section',null,h('h3',null,row.name || 'Saved answer'),h('p',null,row.scope || 'Earlier saved answer'),input,
            h('button',{type:'button',class:'btn',onclick:async()=>{
              try {await api('/answers/'+row.id,{method:'POST',body:{value:input.value,by:BY}});error.textContent='Saved. Resume an active application to use the change.';}catch(e){error.textContent=e.message;}
            }},'Save answer'),h('button',{type:'button',class:'btn',onclick:()=>{input.value='Ask me every time';}},'Ask me every time'),error);
        }));
      }catch(e){answers.textContent=e.message;}
    }},'Saved answers'),answers));
    const savedAnswers = out.pop();
    const pendingApplications = S.postings.some(p=>!p.application && p.review_summary);
    if (!shown.length && !pendingApplications) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, 'No questions'), 'Nothing from the career agent is waiting on you.'));
    } else if (!open.length && !pendingApplications) {
      out.push(h('div', { class: 'card muted hstack', style: 'margin-top:12px' }, icon('checkCircle', 'inline-icon'), 'Nothing is waiting on you.'));
    }
    for (const [key, title, ic] of TOPICS) {
      const rows = open.filter((q) => topicOf(q)[0] === key);
      if (!rows.length) continue;
      out.push(h('div', { class: 'sec-head' }, icon(ic), `${title} · ${rows.length}`),
        h('div', { class: 'group' }, rows.map((q) => questionRow(q, false))));
    }
    for(const [action,title] of [['answer','Application replies'],['submit','Ready to submit'],['hold','On hold']]) {
      const rows=S.postings.filter(p=>!p.application&&p.review_summary?.action===action && (action!=='answer' || !p.review_summary.questions?.length));
      if(rows.length)out.push(h('div',{class:'sec-head'},title),h('div',{class:'group'},...rows.map(p=>h('div',null,
        h('a',{class:'row',href:postingHash(p.id),'data-id':p.id},h('span',null,h('strong',null,p.title),h('p',null,p.company+' · '+p.review_summary.why))),refButton(p)))));
    }
    out.push(savedAnswers);
    if (closed.length) {
      const toggle = h('button', { type: 'button', class: 'company answered-toggle', 'aria-expanded': String(S.showAnswered),
        onclick: () => { S.showAnswered = !S.showAnswered; renderQuestionList(pane); markCurrent(pane); const t = $('.answered-toggle', pane); if (t) t.focus(); },
      }, icon('tray', 'inline-icon'), h('span', { class: 'name' }, `Answered · ${closed.length}`), icon('chevron', 'chev'));
      out.push(h('div', { class: 'sec-head' }, ''), h('div', { class: 'group' }, toggle, S.showAnswered ? closed.map((q) => questionRow(q, true)) : null));
    }
    if (S.lastRefreshed) out.push(h('div', { class: 'sec-foot' }, `Updated ${fmtTime.format(S.lastRefreshed)} · press r to refresh`));
    pane.replaceChildren(...out);
  }

  function questionRow(q, closedRow) {
    const isOpen = q.status === 'open';
    const c = conversation(q);
    const company = q.posting_id && S.byId.get(q.posting_id) && S.byId.get(q.posting_id).company;
    const last = c.turns[c.turns.length - 1];
    const asks = c.turns.filter((t) => t.role === 'ask').length;
    const lastAt = (last && last.at) || q.asked_at;
    const when = lastAt && relative(lastAt);
    const meta = [closedRow ? topicOf(q)[1] : null, company, asks > 1 ? `${asks} asks` : null,
      when && (last && last.role === 'user' ? `you replied ${when}` : `asked ${when}`)].filter(Boolean).join(' · ');
    let sub;
    if (isOpen) sub = c.latestAsk.text;
    else if (q.status === 'dismissed') sub = 'Dismissed';
    else {
      const u = c.turns.filter((t) => t.role === 'user').pop();
      sub = u ? 'You: ' + [u.answer, u.note].filter(Boolean).join(' · ') : 'Answered';
    }
    const row = h('a', { class: `row ${closedRow ? 'indent' : ''}`, href: questionHash(q.id), 'data-id': q.id },
      h('span', { style: 'margin-top:2px;' + (isOpen ? 'color:var(--accent)' : 'color:var(--fg3)') }, icon(KIND_ICON[kindOf(c.latestAsk)], 'kind')),
      h('span', { class: 'body' },
        h('span', { class: 'title', style: isOpen ? '' : 'font-weight:400' }, q.title),
        h('span', { class: 'clamp2' }, sub),
        meta ? h('span', { class: 'meta' }, meta) : null));
    return h('div',{class:'posting-row-wrap'},row,questionRefButton(q));
  }

  function draftOf(id) {
    if (!S.drafts.has(id)) S.drafts.set(id, { draft: '', comment: '', choice: null, editing: false, changing: false, expanded: false, ctxOpen: {} });
    return S.drafts.get(id);
  }

  function effectLine(q, kind) {
    const to = q.applies_to || {};
    if (to.setup_object) return `Confirm or edit your ${to.setup_object}; it is saved immediately after validation.`;
    if (to.setting) return `Your answer sets ${to.setting}.`;
    if (to.profile_key) return `Your answer is written to profile.yml (${to.profile_key}).`;
    if (to.form_question) return kind === 'confirm' ? `Confirming makes this text the form's answer to “${to.form_question}”.` : `Your answer becomes the form's answer to “${to.form_question}”.`;
    if (to.ruling === 'approve') return 'Yes approves this posting, the same as Approve in the Inbox. No changes nothing.';
    return 'Your answer is kept with the question for the career agent to act on.';
  }

  function renderQuestionDetail(pane, id) {
    if (!id) {
      const n = visibleQuestions().filter((q) => q.status === 'open').length;
      return pane.replaceChildren(h('div', { class: 'placeholder' }, S.loaded.questions ? (n ? `Pick a question. ${n} open.` : 'Nothing is waiting on you.') : ''));
    }
    const q = S.qById.get(id);
    if (!q) {
      return pane.replaceChildren(backButton('#/questions', 'Questions'),
        S.loaded.questions ? h('div', { class: 'empty' }, h('div', { class: 'big' }, 'Question not found'), id) : h('div', { class: 'empty' }, 'Loading…'));
    }
    const d = draftOf(id);
    const isOpen = q.status === 'open';
    const topic = topicOf(q);
    const c = conversation(q);
    const pid = q.posting_id || (q.applies_to && q.applies_to.posting_id);
    const controls = isOpen || d.changing;
    const inner = h('div', { class: 'detail-inner stack' },
      h('div', null, backButton('#/questions', 'Questions'),
        h('div', { class: 'chips' }, h('span', { class: 'chip' }, icon(topic[2]), topic[1]),
          !isOpen ? h('span', { class: `chip ${q.status === 'dismissed' ? '' : 'green'}` }, icon(q.status === 'dismissed' ? 'x' : 'checkCircle'), q.status === 'dismissed' ? 'Dismissed' : 'Answered') : null),
        h('h1', { class: 'd-title', style: 'margin-top:8px' }, q.title),questionRefButton(q)),
      pid ? postingLinkCard(pid) : null,
      threadView(q, c, d, !controls),
      controls ? answerPanel(q, c, d) : resultPanel(q, c, d),
      q.applies_to?.form_question && pid ? h('button',{type:'button',class:'btn',onclick:async()=>{
        const doc=await loadReview(S.byId.get(pid)); S.reviews.set(pid,{key:reviewKey(S.byId.get(pid)),data:doc});
        history.replaceState(null,'',postingHash(pid));render({detail:true});
        const field=[...document.querySelectorAll('.preview-field')].find(el=>el.dataset.name===q.applies_to.form_question);
        const edit=field && [...field.querySelectorAll('button')].find(button=>button.textContent==='Edit');if(edit)edit.click();
      }},'Edit it myself'):null,
      composer(q, c, d));
    pane.replaceChildren(inner);
  }

  // The conversation: agent asks on the left, the user's replies on the right. A closed thread shows its last
  // exchange with the earlier turns folded behind "Show the whole thread".
  function threadView(q, c, d, collapsible) {
    let turns = c.turns;
    let hiddenCount = 0;
    if (collapsible && !d.expanded) {
      const lastAsk = turns.map((t) => t.role).lastIndexOf('ask');
      hiddenCount = Math.max(0, lastAsk);
      turns = turns.slice(lastAsk < 0 ? 0 : lastAsk);
    }
    const box = h('div', { class: 'thread', role: 'log', 'aria-label': 'Conversation' });
    if (hiddenCount) {
      box.append(h('button', { type: 'button', class: 'btn link thread-more', onclick: () => { d.expanded = true; render({ detail: true }); } },
        `Show the whole thread (${hiddenCount} earlier ${hiddenCount === 1 ? 'message' : 'messages'})`));
    } else if (collapsible && d.expanded && c.turns.length > 2) {
      box.append(h('button', { type: 'button', class: 'btn link thread-more', onclick: () => { d.expanded = false; render({ detail: true }); } }, 'Fold the thread'));
    }
    const lastAskIdx = turns.map((t) => t.role).lastIndexOf('ask');
    turns.forEach((t, i) => {
      if (t.role === 'ask') box.append(askBubble(q, t, d, i, i === lastAskIdx));
      else if (t.role === 'user') box.append(userBubble(t));
      else box.append(h('div', { class: 'turn-sys' }, [t.text, turnTime(t.at)].filter(Boolean).join(' · ')));
    });
    return box;
  }

  function askBubble(q, t, d, i, latest) {
    const kind = kindOf(t);
    const ctxKey = `${i}|${t.at || ''}`;
    let ctx = null;
    if (t.context) {
      // a confirm context is the proposed answer itself, so it is never split into commands
      const parts = kind === 'confirm' ? [h('div', { class: 'pre' }, linkify(t.context))] : richText(t.context);
      const long = t.context.length > 1500 && !parts.some((n) => n.classList.contains('cmd'));
      const open = !long || d.ctxOpen[ctxKey] !== false;
      ctx = h('div', { class: 'bubble-ctx' },
        h('div', { class: 'ctx-head' }, kind === 'confirm' ? 'Proposed answer' : 'Context'),
        h('div', { class: 'ctx-body', style: open ? '' : 'max-height:9.5em;overflow:hidden' }, parts),
        long ? h('button', { type: 'button', class: 'btn link', onclick: () => { d.ctxOpen[ctxKey] = !open; render({ detail: true }); } }, open ? 'Show less' : 'Show more') : null);
    }
    return h('div', { class: `turn ask ${latest ? 'latest' : ''}` },
      h('div', { class: 'turn-meta' }, whoAsked(t.by), t.at ? ` · ${turnTime(t.at)}` : ''),
      h('div', { class: 'bubble' },
        t.title && t.title !== q.title ? h('div', { class: 'bubble-title' }, t.title) : null,
        h('div', { class: 'pre' }, linkify(t.text)),
        t.command ? commandBlock(t.command) : null,
        ctx));
  }

  function userBubble(t) {
    return h('div', { class: 'turn user' },
      h('div', { class: 'turn-meta' }, 'You', via(t.by) ? ` · ${via(t.by)}` : '', t.at ? ` · ${turnTime(t.at)}` : ''),
      h('div', { class: 'bubble' },
        t.answer != null ? h('div', { class: 'bubble-answer' }, t.answer) : null,
        t.note ? h('div', { class: 'pre' }, t.note) : null));
  }

  function postingLinkCard(pid) {
    const p = S.byId.get(pid);
    if (!p) return h('div', { class: 'line small' }, icon('doc'), `Posting ${pid}`);
    return h('a', { class: 'linkcard', href: postingHash(pid) },
      logoView(logoOf(p), p.company, 36, 8),
      h('span', { class: 'body', style: 'flex:1;min-width:0' }, h('div', { class: 't' }, p.title), h('div', { class: 's' }, `${p.company} · ${p.status}`)),
      icon('chevron', 'chev'));
  }

  // Controls for the latest ask, under the thread. A text question is answered from the composer itself.
  function answerPanel(q, c, d) {
    const ask = c.latestAsk;
    const kind = kindOf(ask);
    const panel = h('div', { class: `answer-panel ${S.busy ? 'busy' : ''}` });
    panel.append(h('div', { class: 'small muted' }, (d.changing ? 'Change your answer. ' : '') + effectLine(q, kind)));
    if (kind === 'yesno') {
      panel.append(h('div', { class: 'btn-row stack-narrow' },
        h('button', { type: 'button', class: 'btn primary', 'data-key': 'y', onclick: () => sendAnswer(c.target, 'Yes') }, icon('check'), 'Yes ', kbd('y')),
        h('button', { type: 'button', class: 'btn', 'data-key': 'n', onclick: () => sendAnswer(c.target, 'No') }, icon('x'), 'No ', kbd('n'))));
    } else if (kind === 'choice') {
      const opts = arr(ask.options);
      const send = h('button', { type: 'button', class: 'btn primary', disabled: !d.choice, onclick: () => d.choice && sendAnswer(c.target, d.choice) }, 'Send');
      panel.append(h('div', { class: 'options', role: 'group', 'aria-label': 'Options' }, opts.map((o) => h('button', {
        type: 'button', class: 'opt', 'aria-pressed': String(d.choice === o), 'data-label': o,
        onclick: (e) => {
          d.choice = o;
          for (const b of $$('.opt', e.currentTarget.parentNode)) { const sel = b === e.currentTarget; b.setAttribute('aria-pressed', String(sel)); b.replaceChildren(sel ? icon('check') : '', b.dataset.label); }
          send.disabled = false;
        },
      }, d.choice === o ? icon('check') : null, o))), h('div', { class: 'btn-row' }, send));
    } else if (kind === 'multiselect') {
      const opts=arr(ask.options);d.selections ||= [];
      const send=h('button',{type:'button',class:'btn primary',disabled:!d.selections.length,onclick:()=>sendAnswer(c.target,opts.filter(o=>d.selections.includes(o)).join('; '))},'Save choices');
      panel.append(h('div',{class:'options',role:'group','aria-label':'Choose all that apply'},opts.map(o=>h('label',null,
        h('input',{type:'checkbox',checked:d.selections.includes(o),onchange:e=>{d.selections=e.target.checked?[...d.selections,o]:d.selections.filter(v=>v!==o);send.disabled=!d.selections.length;}}),o))),send);
    } else if (kind === 'confirm') {
      if (d.editing) {
        const ta = h('textarea', { class: 'answer-field', rows: 5, 'aria-label': 'Edit the answer' });
        ta.value = d.draft;
        const send = h('button', { type: 'button', class: 'btn primary', disabled: !d.draft.trim(), onclick: () => sendAnswer(c.target, d.draft) }, icon('plane'), 'Use my text');
        ta.addEventListener('input', () => { d.draft = ta.value; send.disabled = !ta.value.trim(); });
        ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && ta.value.trim()) { e.preventDefault(); sendAnswer(c.target, ta.value); } });
        panel.append(ta, h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => { d.editing = false; render({ detail: true }); } }, 'Cancel edit'), send));
      } else {
        panel.append(h('div', { class: 'btn-row stack-narrow' },
          h('button', { type: 'button', class: 'btn primary', 'data-key': 'y', onclick: () => sendAnswer(c.target, 'Confirmed') }, icon('seal'), 'Confirm ', kbd('y')),
          h('button', { type: 'button', class: 'btn', onclick: () => { d.draft = ask.context || ''; d.editing = true; render({ detail: true }); focusField('.answer-field'); } }, icon('pencil'), 'Edit')));
      }
    } else {
      panel.append(h('div', { class: 'small muted' }, 'Write your answer in the box below.'));
    }
    const foot = h('div', { class: 'hstack' }, h('span', { class: 'grow' }));
    if (d.changing) foot.append(h('button', { type: 'button', class: 'btn small', onclick: () => { d.changing = false; d.editing = false; render({ detail: true }); } }, 'Cancel'));
    else if (q.status === 'open') foot.append(h('button', { type: 'button', class: 'btn small danger', 'data-dismiss': c.target.id, title: 'Moves it to Answered without an answer' }, icon('x'), 'Dismiss question'));
    panel.append(foot);
    return panel;
  }

  function resultPanel(q, c, d) {
    const panel = h('div', { class: 'answer-panel quiet' });
    const t = c.target;
    if (answeredByComment(t)) panel.append(h('div', { class: 'small muted' }, 'Answered with a comment. The agent that asked reads it and asks again in this thread if needed.'));
    if (t.apply_error) panel.append(h('div', { class: 'warn-line' }, icon('alert'), `Not applied yet: ${t.apply_error}`));
    else if (t.applied && typeof t.applied === 'object' && t.applied.result) panel.append(h('div', { class: 'small muted hstack' }, icon('checkCircle', 'inline-icon'), t.applied.result));
    const nextOpen = visibleQuestions().find((x) => x.status === 'open' && x.id !== q.id);
    panel.append(h('div', { class: 'hstack' },
      h('button', { type: 'button', class: 'btn small', onclick: () => {
        const kind = kindOf(c.latestAsk);
        d.choice = kind === 'choice' ? t.answer : null;
        d.selections = kind === 'multiselect' ? (t.answer || '').split('; ').filter(Boolean) : [];
        d.editing = false;
        d.changing = true;
        render({ detail: true });
      } }, q.status === 'dismissed' ? 'Answer anyway' : 'Change the answer'),
      h('span', { class: 'grow' }),
      nextOpen ? h('a', { class: 'btn small', href: questionHash(nextOpen.id) }, 'Next open question ', icon('chevron')) : null));
    return panel;
  }

  // The comment box is the composer. Sent alone it answers an open question (a text question takes it as the answer);
  // on an answered one it adds a comment. Pressing an answer button above sends whatever is typed here with it.
  function composer(q, c, d) {
    const t = c.target;
    const kind = kindOf(c.latestAsk);
    const open = t.status === 'open' || d.changing;
    const textAnswer = open && kind === 'text';
    const label = textAnswer ? 'Send answer' : t.status === 'answered' && !d.changing ? 'Add comment' : open ? 'Answer with comment' : 'Send comment';
    const placeholder = textAnswer ? 'Type your answer' : open ? 'Comment (optional). Sent with your answer, or alone.' : 'Add a comment to this thread';
    const ta = h('textarea', { class: 'comment-field', rows: 2, placeholder, 'aria-label': textAnswer ? 'Your answer' : 'Comment' });
    ta.value = d.comment;
    const send = () => (textAnswer ? sendAnswer(t, d.comment) : sendComment(t));
    const btn = h('button', { type: 'button', class: 'btn primary', disabled: !d.comment.trim(), onclick: send }, icon('plane'), label);
    const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight + 2, 320) + 'px'; };
    ta.addEventListener('input', () => { d.comment = ta.value; btn.disabled = !ta.value.trim(); grow(); });
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && ta.value.trim()) { e.preventDefault(); send(); } });
    setTimeout(grow, 0);
    const hint = 'Enter sends. Shift+Enter starts a new line.';
    return h('div', { class: `composer ${S.busy ? 'busy' : ''}` }, ta,
      h('div', { class: 'composer-foot' }, h('span', { class: 'hint' }, kbd('c'), ' ', hint), btn));
  }

  function focusField(sel) { setTimeout(() => { const el = $('.pane-detail ' + sel); if (el) { el.focus(); el.setSelectionRange && el.setSelectionRange(el.value.length, el.value.length); } }, 0); }

  async function sendAnswer(q, answer) {
    const text = String(answer || '').trim();
    if (!text || S.busy) return;
    const d = draftOf(S.route.id || q.id);
    const kind = q.kind;
    const note = kind === 'text' && text === d.comment.trim() ? '' : d.comment.trim();
    S.busy = true;
    render({ detail: true });
    try {
      const nq = await api(`/questions/${encodeURIComponent(q.id)}/answer`, { method: 'POST', body: note ? { answer: text, note, by: BY } : { answer: text, by: BY } });
      upsertQuestion(nq);
      Object.assign(d, { draft: '', comment: '', choice: null, editing: false, changing: false });
      toast(nq.apply_error ? `Saved, not applied yet: ${nq.apply_error}` : `Sent: ${text.length > 40 ? text.slice(0, 40) + '…' : text}`, nq.apply_error ? 'error' : 'ok');
      refreshPostingsQuietly(q);
    } catch (e) { toast(e.message, 'error'); }
    S.busy = false;
    S.scrollThreadEnd = true;
    render({ data: true, detail: true });
  }

  async function sendComment(q) {
    const d = draftOf(S.route.id || q.id);
    const note = d.comment.trim();
    if (!note || S.busy) return;
    S.busy = true;
    render({ detail: true });
    try {
      upsertQuestion(await api(`/questions/${encodeURIComponent(q.id)}/answer`, { method: 'POST', body: { note, by: BY } }));
      Object.assign(d, { comment: '', changing: false });
      toast('Comment sent');
    } catch (e) { toast(e.message, 'error'); }
    S.busy = false;
    S.scrollThreadEnd = true;
    render({ data: true, detail: true });
  }

  async function dismissQuestion(q) {
    const res = await ask({ title: 'Dismiss this question?', message: 'It moves to Answered without an answer. Nothing is written.', confirm: 'Dismiss', danger: true });
    if (!res.ok) return;
    try {
      upsertQuestion(await api(`/questions/${encodeURIComponent(q.id)}/dismiss`, { method: 'POST', body: { by: BY } }));
      toast('Dismissed');
      render({ data: true, detail: true });
    } catch (e) { toast(e.message, 'error'); }
  }

  // An answer can approve a posting or write its form answers: pull that posting again so the Inbox matches.
  function refreshPostingsQuietly(q) {
    const pid = q.posting_id || (q.applies_to && q.applies_to.posting_id);
    if (!pid) return;
    api(`/postings/${encodeURIComponent(pid)}`).then((rec) => { upsertPosting(rec); render({ data: true }); }).catch(() => {});
  }

  // ---------- pair ----------
  function parsePairing(text) {
    const t = String(text || '').trim();
    if (!t) return null;
    if (/^careerapp:/i.test(t) || /[?&]token=/.test(t)) {
      try {
        const code = new URL(t).searchParams.get('code');
        if (code && /^[A-Za-z0-9_.~-]{16,200}$/.test(code)) return { code };
      } catch { /* legacy input below */ }
      let token = null;
      try { token = new URL(t).searchParams.get('token'); } catch { /* fall back to the regex */ }
      if (!token) { const m = /[?&]token=([^&\s#]+)/.exec(t); token = m ? decodeURIComponent(m[1]) : null; }
      return token && /^[A-Za-z0-9_.~-]{16,200}$/.test(token) ? { token } : null;
    }
    return /^[A-Za-z0-9_.~-]{16,200}$/.test(t) ? { token: t } : null;
  }

  function renderPair(main) {
    const paired = !!S.token && !S.authRefused;
    const notifications = h('section',{class:'card notification-settings'});
    if(paired) renderNotificationSettings(notifications);
    const roles=h('section',{class:'card role-settings'});if(paired)renderRoleSettings(roles);
    const status = h('div', { class: 'small muted' });
    const ta = h('textarea', { rows: 3, placeholder: 'careerapp://pair?host=…&code=…  or the token alone', 'aria-label': 'Pairing link or token', autocomplete: 'off', spellcheck: 'false' });
    const pairBtn = h('button', { type: 'button', class: 'btn primary', disabled: true }, icon('link'), 'Pair');
    ta.addEventListener('input', () => { pairBtn.disabled = !ta.value.trim(); status.textContent = ''; });
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!pairBtn.disabled) pairBtn.click(); } });
    pairBtn.addEventListener('click', async () => {
      const pairing = parsePairing(ta.value);
      if (!pairing) { status.className = 'warn-line'; status.replaceChildren(icon('alert'), 'That is not a pairing link or a token.'); return; }
      pairBtn.disabled = true;
      status.className = 'small muted';
      status.textContent = 'Testing the connection…';
      try {
        const token = pairing.code ? (await api('/pair', { method: 'POST', token: pairing.code, body: { code: pairing.code } })).token : pairing.token;
        const health = await api('/health', { token });
        S.token = token;
        S.authRefused = false;
        if (!saveToken(token)) toast('This browser blocks local storage; the pairing lasts until the tab closes.', 'error');
        ta.value = '';
        toast(`Paired: ${health.postings} postings, ${health.questions_open || 0} open questions`);
        if (location.hash === '#/pair' || !location.hash) location.hash = '#/today';
        else render();
        refreshAll();
      } catch (e) {
        pairBtn.disabled = false;
        status.className = 'warn-line';
        status.replaceChildren(icon('alert'), e.status === 401 ? 'The server refused this token. Print a fresh link with serve.py --pair-tailnet, or --pair for configured HTTPS.' : e.message);
      }
    });
    const forget = h('button', { type: 'button', class: 'btn danger', onclick: () => {
      dropToken();
      S.token = '';
      S.authRefused = false;
      dropBlobs();
      setPostings([]); setQuestions([]);
      C.messages=[];C.last=0;C.loaded=false;C.seen=0;
      S.batch = null; S.showCleared = false;
      S.loaded = { postings: false, questions: false, batch: false };
      S.reviews.clear();
      toast('This browser forgot the token.');
      render();
    } }, 'Forget');
    const conn = h('div', { class: 'small muted' });
    if (paired) {
      conn.textContent = 'Checking the connection…';
      api('/health').then((hl) => { conn.className = 'ok-line'; conn.replaceChildren(icon('checkCircle'), `Connected: ${hl.postings} postings, ${hl.questions_open || 0} open questions.`); })
        .catch((e) => { conn.className = 'warn-line'; conn.replaceChildren(icon('alert'), e.message); });
    }
    main.replaceChildren(h('div', { class: 'single stack' },
      h('h1', { class: 'd-title' }, paired ? 'Pairing' : 'Pair this browser'),
      paired ? h('div', { class: 'card' }, h('div', { class: 'pair-status' }, icon('checkCircle'), 'This browser is paired.'), conn,
        h('div', { class: 'btn-row' }, h('a', { class: 'btn primary', href: '#/today' }, 'Go to Today'), forget)) : null,
      S.authRefused ? h('div', { class: 'card warn-line' }, icon('alert'), 'The server refused the saved token. It was probably rotated. Paste a new pairing link below.') : null,
      h('div', { class: 'card' },
        h('h2', null, paired ? 'Pair again' : 'Paste the pairing link'),
        h('ol', { class: 'steps' },
          h('li', null, 'On the Mac or Linux machine, in ', h('code', null, 'your career workspace'), ', run ', h('code', null, '.venv/bin/python tools/serve.py --pair-tailnet'), '.'),
          h('li', null, 'Copy the ', h('code', null, 'careerapp://pair?…'), ' link with its one-time code.'),
          h('li', null, 'Paste it here and press Pair.')),
        ta, status,
        h('div', { class: 'btn-row' }, pairBtn, S.token && !paired ? forget : null),
        h('div', { class: 'hint' }, 'The token stays in this browser’s local storage and is sent only to this page’s own server. It never goes into a URL. Forget removes it.')),
      h('div', { class: 'card small muted' },
        h('div', { class: 'sub-head', style: 'margin-top:0' }, 'About this page'),
        h('p', null, 'The Career web app: Today, Listings, Questions and Applied, using the same server as the phone app.'),
        h('p', null, 'Server: ', extLink(PUBLIC_WEB)),
        h('p', null, `You are on ${location.host}. Each address keeps its own pairing, so pair once per address, with the link from serve.py --pair. The token never goes into a URL. Question links from WhatsApp open here on a laptop and in the phone app on an iPhone.`))));
    if (!paired) setTimeout(() => ta.focus(), 0);
    if(paired)main.append(notifications,roles);
  }

  // ---------- keyboard ----------
  async function renderRoleSettings(box) {
    try {
      const settings=await api('/settings');
      box.replaceChildren(h('h2',null,'Writing and review'),...['drafter','reviewer'].map(role=>{
        const choice=settings[role], options=h('div');
        return h('section',null,h('h3',null,role==='drafter'?'Drafter':'Reviewer'),
          h('p',null,choice?choice.agent+' / '+(choice.model || 'choose a model'):'Choose an agent and model'),
          h('p',{class:'small muted'},role==='drafter'?'Recommended: Claude / Opus':'Recommended: Claude / Sonnet'),
          h('button',{type:'button',class:'btn',onclick:async()=>{
            try {
              const catalog=await api('/models');
              options.replaceChildren(...catalog.models.map(model=>h('button',{type:'button',class:'btn',onclick:async()=>{
                try{await api('/settings',{method:'POST',body:{role,choice:{agent:model.agent,model:model.model}}});renderRoleSettings(box);}catch(e){toast(e.message,'error');}
              }},model.agent+' / '+model.label)),...catalog.errors.map(error=>h('p',{class:'warn'},error.agent+': '+error.error)));
            }catch(e){options.textContent=e.message;}
          }},'Choose '+role),options);
      }));
    }catch(e){box.textContent=e.message;}
  }

  async function renderNotificationSettings(box) {
    try {
      const status=await api('/notifications');
      box.replaceChildren(h('h2',null,'WhatsApp notifications'),h('p',null,status.choice==null?'Would you like WhatsApp notifications for this search?':status.enabled?'On: '+(status.group?.name || 'group setup needs attention'):'Off: everything stays in the app.'),
        ...status.issues.map(issue=>h('p',{class:'warn'},issue)),
        ...[[true,'Yes'],[false,'No']].map(([enabled,label])=>h('button',{type:'button',class:'btn',onclick:async()=>{
          try{await api('/notifications',{method:'POST',body:{enabled}});await renderNotificationSettings(box);}catch(e){toast(e.message,'error');}
        }},label)));
    }catch(e){box.textContent=e.message;}
  }

  function moveRow(delta) {
    const pane = $('.pane-list');
    if (!pane) return;
    const items = $$('a.row, button.company', pane).filter((el) => el.offsetParent !== null);
    if (!items.length) return;
    let i = items.indexOf(document.activeElement);
    if (i < 0) i = items.findIndex((el) => el.getAttribute('aria-current') === 'true');
    const next = items[Math.max(0, Math.min(items.length - 1, i < 0 ? (delta > 0 ? 0 : items.length - 1) : i + delta))];
    next.focus();
    next.scrollIntoView({ block: 'nearest' });
    if (WIDE.matches && next.matches('a.row')) location.hash = next.getAttribute('href');
  }

  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || $('#dialog').open || $('#viewer').open || $('#viewer').open) return;
    const t = e.target;
    const typing = t instanceof Element && t.closest('input, textarea, select, [contenteditable="true"]');
    if (typing) {
      if (e.key === 'Escape') { t.blur(); e.preventDefault(); }
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const detailKey = (k) => { const b = $(`.pane-detail [data-key="${k}"]`); if (b && !b.disabled) { e.preventDefault(); b.click(); return true; } return false; };
    switch (e.key) {
      case '1': e.preventDefault(); go('#/today'); break;
      case '2': e.preventDefault(); go('#/inbox'); break;
      case '3': e.preventDefault(); go('#/questions'); break;
      case '4': e.preventDefault(); go('#/applied'); break;
      case '/': { const s = $('input.search'); if (s) { e.preventDefault(); if (S.route.id && !WIDE.matches) go('#/inbox'); s.focus(); s.select(); } break; }
      case 'r': e.preventDefault(); refreshAll({ announce: true }); break;
      case 'j': e.preventDefault(); moveRow(1); break;
      case 'k': e.preventDefault(); moveRow(-1); break;
      case '?': e.preventDefault(); showKeys(); break;
      case 'c': { const c = $('.pane-detail .comment-field'); if (c) { e.preventDefault(); c.focus(); } break; }
      case 'a': case 's': case 'y': case 'n': detailKey(e.key); break;
      case 'Escape':
        if (S.route.application) {e.preventDefault();go(S.previewBack || '#/questions');}
        else if (S.route.id) { e.preventDefault(); go('#/'+S.route.tab); }
        break;
      default: break;
    }
  });

  const CHAT_SEEN_KEY = 'careerapp.chat.seen';
  const CHAT_POLL_OPEN = 4000, CHAT_POLL_CLOSED = 30000;
  const C = { messages: [], last: 0, loaded: false, open: false, sending: false, error: null, timer: null, seen: readSeen() };

  function readSeen() { try { return JSON.parse(localStorage.getItem(CHAT_SEEN_KEY) || '{}')[S.token.slice(-12)] || 0; } catch { return 0; } }
  function saveSeen(n) { C.seen = n; try { localStorage.setItem(CHAT_SEEN_KEY, JSON.stringify({[S.token.slice(-12)]:n})); } catch { /* storage blocked */ } }
  const chatReady = () => !!S.token && !S.authRefused;
  const chatUnread = () => C.messages.filter((m) => m.from === 'agent' && m.n > C.seen).length;

  function chatBuild() {
    const fab = h('button', { type: 'button', class: 'chat-fab', id: 'chat-fab', 'aria-label': 'Ask your agent', title: 'Ask your agent',
      'aria-expanded': 'false', 'aria-controls': 'chat-panel', hidden: true }, icon('bubble'), h('span', { class: 'chat-badge', id: 'chat-badge', hidden: true }));
    const ta = h('textarea', { rows: 1, placeholder: 'Message', 'aria-label': 'Message', id: 'chat-input', maxlength: 4000 });
    const send = h('button', { type: 'button', class: 'btn primary chat-send', id: 'chat-send', disabled: true }, 'Send');
    const panel = h('section', { class: 'chat-panel', id: 'chat-panel', role: 'dialog', 'aria-label': 'Ask your agent', hidden: true },
      h('header', { class: 'chat-head' },
        h('div', { class: 'chat-title' }, h('div', { class: 't' }, 'Ask your agent'),
          h('div', { class: 's' }, 'One ongoing thread with your agent.')),
        h('button', { type: 'button', class: 'icon-btn', id: 'chat-close', 'aria-label': 'Close chat', title: 'Close (Esc)' }, icon('x'))),
      h('div', { class: 'chat-body', id: 'chat-body', 'aria-live': 'polite' }),
      h('div', { class: 'chat-attach', id: 'chat-attach', hidden: true }),
      h('div', { class: 'chat-foot' },
        h('button', { type: 'button', class: 'icon-btn chat-attach-btn', id: 'chat-attach-btn', title: 'Attach job', 'aria-label': 'Attach job',
          'aria-expanded': 'false', onclick: () => chatAttachToggle() }, icon('link')),
        ta, send));
    document.body.append(fab, panel);
    fab.addEventListener('click', () => chatToggle(!C.open));
    $('#chat-close', panel).addEventListener('click', () => chatToggle(false));
    const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 140) + 'px'; };
    ta.addEventListener('input', () => { send.disabled = C.sending || !ta.value.trim(); grow(); });
    ta.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!send.disabled) chatSend(); }
    });
    send.addEventListener('click', chatSend);
    panel.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); chatToggle(false); } });
  }

  // "Attach job": put a posting's ref (the same line as Copy ref) into the message without copying.
  function chatAttachToggle(force) {
    const box = $('#chat-attach'), btn = $('#chat-attach-btn');
    const open = force != null ? force : box.hidden;
    box.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    if (!open) return;
    const search = h('input', { class: 'text', type: 'search', placeholder: 'Company or title', 'aria-label': 'Find a job' });
    const list = h('div', { class: 'chat-attach-list' });
    const rank = (p) => (['answer','submit'].includes(p.review_summary?.action) ? 0 : p.review_summary ? 1 : p.application ? 2 : ['approved', 'tailored'].includes(p.status) ? 3 : 4);
    const fill = () => {
      const q = search.value.trim().toLowerCase();
      const rows = S.postings.filter((p) => p.status !== 'variant' && (!q || `${p.company} ${p.title}`.toLowerCase().includes(q)))
        .sort((a, b) => rank(a) - rank(b) || cmp(a.company, b.company)).slice(0, 25);
      list.replaceChildren(...(rows.length ? rows.map((p) => h('button', { type: 'button', class: 'chat-attach-row', onclick: () => {
        const ta = $('#chat-input');
        const ref = (p.ref || 'job: '+p.id+' · '+p.company+' · '+p.title);
        ta.value = ta.value.trim() ? `${ta.value.replace(/\s+$/, '')}\n${ref}\n` : `${ref}\n`;
        ta.dispatchEvent(new Event('input'));
        chatAttachToggle(false);
        ta.focus();
      } }, h('span', { class: 't' }, p.title), h('span', { class: 's' }, p.company))) : [h('div', { class: 'small muted' }, 'No match.')]));
    };
    search.addEventListener('input', fill);
    search.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); chatAttachToggle(false); } });
    box.replaceChildren(search, list);
    fill();
    setTimeout(() => search.focus(), 0);
  }

  function chatChrome() {
    const fab = $('#chat-fab');
    if (!fab) return;
    if (C.context !== S.token) {
      C.context = S.token; C.messages = []; C.last = 0; C.loaded = false; C.seen = readSeen(); C.notifications = null;
      $('#chat-input').value = ''; $('#chat-send').disabled = true; chatAttachToggle(false);
    }
    const ready = chatReady();
    fab.hidden = !ready;
    if (!ready && C.open) chatToggle(false);
    const n = C.open ? 0 : chatUnread();
    const badge = $('#chat-badge');
    badge.hidden = !n;
    badge.textContent = String(n);
    fab.setAttribute('aria-label', n ? `Ask your agent, ${n} new ${n === 1 ? 'reply' : 'replies'}` : 'Ask your agent');
  }

  function chatToggle(open) {
    C.open = open;
    const panel = $('#chat-panel'), fab = $('#chat-fab');
    panel.hidden = !open;
    fab.setAttribute('aria-expanded', String(open));
    fab.classList.toggle('open', open);
    document.body.classList.toggle('chat-open', open);
    if (open) {
      chatRender(true);
      chatPoll();
      setTimeout(() => $('#chat-input').focus(), 0);
    } else if (panel.contains(document.activeElement)) {
      fab.focus();
    }
    chatSchedule();
    chatChrome();
  }

  function chatSchedule() {
    clearTimeout(C.timer);
    C.timer = setTimeout(async () => {
      if (document.visibilityState === 'visible') await chatPoll();
      chatSchedule();
    }, C.open ? CHAT_POLL_OPEN : CHAT_POLL_CLOSED);
  }

  function chatMerge(list) {
    const have = new Set(C.messages.map((m) => m.n));
    let added = false;
    for (const m of Array.isArray(list) ? list : []) {
      if (!m || typeof m.n !== 'number' || have.has(m.n)) continue;
      C.messages.push(m);
      have.add(m.n);
      added = true;
    }
    if (added) C.messages.sort((a, b) => a.n - b.n);
    C.last = C.messages.length ? C.messages[C.messages.length - 1].n : 0;
    return added;
  }

  async function chatPoll() {
    if (!chatReady() || S.blockedUntil > Date.now() || C.polling) return;
    C.polling = true;
    try {
      const r = await api('/chat' + (C.last ? `?since=${C.last}` : ''));
      const added = chatMerge(r);
      C.loaded = true;
      C.error = null;
      C.notifications = await api('/notifications');
      if (added || C.open) chatRender(added);
    } catch (e) {
      C.error = e.message;
      if (C.open) chatRender(false);
    }
    C.polling = false;
    chatChrome();
  }

  async function chatSend() {
    const ta = $('#chat-input'), btn = $('#chat-send');
    const text = ta.value.trim();
    if (!text || C.sending) return;
    C.sending = true;
    btn.disabled = true;
    btn.textContent = 'Sending…';
    try {
      const m = await api('/chat', { method: 'POST', body: { text, by: BY } });
      chatMerge([m]);
      ta.value = '';
      ta.style.height = 'auto';
      C.error = null;
      chatRender(true);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      C.sending = false;
      btn.textContent = 'Send';
      btn.disabled = !ta.value.trim();
      ta.focus();
    }
  }

  function chatWhen(at) {
    const d = at ? new Date(at) : null;
    if (!d || Number.isNaN(d.getTime())) return '';
    return (Date.now() - d.getTime() < 20 * 3600 * 1000 ? fmtTime : fmtStamp).format(d);
  }

  function chatRender(scroll) {
    const body = $('#chat-body');
    if (!body || !C.open || document.visibilityState!=='visible') return;
    const nearEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 80;
    const kids = [];
    if (!C.loaded && !C.error) kids.push(h('div', { class: 'chat-empty' }, 'Loading…'));
    else if (!C.messages.length) {
      kids.push(h('div', { class: 'chat-empty' }, h('div', { class: 'big' }, 'Ask anything'),
        'Questions, changes, or something that looks wrong. Your agent replies here.'));
    }
    for (const m of C.messages) {
      const mine = m.from === 'user';
      kids.push(h('div', { class: `turn ${mine ? 'user' : 'ask latest'}`, 'data-n': m.n },
        h('div', { class: 'bubble pre' }, String(m.text || '')),
        h('div', { class: 'turn-meta' }, [mine ? 'You' : 'Your agent', chatWhen(m.at)].filter(Boolean).join(' · ')),
        m.delivery_error ? h('div',{class:'warn-line small'},'Saved; agent delivery failed: '+m.delivery_error.error) : null));
    }
    for (const notice of C.notifications?.messages || []) if(notice.kind!=='chat') kids.push(h('div',{class:'chat-notice small muted'},notice.message));
    for (const issue of C.notifications?.issues || []) kids.push(h('div',{class:'warn-line small'},'WhatsApp: '+issue));
    if (C.error) kids.push(h('div', { class: 'warn-line small' }, icon('alert'), C.error));
    body.replaceChildren(...kids);
    if (scroll || nearEnd) body.scrollTop = body.scrollHeight;
    const top = C.messages.filter((m) => m.from === 'agent').reduce((a, m) => Math.max(a, m.n), 0);
    if (top > C.seen) saveSeen(top);
  }


  document.addEventListener('click',event=>{
    const link=event.target.closest?.('a[href^="#/application/"]');
    if(link && !S.route.application) { S.previewBack=location.hash || '#/questions';S.previewOrigin=S.route.tab; }
  });

  // ---------- boot ----------
  function boot() {
    $('#btn-refresh').append(icon('refresh'));
    $('#btn-keys').append(icon('keyboard'));
    $('#btn-pair').append(icon('gear'));
    $('#btn-refresh').addEventListener('click', () => refreshAll({ announce: true }));
    $('#btn-keys').addEventListener('click', showKeys);
    chatBuild(); chatSchedule();
    window.addEventListener('hashchange', () => render());
    WIDE.addEventListener('change', () => render({ data: true, detail: true }));
    // Refresh foreground data and assets while preserving an open editor or draft.
    let lastStamp, webStamp, polling=false;
    const checkFresh=async()=>{
      if(polling||document.visibilityState!=='visible'||!S.token||S.authRefused)return;
      polling=true;
      try{
        const version=await api('/stamp');
        const editing=document.activeElement?.matches('textarea,input,select') || $('#dialog').open || $('#viewer').open ||
          !!document.querySelector('.field-editor:not([hidden]),details.application-comment[open]') || !!$('#chat-input')?.value ||
          [...S.drafts.values()].some(d=>d.comment || d.draft || d.editing);
        if(webStamp && version.web!==webStamp && !editing){location.reload();return;}
        if(!editing && (lastStamp!==version.stamp || webStamp!==version.web)){
          if(await refreshAll()){lastStamp=version.stamp;webStamp=version.web;}
        }
      }catch{/* Api's auth gate retains refusals; transport failures are checked at the next poll. */}
      finally{polling=false;}
    };
    const back=()=>{if(document.visibilityState==='visible'){checkFresh();chatPoll();}};
    document.addEventListener('visibilitychange',back);
    window.addEventListener('focus',back);
    window.addEventListener('pageshow',event=>{if(event.persisted)back();});
    $('#dialog').addEventListener('close',checkFresh);
    $('#viewer').addEventListener('close',checkFresh);
    setInterval(checkFresh,4000);
    const opening = location.hash.match(/^#\/open\/([A-Za-z0-9_-]+)$/);
    if (opening) return openWithCode(opening[1]);
    render();
    if (S.token) refreshAll();
  }

  // `career.py open` hands this page a one-time code; trade it for the token so nothing is pasted.
  async function openWithCode(code) {
    history.replaceState(null, '', location.pathname + '#/today');
    try {
      const res = await fetch('/web/open', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                             body: JSON.stringify({ code }) });
      const data = res.ok ? await res.json() : null;
      if (data && data.token) {
        S.token = data.token;
        S.authRefused = false;
        if (!saveToken(data.token)) toast('This browser blocks local storage; the pairing lasts until the tab closes.', 'error');
      } else {
        toast('This link has expired. Run career open again.', 'error');
      }
    } catch {
      toast('Could not reach the career server.', 'error');
    }
    render();
    if (S.token) refreshAll();
  }

  // Dismiss lives in the question detail; wire it from a delegated listener so the result card stays simple.
  document.addEventListener('click', (e) => {
    const b = e.target instanceof Element && e.target.closest('[data-dismiss]');
    if (!b) return;
    const q = S.qById.get(b.getAttribute('data-dismiss'));
    if (q) dismissQuestion(q);
  });

  boot();
})();
