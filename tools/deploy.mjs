#!/usr/bin/env node
// Deploy the selected runtimes or refresh installed plugins on one machine:
//   sign-in: its installed runtime (setup), only where it is already installed;
//   text: every WhatsApp engine there (the main one and each account), upgraded and restarted;
//   Claude Code: devdroid plugins updated before engine restarts; remote bundles pin clean local HEAD.
// Usage: node tools/deploy.mjs [--host SSH_ALIAS] [--only sign-in,text,plugins]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { waitForCatchup } from './text-catchup.mjs';
import { verifyMacAlertCopies } from '../scripts/vendor-mac-alert.mjs';
import { releaseSnapshot, remotePlugins, verifyRemoteAsk } from './deploy-release.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2), opt = k => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const host = opt('--host'), only = new Set((opt('--only') || 'sign-in,text,plugins').split(','));
const report = [];
const run = (bin, a, o = {}) => { const r = spawnSync(bin, a, { encoding: 'utf8', timeout: 900000, ...o }); return { ok: r.status === 0, out: (r.stdout || '') + (r.stderr || '') }; };
const ssh = cmd => run('ssh', ['-o', 'BatchMode=yes', host, cmd]);
const okJSON = out => { try { const lines = out.trim().split('\n'); for (let i = lines.length; i > 0; i--) { try { return JSON.parse(lines.slice(i - 1).join('\n')); } catch {} } } catch {} return null; };
const step = (name, r, detail = '') => { report.push({ step: name, ok: r.ok, detail: detail || (r.ok ? '' : r.out.trim().slice(-300)) }); };
let release, source = ROOT;
process.once('exit',()=>{if(release)fs.rmSync(release.directory,{recursive:true,force:true});});

// Every release stage requires current vendored sources and the complete sign-in checksum manifest.
try {
  verifyMacAlertCopies();
  const check=run(process.execPath,[path.join(ROOT,'plugins/sign-in/scripts/runtime-check.mjs')],{timeout:30000});
  if(!check.ok)throw new Error('Sign-in runtime checksums are stale: '+check.out.trim().slice(-1000)+'; run node plugins/sign-in/scripts/runtime-check.mjs --update and commit the manifest');
} catch(e) {
  console.error('FAIL release preflight: '+e.message);
  process.exit(1);
}

if(host)try {
  release=releaseSnapshot(ROOT,run);source=release.source;
  console.log(`Deploying ${release.commit} to ${host}`);
} catch(e) { console.error('FAIL release preflight: '+e.message);process.exit(1); }

if (only.has('plugins')) {
  if(host)try {
    const result=remotePlugins({host,release,run});step('devdroid plugins',result,result.detail);
  } catch(e) { console.error('FAIL devdroid plugins: '+e.message);process.exit(1); }
  else {
    step('devdroid marketplace refreshed', run('claude', ['plugin', 'marketplace', 'update', 'devdroid']));
    let installed = [];
    try { installed = Object.keys(JSON.parse(fs.readFileSync(path.join(os.homedir(), '.claude/plugins/installed_plugins.json'), 'utf8')).plugins || {}).filter(k => k.endsWith('@devdroid')); } catch {}
    for (const p of installed) { const r = run('claude', ['plugin', 'update', p]); step(`plugin ${p}`, r, (r.out.match(/updated from \S+ to \S+|already at the latest version/) || [''])[0]); }
    if(report.some(r=>!r.ok)){for(const r of report)console.error(`${r.ok?'ok':'FAIL'} ${r.step} ${r.detail}`);process.exit(1);}
  }
}

if (only.has('sign-in')) {
  const src = path.join(source, 'plugins', 'sign-in');
  // A deploy upgrades an installed sign-in; its first setup needs the person at that machine.
  if (host ? !ssh('test -f ~/.devdroid/browser/install.json').ok : !fs.existsSync(path.join(os.homedir(), '.devdroid/browser/install.json'))) {
    step('sign-in skipped', { ok: true, out: '' }, 'not installed on ' + (host || 'this machine') + '; its first setup runs with the person there');
  } else if (host) {
    step('sign-in copied', run('rsync', ['-a', '--delete', '--exclude', 'node_modules', src + '/', `${host}:.devdroid/sign-in-src/`]));
    const r = ssh('cd ~/.devdroid/sign-in-src && bash -lc "node scripts/sign-in.mjs setup"'), j = okJSON(r.out);
    step('sign-in setup', { ok: r.ok && j?.ok, out: r.out }, j?.data ? `healthy ${j.data.healthy}${j.data.pinsMoved ? ', pins moved' : ''}` : '');
  } else {
    const r = run(process.execPath, [path.join(src, 'scripts', 'sign-in.mjs'), 'setup']), j = okJSON(r.out);
    step('sign-in setup', { ok: r.ok && j?.ok, out: r.out }, j?.data ? `healthy ${j.data.healthy}${j.data.pinsMoved ? ', pins moved' : ''}` : '');
  }
}

if (only.has('text')) {
  const setup = path.join(source, 'plugins', 'text', 'scripts', 'setup.cjs');
  // The engines there: the main one and each account under accounts/.
  const list = host ? ssh('cd ~/.devdroid/text 2>/dev/null && ls -d accounts/*/ 2>/dev/null; true').out : (() => { try { return fs.readdirSync(path.join(os.homedir(), '.devdroid/text/accounts')).map(a => `accounts/${a}/`).join('\n'); } catch { return ''; } })();
  const accounts = ['main', ...list.split('\n').map(s => s.trim()).filter(Boolean).map(s => s.split('/')[1]).filter(Boolean)];
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'deploy-text-'));
  try {
    for (const acct of accounts) {
      const rel = acct === 'main' ? '.devdroid/text' : `.devdroid/text/accounts/${acct}`, dir = path.join(tmp, acct); fs.mkdirSync(dir, { mode: 0o700 });
      let config = path.join(os.homedir(), rel, 'config.json'), rules = path.join(os.homedir(), rel, 'rules.json');
      if (host) {
        const c = run('scp', ['-q', `${host}:${rel}/config.json`, `${host}:${rel}/rules.json`, dir + '/']);
        if (!c.ok) { step(`text ${acct}: fetch its config`, c); continue; }
        config = path.join(dir, 'config.json'); rules = path.join(dir, 'rules.json');
      }
      if (!fs.existsSync(config)) continue;
      const r = run(process.execPath, [setup, 'install', '--upgrade', ...(host ? ['--host', host] : []), ...(acct === 'main' ? [] : ['--account', acct]), '--config', config, '--rules', rules]);
      step(`text ${acct} upgraded`, { ok: r.ok && okJSON(r.out)?.ok !== false, out: r.out });
    }
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
  // Restart so the engines run the new code (an upgrade replaces files only).
  for (const acct of accounts) {
    try {
      await waitForCatchup(async remainingMs => {
        const argv = [path.join(source,'plugins/text/scripts/text.cjs'),'ping',...(acct==='main'?[]:['--account',acct])];
        const r=run(process.execPath,[...argv,...(host?['--via',host]:[])],{timeout:Math.min(5000,remainingMs)});
        return r.ok ? okJSON(r.out) : null;
      });
      const service=acct==='main'?'devdroid-text':`devdroid-text-${acct}`;
      if(host)verifyRemoteAsk({host,release,run});
      if (host) step(`text ${acct} restarted`,ssh(`systemctl --user restart ${service}.service`));
      else if (process.platform==='darwin') step(`text ${acct} restarted`,run('bash',['-c',`launchctl kickstart -k gui/$(id -u)/com.devdroid.text${acct==='main'?'':'.'+acct}`]));
      else step(`text ${acct} restarted`,run('systemctl',['--user','restart',service+'.service']));
    } catch(e) {step(`text ${acct} restart skipped`,{ok:false,out:e.message});}
  }
}

for (const r of report) console.log(`${r.ok ? 'ok  ' : 'FAIL'}  ${r.step}${r.detail ? '  —  ' + r.detail.replace(/\s+/g, ' ') : ''}`);
process.exit(report.every(r => r.ok) ? 0 : 1);
