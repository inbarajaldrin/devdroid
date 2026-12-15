// The person signs in through plain Google Chrome on the same profile: the login's own
// browser closes, Chrome opens the profile with no control port, extension or debugging flags, the person signs in,
// and Chrome closes cleanly so the sign-in is saved. The login's own browser then starts as usual and the sign-in is
// checked and recorded exactly as after any hand-off. `open` only starts this: a keeper process owns the window from
// then on, so the sign-in does not depend on the command that started it, and it tells the agent how it ended.
import { launchChrome, requireMacDesktop } from '../browser/launch.mjs';
import fs from 'node:fs';
import crypto from 'node:crypto';
import { insist, local, Refusal, run, read, atomicJSON, processStart, stateLocked } from './core.mjs';
import { worker } from './bridge-lifecycle.mjs';
import { notifyHandoff } from './notifications.mjs';
import { learn, siteDomain } from './cookies.mjs';

const keeperAlive = state => !!state.workerStart && processStart(state.pid) === state.workerStart;
const LIVE = ['opening', 'waiting-for-user', 'cancelling', 'closing'];
// A plain Chrome whose keeper is gone is closed the way Done closes it, so whatever the person did there is saved.
async function closeLeftChrome(a, state, { kill = (pid, signal) => process.kill(pid, signal), alive: isAlive = alive, sleep = ms => new Promise(r => setTimeout(r, ms)), pid = async () => (await import('../browser/ext-bridge.mjs')).profilePid(a.bridge.profileDir) } = {}) {
  const chrome = state.chrome;
  if (!chrome?.pid || !chrome.start || processStart(chrome.pid) !== chrome.start || await pid() !== chrome.pid) return false;
  try { kill(chrome.pid, 'SIGTERM'); } catch {}
  insist(await exited(chrome.pid, 20000, sleep, isAlive), 'PLAIN_CHROME_STILL_RUNNING', 'Chrome is still saving and closing; quit it from its Chrome menu, then try again');
  return true;
}

// Cancellation is handled by the keeper that owns plain Chrome and its Done window, or here when that keeper is gone.
// It must not acquire a controlled-browser lease on that same profile.
export async function cancelPlain(file, name, a, site) {
  const { signInFile, handoffOwner, updateHandoff } = await import('./sign-in.mjs');
  const { siteAt } = await import('./accounts.mjs');
  const [key] = siteAt(a, site), stateFile = signInFile(file, name, a, key);
  if (!fs.existsSync(stateFile)) return null;
  const state = read(stateFile);
  if (state.method !== 'plain-chrome') return null;
  insist(JSON.stringify(state.owner) === JSON.stringify(handoffOwner(file, name, a, key)), 'HANDOFF_OWNER', 'State belongs to a different account source');
  const result = status => ({ account: name, site: key, status, method: 'plain-chrome' });
  if (state.status === 'needs-agent-review') { await updateHandoff(stateFile,state.generation,s=>({...s,status:'cancelled'})); return result('cancelled'); }
  if (['completed', 'cancelled', 'no-answer', 'attention-required'].includes(state.status)) return result(state.status);
  if (!keeperAlive(state)) {
    await closeLeftChrome(a, state);
    await updateHandoff(stateFile, state.generation, s => ({ ...s, status: 'cancelled' }));
    await notifyHandoff(stateFile, state.generation);
    return result('cancelled');
  }
  await updateHandoff(stateFile, state.generation, s => ['opening', 'waiting-for-user', 'closing'].includes(s.status) ? { ...s, status: 'cancelling' } : s);
  for (const end = Date.now() + 30000; Date.now() < end; await new Promise(r => setTimeout(r, 100))) {
    const current = read(stateFile);
    insist(current.generation === state.generation, 'HANDOFF_CHANGED', 'A different sign-in replaced this cancellation');
    if (current.status === 'cancelled') return result('cancelled');
    if (['completed', 'no-answer', 'attention-required'].includes(current.status)) return result(current.status);
  }
  throw new Refusal('PLAIN_CANCEL_PENDING', 'Plain Chrome is still closing; check sign-in-status before opening it again');
}

// Read only window metadata: no Chrome scripting, control port or Accessibility permission.
const MAC_WINDOW = `ObjC.import('CoreGraphics');
function run(argv) {
  const windows = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17, 0))) || [];
  const w = windows.find(w => w.kCGWindowOwnerPID === Number(argv[0]) && w.kCGWindowLayer === 0 && w.kCGWindowAlpha > 0 && w.kCGWindowBounds.Width > 100 && w.kCGWindowBounds.Height > 100);
  return JSON.stringify(w ? {x:w.kCGWindowBounds.X,y:w.kCGWindowBounds.Y,width:w.kCGWindowBounds.Width,height:w.kCGWindowBounds.Height} : null);
}`;
export async function waitForPlainWindow(pid, { platform = process.platform, execute = run, now = Date.now, sleep = ms => new Promise(r => setTimeout(r, ms)), signal } = {}) {
  const end = now() + 15000;
  while (now() < end && !signal?.aborted) {
    try {
      const { stdout } = await execute(platform === 'darwin' ? 'osascript' : 'wmctrl', platform === 'darwin' ? ['-l', 'JavaScript', '-e', MAC_WINDOW, String(pid)] : ['-lpG'], { timeout: Math.min(1000, end - now()), signal });
      if (platform === 'darwin') { const bounds = JSON.parse(stdout); if (bounds) return bounds; }
      else {
        const row = stdout.split('\n').map(s => s.trim().split(/\s+/)).find(cols => Number(cols[2]) === pid);
        if (row) return { x: Number(row[3]), y: Number(row[4]), width: Number(row[5]), height: Number(row[6]) };
      }
    } catch { /* Window metadata may be unavailable; the deadline still releases the prompt. */ }
    if (now() < end && !signal?.aborted) await sleep(Math.min(250, end - now()));
  }
  return null;
}

const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };
async function exited(pid, ms, sleep, isAlive = alive) { for (const end = Date.now() + ms; Date.now() < end; await sleep(250)) if (!isAlive(pid)) return true; return !isAlive(pid); }

export function plainArgs(profileDir, url) {
  return [`--user-data-dir=${profileDir}`, '--disable-extensions', '--no-first-run', '--no-default-browser-check', '--new-window', url];
}

// Done's check reads Chrome's records once a second for up to this many reads: Chrome writes a page to its history
// about ten seconds after showing it.
const DONE_READS = 15;
// Pages that are part of signing in rather than the site itself: sign-in forms, codes, challenges, consent, recovery.
const SIGN_IN_PAGE = /log-?in|sign-?in|sign_in|auth|sso|saml|verif|confirm|challenge|mfa|2fa|otp|two-?factor|passw|captcha|consent|recover|reset/i;
// A first sign-in, before its sign-in cookies are known, is over when Chrome's own records show all of: the person
// took a sign-in step in the window (submitted a form, or went to another site such as an identity provider); the
// window's latest page is back on the site and is not a sign-in page; and since the page that step was taken from,
// the site has set cookies of the kind sign-in learns as sign-in cookies (a form's reply sets its cookies just before
// Chrome records the page it leads to). The cookie file is read only once the pages qualify. Returns what was seen,
// or null while any is missing.
export function firstSignIn(origin, visits, before, cookiesNow) {
  const domain = siteDomain(origin), onSite = url => url.hostname === domain || url.hostname.endsWith('.' + domain);
  const at = visits.findIndex(v => v.form || !onSite(v.url)), last = visits.at(-1);
  if (at < 0 || !onSite(last.url) || SIGN_IN_PAGE.test(last.url.pathname)) return null;
  const from = at > 0 ? visits[at - 1].at : 0, set = learn(before, cookiesNow().filter(c => c.created >= from));
  return set.length ? { page: last.at, cookies: set.map(c => `${c.host} ${c.name}`) } : null;
}
// When Done is pressed, Chrome's records show the person still signing in while the window's latest page is on another
// site (an identity provider) or is a sign-in page, or while nothing a sign-in leaves has happened since the window
// opened: no sign-in step and no new sign-in cookie. Anything else is for the login's own browser to check.
export function stillSigningIn(origin, visits, before, cookiesNow) {
  const domain = siteDomain(origin), onSite = url => url.hostname === domain || url.hostname.endsWith('.' + domain), last = visits.at(-1);
  if (last && (!onSite(last.url) || SIGN_IN_PAGE.test(last.url.pathname))) return true;
  return !visits.some(v => v.form || !onSite(v.url)) && !learn(before, cookiesNow()).length;
}

// Starts the sign-in and returns at once: the keeper opens Chrome, watches it, checks the result and tells the agent.
export async function openPlain(file, name, a, site, d = {}, { request = { opener: null, recipient: null } } = {}) {
  insist(local(a.machine), 'WRONG_MACHINE', 'Plain sign-in opens Chrome on the machine that holds the login; sign in to a login on this machine and carry it there instead');
  const { siteAt } = await import('./accounts.mjs');
  const [key, s] = siteAt(a, site);
  await (d.preflight || (async () => { (await import('./approval.mjs')).canAskOnScreen(); if (process.platform === 'darwin') await requireMacDesktop(); }))();
  // Any sign-in already waiting in the login's own browser gives way first.
  try { const { cancelHandoff, signInFile } = await import('./sign-in.mjs'); const f = signInFile(file, name, a, key), st = read(f); if (st.method !== 'plain-chrome' && ['opening', 'waiting-for-user'].includes(st.status)) await cancelHandoff(f, st, a); } catch { /* no hand-off waiting */ }
  const { signInFile, handoffOwner, updateHandoff } = await import('./sign-in.mjs');
  const stateFile = signInFile(file, name, a, key), generation = crypto.randomUUID();
  const old = fs.existsSync(stateFile) ? read(stateFile) : null;
  if (old?.method === 'plain-chrome' && LIVE.includes(old.status) && !keeperAlive(old)) await closeLeftChrome(a, old, d);
  await stateLocked(stateFile, () => {
    const old = fs.existsSync(stateFile) ? read(stateFile) : null;
    insist(!old || old.method !== 'plain-chrome' || !LIVE.includes(old.status) || !keeperAlive(old), 'PLAIN_SIGN_IN_BUSY', `A sign-in window is already open for this login; wait for its notice, or run cancel-sign-in ${name} to end it`);
    atomicJSON(stateFile, { owner: handoffOwner(file, name, a, key), generation, method: 'plain-chrome', status: 'opening', file, account: name, site: key, origin: new URL(s.identity?.url || s.signInUrl).origin, createdAt: new Date().toISOString(), opener: request.opener, notify: request.recipient, notification: { status: request.recipient ? 'pending' : 'skipped', ...(!request.recipient ? { code: 'NO_OPENER' } : {}) }, pid: process.pid, workerStart: processStart(process.pid) });
  });
  let child;
  try { child = await (d.worker || worker)('plain-sign-in', stateFile, generation); }
  catch (e) { await updateHandoff(stateFile, generation, st => LIVE.includes(st.status) ? { ...st, status: 'attention-required', code: e.code || 'KEEPER_START_FAILED' } : st); throw e; }
  return { account: name, site: key, status: 'waiting-for-user', method: 'plain-chrome', generation, keeperPid: child.pid,
    note: request.recipient ? 'The user signs in in the window that opened. A notice arrives when they are signed in or cancel; sign-in-status reports it meanwhile.' : `The user signs in in the window that opened. Run sign-in-status ${name} to learn when it ends; no agent session was found to notify.` };
}

// The keeper's side: owns the window until it ends, then records the outcome and sends the one notice.
export async function keepPlain(stateFile, generation, { ready = () => {}, notify = notifyHandoff, ...d } = {}) {
  const { handoffOwner, updateHandoff } = await import('./sign-in.mjs');
  try {
    const start = read(stateFile), { load, accountAt } = await import('./accounts.mjs');
    insist(start.generation === generation, 'HANDOFF_CHANGED', 'A different sign-in replaced this one');
    const a = accountAt(load(start.file), start.account);
    insist(JSON.stringify(start.owner) === JSON.stringify(handoffOwner(start.file, start.account, a, start.site)), 'HANDOFF_OWNER', 'The sign-in belongs to another login');
    const owned = await updateHandoff(stateFile, generation, st => st.status === 'opening' ? { ...st, pid: process.pid, workerStart: processStart(process.pid) } : null);
    insist(owned, 'HANDOFF_CHANGED', 'This sign-in was cancelled before it opened');
    ready();
    return await plainSignIn(start.file, start.account, a, start.site, d);
  } catch (e) {
    await updateHandoff(stateFile, generation, st => LIVE.includes(st.status) ? { ...st, status: 'attention-required', code: e.code || 'PLAIN_SIGN_IN_FAILED' } : null).catch(() => {});
  } finally { await notify(stateFile, generation); }
}

export async function plainSignIn(file, name, a, site, d = {}) {
  const isAlive = d.alive || alive, kill = d.kill || ((pid, signal) => process.kill(pid, signal));
  const sleep = d.sleep || (ms => new Promise(r => setTimeout(r, ms)));
  const { siteAt } = await import('./accounts.mjs');
  const [key, s] = siteAt(a, site);
  const deps = {
    binary: async () => (await import('../browser/settings.mjs')).binary(),
    stop: async () => {
      try { return await (await import('../browser/ext-bridge.mjs')).command(file, 'bridge-down', name); }
      catch (e) { if (e.code === 'EXTERNAL_BRIDGE') throw new Refusal('EXTERNAL_BRIDGE', `A Chrome that sign-in did not start has this login's profile open; ask the user to quit it from its Chrome menu, then run open ${name} again`); throw e; }
    },
    pid: async () => (await import('../browser/ext-bridge.mjs')).profilePid(a.bridge.profileDir),
    launch: async (bin, args) => (await launchChrome(bin, args, { pid: () => deps.pid() })).pid,
    raise: async pid => { if (process.platform === 'darwin') await (await import('../browser/desktop.mjs')).macRaise({ pid, title: '' }); },
    window: (pid, options) => waitForPlainWindow(pid, { sleep, ...options }),
    ask: async (title, message, options) => (await import('./approval.mjs')).doneOnScreen(title, message, options),
    check: async () => (await import('../scripts/sign-in.mjs')).main(['--accounts', file, 'check', name, '--site', key]),
    enroll: async () => (await import('./sign-in.mjs')).enroll(file, name, key),
    ...d,
  };
  const { signInFile, updateHandoff } = await import('./sign-in.mjs');
  const stateFile = signInFile(file, name, a, key), { generation } = read(stateFile);
  let answer, asked, pid, protectedWhy, failure, close, cancelRequested = false;
  const stop = new AbortController();
  let resolveCancelled;
  const cancelled = new Promise(resolve => { resolveCancelled = resolve; });
  const cancelWatch = setInterval(() => {
    try {
      const current = read(stateFile);
      if (current.generation !== generation || current.status === 'cancelling') {
        cancelRequested = true; stop.abort(); resolveCancelled('cancel');
      }
    } catch { /* An atomic state write may be in progress. */ }
  }, 100);
  cancelWatch.unref();
  let snap, before, learned, readCookies, readVisits, cookies;
  const guard = deps.guard || await import('./cookie-guard.mjs');
  try {
    // Chrome takes a few seconds to exit after the login's browser is closed; the profile is free only then.
    if (await deps.pid()) await deps.stop();
    for (let i = 0; i < 60 && await deps.pid(); i++) await sleep(250);
    insist(!await deps.pid(), 'BRIDGE_RUNNING', `The login browser is still open for other work; run open ${name} again once that work ends`);
    // What the profile holds before signing in: to learn the sign-in cookies the first time, and to notice them
    // arriving once they are learned, so the person need not press Done.
    cookies = await import('./cookies.mjs');
    const origin = s.identity?.url || s.signInUrl;
    readCookies = deps.readCookies || (() => cookies.fileCookies(a.bridge.profileDir, origin));
    before = readCookies(); learned = s.identity?.signInCookies;
    await updateHandoff(stateFile, generation, state => ({ ...state, cookiesBefore: before }));
    const known = !!learned?.length && cookies.verdict(learned, before) !== 'present';
    // The saved sign-ins are copied aside first; a start that comes up without them is stopped and undone.
    snap = guard.snapshot(a.bridge.profileDir);
    const host = new URL(s.signInUrl).hostname.replace(/^www\./, '');
    const message = known
      ? `Sign in to ${host} in the Chrome window that just opened.\n\nNothing to click: this closes by itself once you are signed in (Chrome saves a new sign-in within about half a minute). Click Cancel only to stop.`
      : `Sign in to ${host} in the Chrome window.\n\nThis closes by itself once you are back on ${host} and signed in. If it stays open, click Done when ${host} shows you signed in (your picture or name). Chrome closes and saves your sign-in.`;
    stop.signal.throwIfAborted();
    const opened = Date.now();
    readVisits = deps.readVisits || (() => cookies.fileVisits(a.bridge.profileDir, opened));
    pid = await deps.launch(await deps.binary(), plainArgs(a.bridge.profileDir, s.signInUrl));
    insist(pid, 'PLAIN_CHROME_FAILED', `Google Chrome did not start; run open ${name} again`);
    await updateHandoff(stateFile, generation, state => ({ ...state, chrome: { pid, start: processStart(pid) } }));
    const bounds = await deps.window(pid, { signal: stop.signal });
    protectedWhy = guard.lost(a.bridge.profileDir, snap);
    if (protectedWhy && !cancelRequested) throw new Refusal('SIGN_INS_PROTECTED', `${protectedWhy}. ${guard.STORE_LOST_HELP}`);
    if (cancelRequested) { answer = 'cancel'; }
    else {
      await deps.raise(pid).catch(() => {});
      await updateHandoff(stateFile, generation, state => state.status === 'cancelling' ? state : { ...state, status: 'waiting-for-user' });
      // The sign-in is over when its known cookies arrive, or for a first sign-in when Chrome's records show it
      // (firstSignIn), the same twice in a row; the person closing Chrome counts too.
      const noticed = (async () => {
        let last;
        while (!stop.signal.aborted) {
          await sleep(3000);
          if (!isAlive(pid)) return 'done';
          try {
            if (known) { if (cookies.verdict(learned, readCookies()) === 'present') { await sleep(3000); return 'done'; } continue; }
            const seen = JSON.stringify(firstSignIn(origin, readVisits(), before, readCookies));
            if (seen !== 'null' && seen === last) return 'done';
            last = seen;
          } catch { /* a file is mid-write; look again */ }
        }
      })();
      // Done asks for a check with Chrome still open, the window saying it is checking. While Chrome's records show the
      // person still signing in, read again for a few seconds as Chrome writes them, then the window comes back saying
      // so and the wait above goes on.
      const pastSigningIn = async () => {
        let still;
        for (let i = 0; i < DONE_READS && !stop.signal.aborted; i++) {
          if (i) await sleep(1000);
          try { still = stillSigningIn(origin, readVisits(), before, readCookies); } catch { /* a file is mid-write; look again */ }
          if (still === false) return true;
        }
        return still !== true;
      };
      for (let note = ''; ; note = 'Not signed in yet — finish signing in, then press Done again.\n\n') {
        const shown = new AbortController(), signal = AbortSignal.any([stop.signal, shown.signal]);
        asked = deps.ask(`Sign in: ${host}`, note + message, { signal, watching: known, placement: 'side', bounds });
        answer = await Promise.race([asked.then(said => said === 'done' ? 'pressed' : said), noticed, cancelled]);
        if (answer !== 'pressed') break;
        asked = deps.ask(`Sign in: ${host}`, `Checking whether you are signed in to ${host}…`, { signal, watching: true, placement: 'side', bounds });
        answer = await Promise.race([pastSigningIn().then(past => past ? 'done' : 'not-yet'), asked, noticed, cancelled]);
        shown.abort();
        await asked;
        if (answer !== 'not-yet') break;
      }
      if (answer === 'finished') answer = 'done';
    }
  }
  catch (error) { if (!cancelRequested) { failure = error; throw error; } answer = 'cancel'; }
  finally {
    stop.abort();
    // A clean close writes the new sign-in to the profile; the window is never left running unattended.
    try {
      const started = Date.now();
      if (pid && isAlive(pid)) { try { kill(pid, 'SIGTERM'); } catch {} }
      const waited = !!pid && isAlive(pid);
      if (pid && !await exited(pid, 20000, sleep, isAlive)) {
        insist(!cancelRequested, 'PLAIN_CHROME_STILL_RUNNING', 'Chrome has not finished saving and closing; the protected cookie copy is kept. Ask the user to quit it from its Chrome menu');
        try { kill(pid, 'SIGKILL'); } catch {}
        insist(await exited(pid, 2000, sleep, isAlive), 'PLAIN_CHROME_STILL_RUNNING', 'Chrome is still running; the protected cookie copy is kept. Ask the user to quit it from its Chrome menu');
        throw new Refusal('PLAIN_CHROME_FORCED_CLOSE', `Chrome did not close gracefully; run finish ${name} to check the saved sign-in`);
      }
      close = { elapsedMs: Date.now() - started, waited };
      if (asked) await Promise.resolve(asked).catch(() => {});
      if (snap) {
        protectedWhy ||= guard.lost(a.bridge.profileDir, snap);
        if (protectedWhy) guard.restore(a.bridge.profileDir, snap);
        else guard.discard(snap);
      }
    } catch (error) { failure = error; throw error; } finally {
      clearInterval(cancelWatch);
      if (cancelRequested) answer = 'cancel';
      await updateHandoff(stateFile, generation, state => ({ ...state, status: failure ? 'attention-required' : answer === 'done' ? 'closing' : answer === 'no-answer' ? 'no-answer' : 'cancelled', ...(failure ? { code: failure.code || 'PLAIN_SIGN_IN_FAILED' } : {}) }));
    }
  }
  if (protectedWhy && answer === 'done') throw new Refusal('SIGN_INS_PROTECTED', `${protectedWhy}. ${guard.STORE_LOST_HELP}`);
  if (answer !== 'done') return { account: name, site: key, status: answer === 'no-answer' ? 'no-answer' : 'cancelled', method: 'plain-chrome' };
  // The controlled browser starting right after Chrome closes can fail once; the check is tried a second time.
  const { needsAgentLook, agentLook } = await import('./sign-in.mjs');
  let checked;
  for (let attempt = 1; ; attempt++) {
    try { checked = await deps.check(); break; } catch (e) {
      if (needsAgentLook(s.identity, e)) return { ...await agentLook(file, name, a, key, e), method: 'plain-chrome', close };
      if (attempt < 2) continue;
      const signedOut = e.code === 'SIGNED_OUT';
      await updateHandoff(stateFile, generation, state => ({ ...state, status: 'attention-required', code: e.code || 'CHECK_FAILED', close }));
      return { account: name, site: key, status: signedOut ? 'not-signed-in' : 'attention-required', method: 'plain-chrome', code: e.code || 'CHECK_FAILED', close, next: ['--accounts', file, signedOut ? 'open' : 'finish', name, '--site', key] };
    }
  }
  if (checked?.status !== 'signed-in') return { ...await agentLook(file, name, a, key), method: 'plain-chrome', close };
  // Enrollment records the visible account and learns names only after sign-in has been established.
  const identity = await deps.enroll().catch(() => null);
  await updateHandoff(stateFile, generation, state => ({ ...state, status: 'completed' }));
  return { account: name, site: key, status: 'signed-in', method: 'plain-chrome', close, cookieLearning: identity?.cookieLearning || { count: 0, note: 'No additional sign-in cookie names recorded' }, ...(identity?.expected ? { recorded: identity.expected } : {}) };
}
