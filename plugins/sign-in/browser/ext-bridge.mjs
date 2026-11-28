#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import os from 'node:os';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { HOME, insist, Refusal, run, json, privateDir, locked, opencli, read, local, hostKey, processStart, atomicJSON } from '../lib/core.mjs';
import { load, accountsPath, recordContext } from '../lib/accounts.mjs';
import { compatible, privateHolder } from '../lib/daemon.mjs';
import { browserCDP, ensureExtension, extensionContext, devtoolsPipe, extensionRefusal, personWindow } from './opencli-bridge.mjs';
import { binary, pins } from './settings.mjs';
import { desktop as currentDesktop, raiseWindow, presentWindow, macRaise, WINDOW_CLASS } from './desktop.mjs';
import {bridgeWork,lifecycleFile} from '../lib/bridge-lifecycle.mjs';
import * as guard from '../lib/cookie-guard.mjs';

// Login browsers adopt by exact profile; only positively owned processes may stop.
// On a Linux desktop Chrome waits, without a window of its own, while the keyring's password prompt is open.
export async function keyringPrompt(execute = run) {
  if (process.platform !== 'linux') return false;
  try { return (await execute('pgrep', ['-u', String(process.getuid?.() ?? ''), '-x', 'gcr-prompter'])).stdout.trim().length > 0; } catch { return false; }
}
export async function profilePid(profileDir, execute = run, expectedPort) {
  const { stdout } = await execute('ps', ['-ww', '-axo', 'pid=,command=']);
  for (const line of stdout.split('\n')) {
    const match = line.trim().match(/^(\d+)\s+(.+)$/);
    if (!match || match[2].includes('--type=')) continue;
    const configured = match[2].match(/(?:^| )--user-data-dir=(.*?)(?= --[a-z-]+(?:=| |$)| about:blank(?: |$)|$)/)?.[1];
    if (configured !== profileDir) continue;
    const port = Number(match[2].match(/(?:^| )--remote-debugging-port=(\d+)(?: |$)/)?.[1]);
    insist(expectedPort === undefined || port === expectedPort, 'PROFILE_PORT_MISMATCH', 'The existing profile uses another debugging port; no launch was attempted');
    return Number(match[1]);
  }
  return null;
}
async function until(work, deadline = 30000) {
  const end = Date.now() + deadline;
  let last;
  while (Date.now() < end) {
    try { const found = await work(); if (found) return found; } catch (e) { last = e; }
    await new Promise(r => setTimeout(r, 200));
  }
  throw last || new Error('Bridge readiness timed out');
}
async function portFree(port) {
  await new Promise((resolve, reject) => {
    const s = net.createServer(); s.once('error', reject);
    s.listen(port, '127.0.0.1', () => s.close(resolve));
  });
}
// The extension is loaded over the DevTools pipe on every launch; the port serves OpenCLI's own checks.
// A visible browser starts with no window, so launching never takes the person's focus: agent work opens
// its own unfocused window behind theirs.
// On KDE Plasma and GNOME a window class of their own lets the desktop keep login windows from taking focus.
// A person signing in from another machine sees the login's tab through Chrome's own inspector, opened on their
// screen over the expiring tunnel. Chrome refuses control connections from any page origin it was not started
// with; only its inspector's origin is allowed, which no website can take on (a localhost or * origin would let any
// page on either machine take over the login browser).
export const LIVE_VIEW_ORIGIN = 'devtools://devtools';
// Whether a running login browser was started allowing the live view (one started before it was added was not).
export async function liveViewReady(profileDir, execute = run) {
  const { stdout } = await execute('ps', ['-ww', '-axo', 'pid=,command=']);
  return stdout.split('\n').some(l => !l.includes('--type=') && l.includes(`--user-data-dir=${profileDir}`) && l.includes(`--remote-allow-origins=${LIVE_VIEW_ORIGIN}`));
}
export function launchArgs(b, { ownClass = false } = {}) {
  const headless = b.headless ?? (process.platform==='linux'&&!process.env.DISPLAY&&!process.env.WAYLAND_DISPLAY);
  return [`--user-data-dir=${b.profileDir}`,
    `--remote-debugging-port=${b.port}`, '--remote-debugging-address=127.0.0.1',
    `--remote-allow-origins=${LIVE_VIEW_ORIGIN}`,
    '--remote-debugging-pipe', '--enable-unsafe-extension-debugging',
    '--no-first-run', '--no-default-browser-check', '--host-resolver-rules=MAP localhost 127.0.0.1',
    '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding',
    ...(ownClass && !headless ? [`--class=${WINDOW_CLASS}`] : []),
    ...(headless ? ['--headless=new', 'about:blank'] : ['--no-startup-window'])];
}
// A browser with no page gets one blank window, opened behind the person's work without focus.
export async function wake(port, cdp = browserCDP) {
  return cdp(port, async send => {
    const { targetInfos } = await send('Target.getTargets');
    if (targetInfos.some(t => t.type === 'page')) return { openedBlankTab: false };
    await send('Target.createTarget', { url: 'about:blank', newWindow: true, background: true });
    return { openedBlankTab: true };
  });
}
// A login's windows stay wherever the person puts them. Showing a session is for when the person must act:
// that session's tab moves to a window of its own and comes forward. Showing the browser restores a minimized window.
// On macOS System Events brings it forward (Chrome ignores a page's request there).
// On KDE Plasma the focus rule stops Chrome bringing its own window forward, so KWin does it for this login's
// browser process (pid). On GNOME the sign-in extension does it when it is loaded; without it Chrome brings
// the page forward itself.
export async function show(port, cdp = browserCDP, { session, extension, pid, desktop = currentDesktop, raise = raiseWindow, present = presentWindow, mac = macRaise } = {}) {
  if (session) {
    const shown = await cdp(port, send => personWindow(send, extension, session));
    if (!shown.found) return shown;
    const where = await desktop(), { title, bounds, ...rest } = shown;
    if (where === 'kde-plasma' && pid) return { ...rest, ...await raise({ pid, title, bounds }) };
    if (where === 'macos' && pid) return { ...rest, ...await mac({ pid, title }) };
    if (where !== 'gnome') return shown;
    const presented = pid ? await present({ pid, title }) : { raised: false };
    if (presented.raised) return { ...rest, ...presented };
    return { ...rest, ...await cdp(port, send => bringToFront(send, shown.windowId, title)) };
  }
  return cdp(port, async send => {
    const { targetInfos } = await send('Target.getTargets');
    const ids = new Set();
    for (const t of targetInfos.filter(t => t.type === 'page')) ids.add((await send('Browser.getWindowForTarget', { targetId: t.targetId })).windowId);
    for (const windowId of ids) await send('Browser.setWindowBounds', { windowId, bounds: { windowState: 'normal' } });
    return { windows: ids.size };
  });
}
// The page in that window, preferring the person's tab by title.
async function bringToFront(send, windowId, title) {
  const { targetInfos } = await send('Target.getTargets');
  let page = null;
  for (const t of targetInfos.filter(t => t.type === 'page')) {
    if ((await send('Browser.getWindowForTarget', { targetId: t.targetId })).windowId !== windowId) continue;
    if (!page || t.title === title) page = t;
  }
  if (!page) return { raised: false, why: 'No page in the sign-in window' };
  const { sessionId } = await send('Target.attachToTarget', { targetId: page.targetId, flatten: true });
  try { await send('Page.bringToFront', {}, sessionId); } finally { await send('Target.detachFromTarget', { sessionId }); }
  return { raised: true, by: 'chrome' };
}
export async function recoverChromeLock(profile, {alive=pid=>{try{process.kill(pid,0);return true;}catch(e){if(e.code==='ESRCH')return false;throw e;}}, hosts=[os.hostname()]}={}) {
  const lock=path.join(profile,'SingletonLock');let stat;
  try{stat=fs.lstatSync(lock);}catch(e){if(e.code==='ENOENT')return false;throw e;}
  insist(stat.isSymbolicLink()&&stat.uid===process.getuid?.(),'PROFILE_LOCKED','Unrecognized Chrome lock; nothing was changed');
  const target=fs.readlinkSync(lock),match=target.match(/^(.*)-(\d+)$/);
  if(process.platform==='darwin')try{hosts.push((await run('scutil',['--get','LocalHostName'])).stdout.trim());}catch{}
  insist(match&&hosts.some(h=>hostKey(h)===hostKey(match[1])),'PROFILE_LOCKED','Chrome lock belongs to another host');
  insist(!alive(Number(match[2])),'PROFILE_LOCKED','Chrome lock owner is still alive');
  insist(fs.readlinkSync(lock)===target,'PROFILE_LOCKED','Chrome lock changed');
  for(const name of ['SingletonLock','SingletonSocket','SingletonCookie']){
    const file=path.join(profile,name);let s;try{s=fs.lstatSync(file);}catch(e){if(e.code==='ENOENT')continue;throw e;}
    insist(s.isSymbolicLink()&&s.uid===process.getuid?.(),'PROFILE_LOCKED','Unexpected Chrome singleton file');fs.unlinkSync(file);
  }
  return true;
}
function layer() {
  return {
    extension: path.join(HOME, 'opencli-extension', pins.extension.version),
    binary: () => binary(),
  };
}
export async function verifyBridge(b, dependencies = {}) {
  const d = { pid: profilePid, execute: run, cdp: browserCDP, layer: layer(), ...dependencies };
  const pid = await d.pid(b.profileDir, d.execute, b.port);
  insist(pid, 'BRIDGE_NOT_RUNNING', 'The configured profile is not running; no browser was opened');
  const extension = fs.realpathSync(d.layer.extension);
  insist(read(path.join(extension, 'manifest.json')).version === pins.extension.version, 'EXTENSION_VERSION', 'The registered extension differs from the pin');
  const contextId = await d.cdp(b.port, send => extensionContext(send, extension));
  insist(contextId, 'BRIDGE_SLEEPING', 'The official extension has no live context; no browser was changed');
  const result = json((await d.execute(opencli(), ['profile', 'list'], { timeout: 10000 })).stdout);
  insist(!result.profiles?.some(p=>p.alias===contextId&&p.contextId!==contextId),'BRIDGE_ALIAS_MISMATCH','A saved alias shadows the exact bridge context');
  const alias = result.profiles?.find(p => p.alias === b.name);
  insist(alias?.contextId === contextId && alias.connected === true && alias.extensionVersion === pins.extension.version, 'BRIDGE_ALIAS_MISMATCH', 'OpenCLI alias is not this configured bridge; no alias was changed');
  return { name: b.name, port: b.port, pid, contextId, verified: true };
}
export async function up(name, b, dependencies = {}) {
  const d = { root: HOME, pid: profilePid, cdp: browserCDP, execute: run, wake, ready: until, portFree, spawn, pipe: devtoolsPipe, layer: layer(), compatible, recover:recoverChromeLock, desktop: currentDesktop,
    ownership:async(profile,pid,port)=>await profilePid(profile,run,port)===pid?processStart(pid):null,
    probe: async port => {
      const r = await fetch(`http://127.0.0.1:${port}/json/version`, { signal: AbortSignal.timeout(5000) });
      return r.ok && (await r.json()).Browser;
    }, ...dependencies };
  let pid = await d.pid(b.profileDir, d.execute, b.port);
  const launched = !pid;
  let pipe = null, exited = false, carried = null, snap = null, logFrom = 0, startedAt = 0;
  await d.compatible({start:true});
  if (launched) {
    const aliases=json((await d.execute(opencli(),['profile','list'])).stdout).profiles||[];
    const reserved=aliases.find(p=>p.alias===name);
    insist(!reserved||(b.contextIds||[]).includes(reserved.contextId),'ALIAS_COLLISION','Alias is already reserved; migrate it before launch');
    await d.portFree(b.port);
    await d.recover(b.profileDir);
    insist(fs.existsSync(path.join(d.layer.extension, 'manifest.json')), 'SETUP_REQUIRED', 'Run sign-in setup on the holding machine');
    const chrome = d.layer.binary();
    // The first time Chrome opens a profile Chrome for Testing made, its sign-in carries over first.
    if (d.carry) carried = await d.carry();
    privateDir(b.profileDir); privateDir(path.join(d.root, 'logs'));
    const logFile = path.join(d.root, 'logs', `${name}.log`);
    logFrom = fs.existsSync(logFile) ? fs.statSync(logFile).size : 0;
    snap = guard.snapshot(b.profileDir);
    const output = fs.openSync(logFile, 'a', 0o600);
    try {
      pipe = d.pipe();
      const child = d.spawn(chrome, launchArgs(b, { ownClass: ['kde-plasma', 'gnome'].includes(await d.desktop()) }), { detached: true, stdio: ['ignore', output, output, ...pipe.stdio] });
      // An executable failure is observed before readiness polling starts.
      await new Promise((resolve, reject) => { child.once('spawn', resolve); child.once('error', reject); });
      child.once('exit', () => { exited = true; });
      child.unref(); pid = child.pid; startedAt = Date.now();
      const start=await d.ownership(b.profileDir,pid,b.port);
      insist(start,'BRIDGE_OWNERSHIP_UNKNOWN','Launched process could not be positively identified; inspect it before retrying');
      privateDir(path.join(d.root,'owned'));atomicJSON(path.join(d.root,'owned',name+'.json'),{pid,start,profile:b.profileDir,port:b.port});
    } catch (e) { pipe?.close(); throw e; } finally { fs.closeSync(output); }
  }
  let browser;
  // A start that lost the saved sign-ins is undone before anything uses that browser.
  const storeCheck = async () => {
    if (!snap) return;
    const logFile = path.join(d.root, 'logs', `${name}.log`);
    let text = '';
    try { const fd = fs.openSync(logFile, 'r'); try { const n = Math.max(0, fs.fstatSync(fd).size - logFrom), buf = Buffer.alloc(Math.min(n, 1 << 20)); fs.readSync(fd, buf, 0, buf.length, logFrom); text = buf.toString('utf8'); } finally { fs.closeSync(fd); } } catch {}
    const why = guard.lost(b.profileDir, snap, text);
    if (!why) { guard.discard(snap); return; }
    try { process.kill(pid, 'SIGTERM'); } catch {}
    for (let i = 0; i < 100 && (() => { try { process.kill(pid, 0); return true; } catch { return false; } })(); i++) await new Promise(r => setTimeout(r, 100));
    try { process.kill(pid, 'SIGKILL'); } catch {}
    guard.restore(b.profileDir, snap);
    fs.rmSync(path.join(d.root, 'owned', name + '.json'), { force: true });
    throw new Refusal('SIGN_INS_PROTECTED', `${why}. ${guard.STORE_LOST_HELP}`);
  };
  try { browser = await d.ready(() => d.probe(b.port)); } catch (e) { pipe?.close(); throw (await (d.keyringPrompt || keyringPrompt)()) ? new Refusal('KEYRING_PROMPT', 'Chrome is waiting for the desktop keyring: a password window for the login keyring is open on the screen. Unlock it there (or cancel it), then try again') : e; }
  // Chrome reads its cookie store within its first seconds; the check waits until then.
  if (snap && !snap.count) guard.discard(snap);
  else if (snap) { await new Promise(r => setTimeout(r, Math.max(0, startedAt + (d.storeSettle ?? 2500) - Date.now()))); await storeCheck(); }
  if (typeof browser !== 'string') browser = undefined;
  const extension = fs.realpathSync(d.layer.extension);
  if (pipe) {
    try { await pipe.send('Extensions.loadUnpacked', { path: extension }, { exited: () => exited }); }
    catch (e) { throw extensionRefusal(browser, e.message); }
    finally { pipe.close(); }
  }
  // A fresh launch has no window to add; an adopted browser left with none gets a background one.
  const woke = launched ? { openedBlankTab: false } : await d.wake(b.port);
  // An adopted browser keeps what it loaded at launch; a missing extension is loaded over the port.
  await d.cdp(b.port, send => ensureExtension(send, extension, browser));
  let contextId;
  try { contextId = await d.ready(() => d.cdp(b.port, send => extensionContext(send, extension))); }
  catch { throw new Refusal('EXTENSION_NOT_RUNNING', `The OpenCLI extension is loaded in ${browser || 'Google Chrome'} but its background worker never started. Chrome updates itself; a newer Chrome may have changed how extensions run. Check for a sign-in update`); }
  const before=json((await d.execute(opencli(),['profile','list'])).stdout).profiles||[];
  const existing=before.find(p=>p.alias===name);
  insist(!existing||existing.contextId===contextId||(b.contextIds||[]).includes(existing.contextId),'ALIAS_COLLISION','Alias belongs to an unrecognized browser; nothing was renamed');
  if(existing?.contextId!==contextId)json((await d.execute(opencli(), ['profile', 'rename', contextId, name], { timeout: 10000 })).stdout);
  const connected = await d.ready(async () => {
    const result = json((await d.execute(opencli(), ['profile', 'list'], { timeout: 10000 })).stdout);
    return result.profiles?.find(p => p.contextId === contextId && p.alias === name && p.connected === true);
  });
  insist(connected, 'BRIDGE_DISCONNECTED', `The OpenCLI extension in ${browser || 'Google Chrome'} did not connect to OpenCLI`);
  return { name, pid, launched, adopted: !launched, contextId, port: b.port, ...(browser ? { chrome: browser } : {}), ...(carried ? { carried } : {}), ...woke };
}
export async function command(accountsFile, cmd, name, {leaseLocked=false,session}={}) {
  const data = load(accountsFile);
  const pairs = Object.entries(data.accounts);
  const entry = pairs.find(([account]) => account === name);
  if(cmd==='bridge-up-all'){const result=[];for(const [key,a]of pairs)if(local(a.machine))result.push(await (await import('../scripts/sign-in.mjs')).main(['--accounts',accountsFile,'bridge',key]));return result;}
  if (cmd === 'list' || cmd === 'state') return Promise.all(pairs.map(async ([account, a]) => ({ account, ...a.bridge, machine: a.machine.id, local: local(a.machine), pid: local(a.machine) ? await profilePid(a.bridge.profileDir) : null,...(local(a.machine)?{work:bridgeWork(a)}:{}) })));
  insist(entry, 'BRIDGE_UNKNOWN', `Unknown bridge: ${name}`);
  const [, a] = entry;
  insist(local(a.machine), 'WRONG_MACHINE', 'Run the launcher on the holding machine');
  if (cmd === 'verify') {await compatible();return verifyBridge(a.bridge);}
  if (cmd === 'bridge-up') {await privateHolder(a.machine);return locked(path.join(HOME, 'locks', a.bridge.name), async()=>{
    const result=await up(a.bridge.name,a.bridge,{carry:async()=>(await import('../lib/carry.mjs')).firstOpen(name,a)});
    // A verified adoption enters this login's managed lifecycle too. Preserve the
    // exact PID/start/profile proof; an arbitrary browser can never be claimed.
    if(result.adopted){const start=processStart(result.pid);insist(start&&await profilePid(a.bridge.profileDir,run,a.bridge.port)===result.pid,'BRIDGE_OWNERSHIP_UNKNOWN','Adopted bridge could not be positively identified');atomicJSON(path.join(HOME,'owned',name+'.json'),{pid:result.pid,start,profile:a.bridge.profileDir,port:a.bridge.port});}
    await recordContext(accountsFile,name,result.contextId);return result;
  });}
  if (cmd === 'show') return show(a.bridge.port, browserCDP, session ? { session, extension: fs.realpathSync(layer().extension), pid: await profilePid(a.bridge.profileDir, run, a.bridge.port) } : {});
  if (cmd === 'wake') return wake(a.bridge.port);
  if(cmd==='bridge-down'){
    const close=async()=>{
    insist(!bridgeWork(a).reasons.length,'BRIDGE_LEASED','Another operation or human handoff holds this bridge');
    const pid=await profilePid(a.bridge.profileDir,run,a.bridge.port);if(!pid)return {name,closed:false,alreadyStopped:true};
    const receipt=path.join(HOME,'owned',name+'.json');insist(fs.existsSync(receipt),'EXTERNAL_BRIDGE','Only a positively registered login browser may stop');
    const owned=read(receipt);
    insist(pid===owned.pid&&owned.start&&processStart(pid)===owned.start&&owned.profile===a.bridge.profileDir&&owned.port===a.bridge.port,'EXTERNAL_BRIDGE','The login process is not positively owned; no browser was stopped');
    // The login's sites keep a sign-in that lives only for the browser session, then Chrome closes properly (writing its cookies).
    let sessionsKept=0;try{const {keepSessions}=await import('../lib/cookies.mjs'),{loginOrigins}=await import('../lib/carry.mjs');sessionsKept=await keepSessions(a.bridge.port,loginOrigins(a),browserCDP);}catch{ /* closing matters more than keeping */ }
    await browserCDP(a.bridge.port,send=>send('Browser.close'));return {name,closed:true,...(sessionsKept?{sessionsKept}:{})};
    };return leaseLocked?close():locked(lifecycleFile(a),close);
  }
  throw new Error('Use bridge-up ACCOUNT, verify ACCOUNT, show ACCOUNT, wake ACCOUNT, list, state or serve');
}
export function control(socket, accountsFile, execute = command) {
    socket.setTimeout(5000, () => socket.destroy());
    let buf = '', used = false;
    socket.on('data', async bytes => {
      if (used) return; buf += bytes;
      if (buf.length > 8192) return socket.destroy();
      if (!buf.includes('\n')) return;
      used = true;
      socket.setTimeout(180000, () => socket.destroy());
      try {
        const req = JSON.parse(buf.split('\n')[0]);
        if (req.cmd === 'list') return socket.end(JSON.stringify({ ok: true, data: Object.keys(load(accountsFile).accounts).flatMap(name => ['up', 'show'].map(action => ({ id: `bridge.${name}.${action}`, type: 'action' }))) }) + '\n');
        const id = req.id?.match(/^bridge\.([a-z][a-z0-9-]*)\.(up|show)$/);
        const data = req.cmd === 'state' ? await execute(accountsFile, 'state')
          : req.cmd === 'invoke' && id ? execute===command
            ? await (await import('../scripts/sign-in.mjs')).main(['--accounts',accountsFile,id[2]==='up'?'bridge':id[2],id[1]])
            : await execute(accountsFile, id[2] === 'up' ? 'bridge-up' : id[2], id[1]) : null;
        insist(data, 'CONTROL_COMMAND', 'Use list, state or invoke bridge.NAME.up|show');
        socket.end(JSON.stringify({ ok: true, data }) + '\n');
      } catch (e) { socket.end(JSON.stringify({ ok: false, code: e.code || 'LAUNCHER_FAILED', error: e.message }) + '\n'); }
    });
    socket.on('error', () => {});
}
export function serve(accountsFile, port = Number(process.env.SIGN_IN_CONTROL_PORT || 47616)) {
  insist(Number.isInteger(port) && port >= 0 && port <= 65535, 'CONTROL_PORT', 'Invalid control port');
  const server = net.createServer(socket => control(socket, accountsFile));
  server.listen(port, '127.0.0.1');
  return server;
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  let file;
  if (args[0] === '--accounts') { args.shift(); file = args.shift(); }
  const at = args.indexOf('--session'), options = at < 0 ? {} : { session: args.splice(at, 2)[1] };
  if (args[0] === 'serve') {
    load(accountsPath(file));
    serve(accountsPath(file)).on('error', e => { console.error(JSON.stringify({ ok: false, error: e.message })); process.exitCode = 1; });
  } else command(accountsPath(file), args[0], args[1], options).then(data => console.log(JSON.stringify({ ok: true, data }))).catch(e => { console.error(JSON.stringify({ ok: false, code: e.code || 'LAUNCHER_FAILED', error: e.message })); process.exitCode = 1; });
}
