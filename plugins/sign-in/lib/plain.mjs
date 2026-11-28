// Some sign-in pages refuse any browser that a tool can control .
// open --plain lets the person sign in through plain Google Chrome on the same profile instead: the login's own
// browser closes, Chrome opens the profile with no control port, extension or debugging flags, the person signs in
// and clicks Done, and Chrome closes cleanly so the sign-in is saved. The login's own browser then starts as usual
// and the sign-in is checked and recorded exactly as after any hand-off.
import { spawn } from 'node:child_process';
import { insist, local, Refusal } from './core.mjs';

const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };
async function exited(pid, ms, sleep) { for (const end = Date.now() + ms; Date.now() < end; await sleep(250)) if (!alive(pid)) return true; return !alive(pid); }

export function plainArgs(profileDir, url) {
  return [`--user-data-dir=${profileDir}`, '--no-first-run', '--no-default-browser-check', '--new-window', url];
}

export async function openPlain(file, name, a, site, d = {}) {
  insist(local(a.machine), 'WRONG_MACHINE', 'Plain sign-in opens Chrome on the machine that holds the login; sign in to a login on this machine and carry it there instead');
  const sleep = d.sleep || (ms => new Promise(r => setTimeout(r, ms)));
  const { siteAt } = await import('./accounts.mjs');
  const [key, s] = siteAt(a, site);
  const deps = {
    binary: async () => (await import('../browser/settings.mjs')).binary(),
    stop: async () => (await import('../browser/ext-bridge.mjs')).command(file, 'bridge-down', name),
    pid: async () => (await import('../browser/ext-bridge.mjs')).profilePid(a.bridge.profileDir),
    launch: (bin, args) => { const c = spawn(bin, args, { detached: true, stdio: 'ignore' }); c.unref(); return c.pid; },
    raise: async pid => { if (process.platform === 'darwin') await (await import('../browser/desktop.mjs')).macRaise({ pid, title: '' }); },
    ask: async (title, message, options) => (await import('./approval.mjs')).doneOnScreen(title, message, options),
    check: async () => (await import('../scripts/sign-in.mjs')).main(['--accounts', file, 'check', name, '--site', key]),
    enroll: async () => (await import('./sign-in.mjs')).enroll(file, name, key),
    ...d,
  };
  // Any sign-in already waiting in the login's own browser gives way first.
  try { const { cancelHandoff, signInFile } = await import('./sign-in.mjs'); const { read } = await import('./core.mjs'); const f = signInFile(file, name, a, key), st = read(f); if (['opening', 'waiting-for-user'].includes(st.status)) await cancelHandoff(f, st, a); } catch { /* no hand-off waiting */ }
  // Chrome takes a few seconds to exit after the login's browser is closed; the profile is free only then.
  if (await deps.pid()) await deps.stop();
  for (let i = 0; i < 60 && await deps.pid(); i++) await sleep(250);
  insist(!await deps.pid(), 'BRIDGE_RUNNING', 'The login browser is still open for other work; finish it and try again');
  // What the profile holds before signing in: to learn the sign-in cookies the first time, and to notice them
  // arriving once they are learned, so the person need not press Done.
  const cookies = await import('./cookies.mjs'), origin = s.identity?.url || s.signInUrl;
  const readCookies = deps.readCookies || (() => cookies.fileCookies(a.bridge.profileDir, origin));
  const before = readCookies(), learned = s.identity?.signInCookies;
  const watch = !!learned?.length && cookies.verdict(learned, before) !== 'present';
  // The saved sign-ins are copied aside first; a start that comes up without them is stopped and undone.
  const guard = deps.guard || await import('./cookie-guard.mjs'), snap = guard.snapshot(a.bridge.profileDir);
  const pid = deps.launch(await deps.binary(), plainArgs(a.bridge.profileDir, s.signInUrl));
  insist(pid, 'PLAIN_CHROME_FAILED', 'Google Chrome did not start');
  await sleep(snap.count ? 2500 : 1500);
  const why = guard.lost(a.bridge.profileDir, snap);
  if (why) {
    try { process.kill(pid, 'SIGTERM'); } catch {}
    for (let i = 0; i < 40 && await deps.pid(); i++) await sleep(250);
    guard.restore(a.bridge.profileDir, snap);
    throw new Refusal('SIGN_INS_PROTECTED', `${why}. ${guard.STORE_LOST_HELP}`);
  }
  guard.discard(snap);
  await deps.raise(pid).catch(() => {});
  const host = new URL(s.signInUrl).hostname.replace(/^www\./, '');
  let answer;
  const stop = new AbortController();
  const message = watch
    ? `Sign in to ${host} in the Chrome window that just opened. It is plain Chrome, which sites that refuse controlled browsers accept.\n\nNothing to click: this closes by itself once you are signed in (Chrome saves a new sign-in within about half a minute). Click Cancel only to stop.`
    : `Sign in to ${host} in the Chrome window that just opened. It is plain Chrome, which sites that refuse controlled browsers accept.\n\nClick Done only when you are back on ${host} and it shows you signed in (your picture or name). The window then closes by itself within about half a minute, once the sign-in is saved.`;
  try {
    const asked = deps.ask(`Sign in: ${host}`, message, { signal: stop.signal, watching: watch });
    // Once this login's sign-in cookies are known, their arrival in the profile is the signal; closing Chrome counts too.
    const noticed = !watch ? new Promise(() => {}) : (async () => {
      while (!stop.signal.aborted) {
        await sleep(3000);
        if (!alive(pid)) return 'done';
        try { if (cookies.verdict(learned, readCookies()) === 'present') { await sleep(3000); return 'done'; } } catch { /* the file is mid-write; look again */ }
      }
    })();
    answer = await Promise.race([asked, noticed]);
    if (answer === 'finished') answer = 'done';
  }
  finally {
    stop.abort();
    // Chrome writes new cookies to disk only about every 30 seconds; closing it sooner loses a fresh sign-in.
    // So after Done it stays open until the site's new cookies are on disk (at most 40 seconds), then closes.
    if (answer === 'done' && alive(pid)) {
      const had = new Set(before.map(c => `${c.host} ${c.name}`));
      for (let i = 0; i < 40 && alive(pid); i++) {
        await sleep(1000);
        try { if (readCookies().some(c => !had.has(`${c.host} ${c.name}`))) { await sleep(2000); break; } } catch { /* the file is mid-write */ }
      }
    }
    // A clean close writes the new sign-in to the profile; the window is never left running unattended.
    if (alive(pid)) { try { process.kill(pid, 'SIGTERM'); } catch {} }
    if (!await exited(pid, 20000, sleep)) { try { process.kill(pid, 'SIGKILL'); } catch {} }
  }
  if (answer !== 'done') return { account: name, site: key, status: answer === 'no-answer' ? 'no-answer' : 'cancelled', method: 'plain-chrome' };
  let checked;
  try { checked = await deps.check(); } catch (e) { return { account: name, site: key, status: 'not-signed-in', method: 'plain-chrome', code: e.code || 'CHECK_FAILED', note: 'Signing in did not finish in that window; open --plain again' }; }
  if (checked?.status !== 'signed-in') return { account: name, site: key, status: 'not-signed-in', method: 'plain-chrome', note: 'Signing in did not finish in that window; open --plain again' };
  // The first sign-in teaches which cookies mean signed in, for later checks and for finishing without Done.
  if (!learned?.length) try { const found = cookies.learn(before, readCookies()); if (found.length) await (deps.recordCookies || (async list => (await import('./accounts.mjs')).recordCookies(file, name, key, list)))(found); } catch { /* learning is a bonus */ }
  const identity = await deps.enroll().catch(() => null);
  return { account: name, site: key, status: 'completed', method: 'plain-chrome', ...(identity?.expected ? { recorded: identity.expected } : {}) };
}
