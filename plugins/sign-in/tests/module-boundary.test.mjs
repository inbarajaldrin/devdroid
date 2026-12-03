import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {atomicJSON,read,setSessionState,sessionState} from '../lib/core.mjs';
import {load,validate} from '../lib/accounts.mjs';
import {judge} from '../lib/sign-in.mjs';
import extension from '../extensions.mjs';
import {googleHome} from '../google/workspace.mjs';
import {withBridge} from '../lib/bridge-lifecycle.mjs';
import {config} from './support.mjs';

test('unknown same-origin identity kinds refuse without clearing identity or writing accounts',t=>{
  const f=config(t),i=f.a.sites.portal.identity;
  i.kind='unavailable-module';i.expected={};atomicJSON(f.file,{version:1,accounts:{work:f.a}});
  const before=fs.readFileSync(f.file,'utf8'),data=read(f.file),identity=structuredClone(data.accounts.work.sites.portal.identity);
  assert.throws(()=>validate(data),{code:'ACCOUNTS_FORMAT'});
  assert.deepEqual(data.accounts.work.sites.portal.identity,identity);
  assert.throws(()=>load(f.file),{code:'ACCOUNTS_FORMAT'});
  assert.equal(fs.readFileSync(f.file,'utf8'),before);
});

test('supplied identity judgment, capture and enrollment preserve exact facts and refusals',()=>{
  const i={kind:'google',url:'https://myaccount.google.com/',expected:{name:'owner@example.invalid'}},observation={state:'ready',identity:{name:i.expected.name,token:'never-return'}};
  assert.deepEqual(judge(i,observation),{status:'signed-in',identity:i.expected});
  assert.deepEqual(extension.identities.google.capture(i,observation),i.expected);
  assert.deepEqual(extension.identities.google.enroll(observation.identity),i.expected);
  assert.throws(()=>judge(i,{state:'ready',identity:{name:'other@example.invalid'}}),{code:'IDENTITY_MISMATCH'});
  assert.throws(()=>judge(i,{state:'blocked'}),{code:'BLOCKED'});
});

test('private setup locations retain exact origin, account, project, path and query checks',()=>{
  const a={google:{project:'owned-project',expectedEmail:'owner@example.invalid'}},base='https://console.cloud.google.com/auth/clients?project=owned-project&authuser=owner%40example.invalid';
  assert.equal(extension.privateLocation(a,base),true);
  assert.equal(extension.privateLocation(a,base.replace('/auth/clients','/auth/clients/public-client.apps.googleusercontent.com')),true);
  for(const url of [base.replace('console.cloud.google.com','console.cloud.google.com.evil.invalid'),base.replace('owned-project','wrong-project'),base.replace('owner%40','other%40'),base.replace('/auth/clients','/auth/clients/client/private'),base+'&token=secret',base+'#secret',base.replace('https://','https://user:password@')])assert.equal(extension.privateLocation(a,url),false);
});

test('supplied handoffs pin the managed browser until the person finishes',async t=>{
  const f=config(t),session='google-console-work',handoff=path.join(f.dir,'human.json');
  atomicJSON(handoff,{generation:'g',status:'waiting'});setSessionState(f.a,session,{handoffFile:handoff},f.dir);
  await withBridge(f.file,'work',f.a,'google-console',async()=>({step:'desktop'}),{root:f.dir,launch:async()=>{},worker:async()=>({pid:process.pid})});
  const {bridgeWork}=await import('../lib/bridge-lifecycle.mjs');
  assert.deepEqual(bridgeWork(f.a,f.dir).reasons,['human Google setup']);
  assert.equal(sessionState(f.a,session,f.dir).handoffFile,handoff);
});

test('Google credential homes are isolated by account source',t=>{
  const f=config(t),other=path.join(f.dir,'copy','accounts.json');fs.mkdirSync(path.dirname(other),{mode:0o700});fs.copyFileSync(f.file,other);
  const original=googleHome(f.file,'work',f.a,f.dir),copied=googleHome(other,'work',f.a,f.dir);
  assert.notEqual(original,copied);
  assert.equal(googleHome(other,'work',f.a,f.dir),copied);
});

test('site modules can be imported independently of engine initialization order',()=>{
  for(const name of ['identity','contract','index','rulings','cli','handoff','workspace']){
    const module=new URL('../google/'+name+'.mjs',import.meta.url).href;
    const result=spawnSync(process.execPath,['--input-type=module','-e','await import('+JSON.stringify(module)+')'],{encoding:'utf8',env:process.env});
    assert.equal(result.status,0,name+': '+result.stderr);
  }
});
