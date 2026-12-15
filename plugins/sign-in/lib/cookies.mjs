// Whether a login is signed in, read from the browser itself instead of words on a page: when a sign-in completes,
// the cookie names that appeared for the site (HttpOnly, persistent, lasting at least a day) are learned as that login's
// sign-in cookies. Later, all of them present and unexpired means the site still holds the sign-in; any of them gone
// or expired means it does not. File reads select cookie metadata only. DevTools returns cookie values into
// process memory; liveCookies returns only host, name, expiry and HttpOnly metadata.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const DAY = 86400000, CHROME_EPOCH = Date.UTC(1601, 0, 1);
// Chrome's history marks a page reached by submitting a form with this transition type.
const FORM_SUBMIT = 7;
// The domain a site's cookies live under: the last two labels, or three under a two-letter country code with a
// short second level (example.co.uk).
export function siteDomain(origin) {
  const labels = new URL(origin).hostname.split('.');
  const take = labels.length > 2 && labels.at(-1).length === 2 && labels.at(-2).length <= 3 ? 3 : 2;
  return labels.slice(-take).join('.');
}
const onSite = (host, domain) => { const h = String(host).replace(/^\./, ''); return h === domain || h.endsWith('.' + domain); };
const key = c => `${String(c.host).replace(/^\./, '')} ${c.name}`;

// From the profile's cookie file, while its browser is closed (or for a moment, as a copy). Chrome counts expiry in
// microseconds since 1601, too large for a JavaScript number, so SQLite turns it into milliseconds first.
export function fileCookies(profileDir, origin) {
  const domain = siteDomain(origin), out = [];
  for (const rel of ['Default/Network/Cookies', 'Default/Cookies']) {
    const db = path.join(profileDir, rel);
    if (!fs.existsSync(db)) continue;
    const copy = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'sign-in-cookies-')), 'c');
    try {
      fs.copyFileSync(db, copy);
      const { DatabaseSync } = process.getBuiltinModule('node:sqlite');
      const sql = new DatabaseSync(copy, { readOnly: true });
      try { for (const r of sql.prepare('select host_key, name, expires_utc / 1000 as expires_ms, creation_utc / 1000 as created_ms, is_persistent, is_httponly from cookies').all()) if (onSite(r.host_key, domain)) out.push({ host: r.host_key, name: r.name, expires: r.is_persistent ? CHROME_EPOCH + Number(r.expires_ms) : 0, created: CHROME_EPOCH + Number(r.created_ms), httpOnly: !!r.is_httponly }); }
      finally { sql.close(); }
    } finally { fs.rmSync(path.dirname(copy), { recursive: true, force: true }); }
    return out;
  }
  return out;
}
// The pages the profile's Chrome has shown since a moment, oldest first, from its history file: each page's address, when
// it was shown and whether a submitted form led to it. Chrome writes its history within seconds.
export function fileVisits(profileDir, since) {
  const db = path.join(profileDir, 'Default/History');
  if (!fs.existsSync(db)) return [];
  const copy = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'sign-in-history-')), 'h');
  try {
    fs.copyFileSync(db, copy);
    const { DatabaseSync } = process.getBuiltinModule('node:sqlite');
    const sql = new DatabaseSync(copy, { readOnly: true });
    try {
      return sql.prepare('select urls.url as url, visits.visit_time / 1000 as at_ms, visits.transition & 255 as core from visits join urls on urls.id = visits.url where visits.visit_time / 1000 >= ? order by visits.visit_time').all(since - CHROME_EPOCH)
        .flatMap(r => { try { return [{ url: new URL(r.url), at: CHROME_EPOCH + Number(r.at_ms), form: r.core === FORM_SUBMIT }]; } catch { return []; } });
    } finally { sql.close(); }
  } finally { fs.rmSync(path.dirname(copy), { recursive: true, force: true }); }
}
// From the running login browser through its private pipe connection.
export async function liveCookies(port, origin, cdp) {
  const domain = siteDomain(origin);
  const { cookies = [] } = await cdp(port, send => send('Storage.getCookies'));
  return cookies.filter(c => onSite(c.domain, domain)).map(c => ({ host: c.domain, name: c.name, expires: c.session || c.expires <= 0 ? 0 : c.expires * 1000, httpOnly: !!c.httpOnly }));
}
// Learn cookie candidates absent before sign-in that are HttpOnly and expire more than a day later.
// The filter uses cookie metadata and does not establish a cookie's purpose; JavaScript-written cookies cannot qualify.
export function learn(before, after, now = Date.now()) {
  const had = new Set(before.map(key)), seen = new Set(), out = [];
  for (const c of after) if (!had.has(key(c)) && c.httpOnly === true && c.expires > now + DAY && !seen.has(key(c))) { seen.add(key(c)); out.push({ host: String(c.host).replace(/^\./, ''), name: c.name }); }
  return out.sort((a, b) => key(a).localeCompare(key(b))).slice(0, 24);
}
// 'present' when every learned cookie is there and unexpired, 'missing' when any is not, null when nothing is learned.
export function verdict(learned, current, now = Date.now()) {
  if (!learned?.length) return null;
  const live = new Map(current.map(c => [key(c), c]));
  return learned.every(l => { const c = live.get(key(l)); return c && (c.expires === 0 || c.expires > now); }) ? 'present' : 'missing';
}
export function validCookies(list) {
  return Array.isArray(list) && list.length <= 24 && list.every(c => c && typeof c.host === 'string' && typeof c.name === 'string' && Object.keys(c).length === 2 && c.host.length <= 253 && c.name.length <= 200);
}

// A site that keeps its sign-in only "for this browser session" loses it whenever the login's browser closes.
// Before sign-in closes a login's browser, those sessions are kept: the site's session cookies are given an expiry,
// so the next start retains those cookies. Only the login's own sites are changed;
// the function returns only a count.
export async function keepSessions(port, origins, cdp, { days = 30, now = Date.now() } = {}) {
  const domains = [...new Set(origins.map(siteDomain))];
  return cdp(port, async send => {
    const { cookies = [] } = await send('Storage.getCookies');
    const kept = cookies.filter(c => c.session && domains.some(d => { const h = String(c.domain).replace(/^\./, ''); return h === d || h.endsWith('.' + d); }));
    if (kept.length) await send('Storage.setCookies', { cookies: kept.map(({ size, session, expires, partitionKey, ...c }) => ({ ...c, expires: Math.floor(now / 1000) + days * 86400 })) });
    return kept.length;
  });
}
