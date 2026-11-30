import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import { validate,load,create,permission,grant } from '../lib/accounts.mjs';
import { convert } from '../lib/migrate.mjs';import { machineId,local,read,locked,processStart,writeNew,atomicJSON,ROOT } from '../lib/core.mjs';
import { config,account,temp } from './support.mjs';
test('examples contain neutral placeholders and reject arbitrary readers',()=>{
  const data=read(path.join(ROOT,'accounts.example.json'));validate(data);assert.deepEqual(Object.keys(data.accounts),['example']);assert.equal(data.accounts.example.sites.example.signInUrl,'https://example.invalid/');
  const a=data.accounts.example;a.sites.example.identity.read={token:{global:'document.cookie'}};assert.throws(()=>validate(data),{code:'ACCOUNTS_FORMAT'});
});
test('stable machine routing ignores a changed hostname',t=>{const {a}=config(t);a.machine.host='changed-by-network';assert.equal(local(a.machine),true);a.machine.id='f'.repeat(64);assert.equal(local(a.machine),false);});
test('all five registry bridges convert with aliases, original profiles and driveBlocked',t=>{
  const dir=temp(t),registry={bridges:{'career-account':{purpose:'jobs',profileDir:'career',remoteDebuggingPort:19340},'video-account':{profileDir:'media',remoteDebuggingPort:19341},'photo-account':{profileDir:'public',remoteDebuggingPort:19342},'blocked-account':{profileDir:'personal',remoteDebuggingPort:19343,driveBlocked:true},'short-video':{profileDir:'video',remoteDebuggingPort:19344},_internal:{}}};
  const sites={'career-account':{sites:Object.fromEntries(Array.from({length:6},(_,n)=>['site-'+n,{signInUrl:'https://example.invalid/login',identityUrl:'https://example.invalid/account'}]))}};
  const data=convert(registry,dir,{aliases:{'career-account':'known'},sites,id:machineId(),cli:'/runtime/sign-in.mjs'});assert.equal(Object.keys(data.accounts).length,5);assert.equal(data.accounts['blocked-account'].bridge.driveBlocked,true);assert.deepEqual(data.accounts['career-account'].bridge.contextIds,['known']);assert.equal(Object.keys(data.accounts['career-account'].sites).length,6);
  for(const site of Object.values(data.accounts['career-account'].sites))assert.deepEqual(site.identity,{kind:'generic',url:'https://example.invalid/account',expected:{}});
  assert.deepEqual(data.accounts['video-account'].sites,{unconfigured:{signInUrl:'https://example.invalid/',identity:{kind:'generic',url:'https://example.invalid/',expected:{}}}});
  assert.equal(data.accounts['photo-account'].bridge.profileDir,path.join(dir,'public'));for(const a of Object.values(data.accounts))assert.deepEqual(a.permissions,[]);
});
test('loading removed kinds preserves URLs and clears facts and recording once, while Google Workspace stays intact',t=>{
  const f=config(t),removed=['handshake','youtube','linkedin','indeed','workday','meta','amazon-jobs','instagram','tiktok'];
  for(const kind of removed){
    const a=structuredClone(f.a),s=a.sites.portal;
    s.identity={kind,url:s.identity.url,expected:{profile:'https://example.invalid/profile',name:'Old identity',authenticated:true},recordedAt:'2026-11-01T00:00:00Z'};
    const original=structuredClone(s);atomicJSON(f.file,{version:1,accounts:{work:a}});
    const first=load(f.file),upgraded=first.accounts.work.sites.portal;
    assert.equal(upgraded.signInUrl,original.signInUrl);assert.deepEqual(upgraded.identity,{kind:'generic',url:original.identity.url,expected:{}});
    assert.deepEqual(validate(structuredClone(first)),first);assert.deepEqual(read(f.file).accounts.work.sites.portal,original);
    upgraded.identity.expected={marker:'Avery Example'};upgraded.identity.recordedAt='2026-11-02T00:00:00Z';atomicJSON(f.file,first);
    assert.deepEqual(load(f.file),first);
  }
  const a=structuredClone(f.a);a.sites.portal.identity={kind:'google',url:'https://myaccount.google.com/',expected:{name:'owner@example.invalid'},recordedAt:'2026-11-01T00:00:00Z'};
  const data={version:1,accounts:{work:a}};assert.deepEqual(validate(structuredClone(data)),data);
  a.sites.portal.identity.kind='unknown';assert.throws(()=>validate(data),{code:'ACCOUNTS_FORMAT'});
});
test('registry sites with removed kinds upgrade to generic, preserving URLs and discarding old expectations',t=>{
  const dir=temp(t),url='https://example.invalid/account',registry={bridges:{legacy:{profileDir:'original',remoteDebuggingPort:19340,primary:'portal',sites:{portal:{signInUrl:'https://example.invalid/login',identity:{kind:'linkedin',url,expected:{name:'Old identity'},recordedAt:'2026-11-01T00:00:00Z'}}}}}};
  const before=structuredClone(registry),data=convert(registry,dir,{id:machineId(),cli:'/runtime/sign-in.mjs',identities:{legacy:{portal:{name:'Discarded identity'}}}});
  assert.deepEqual(data.accounts.legacy.sites.portal,{signInUrl:'https://example.invalid/login',identity:{kind:'generic',url,expected:{}}});assert.deepEqual(registry,before);
  const overridden=convert(registry,dir,{id:machineId(),cli:'/runtime/sign-in.mjs',sites:{legacy:{sites:{portal:{signInUrl:'https://example.invalid/sign-in',identityUrl:url+'/new'}}}}});
  assert.equal(overridden.accounts.legacy.sites.portal.identity.url,url+'/new');assert.equal(overridden.accounts.legacy.sites.portal.signInUrl,'https://example.invalid/sign-in');
  registry.bridges.legacy.sites.portal.identity.url='https://other.example.invalid/account';assert.throws(()=>convert(registry,dir),{code:'ACCOUNTS_FORMAT'});
});
test('permission is advisory, omitted resource never matches, unknown identity is explicit',t=>{
  const {a}=config(t);a.permissions=[{site:'portal',action:'edit',resource:'profile',userWords:'Profile edits are fine',grantedAt:new Date().toISOString()}];
  assert.equal(permission(a,'portal','edit','profile').needsUserOK,false);assert.equal(permission(a,'portal','edit').needsUserOK,true);assert.equal(permission(a,'portal','upload','profile').needsUserOK,true);assert.equal(permission(a,'portal','read').advisory,true);
  a.sites.portal.identity.expected={};assert.equal(permission(a,'portal','read').identityReady,false);
});
test('create refuses self-issued grants, reused profiles, alias collisions and name mismatch',async t=>{
  const {dir,file,a}=config(t),b=account(dir,'fresh');b.bridge.port=19350;
  b.bridge.contextIds=[];
  b.permissions=[{site:'portal',action:'edit'}];await assert.rejects(create(file,'fresh',b),{code:'USER_GRANT_REQUIRED'});b.permissions=[];
  fs.mkdirSync(b.bridge.profileDir,{recursive:true});fs.writeFileSync(path.join(b.bridge.profileDir,'existing'),'private');await assert.rejects(create(file,'fresh',b),{code:'MIGRATION_REQUIRED'});fs.rmSync(b.bridge.profileDir,{recursive:true});
  await assert.rejects(create(file,'fresh',b,{execute:async()=>({stdout:JSON.stringify({profiles:[{alias:'fresh'}]})})}),{code:'ALIAS_COLLISION'});
  await create(file,'fresh',b,{execute:async()=>({stdout:JSON.stringify({profiles:[]})})});assert.ok(read(file).accounts.fresh);assert.equal(fs.statSync(file).mode&0o777,0o600);
  a.bridge.name='another';assert.throws(()=>validate({version:1,accounts:{work:a}}),{code:'ACCOUNTS_FORMAT'});
});
test('canonical profiles and cross-account aliases cannot collide',t=>{const {dir,a}=config(t),b=account(dir,'other');b.bridge.port++;b.bridge.profileDir=a.bridge.profileDir+'/../work';assert.throws(()=>validate({version:1,accounts:{work:a,other:b}}),{code:'ACCOUNTS_CONFLICT'});});
test('grant records the explicit human words after identity proof for the exact scope',async t=>{
  const {file}=config(t);let proven=false;const answers=['I allow only these profile edits','yes'];
  await grant(file,'work',{site:'portal',action:'edit',resource:'profile',prove:async()=>{proven=true;},ask:async()=>answers.shift()});
  assert.equal(proven,true);const [p]=read(file).accounts.work.permissions;assert.equal(p.userWords,'I allow only these profile edits');assert.equal(p.resource,'profile');assert.equal(p.grantedBy,undefined);
  await assert.rejects(grant(file,'work',{site:'portal',action:'edit',prove:async()=>{},ask:async()=>''}),{code:'GRANT_SCOPE'});
});
test('plugin locks recover only proven dead owners, preserve live/unknown locks, and release on failure',async t=>{
  const dir=temp(t),file=path.join(dir,'operation'),lock=file+'.lock';
  writeNew(lock,{machine:machineId(),pid:99999999,start:'dead',token:'old'});await locked(file,async()=>{});assert.equal(fs.existsSync(lock),false);
  writeNew(lock,{machine:machineId(),pid:process.pid,start:processStart(process.pid),token:'live'});await assert.rejects(locked(file,async()=>{}),{code:'BUSY'});fs.unlinkSync(lock);
  fs.writeFileSync(lock,'unrecognized');await assert.rejects(locked(file,async()=>{}),{code:'BUSY'});fs.unlinkSync(lock);
  await assert.rejects(locked(file,async()=>{throw Error('failed work');}),/failed work/);assert.equal(fs.existsSync(lock),false);
});
test('an agent-requested grant is approved with one click in a window, and a decline saves nothing',async t=>{
  const {approveOnScreen,grantMessage}=await import('../lib/approval.mjs');
  const msg=grantMessage({name:'example',site:'example',action:'fill',resource:'example.invalid/submit/',why:'Fill your submission\nfor review'});
  assert.match(msg,/fill in and click through forms on example\.invalid\/submit\//);assert.match(msg,/asks you first/);assert.doesNotMatch(msg,/Final Submit|Delete|license/i);assert.match(msg,/Fill your submission for review/);
  const calls=[];const say=out=>async(bin,args)=>{calls.push([bin,...args]);if(out instanceof Error)throw out;return {stdout:JSON.stringify({status:out==='timeout'?'timeout':out==="Don't allow\n"?'cancel':'accepted',choice:'allowed',values:[]})};};
  assert.equal(await approveOnScreen('t','m',{platform:'darwin',env:{},execute:say('Allow\n')}),'allow');
  assert.equal(calls[0][0],'osascript');assert.ok(calls[0].includes('m'),'the message travels as an argument, never inside the script');
  assert.equal(await approveOnScreen('t','m',{platform:'darwin',env:{},execute:say(Object.assign(new Error('x'),{stderr:'User canceled. (-128)'}))}),'no');
  assert.equal(await approveOnScreen('t','m',{platform:'darwin',env:{},execute:say('timeout')}),'no-answer');
  assert.equal(await approveOnScreen('t','m',{platform:'darwin',env:{},execute:say("Don't allow\n")}),'no');
  assert.match(calls[0][2],/openedAt < 1\.5/,'fast default-button answers are refused');
  await assert.rejects(approveOnScreen('t','m',{platform:'linux',env:{}}),{code:'APPROVAL_WINDOW_UNAVAILABLE'});
});
test('an agent asks before anything final in the same one-click window; the answer is never saved',async t=>{
  const {askMessage}=await import('../lib/approval.mjs');
  const msg=askMessage({name:'example',why:'Press   Submit on the\nreview form'});assert.match(msg,/"example" sign-in/);assert.match(msg,/Press Submit on the review form/);assert.match(msg,/this once/);
  const f=config(t),{execFile}=await import('node:child_process'),{promisify}=await import('node:util'),before=fs.readFileSync(f.file,'utf8');
  const ask=args=>promisify(execFile)(process.execPath,[path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',f.file,...args],{env:{...process.env,SIGN_IN_NO_WINDOW:'1'}}).catch(e=>JSON.parse(e.stderr));
  assert.equal((await ask(['ask','work'])).code,'USAGE');
  assert.equal((await ask(['ask','work','--why','Submit the form'])).code,'APPROVAL_WINDOW_UNAVAILABLE');
  assert.equal(fs.readFileSync(f.file,'utf8'),before);
});
