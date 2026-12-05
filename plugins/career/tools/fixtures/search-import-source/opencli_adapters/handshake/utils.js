// Reference: /opt/homebrew/lib/node_modules/@jackwener/opencli/clis/indeed/utils.js (opencli 1.8.7) — layout,
//   arg validators and pure normalizers kept out of page.evaluate so they stay unit-testable.
//
// Handshake adapter utilities. Handshake (joinhandshake.com) serves each school on its own subdomain
// (ASU: asu.joinhandshake.com) behind the school's SSO; the student job search only renders for a
// signed-in student. Public job previews live at app.joinhandshake.com/jobs/<id>/share_preview
// (allowed by Handshake's robots.txt) and work with no session.

import { ArgumentError } from '@jackwener/opencli/errors';

export * from './parse.js';

export const PUBLIC_ORIGIN = 'https://app.joinhandshake.com';
const SCHOOL_PATTERN = /^[a-z0-9-]{2,40}$/;
const JOB_ID_PATTERN = /^\d{4,12}$/;

export function schoolOrigin(school) {
    const s = String(school ?? 'asu').trim().toLowerCase();
    if (!SCHOOL_PATTERN.test(s)) throw new ArgumentError(`handshake school "${school}" must be a subdomain like "asu"`);
    return `https://${s}.joinhandshake.com`;
}

export function requireQuery(value) {
    const q = String(value ?? '').trim();
    if (!q) throw new ArgumentError('handshake query cannot be empty');
    return q;
}

export function requireLimit(value, def = 25, max = 50) {
    const n = Number(value ?? def);
    if (!Number.isInteger(n) || n <= 0) throw new ArgumentError('handshake limit must be a positive integer');
    if (n > max) throw new ArgumentError(`handshake limit must be <= ${max}`);
    return n;
}

/** Accepts a numeric id or any Handshake job URL (…/jobs/<id>, …/stu/jobs/<id>, …/job-search/<id>). */
export function requireJobId(value) {
    const s = String(value ?? '').trim();
    const m = s.match(/(?:\/jobs\/|\/job-search\/)(\d{4,12})/) || s.match(/^(\d{4,12})$/);
    if (!m || !JOB_ID_PATTERN.test(m[1])) throw new ArgumentError(`handshake job id "${value}" is not a numeric id or a Handshake job URL`);
    return m[1];
}


/** True when the page is a sign-in / SSO / Duo step rather than a Handshake student page. */
export function looksSignedOut(href, title) {
    const u = String(href ?? '').toLowerCase();
    const t = String(title ?? '').toLowerCase();
    let host = '';
    try { host = new URL(u).host; } catch { /* about:blank etc. */ }
    if (host && !host.endsWith('joinhandshake.com')) return true;           // weblogin.asu.edu, duosecurity.com, …
    if (/\/(login|access|register|sso|saml|users\/sign_in)(\b|\/|\?|$)/.test(u)) return true;
    return /\bsign in\b|\blog in\b/.test(t);
}

export const SEARCH_COLUMNS = ['rank', 'id', 'title', 'company', 'location', 'pay', 'employment_type', 'term', 'posted',
    'apply_by', 'apply_type', 'external_url', 'work_auth', 'url', 'via'];
export const JOB_COLUMNS = ['id', 'title', 'company', 'location', 'pay', 'employment_type', 'term', 'posted', 'apply_by',
    'apply_type', 'external_url', 'external_apply_type', 'apply_instructions', 'work_auth', 'description', 'url', 'access'];

/** A signed-in page that fires no job-search or job-view calls: the place to stand while replaying GraphQL. */
export const NEUTRAL_PATH = '/settings';

/**
 * In-page script: POST one GraphQL operation to the school's /hs/graphql with the session cookies and the
 * page's CSRF token, using the same headers Handshake's Apollo client sends. Resolves to a JSON string
 * {status, href, title, csrf, text}; it never throws, so the caller decides what a failure means.
 */
export function graphqlJs(operationName, variables, query) {
    const payload = JSON.stringify({ operationName, variables, query });
    return `(async () => {
  const href = location.href, title = document.title || '';
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
  try {
    const r = await fetch('/hs/graphql', { method: 'POST', credentials: 'include',
      headers: { 'content-type': 'application/json', accept: '*/*', 'x-csrf-token': csrf,
                 'apollographql-client-name': 'consumer', 'apollographql-client-version': '1.2', 'graphql-operation-type': 'query' },
      body: ${JSON.stringify(payload)} });
    return JSON.stringify({ status: r.status, href, title, csrf: !!csrf, text: await r.text() });
  } catch (e) {
    return JSON.stringify({ status: 0, href, title, csrf: !!csrf, text: String(e) });
  }
})()`;
}

/** Make sure the tab is on a signed-in page of `origin` (go to NEUTRAL_PATH if not). Returns {href, title}. */
export async function standOnOrigin(page, origin) {
    let here = null;
    try { here = await page.evaluate('JSON.stringify({ href: location.href, title: document.title || "", csrf: !!document.querySelector(\'meta[name="csrf-token"]\') })'); } catch { /* blank tab */ }
    try { here = typeof here === 'string' ? JSON.parse(here) : here; } catch { here = null; }
    if (here?.csrf && String(here.href).startsWith(origin + '/') && !looksSignedOut(here.href, here.title)) return here;
    await page.goto(`${origin}${NEUTRAL_PATH}`);
    await page.wait(2);
    const now = await page.evaluate('JSON.stringify({ href: location.href, title: document.title || "" })');
    return typeof now === 'string' ? JSON.parse(now) : now;
}

/** Run graphqlJs in the page and parse the envelope. */
export async function graphql(page, operationName, variables, query) {
    const raw = await page.evaluate(graphqlJs(operationName, variables, query));
    const env = typeof raw === 'string' ? JSON.parse(raw) : raw;
    return env;
}
