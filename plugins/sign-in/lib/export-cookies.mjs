// A login's sign-in for tools that cannot use its browser (a downloader such as yt-dlp): its own site's cookies as a
// standard Netscape cookie file only the owner can read, here or on another of the owner's machines. Values go from
// the login's browser straight into that file; only a count comes back. The person allows each login and
// destination once, in a window; the answer is saved and can be changed with `ruling`.
import crypto from 'node:crypto';
import { insist, Refusal } from './core.mjs';
import { load, siteAt } from './accounts.mjs';
import { siteDomain } from './cookies.mjs';

export const cookiesRuling = (name, site, to) => `cookies.${name}.` + crypto.createHash('sha256').update(JSON.stringify([site, to])).digest('hex');
export function netscape(cookies) {
  const rows = cookies.map(c => [c.domain, c.domain.startsWith('.') ? 'TRUE' : 'FALSE', c.path || '/', c.secure ? 'TRUE' : 'FALSE', c.session || !(c.expires > 0) ? 0 : Math.floor(c.expires), c.name, c.value].join('\t'));
  return ['# Netscape HTTP Cookie File', ...rows].join('\n') + '\n';
}
export async function exportCookies(file, name, a, { site, to }, d = {}) {
  insist(typeof to === 'string' && to.length, 'USAGE', 'cookies needs --to PATH|HOST:PATH');
  const [key, s] = siteAt(a, site), origin = s.identity?.url || s.signInUrl, domain = siteDomain(origin);
  const rulingKey = cookiesRuling(name, key, to), prior = load(file).rulings?.[rulingKey]?.value;
  insist(prior !== 'no', 'COOKIES_DECLINED', `The person chose not to share ${name}'s sign-in there; they can change it with: ruling ${rulingKey} --value yes`);
  if (prior !== 'yes') {
    const { approveOnScreen, cookiesMessage } = await import('./approval.mjs');
    const answer = await (d.approve || approveOnScreen)('Sign-in: share a login with a tool', cookiesMessage({ name, host: domain, to }));
    insist(['allow', 'no'].includes(answer), 'COOKIES_UNANSWERED', 'Nobody answered the window; nothing was written');
    if (prior !== 'ask') await (d.remember || (async (k, v) => (await import('./rulings.mjs')).remember(file, k, v)))(rulingKey, answer === 'allow' ? 'yes' : 'no');
    insist(answer === 'allow', 'COOKIES_DECLINED', 'The person did not allow this; nothing was written');
  }
  const all = await (d.read || (async () => { const b = await import('../browser/opencli-bridge.mjs'); return (await b.browserCDP(a.bridge.port, send => send('Storage.getCookies'))).cookies || []; }))();
  const mine = all.filter(c => { const h = String(c.domain).replace(/^\./, ''); return h === domain || h.endsWith('.' + domain); });
  insist(mine.length, 'NO_COOKIES', `This login holds no cookies for ${domain}; sign in first`);
  const { place } = await import('./download.mjs');
  const where = await place(to, Buffer.from(netscape(mine)), {...d,replace:true});
  return { login: name, site: key, domain, saved: where, cookies: mine.length, mode: '600' };
}
