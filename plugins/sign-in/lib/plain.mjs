// The person signs in through plain Google Chrome on the same profile: the login's own
// browser closes, Chrome opens the profile with no control port, extension or debugging flags, the person signs in
// and clicks Done, and Chrome closes cleanly so the sign-in is saved. The login's own browser then starts as usual
// and the sign-in is checked and recorded exactly as after any hand-off.
import { launchChrome, requireMacDesktop } from '../browser/launch.mjs';
import fs from 'node:fs';
import crypto from 'node:crypto';
import { insist, local, Refusal, run, read, atomicJSON, processStart, stateLocked } from './core.mjs';

// Cancellation is handled by the command that owns plain Chrome and its Done window.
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
  if (['completed', 'cancelled', 'no-answer', 'attention-required'].includes(state.status)) return result(state.status);
  insist(state.workerStart && processStart(state.pid) === state.workerStart, 'PLAIN_SIGN_IN_STOPPED', 'The command owning this plain sign-in has stopped; its cancellation cannot be acknowledged');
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

export async function openPlain(file, name, a, site, d = {}) {
  insist(local(a.machine), 'WRONG_MACHINE', 'Plain sign-in opens Chrome on the machine that holds the login; sign in to a login on this machine and carry it there instead');
  const isAlive = d.alive || alive, kill = d.kill || ((pid, signal) => process.kill(pid, signal));
  const sleep = d.sleep || (ms => new Promise(r => setTimeout(r, ms)));
  const { siteAt } = await import('./accounts.mjs');
  const [key, s] = siteAt(a, site);
  const deps = {
    preflight: async () => { (await import('./approval.mjs')).canAskOnScreen(); if (process.platform === 'darwin') await requireMacDesktop(); },
    binary: async () => (await import('../browser/settings.mjs')).binary(),
    stop: async () => (await import('../browser/ext-bridge.mjs')).command(file, 'bridge-down', name),
    pid: async () => (await import('../browser/ext-bridge.mjs')).profilePid(a.bridge.profileDir),
    launch: async (bin, args) => (await launchChrome(bin, args, { pid: () => deps.pid() })).pid,
    raise: async pid => { if (process.platform === 'darwin') await (await import('../browser/desktop.mjs')).macRaise({ pid, title: '' }); },
    window: (pid, options) => waitForPlainWindow(pid, { sleep, ...options }),
    ask: async (title, message, options) => (await import('./approval.mjs')).doneOnScreen(title, message, options),
    check: async () => (await import('../scripts/sign-in.mjs')).main(['--accounts', file, 'check', name, '--site', key]),
    enroll: async () => (await import('./sign-in.mjs')).enroll(file, name, key),
    ...d,
  };
  await deps.preflight();
  // Any sign-in already waiting in the login's own browser gives way first.
  try { const { cancelHandoff, signInFile } = await import('./sign-in.mjs'); const { read } = await import('./core.mjs'); const f = signInFile(file, name, a, key), st = read(f); if (st.method !== 'plain-chrome' && ['opening', 'waiting-for-user'].includes(st.status)) await cancelHandoff(f, st, a); } catch { /* no hand-off waiting */ }
  const { signInFile, handoffOwner, updateHandoff } = await import('./sign-in.mjs');
  const stateFile = signInFile(file, name, a, key), generation = crypto.randomUUID();
  await stateLocked(stateFile, () => {
    const old = fs.existsSync(stateFile) ? read(stateFile) : null;
    insist(!old || old.method !== 'plain-chrome' || !['opening', 'waiting-for-user', 'cancelling', 'closing'].includes(old.status) || processStart(old.pid) !== old.workerStart, 'PLAIN_SIGN_IN_BUSY', 'A plain sign-in is already open for this login');
    atomicJSON(stateFile, { owner: handoffOwner(file, name, a, key), generation, method: 'plain-chrome', status: 'opening', pid: process.pid, workerStart: processStart(process.pid) });
  });
  let answer, asked, pid, protectedWhy, failure, cancelRequested = false;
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
  let snap, before, learned, readCookies, cookies;
  const guard = deps.guard || await import('./cookie-guard.mjs');
  try {
    // Chrome takes a few seconds to exit after the login's browser is closed; the profile is free only then.
    if (await deps.pid()) await deps.stop();
    for (let i = 0; i < 60 && await deps.pid(); i++) await sleep(250);
    insist(!await deps.pid(), 'BRIDGE_RUNNING', 'The login browser is still open for other work; finish it and try again');
    // What the profile holds before signing in: to learn the sign-in cookies the first time, and to notice them
    // arriving once they are learned, so the person need not press Done.
    cookies = await import('./cookies.mjs');
    const origin = s.identity?.url || s.signInUrl;
    readCookies = deps.readCookies || (() => cookies.fileCookies(a.bridge.profileDir, origin));
    before = readCookies(); learned = s.identity?.signInCookies;
    const watch = !!learned?.length && cookies.verdict(learned, before) !== 'present';
    // The saved sign-ins are copied aside first; a start that comes up without them is stopped and undone.
    snap = guard.snapshot(a.bridge.profileDir);
    const host = new URL(s.signInUrl).hostname.replace(/^www\./, '');
    const message = watch
      ? `Sign in to ${host} in the Chrome window that just opened.\n\nNothing to click: this closes by itself once you are signed in (Chrome saves a new sign-in within about half a minute). Click Cancel only to stop.`
      : `Sign in to ${host} in the Chrome window.\n\nThen click Done here when you are back on ${host} and it shows you signed in (your picture or name). Chrome closes within about half a minute, once the sign-in is saved.`;
    stop.signal.throwIfAborted();
    pid = await deps.launch(await deps.binary(), plainArgs(a.bridge.profileDir, s.signInUrl));
    insist(pid, 'PLAIN_CHROME_FAILED', 'Google Chrome did not start');
    const bounds = await deps.window(pid, { signal: stop.signal });
    protectedWhy = guard.lost(a.bridge.profileDir, snap);
    if (protectedWhy && !cancelRequested) throw new Refusal('SIGN_INS_PROTECTED', `${protectedWhy}. ${guard.STORE_LOST_HELP}`);
    if (cancelRequested) { answer = 'cancel'; }
    else {
      await deps.raise(pid).catch(() => {});
      await updateHandoff(stateFile, generation, state => state.status === 'cancelling' ? state : { ...state, status: 'waiting-for-user' });
      asked = deps.ask(`Sign in: ${host}`, message, { signal: stop.signal, watching: watch, placement: 'side', bounds });
      // Once this login's sign-in cookies are known, their arrival in the profile is the signal; closing Chrome counts too.
      const noticed = !watch ? new Promise(() => {}) : (async () => {
        while (!stop.signal.aborted) {
          await sleep(3000);
          if (!isAlive(pid)) return 'done';
          try { if (cookies.verdict(learned, readCookies()) === 'present') { await sleep(3000); return 'done'; } } catch { /* the file is mid-write; look again */ }
        }
      })();
      answer = await Promise.race([asked, noticed, cancelled]);
      if (answer === 'finished') answer = 'done';
    }
  }
  catch (error) { if (!cancelRequested) { failure = error; throw error; } answer = 'cancel'; }
  finally {
    stop.abort();
    if (asked) await Promise.resolve(asked).catch(() => {});
    // Chrome writes new cookies to disk only about every 30 seconds; closing it sooner loses a fresh sign-in.
    // So after Done it stays open until the site's new cookies are on disk (at most 40 seconds), then closes.
    if (answer === 'done' && isAlive(pid)) {
      const had = new Set(before.map(c => `${c.host} ${c.name}`));
      for (let i = 0; i < 40 && isAlive(pid) && !cancelRequested; i++) {
        await sleep(1000);
        try { if (readCookies().some(c => !had.has(`${c.host} ${c.name}`))) { await sleep(2000); break; } } catch { /* the file is mid-write */ }
      }
    }
    // A clean close writes the new sign-in to the profile; the window is never left running unattended.
    try {
      if (pid && isAlive(pid)) { try { kill(pid, 'SIGTERM'); } catch {} }
      if (pid && !await exited(pid, 20000, sleep, isAlive)) {
        insist(!cancelRequested, 'PLAIN_CHROME_STILL_RUNNING', 'Chrome has not finished saving and closing; the protected cookie copy is kept');
        try { kill(pid, 'SIGKILL'); } catch {}
        insist(await exited(pid, 2000, sleep, isAlive), 'PLAIN_CHROME_STILL_RUNNING', 'Chrome is still running; the protected cookie copy is kept');
      }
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
  let checked;
  try { checked = await deps.check(); } catch (e) { await updateHandoff(stateFile, generation, state => ({ ...state, status: 'attention-required', code: e.code || 'CHECK_FAILED' })); return { account: name, site: key, status: 'not-signed-in', method: 'plain-chrome', code: e.code || 'CHECK_FAILED', note: 'Signing in did not finish in that window; open the login again' }; }
  if (checked?.status !== 'signed-in') { await updateHandoff(stateFile, generation, state => ({ ...state, status: 'attention-required' })); return { account: name, site: key, status: 'not-signed-in', method: 'plain-chrome', note: 'Signing in did not finish in that window; open the login again' }; }
  // The first sign-in teaches which cookies mean signed in, for later checks and for finishing without Done.
  if (!learned?.length) try { const found = cookies.learn(before, readCookies()); if (found.length) await (deps.recordCookies || (async list => (await import('./accounts.mjs')).recordCookies(file, name, key, list)))(found); } catch { /* learning is a bonus */ }
  const identity = await deps.enroll().catch(() => null);
  await updateHandoff(stateFile, generation, state => ({ ...state, status: 'completed' }));
  return { account: name, site: key, status: 'completed', method: 'plain-chrome', ...(identity?.expected ? { recorded: identity.expected } : {}) };
}
