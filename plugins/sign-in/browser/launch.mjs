import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import {HOME, machineId, atomicJSON, insist, run, quote, processStart } from '../lib/core.mjs';

export async function requireMacDesktop({ uid = process.getuid?.(), consoleUid = () => fs.statSync('/dev/console').uid, execute = run } = {}) {
  const current = consoleUid();
  insist(current > 0 && current === uid, 'MAC_SIGN_IN_REQUIRED', 'Sign in at the Mac first, using the account that owns this login');
  try { await execute('/bin/launchctl', ['print', `gui/${uid}`]); }
  catch { insist(false, 'MAC_SIGN_IN_REQUIRED', 'Sign in at the Mac first; its desktop session is unavailable'); }
}

// Execute Chrome itself: LaunchServices would make a login the person's normal Chrome.
// SSH cannot adopt the desktop's audit session with unprivileged `launchctl asuser`.
// A one-shot GUI LaunchAgent can, and leaves only its independently running Chrome behind.
export async function launchChrome(binary, args, { pipe, logFile, pid: _findPid, savedSignIns, ...options } = {}, dependencies = {}) {
  const d = { system: process.platform, uid: process.getuid?.(), consoleUid: () => fs.statSync('/dev/console').uid,
    execute: run, spawn, start: processStart, kill: (pid, signal) => process.kill(pid, signal), sleep: ms => new Promise(r => setTimeout(r, ms)), ...dependencies };
  const profile=args.find(a=>a.startsWith('--user-data-dir='))?.slice('--user-data-dir='.length);
  const disposable=args.includes('--use-mock-keychain');
  let display={mode:disposable&&args.some(a=>a.startsWith('--headless'))?'headless-fallback':'real-display'},virtual;
  if(!disposable){
    args=args.filter(a=>!a.startsWith('--headless'));
    args=[...new Set([...args,'--disable-backgrounding-occluded-windows','--disable-renderer-backgrounding','--disable-background-timer-throttling','--disable-features=CalculateNativeWinOcclusion'])];
  }
  if(d.system==='linux'&&!disposable){
    const {protection,checkProtection,markProtection}=await import('./protection.mjs');
    const session=await import('./linux-session.mjs');
    const policy=(d.protection||protection)(d.root||HOME),store=savedSignIns?.store||policy.store;
    insist(profile,'CHROME_PROFILE_REQUIRED','Chrome needs its own login profile');
    if(!savedSignIns?.source)(d.checkProtection||checkProtection)(profile,store);
    // Alternate stores are used only by carry on private source copies; the receiving profile uses the machine choice.
    let env={...(options.env||process.env)};
    if(store!=='basic'){
      env=await (d.desktopSession||session.desktopSession)({env});
      await (d.keyringReady||session.keyringReady)(env,{store});
    }else{
      try{env=await (d.desktopSession||session.desktopSession)({env});}
      catch(e){if(e.code!=='LINUX_SIGN_IN_REQUIRED')throw e;for(const k of ['DISPLAY','WAYLAND_DISPLAY','XAUTHORITY'])delete env[k];}
    }
    if(!await (d.realDisplay||session.realDisplay)(env)){
      try{virtual=await (d.virtualDisplay||session.virtualDisplay)({root:d.root||HOME,env});}
      catch(e){if(e.code==='CHROME_NO_DISPLAY')e.detail={display:{mode:'no-display',code:e.code}};throw e;}
      env=virtual.env;
      display={mode:'owned-virtual-display',display:env.DISPLAY,server:virtual.receipt};
    }else display={mode:'real-display',display:env.DISPLAY||env.WAYLAND_DISPLAY};
    options.env=env;
    if(!savedSignIns?.source)(d.markProtection||markProtection)(profile,store);
    if(env.WAYLAND_DISPLAY&&!env.DISPLAY)args.push('--ozone-platform=wayland');
    args=args.filter(a=>!a.startsWith('--password-store='));args.push(`--password-store=${store}`);
  }
  const record=async result=>{
    if(virtual)await (d.displayClient||(await import('./linux-session.mjs')).displayClient)(virtual.receipt,result.pid);
    if(profile&&fs.existsSync(profile))atomicJSON(path.join(profile,'sign-in-display.json'),{...display,pid:result.pid,start:d.start(result.pid),machine:machineId(),...(d.system==='linux'?{env:Object.fromEntries(['DISPLAY','WAYLAND_DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR'].filter(k=>options.env?.[k]).map(k=>[k,options.env[k]]))}:{})});
    return {...result,display};
  };
  if (d.system === 'darwin') await requireMacDesktop(d);
  if (d.system !== 'darwin' || (await d.execute('/bin/launchctl', ['managername'])).stdout.trim() === 'Aqua') {
    const child = d.spawn(binary, args, { detached: true, stdio: 'ignore', ...options });
    await new Promise((resolve, reject) => { child.once('spawn', resolve); child.once('error', reject); });
    child.unref();
    try{return await record({ pid: child.pid, child });}catch(e){if(d.start(child.pid))try{child.kill('SIGTERM');}catch{}throw e;}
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
          const result=await record({pid});started = true; return result;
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
