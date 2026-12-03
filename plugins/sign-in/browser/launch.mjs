import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { insist, run, quote, processStart } from '../lib/core.mjs';

export async function requireMacDesktop({ uid = process.getuid?.(), consoleUid = () => fs.statSync('/dev/console').uid, execute = run } = {}) {
  const current = consoleUid();
  insist(current > 0 && current === uid, 'MAC_SIGN_IN_REQUIRED', 'Sign in at the Mac first, using the account that owns this login');
  try { await execute('/bin/launchctl', ['print', `gui/${uid}`]); }
  catch { insist(false, 'MAC_SIGN_IN_REQUIRED', 'Sign in at the Mac first; its desktop session is unavailable'); }
}

// Execute Chrome itself: LaunchServices would make a login the person's normal Chrome.
// SSH cannot adopt the desktop's audit session with unprivileged `launchctl asuser`.
// A one-shot GUI LaunchAgent can, and leaves only its independently running Chrome behind.
export async function launchChrome(binary, args, { pipe, logFile, pid: _findPid, ...options } = {}, dependencies = {}) {
  const d = { system: process.platform, uid: process.getuid?.(), consoleUid: () => fs.statSync('/dev/console').uid,
    execute: run, spawn, start: processStart, kill: (pid, signal) => process.kill(pid, signal), sleep: ms => new Promise(r => setTimeout(r, ms)), ...dependencies };
  if (d.system === 'darwin') await requireMacDesktop(d);
  if (d.system !== 'darwin' || (await d.execute('/bin/launchctl', ['managername'])).stdout.trim() === 'Aqua') {
    const child = d.spawn(binary, args, { detached: true, stdio: 'ignore', ...options });
    await new Promise((resolve, reject) => { child.once('spawn', resolve); child.once('error', reject); });
    child.unref();
    return { pid: child.pid, child };
  }
  insist(!args.includes('--remote-debugging-pipe') || pipe?.paths?.length === 2, 'DEVTOOLS_PIPE_REQUIRED', 'The controlled browser needs its DevTools pipe');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sign-in-launch-'));
  const label = `dev.devdroid.signin.${path.basename(dir)}`, domain = `gui/${d.uid}`;
  const pidFile = path.join(dir, 'pid'), plist = path.join(dir, 'launch.plist');
  const xml = value => String(value).replace(/[<>&"']/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;' })[c]);
  let loaded = false, pid, birth, started = false;
  try {
    const redirects = (pipe?.paths || []).map((file, i) => `${i + 3}<>${quote(file)}`).join(' ');
    const command = `umask 077\n"$@" </dev/null ${redirects} &\nprintf '%s\\n' "$!" >${quote(pidFile)}\n`;
    const argv = ['/bin/sh', '-c', command, 'sign-in-chrome', binary, ...args];
    fs.writeFileSync(plist, `<?xml version="1.0"?><plist version="1.0"><dict>
<key>Label</key><string>${xml(label)}</string>
<key>ProgramArguments</key><array>${argv.map(arg => `<string>${xml(arg)}</string>`).join('')}</array>
<key>RunAtLoad</key><true/><key>AbandonProcessGroup</key><true/>
<key>LimitLoadToSessionType</key><string>Aqua</string>
<key>StandardOutPath</key><string>${xml(logFile || '/dev/null')}</string>
<key>StandardErrorPath</key><string>${xml(logFile || '/dev/null')}</string>
</dict></plist>`, { mode: 0o600 });
    await d.execute('/bin/launchctl', ['bootstrap', domain, plist]); loaded = true;
    for (let i = 0; i < 150; i++) {
      if (!pid) try {
        const text = fs.readFileSync(pidFile, 'utf8').trim();
        if (/^[1-9]\d*$/.test(text)) { pid = Number(text); birth = d.start(pid); }
      } catch (e) { if (e.code !== 'ENOENT') throw e; }
      if (pid) {
        let executable;
        try { executable = (await d.execute('/bin/ps', ['-ww', '-p', String(pid), '-o', 'comm='])).stdout.trim(); }
        catch { await d.sleep(200); continue; }
        let matches = executable === binary;
        if (!matches) try { matches = fs.realpathSync(executable) === fs.realpathSync(binary); } catch {}
        if (matches) {
          await d.execute('/bin/launchctl', ['bootout', `${domain}/${label}`]); loaded = false;
          started = true; return { pid };
        }
      }
      await d.sleep(200);
    }
    insist(false, 'CHROME_START_FAILED', 'Chrome did not start with the configured login profile in the Mac desktop session');
  } finally {
    try { if (loaded) await d.execute('/bin/launchctl', ['bootout', `${domain}/${label}`]); }
    finally {
      if (birth && !started && d.start(pid) === birth) try { d.kill(pid, 'SIGTERM'); } catch {}
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
}
