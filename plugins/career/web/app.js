// Career web app: Inbox, posting detail, Questions and Pair, for a laptop (or phone) browser.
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
  const TAILNET_WEB = PUBLIC_WEB;
  const TOKEN_KEY = 'careerapp.token';
  const BY = 'web';
  const ID_RE = /^[A-Za-z0-9][A-Za-z0-9-]{0,200}$/;
  const WIDE = window.matchMedia('(min-width: 920px)');

  // ---------- state ----------
  const S = {
    token: readToken(),
    authRefused: false,
    postings: [], byId: new Map(),
    qById: new Map(),
    loaded: { postings: false, questions: false },
    errors: { postings: null, questions: null },
    loading: false,
    lastRefreshed: null,
    query: '',
    opened: new Set(),            // inbox groups opened this session: "<section>|<company>"
    searchCollapsed: new Set(),   // while searching every group starts open; this tracks the ones closed
    actOpen: new Set(),           // folded Act-soon companies opened
    showAnswered: false,
    compOpen: new Map(),
    inboxView: 'jobs',            // 'jobs' | 'competitions', from localStorage at boot          // Competitions buckets the user opened or closed: bucket -> open
    drafts: new Map(),            // question id -> {draft, comment, choice, editing, changing, contextOpen}
    reviews: new Map(),           // posting id -> {key, data|null, loading}
    previews: new Map(),          // "<posting id>|<path>" -> true when the inline preview is open
    route: { tab: 'inbox', id: null },
    view: null,                   // which list the split view shows: 'inbox' | 'questions'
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
    const [p, q] = await Promise.allSettled([api('/postings'), api('/questions')]);
    if (p.status === 'fulfilled') { setPostings(p.value); S.loaded.postings = true; S.errors.postings = null; }
    else S.errors.postings = p.reason.message;
    if (q.status === 'fulfilled') { setQuestions(q.value); S.loaded.questions = true; S.errors.questions = null; }
    else S.errors.questions = q.reason.message;
    if (p.status === 'fulfilled' || q.status === 'fulfilled') {
      S.lastRefreshed = new Date();
      S.authRefused = false;
      // A re-fill or a new status changes the review; reload it on the next render.
      for (const [id, r] of S.reviews) { if (!S.byId.has(id) || r.key !== reviewKey(S.byId.get(id))) S.reviews.delete(id); }
    }
    S.loading = false;
    spin(false);
    if (opts.announce) {
      if (p.status === 'rejected' && q.status === 'rejected') toast(p.reason.message, 'error');
      else toast('Refreshed');
    }
    render({ data: true });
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
  // Shell commands (data/questions/SCHEMA.md "Commands"). An ask's own `command`, and commands found in a context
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
      ['1', 'Inbox'], ['2', 'Questions'], ['j / k', 'Next / previous row'], ['Enter', 'Open the row or group'],
      ['/', 'Search the inbox'], ['v', 'Jobs or Competitions'], ['Esc', 'Back to the list, or leave a text box'], ['r', 'Refresh'],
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
    if (parts[0] === 'questions') return { tab: 'questions', id };
    if (parts[0] === 'posting') return { tab: 'inbox', id };
    if (parts[0] === 'pair') return { tab: 'pair', id: null };
    return { tab: 'inbox', id: null };
  }
  const go = (hash) => { if (location.hash !== hash) location.hash = hash; else render(); };
  const postingHash = (id) => '#/posting/' + encodeURIComponent(id);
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
    const main = $('#main');
    if (!S.token || S.authRefused || S.route.tab === 'pair') {
      S.view = 'pair';
      S.detailSig = null;
      return renderPair(main);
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
      if (kind === 'inbox') renderInbox(list); else renderQuestionList(list);
    }
    if (routeChanged) S.revealPending = !!S.route.id;
    if (S.revealPending && S.route.id) revealCurrent(list, kind);
    markCurrent(list);
    const sig = detailSignature(kind, S.route.id);
    if (fresh || opts.detail || sig !== S.detailSig || routeChanged) {
      S.detailSig = sig;
      const scroll = routeChanged ? 0 : (WIDE.matches ? detail.scrollTop : window.scrollY);
      if (kind === 'inbox') renderPostingDetail(detail, S.route.id); else renderQuestionDetail(detail, S.route.id);
      // A thread opens at its end (the latest ask, its controls and the composer), like any chat; so does a fresh reply.
      const toEnd = kind === 'questions' && S.route.id && (routeChanged || S.scrollThreadEnd);
      S.scrollThreadEnd = false;
      if (toEnd) { if (WIDE.matches) detail.scrollTop = detail.scrollHeight; else window.scrollTo(0, document.documentElement.scrollHeight); }
      else if (WIDE.matches) detail.scrollTop = scroll; else if (routeChanged) window.scrollTo(0, 0);
    }
  }

  function detailSignature(kind, id) {
    if (!id) return `${kind}|none|${S.loaded.postings}|${S.loaded.questions}`;
    const rec = kind === 'inbox' ? S.byId.get(id) : S.qById.get(id);
    const extra = kind === 'questions' && rec ? JSON.stringify([conversation(rec).turns, rec.posting_id && S.byId.has(rec.posting_id)]) : '';
    const rv = kind === 'inbox' && S.reviews.get(id);
    return `${kind}|${id}|${rec ? JSON.stringify(rec) : 'missing'}|${extra}|${rv ? (rv.data ? 'r' : 'l') : ''}|${S.loaded.postings}|${S.loaded.questions}`;
  }

  function updateChrome() {
    const tab = S.route.tab;
    for (const a of $$('.tabs a')) a.toggleAttribute('aria-current', false);
    const cur = $(`.tabs a[data-tab="${tab}"]`);
    if (cur) cur.setAttribute('aria-current', 'page');
    const open = visibleQuestions().filter((q) => q.status === 'open').length;
    const badge = $('#qbadge');
    badge.hidden = !open;
    badge.textContent = String(open);
    $('#btn-pair').toggleAttribute('aria-current', tab === 'pair');
    document.title = open ? `(${open}) Career` : 'Career';
  }

  function markCurrent(list) {
    for (const el of $$('[data-id]', list)) el.setAttribute('aria-current', String(el.dataset.id === S.route.id));
  }

  // Deep links (WhatsApp, j/k) can land on a row inside a closed group: open that group so the row shows.
  function revealCurrent(list, kind) {
    if (kind === 'inbox') {
      const p = S.byId.get(S.route.id);
      if (!p) return;                         // not loaded yet: try again when the data arrives
      S.revealPending = false;
      if ((S.inboxView === 'competitions') !== isComp(p)) { setView(isComp(p) ? 'competitions' : 'jobs', false); renderInbox(list); }
      if (!$(`.group [data-id="${CSS.escape(p.id)}"]`, list) && isComp(p)) {
        S.compOpen.set(compBucket(p), true);
        renderInbox(list);
      } else if (!$(`.group [data-id="${CSS.escape(p.id)}"]`, list)) {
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

  // Jobs | Competitions: one view at a time (remembered per browser). Act soon and the groups follow the view.
  const VIEW_KEY = 'careerapp.inboxView';
  function readView() { try { return localStorage.getItem(VIEW_KEY) === 'competitions' ? 'competitions' : 'jobs'; } catch { return 'jobs'; } }
  function setView(v, persist = true) {
    S.inboxView = v === 'competitions' ? 'competitions' : 'jobs';
    if (persist) { try { localStorage.setItem(VIEW_KEY, S.inboxView); } catch { /* storage blocked: lasts for the tab */ } }
  }

  function renderInbox(pane) {
    let search = $('input.search', pane);
    let body = $('.list-body', pane);
    let seg = $('.segmented', pane);
    if (!search) {
      seg = h('div', { class: 'segmented', role: 'group', 'aria-label': 'Inbox view' });
      search = h('input', { class: 'search', type: 'search', placeholder: 'Company or title  ( / )', 'aria-label': 'Search postings', autocomplete: 'off' });
      search.value = S.query;
      search.addEventListener('input', () => {
        S.query = search.value;
        S.searchCollapsed.clear();
        renderInbox(pane);
        markCurrent(pane);
      });
      body = h('div', { class: 'list-body' });
      pane.replaceChildren(seg, search, body);
    }
    const state = loadState('postings', 'postings');
    const view = S.inboxView;
    const all = S.postings.filter((p) => p.status !== 'variant' && !(isComp(p) && p.status === 'ended'));
    const counts = { jobs: all.filter((p) => !isComp(p)).length, competitions: all.filter(isComp).length };
    seg.replaceChildren(...[['jobs', 'Jobs'], ['competitions', 'Competitions']].map(([v, label]) => h('button', {
      type: 'button', class: 'seg', 'aria-pressed': String(view === v), title: 'Switch view (v)',
      onclick: () => { if (S.inboxView !== v) { setView(v); renderInbox(pane); markCurrent(pane); } },
    }, label, S.loaded.postings ? h('span', { class: 'seg-count num' }, String(counts[v])) : null)));
    search.placeholder = view === 'jobs' ? 'Company or title  ( / )' : 'Competition or organizer  ( / )';
    if (state) return body.replaceChildren(state);

    const q = S.query.trim().toLowerCase();
    const searching = !!q;
    const match = (p) => String(p.company).toLowerCase().includes(q) || String(p.title).toLowerCase().includes(q);
    const filtered = q ? all.filter(match) : all;
    const mine = filtered.filter((p) => (view === 'competitions') === isComp(p));
    const others = filtered.length - mine.length;
    const out = [];

    if (!all.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, 'No postings yet'), 'The career agent has not found anything to review.'));
    } else if (!mine.length) {
      const otherName = view === 'jobs' ? 'Competitions' : 'Jobs';
      out.push(h('div', { class: 'empty' },
        h('div', { class: 'big' }, searching ? 'No matches here' : `No ${view === 'jobs' ? 'job postings' : 'competitions'}`),
        searching ? `Nothing in ${view === 'jobs' ? 'Jobs' : 'Competitions'} matches “${S.query.trim()}”.` : '',
        others ? h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => { setView(view === 'jobs' ? 'competitions' : 'jobs'); renderInbox(pane); markCurrent(pane); } },
          `${others} in ${otherName}`)) : null));
    }

    if (view === 'competitions') {
      // Act soon = competitions whose next deadline falls within three weeks, soonest first, folded by organizer.
      const urgent = mine.filter((p) => compBucket(p) === 'soon').sort((a, b) => (compNext(a).date - compNext(b).date) || cmp(a.title, b.title));
      if (urgent.length) {
        out.push(h('div', { class: 'sec-head' }, icon('alarm'), `Act soon · ${urgent.length}`));
        out.push(foldedGroup(urgent, searching, pane, (p) => compRow(p), (p) => dateChip(compChipText(compNext(p)), compNext(p).level), 'events'));
      }
      const rest = competitionsSection(mine, searching, pane, { skip: ['soon'] });
      if (rest) out.push(...rest);
    } else {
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
    if (searching && mine.length && others) {
      out.push(h('div', { class: 'sec-foot' }, h('button', { type: 'button', class: 'btn link small',
        onclick: () => { setView(view === 'jobs' ? 'competitions' : 'jobs'); renderInbox(pane); markCurrent(pane); } },
      `${others} more ${others === 1 ? 'match' : 'matches'} in ${view === 'jobs' ? 'Competitions' : 'Jobs'}`)));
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
      const key = S.inboxView + '|' + p.company;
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
    return h('a', { class: `row ${indent ? 'indent' : ''}`, href: postingHash(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' }, h('span', { class: 'title' }, p.title),
        h('span', { class: 'chips' }, dateChip(actChipText(d), d.level), h('span', { class: 'small muted' }, p.company))));
  }

  function postingRow(p) {
    const d = datesOf(p);
    const chip = rowChipText(d);
    const img = Array.isArray(p.company_info && p.company_info.images) && p.company_info.images.find((x) => x && str(x.file));
    const flags = arr(p.summary_ai && p.summary_ai.flags).length;
    const variants = (Array.isArray(p.variants) ? p.variants : []).map((v) => v && str(v.label || v.id)).filter(Boolean);
    return h('a', { class: 'row indent', href: postingHash(p.id), 'data-id': p.id },
      img ? remoteImg('data/postings/' + str(img.file), '', 'thumb') : null,
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        str(p.location) ? h('span', { class: 'sub' }, p.location) : null,
        variants.length ? h('span', { class: 'sub' }, 'Also posted as: ' + variants.join(', ')) : null,
        h('span', { class: 'chips' }, chip ? dateChip(chip, d.level) : null, fitBadge(fitOf(p)),
          flags ? h('span', { class: 'chip', title: `${flags} flags` }, icon('flag'), String(flags)) : null)));
  }

  // ---------- competitions (data/postings/SCHEMA.md "Competitions", kind: "competition") ----------
  // Same records and endpoints as job postings. The Inbox gives them their own section below Act soon (never in
  // Act soon): the next deadline first, the organizer where the company goes. Watched lineages and skipped ones sit
  // in collapsed buckets; ended ones are hidden.
  const isComp = (p) => !!p && p.kind === 'competition';
  const compOf = (p) => (p && p.competition && typeof p.competition === 'object' ? p.competition : {});
  const TIER_LABEL = { top: 'top tier', strong: 'strong', event: 'event', 'student-league': 'student league' };
  const TIER_RANK = { top: 0, strong: 1, event: 2, 'student-league': 3 };
  const COMP_BUCKETS = [
    ['soon', 'Next 3 weeks', true], ['later', 'Later', false], ['nodate', 'No date yet', false],
    ['watching', 'Watching', false], ['skipped', 'Skipped', false],
  ];

  function compNext(p) {
    const nd = compOf(p).next_deadline || {};
    const d = parseDay(nd.date) || parseDay(p.posting && p.posting.deadline);
    if (!d) return null;
    const days = daysUntil(d);
    const u = String((p.urgency || {}).level || '').toLowerCase();
    const level = u === 'now' || u === 'week' ? u : days <= 7 ? 'now' : days <= 21 ? 'week' : 'soon';
    return { date: d, days, label: str(nd.label), passed: nd.passed === true || days < 0, level };
  }
  function compChipText(nx) {
    const tail = nx.days < 0 ? 'passed' : nx.days === 0 ? 'today' : `${nx.days} d`;
    return [shortDay(nx.date), tail, nx.label].filter(Boolean).join(' · ');
  }
  function expectedText(c) {
    const e = (c.next_expected && typeof c.next_expected === 'object') ? c.next_expected : {};
    const d = parseDay(e.date);
    const when = d ? (e.approx ? '~' : '') + shortDay(d) : null;
    return [when, str(e.what)].filter(Boolean).join(' · ') || 'next edition not announced';
  }
  const expectedKey = (c) => { const d = parseDay((c.next_expected || {}).date); return d ? +d : Infinity; };
  function compBucket(p) {
    if (p.status === 'watching') return 'watching';
    if (p.status === 'skipped') return 'skipped';
    const nx = compNext(p);
    if (!nx || nx.passed) return 'nodate';
    return nx.days <= 21 ? 'soon' : 'later';
  }
  const compWhere = (p) => (compOf(p).online === true ? 'Online' : str(compOf(p).location) || str(p.location));
  function compStatusChip(p) {
    if (['approved', 'tailored', 'ready'].includes(p.status)) return h('span', { class: 'chip green' }, icon('check'), 'will enter');
    if (['applied', 'interview', 'offer'].includes(p.status)) return h('span', { class: 'chip green' }, icon('plane'), 'registered');
    if (p.status === 'new') return h('span', { class: 'chip' }, 'new');
    return null;
  }
  function tierChip(c) {
    return c.tier in TIER_LABEL ? h('span', { class: `chip ${c.tier === 'top' ? 'strong' : ''}`, title: 'Tier' }, TIER_LABEL[c.tier]) : null;
  }
  function editionChip(c) {
    if (c.edition_status === 'open') return h('span', { class: 'chip green', title: 'Edition status' }, 'open');
    if (c.edition_status === 'announced') return h('span', { class: 'chip', title: 'Edition status' }, 'announced');
    return null;
  }

  function competitionsSection(comps, searching, pane, opts = {}) {
    const skip = new Set(opts.skip || []);
    comps = comps.filter((p) => !skip.has(compBucket(p)));
    if (!comps.length) return null;
    const by = new Map(COMP_BUCKETS.map(([k]) => [k, []]));
    for (const p of comps) by.get(compBucket(p)).push(p);
    const tier = (p) => (compOf(p).tier in TIER_RANK ? TIER_RANK[compOf(p).tier] : 9);
    const byDate = (a, b) => ((compNext(a) || {}).date - (compNext(b) || {}).date) || tier(a) - tier(b) || cmp(a.title, b.title);
    by.get('soon').sort(byDate);
    by.get('later').sort(byDate);
    for (const k of ['nodate', 'watching']) by.get(k).sort((a, b) => expectedKey(compOf(a)) - expectedKey(compOf(b)) || tier(a) - tier(b) || cmp(a.title, b.title));
    by.get('skipped').sort((a, b) => cmp(a.title, b.title));
    const active = comps.length - by.get('watching').length - by.get('skipped').length;
    const box = h('div', { class: 'group' });
    for (const [key, title, openByDefault] of COMP_BUCKETS) {
      const rows = by.get(key);
      if (!rows.length) continue;
      const open = searching || (S.compOpen.has(key) ? S.compOpen.get(key) : openByDefault);
      box.append(h('button', {
        type: 'button', class: 'company bucket', 'aria-expanded': String(open), 'data-gk': 'comp|' + key,
        onclick: () => {
          S.compOpen.set(key, !open);
          renderInbox(pane);
          markCurrent(pane);
          const again = $$('button.company', pane).find((b) => b.dataset.gk === 'comp|' + key);
          if (again) again.focus();
        },
      }, h('span', { class: 'name' }, title), h('span', { class: 'pill' }, String(rows.length)), icon('chevron', 'chev')));
      if (open) for (const p of rows) box.append(key === 'watching' ? watchRow(p) : compRow(p));
    }
    return [h('div', { class: 'sec-head' }, icon('flag'), skip.has('soon') ? 'More competitions' : `Competitions · ${active}`), box];
  }

  function compRow(p) {
    const c = compOf(p);
    const nx = compNext(p);
    const where = compWhere(p);
    return h('a', { class: 'row indent', href: postingHash(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' },
        h('span', { class: 'chips', style: 'margin:0 0 3px' },
          nx && !nx.passed ? dateChip(compChipText(nx), nx.level) : h('span', { class: 'chip' }, icon('calendar'), 'expected ' + expectedText(c))),
        h('span', { class: 'title' }, p.title),
        h('span', { class: 'sub' }, [p.company, where].filter(Boolean).join(' · ')),
        h('span', { class: 'chips' }, compStatusChip(p), tierChip(c), editionChip(c), fitBadge(fitOf(p)),
          c.direct_entry ? h('span', { class: 'chip green', title: c.direct_entry }, 'existing entry') : null)));
  }

  function watchRow(p) {
    const c = compOf(p);
    return h('a', { class: 'row indent', href: postingHash(p.id), 'data-id': p.id },
      logoView(logoOf(p), p.company, 28, 6),
      h('span', { class: 'body' },
        h('span', { class: 'title' }, p.title),
        h('span', { class: 'sub' }, `Next: ${expectedText(c)}`),
        h('span', { class: 'chips' }, h('span', { class: 'small muted' }, p.company), tierChip(c))));
  }

  // ---------- competition detail ----------
  const DATE_ROWS = [
    ['registration_opens', 'Registration opens'], ['registration_deadline', 'Registration closes'],
    ['submission_deadline', 'Submission due'], ['event_start', 'Event starts'], ['event_end', 'Event ends'],
  ];

  function competitionHeader(p) {
    const c = compOf(p);
    const nx = compNext(p);
    const r = p.ruling || {};
    const links = (c.links && typeof c.links === 'object') ? c.links : {};
    let box = null;
    if (nx && !nx.passed) {
      const tail = nx.days === 0 ? 'today' : `${nx.days} ${nx.days === 1 ? 'day' : 'days'} left`;
      const label = nx.label ? nx.label.charAt(0).toUpperCase() + nx.label.slice(1) : 'Next date';
      box = h('div', { class: `datebox ${nx.level === 'now' || nx.level === 'week' ? nx.level : ''}` },
        h('div', { class: 'main hard' }, icon(levelIcon(nx.level)), `${label}: ${fmtLong.format(nx.date)} · ${tail}`));
    } else {
      box = h('div', { class: 'datebox' }, h('div', { class: 'main soft' }, icon('calendar'),
        p.status === 'watching' || c.edition_status === 'between-editions' ? `Between editions. Next: ${expectedText(c)}` : `No date set. Expected: ${expectedText(c)}`));
    }
    return h('div', null,
      h('div', { class: 'd-company' }, logoView(logoOf(p), p.company, 28, 6), p.company),
      h('h1', { class: 'd-title' }, p.title),
      compWhere(p) ? h('div', { class: 'line' }, icon(compOf(p).online ? 'globe' : 'pin'), compWhere(p)) : null,
      box,
      str(c.edition) ? h('div', { class: 'small muted' }, c.edition) : null,
      h('div', { class: 'hstack', style: 'margin-top:8px' }, h('span', { class: 'chip' }, 'competition'), compStatusChip(p) || statusBadge(p.status), tierChip(c), editionChip(c), fitBadge(fitOf(p)),
        h('span', { class: 'grow' }),
        safeUrl(links.register) ? h('a', { href: safeUrl(links.register), target: '_blank', rel: 'noopener noreferrer', class: 'small' }, 'Register ', icon('external')) : null,
        safeUrl(p.url) ? h('a', { href: safeUrl(p.url), target: '_blank', rel: 'noopener noreferrer', class: 'small' }, 'Official page ', icon('external')) : null),
      r.decision ? h('div', { class: 'small muted', style: 'margin-top:6px' },
        (r.decision === 'approved' ? 'Will enter' : 'Skipped') + (str(r.reason) ? `: ${r.reason}` : '') + (r.by ? ` (${r.by})` : '')) : null);
  }

  function competitionCard(p) {
    const c = compOf(p);
    const dates = (c.dates && typeof c.dates === 'object') ? c.dates : {};
    const nx = compNext(p);
    const between = c.edition_status === 'between-editions' || c.edition_status === 'ended';
    const rows = DATE_ROWS.map(([k, label]) => [label, parseDay(dates[k])]).filter(([, d]) => d);
    const timeline = rows.length ? h('div', { class: 'timeline' }, rows.map(([label, d]) => {
      const n = daysUntil(d);
      const isNext = nx && +nx.date === +d && !nx.passed;
      return h('div', { class: `tl-row ${n < 0 ? 'past' : ''} ${isNext ? 'next' : ''}` },
        h('span', { class: 'tl-dot', 'aria-hidden': 'true' }),
        h('span', { class: 'tl-label' }, label),
        h('span', { class: 'tl-date num' }, fmtLong.format(d)),
        h('span', { class: 'tl-rel num' }, n < 0 ? 'passed' : n === 0 ? 'today' : `in ${n} d`));
    })) : h('div', { class: 'small muted' }, 'No dates published for this edition.');
    const facts = [
      ['Prize', c.prize], ['Travel support', c.travel_support], ['Team size', c.team_size], ['Organizer', c.organizer],
      ['Venue', c.venue], ['Cadence', c.edition_cadence],
      ['Next edition', c.next_expected && (between || !nx) ? expectedText(c) : null],
    ].filter(([, v]) => str(v));
    const links = (c.links && typeof c.links === 'object') ? Object.entries(c.links).filter(([, u]) => safeUrl(u)) : [];
    const sources = arr(c.sources);
    const topics = arr(c.topics);
    const basis = c.next_expected && str(c.next_expected.basis);
    return h('div', { class: 'card' },
      h('h2', { class: 'hstack' }, icon('flag', 'inline-icon'), 'Competition'),
      between ? h('div', { class: 'small muted' }, 'These dates belong to the last edition.') : null,
      timeline,
      str(dates.date_note) ? h('div', { class: 'small muted pre' }, linkify(dates.date_note)) : null,
      str(c.direct_entry) ? h('div', { class: 'callout good' }, h('div', { class: 'callout-head' }, icon('checkCircle'), 'Your existing work as an entry'), h('div', null, c.direct_entry)) : null,
      facts.length ? h('dl', { class: 'facts' }, facts.map(([k, v]) => [h('dt', null, k), h('dd', null, linkify(String(v)))])) : null,
      basis && (between || !nx) ? h('div', { class: 'small muted' }, 'Why that date: ', basis) : null,
      h('div', { class: 'sub-head' }, 'Eligibility'),
      str(c.eligibility) ? h('blockquote', { class: 'quote' }, `“${c.eligibility}”`) : h('div', { class: 'muted' }, 'The page says nothing about eligibility.'),
      str(c.f1_note) ? h('div', { class: 'callout' }, h('div', { class: 'callout-head' }, icon('flag'), 'F-1 reading'), h('div', null, c.f1_note)) : null,
      topics.length ? h('div', { class: 'chips' }, topics.map((t) => h('span', { class: 'chip' }, t))) : null,
      links.length ? h('div', { class: 'linklist' }, links.map(([k, u]) => extLink(u, `${k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, ' ')}: ${u}`))) : null,
      sources.length ? h('details', null, h('summary', null, `Sources read (${sources.length})`, icon('chevron', 'chev')),
        h('div', { class: 'inside linklist' }, sources.map((u) => extLink(u)))) : null);
  }

  function renderCompetitionDetail(pane, p) {
    const images = (Array.isArray(p.company_info && p.company_info.images) ? p.company_info.images : []).filter((x) => x && str(x.file));
    const b = p.posting || {};
    const inner = h('div', { class: 'detail-inner stack' },
      h('div', null, backButton('#/inbox', 'Inbox'), competitionHeader(p)),
      images.length ? imageGrid(images) : null,
      p.summary_ai ? summaryCard(p.summary_ai) : pendingCard('Summary not generated yet'),
      competitionCard(p),
      p.company_info ? companyCard(p.company_info, p.company) : null,
      str(b.description) ? h('div', { class: 'card' }, h('details', null,
        h('summary', null, icon('doc', 'inline-icon'), 'Listing text (from the official page)', icon('chevron', 'chev')),
        h('div', { class: 'inside pre' }, b.description))) : null,
      Array.isArray(p.history) && p.history.length ? historyCard(p.history) : null);
    pane.replaceChildren(inner, competitionBar(p));
  }

  function competitionBar(p) {
    const inner = h('div', { class: 'inner' });
    if (p.coordination_pending) inner.append(h('p', {class:'warn'}, 'Saved; delivery to your agent is pending. Ask your agent to inspect career.py events and read this application.'));
    const st = p.status;
    if (['new', 'enriched', 'approved', 'skipped'].includes(st)) {
      inner.append(h('div', { class: 'btns' },
        h('button', { type: 'button', class: 'btn danger', 'data-key': 's', disabled: st === 'skipped', onclick: () => rule(p, 'skipped') }, icon('x'), 'Skip ', kbd('s')),
        h('button', { type: 'button', class: 'btn primary', 'data-key': 'a', disabled: st === 'approved', onclick: () => rule(p, 'approved') }, icon('check'), st === 'approved' ? 'Entering ' : 'Will enter ', kbd('a'))));
    } else if (st === 'watching') {
      inner.append(h('div', { class: 'status' }, 'Watching for the next edition. Nothing to decide yet.'));
    } else {
      inner.append(h('div', { class: 'status' }, ['applied', 'interview', 'offer'].includes(st) ? 'Registered' : `Status: ${st}`));
    }
    return h('div', { class: 'actionbar' }, inner);
  }

  // ---------- posting detail ----------
  function backButton(hash, label) {
    return h('button', { type: 'button', class: 'back', onclick: () => go(hash) }, icon('chevron'), label);
  }

  function renderPostingDetail(pane, id) {
    if (!id) {
      const n = S.postings.filter((p) => !isComp(p) && sectionOf(p.status) === 'review').length;
      const m = S.postings.filter((p) => isComp(p) && sectionOf(p.status) === 'review').length;
      return pane.replaceChildren(h('div', { class: 'placeholder' }, S.loaded.postings ? `Pick a posting. ${n} postings and ${m} competitions to review.` : ''));
    }
    const p = S.byId.get(id);
    if (!p) {
      return pane.replaceChildren(backButton('#/inbox', 'Inbox'),
        S.loaded.postings ? h('div', { class: 'empty' }, h('div', { class: 'big' }, 'Posting not found'), id) : h('div', { class: 'empty' }, 'Loading…'));
    }
    if (isComp(p)) return renderCompetitionDetail(pane, p);
    const images = (Array.isArray(p.company_info && p.company_info.images) ? p.company_info.images : []).filter((x) => x && str(x.file));
    const showReview = showsReview(p);
    const review = showReview ? reviewFor(p) : null;
    const inner = h('div', { class: 'detail-inner stack' },
      h('div', null, backButton('#/inbox', 'Inbox'), postingHeader(p)),
      showReview ? reviewCard(p, review) : null,
      images.length ? imageGrid(images) : null,
      p.summary_ai ? summaryCard(p.summary_ai) : pendingCard('Summary not generated yet'),
      p.company_info ? companyCard(p.company_info, p.company) : pendingCard('Company research not generated yet'),
      postingCard(p),
      materialsCard(p),
      Array.isArray(p.history) && p.history.length ? historyCard(p.history) : null);
    pane.replaceChildren(inner, actionBar(p, review));
  }

  function postingHeader(p) {
    const d = datesOf(p);
    const line = detailLine(d);
    const variants = (Array.isArray(p.variants) ? p.variants : []).filter((v) => v && str(v.label || v.id));
    const r = p.ruling || {};
    return h('div', null,
      h('div', { class: 'd-company' }, logoView(logoOf(p), p.company, 28, 6), p.company),
      h('h1', { class: 'd-title' }, p.title),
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
    return h('div', { class: 'card' }, h('details', null,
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
    if (p.status === 'ready') return true;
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
      if (S.route.tab === 'inbox' && S.route.id === p.id) render({ detail: true });
    });
    return null;
  }

  async function loadReview(p) {
    const r = { fill: null, gate: null, confirmationText: null, reviewText: null, boxes: [], error: null };
    const m = p.materials || {};
    if (p.status === 'ready') {
      try { const review = await api(`/postings/${encodeURIComponent(p.id)}/review`); r.boxes = review.boxes || []; r.fillDigest = review.fill_digest; } catch (e) { r.error = e.message; }
      try { r.fill = await api(`/postings/${encodeURIComponent(p.id)}/fill`); } catch (e) { r.error = e.message; }
      try { r.gate = await api(`/postings/${encodeURIComponent(p.id)}/approve-submit`); } catch { r.gate = {allowed:false, missing:['The server gate is unavailable. Refresh before approval.']}; }
      if (str(m.review_txt)) { try { r.reviewText = (await fileText(m.review_txt)).trim(); } catch { /* optional */ } }
    }
    if (str(m.confirmation_txt)) { try { r.confirmationText = (await fileText(m.confirmation_txt)).trim(); } catch { /* optional */ } }
    return r;
  }

  const needsUser = (row) => String((row && row.status) || '').includes('needs user');
  const fillRows = (fill) => (fill && Array.isArray(fill.rows) ? fill.rows.filter((x) => x && typeof x === 'object') : []);

  function approval(p, review) {
    const at = (p.ruling || {}).submit_approved_at;
    if (at) {
      const filled = review && review.fill && review.fill.filled_at;
      if (!(filled && at < filled)) return { kind: 'approved', at, by: (p.ruling || {}).submit_approved_by };
    }
    if (!review || !review.gate) return { kind: 'loading' };
    if (review.gate.allowed) return { kind: 'allowed' };
    const missing = Array.isArray(review.gate.missing) ? review.gate.missing : [];
    return { kind: 'blocked', reason: missing.length ? missing[0] + (missing.length > 1 ? ` (+${missing.length - 1} more)` : '') : 'The server refused the approval.', missing };
  }

  function sourceText(row) {
    if (needsUser(row)) return row.question ? 'answer in Questions' : 'needs user';
    const s = str(row.source);
    if (!s) return 'none';
    const i = s.indexOf(': ');
    if (i < 0) return s;
    const key = s.slice(i + 2).split('.').pop() || '';
    return `${s.slice(0, i)} · ${key.replace(/_/g, ' ')}`;
  }

  function fieldValue(row) {
    if (needsUser(row)) return h('span', { class: 'warn' }, '● ', row.value != null && row.value !== '' ? String(row.value) : 'needs you');
    let v = row.value;
    if (typeof v === 'boolean') v = v ? 'Yes' : 'No';
    if (v == null || v === '') return h('span', { class: 'faint' }, 'blank');
    v = String(v);
    if (row.type === 'file') v = v.split('/').pop();
    return [v, row.verified ? h('span', { class: 'ok', title: 'verified on the page', 'aria-label': 'verified on the page' }, ' ✓') : null];
  }

  function reviewCard(p, review) {
    const m = p.materials || {};
    const card = h('div', { class: 'card' });
    if (p.status === 'ready') {
      if (review && review.boxes) {
        card.append(h('h2', null, 'Your replies'));
        const pending = review.boxes.filter(box => box.state !== 'approved' || box.needs_apply || (box.flags || []).length);
        if (!pending.length) card.append(h('p', {class:'muted'}, 'Replies reviewed. Standard fields were approved automatically.'));
        for (const box of pending) card.append(reviewBox(p, box));
        const standards = review.boxes.filter(box => !pending.includes(box));
        if (standards.length) card.append(h('div', null, h('h3', null, `${standards.length} approved fields`),
          ...standards.map(box => reviewBox(p, box))));
      }

      const comment = h('textarea', {'aria-label':'Comment on this application', rows:2});
      card.append(h('label', null, 'Comment on this application', comment), h('button', {type:'button', class:'btn', onclick:async()=>{
        try { await api('/chat',{method:'POST',body:{text:comment.value,posting_id:p.id,by:BY}}); comment.value=''; S.reviews.delete(p.id); render({detail:true}); toast('Saved. Submission is on hold until your agent resolves the comment.'); }
        catch(e){toast(e.message,'error');}
      }},'Send to my agent'));
      const r = p.ruling || {};
      card.append(h('h2', { class: 'hstack' }, icon('doc', 'inline-icon'), 'Review application'),
        h('p', { class: 'small muted' }, 'Your agent reviewed the filled form. Review your replies, then approve this application below.'));
      if (r.submit_approved_at) card.append(h('div', { class: 'ok-line' }, icon('seal'), `Submit approved ${stamp(r.submit_approved_at)}` + (r.submit_approved_by ? ` by ${r.submit_approved_by}` : '')));
      const shotRel = str(m.form_screenshot) || (review && review.fill && str(review.fill.screenshot));
      if (shotRel) {
        card.append(h('button', { type: 'button', class: 'shot', 'aria-label': 'Filled form, open full size', onclick: () => openViewer([{ rel: shotRel, caption: 'Filled form: Submit not pressed' }], 0, { tall: true, fresh: true, title: 'Filled form' }) },
          remoteImg(shotRel, '', '', true), h('span', { class: 'badge' }, 'Full size')),
        h('div', { class: 'small muted' }, 'Filled form: Submit not pressed'));
      }
      if (review && review.reviewText) {
        card.append(h('details', null, h('summary', null, 'Review page text (what will be sent)', icon('chevron', 'chev')),
          h('div', { class: 'inside' }, h('div', { class: 'txt mono small muted pre' }, review.reviewText))));
      }
      if (!review) card.append(h('div', { class: 'small muted' }, 'Loading the field list…'));
      else {
        if (review.fill) {
          const f = review.fill;
          const meta = [f.filled_at && `filled ${stamp(f.filled_at)}`, f.submit_control && f.submit_control.text && `stops before “${f.submit_control.text}”`].filter(Boolean);
          if (meta.length) card.append(h('div', { class: 'small muted' }, meta.join(' · ')));
          const rows = fillRows(f);
          const nu = rows.filter(needsUser).length;
          card.append(h('details', null, h('summary', null, 'All read-back fields'), h('div', { class: 'hstack' }, h('h2', null, 'Fields'), h('span', { class: 'grow' }),
            h('span', { class: nu ? 'small warn' : 'small muted' }, nu ? `${nu} of ${rows.length} need you` : `${rows.length} filled`)),
          h('table', { class: 'fields' },
            h('thead', null, h('tr', null, h('th', null, 'Field'), h('th', null, 'Value'), h('th', null, 'Source'))),
            h('tbody', null, rows.map((row) => h('tr', { class: needsUser(row) ? 'needs' : '' },
              h('td', { class: 'label' }, row.label || 'Field'), h('td', null, fieldValue(row)), h('td', { class: 'src' }, sourceText(row))))))));
        } else if (review.error) card.append(h('div', { class: 'warn-line' }, icon('alert'), `Could not load the field list: ${review.error}`));
        else card.append(h('div', { class: 'small muted' }, 'No form_fill.json for this posting yet.'));

      }
    } else {
      const s = p.submission || {};
      card.append(h('h2', { class: 'hstack' }, icon('plane', 'inline-icon'), 'Application submitted'));
      const when = s.confirmed_at || s.submitted_at || s.clicked_at;
      if (when) card.append(h('div', { class: 'small muted' }, `Submitted by the career agent ${stamp(when)}`));
      const line = str(s.confirmation) || str(s.confirmation_text);
      if (line) card.append(h('blockquote', { class: 'quote' }, `“${line}”`));
      if (str(m.confirmation_png)) {
        card.append(h('button', { type: 'button', class: 'shot', 'aria-label': 'Confirmation page, open full size', onclick: () => openViewer([{ rel: m.confirmation_png, caption: 'Confirmation page' }], 0, { tall: true, fresh: true, title: 'Confirmation' }) },
          remoteImg(m.confirmation_png, '', '', true), h('span', { class: 'badge' }, 'Full size')));
      }
      if (review && review.confirmationText) {
        card.append(h('details', null, h('summary', null, 'Confirmation page text', icon('chevron', 'chev')),
          h('div', { class: 'inside' }, h('div', { class: 'txt mono small muted pre' }, review.confirmationText))));
      }
    }
    return card;
  }

  function reviewBox(p, box) {
    const input = h('textarea', {'aria-label': box.label, rows: Math.min(12, Math.max(3, String(box.value || '').length / 80))});
    input.value = String(box.value ?? '');
    const error = h('p', {class:'warn', role:'status'});
    const save = async decision => {
      try {
        await api(`/postings/${encodeURIComponent(p.id)}/review`, {method:'POST', body:{name:box.name, decision, value:input.value, by:BY}});
        S.reviews.delete(p.id);
        upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}`));
        render({data:true, detail:true});
      } catch (e) { error.textContent = e.message; }
    };
    return h('section', {class:'review-box'}, h('h3', null, box.label),
      ...(box.flags || []).map(flag => h('p', {class:'warn'}, `${flag.severity}: ${flag.text}`)), input,
      box.needs_apply ? h('p', {class:'muted'}, 'Your agent must apply this edit and read it back before submission.') : null,
      h('div', {class:'btns'}, h('button', {type:'button', class:'btn', onclick:()=>save('edit')}, 'Use my edit'),
        h('button', {type:'button', class:'btn primary', disabled:box.needs_apply, onclick:()=>save('approve')}, 'Approve reply')), error);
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
      inner.append(h('p',{class:'warn'},'Sending is unconfirmed. Inspect the existing tab before resolving the outcome.'),h('button',{type:'button',class:'btn',onclick:async()=>{
        const choice=await ask({title:'Release this uncertain form?',message:'Inspect the existing tab first. If you verify nothing was sent and still want to apply, submit manually there and ask your agent to run confirm. Otherwise record your resolution; the agent will not automatically click Submit again.',field:{placeholder:'What did you verify?',required:true},confirm:'Keep unconfirmed and release'});
        if(!choice.ok)return;
        try{upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}/resolve-uncertain`,{method:'POST',body:{reason:choice.value,by:BY}}));render({data:true});}catch(e){toast(e.message,'error');}
      }},'Release uncertain form'));
    } else if (st === 'ready') {
      const a = approval(p, review);
      for (const step of review?.fill?.steps || []) inner.append(h('p',{class:'small'},`${step.heading || step.label}: ${step.url}`));
      if(review?.fill?.submission_terms)inner.append(h('p',null,review.fill.submission_terms));
      if (a.kind === 'blocked') inner.append(h('div', { class: 'warn-line gate', title: a.missing.join('\n') }, icon('alert'), a.reason));
      if (a.kind === 'approved') inner.append(h('div', { class: 'ok-line gate' }, icon('seal'), `Approved ${stamp(a.at)}: approval saved`));
      inner.append(h('div', { class: 'btns' },
        h('button', { type: 'button', class: 'btn primary', 'data-key': 'a', disabled: a.kind !== 'allowed' || S.busy, onclick: () => approveSubmit(p) },
          icon('seal'), a.kind === 'loading' ? 'Checking…' : a.kind === 'approved' ? 'Submit approved' : 'Approve submit')));
    } else {
      inner.append(h('div', { class: 'status' }, `Status: ${st}`));
    }
    return bar;
  }

  async function rule(p, decision) {
    const skip = decision === 'skipped';
    const comp = isComp(p);
    const res = await ask(comp ? {
      title: skip ? 'Skip this competition' : 'Enter this competition?',
      message: skip ? 'The reason is stored in the record so the career agent stops surfacing similar competitions.' : 'Marks it as one you will enter. Optional note, kept in ruling.reason.',
      field: { placeholder: skip ? 'Why skip? One line.' : 'Note (optional), e.g. which entry or team', required: skip },
      confirm: skip ? 'Skip' : 'Will enter', danger: skip,
    } : {
      title: skip ? 'Skip posting' : 'Approve posting',
      message: skip ? 'The reason is stored in the record so the career agent stops surfacing similar postings.' : 'Optional note. It goes into ruling.reason; your agent can read it.',
      field: { placeholder: skip ? 'Why skip? One line.' : 'Note for your agent (optional)', required: skip },
      confirm: skip ? 'Skip' : 'Approve', danger: skip,
    });
    if (!res.ok) return;
    try {
      const rec = await api(`/postings/${encodeURIComponent(p.id)}/ruling`, { method: 'POST', body: { decision, reason: res.value || null, by: BY } });
      upsertPosting(rec);
      toast(skip ? `Skipped: ${p.title}` : `${comp ? 'Will enter' : 'Approved'}: ${p.title}`);
      render({ data: true });
    } catch (e) { toast(e.message, 'error'); }
  }

  async function approveSubmit(p) {
    const res = await ask({ title: `Submit the application to ${p.company}?`, message: 'The career agent will press Submit.', confirm: 'Approve submit' });
    if (!res.ok) return;
    S.busy = true;
    try {
      upsertPosting(await api(`/postings/${encodeURIComponent(p.id)}/approve-submit`, { method: 'POST', body: { by: BY, fill_digest: S.reviews.get(p.id)?.data?.fillDigest } }));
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
  const KIND_ICON = { choice: 'list', yesno: 'checkCircle', text: 'bubble', confirm: 'seal' };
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
        out.push({ role: 'user', at: q.answered_at, by: q.answered_by, answer: String(q.answer), note: null });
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
    if (!shown.length) {
      out.push(h('div', { class: 'empty' }, h('div', { class: 'big' }, 'No questions'), 'Nothing from the career agent is waiting on you.'));
    } else if (!open.length) {
      out.push(h('div', { class: 'card muted hstack', style: 'margin-top:12px' }, icon('checkCircle', 'inline-icon'), 'Nothing is waiting on you.'));
    }
    for (const [key, title, ic] of TOPICS) {
      const rows = open.filter((q) => topicOf(q)[0] === key);
      if (!rows.length) continue;
      out.push(h('div', { class: 'sec-head' }, icon(ic), `${title} · ${rows.length}`),
        h('div', { class: 'group' }, rows.map((q) => questionRow(q, false))));
    }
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
    return h('a', { class: `row ${closedRow ? 'indent' : ''}`, href: questionHash(q.id), 'data-id': q.id },
      h('span', { style: 'margin-top:2px;' + (isOpen ? 'color:var(--accent)' : 'color:var(--fg3)') }, icon(KIND_ICON[kindOf(c.latestAsk)], 'kind')),
      h('span', { class: 'body' },
        h('span', { class: 'title', style: isOpen ? '' : 'font-weight:400' }, q.title),
        h('span', { class: 'clamp2' }, sub),
        meta ? h('span', { class: 'meta' }, meta) : null));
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
        h('h1', { class: 'd-title', style: 'margin-top:8px' }, q.title)),
      pid ? postingLinkCard(pid) : null,
      threadView(q, c, d, !controls),
      controls ? answerPanel(q, c, d) : resultPanel(q, c, d),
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
      const long = t.context.length > 360 && !parts.some((n) => n.classList.contains('cmd'));
      const open = !long || d.ctxOpen[ctxKey];
      ctx = h('div', { class: 'bubble-ctx' },
        h('div', { class: 'ctx-head' }, kind === 'confirm' ? 'Proposed answer' : 'Context'),
        h('div', { class: 'ctx-body', style: open ? '' : 'max-height:9.5em;overflow:hidden' }, parts),
        long ? h('button', { type: 'button', class: 'btn link', onclick: () => { d.ctxOpen[ctxKey] = !d.ctxOpen[ctxKey]; render({ detail: true }); } }, open ? 'Show less' : 'Show more') : null);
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
    } else if (kind === 'confirm') {
      if (d.editing) {
        const ta = h('textarea', { class: 'answer-field', rows: 5, 'aria-label': 'Edit the answer' });
        ta.value = d.draft;
        const send = h('button', { type: 'button', class: 'btn primary', disabled: !d.draft.trim(), onclick: () => sendAnswer(c.target, d.draft) }, icon('plane'), 'Send the edited answer');
        ta.addEventListener('input', () => { d.draft = ta.value; send.disabled = !ta.value.trim(); });
        ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && ta.value.trim()) { e.preventDefault(); sendAnswer(c.target, ta.value); } });
        panel.append(ta, h('div', { class: 'btn-row' }, h('button', { type: 'button', class: 'btn', onclick: () => { d.editing = false; render({ detail: true }); } }, 'Cancel edit'), send));
      } else {
        panel.append(h('div', { class: 'btn-row stack-narrow' },
          h('button', { type: 'button', class: 'btn primary', 'data-key': 'y', onclick: () => sendAnswer(c.target, 'Confirmed') }, icon('seal'), 'Confirm ', kbd('y')),
          h('button', { type: 'button', class: 'btn', onclick: () => { d.draft = ask.context || ''; d.editing = true; render({ detail: true }); focusField('.answer-field'); } }, icon('pencil'), 'Edit first')));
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
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && ta.value.trim()) { e.preventDefault(); send(); } });
    setTimeout(grow, 0);
    const hint = textAnswer ? 'Ctrl or Cmd + Enter sends.'
      : open ? 'Goes with the answer you pick above, or alone. Ctrl or Cmd + Enter sends it alone.'
        : 'Your answer stays as it is. Ctrl or Cmd + Enter sends.';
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
      let token = null;
      try { token = new URL(t).searchParams.get('token'); } catch { /* fall back to the regex */ }
      if (!token) { const m = /[?&]token=([^&\s#]+)/.exec(t); token = m ? decodeURIComponent(m[1]) : null; }
      return token && /^[A-Za-z0-9_.~-]{16,200}$/.test(token) ? token : null;
    }
    return /^[A-Za-z0-9_.~-]{16,200}$/.test(t) ? t : null;
  }

  function renderPair(main) {
    const paired = !!S.token && !S.authRefused;
    const status = h('div', { class: 'small muted' });
    const ta = h('textarea', { rows: 3, placeholder: 'careerapp://pair?host=…&token=…  or the token alone', 'aria-label': 'Pairing link or token', autocomplete: 'off', spellcheck: 'false' });
    const pairBtn = h('button', { type: 'button', class: 'btn primary', disabled: true }, icon('link'), 'Pair');
    ta.addEventListener('input', () => { pairBtn.disabled = !ta.value.trim(); status.textContent = ''; });
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!pairBtn.disabled) pairBtn.click(); } });
    pairBtn.addEventListener('click', async () => {
      const token = parsePairing(ta.value);
      if (!token) { status.className = 'warn-line'; status.replaceChildren(icon('alert'), 'That is not a pairing link or a token.'); return; }
      pairBtn.disabled = true;
      status.className = 'small muted';
      status.textContent = 'Testing the connection…';
      try {
        const health = await api('/health', { token });
        S.token = token;
        S.authRefused = false;
        if (!saveToken(token)) toast('This browser blocks local storage; the pairing lasts until the tab closes.', 'error');
        ta.value = '';
        toast(`Paired: ${health.postings} postings, ${health.questions_open || 0} open questions`);
        if (location.hash === '#/pair' || !location.hash) location.hash = '#/inbox';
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
      S.loaded = { postings: false, questions: false };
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
        h('div', { class: 'btn-row' }, h('a', { class: 'btn primary', href: '#/inbox' }, 'Go to the Inbox'), forget)) : null,
      S.authRefused ? h('div', { class: 'card warn-line' }, icon('alert'), 'The server refused the saved token. It was probably rotated. Paste a new pairing link below.') : null,
      h('div', { class: 'card' },
        h('h2', null, paired ? 'Pair again' : 'Paste the pairing link'),
        h('ol', { class: 'steps' },
          h('li', null, 'On the Mac or Linux machine, in ', h('code', null, 'your career workspace'), ', run ', h('code', null, '.venv/bin/python tools/serve.py --pair-tailnet'), '.'),
          h('li', null, 'Copy the ', h('code', null, 'careerapp://pair?…'), ' link it prints, or only the token in it.'),
          h('li', null, 'Paste it here and press Pair.')),
        ta, status,
        h('div', { class: 'btn-row' }, pairBtn, S.token && !paired ? forget : null),
        h('div', { class: 'hint' }, 'The token stays in this browser’s local storage and is sent only to this page’s own server. It never goes into a URL. Forget removes it.')),
      h('div', { class: 'card small muted' },
        h('div', { class: 'sub-head', style: 'margin-top:0' }, 'About this page'),
        h('p', null, 'The Career web app: the same Inbox and Questions as the phone app, writing through the same server.'),
        h('ul', { class: 'bullets' },
          h('li', null, h('strong', null, 'Main address: '), extLink(PUBLIC_WEB, PUBLIC_WEB.replace('https://', '')),
            '. Works from any network, no VPN (Tailscale Funnel).'),
          h('li', null, h('strong', null, 'Fallback: '), extLink(TAILNET_WEB, TAILNET_WEB.replace('https://', '')), '. Only while Tailscale is connected.')),
        h('p', null, `You are on ${location.host}. Each address keeps its own pairing, so pair once per address, with the link from serve.py --pair. The token never goes into a URL. Question links from WhatsApp open here on a laptop and in the phone app on an iPhone.`))));
    if (!paired) setTimeout(() => ta.focus(), 0);
  }

  // ---------- keyboard ----------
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
    if (e.defaultPrevented || $('#dialog').open || $('#viewer').open) return;
    const t = e.target;
    const typing = t instanceof Element && t.closest('input, textarea, select, [contenteditable="true"]');
    if (typing) {
      if (e.key === 'Escape') { t.blur(); e.preventDefault(); }
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const detailKey = (k) => { const b = $(`.pane-detail [data-key="${k}"]`); if (b && !b.disabled) { e.preventDefault(); b.click(); return true; } return false; };
    switch (e.key) {
      case '1': e.preventDefault(); go('#/inbox'); break;
      case '2': e.preventDefault(); go('#/questions'); break;
      case '/': { const s = $('input.search'); if (s) { e.preventDefault(); if (S.route.id && !WIDE.matches) go('#/inbox'); s.focus(); s.select(); } break; }
      case 'r': e.preventDefault(); refreshAll({ announce: true }); break;
      case 'v': if (S.route.tab === 'inbox') { e.preventDefault(); setView(S.inboxView === 'jobs' ? 'competitions' : 'jobs'); render({ list: true }); } break;
      case 'j': e.preventDefault(); moveRow(1); break;
      case 'k': e.preventDefault(); moveRow(-1); break;
      case '?': e.preventDefault(); showKeys(); break;
      case 'c': { const c = $('.pane-detail .comment-field'); if (c) { e.preventDefault(); c.focus(); } break; }
      case 'a': case 's': case 'y': case 'n': detailKey(e.key); break;
      case 'Escape':
        if (S.route.id) { e.preventDefault(); go(S.route.tab === 'questions' ? '#/questions' : '#/inbox'); }
        break;
      default: break;
    }
  });

  // ---------- boot ----------
  function boot() {
    S.inboxView = readView();
    $('#btn-refresh').append(icon('refresh'));
    $('#btn-keys').append(icon('keyboard'));
    $('#btn-pair').append(icon('gear'));
    $('#btn-refresh').addEventListener('click', () => refreshAll({ announce: true }));
    $('#btn-keys').addEventListener('click', showKeys);
    window.addEventListener('hashchange', () => render());
    WIDE.addEventListener('change', () => render({ data: true, detail: true }));
    // Stay current without a manual refresh: on return to the tab, and every two minutes while it is visible.
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible' && S.lastRefreshed && Date.now() - S.lastRefreshed > 30000) refreshAll();
    });
    setInterval(() => { if (document.visibilityState === 'visible' && S.token && !S.authRefused) refreshAll(); }, 120000);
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
