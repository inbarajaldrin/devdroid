// Whether a login is signed in, read from the browser itself instead of words on a page: when a sign-in completes,
// the cookie names that appeared for the site (persistent, lasting at least a day) are learned as that login's
// sign-in cookies. Later, all of them present and unexpired means the site still holds the sign-in; any of them gone
// or expired means it does not. Only names, hosts and expiry are ever read; cookie values never leave the browser.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const DAY = 86400000, CHROME_EPOCH = Date.UTC(1601, 0, 1);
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
      try { for (const r of sql.prepare('select host_key, name, expires_utc / 1000 as expires_ms, is_persistent from cookies').all()) if (onSite(r.host_key, domain)) out.push({ host: r.host_key, name: r.name, expires: r.is_persistent ? CHROME_EPOCH + Number(r.expires_ms) : 0 }); }
      finally { sql.close(); }
    } finally { fs.rmSync(path.dirname(copy), { recursive: true, force: true }); }
    return out;
  }
  return out;
}
// From the running login browser over its control port.
export async function liveCookies(port, origin, cdp) {
  const domain = siteDomain(origin);
  const { cookies = [] } = await cdp(port, send => send('Storage.getCookies'));
  return cookies.filter(c => onSite(c.domain, domain)).map(c => ({ host: c.domain, name: c.name, expires: c.session || c.expires <= 0 ? 0 : c.expires * 1000 }));
}
// Analytics, advertising and bot-check cookies come and go on their own while a page is open, so they are never
// taken for a sign-in. This is a fixed list of tracker names, not of sites.
const TRACKER = /^(?:_ga|_gid|_gat|_gcl|__gads|__gpi|__eoi|FCNEC|FCCDCF|_fbp|_fbc|_clck|_clsk|_hj|optimizely|_biz|ajs_|mp_|amplitude|__utm|IDE$|NID$|1P_JAR|_uet|_pin|_tt|li_|bcookie|bscookie|__cf_bm|cf_clearance|_cfuvid|aws-waf-token|_dc_gtm|__hs|hubspot|intercom-|_rdt|_scid|ph_phc_)/i;
export const isTracker = name => TRACKER.test(String(name));
// The sign-in cookies: names present after signing in that were not there before, persistent for at least a day.
export function learn(before, after, now = Date.now()) {
  const had = new Set(before.map(key)), seen = new Set(), out = [];
  for (const c of after) if (!had.has(key(c)) && !isTracker(c.name) && c.expires > now + DAY && !seen.has(key(c))) { seen.add(key(c)); out.push({ host: String(c.host).replace(/^\./, ''), name: c.name }); }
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
// so the next start still holds the sign-in. Only the login's own sites; values never leave the browser.
export async function keepSessions(port, origins, cdp, { days = 30, now = Date.now() } = {}) {
  const domains = [...new Set(origins.map(siteDomain))];
  return cdp(port, async send => {
    const { cookies = [] } = await send('Storage.getCookies');
    const kept = cookies.filter(c => c.session && domains.some(d => { const h = String(c.domain).replace(/^\./, ''); return h === d || h.endsWith('.' + d); }));
    if (kept.length) await send('Storage.setCookies', { cookies: kept.map(({ size, session, expires, partitionKey, ...c }) => ({ ...c, expires: Math.floor(now / 1000) + days * 86400 })) });
    return kept.length;
  });
}
