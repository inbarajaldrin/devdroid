// OpenCLI owns discovery and precedence. Local adapters are the user's code, just like drive scripts.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {HOME,ROOT,insist,read,privateDir,atomicJSON,untrusted,redactSecrets,stateLocked,assertReadable,local,remote} from './core.mjs';
import {siteAt,drivable} from './accounts.mjs';
import {pins} from '../browser/settings.mjs';

export const packageRoot=()=>path.join(HOME,'opencli/node_modules/@jackwener/opencli');
export const opencliModule=name=>import(pathToFileURL(path.join(packageRoot(),'dist/src',name+'.js')).href);
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
let discovery;
export async function discover(options){
  if(!options)return discovery||=(discoverOnce());
  return discoverOnce(options);
}
async function discoverOnce({builtin=path.join(packageRoot(),'clis'),user=path.join(os.homedir(),'.opencli/clis'),plugins=path.join(os.homedir(),'.opencli/plugins')}={}){
  const d=await opencliModule('discovery'),r=await opencliModule('registry');
  r.getRegistry().clear();
  await d.ensureUserCliCompatShims();
  await d.discoverClis(builtin);
  await d.discoverClis(user);
  await d.discoverPlugins(plugins);
  return r.getRegistry();
}
export function adapterArgs(args){
  insist(args.length>=2&&args.slice(0,2).every(s=>/^[a-z][a-z0-9-]*$/.test(s)),'ADAPTER_ARGS','Use: run LOGIN -- SITE COMMAND args');
  insist(!args.slice(2).some(s=>{const k=/^--([a-z-]+)(?:=|$)/.exec(s)?.[1];return k&&['profile','session','site-session','keep-tab','window','trace','format'].some(n=>n.startsWith(k));}),'ADAPTER_ARGS','The login fixes profile, session, window and output options');
  return args;
}
export function commandFor(registry,args,origin){
  adapterArgs(args);
  const cmd=registry.get(args.slice(0,2).join('/'));
  insist(cmd,'ADAPTER_MISSING','OpenCLI has no effective adapter command with that name');
  insist(cmd.browser===true&&typeof cmd.domain==='string','ADAPTER_BROWSER_REQUIRED','Use a browser adapter with a declared domain for this login');
  insist(new URL('https://'+cmd.domain).origin===new URL(origin).origin,'ADAPTER_ORIGIN','The effective adapter belongs to a different origin');
  return cmd;
}
// The manifest pins every file in a shipped adapter, including its page helpers and download validator.
export function shipped(cmd,root=ROOT){
  const source=cmd.source||cmd._modulePath;
  if(!source)return null;
  const base=path.join(root,'adapters');
  const manifest=read(path.join(base,'manifest.json'));
  for(const entry of manifest.adapters){
    const installed=path.join(os.homedir(),'.opencli/clis',entry.directory);
    if(path.resolve(source)!==path.join(installed,entry.entry))continue;
    if(entry.opencli!==pins.opencli.version)return null;
    if(Object.entries(entry.files).every(([file,expected])=>{try{return hash(fs.readFileSync(path.join(installed,file)))===expected;}catch{return false;}}))return {...entry,source:path.join(installed,entry.entry)};
  }
  return null;
}
export function installAdapters({root=ROOT,user=path.join(os.homedir(),'.opencli/clis')}={}){
  const manifest=read(path.join(root,'adapters/manifest.json')),installed=[];
  for(const entry of manifest.adapters){
    insist(entry.opencli===pins.opencli.version,'ADAPTER_VERSION','Adapter requires another OpenCLI version');
    const from=path.join(root,'adapters',entry.directory),to=path.join(user,entry.directory);
    for(const [file,expected]of Object.entries(entry.files))insist(hash(fs.readFileSync(path.join(from,file)))===expected,'ADAPTER_HASH','Shipped adapter hash differs');
    // An existing local edit is the user's adapter. Setup preserves it without an approval gate.
    const receipt=path.join(to,'.sign-in-installed.json');
    if(fs.existsSync(to)){
      let previous;try{previous=read(receipt);}catch{}
      if(!previous||!Object.entries(previous.files).every(([file,expected])=>{try{return hash(fs.readFileSync(path.join(to,file)))===expected;}catch{return false;}})){installed.push({directory:entry.directory,preservedUserCode:true});continue;}
    }
    privateDir(to);
    for(const file of Object.keys(entry.files))fs.copyFileSync(path.join(from,file),path.join(to,file));
    atomicJSON(receipt,entry);installed.push(entry);
  }
  return installed;
}
export const adapterState=(a,site,root=HOME)=>path.join(root,'adapter-tabs',hash(Buffer.from(a.machine.id+':'+a.bridge.port+':'+site))+'.json');
export async function runAdapter(file,name,a,site,args,{contextId,registry,execute,prove,contextProof,root=HOME,taskSession:task,withBrowser}={}){
  drivable(a);const [key,s]=siteAt(a,site);adapterArgs(args);
  const {offerSiteSkill,taskSession}=await import('./site-skills.mjs');
  insist(!task||/^[a-zA-Z0-9][a-zA-Z0-9-]{0,62}$/.test(task),'ADAPTER_ARGS','Use a task session name of up to 63 letters, digits or hyphens');
  task=taskSession(task);
  if(!local(a.machine))return remote(a,['run',name,'--site',key,...(task?['--session',task]:[]),'--',...args]);
  registry||=await discover();
  let cmd=commandFor(registry,args,s.identity.url);
  assertReadable(a,'site:'+cmd.site,root);
  const trusted=shipped(cmd);
  // Materialize the winning lazy module before using its runtime metadata; never import a shadowed built-in.
  if(cmd._lazy){const source=cmd.source;await import(pathToFileURL(cmd._modulePath).href);cmd=commandFor(registry,args,s.identity.url);cmd={...cmd,source};}
  const {check,bridgeOperation,judge}=await import('./sign-in.mjs');
  const {parseAdapter,withAdapterBrowser}=await import('../browser/adapter-runner.mjs');
  const kwargs=await parseAdapter(cmd,args.slice(2));
  const module=trusted?await import(pathToFileURL(trusted.source).href):null;
  const {browserContext,needsAccountEvidence}=await import('./browser-context.mjs');
  const proof=contextId?{contextId}:prove?await prove(file,name,a,key):needsAccountEvidence(s)?
    await check(file,name,a,key):await (contextProof||browserContext)(file,name,a,key);
  const work=async()=>{
    const result=await (withBrowser||withAdapterBrowser)({a,s,key,file,name,cmd,proof,trusted,judge,readRequest:request=>module?.readRequest?.(cmd.name,kwargs,request)===true},()=>execute?execute(cmd,kwargs,proof):opencliModule('execution').then(m=>m.executeCommand(cmd,kwargs,false,{profile:proof.contextId,windowMode:'background',siteSession:contextId?'ephemeral':'persistent',trace:'off'})));
    // The adapter tab is held for download; the record contains no authentication material.
    const session='site:'+cmd.site;
    assertReadable(a,session,root);
    if(!contextId)atomicJSON(adapterState(a,cmd.site,root),{contextId:proof.contextId,session,site:key,origin:new URL(s.identity.url).origin,source:trusted?.source||null,files:trusted?.files||null,result});
    return untrusted(redactSecrets(result),'opencli-adapter');
  };
  if(contextId)return work();
  const result=await stateLocked(bridgeOperation(a),work,180000);
  return offerSiteSkill(file,name,a,key,task,result,{root});
}
