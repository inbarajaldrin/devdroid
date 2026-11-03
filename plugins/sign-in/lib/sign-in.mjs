import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { ROOT, HOME, insist, Refusal, run, json, oc, local, remote, locked, privateDir, atomicJSON, read, processStart,assertReadable,untrusted,protectSession } from './core.mjs';
import { siteAt, drivable, canonical,load,validate,accountAt } from './accounts.mjs';
import { expression, identityFields, identityAssurance,validMarker } from '../browser/identity.mjs';
import { privateHolder } from './daemon.mjs';

export const identityExpression=expression;
export const bridgeOperation=a=>path.join(os.tmpdir(),'devdroid-sign-in',`${a.machine.id}-${a.bridge.port}`);
export function cleanIdentity(raw={}) {
  const result={};
  for(const [k,v]of Object.entries(raw))if(identityFields.has(k)&&(typeof v==='string'||typeof v==='boolean')){
    if(typeof v==='string'&&!v.trim())continue;
    if(k==='profile'){try{const u=new URL(v);if(u.protocol==='https:')result[k]=u.origin+u.pathname;}catch{}}
    else result[k]=typeof v==='string'?v.replace(/[\r\n\t]/g,' ').slice(0,200):v;
  }
  return result;
}
export function judge(i,observed) {
  if(i.kind==='generic'){
    const result=genericObservation(observed);
    insist(i.expected?.marker,'IDENTITY_ENROLLMENT_REQUIRED','Generic site (lower assurance): the person must enroll a visible marker in a human terminal',identityAssurance(i));
    insist(result.identity.marker,'IDENTITY_LOADING','Generic site (lower assurance): the confirmed marker is not visible',identityAssurance(i));
    insist(result.identity.marker===i.expected.marker,'IDENTITY_MISMATCH','Generic site (lower assurance): the confirmed marker differs; stop and ask the user',identityAssurance(i));
    return {status:'signed-in',identity:{marker:result.identity.marker},...identityAssurance(i)};
  }
  if(typeof observed==='string'){try{observed=JSON.parse(observed);}catch{throw new Refusal('IDENTITY_UNKNOWN','Unreadable identity result');}}
  insist(observed&&['ready','loading','signed-out','blocked','unknown'].includes(observed.state),'IDENTITY_UNKNOWN','Incomplete identity result');
  insist(observed.state!=='signed-out','SIGNED_OUT','Signed out; stop and ask the user');
  insist(observed.state!=='blocked','BLOCKED','Site challenge; stop and ask the user');
  insist(observed.state==='ready','IDENTITY_LOADING','Identity page has not settled');
  const identity=cleanIdentity(observed.identity),expected=i.expected||{};
  insist(Object.keys(expected).some(k=>!['authenticated','site'].includes(k)),'IDENTITY_ENROLLMENT_REQUIRED','Authentication probe exists; the user must enroll a personal identity before acting',{identity});
  insist(Object.keys(expected).every(k=>identity[k]!==undefined&&identity[k]!==''),'IDENTITY_LOADING','Identity facts are not rendered yet');
  insist(Object.entries(expected).every(([k,v])=>identity[k]===v),'IDENTITY_MISMATCH','Expected identity not proven; stop and ask the user');
  return {status:'signed-in',identity};
}
function genericObservation(raw,i={kind:'generic'}){
  if(typeof raw==='string'){try{raw=JSON.parse(raw);}catch{raw=null;}}
  const detail=identityAssurance(i),state=raw?.state;
  const codes={'signed-out':'SIGNED_OUT',blocked:'BLOCKED',private:'SENSITIVE_SESSION',loading:'IDENTITY_LOADING'};
  insist(state==='ready',codes[state]||'IDENTITY_UNKNOWN',(i.kind==='generic'?'Generic site (lower assurance): ':'Task ')+'page is '+(Object.hasOwn(codes,state)?state:'unrecognized')+'; stop and ask the user',detail);
  return {identity:raw.identity?.marker&&validMarker(raw.identity.marker)?{marker:raw.identity.marker}:{},page:{title:typeof raw.page?.title==='string'?raw.page.title.replace(/[\r\n\t]/g,' ').slice(0,200):'',candidates:Array.isArray(raw.page?.candidates)?raw.page.candidates.filter(validMarker).slice(0,12):[]},...detail};
}
function lowerAssuranceError(i,e){
  if(i?.kind==='generic'){
    e.detail={...e.detail,...identityAssurance(i)};
    if(!e.message.startsWith('Generic site (lower assurance):'))e.message='Generic site (lower assurance): '+e.message;
  }
  return e;
}
export async function launch(file,name,cmd='bridge-up') {
  const script=process.env.SIGN_IN_LAUNCHER||path.join(ROOT,'browser/ext-bridge.mjs');
  return json((await run(process.execPath,[script,'--accounts',file,cmd,name],{timeout:180000})).stdout);
}
export async function verify(file,name,a) {
  const p=await launch(file,name,'verify');
  insist(p.name===a.bridge.name&&p.port===a.bridge.port&&p.verified===true&&p.contextId,'BRIDGE_UNVERIFIED','Configured bridge is not proven; run bridge ACCOUNT');return p;
}
export async function bridge(file,name,a) {
  const p=local(a.machine)?await launch(file,name):await remote(a,['bridge',name]);
  insist(p.name===a.bridge.name&&p.port===a.bridge.port&&p.contextId,'BRIDGE_MISMATCH','Bridge identity differs from the accounts file');return p;
}
export async function navigate(a,args,url,context,execute=oc) {
  for(let attempt=0;attempt<2;attempt++){
    try{return await execute(a,[...args,'open',url],context);}
    catch(e){if(attempt||!/no (active )?page|not attached|target closed|frame.*detached|err_aborted|navigation.*race/i.test(e.message)||/auth|sign.?in|captcha|challenge/i.test(e.message))throw e;}
  }
}
export async function check(file,name,a,site,dependencies={}) {
  try{return await checkSite(file,name,a,site,dependencies);}catch(e){throw lowerAssuranceError(a.sites[site||a.primary]?.identity,e);}
}
async function checkSite(file,name,a,site,dependencies) {
  drivable(a);const [key,s]=siteAt(a,site);insist(s.identity,'IDENTITY_UNCONFIGURED','Configure an identity probe before acting');
  const i=dependencies.observe&&dependencies.marker?{...s.identity,expected:{marker:dependencies.marker}}:s.identity;
  if(!local(a.machine)){
    const proof=await remote(a,[dependencies.observe?'observe':'check',name,'--site',key]);
    if(dependencies.observe){insist(proof.account===name&&proof.site===key&&proof.status==='observed','REMOTE_IDENTITY_UNKNOWN','Remote observation is not proven');return {account:name,site:key,status:'observed',...(i.kind==='generic'?genericObservation({state:'ready',...proof}):{identity:cleanIdentity(proof.identity)})};}
    insist(proof.account===name&&proof.site===key&&proof.status==='signed-in','REMOTE_IDENTITY_UNKNOWN','Remote identity is not proven');
    return {account:name,site:key,holdingMachine:a.machine.id,...judge(s.identity,{state:'ready',identity:proof.identity})};
  }
  const d={verify,execute:oc,guard:privateHolder,delay:ms=>new Promise(r=>setTimeout(r,ms)),now:Date.now,...dependencies};
  await d.guard(a.machine);
  return locked(bridgeOperation(a),async()=>{
    const proof=await d.verify(file,name,a),session=`check-${name}-${crypto.randomUUID()}`;
    const args=['browser','--session',session,'--window','background'];let opened=false;
    try{
      opened=true;await navigate(a,args,i.url,proof.contextId,d.execute);
      const deadline=d.now()+8000;let last='',hits=0;
      while(d.now()<deadline){
        const observed=await d.execute(a,[...args,'eval',expression(i)],proof.contextId);
        if(dependencies.observe){
          if(i.kind==='generic'){
            try{return {account:name,site:key,status:'observed',...genericObservation(observed)};}catch(e){if(e.code!=='IDENTITY_LOADING')throw e;}
          }else{const o=typeof observed==='string'?JSON.parse(observed):observed;insist(o.state==='ready',o.state==='signed-out'?'SIGNED_OUT':'IDENTITY_UNKNOWN','Authentication is not ready; stop and ask the user');return {account:name,site:key,status:'observed',identity:cleanIdentity(o.identity)};}
        }else try{const result=judge(i,observed),fingerprint=JSON.stringify(result.identity);hits=fingerprint===last?hits+1:1;last=fingerprint;if(hits>=2)return {account:name,site:key,contextId:proof.contextId,...result};}
        catch(e){if(e.code!=='IDENTITY_LOADING')throw e;}
        await d.delay(250);
      }
      throw new Refusal('IDENTITY_UNSETTLED','Identity did not settle; no action was taken');
    }finally{if(opened)await d.execute(a,['browser','--session',session,'close'],proof.contextId);}
  });
}
export async function enroll(file,name,site,{ask,check:observe=check}={}){
  const data=load(file),a=accountAt(data,name),[key,s]=siteAt(a,site),before=JSON.stringify(a);
  insist(local(a.machine),'HUMAN_STEP_ON_HOLDER','Run enroll in a human terminal on the holder');drivable(a);
  try{
    let observed=await observe(file,name,a,key,{observe:true}),expected;
    if(s.identity?.kind==='generic'){
      const marker=await ask(`Generic site (lower assurance). Observed ${JSON.stringify(observed.page)}. Enter the exact visible account name or avatar label to confirm; no credentials: `);
      insist(validMarker(marker)&&marker!==observed.page.title,'GENERIC_MARKER_REQUIRED','Choose the visible account name or avatar/account label, not a page title or navigation word');
      observed=await observe(file,name,a,key,{observe:true,marker});
      insist(observed.identity.marker===marker,'GENERIC_MARKER_UNAVAILABLE','That exact marker was not visible on the configured origin; no enrollment was recorded');
      expected={marker};
      const answer=await ask(`Generic site (lower assurance): ${JSON.stringify(observed.page)}, marker ${JSON.stringify(marker)}. This matches page evidence only; it does not verify personal identity. Is this the intended signed-in account? Type yes: `);
      insist(answer==='yes','USER_IDENTITY_REQUIRED','Marker was not confirmed');
      const current=await observe(file,name,a,key,{observe:true,marker});
      insist(current.identity.marker===marker,'GENERIC_MARKER_UNAVAILABLE','The confirmed marker is no longer visible; no enrollment was recorded');
    }else{
      insist(Object.keys(observed.identity).some(k=>!['authenticated','site'].includes(k)),'PERSONAL_IDENTITY_UNAVAILABLE','This portal probe only proves authentication; a personal identity must be established in the live round');
      const answer=await ask(`Is this your intended account: ${JSON.stringify(observed.identity)}? Type yes: `);insist(answer==='yes','USER_IDENTITY_REQUIRED','Identity was not confirmed');expected=observed.identity;
    }
    return await locked(file,()=>{
      const fresh=load(file);insist(JSON.stringify(fresh.accounts[name])===before,'ACCOUNT_CHANGED','Account changed during enrollment; no enrollment was recorded');
      fresh.accounts[name].sites[key].identity.expected=expected;validate(fresh);atomicJSON(file,fresh);
      return {account:name,site:key,enrolled:true,...identityAssurance(s.identity)};
    });
  }catch(e){throw lowerAssuranceError(s.identity,e);}
}
export const handoffOwner=(file,name,a,site)=>({file:canonical(file),account:name,site,machine:a.machine.id,profile:canonical(a.bridge.profileDir),port:a.bridge.port});
export const signInFile=(file,name,a,site,root=HOME)=>path.join(root,'sign-ins',crypto.createHash('sha256').update(JSON.stringify(handoffOwner(file,name,a,site))).digest('hex')+'.json');
export async function stateLocked(file,work,timeout=10000){
  const end=Date.now()+timeout;
  while(true){try{return await locked(file,work);}catch(e){if(e.code!=='BUSY'||Date.now()>=end)throw e;await new Promise(r=>setTimeout(r,20));}}
}
export async function updateHandoff(file,generation,change){return stateLocked(file,()=>{const s=read(file);if(s.generation!==generation)return null;const next=change(s);if(next)atomicJSON(file,next);return next;});}
export async function parkHandoff(stateFile,start,a,park=launch){return stateLocked(stateFile,async()=>{const current=read(stateFile);if(current.generation===start.generation&&a.bridge.offscreen)await park(start.file,start.account,'park');});}
async function worker(mode,file){
  const child=spawn(process.execPath,[process.env.SIGN_IN_KEEPER||path.join(ROOT,'scripts/keeper.mjs'),mode,file],{detached:true,stdio:['ignore','ignore','ignore','ipc']});
  await new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{if(child.connected)child.disconnect();child.unref();reject(new Refusal('KEEPER_START_FAILED','Background hand-off did not acknowledge readiness'));},30000);
    child.once('error',e=>{clearTimeout(timer);reject(e);});
    child.once('exit',()=>{clearTimeout(timer);reject(new Refusal('KEEPER_START_FAILED','Background hand-off exited before readiness'));});
    child.once('message',m=>{if(m?.ready){clearTimeout(timer);resolve();}else{clearTimeout(timer);reject(new Refusal('KEEPER_START_FAILED','Background hand-off did not start'));}});
  });
  if(child.connected)child.disconnect();child.unref();return child;
}
export async function window(file,name,a,site,dependencies={}) {
  drivable(a);insist(local(a.machine),'WRONG_MACHINE','Sign-in window must open on its holding machine');
  const d={root:HOME,guard:privateHolder,verify,execute:oc,worker,...dependencies};await d.guard(a.machine);
  const [key,s]=siteAt(a,site),stateFile=signInFile(file,name,a,key,d.root),proof=await d.verify(file,name,a),owner=handoffOwner(file,name,a,key);
  const state=await stateLocked(stateFile,()=>{
    if(fs.existsSync(stateFile)){
      const old=read(stateFile);insist(JSON.stringify(old.owner)===JSON.stringify(owner),'HANDOFF_OWNER','Sign-in state belongs to another account source');
      if(['opening','waiting-for-user'].includes(old.status)){
        insist(old.contextId===proof.contextId,'HANDOFF_CONTEXT','The human tab belongs to another bridge context');
        if(old.status==='opening')throw new Refusal('BUSY','A sign-in hand-off is opening');
        try{process.kill(old.pid,0);if(old.workerStart&&processStart(old.pid)===old.workerStart)return {...old,reused:true};}catch{}
        throw new Refusal('KEEPER_STOPPED','Inspect the existing human tab and finish, or explicitly cancel before a new sign-in');
      }
    }
    const next={owner,generation:crypto.randomUUID(),account:name,site:key,file,session:`login-${name}-${crypto.randomUUID()}`,contextId:proof.contextId,status:'opening',createdAt:new Date().toISOString()};atomicJSON(stateFile,next);return next;
  });
  if(state.reused)return {account:name,site:key,status:state.status,session:state.session,generation:state.generation,reused:true};
  try{
    await stateLocked(bridgeOperation(a),()=>navigate(a,['browser','--session',state.session,'--window','foreground'],s.signInUrl,proof.contextId,d.execute),180000);
    const child=await d.worker('sign-in',stateFile);
    const current=await updateHandoff(stateFile,state.generation,s=>({...s,pid:child.pid,workerStart:s.workerStart||processStart(child.pid),status:s.status==='opening'?'waiting-for-user':s.status}));
    insist(current,'HANDOFF_CHANGED','A different hand-off replaced this request');
    return {account:name,site:key,status:current.status,session:current.session,generation:current.generation,keeperPid:child.pid};
  }catch(e){await updateHandoff(stateFile,state.generation,s=>({...s,status:'attention-required',code:s.code||e.code||'KEEPER_START_FAILED'}));await parkHandoff(stateFile,state,a);throw e;}
}
export async function keepSignIn(stateFile,{execute=oc,delay=ms=>new Promise(r=>setTimeout(r,ms)),park=launch,ready=()=>{}}={}) {
  const start=read(stateFile),data=(await import('./accounts.mjs')).load(start.file),a=data.accounts[start.account],s=a.sites[start.site];
  insist(start.generation&&JSON.stringify(start.owner)===JSON.stringify(handoffOwner(start.file,start.account,a,start.site)),'HANDOFF_OWNER','Keeper state does not match its account source');
  const keeperStart=processStart(process.pid);insist(keeperStart,'KEEPER_OWNER','Cannot identify the keeper process');
  let hits=0,acknowledged=false;
  try{
    while(true){
      const state=read(stateFile);if(state.generation!==start.generation||!['opening','waiting-for-user'].includes(state.status))break;
      try{
        const observed=await stateLocked(bridgeOperation(a),()=>execute(a,['browser','--session',start.session,'eval',expression(s.identity)],start.contextId),180000);
        // Read-only heartbeats preserve the lease while the human types. Never navigate.
        try{judge(s.identity,observed);hits++;}catch(e){hits=0;if(!['SIGNED_OUT','BLOCKED','IDENTITY_LOADING','IDENTITY_ENROLLMENT_REQUIRED'].includes(e.code))throw e;}
        const changed=await updateHandoff(stateFile,start.generation,s=>['opening','waiting-for-user'].includes(s.status)?{...s,pid:process.pid,workerStart:keeperStart,heartbeatAt:new Date().toISOString(),status:hits>=2?'completed':'waiting-for-user'}:null);
        if(!changed)break;
        if(!acknowledged){acknowledged=true;ready();}
        if(hits>=2)break;
      }catch(e){await updateHandoff(stateFile,start.generation,s=>['opening','waiting-for-user'].includes(s.status)?{...s,status:'attention-required',code:e.code||'KEEPER_FAILED'}:null);break;}
      await delay(3000);
    }
  }finally{await parkHandoff(stateFile,start,a,park);}
}
export async function finish(file,name,a,site) {
  if(!local(a.machine))return remote(a,['finish',name,'--site',site||a.primary]);
  const [key]=siteAt(a,site),stateFile=signInFile(file,name,a,key),before=fs.existsSync(stateFile)?read(stateFile):null,proof=await check(file,name,a,key);
  if(before){insist(before.contextId===proof.contextId,'HANDOFF_CONTEXT','The human tab belongs to another context');const result=await updateHandoff(stateFile,before.generation,s=>s.status==='cancelled'?null:{...s,status:'completed'});insist(result,'HANDOFF_CHANGED','The hand-off changed or was cancelled during finish');await parkHandoff(stateFile,before,a);}return proof;
}
export async function expireTunnel(stateFile,{start,delay=ms=>new Promise(r=>setTimeout(r,ms)),now=Date.now,ready=()=>{}}={}) {
  const state=read(stateFile);
  const forward=await (start||(await import('./tunnel.mjs')).ownForward)(state);
  try{
    atomicJSON(stateFile,{...state,status:'open'});ready();
    while(now()<state.expiresAt){try{if(read(stateFile).status==='closed')return;}catch{}await delay(Math.min(1000,state.expiresAt-now()));}
  }finally{await forward.stop();try{atomicJSON(stateFile,{...read(stateFile),status:'expired'});}catch{}}
}
async function freePort(){return new Promise((resolve,reject)=>{const s=net.createServer();s.once('error',reject);s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p));});});}
export async function open(file,name,a,site,{device='laptop',approve,ttl='900','inspect-only':inspectOnly=false}={}) {
  drivable(a);const [key,s]=siteAt(a,site);
  if(device==='phone'){
    insist(s.phone?.kind==='approve'&&approve===true,'LAPTOP_REQUIRED','Only an existing approve-on-phone prompt can be handed to a phone; passwords and QR require a laptop/second screen');
    return {account:name,site:key,status:'waiting-for-user',method:'approve-on-phone',note:'Approve the site prompt already on your phone; never give an agent its code. Then use finish.'};
  }
  insist(device==='laptop','DEVICE_UNKNOWN','Choose laptop or phone');
  await bridge(file,name,a);
  if(local(a.machine)&&inspectOnly){const inspect='chrome://inspect/#devices';await run(process.env.CHROME_OPEN_BIN||(process.platform==='darwin'?'open':'google-chrome'),process.platform==='darwin'?['-a','Google Chrome',inspect]:[inspect]);return {account:name,inspect,target:`localhost:${a.bridge.port}`,newSignInTab:false};}
  if(local(a.machine)){const result=await window(file,name,a,key),stateFile=signInFile(file,name,a,key);await stateLocked(stateFile,async()=>{const current=read(stateFile);if(current.generation===result.generation&&current.status==='waiting-for-user')await launch(file,name,'show');});return result;}
  const seconds=Number(ttl);insist(Number.isInteger(seconds)&&seconds>=60&&seconds<=3600,'TUNNEL_TTL','Tunnel lifetime must be 60–3600 seconds');
  const port=await freePort(),dir=path.join(HOME,'tunnels');privateDir(dir);
  const token=crypto.randomBytes(6).toString('hex'),control=path.join(dir,token+'.sock'),ssh=process.env.SSH_BIN||'ssh';
  const close=[ssh,'-S',control,'-O','exit','--',a.machine.ssh];
  const open=[ssh,'-M','-S',control,'-N','-T','-o','ControlPersist=no','-o','ForkAfterAuthentication=no','-o','BatchMode=yes','-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=15','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','-L',`127.0.0.1:${port}:127.0.0.1:${a.bridge.port}`,'--',a.machine.ssh];
  const stateFile=path.join(dir,token+'.json'),expiresAt=Date.now()+seconds*1000;
  atomicJSON(stateFile,{open,close,expiresAt,status:'opening'});
  try{
    await worker('tunnel',stateFile);
    const result=inspectOnly?{account:name,newSignInTab:false}:await remote(a,['window',name,'--site',key]);
    const inspect='chrome://inspect/#devices';await run(process.env.CHROME_OPEN_BIN||(process.platform==='darwin'?'open':'google-chrome'),process.platform==='darwin'?['-a','Google Chrome',inspect]:[inspect]);
    return {...result,inspect,target:`localhost:${port}`,expiresAt:new Date(expiresAt).toISOString(),closeTunnel:close,note:'Configure this localhost target, inspect the sign-in target; select popup targets too. Native passkey dialogs require another supported sign-in method. The tunnel expires automatically.'};
  }catch(e){atomicJSON(stateFile,{...read(stateFile),status:'closed'});throw e;}
}
export function readCommand(args,site){
  insist(args[0]==='browser','READ_ONLY_ENTRANCE','Use a supported read-only browser command');
  let i=1,session;
  while(args[i]?.startsWith('--')){
    if(args[i]==='--session'){insist(!session&&args[i+1]&&!args[i+1].startsWith('-'),'DRIVE_ARGS','Supply one task session');session=args[i+1];i+=2;}
    else if(args[i]==='--window'){insist(args[i+1]==='background','DRIVE_ARGS','Read tasks use background windows');i+=2;}
    else throw new Refusal('DRIVE_ARGS','Profile overrides and unknown options are not supported');
  }
  insist(session&&/^[a-zA-Z0-9][a-zA-Z0-9-]{0,62}$/.test(session)&&!session.startsWith('login-')&&!session.startsWith('check-'),'DRIVE_ARGS','Use a separate task session');
  const op=args[i++],rest=args.slice(i),arity={extract:0,state:0,find:1,get:1,open:1};
  insist(Object.hasOwn(arity,op)&&rest.length===arity[op]&&rest.every(v=>!v.startsWith('-')),'READ_ONLY_ENTRANCE','Supported reads: extract, state, find LOCATOR, get title, open HTTPS_URL');
  if(op==='get')insist(rest[0]==='title','DRIVE_ARGS','Only get title is supported here');
  if(op==='open'){let url;try{url=new URL(rest[0]);}catch{}insist(url?.protocol==='https:'&&!url.username&&!url.password&&url.origin===new URL(site.identity.url).origin&&!/logout|signout|delete|remove|submit|upload|follow|buy/i.test(url.pathname),'DRIVE_ARGS','Read navigation must stay on the verified site');}
  return ['browser','--session',session,'--window','background',op,...rest];
}
export async function drive(file,name,a,site,args,{root=HOME,check:prove=check,execute=oc}={}){
  try{return await driveSite(file,name,a,site,args,{root,prove,execute});}catch(e){throw lowerAssuranceError(a.sites[site||a.primary]?.identity,e);}
}
async function driveSite(file,name,a,site,args,{root,prove,execute}){
  drivable(a);const [key,s]=siteAt(a,site);insist(s.identity,'IDENTITY_UNCONFIGURED','Configure identity before driving');const command=readCommand(args,s);
  assertReadable(a,command[command.indexOf('--session')+1],root);
  if(!local(a.machine)){const proof=await remote(a,['drive',name,'--site',key,'--policy','private-pages-v1','--',...command]);insist(proof?.pagePolicy==='private-pages-v1'&&Object.hasOwn(proof,'result'),'PAGE_POLICY_MISMATCH','The holder does not prove private-page read protection; align plugin versions');return untrusted(proof.result,'remote-browser-page');}
  const proof=await prove(file,name,a,key);
  return stateLocked(bridgeOperation(a),async()=>{
    const session=command[command.indexOf('--session')+1],task=['browser','--session',session,'--window','background'],opening=command[5]==='open';
    const location=raw=>{let url;try{url=new URL(raw);}catch{}
    insist(url,'PAGE_LOCATION_UNKNOWN','Cannot establish the task page location; no content was read');
    insist(url.protocol==='https:'||url.href==='about:blank','PAGE_LOCATION_UNKNOWN','Unsupported page location; no content was read');
    if(url.hostname==='console.cloud.google.com'||url.hostname==='accounts.google.com'){protectSession(a,session,'private-google',root);throw new Refusal('SENSITIVE_SESSION','This Google control lease is private; no content was read');}
    insist(url.href==='about:blank'||url.origin===new URL(s.identity.url).origin,'PAGE_LOCATION_UNKNOWN','Task navigation left the verified site; no content was read');return url;};
    location(opening?command.at(-1):await execute(a,[...task,'get','url'],proof.contextId));
    if(opening){try{await execute(a,command,proof.contextId);}catch{throw new Refusal('PAGE_NAVIGATION_FAILED','Task navigation failed; page payload and upstream error withheld');}location(await execute(a,[...task,'get','url'],proof.contextId));}
    const page=await execute(a,[...task,'eval',expression({kind:'generic',url:s.identity.url,expected:s.identity.kind==='generic'?s.identity.expected:{}})],proof.contextId);
    if(s.identity.kind==='generic')judge(s.identity,page);else genericObservation(page,s.identity);
    if(opening)return untrusted({opened:true},'browser-navigation');
    return untrusted(await execute(a,command,proof.contextId),'browser-page');
  },180000);
}
export async function propose(file,name,a,site){
  const [key]=siteAt(a,site),proof=await check(file,name,a,key);
  return instructionProposal(name,key,proof,(await import('./accounts.mjs')).load(file).rulings);
}
export function instructionProposal(name,key,proof,rulings={}){
  const choice=rulings[`instructions.${name}.${key}`]?.value;
  if(choice==='no')return {account:name,site:key,suppressed:true,written:false};
  const prefix='Signed-in sites (use /sign-in):';
  const proposals=[path.join(os.homedir(),'.claude/CLAUDE.md'),path.join(os.homedir(),'.codex/AGENTS.md')].map(file=>{
    const lines=(fs.existsSync(file)?fs.readFileSync(file,'utf8'):'').split('\n').filter(l=>l.startsWith(prefix));insist(lines.length<=1,'INSTRUCTIONS_AMBIGUOUS','More than one sites line');
    const words=lines.length?lines[0].slice(prefix.length).split(',').map(v=>v.trim()).filter(Boolean):[];insist(words.every(v=>/^[a-z][a-z0-9-]*$/.test(v)),'INSTRUCTIONS_AMBIGUOUS','Sites line is not a list of words');
    return {file,before:lines[0]||null,after:`${prefix} ${[...new Set([...words,key])].join(', ')}`};
  });return {account:name,site:key,proof,needsUserOK:choice!=='yes',ruling:`instructions.${name}.${key}`,proposals,written:false};
}
