import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { HOME, insist, run, read, locked, opencli } from './core.mjs';
import { pins } from '../browser/settings.mjs';
import {socketPath,unixFetch} from '../browser/private-cdp.mjs';

export async function daemonStatus(fetcher = (url,init)=>unixFetch(socketPath('opencli'),'/status',init)) {
  try {
    const r = await fetcher('http://localhost/status', { headers: { 'X-OpenCLI': '1' }, signal: AbortSignal.timeout(2000) });
    insist(r.ok, 'DAEMON_SOCKET_OCCUPIED', 'The private OpenCLI socket answers with an unexpected service');
    const data = await r.json(); insist(typeof data.daemonVersion === 'string', 'DAEMON_SOCKET_OCCUPIED', 'Unrecognized daemon on the private socket'); return data;
  } catch (e) { if (['ENOENT','ECONNREFUSED'].includes(e.code)||['ENOENT','ECONNREFUSED'].includes(e.cause?.code))return null;if (e.code || e.name === 'SyntaxError') throw e; return null; }
}
export async function compatible({ start = false, execute = run, status = daemonStatus, launch, cli = opencli() } = {}) {
  const version = (await execute(cli, ['--version'])).stdout.trim();
  insist(version === pins.opencli.version, 'CLI_CONFLICT', 'Select OpenCLI ' + pins.opencli.version + '; no daemon was changed');
  // Only the private daemon for this installation may serve its extension.
  const current = await status();
  if (current && current.daemonVersion !== version) {
    // Name the OpenCLI that runs it and the fix, so nobody has to hunt for the other install.
    let command = ''; try { command = (await execute('ps', ['-ww', '-o', 'command=', '-p', String(current.pid)])).stdout.trim(); } catch { /* gone */ }
    insist(false, 'DAEMON_CONFLICT', `An OpenCLI ${current.daemonVersion} daemon${command ? ' (' + command.slice(0, 160) + ')' : ''} serves this installation, but sign-in uses ${version}. Run sign-in setup to align its private runtime`);
  }
  if (current || !start) { insist(current || start, 'DAEMON_STOPPED', 'Daemon is stopped; run bridge ACCOUNT'); return current; }
  return locked(path.join(HOME,'opencli-daemon'), async () => {
    const again = await status();
    if (again) { insist(again.daemonVersion === version, 'DAEMON_CONFLICT', 'Another daemon appeared; nothing was replaced'); return again; }
    if (launch) await launch();
    else {
      const executable=path.isAbsolute(cli)?cli:(await execute('which',[cli])).stdout.trim();
      let dir = path.dirname(fs.realpathSync(executable));
      while (!fs.existsSync(path.join(dir, 'package.json')) && dir !== path.dirname(dir)) dir = path.dirname(dir);
      const pkg = read(path.join(dir, 'package.json'));
      insist(pkg.name === pins.opencli.package && pkg.version === version, 'CLI_LAYOUT', 'Cannot locate the pinned stock daemon');
      const child = spawn(process.execPath, [path.join(dir, 'dist/src/daemon.js')], { detached: true, stdio: 'ignore' });
      await new Promise((resolve, reject) => { child.once('spawn', resolve); child.once('error', reject); }); child.unref();
    }
    const end = Date.now() + 10000;
    while (Date.now() < end) {
      const found = await status();
      if (found) { insist(found.daemonVersion === version, 'DAEMON_CONFLICT', 'A different daemon appeared'); return found; }
      await new Promise(r => setTimeout(r, 100));
    }
    throw new Error('Stock OpenCLI daemon did not start');
  });
}

export async function ownerAccess() {
  socketPath('opencli');
  if(fs.existsSync(HOME)){
    const stat=fs.lstatSync(HOME);
    insist(stat.isDirectory()&&!stat.isSymbolicLink()&&stat.uid===process.getuid()&&(stat.mode&0o077)===0,'CONTROL_PERMISSIONS','Login data directory must belong only to this user');
  }
}
