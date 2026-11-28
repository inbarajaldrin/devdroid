// A file a page offers (a client secret, a key, an export) goes from the browser straight to where it belongs,
// never through an agent: the click is an ordinary drive click with its identity and grant checks, Chrome saves
// into a private folder set for that one click, and the result is written owner-only (mode 600), here or on
// another of the owner's machines. Only field names and a byte count come back.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { HOME, insist, privateDir, Refusal,stateLocked,tabCare,read,assertReadable } from './core.mjs';
import {pathToFileURL} from 'node:url';
import {randomUUID} from 'node:crypto';

// Runs a command with the content on its standard input; nothing it prints is returned.
function feed(bin, args, { input, timeout = 60000 }) {
  return new Promise((resolve, reject) => {
    const child = spawn(bin, args, { stdio: ['pipe', 'ignore', 'pipe'] });let err = '';
    const timer = setTimeout(() => child.kill(), timeout);
    child.stderr.on('data', c => { err += c; });
    child.on('error', e => { clearTimeout(timer); reject(e); });
    child.on('close', code => { clearTimeout(timer); code === 0 ? resolve() : reject(new Refusal('DOWNLOAD_PLACE_FAILED', `Could not write on the other machine: ${err.slice(-200)}`)); });
    child.stdin.end(input);
  });
}

const pairs = (text, what) => !text ? [] : String(text).split(',').map(p => {
  const at = p.indexOf('=');
  insist(at > 0 && at < p.length - 1, 'USAGE', `${what} takes NAME=VALUE pairs separated by commas`);
  return [p.slice(0, at).trim(), p.slice(at + 1).trim()];
});
const dig = (value, dotted) => dotted.split('.').reduce((v, k) => (v && typeof v === 'object' ? v[k] : undefined), value);

// The saved content: the file itself, or, with --pick/--set, a JSON object of chosen fields.
export function shape(bytes, { pick, set } = {}) {
  const picks = pairs(pick, '--pick'), sets = pairs(set, '--set');
  if (!picks.length && !sets.length) return { content: bytes, keys: null };
  let source; try { source = JSON.parse(bytes.toString('utf8')); } catch { insist(false, 'DOWNLOAD_NOT_JSON', 'The downloaded file is not JSON, so fields cannot be picked'); }
  const out = {};
  for (const [from, to] of picks) { const v = dig(source, from); insist(v !== undefined, 'DOWNLOAD_FIELD_MISSING', `The downloaded file has no ${from}`); out[to] = v; }
  for (const [key, value] of sets) out[key] = value;
  return { content: Buffer.from(JSON.stringify(out, null, 2) + '\n'), keys: Object.keys(out) };
}

// HOST:PATH goes over ssh to one of the owner's machines; anything else is a local path.
export async function place(to, content, { execute = feed,replace=false } = {}) {
  const remote = /^([A-Za-z0-9][\w.-]*):(.+)$/.exec(to);
  if (remote) {
    const [, host, file] = remote, q = s => `'${s.replace(/'/g, `'\\''`)}'`;
    const target = file.startsWith('~/') ? `"$HOME"/${q(file.slice(2))}` : q(file);
    await execute('ssh', [host, replace?`umask 077 && part=$(mktemp ${target}.XXXXXXXX) && cat > "$part" && chmod 600 "$part" && mv "$part" ${target}`:`umask 077 && set -C && cat > ${target}`], { input: content, timeout: 60000 });
    return { host, path: file };
  }
  const file = to.startsWith('~/') ? path.join(os.homedir(), to.slice(2)) : path.resolve(to);
  if(replace){const dir=fs.mkdtempSync(path.join(path.dirname(file),'.place-'));try{const part=path.join(dir,'file');fs.writeFileSync(part,content,{mode:0o600,flag:'wx'});fs.renameSync(part,file);}finally{fs.rmSync(dir,{recursive:true,force:true});}return {path:file};}
  try{fs.writeFileSync(file, content, { mode: 0o600,flag:'wx' });}catch(e){if(e.code==='EEXIST')throw new Refusal('OUTPUT_EXISTS','Existing destination is preserved; choose another path');throw e;}
  return { path: file };
}

// Completion belongs to a native download GUID from the selected frame, never the first file on disk.
export function downloadEvents(on,dir,{frameId,timeout=60000,retain=()=>{}}){
  let selected,resolve,reject,failure;
  const completed=new Promise((yes,no)=>{resolve=yes;reject=no;});completed.catch(()=>{});
  const fail=error=>{failure=error;reject(error);};
  const timer=setTimeout(()=>{retain();fail(new Refusal('DOWNLOAD_TIMEOUT',`No completed download was observed; files retained in ${dir}; inspect before retrying`));},timeout);
  on('Browser.downloadWillBegin',p=>{
    if(p.frameId!==frameId){retain();fail(new Refusal('DOWNLOAD_UNRELATED',`Another tab downloaded during capture; files retained in ${dir}`));return;}
    if(selected){retain();fail(new Refusal('DOWNLOAD_AMBIGUOUS',`The click offered multiple files; files retained in ${dir}`));return;}
    if(!/^[a-zA-Z0-9_-]{1,128}$/.test(p.guid)||!p.suggestedFilename||typeof p.suggestedFilename!=='string'||/[\\/]/.test(p.suggestedFilename)||['.','..'].includes(p.suggestedFilename)){fail(new Refusal('DOWNLOAD_FILENAME','The browser offered an unsafe filename'));return;}
    selected={guid:p.guid,name:p.suggestedFilename,path:path.join(dir,p.guid)};
  });
  on('Browser.downloadProgress',p=>{
    if(p.guid!==selected?.guid)return;
    if(p.state==='completed')resolve(selected);
    if(p.state==='canceled')fail(new Refusal('DOWNLOAD_CANCELED','Chrome canceled the download; inspect before retrying'));
  });
  return {completed,get failure(){return failure;},close:()=>clearTimeout(timer)};
}

export async function privateDownload(file, name, a, o, d = {}) {
  if(o.adapter)return adapterDownload(file,name,a,o,d);
  insist(o.session && o.click && o.to, 'USAGE', 'download needs --session TASK --click TARGET --to PATH|HOST:PATH');
  const deps = { cdp: (await import('../browser/opencli-bridge.mjs')).browserCDP, drive: (await import('./sign-in.mjs')).drive, root: HOME, ...d };
  const base = path.join(deps.root, 'private-downloads'); privateDir(base);
  const dir = fs.mkdtempSync(path.join(base, 'take-')); fs.chmodSync(dir, 0o700);
  let retain=false;
  try {
    const saved = await stateLocked(path.join(os.tmpdir(),'devdroid-sign-in',`download-${a.bridge.port}`),()=>deps.cdp(a.bridge.port, async (send,on) => {
      let attached;
      let frameId=deps.frameId;
      if(!frameId){
        const target=await (deps.care||tabCare)(a,(control,extension,bridge)=>bridge.sessionTarget(control,extension,o.session));
        insist(target?.found,'DOWNLOAD_TAB_UNKNOWN','The download task has no browser tab');
        attached=(await send('Target.attachToTarget',{targetId:target.targetId,flatten:true})).sessionId;
        frameId=(await send('Page.getFrameTree',{},attached)).frameTree.frame.id;
      }
      const events=downloadEvents(on,dir,{frameId,timeout:deps.timeout,retain:()=>{retain=true;}});
      try {
        await send('Browser.setDownloadBehavior', { behavior: 'allowAndName', downloadPath: dir,eventsEnabled:true });
        await deps.drive(file, name, a, o.site, ['browser', '--session', o.session, 'click', o.click]);
        return await events.completed;
      } finally {
        events.close();
        try{await send('Browser.setDownloadBehavior', { behavior: 'default',eventsEnabled:false });}catch{throw new Refusal('DOWNLOAD_RESTORE_FAILED','Chrome did not confirm restoring its download setting; inspect before another download');}
        finally{if(attached)await send('Target.detachFromTarget',{sessionId:attached}).catch(()=>{});}
        if(events.failure)throw events.failure;
      }
    }, { timeout: 120000 }),180000);
    const bytes=fs.readFileSync(saved.path);
    if(deps.validate)await deps.validate(bytes,saved.name);
    const { content, keys } = shape(bytes, o);
    const where = await place(o.to, content, {...deps,replace:false});
    return { account: name, saved: where, bytes: content.length, mode: '600', ...(keys ? { keys } : { file: saved.name }) };
  } finally { if(!retain)fs.rmSync(dir, { recursive: true, force: true }); }
}

async function adapterDownload(file,name,a,o,d){
  insist(o.to&&!o.session&&!o.pick&&!o.set&&/^[a-z][a-z0-9-]*$/.test(o.adapter),'USAGE','Use download LOGIN --adapter SITE [--click TARGET] --to FILE');
  const {adapterState,shipped}=await import('./adapters.mjs'),{check,bridgeOperation}=await import('./sign-in.mjs');
  const root=d.root||HOME;
  // Identity checks precede the operation lock; download's drive call reuses that proof under the same lock.
  const proof=await (d.check||check)(file,name,a,o.site);
  const state=adapterState(a,o.adapter,root),record=read(state),selection=record.result?.download;
  {
    const pinned=record.source&&shipped({source:record.source});
    const click=o.click||selection?.click;
    insist(click,'DOWNLOAD_SELECTION','Prepare a download with the adapter or supply --click TARGET');
    insist(record.contextId===proof.contextId,'ADAPTER_PROFILE','The adapter tab belongs to another browser run');
    const {siteAt}=await import('./accounts.mjs'),[key,s]=siteAt(a,o.site);
    insist(record.site===key&&record.origin===new URL(s.identity.url).origin,'ADAPTER_ORIGIN','The selected adapter belongs to another origin');
    const session='adapter-'+randomUUID();assertReadable(a,session,root);
    assertReadable(a,record.session,root);
    insist(!fs.existsSync(o.to)&&!fs.existsSync(o.to+'.source.json'),'OUTPUT_EXISTS','Existing CAD or provenance is preserved');
    const handed=await stateLocked(bridgeOperation(a),()=>(d.care||tabCare)(a,(send,extension,bridge)=>bridge.handoffAdapter(send,extension,{from:record.session,to:session,contextId:proof.contextId,origin:record.origin})),180000);
    insist(handed?.transferred,'ADAPTER_TAB_GONE','The adapter tab is unavailable; prepare the file again');
    fs.unlinkSync(state);
    const {drive}=await import('./sign-in.mjs');
    const driveNow=d.drive||((f,n,account,site,args)=>drive(f,n,account,site,args,{check:async()=>proof}));
    let provenance;
    const result=await privateDownload(file,name,a,{session,click,to:o.to,site:o.site},{...d,root,
      drive:driveNow,
      validate:async(bytes,filename)=>{
        if(selection?.filename)insist(filename===selection.filename,'DOWNLOAD_FILENAME','The browser offered another filename; no destination was written');
        if(pinned&&selection){const module=await import(pathToFileURL(pinned.source).href);provenance=await module.validateDownload(bytes,selection);}
      },
    });
    if(provenance)await place(o.to+'.source.json',Buffer.from(JSON.stringify(provenance,null,2)+'\n'),d);
    await driveNow(file,name,a,o.site,['browser','--session',session,'close']);
    return {...result,...(provenance?{provenance}: {})};
  }
}
