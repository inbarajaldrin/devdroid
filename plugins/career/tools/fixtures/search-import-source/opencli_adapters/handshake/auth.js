// Reference: /opt/homebrew/lib/node_modules/@jackwener/opencli/clis/_shared/site-auth.js (opencli 1.8.7) —
//   the login / whoami pair (login polls until the session is authenticated). That helper is not exported
//   to user adapters (~/.opencli/clis), so the same two commands are written out here.
// Reference: ~/.opencli/clis/instagram/whoami.js — "a REAL auth check, not a cookie read": a stale cookie
//   must never report signed-in, so whoami loads a student-only page and checks where it landed.
import { cli, Strategy } from '@jackwener/opencli/registry';
import { AuthRequiredError, TimeoutError } from '@jackwener/opencli/errors';
import { schoolOrigin, looksSignedOut } from './utils.js';

const PROBE_JS = `(() => ({ href: location.href, title: document.title || '',
  hasPassword: !!document.querySelector('input[type="password"]') }))()`;

async function verifyStudent(page, origin) {
    await page.goto(`${origin}/stu/postings`);
    await page.wait(3);
    const p = await page.evaluate(PROBE_JS);
    if (looksSignedOut(p?.href, p?.title) || p?.hasPassword) {
        throw new AuthRequiredError(new URL(origin).host, `Handshake not signed in (landed on ${p?.href})`);
    }
    return { logged_in: true, site: 'handshake', school: new URL(origin).host.split('.')[0], url: p.href, title: p.title };
}

const COLUMNS = ['logged_in', 'site', 'school', 'url', 'title'];

cli({
    site: 'handshake',
    name: 'whoami',
    access: 'read',
    description: 'Check the Handshake student session (loads a student-only page)',
    domain: 'asu.joinhandshake.com',
    strategy: Strategy.COOKIE,
    browser: true,
    navigateBefore: false,
    siteSession: 'persistent',
    args: [{ name: 'school', type: 'string', default: 'asu', help: 'School subdomain (default asu)' }],
    columns: COLUMNS,
    func: async (page, kwargs) => verifyStudent(page, schoolOrigin(kwargs.school)),
});

cli({
    site: 'handshake',
    name: 'login',
    access: 'write',
    description: 'Open Handshake sign-in (school SSO + Duo by hand) and wait until the student session is live',
    domain: 'asu.joinhandshake.com',
    strategy: Strategy.COOKIE,
    browser: true,
    navigateBefore: false,
    defaultWindowMode: 'foreground',
    siteSession: 'persistent',
    args: [
        { name: 'school', type: 'string', default: 'asu', help: 'School subdomain (default asu)' },
        { name: 'timeout', type: 'int', default: 600, help: 'Seconds to wait for SSO + Duo (default 600)' },
    ],
    columns: ['status', ...COLUMNS],
    func: async (page, kwargs) => {
        const origin = schoolOrigin(kwargs.school);
        try {
            return { status: 'already_logged_in', ...await verifyStudent(page, origin) };
        } catch (e) {
            if (!(e instanceof AuthRequiredError)) throw e;
        }
        await page.goto(`${origin}/login`);
        const deadline = Date.now() + Number(kwargs.timeout ?? 600) * 1000;
        // Poll WITHOUT navigating — a goto mid-SSO would break the ASU / Duo flow.
        while (Date.now() < deadline) {
            await page.sleep(2);
            let p;
            try { p = await page.evaluate(PROBE_JS); } catch { continue; }   // mid-redirect
            if (!looksSignedOut(p?.href, p?.title) && !p?.hasPassword && /joinhandshake\.com/.test(p?.href || '')) {
                return { status: 'login_complete', ...await verifyStudent(page, origin) };
            }
        }
        throw new TimeoutError('handshake login', Number(kwargs.timeout ?? 600), 'Finish ASU sign-on and Duo in the bridge window, then run `opencli handshake login` again.');
    },
});
