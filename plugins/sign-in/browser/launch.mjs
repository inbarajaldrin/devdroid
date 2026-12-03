import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { insist, run, quote } from '../lib/core.mjs';

export async function requireMacDesktop({ uid = process.getuid?.(), consoleUid = () => fs.statSync('/dev/console').uid, execute = run } = {}) {
  const current = consoleUid();
  insist(current > 0 && current === uid, 'MAC_SIGN_IN_REQUIRED', 'Sign in at the Mac first, using the account that owns this login');
  try { await execute('/bin/launchctl', ['print', `gui/${uid}`]); }
  catch { insist(false, 'MAC_SIGN_IN_REQUIRED', 'Sign in at the Mac first; its desktop session is unavailable'); }
}

// LaunchServices supplies the desktop's security session even when the caller arrived over SSH.
// A temporary app opens the DevTools FIFOs before exec, so Chrome keeps fd 3/4 and its own signature.
export async function launchChrome(binary, args, { pipe, logFile, pid: findPid, ...options } = {}, dependencies = {}) {
  const d = { system: process.platform, uid: process.getuid?.(), consoleUid: () => fs.statSync('/dev/console').uid,
    execute: run, spawn, sleep: ms => new Promise(r => setTimeout(r, ms)), ...dependencies };
  if (d.system !== 'darwin') {
    const child = d.spawn(binary, args, { detached: true, stdio: 'ignore', ...options });
    await new Promise((resolve, reject) => { child.once('spawn', resolve); child.once('error', reject); });
    child.unref();
    return { pid: child.pid, child };
  }
  await requireMacDesktop(d);
  let arm64 = '0';
  try { arm64 = (await d.execute('/usr/sbin/sysctl', ['-n', 'hw.optional.arm64'])).stdout.trim(); }
  catch (e) { if (process.arch === 'arm64') throw e; /* Intel macOS may not expose the optional ARM capability. */ }
  insist(['0', '1'].includes(arm64), 'MAC_ARCH_UNKNOWN', 'The Mac CPU architecture could not be determined; Chrome was not launched');
  insist(!args.includes('--remote-debugging-pipe') || pipe?.paths?.length === 2, 'DEVTOOLS_PIPE_REQUIRED', 'The controlled browser needs its DevTools pipe');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sign-in-launch-'));
  try {
    const app = path.join(dir, 'Sign-in Chrome.app'), contents = path.join(app, 'Contents');
    fs.mkdirSync(path.join(contents, 'MacOS'), { recursive: true, mode: 0o700 });
    fs.writeFileSync(path.join(contents, 'Info.plist'), '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleExecutable</key><string>launch</string><key>CFBundleIdentifier</key><string>dev.devdroid.signin.launch</string><key>CFBundlePackageType</key><string>APPL</string></dict></plist>', { mode: 0o600 });
    const redirects = [logFile ? `>>${quote(logFile)} 2>&1` : '>/dev/null 2>&1',
      ...(pipe?.paths || []).map((file, i) => `${i + 3}<>${quote(file)}`)].join(' ');
    fs.writeFileSync(path.join(contents, 'MacOS/launch'), `#!/bin/sh\nexec /usr/bin/arch -${arm64 === '1' ? 'arm64' : 'x86_64'} "$@" </dev/null ${redirects}\n`, { mode: 0o700 });
    await d.execute('/usr/bin/open', ['-n', '-g', '-a', app, '--args', binary, ...args]);
    for (let i = 0; i < 150; i++) {
      const pid = await findPid();
      // The helper's shell briefly has the same arguments. Wait for exec before deleting its app.
      if (pid) {
        let executable;
        try { executable = (await d.execute('/bin/ps', ['-ww', '-p', String(pid), '-o', 'comm='])).stdout.trim(); }
        catch { await d.sleep(200); continue; }
        let matches = executable === binary;
        if (!matches) try { matches = fs.realpathSync(executable) === fs.realpathSync(binary); } catch {}
        if (matches) return { pid };
      }
      await d.sleep(200);
    }
    insist(false, 'CHROME_START_FAILED', 'Chrome did not start with the configured login profile in the Mac desktop session');
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}
