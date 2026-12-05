import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import {temp,account} from './support.mjs';
import {writeNew,atomicJSON} from '../lib/core.mjs';
import {load,grant} from '../lib/accounts.mjs';
import {browserContext,needsAccountEvidence} from '../lib/browser-context.mjs';
import {runAdapter} from '../lib/adapters.mjs';
import {protectedPage,grantedAt} from '../browser/adapter-runner.mjs';
import {main,parse} from '../scripts/sign-in.mjs';
import {opencliDependency} from './opencli-dependency.mjs';

function fixture(t){
  const root=temp(t),a=account(root,'jobs'),file=path.join(root,'accounts.json');
  a.sites.portal={signInUrl:'https://portal.example.invalid/',identity:{kind:'generic',url:'https://portal.example.invalid/',expected:{}}};
  writeNew(file,{version:1,accounts:{jobs:a}});
  const deps={guard:async()=>{},prove:async()=>({verified:true,name:'jobs',port:a.bridge.port,contextId:'owned-jobs-context'})};
  const grant=()=>{const data=load(file);data.accounts.jobs.permissions.push({site:'portal',action:'fill',resource:'portal.example.invalid/apply/',userWords:'I allow filling public job forms',grantedAt:new Date().toISOString()});atomicJSON(file,data);};
  return {root,a,file,deps,grant};
}

test('public ATS ownership proves the jobs context without an employer identity',async t=>{
  const f=fixture(t);
  assert.equal(needsAccountEvidence(f.a.sites.portal),false);
  const receipt=await browserContext(f.file,'jobs',f.a,'portal',{...f.deps,url:'https://portal.example.invalid/apply/123?invitation=private-value'});
  assert.deepEqual(receipt,{account:'jobs',site:'portal',status:'browser-context',contextId:'owned-jobs-context',origin:'https://portal.example.invalid',resource:'https://portal.example.invalid/apply/123',action:'read',granted:false,authentication:'not-asserted'});
  assert.equal(JSON.stringify(receipt).includes('private-value'),false);
  assert.equal(load(f.file).accounts.jobs.sites.portal.identity.recordedAt,undefined);
  assert.equal(needsAccountEvidence({...f.a.sites.portal,identity:{...f.a.sites.portal.identity,signInCookies:[{host:'portal.example.invalid',name:'session'}]}}),true);
});

test('a public ATS needs a fresh path grant before changing fields, never an employer account',async t=>{
  const f=fixture(t),options={...f.deps,url:'https://portal.example.invalid/apply/123',action:'fill'};
  await assert.rejects(browserContext(f.file,'jobs',f.a,'portal',options),{code:'GRANT_REQUIRED'});
  f.grant();
  const result=await browserContext(f.file,'jobs',f.a,'portal',options);
  assert.equal(result.granted,true);assert.equal(result.authentication,'not-asserted');
  await assert.rejects(browserContext(f.file,'jobs',f.a,'portal',{...options,url:'https://portal.example.invalid/settings'}),{code:'GRANT_REQUIRED'});
  await assert.rejects(browserContext(f.file,'jobs',f.a,'portal',{...options,action:'submit'}),{code:'CONTEXT_ACTION'});
  await assert.rejects(browserContext(f.file,'jobs',f.a,'portal',{...options,url:'https://evil.invalid/apply/123'}),{code:'CONTEXT_ORIGIN'});
});

test('context proof rechecks revoked permission and changed profile after async verification',async t=>{
  const f=fixture(t);f.grant();
  await assert.rejects(browserContext(f.file,'jobs',f.a,'portal',{...f.deps,url:'https://portal.example.invalid/apply/123',action:'fill',prove:async()=>{
    const data=load(f.file);data.accounts.jobs.permissions=[];atomicJSON(f.file,data);return f.deps.prove();
  }}),{code:'GRANT_REQUIRED'});
  await assert.rejects(browserContext(f.file,'jobs',f.a,'portal',{...f.deps,prove:async()=>{
    const data=load(f.file);data.accounts.jobs.bridge.profileDir+='-replaced';atomicJSON(f.file,data);return f.deps.prove();
  }}),{code:'CONTEXT_CHANGED'});
});

test('an unverified or differently owned bridge never produces an operation context',async t=>{
  const f=fixture(t);
  for(const change of [{verified:false},{name:'other'},{port:f.a.bridge.port+1},{contextId:''}]){
    await assert.rejects(browserContext(f.file,'jobs',f.a,'portal',{...f.deps,prove:async()=>({...await f.deps.prove(),...change})}),{code:'BRIDGE_UNVERIFIED'});
  }
});

test('the public ATS grant ceremony can use browser ownership without enrolling an employer login',async t=>{
  const f=fixture(t);
  const result=await grant(f.file,'jobs',{site:'portal',action:'fill',resource:'portal.example.invalid/apply/',
    prove:()=>browserContext(f.file,'jobs',f.a,'portal',f.deps),ask:async()=>'I allow filling these public application forms'});
  assert.equal(result.recorded,true);
  const a=load(f.file).accounts.jobs;
  assert.equal(a.permissions.length,1);assert.deepEqual(a.sites.portal.identity.expected,{});
  assert.equal(a.sites.portal.identity.recordedAt,undefined);
});

test('the public CLI context entrance returns ownership, with no forged signed-in status',async t=>{
  const f=fixture(t),argv=['--accounts',f.file,'context','jobs','--site','portal','--url','https://portal.example.invalid/apply/123'];
  assert.equal(parse(argv).cmd,'context');
  const result=await main(argv,{context:f.deps,withBridge:async(file,name,a,purpose,work)=>work()});
  assert.equal(result.status,'browser-context');assert.equal(result.contextId,'owned-jobs-context');
});

test('public adapter invocation uses the owned jobs context and denies a native write before grant',async t=>{
  if(!opencliDependency(t))return;
  const f=fixture(t),url='https://portal.example.invalid/apply/123';let writes=0,checks=0;
  const cmd={site:'portal',name:'formfill',access:'write',browser:true,domain:'portal.example.invalid',args:[]};
  const registry=new Map([['portal/formfill',cmd]]);
  const deps={root:f.root,registry,
    contextProof:async(file,name,a,key)=>{checks++;return browserContext(file,name,a,key,f.deps);},
    withBrowser:async({proof},work)=>{assert.equal(proof.status,'browser-context');assert.equal(proof.contextId,'owned-jobs-context');return work();},
    execute:async()=>{
      const raw={goto:async()=>{},evaluate:async code=>code==='location.href'?url:code.startsWith('JSON.stringify')?'[]':true,
        fillText:async()=>{writes++;return {filled:true,verified:true};}};
      const page=protectedPage(raw,{origin:new URL(url).origin,
        mode:async()=>grantedAt(load(f.file).accounts.jobs.permissions,'portal',url)?'fill':'read',observe:async()=>{},build:x=>x});
      return page.fillText('#name','Fixture Person');
    }};
  await assert.rejects(runAdapter(f.file,'jobs',f.a,'portal',['portal','formfill'],deps),{code:'GRANT_REQUIRED'});
  assert.equal(writes,0);f.grant();
  const receipt=await runAdapter(f.file,'jobs',f.a,'portal',['portal','formfill'],deps);
  assert.equal(receipt.data.verified,true);assert.equal(writes,1);assert.equal(checks,2);
  assert.equal(load(f.file).accounts.jobs.sites.portal.identity.recordedAt,undefined);
});
