import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {EventEmitter,once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
const exec=promisify(cp.execFile);
test('obsolete keeper cannot complete or heartbeat a replacement generation',async t=>{
  const {file,dir,a}=config(t),stateFile=path.join(dir,'handoff.json');
  const state={owner:handoffOwner(file,'work',a,'portal'),generation:'old',account:'work',site:'portal',file,session:'login-old',contextId:'ctx',status:'waiting-for-user'};atomicJSON(stateFile,state);let calls=0;
  await keepSignIn(stateFile,{evidence:async()=>true,execute:async()=>{if(++calls===2)atomicJSON(stateFile,{...state,generation:'new',session:'login-new',status:'waiting-for-user'});return observed;},delay:async()=>{}});
  assert.equal(read(stateFile).generation,'new');assert.equal(read(stateFile).status,'waiting-for-user');assert.equal(read(stateFile).heartbeatAt,undefined);
});

test('state namespace includes account source and physical bridge, and reuse verifies the bridge',async t=>{
  const {file,dir,a}=config(t),second=path.join(dir,'second.json'),b=structuredClone(a);b.bridge.profileDir=path.join(dir,'different-profile');atomicJSON(second,{version:1,accounts:{work:b}});
  const firstState=signInFile(file,'work',a,'portal',dir),secondState=signInFile(second,'work',b,'portal',dir);assert.notEqual(firstState,secondState);
  atomicJSON(firstState,{owner:handoffOwner(file,'work',a,'portal'),generation:'first',file,account:'work',site:'portal',session:'login-first',contextId:'ctx',status:'waiting-for-user',pid:process.pid,workerStart:processStart(process.pid)});
  let verified=0;const result=await signInWindow(second,'work',b,'portal',{root:dir,guard:async()=>{},verify:async()=>{verified++;return {contextId:'ctx'};},execute:async()=>({}),worker:async()=>({pid:process.pid})});
  assert.equal(verified,1);assert.notEqual(result.session,'login-first');assert.equal(result.reused,undefined);assert.equal(read(firstState).session,'login-first');
});
