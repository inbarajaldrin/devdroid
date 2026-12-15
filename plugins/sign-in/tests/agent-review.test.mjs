import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {config,plainKeeper} from './support.mjs';
import {main} from '../scripts/sign-in.mjs';
import {agentLook,check,drive,enroll,finish,judge,signInFile,handoffOwner} from '../lib/sign-in.mjs';
import {migrateLegacyLabels,setup} from '../lib/setup.mjs';
import {account,layer} from './support.mjs';
import {atomicJSON,read} from '../lib/core.mjs';
import {fileCookies} from '../lib/cookies.mjs';

function fixture(t){
  const f=config(t);f.a.sites.portal.identity={kind:'generic',url:'https://portal.example.invalid/',expected:{}};
  atomicJSON(f.file,{version:1,accounts:{work:f.a}});
  atomicJSON(signInFile(f.file,'work',f.a,'portal'),{owner:handoffOwner(f.file,'work',f.a,'portal'),generation:'test',status:'attention-required',method:'plain-chrome',cookiesBefore:[]});
  let url=f.a.sites.portal.identity.url,page={state:'ready',identity:{},page:{title:'Home',candidates:['Account']}};
  const calls=[],execute=async(a,args)=>{
    calls.push(args);
    if(args[5]==='open'){url=args.at(-1);return {};}
    if(args[5]==='get'&&args.at(-1)==='url')return url;
    if(args[5]==='eval')return page;
    if(args[5]==='extract')return 'Signed-in account home. Sign up to deliver.';
    return {};
  };
  return {...f,calls,execute,proof:async()=>({contextId:'review-context'}),page:p=>{page=p;}};
}
test('Done with no automatic evidence requests the agent look and carries executable review commands',async t=>{
  const f=fixture(t);let alive=false,terminated=false;
  const keeper=plainKeeper({preflight:async()=>{},pid:async()=>null,binary:async()=>'/fake/chrome',guard:{snapshot:()=>null,lost:()=>null,discard:()=>{}},readCookies:()=>[],launch:async()=>{alive=true;return 999999;},window:async()=>null,raise:async()=>{},ask:async()=>'done',alive:()=>alive,kill:(pid,signal)=>{assert.equal(signal,'SIGTERM');alive=false;terminated=true;},
    check:()=>check(f.file,'work',f.a,'portal',{guard:async()=>{},verify:f.proof,whoami:async()=>null,execute:f.execute}),enroll:()=>assert.fail('the agent has not inspected yet')});
  await main(['--accounts',f.file,'open','work'],{plain:keeper.deps});const r=await keeper.finished;
  assert.equal(terminated,true);assert.equal(r.status,'needs-agent-review');assert.equal(r.url,f.a.sites.portal.identity.url);
  assert.deepEqual(r.commands.read,['--accounts',f.file,'drive','work','--site','portal','--','browser','--session','signin-review','extract']);
  assert.equal(r.close.waited,false);assert.ok(!f.calls.some(c=>c.includes('eval')));
  assert.equal((await finish(f.file,'work',f.a,'portal',{check:async()=>{throw Object.assign(Error('unknown'),{code:'IDENTITY_UNKNOWN'});}})).status,'needs-agent-review');
});
test('agent review reads an uncertain page, enrolls its account label and completes without guessing cookies',async t=>{
  const f=fixture(t);await agentLook(f.file,'work',f.a,'portal');
  const deps={check:f.proof,execute:f.execute,care:async()=>null};
  const go=(...args)=>drive(f.file,'work',f.a,'portal',['browser','--session','signin-review',...args],deps);
  await go('open','https://portal.example.invalid/account?tracking=discard');
  assert.match((await go('extract')).data,/Sign up to deliver/);
  await assert.rejects(go('click','Submit'),{code:'SIGNIN_REVIEW_READ_ONLY'});
  const r=await enroll(f.file,'work','portal',{session:'signin-review',verify:f.proof,execute:f.execute});
  assert.equal(r.status,'signed-in');assert.equal(r.cookieLearning.count,0);assert.match(r.cookieLearning.note,/none recorded/);
  const saved=read(f.file).accounts.work.sites.portal.identity;
  assert.equal(saved.url,'https://portal.example.invalid/account');assert.equal(saved.expected.marker,'Account');assert.equal(saved.signInCookies,undefined);
  await go('close');assert.equal(read(signInFile(f.file,'work',f.a,'portal')).status,'completed');
  const automatic=await check(f.file,'work',read(f.file).accounts.work,'portal',{guard:async()=>{},verify:f.proof,whoami:async()=>null,execute:f.execute,delay:async()=>{}});
  assert.equal(saved.checkUrl,saved.url);assert.equal(automatic.evidence,'confirmed check URL');
});
test('already signed-in profiles can enroll independently confirmed cookie names, without reading values',async t=>{
  const f=fixture(t),cookieFile=path.join(f.a.bridge.profileDir,'Default/Cookies');fs.mkdirSync(path.dirname(cookieFile),{recursive:true});
  const {DatabaseSync}=process.getBuiltinModule('node:sqlite'),db=new DatabaseSync(cookieFile);
  db.exec('create table cookies(host_key text,name text,expires_utc integer,creation_utc integer,is_persistent integer,is_httponly integer)');
  db.prepare('insert into cookies values(?,?,?,?,?,?)').run('portal.example.invalid','auth',Math.round((Date.now()-Date.UTC(1601,0,1)+864000000)*1000),Math.round((Date.now()-Date.UTC(1601,0,1))*1000),1,1);db.close();
  const before=fileCookies(f.a.bridge.profileDir,f.a.sites.portal.identity.url);
  atomicJSON(signInFile(f.file,'work',f.a,'portal'),{...read(signInFile(f.file,'work',f.a,'portal')),cookiesBefore:before});
  await agentLook(f.file,'work',f.a,'portal');
  const names=[{host:'portal.example.invalid',name:'auth'}];
  const r=await enroll(f.file,'work','portal',{session:'signin-review',cookieNames:names,verify:f.proof,execute:f.execute});
  assert.equal(r.cookieLearning.count,1);assert.deepEqual(read(f.file).accounts.work.sites.portal.identity.signInCookies,names);
  assert.ok(before.every(c=>!Object.hasOwn(c,'value')));
});
test('agent review blocks challenges and origin changes, and never invents an unexposed account label',async t=>{
  const f=fixture(t);await agentLook(f.file,'work',f.a,'portal');
  const go=(...args)=>drive(f.file,'work',f.a,'portal',['browser','--session','signin-review',...args],{check:f.proof,execute:f.execute,care:async()=>null});
  await assert.rejects(go('open','https://other.example.invalid/'),{code:'DRIVE_ARGS'});
  f.page({state:'blocked',identity:{},reason:'visible password or verification input'});await assert.rejects(go('extract'),e=>e.code==='BLOCKED'&&e.detail?.reason==='visible password or verification input');
  f.page({state:'ready',identity:{},page:{title:'Home',candidates:[]}});
  const confirmed=await enroll(f.file,'work','portal',{session:'signin-review',verify:f.proof,execute:f.execute});
  assert.equal(confirmed.status,'signed-in');assert.equal(confirmed.cookieLearning.count,0);assert.deepEqual(read(f.file).accounts.work.sites.portal.identity.expected,{});
});
test('review enrollment cannot silently replace a known account with a different visible label',async t=>{
  const f=fixture(t),data=read(f.file);data.accounts.work.sites.portal.identity.expected={marker:'Avery Example'};data.accounts.work.sites.portal.identity.expectedConfirmed=true;atomicJSON(f.file,data);
  await agentLook(f.file,'work',data.accounts.work,'portal');f.page({state:'ready',identity:{},page:{title:'Account home',candidates:['Morgan Example']}});
  await assert.rejects(enroll(f.file,'work','portal',{session:'signin-review',verify:f.proof,execute:f.execute}),{code:'IDENTITY_MISMATCH'});
  assert.equal(read(f.file).accounts.work.sites.portal.identity.expected.marker,'Avery Example');
});

test('setup archives pre-review labels idempotently and preserves confirmed evidence',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);
  const data=read(f.file),legacy={spotify:'Now playing view',yc:'Account Settings',overleaf:'Account and help',arxiv:'Submit Donate Account','youtube-premium':'Account menu'};
  for(const [name,marker]of Object.entries(legacy)){
    const a=account(f.dir,name);a.sites.portal.identity={kind:'generic',url:'https://portal.example.invalid/',expected:{marker},recordedAt:'2026-11-15T00:00:00.000Z'};data.accounts[name]=a;
  }
  data.accounts.spotify.sites.portal.identity.signInCookies=[{host:'portal.example.invalid',name:'confirmed-auth'}];
  const url=account(f.dir,'reviewed');url.sites.portal.identity={kind:'generic',url:'https://portal.example.invalid/account',expected:{marker:'Account: Avery'},recordedAt:'2026-12-01T00:00:00.000Z',checkUrl:'https://portal.example.invalid/account'};data.accounts.reviewed=url;
  const google=account(f.dir,'google');google.sites.portal.identity={kind:'google',url:'https://myaccount.google.com/',expected:{name:'avery@example.invalid'},recordedAt:'2026-11-15T00:00:00.000Z'};data.accounts.google=google;
  atomicJSON(f.file,data);await setup(f.file,null,f.deps);
  const saved=read(f.file);
  for(const [name,marker]of Object.entries(legacy)){
    const i=saved.accounts[name].sites.portal.identity;
    assert.deepEqual(i.expected,{});assert.deepEqual(i.expectedLegacy,{marker});assert.equal(i.expectedLegacySource,'pre-agent-review');assert.equal(i.recordedAt,'2026-11-15T00:00:00.000Z');
  }
  assert.deepEqual(saved.accounts.work,data.accounts.work);assert.deepEqual(saved.accounts.reviewed,data.accounts.reviewed);assert.deepEqual(saved.accounts.google,data.accounts.google);
  assert.deepEqual(saved.accounts.spotify.sites.portal.identity.signInCookies,data.accounts.spotify.sites.portal.identity.signInCookies);
  const bytes=fs.readFileSync(f.file,'utf8');await setup(f.file,null,f.deps);assert.equal(fs.readFileSync(f.file,'utf8'),bytes);
});

test('legacy labels cannot decide status or block review, and review replaces them',async t=>{
  for(const migrated of [false,true]){
    const f=fixture(t),data=read(f.file);
    const i=data.accounts.work.sites.portal.identity={kind:'generic',url:'https://portal.example.invalid/',expected:{marker:'Now playing view'},recordedAt:'2026-11-15T00:00:00.000Z'};
    atomicJSON(f.file,data);if(migrated)await migrateLegacyLabels(f.file);
    f.a=read(f.file).accounts.work;
    for(const marker of ['Now playing view','Account: Avery']){
      const observed={state:'ready',identity:{marker},page:{title:'Liked Songs',candidates:[marker]}};
      assert.throws(()=>judge(i,observed),{code:'IDENTITY_ENROLLMENT_REQUIRED'});
      f.page(observed);
      await assert.rejects(check(f.file,'work',f.a,'portal',{guard:async()=>{},verify:f.proof,whoami:async()=>null,execute:f.execute}),{code:'IDENTITY_UNKNOWN'});
    }
    const review=await finish(f.file,'work',f.a,'portal',{check:async()=>{throw Object.assign(Error('unknown'),{code:'IDENTITY_UNKNOWN'});}});
    assert.equal(review.status,'needs-agent-review');
    f.page({state:'ready',identity:{},page:{title:'Liked Songs',candidates:['Account: Avery']}});
    const learned=structuredClone(f.a);learned.sites.portal.identity.signInCookies=[{host:'portal.example.invalid',name:'auth'}];
    const proof=await check(f.file,'work',learned,'portal',{guard:async()=>{},verify:f.proof,cookies:async()=>'present',execute:f.execute,delay:async()=>{}});
    assert.equal(proof.status,'signed-in');assert.equal(proof.evidence,'sign-in cookies');
    // This fake page represents a site-protected library; the test exercises the documented commands.
    const go=(...args)=>drive(f.file,'work',f.a,'portal',['browser','--session','signin-review',...args],{check:f.proof,execute:f.execute,care:async()=>null});
    try{
      await go('open','https://portal.example.invalid/collection/tracks');await go('extract');
      await enroll(f.file,'work','portal',{session:'signin-review',verify:f.proof,execute:f.execute});
      const saved=read(f.file).accounts.work.sites.portal.identity;
      assert.deepEqual(saved.expected,{marker:'Account: Avery'});assert.equal(saved.expectedConfirmed,true);
      assert.equal(saved.checkUrl,'https://portal.example.invalid/collection/tracks');assert.equal(saved.expectedLegacy,undefined);assert.equal(saved.expectedLegacySource,undefined);
      await migrateLegacyLabels(f.file);assert.deepEqual(read(f.file).accounts.work.sites.portal.identity,saved);
      await enroll(f.file,'work','portal',{check:async()=>({identity:{},page:{candidates:[]}})});
      const unreviewed=read(f.file).accounts.work.sites.portal.identity;
      assert.equal(unreviewed.expectedConfirmed,false);
      assert.throws(()=>judge(unreviewed,{state:'ready',identity:{},page:{candidates:[]}}),{code:'IDENTITY_ENROLLMENT_REQUIRED'});
    }finally{await go('close');}
  }
});

test('review inventory counts only logins without automatic evidence',async t=>{
  const f=fixture(t),data=read(f.file);
  for(const name of ['cookies','adapter','url','google','label','ordinary']){
    const a=account(f.dir,name);a.sites.portal.identity={kind:'generic',url:`https://${name}.invalid/`,expected:{}};a.sites.portal.signInUrl=a.sites.portal.identity.url;data.accounts[name]=a;
  }
  data.accounts.cookies.sites.portal.identity.signInCookies=[{host:'cookies.invalid',name:'auth'}];
  data.accounts.url.sites.portal.identity.checkUrl='https://url.invalid/account';data.accounts.url.sites.portal.identity.recordedAt='2026-12-01T00:00:00.000Z';
  data.accounts.google.sites.portal.identity={kind:'google',url:'https://myaccount.google.com/',expected:{name:'avery@example.invalid'}};
  data.accounts.label.sites.portal.identity.expected={marker:'Account: Avery'};data.accounts.label.sites.portal.identity.expectedConfirmed=true;
  data.accounts.ordinary.sites.portal.identity.expected={marker:'Account Settings'};data.accounts.ordinary.sites.portal.identity.recordedAt='2026-11-15T00:00:00.000Z';
  atomicJSON(f.file,data);
  const registry=new Map([['adapter/whoami',{site:'adapter',name:'whoami',domain:'adapter.invalid',access:'read',browser:true}]]);
  assert.deepEqual(await main(['--accounts',f.file,'review-needed'],{reviewNeeded:{registry}}),{count:3,logins:[{account:'work',sites:['portal']},{account:'label',sites:['portal']},{account:'ordinary',sites:['portal']}]});
  assert.deepEqual(f.calls,[]);
});

test('review enroll upgrades a generic Google site using the email on Google own account page',async t=>{
  const f=fixture(t);f.a.primary='google';f.a.sites={google:{signInUrl:'https://console.cloud.google.com/welcome',identity:{kind:'generic',url:'https://console.cloud.google.com/welcome',expected:{}}}};
  atomicJSON(f.file,{version:1,accounts:{work:f.a}});await agentLook(f.file,'work',f.a,'google');
  const execute=async(a,args)=>args[5]==='get'?'https://myaccount.google.com/':{state:'ready',identity:{name:'avery@example.invalid'},page:{title:'Google Account',candidates:[]}};
  const result=await enroll(f.file,'work','google',{session:'signin-review',verify:f.proof,execute});
  assert.equal(result.enrolled,true);
  const saved=read(f.file).accounts.work.sites.google.identity;
  assert.equal(saved.kind,'google');assert.equal(saved.url,'https://myaccount.google.com/');assert.deepEqual(saved.expected,{name:'avery@example.invalid'});
});
