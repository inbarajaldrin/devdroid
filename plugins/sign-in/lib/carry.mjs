// Carrying a login's signed-in state into another browser profile: from a profile Chrome for Testing made
// into Google Chrome on the same machine, once, and from one of the owner's machines to another on request.
// Each browser encrypts its saved cookies with its own key (Chromium's keychain entry for Chrome for Testing,
// Chrome's for Google Chrome, a different one on every machine), so state moves through the browsers
// themselves: the browser that can read it reads cookies over DevTools and the receiving Chrome writes them.
// Page storage (localStorage and IndexedDB) is read and written in a page of each of the login's own origins,
// served by the browser itself, so no site is contacted. The state is a credential: it lives only in memory
// and in the login's own private folders, travels only over ssh, and no report carries a cookie or a value.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { launchChrome } from '../browser/launch.mjs';
import { HOME, insist, Refusal, privateDir, atomicJSON, read, local, machineId, quote, slug, locked, safeMessage, json } from './core.mjs';
import { load, validate, accountAt } from './accounts.mjs';
import { browserCDP,devtoolsPipe } from '../browser/opencli-bridge.mjs';
import {startCDP} from '../browser/private-cdp.mjs';
import { binary, platform } from '../browser/settings.mjs';

export const MARKER = 'sign-in-browser.json';
// The Chrome for Testing release every earlier install downloaded, in case its install record was already set aside.
const EARLIER_RELEASES = ['149.0.7827.22'];
const REMOTE_CLI = '.devdroid/browser/runtime/scripts/sign-in.mjs';
const MAX_PAYLOAD = 256 * 1024 * 1024;

export function loginOrigins(a) {
  const origins = new Set();
  for (const s of Object.values(a.sites)) for (const url of [s.signInUrl, s.identity?.url]) if (url) origins.add(new URL(url).origin);
  return [...origins];
}
export function readMarker(profileDir) { try { return read(path.join(profileDir, MARKER)); } catch { return null; } }
export function mark(profileDir, value) { privateDir(profileDir); atomicJSON(path.join(profileDir, MARKER), { browser: 'google-chrome', at: new Date().toISOString(), ...value }); }
const lastVersion = profileDir => { try { return fs.readFileSync(path.join(profileDir, 'Last Version'), 'utf8').trim(); } catch { return null; } };
const executable = file => { try { fs.accessSync(file, fs.constants.X_OK); return fs.statSync(file).isFile(); } catch { return false; } };
export function cftBinary(root, version, target) {
  return path.join(root, 'chrome', version, `chrome-${target}`, target.startsWith('mac-') ? 'Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing' : 'chrome');
}
// Chrome for Testing stays where setup installed it: its release is in the old install record, the folder name
// or, once that record was set aside, the one release earlier installs used.
export function legacyBrowsers(root = HOME, target = (() => { try { return platform(); } catch { return null; } })()) {
  const versions = new Set(EARLIER_RELEASES);
  try { const v = read(path.join(root, 'install.json'))?.pins?.chrome?.version; if (typeof v === 'string') versions.add(v); } catch { /* no install record */ }
  try { for (const v of fs.readdirSync(path.join(root, 'chrome'))) if (/^\d+(\.\d+){3}$/.test(v)) versions.add(v); } catch { /* no folder */ }
  return [...versions].map(version => ({ version, binary: target ? cftBinary(root, version, target) : null }));
}
const pendingDir = (profileDir) => path.join(path.dirname(profileDir), `.carry-${path.basename(profileDir)}`);
const STATE_PATHS = ['Local State', 'Default/Cookies', 'Default/Cookies-journal', 'Default/Network/Cookies', 'Default/Network/Cookies-journal', 'Default/Local Storage', 'Default/IndexedDB', 'Default/WebStorage'];

// What happens the first time Google Chrome opens a login's profile. A profile Chrome for Testing last
// opened carries over when that browser is still installed; otherwise the person signs in again once.
export function firstOpenDecision(profileDir, { legacy = legacyBrowsers(), canRun = executable } = {}) {
  const marker = readMarker(profileDir);
  if (marker) return { action: 'none', marker };
  if (!fs.existsSync(path.join(profileDir, 'Default'))) return { action: 'mark', reason: 'new-profile' };
  const version = lastVersion(profileDir), old = legacy.find(l => l.version === version);
  if (!old) return { action: 'mark', reason: 'chrome-profile' };
  return old.binary && canRun(old.binary) ? { action: 'carry', version, binary: old.binary } : { action: 'sign-in-again', version };
}
export const SIGN_IN_AGAIN = 'This login was made in Chrome for Testing, whose saved sign-in Google Chrome cannot read here; sign in again once';

// ---- Browsers -------------------------------------------------------------------------------------------
// Short-lived carry browsers resolve no hosts. The common launcher gives persistent profiles a window.
export function carryArgs(profileDir) {
  return [`--user-data-dir=${profileDir}`, '--remote-debugging-pipe', '--headless=new',
    '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-background-networking', '--disable-component-update',
    '--disable-extensions', '--host-resolver-rules=MAP * ~NOTFOUND', 'about:blank'];
}
export async function withBrowser(bin, profileDir, work, { launch = launchChrome, cdp = browserCDP, store, source = false } = {}) {
  privateDir(profileDir);
  const pipe=devtoolsPipe();let port,pid;
  const exited = () => { if(!pid)return true;try { process.kill(pid, 0); return false; } catch { return true; } };
  try {
    try {
      ({pid}=await launch(bin,carryArgs(profileDir),{pipe,...(store?{savedSignIns:{store,source}}:{}),stdio:['ignore','ignore','ignore',...pipe.stdio],pid:async()=>(await import('../browser/ext-bridge.mjs')).profilePid(profileDir)}));
      port=await startCDP('carry-'+pid,pipe,pid);
    } finally {pipe.close();}
    const end = Date.now() + 30000;
    while (true) {
      insist(!exited(), 'CARRY_BROWSER', `${path.basename(bin)} exited before it was ready`);
      try { await cdp(port,send=>send('Browser.getVersion'));break; } catch { /* not yet */ }
      insist(Date.now() < end, 'CARRY_BROWSER', `${path.basename(bin)} did not become ready`);
      await new Promise(r => setTimeout(r, 200));
    }
    return await work(port);
  } finally {
    // A clean close writes cookies and page storage to disk before the process ends.
    if (!exited()) { try { if(port)await cdp(port, send => send('Browser.close'));else process.kill(pid,'SIGTERM'); } catch { /* already closing */ } }
    for (const end = Date.now() + 20000; !exited() && Date.now() < end;) await new Promise(r => setTimeout(r, 100));
    if (!exited()) process.kill(pid, 'SIGKILL');
    for (const end = Date.now() + 5000; !exited() && Date.now() < end;) await new Promise(r => setTimeout(r, 100));
    insist(exited(), 'CARRY_BROWSER_RUNNING', 'The carry browser has not stopped; its profile was preserved');
  }
}

// ---- Reading and writing state through a browser -----------------------------------------------------------
const COOKIE_FIELDS = ['name', 'value', 'domain', 'path', 'secure', 'httpOnly', 'sameSite', 'priority', 'sourceScheme', 'sourcePort', 'partitionKey'];
// A cookie as DevTools reports it, turned into what Storage.setCookies takes. A domain without a leading dot
// stays host-only; session cookies stay session cookies.
export function cookieParam(c) {
  const p = {};
  for (const k of COOKIE_FIELDS) if (c[k] !== undefined && c[k] !== null) p[k] = c[k];
  if (!c.session && typeof c.expires === 'number' && c.expires > 0) p.expires = c.expires;
  return p;
}
const cookieKey = c => JSON.stringify([c.name, c.domain, c.path, c.partitionKey ?? null]);
// Page values cross DevTools as JSON; everything IndexedDB stores that JSON cannot hold is tagged.
export const CODEC = `
const b64=u=>{let s='';for(let i=0;i<u.length;i+=0x8000)s+=String.fromCharCode.apply(null,u.subarray(i,i+0x8000));return btoa(s);};
const unb64=s=>{const t=atob(s),u=new Uint8Array(t.length);for(let i=0;i<t.length;i++)u[i]=t.charCodeAt(i);return u;};
const VIEWS={Int8Array,Uint8Array,Uint8ClampedArray,Int16Array,Uint16Array,Int32Array,Uint32Array,Float32Array,Float64Array,BigInt64Array,BigUint64Array,DataView};
const enc=async v=>{
  if(v===null||typeof v==='boolean'||typeof v==='string')return v;
  if(v===undefined)return {$:'u'};
  if(typeof v==='number')return Number.isFinite(v)&&!Object.is(v,-0)?v:{$:'n',v:Object.is(v,-0)?'-0':String(v)};
  if(typeof v==='bigint')return {$:'bi',v:String(v)};
  if(typeof v!=='object')throw new Error('unsupported '+typeof v);
  if(Array.isArray(v)){const a=[];for(const x of v)a.push(await enc(x));return {$:'a',v:a};}
  if(v instanceof Date)return {$:'d',v:v.getTime()};
  if(v instanceof RegExp)return {$:'re',s:v.source,f:v.flags};
  if(v instanceof ArrayBuffer)return {$:'ab',v:b64(new Uint8Array(v))};
  if(ArrayBuffer.isView(v)&&VIEWS[v.constructor.name])return {$:'av',t:v.constructor.name,v:b64(new Uint8Array(v.buffer,v.byteOffset,v.byteLength))};
  if(typeof File!=='undefined'&&v instanceof File)return {$:'file',n:v.name,t:v.type,m:v.lastModified,v:b64(new Uint8Array(await v.arrayBuffer()))};
  if(v instanceof Blob)return {$:'blob',t:v.type,v:b64(new Uint8Array(await v.arrayBuffer()))};
  if(v instanceof Map){const a=[];for(const [k,x] of v)a.push([await enc(k),await enc(x)]);return {$:'map',v:a};}
  if(v instanceof Set){const a=[];for(const x of v)a.push(await enc(x));return {$:'set',v:a};}
  const p=Object.getPrototypeOf(v);
  if(p===Object.prototype||p===null){const o={};for(const k of Object.keys(v))o[k]=await enc(v[k]);return {$:'o',v:o};}
  throw new Error('unsupported '+((v.constructor&&v.constructor.name)||'object'));
};
const dec=v=>{
  if(v===null||typeof v!=='object')return v;
  switch(v.$){
    case 'u':return undefined;case 'n':return Number(v.v);case 'bi':return BigInt(v.v);case 'a':return v.v.map(dec);
    case 'd':return new Date(v.v);case 're':return new RegExp(v.s,v.f);case 'ab':return unb64(v.v).buffer;
    case 'av':{const u=unb64(v.v),C=VIEWS[v.t];if(!C)throw new Error('unsupported view');return C===DataView?new DataView(u.buffer):new C(u.buffer,0,u.byteLength/C.BYTES_PER_ELEMENT);}
    case 'file':return new File([unb64(v.v)],v.n,{type:v.t,lastModified:v.m});case 'blob':return new Blob([unb64(v.v)],{type:v.t});
    case 'map':return new Map(v.v.map(([k,x])=>[dec(k),dec(x)]));case 'set':return new Set(v.v.map(dec));
    case 'o':{const o={};for(const k of Object.keys(v.v))o[k]=dec(v.v[k]);return o;}
  }
  throw new Error('unknown encoding');
};
const why=e=>String((e&&e.message)||'unreadable').replace(/[^\\w .:-]/g,'').slice(0,80);
`;
const READ_PAGE = `(async()=>{${CODEC}
  const local={};for(let i=0;i<localStorage.length;i++){const k=localStorage.key(i);local[k]=localStorage.getItem(k);}
  const databases=[],skipped=[];let list=[];try{list=await indexedDB.databases();}catch{}
  for(const {name} of list){try{
    const db=await new Promise((res,rej)=>{const r=indexedDB.open(name);r.onsuccess=()=>res(r.result);r.onerror=()=>rej(r.error);r.onupgradeneeded=()=>{r.transaction.abort();rej(new Error('database vanished'));};});
    try{
      const names=[...db.objectStoreNames];
      const raw=names.length?await new Promise((res,rej)=>{const tx=db.transaction(names,'readonly'),out=[];
        for(const n of names){const s=tx.objectStore(n),e={name:n,keyPath:s.keyPath,autoIncrement:s.autoIncrement,indexes:[...s.indexNames].map(i=>{const x=s.index(i);return {name:x.name,keyPath:x.keyPath,unique:x.unique,multiEntry:x.multiEntry};})};out.push(e);
          s.getAllKeys().onsuccess=ev=>{e.keys=ev.target.result;};s.getAll().onsuccess=ev=>{e.values=ev.target.result;};}
        tx.oncomplete=()=>res(out);tx.onerror=()=>rej(tx.error);tx.onabort=()=>rej(tx.error||new Error('aborted'));}):[];
      const stores=[];
      for(const e of raw){const records=[];for(let i=0;i<e.values.length;i++)records.push([await enc(e.keys[i]),await enc(e.values[i])]);stores.push({name:e.name,keyPath:e.keyPath,autoIncrement:e.autoIncrement,indexes:e.indexes,records});}
      databases.push({name,version:db.version,stores});
    }finally{db.close();}
  }catch(e){skipped.push(why(e));}}
  return {localStorage:local,indexedDB:databases,skipped};
})()`;
const WRITE_PAGE = (data,expression=false) => `(async data=>{${CODEC}
  const local=data.localStorage||{};for(const [k,v] of Object.entries(local))localStorage.setItem(k,v);
  const kept=Object.entries(local).filter(([k,v])=>localStorage.getItem(k)===v).length;
  const done=[],skipped=[];
  for(const d of data.indexedDB||[]){try{
    await new Promise((res,rej)=>{const r=indexedDB.deleteDatabase(d.name);r.onsuccess=res;r.onerror=()=>rej(r.error);});
    const db=await new Promise((res,rej)=>{const r=indexedDB.open(d.name,d.version);
      r.onupgradeneeded=()=>{for(const s of d.stores){const o=r.result.createObjectStore(s.name,{keyPath:s.keyPath,autoIncrement:s.autoIncrement});for(const i of s.indexes)o.createIndex(i.name,i.keyPath,{unique:i.unique,multiEntry:i.multiEntry});}};
      r.onsuccess=()=>res(r.result);r.onerror=()=>rej(r.error);r.onblocked=()=>rej(new Error('blocked'));});
    try{if(d.stores.length)await new Promise((res,rej)=>{const tx=db.transaction(d.stores.map(s=>s.name),'readwrite');
      for(const s of d.stores){const o=tx.objectStore(s.name);for(const [k,v] of s.records){if(s.keyPath===null)o.put(dec(v),dec(k));else o.put(dec(v));}}
      tx.oncomplete=res;tx.onerror=()=>rej(tx.error);tx.onabort=()=>rej(tx.error||new Error('aborted'));});}finally{db.close();}
    done.push(d.name);
  }catch(e){skipped.push(why(e));}}
  return {localStorage:{carried:kept,of:Object.keys(local).length},indexedDB:{carried:done.length,of:(data.indexedDB||[]).length,skipped}};
})(${expression?data:JSON.stringify(data)})`;
const BLANK = Buffer.from('<!doctype html><title></title>').toString('base64');

// Runs one expression in a page of the origin. The browser answers the page's request itself: the site is
// never contacted, its service worker is bypassed and every other request is refused.
export async function inOrigin(send, on, origin, expression) {
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
  try {
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
    on('Fetch.requestPaused', (p, sid) => {
      if (sid !== sessionId) return;
      let ok = false; try { ok = p.resourceType === 'Document' && new URL(p.request.url).origin === origin; } catch { /* refused */ }
      (ok ? send('Fetch.fulfillRequest', { requestId: p.requestId, responseCode: 200, responseHeaders: [{ name: 'Content-Type', value: 'text/html' }], body: BLANK }, sid)
        : send('Fetch.failRequest', { requestId: p.requestId, errorReason: 'BlockedByClient' }, sid)).catch(() => {});
    });
    await send('Network.enable', {}, sessionId);
    await send('Network.setBypassServiceWorker', { bypass: true }, sessionId);
    await send('Fetch.enable', { patterns: [{ urlPattern: '*' }] }, sessionId);
    await send('Page.navigate', { url: origin + '/' }, sessionId);
    const end = Date.now() + 15000;
    while (true) {
      const { result } = await send('Runtime.evaluate', { expression: `location.origin===${JSON.stringify(origin)}&&document.readyState==='complete'`, returnByValue: true }, sessionId);
      if (result?.value === true) break;
      insist(Date.now() < end, 'CARRY_PAGE', `A page of ${origin} did not open in the browser`);
      await new Promise(r => setTimeout(r, 100));
    }
    const evaluate=async expression=>{
      const {result,exceptionDetails}=await send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true},sessionId);
      insist(!exceptionDetails,'CARRY_PAGE',`Page storage of ${origin} could not be reached`);return result.value;
    };
    return typeof expression==='function'?await expression(evaluate):await evaluate(expression);
  } finally { await send('Target.closeTarget', { targetId }).catch(() => {}); }
}
// Everything a login keeps: every cookie of its profile, and page storage of its own origins.
export async function readState(port, origins, { cdp = browserCDP } = {}) {
  return cdp(port, async (send, on) => {
    const { cookies } = await send('Storage.getCookies');
    const storage = [];
    for (const origin of origins) storage.push({ origin, ...await inOrigin(send, on, origin, READ_PAGE) });
    return { cookies: cookies.map(cookieParam), storage };
  }, { timeout: 120000 });
}
export async function writeState(port, snapshot, origins, { cdp = browserCDP } = {}) {
  return cdp(port, async (send, on) => {
    const cookies = snapshot.cookies || [];
    if (cookies.length) {
      // One malformed cookie refuses the whole batch; then each is set on its own.
      try { await send('Storage.setCookies', { cookies }); }
      catch { for (const cookie of cookies) await send('Storage.setCookies', { cookies: [cookie] }).catch(() => {}); }
    }
    const pages = [];
    for (const s of snapshot.storage || []) {
      if (!origins.includes(s.origin)) continue;
      const data={localStorage:s.localStorage,indexedDB:s.indexedDB},serialized=JSON.stringify(data);
      insist(Buffer.byteLength(serialized)<=MAX_PAYLOAD,'CARRY_INPUT','The carried origin exceeds the supported 256 MiB size');
      const restore=serialized.length<=256*1024?WRITE_PAGE(data):async evaluate=>{
        await evaluate('globalThis.__signInCarryChunks=[];true');
        try {
          for(let at=0;at<serialized.length;at+=256*1024)await evaluate(`globalThis.__signInCarryChunks.push(${JSON.stringify(serialized.slice(at,at+256*1024))});true`);
          return await evaluate(WRITE_PAGE('JSON.parse(globalThis.__signInCarryChunks.join(""))',true));
        }finally{await evaluate('delete globalThis.__signInCarryChunks').catch(()=>{});}
      };
      const result = await inOrigin(send, on, s.origin, restore);
      pages.push({ origin: s.origin, ...result, indexedDB: { ...result.indexedDB, skipped: [...(s.skipped || []).map(r => 'unreadable at the source: ' + r), ...result.indexedDB.skipped] } });
    }
    const have = new Set((await send('Storage.getCookies')).cookies.map(cookieKey));
    const missing = cookies.filter(c => !have.has(cookieKey(c))).length;
    return { cookies: { carried: cookies.length - missing, of: cookies.length }, origins: pages };
  }, { timeout: 120000 });
}

function copyClosedProfile(original,dest) {
  fs.cpSync(original,dest,{recursive:true,filter:file=>{
    if(path.dirname(file)===original&&['SingletonLock','SingletonSocket','SingletonCookie','RunningChromeVersion','DevToolsActivePort','sign-in-display.json'].includes(path.basename(file)))return false;
    insist(!fs.lstatSync(file).isSymbolicLink(),'PROFILE_SYMLINK','Unexpected symbolic link in the login profile; the original is unchanged');
    return true;
  }});
}
function completePages(written,origins,message='Some page storage did not carry; the private source copy was preserved') {
  insist(origins.every(origin=>written.origins?.some(row=>row.origin===origin&&Number.isSafeInteger(row.localStorage?.of)&&Number.isSafeInteger(row.indexedDB?.of)&&
    row.localStorage.carried===row.localStorage.of&&row.indexedDB.carried===row.indexedDB.of&&!row.indexedDB.skipped?.length)),
    'CARRY_INCOMPLETE',message);
}
async function carryTestingProtection(name,a,decision,d) {
  const {protection,cookieProtection,markProtection}=await import('../browser/protection.mjs');
  const {desktopSession,keyringReady}=await import('../browser/linux-session.mjs');
  const policy=protection(),original=a.bridge.profileDir,origins=loginOrigins(a),sourceOriginal=fs.existsSync(pendingDir(original))?pendingDir(original):original,counts=cookieProtection(sourceOriginal);
  insist(!counts.unknown,'SIGN_INS_PROTECTED','Unknown saved sign-in protection; keep the original and unlock its previous browser at this computer’s screen');
  const store=counts.keyring?await keyringReady(await desktopSession()):'basic';
  const stage=fs.mkdtempSync(path.join(path.dirname(original),'.testing-carry-')),source=path.join(stage,'source'),target=path.join(stage,'target'),backup=path.join(stage,'original');
  fs.chmodSync(stage,0o700);let moved=false,published=false;
  try{
    copyClosedProfile(sourceOriginal,source);
    const snapshot=await d.launch(decision.binary,source,port=>d.read(port,origins),{store,source:true});
    insist(snapshot.cookies.length===counts.total,'SIGN_INS_PROTECTED','Chrome for Testing could not read every saved sign-in; the original is unchanged');
    copyClosedProfile(original,target);
    for(const rel of STATE_PATHS.filter(p=>p!=='Local State'))fs.rmSync(path.join(target,rel),{recursive:true,force:true});
    fs.rmSync(path.join(target,'sign-in-protection.json'),{force:true});
    const written=await d.launch(d.chrome(),target,port=>d.write(port,snapshot,origins),{store:policy.store});
    insist(written.cookies.carried===counts.total,'CARRY_INCOMPLETE','Some saved sign-ins did not carry; the original is unchanged');completePages(written,origins);
    const checked=await d.launch(d.chrome(),target,port=>d.read(port,origins),{store:policy.store});
    insist(checked.cookies.length===counts.total,'CARRY_INCOMPLETE','Chrome could not reopen every saved sign-in; the original is unchanged');
    markProtection(target,policy.store);mark(target,{carried:{from:'chrome-for-testing',version:decision.version,cookies:counts.total}});
    const {profilePid}=await import('../browser/ext-bridge.mjs');insist(!await profilePid(original),'BRIDGE_RUNNING','Close the original Chrome before publishing its carry');
    fs.renameSync(original,backup);moved=true;
    try{fs.renameSync(target,original);published=true;}catch(e){fs.renameSync(backup,original);moved=false;throw e;}
    return {status:'carried',from:'chrome-for-testing',version:decision.version,...written,sourceBackup:backup};
  }finally{if(!moved&&!published)fs.rmSync(stage,{recursive:true,force:true});}
}

// Convert protection without opening the original. Preserve the entire source, including unregistered page storage.
export async function carryProtection(name,a,{chrome=()=>binary(),launch=withBrowser,readState:readCookies=readState,writeState:writeCookies=writeState,root=HOME,...options}={}) {
  const {protection,cookieProtection,profileProtection,markProtection}=await import('../browser/protection.mjs');
  const {desktopSession,keyringReady}=await import('../browser/linux-session.mjs');
  const policy=protection(root),original=a.bridge.profileDir,counts=cookieProtection(original),saved=profileProtection(original);
  insist(!saved||saved.machine===policy.machine||saved.store==='basic','SIGN_INS_PROTECTED','This login was saved with another computer’s keyring. Keep it unchanged here; on that original computer, use carry LOGIN --to SSH_ALIAS to send a readable copy. A local carry cannot unlock the other computer’s key');
  const expected=policy.store==='basic'?'basic':'keyring';
  if(!counts.unknown&&(!saved?policy.store==='basic'||counts.total===0:saved.store===policy.store)&&counts.total===counts[expected]){
    markProtection(original,policy.store);return {status:'nothing-to-carry',protection:policy.store};
  }
  insist(!counts.unknown,'SIGN_INS_PROTECTED','Unknown saved sign-in encryption; the original profile is unchanged. Use the browser that last saved this login at this computer’s screen');
  const stores=[];
  if(counts.basic)stores.push('basic');
  if(counts.keyring){
    const env=await (options.session||desktopSession)();
    for(const store of [...new Set([saved?.store,'kwallet6','kwallet5','gnome-libsecret'])]){
      if(!store||store==='basic')continue;
      try{await (options.ready||keyringReady)(env,{store});stores.push(store);}catch(e){if(e.code!=='LINUX_KEYRING_LOCKED')throw e;}
    }
    insist(stores.some(s=>s!=='basic'),'LINUX_KEYRING_LOCKED',"Unlock the desktop key store after you log in on this computer's own login screen, then retry carry LOGIN. Nothing was changed");
  }
  const stage=fs.mkdtempSync(path.join(path.dirname(original),'.protection-carry-'));
  fs.chmodSync(stage,0o700);
  let moved=false,published=false;
  const target=path.join(stage,'target'),backup=path.join(stage,'original');
  const copy=dest=>copyClosedProfile(original,dest);
  try{
    const cookies=new Map();
    for(const store of stores){
      const source=path.join(stage,store);copy(source);
      const state=await launch(chrome(),source,port=>readCookies(port,[]),{store,source:true});
      for(const c of state.cookies)cookies.set(cookieKey(c),c);
      // Each store gets a fresh copy: an unreadable cookie may be dropped by Chrome in this copy only.
    }
    insist(cookies.size===counts.total,'SIGN_INS_PROTECTED','Chrome could not read every saved sign-in with the unlocked stores; the original profile is unchanged. Unlock the key store used by the previous Chrome and retry carry LOGIN');
    copy(target);
    fs.rmSync(path.join(target,'sign-in-protection.json'),{force:true});
    for(const rel of ['Default/Cookies','Default/Network/Cookies'])for(const suffix of ['','-journal','-wal','-shm'])fs.rmSync(path.join(target,rel+suffix),{force:true});
    const snapshot={cookies:[...cookies.values()],storage:[]};
    const written=await launch(chrome(),target,port=>writeCookies(port,snapshot,[]),{store:policy.store});
    insist(written.cookies.carried===counts.total,'CARRY_INCOMPLETE','Some saved sign-ins did not carry; the original profile is unchanged');
    // Reopen, because an in-memory write alone does not prove the recorded key can decrypt the saved file.
    const checked=await launch(chrome(),target,port=>readCookies(port,[]),{store:policy.store});
    insist(checked.cookies.length===counts.total&&checked.cookies.every(c=>cookies.has(cookieKey(c))),'CARRY_INCOMPLETE','Chrome could not reopen every carried saved sign-in; the original profile is unchanged');
    markProtection(target,policy.store);
    const {profilePid}=await import('../browser/ext-bridge.mjs');
    insist(!await (options.pid||profilePid)(original),'BRIDGE_RUNNING','Close the login Chrome before publishing its protection carry');
    fs.renameSync(original,backup);moved=true;
    try{fs.renameSync(target,original);published=true;}catch(e){fs.renameSync(backup,original);moved=false;throw e;}
    // Keep the source permanently: it can include state outside the caller's recorded origins.
    return {status:'carried',protection:policy.store,cookies:counts.total,sourceBackup:backup};
  }finally{if(!moved&&!published)fs.rmSync(stage,{recursive:true,force:true});}
}

// ---- The one-time carry from Chrome for Testing ---------------------------------------------------------
// Chrome for Testing reads the old state from a private copy of the profile's cookie database and page
// storage beside the profile, so it never opens the profile itself, and Chrome writes it into the profile.
// Page storage is carried too, not left in place: Google Chrome discards IndexedDB that Chrome for Testing
// wrote. The copy remains if anything fails, for a later carry LOGIN, and is deleted once Chrome holds the state.
function copyState(profileDir, dest) {
  privateDir(dest);
  for (const rel of STATE_PATHS) {
    const from = path.join(profileDir, rel);
    if (!fs.existsSync(from)) continue;
    privateDir(path.dirname(path.join(dest, rel)));
    fs.cpSync(from, path.join(dest, rel), { recursive: true });
  }
}
export async function carryFromTesting(name, a, decision, dependencies = {}) {
  const d = { launch: withBrowser, read: readState, write: writeState, chrome: () => binary(), ...dependencies };
  if(process.platform==='linux'&&d.launch===withBrowser)return carryTestingProtection(name,a,decision,d);
  const profileDir = a.bridge.profileDir, copy = pendingDir(profileDir), origins = loginOrigins(a);
  if (!fs.existsSync(copy)) copyState(profileDir, copy);
  try {
    const snapshot = await d.launch(decision.binary, copy, port => d.read(port, origins));
    const written = await d.launch(d.chrome(), profileDir, port => d.write(port, snapshot, origins));
    insist(written.cookies.carried === written.cookies.of, 'CARRY_INCOMPLETE', `${written.cookies.of - written.cookies.carried} of ${written.cookies.of} cookies did not carry`);
    insist(origins.every(origin=>written.origins?.some(row=>row.origin===origin&&Number.isSafeInteger(row.localStorage?.of)&&Number.isSafeInteger(row.indexedDB?.of)&&
      row.localStorage?.carried===row.localStorage?.of&&row.indexedDB?.carried===row.indexedDB?.of&&!row.indexedDB?.skipped?.length)),
      'CARRY_INCOMPLETE','Some page storage did not carry; the private source copy was preserved');
    // An imported profile can contain origins its caller has not recorded yet. Retain their source state.
    if(!a.bridge.migrated)fs.rmSync(copy, { recursive: true, force: true });
    mark(profileDir, { carried: { from: 'chrome-for-testing', version: decision.version, cookies: written.cookies.carried } });
    return { status: 'carried', from: 'chrome-for-testing', version: decision.version, ...written, ...(a.bridge.migrated?{sourceBackup:copy}:{}) };
  } catch (e) {
    if(process.platform==='linux')throw e;
    mark(profileDir, { signInAgain: true, pending: { version: decision.version, binary: decision.binary } });
    return { status: 'sign-in-again', code: e.code || 'CARRY_FAILED', message: `${SIGN_IN_AGAIN}, or try again with carry ${name}`, reason: safeMessage(e.message).slice(0, 200) };
  }
}
// Called before Google Chrome first starts a login’s profile. Unreadable Linux state blocks the launch.
export async function firstOpen(name, a, dependencies = {}) {
  const d = { legacy: legacyBrowsers(), ...dependencies }, profileDir = a.bridge.profileDir;
  insist(!a.bridge.migrated||readMarker(profileDir)||!fs.existsSync(path.join(profileDir,'Default')),
    'CARRY_REQUIRED','This imported profile needs an explicit carry before Google Chrome opens it; finish its existing browser work and choose carry LOGIN --source-browser CFT_EXECUTABLE --offline');
  try {
    const decision = firstOpenDecision(profileDir, d);
    if (decision.action === 'none') return null;
    if (decision.action === 'mark') { mark(profileDir, {}); return null; }
    if (decision.action === 'sign-in-again') { mark(profileDir, { signInAgain: true }); return { status: 'sign-in-again', message: SIGN_IN_AGAIN }; }
    return await carryFromTesting(name, a, decision, d);
  } catch (e) { if(process.platform==='linux')throw e;return { status: 'sign-in-again', code: e.code || 'CARRY_FAILED', message: SIGN_IN_AGAIN }; }
}

// ---- carry LOGIN and carry LOGIN --to HOST --------------------------------------------------------------
async function stopped(file, name, a, d) {
  const { profilePid, command } = await import('../browser/ext-bridge.mjs');
  if (!await (d.pid || profilePid)(a.bridge.profileDir)) return;
  // A running login closes first, through the same lease-aware close as its idle timer.
  await (d.stop || ((f, n) => command(f, 'bridge-down', n)))(file, name);
  insist(!await (d.pid || profilePid)(a.bridge.profileDir), 'BRIDGE_RUNNING', 'The login browser is still open; finish its work and try again');
}
async function verifyLogin(file, name, d) {
  try { const r = await (d.check || (async (f, n) => (await import('../scripts/sign-in.mjs')).main(['--accounts', f, 'check', n])))(file, name); return { passed: r?.status === 'signed-in' }; }
  catch (e) { return { passed: false, code: e.code || 'CHECK_FAILED' }; }
}
// Without --to: the one-time Chrome for Testing carry, run (or tried again) by hand.
export async function carryHere(file, name, a, dependencies = {}) {
  const d = { legacy: legacyBrowsers(), ...dependencies };
  insist(local(a.machine), 'WRONG_MACHINE', 'Carry a login on the machine that holds it');
  if(d.sourceBrowser){
    insist(path.isAbsolute(d.sourceBrowser)&&(d.canRun||executable)(d.sourceBrowser),'CARRY_SOURCE_BROWSER','Supply the absolute installed Chrome for Testing executable');
    const version=lastVersion(a.bridge.profileDir);
    insist(/^\d+(\.\d+){3}$/.test(version||''),'CARRY_SOURCE_BROWSER','The source profile must record its browser version');
    d.legacy=[{version,binary:d.sourceBrowser}];
  }
  await stopped(file, name, a, d);
  const result = await locked(path.join(HOME, 'locks', a.bridge.name), async () => {
    const decision = firstOpenDecision(a.bridge.profileDir, d), pending = decision.marker?.pending;
    if (decision.action === 'carry') return carryFromTesting(name, a, decision, d);
    if (pending && fs.existsSync(pendingDir(a.bridge.profileDir)) && (d.canRun || executable)(pending.binary)) return carryFromTesting(name, a, pending, d);
    if(process.platform==='linux' && !['carry','sign-in-again'].includes(decision.action) && !pending && fs.existsSync(path.join(HOME,'saved-sign-ins.json')))return carryProtection(name,a,d);
    if (decision.action === 'sign-in-again' || pending) { mark(a.bridge.profileDir, { signInAgain: true }); return { status: 'sign-in-again', message: SIGN_IN_AGAIN }; }
    if (decision.action === 'mark') mark(a.bridge.profileDir, {});
    return { status: decision.marker?.carried ? 'already-carried' : 'nothing-to-carry' };
  });
  return { login: name, ...result, ...(result.status === 'carried' ? { check: d.offline?{passed:false,unverified:true}:await verifyLogin(file, name, d) } : {}) };
}
export function validHost(host) { return typeof host === 'string' && /^[a-zA-Z0-9_@.:-]+$/.test(host) && !host.startsWith('-'); }
// The machine sign-in already reaches for remote logins under this ssh alias, with its installed CLI.
export function destination(data, host) {
  const known = Object.values(data.accounts).map(a => a.machine).find(m => m.ssh === host);
  return known ? { known: true, cli: known.cli, accounts: known.accounts } : { known: false, cli: REMOTE_CLI };
}
export async function sendOverSSH(host, args, payload, { ssh = process.env.SSH_BIN || 'ssh', launch = spawn, timeout = 600000 } = {}) {
  insist(validHost(host), 'CARRY_HOST', 'Name the other machine by its ssh alias');
  const command = ['node', ...args].map(quote).join(' ');
  const child = launch(ssh, ['-T', '-o', 'BatchMode=yes', '--', host, command], { stdio: ['pipe', 'pipe', 'pipe'] });
  let out = '', err = '';
  child.stdout.on('data', b => { if (out.length < 1 << 20) out += b; });
  child.stderr.on('data', b => { if (err.length < 1 << 16) err += b; });
  const code = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => { child.kill('SIGTERM'); reject(new Refusal('CARRY_TIMEOUT', 'The other machine did not finish in time')); }, timeout);
    child.once('error', () => { clearTimeout(timer); reject(new Refusal('CARRY_SSH', 'ssh could not start')); });
    child.once('close', c => { clearTimeout(timer); resolve(c); });
    child.stdin.on('error', () => {});
    child.stdin.end(payload);
  });
  if (code !== 0) {
    let reply; try { reply = JSON.parse(err); } catch { /* not ours */ }
    throw new Refusal(reply?.code || 'CARRY_SSH', safeMessage(reply?.error || `The other machine refused the carry (ssh exit ${code})`));
  }
  return json(out);
}
export async function carryTo(file, name, a, host, dependencies = {}) {
  const d = { owner: process.stdin.isTTY && process.stdout.isTTY, launch: withBrowser, read: readState, chrome: () => binary(), send: sendOverSSH, ...dependencies };
  insist(local(a.machine), 'WRONG_MACHINE', 'Carry a login from the machine that holds it');
  insist(validHost(host), 'CARRY_HOST', 'Name the other machine by its ssh alias');
  const data = load(file), where = destination(data, host);
  insist(where.known || d.owner, 'CARRY_HOST_UNKNOWN', 'Agents carry a login only to a machine sign-in already reaches over ssh for a remote login; the owner can name another one in their terminal');
  let approvedBy = 'owner-terminal';
  if (!d.owner) {
    const { approveOnScreen, carryMessage } = await import('./approval.mjs');
    const answer = await (d.approve || approveOnScreen)('Sign-in: carry a login to another machine', carryMessage({ name, host, origins: loginOrigins(a) }));
    insist(answer === 'allow', answer === 'no' ? 'CARRY_DECLINED' : 'CARRY_UNANSWERED', answer === 'no' ? 'The person did not allow this; nothing was carried' : 'Nobody answered the approval window within 10 minutes; nothing was carried');
    approvedBy = 'approval-window';
  }
  await stopped(file, name, a, d);
  const origins = loginOrigins(a);
  const snapshot = await locked(path.join(HOME, 'locks', a.bridge.name), async () => {
    // A login Chrome for Testing made carries into Chrome here first.
    const first = await firstOpen(name, a, d);
    insist(first?.status !== 'sign-in-again', 'CARRY_UNREADABLE', 'This login\'s saved sign-in cannot be read here; sign in again once, then carry it');
    return d.launch(d.chrome(), a.bridge.profileDir, port => d.read(port, origins));
  });
  let payload = JSON.stringify({ version: 1, login: name, from: machineId(), record: { label: a.label, primary: a.primary, sites: a.sites }, snapshot });
  try {
    const result = await d.send(host, [where.cli, ...(where.accounts ? ['--accounts', where.accounts] : []), 'carry-in', name], payload);
    insist(/^[a-f0-9]{64}$/.test(result?.holdingMachine || '') && result.holdingMachine !== machineId(), 'CARRY_SAME_MACHINE', 'The other machine did not prove it is a different machine');
    return { login: name, to: host, approvedBy, ...result };
  } finally { payload = null; }
}
// The receiving end: the state arrives on stdin, never as an argument or a file.
export async function readPayload(stream = process.stdin) {
  insist(!stream.isTTY, 'CARRY_INPUT', 'carry-in reads a carried login from another machine; run carry LOGIN --to HOST there');
  const chunks = []; let size = 0;
  for await (const chunk of stream) { size += chunk.length; insist(size <= MAX_PAYLOAD, 'CARRY_INPUT', 'The carried login is too large'); chunks.push(chunk); }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new Refusal('CARRY_INPUT', 'The carried login could not be read'); }
}
function checkPayload(p, name) {
  insist(p?.version === 1 && p.login === name && slug(name) && /^[a-f0-9]{64}$/.test(p.from || '') && p.record && typeof p.record.sites === 'object'
    && Array.isArray(p.snapshot?.cookies) && Array.isArray(p.snapshot?.storage), 'CARRY_INPUT', 'The carried login is incomplete');
  insist(p.from !== machineId(), 'CARRY_SAME_MACHINE', 'A login cannot be carried onto the machine that holds it');
}
// A login carried to a machine that does not have it yet is made there with the same sites and recorded
// identity check; grants and API access stay with each machine.
async function adopt(file, name, record) {
  return locked(file, () => {
    const data = fs.existsSync(file) ? load(file) : { version: 1, accounts: {} };
    insist(!Object.hasOwn(data.accounts, name), 'ACCOUNT_EXISTS', 'Login exists');
    const locals = Object.values(data.accounts).filter(x => local(x.machine));
    const profileDir = path.join(path.dirname(file), 'profiles', name);
    insist(!fs.existsSync(profileDir), 'MIGRATION_REQUIRED', 'A profile already exists here for this name; nothing was carried');
    let port = 19340; while (locals.some(x => x.bridge.port === port)) port++;
    data.accounts[name] = { label: typeof record.label === 'string' ? record.label.slice(0, 200) : name, machine: { id: machineId(), ssh: null, cli: path.join(HOME, 'runtime/scripts/sign-in.mjs'), accounts: path.resolve(file) },
      bridge: { name, profileDir, port, driveBlocked: false, contextIds: [] }, primary: record.primary, sites: structuredClone(record.sites), permissions: [] };
    validate(data); atomicJSON(file, data);
    return data.accounts[name];
  });
}
// A receiving login can already contain unreadable state from the source machine. Never open that original.
async function receiveProtected(a,payload,origins,d) {
  const {protection,markProtection}=await import('../browser/protection.mjs');
  const store=protection(d.root).store,original=a.bridge.profileDir;
  const stage=fs.mkdtempSync(path.join(path.dirname(original),'.receive-carry-')),target=path.join(stage,'target'),backup=path.join(stage,'original');
  fs.chmodSync(stage,0o700);let moved=false,published=false;
  try{
    copyClosedProfile(original,target);
    for(const rel of ['Default/Cookies','Default/Network/Cookies'])for(const suffix of ['','-journal','-wal','-shm'])fs.rmSync(path.join(target,rel+suffix),{force:true});
    fs.rmSync(path.join(target,'sign-in-protection.json'),{force:true});
    const result=await d.launch(d.chrome(),target,port=>d.write(port,payload.snapshot,origins),{store});
    insist(result.cookies.carried===payload.snapshot.cookies.length,'CARRY_INCOMPLETE','The receiving Chrome could not keep every carried sign-in; the original profile is unchanged');completePages(result,origins,'Some page storage could not carry; the original receiving profile is unchanged and the sending login still holds its full state');
    const checked=await d.launch(d.chrome(),target,port=>d.read(port,origins),{store});
    const expected=new Set(payload.snapshot.cookies.map(cookieKey));
    insist(checked.cookies.length===expected.size&&checked.cookies.every(c=>expected.has(cookieKey(c))),'CARRY_INCOMPLETE','The receiving Chrome could not reopen every carried sign-in; the original is unchanged');
    markProtection(target,store);mark(target,{carried:{from:payload.from,cookies:result.cookies.carried}});
    const {profilePid}=await import('../browser/ext-bridge.mjs');insist(!await (d.pid||profilePid)(original),'BRIDGE_RUNNING','Close the original Chrome before publishing its carried sign-in');
    fs.renameSync(original,backup);moved=true;
    try{fs.renameSync(target,original);published=true;}catch(e){fs.renameSync(backup,original);moved=false;throw e;}
    return {...result,sourceBackup:backup};
  }finally{if(!moved&&!published)fs.rmSync(stage,{recursive:true,force:true});}
}
export async function receive(file, name, payload, dependencies = {}) {
  const d = { launch: withBrowser, write: writeState, read:readState, chrome: () => binary(), root:HOME, system:process.platform, ...dependencies };
  checkPayload(payload, name);
  const existing = fs.existsSync(file) ? load(file).accounts[name] : null;
  let a = existing, created = false;
  if (existing) {
    insist(local(existing.machine), 'WRONG_MACHINE', 'This login is held by another machine');
    insist(JSON.stringify(loginOrigins(existing).sort()) === JSON.stringify(loginOrigins({ sites: payload.record.sites }).sort()), 'CARRY_SITE_MISMATCH', 'The login here is for other sites; nothing was carried');
  } else { a = await adopt(file, name, payload.record); created = true; }
  await stopped(file, name, a, d);
  const origins = loginOrigins(a);
  const written = await locked(path.join(HOME, 'locks', a.bridge.name), async () => {
    if(d.system==='linux'&&existing){
      const {protection,checkProtection}=await import('../browser/protection.mjs');
      try{checkProtection(a.bridge.profileDir,protection(d.root).store);}
      catch(e){if(e.code!=='SIGN_INS_PROTECTED')throw e;return receiveProtected(a,payload,origins,d);}
    }
    const result = await d.launch(d.chrome(), a.bridge.profileDir, port => d.write(port, payload.snapshot, origins));
    mark(a.bridge.profileDir, { carried: { from: payload.from, cookies: result.cookies.carried } });
    return result;
  });
  payload.snapshot = null;
  return { holdingMachine: machineId(), created, cookies: written.cookies, origins: written.origins, ...(written.sourceBackup?{sourceBackup:written.sourceBackup}:{}), check: await verifyLogin(file, name, d) };
}
