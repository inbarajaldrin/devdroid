import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {config} from './support.mjs';
import {main} from '../scripts/sign-in.mjs';
import {agentLook,check,drive,enroll,finish,signInFile,handoffOwner} from '../lib/sign-in.mjs';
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
  const r=await main(['--accounts',f.file,'open','work'],{plain:{preflight:async()=>{},pid:async()=>null,binary:async()=>'/fake/chrome',guard:{snapshot:()=>null,lost:()=>null,discard:()=>{}},readCookies:()=>[],launch:async()=>{alive=true;return 999999;},window:async()=>null,raise:async()=>{},ask:async()=>'done',alive:()=>alive,kill:(pid,signal)=>{assert.equal(signal,'SIGTERM');alive=false;terminated=true;},
    check:()=>check(f.file,'work',f.a,'portal',{guard:async()=>{},verify:f.proof,whoami:async()=>null,execute:f.execute}),enroll:()=>assert.fail('the agent has not inspected yet')}});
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
  db.exec('create table cookies(host_key text,name text,expires_utc integer,is_persistent integer,is_httponly integer)');
  db.prepare('insert into cookies values(?,?,?,?,?)').run('portal.example.invalid','auth',Math.round((Date.now()-Date.UTC(1601,0,1)+864000000)*1000),1,1);db.close();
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
  f.page({state:'blocked',identity:{}});await assert.rejects(go('extract'),{code:'BLOCKED'});
  f.page({state:'ready',identity:{},page:{title:'Home',candidates:[]}});
  const confirmed=await enroll(f.file,'work','portal',{session:'signin-review',verify:f.proof,execute:f.execute});
  assert.equal(confirmed.status,'signed-in');assert.equal(confirmed.cookieLearning.count,0);assert.deepEqual(read(f.file).accounts.work.sites.portal.identity.expected,{});
});
test('review enrollment cannot silently replace a known account with a different visible label',async t=>{
  const f=fixture(t),data=read(f.file);data.accounts.work.sites.portal.identity.expected={marker:'Avery Example'};atomicJSON(f.file,data);
  await agentLook(f.file,'work',data.accounts.work,'portal');f.page({state:'ready',identity:{},page:{title:'Account home',candidates:['Morgan Example']}});
  await assert.rejects(enroll(f.file,'work','portal',{session:'signin-review',verify:f.proof,execute:f.execute}),{code:'IDENTITY_MISMATCH'});
  assert.equal(read(f.file).accounts.work.sites.portal.identity.expected.marker,'Avery Example');
});
