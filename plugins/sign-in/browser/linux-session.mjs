import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {spawn} from 'node:child_process';
import crypto from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {HOME, insist, Refusal, run, privateDir, processStart, read, atomicJSON, stateLocked} from '../lib/core.mjs';
const LOGIN_HELP = "To use these saved sign-ins, log in on this computer's own login screen and unlock its desktop key store. Connecting over ssh doesn't count; sign-in will never switch keys.";
const fields = text => Object.fromEntries(text.trim().split('\n').map(s=>s.split(/=(.*)/s).slice(0,2)));
const allowed = new Set(['DISPLAY','WAYLAND_DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS','XDG_CURRENT_DESKTOP']);
export async function desktopSession({execute=run,uid=process.getuid(),env=process.env,readText=f=>fs.readFileSync(f,'utf8')}={}) {
  let sessions;
  try { sessions=(await execute('loginctl',['list-sessions','--no-legend','--no-pager'])).stdout.trim().split('\n').map(s=>s.trim().split(/\s+/)[0]).filter(Boolean); }
  catch { throw new Refusal('LINUX_SIGN_IN_REQUIRED',LOGIN_HELP); }
  for(const session of sessions) {
    const p=fields((await execute('loginctl',['show-session',session,'-p','User','-p','Remote','-p','Type','-p','Class','-p','State','-p','Leader','-p','Display'])).stdout);
    if(p.User!==String(uid)||p.Remote!=='no'||!['x11','wayland'].includes(p.Type)||p.Class!=='user'||!['active','online'].includes(p.State))continue;
    // Read environment only; never process arguments or a browser's state. Only display/session fields are retained.
    const desktop={...env};for(const k of allowed)delete desktop[k];
    try { for(const entry of readText(`/proc/${p.Leader}/environ`).split('\0')) {const at=entry.indexOf('=');if(allowed.has(entry.slice(0,at)))desktop[entry.slice(0,at)]=entry.slice(at+1);} } catch {}
    try { for(const [k,v]of Object.entries(fields((await execute('systemctl',['--user','show-environment'])).stdout)))if(allowed.has(k))desktop[k]=v; } catch {}
    desktop.XDG_RUNTIME_DIR=`/run/user/${uid}`;
    // The per-user bus is the desktop's bus, never an ssh-forwarded or agent-created bus.
    desktop.DBUS_SESSION_BUS_ADDRESS=`unix:path=/run/user/${uid}/bus`;
    if(!desktop.DISPLAY&&p.Display)desktop.DISPLAY=p.Display;
    return desktop;
  }
  throw new Refusal('LINUX_SIGN_IN_REQUIRED',LOGIN_HELP);
}
export async function keyringReady(env,{execute=run,store}={}) {
  const bus=async args=>(await execute('busctl',['--user',...args],{env,timeout:5000})).stdout.trim();
  let names='';try{names=await bus(['--acquired','--list','--no-pager']);}catch{}
  const candidates=store?[store]:[/KDE/i.test(env.XDG_CURRENT_DESKTOP||'')&&'kwallet6',/KDE/i.test(env.XDG_CURRENT_DESKTOP||'')&&'kwallet5','gnome-libsecret'].filter(Boolean);
  for(const candidate of candidates)try{
    if(candidate==='gnome-libsecret'){
      if(!/org\.freedesktop\.secrets\s/.test(names))continue;
      const alias=await bus(['call','org.freedesktop.secrets','/org/freedesktop/secrets','org.freedesktop.Secret.Service','ReadAlias','s','default']);
      const collection=alias.match(/^o "(\/org\/freedesktop\/secrets\/collection\/[^"\s]+)"$/)?.[1];
      if(collection&&(await bus(['get-property','org.freedesktop.secrets',collection,'org.freedesktop.Secret.Collection','Locked']))==='b false')return candidate;
    }else{
      const v=candidate.slice(-1),service=`org.kde.kwalletd${v}`,object=`/modules/kwalletd${v}`;
      if(!names.split('\n').some(s=>s.startsWith(service+' ')))continue;
      const wallet=(await bus(['call',service,object,'org.kde.KWallet','networkWallet'])).match(/^s "([^"\n]+)"$/)?.[1];
      if(wallet&&(await bus(['call',service,object,'org.kde.KWallet','isOpen','s',wallet]))==='b true')return candidate;
    }
  }catch{}
  throw new Refusal('LINUX_KEYRING_LOCKED',LOGIN_HELP);
}
export async function realDisplay(env,{execute=run}={}) {
  if(env.DISPLAY)try{await execute('xdpyinfo',[],{env,timeout:3000,maxBuffer:1024*1024});return true;}catch{}
  if(env.WAYLAND_DISPLAY&&env.XDG_RUNTIME_DIR)try{
    const name=path.isAbsolute(env.WAYLAND_DISPLAY)?env.WAYLAND_DISPLAY:path.join(env.XDG_RUNTIME_DIR,env.WAYLAND_DISPLAY);
    if(fs.statSync(name).isSocket()&&fs.statSync(name).uid===process.getuid())return await new Promise(resolve=>{const socket=net.createConnection(name);const done=ok=>{socket.destroy();resolve(ok);};socket.once('connect',()=>done(true));socket.once('error',()=>done(false));socket.setTimeout(2000,()=>done(false));});
  }catch{}
  return false;
}
// One private X server per sign-in installation. An owned supervisor reaps it after its last Chrome exits.
export async function virtualDisplay({root=HOME,env=process.env,execute=run,spawnProcess=spawn,start=processStart,sleep=ms=>new Promise(r=>setTimeout(r,ms)),timeout=10000}={}) {
  const dir=path.join(root,'display');privateDir(dir);
  return stateLocked(path.join(dir,'owner'),async()=>{
    const receipt=path.join(dir,'server.json');
    try{
      const old=read(receipt),candidate={...env,DISPLAY:old.display,XAUTHORITY:path.join(dir,'Xauthority')};delete candidate.WAYLAND_DISPLAY;
      if(old.start&&start(old.pid)===old.start){insist(await realDisplay(candidate,{execute}),'CHROME_NO_DISPLAY','The owned display is running but unreachable; no login was opened');old.created=Date.now();atomicJSON(receipt,old);return {env:candidate,receipt};}
    }catch(e){if(e.code!=='ENOENT'&&e.code!=='INVALID_JSON')throw e;}
    const auth=path.join(dir,'Xauthority'),cookie=crypto.randomBytes(16);
    const writeAuth=number=>{
      const field=value=>{const b=Buffer.from(value),n=Buffer.alloc(2);n.writeUInt16BE(b.length);return Buffer.concat([n,b]);};
      // FamilyWild; X clients still match the display number. The server reads the same cookie before choosing its display.
      fs.writeFileSync(auth,Buffer.concat([Buffer.from([255,255]),field(''),field(String(number)),field('MIT-MAGIC-COOKIE-1'),field(cookie)]),{mode:0o600});
    };
    writeAuth(0);
    // -displayfd lets Xvfb choose a free display atomically; -nolisten tcp prevents network access.
    let child;
    try{child=spawnProcess('Xvfb',['-displayfd','3','-screen','0','1440x1000x24','-nolisten','tcp','-auth',path.join(dir,'Xauthority')],{env,detached:true,stdio:['ignore','ignore','ignore','pipe']});}
    catch{throw new Refusal('CHROME_NO_DISPLAY','Chrome has no display. Install Xvfb (or log in at this computer’s screen) and retry; no login was opened');}
    let failure;child.on('error',e=>{failure=e;});
    let number='';child.stdio[3].on('data',b=>{number+=b.toString();});
    const end=Date.now()+timeout;
    while(Date.now()<end&&!failure&&child.exitCode===null&&!/^\d+\n/.test(number))await sleep(25);
    if(failure||!/^\d+\n$/.test(number)){
      if(child.pid)try{child.kill('SIGTERM');}catch{}
      throw new Refusal('CHROME_NO_DISPLAY','Chrome has no display. Install Xvfb, or log in at this computer’s screen, then retry; no login was opened');
    }
    const display=':'+Number(number.trim()),candidate={...env,DISPLAY:display,XAUTHORITY:path.join(dir,'Xauthority')};delete candidate.WAYLAND_DISPLAY;
    writeAuth(Number(number.trim()));
    if(!await realDisplay(candidate,{execute})){child.kill('SIGTERM');throw new Refusal('CHROME_NO_DISPLAY','The owned virtual display did not become usable; no login was opened');}
    const birth=start(child.pid);insist(birth,'CHROME_NO_DISPLAY','Virtual display ownership could not be confirmed');
    atomicJSON(receipt,{pid:child.pid,start:birth,display,clients:[],created:Date.now()});child.stdio[3].destroy();child.unref();
    const keeper=spawnProcess(process.execPath,[fileURLToPath(new URL('../scripts/display-keeper.mjs',import.meta.url)),receipt],{env,detached:true,stdio:'ignore'});
    await new Promise((resolve,reject)=>{keeper.once('spawn',resolve);keeper.once('error',reject);});keeper.unref();
    return {env:candidate,receipt};
  });
}

export async function displayClient(receipt,pid) {
  await stateLocked(path.join(path.dirname(receipt),'owner'),()=>{const value=read(receipt);insist(value.start&&processStart(value.pid)===value.start,'CHROME_NO_DISPLAY','The owned display stopped before Chrome opened');value.clients.push({pid,start:processStart(pid)});atomicJSON(receipt,value);});
}
