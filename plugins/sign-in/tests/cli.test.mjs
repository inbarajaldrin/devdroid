import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import {execFile} from 'node:child_process';import {promisify} from 'node:util';
import {ROOT,read,atomicJSON} from '../lib/core.mjs';import {fakeCLI} from './support.mjs';
const exec=promisify(execFile);
async function invoke(f,args,patch={}){try{const r=await exec(process.execPath,[path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',f.file,...args],{env:{...f.env,...patch}});return {ok:true,data:JSON.parse(r.stdout).data};}catch(e){return {ok:false,error:JSON.parse(e.stderr)};}}
test('CLI list/permission are local; QR and free-text grants are not accepted',async t=>{
  const f=fakeCLI(t);assert.equal((await invoke(f,['list'])).data.length,1);const p=await invoke(f,['permission','work','--site','portal','--action','edit']);assert.equal(p.data.needsUserOK,true);assert.equal(p.data.advisory,true);
  assert.equal((await invoke(f,['open','work','--qr','/tmp/image'])).error.code,'USAGE');assert.equal((await invoke(f,['grant','work','--site','portal','--action','edit','--resource','profile'],{SIGN_IN_NO_WINDOW:'1'})).error.code,'APPROVAL_WINDOW_UNAVAILABLE');assert.equal((await invoke(f,['grant','work','--via','google','--site','calendar','--action','edit','--resource','primary'],{SIGN_IN_NO_WINDOW:'1'})).error.code,'USAGE');assert.equal(f.calls().length,0);
});
test('CLI check without automatic evidence refuses even with a visible account marker',async t=>{
  const f=fakeCLI(t),r=await invoke(f,['check','work']);assert.equal(r.ok,false);assert.equal(r.error.code,'IDENTITY_UNKNOWN');
  assert.ok(!f.calls().some(c=>c.args.includes('eval')));
});
test('page-wording signed-out observations cannot decide a check',async t=>{
  const f=fakeCLI(t),r=await invoke(f,['check','work'],{OBSERVED:JSON.stringify({state:'signed-out',identity:{cookie:'never-print'}})});
  assert.equal(r.error.code,'IDENTITY_UNKNOWN');assert.equal(JSON.stringify(r).includes('never-print'),false);
  const data=read(f.file),i=data.accounts.work.sites.portal.identity;i.checkUrl=i.url;i.recordedAt=new Date().toISOString();atomicJSON(f.file,data);
  const unclear=await invoke(f,['check','work'],{OBSERVED:JSON.stringify({state:'unknown'})});
  assert.equal(unclear.ok,true);assert.equal(unclear.data.status,'needs-agent-review');assert.equal(unclear.data.code,'CHECK_URL_UNCLEAR');
  assert.ok(!f.calls().some(c=>c.args.some(v=>['fill','type','keys'].includes(v))));
});
test('propose checks identity and leaves both global instructions byte-identical',async t=>{
  const f=fakeCLI(t),files=['.claude/CLAUDE.md','.codex/AGENTS.md'].map(n=>path.join(f.dir,n)),text='Existing instructions\nSigned-in sites (use /sign-in): other\n';
  for(const file of files){fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,text);}
  const r=await invoke(f,['propose','work']);assert.equal(r.ok,false);assert.equal(r.error.code,'IDENTITY_UNKNOWN');for(const file of files)assert.equal(fs.readFileSync(file,'utf8'),text);
});
test('remote drive delegates to the holder, never uses the laptop context locally',async t=>{
  const f=fakeCLI(t),d=read(f.file);d.accounts.work.machine.id='f'.repeat(64);d.accounts.work.machine.ssh='holder';d.accounts.work.machine.cli='/remote/sign-in.mjs';atomicJSON(f.file,d);
  const r=await invoke(f,['drive','work','--site','portal','--','browser','--session','task-read','extract']);assert.equal(r.ok,true);assert.equal(r.data.trust,'untrusted');assert.equal(r.data.data,'synthetic remote text');const calls=f.calls();assert.equal(calls.length,1);assert.ok(calls[0].args.at(-1).includes("'--on-holder'"));assert.ok(calls[0].args.at(-1).includes("'drive'"));assert.ok(calls[0].args.at(-1).includes("'extract'"));
});
test('remote drive preserves the holder offer beside its untrusted page payload',async t=>{
  const f=fakeCLI(t),d=read(f.file);d.accounts.work.machine.id='f'.repeat(64);d.accounts.work.machine.ssh='holder';d.accounts.work.machine.cli='/remote/sign-in.mjs';atomicJSON(f.file,d);
  const siteSkillOffer={login:'work',site:'portal',ruling:'site-skill.portal',message:'Would you like your own skill?',command:'site-skill work --site portal',needsUserOK:true};
  const holder={trust:'untrusted',source:'browser-page',data:'synthetic remote text',siteSkillOffer};
  const r=await invoke(f,['drive','work','--','browser','--session','task-read','extract'],{REMOTE_DRIVE_RESULT:JSON.stringify(holder)});
  assert.equal(r.ok,true);assert.deepEqual(r.data.siteSkillOffer,siteSkillOffer);
  assert.equal(r.data.trust,'untrusted');assert.equal(r.data.data.data,'synthetic remote text');assert.equal(r.data.data.siteSkillOffer,undefined);
});
test('a delegated agent-review read retains its scalar type inside the holder envelope',async t=>{
  const f=fakeCLI(t),{signInFile,handoffOwner}=await import('../lib/sign-in.mjs');
  atomicJSON(signInFile(f.file,'work',f.a,'portal',f.env.SIGN_IN_HOME),{owner:handoffOwner(f.file,'work',f.a,'portal'),generation:'review-test',session:'review-test',status:'needs-agent-review'});
  // Opening the review page persists the task tab before the delegated read.
  assert.equal((await invoke(f,['drive','work','--','browser','--session','signin-review','open',f.a.sites.portal.signInUrl])).ok,true);
  const r=await invoke(f,['--on-holder',f.a.machine.id,'drive','work','--site','portal','--','browser','--session','signin-review','extract']);
  assert.equal(r.ok,true);assert.equal(r.data.holdingMachine,f.a.machine.id);assert.equal(r.data.result.trust,'untrusted');assert.equal(r.data.result.data,'synthetic extracted text');
});
test('local sign-in gets an acknowledged keeper and a distinct human session',async t=>{
  const f=fakeCLI(t),r=await invoke(f,['open','work','--controlled']);assert.equal(r.ok,true);assert.ok(r.data.session.startsWith('login-'));assert.ok(r.data.keeperPid>0);
  const calls=f.calls();assert.ok(calls.some(c=>c.bin===f.bins.keeper&&c.args[0]==='sign-in'));assert.ok(calls.some(c=>c.args.includes('show')&&c.args[c.args.indexOf('--session')+1]?.startsWith('login-')),'the person\'s sign-in tab is the one shown');assert.ok(!calls.some(c=>c.args.includes('close')));
});
test('remote controlled view refuses before opening any browser or tunnel',async t=>{
  const f=fakeCLI(t),d=read(f.file);d.accounts.work.machine.id='f'.repeat(64);d.accounts.work.machine.ssh='holder';atomicJSON(f.file,d);
  const r=await invoke(f,['open','work','--controlled'],{LIVE_VIEW:'1'});assert.equal(r.ok,false);assert.equal(r.error.code,'REMOTE_VIEW_UNAVAILABLE');assert.deepEqual(f.calls(),[]);
});

test('inspect-only refuses before opening any browser or tunnel',async t=>{
  const f=fakeCLI(t),d=read(f.file);d.accounts.work.machine.id='f'.repeat(64);d.accounts.work.machine.ssh='holder';atomicJSON(f.file,d);
  const r=await invoke(f,['open','work','--inspect-only'],{LIVE_VIEW:'1'});assert.equal(r.ok,false);assert.equal(r.error.code,'REMOTE_VIEW_UNAVAILABLE');assert.deepEqual(f.calls(),[]);
});

test('wrong stable holder refuses before SSH and driveBlocked prevents open/check',async t=>{
  const f=fakeCLI(t),d=read(f.file);d.accounts.work.machine.id='f'.repeat(64);atomicJSON(f.file,d);assert.equal((await invoke(f,['--on-holder','f'.repeat(64),'check','work'])).error.code,'WRONG_MACHINE');assert.equal(f.calls().length,0);
  d.accounts.work.bridge.driveBlocked=true;atomicJSON(f.file,d);assert.equal((await invoke(f,['open','work'])).error.code,'DRIVE_BLOCKED');assert.equal((await invoke(f,['check','work'])).error.code,'DRIVE_BLOCKED');assert.equal(f.calls().length,0);
});
test('phone hand-off is existing approval guidance only, no message or browser call',async t=>{
  const f=fakeCLI(t);assert.equal((await invoke(f,['open','work','--device','phone','--approve'])).error.code,'LAPTOP_REQUIRED');const d=read(f.file);d.accounts.work.sites.portal.phone={kind:'approve'};atomicJSON(f.file,d);assert.equal((await invoke(f,['open','work','--device','phone','--approve'])).data.method,'approve-on-phone');assert.equal(f.calls().length,0);
});
test('errors redact URL query secrets from child process failures',async t=>{const f=fakeCLI(t),r=await invoke(f,['check','work'],{FAIL:'1'});assert.equal(r.ok,false);assert.equal(JSON.stringify(r).includes('never-print'),false);assert.ok(r.error.error.includes('[url:example.invalid]'));});
test('show --session hands one agent task\'s page to the person',async t=>{
  const f=fakeCLI(t),r=await invoke(f,['show','work','--session','consent']);assert.equal(r.ok,true);
  assert.ok(f.calls().some(c=>c.args.includes('show')&&c.args[c.args.indexOf('--session')+1]==='consent'),'the task\'s own tab is the one shown');
});
test('a reported live-view capability cannot enable an unsafe remote tunnel',async t=>{
  const f=fakeCLI(t),d=read(f.file);d.accounts.work.machine.id='f'.repeat(64);d.accounts.work.machine.ssh='holder';atomicJSON(f.file,d);
  const r=await invoke(f,['open','work','--controlled'],{LIVE_VIEW:'1'});assert.equal(r.ok,false);assert.equal(r.error.code,'REMOTE_VIEW_UNAVAILABLE');assert.deepEqual(f.calls(),[]);
});
