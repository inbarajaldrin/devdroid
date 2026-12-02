import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
function installation(t){const root=fs.mkdtempSync(path.join(os.tmpdir(),'signin-runtime-'));fs.writeFileSync(path.join(root,'install.json'),'{}');t.after(()=>fs.rmSync(root,{recursive:true,force:true}));return root;}
test('runtime stop closes only idle owned logins and checks daemon ownership before signalling',async t=>{
  const {controlRuntime}=await import('../lib/setup.mjs');
  const calls=[],root=installation(t);let state={pid:12345,daemonVersion:'2.0.3'};
  const deps={root,closeLogins:async()=>calls.push('close'),status:async()=>state,execute:async(bin,args)=>{calls.push([bin,args]);if(bin==='ps')return {stdout:'/node '+root+'/opencli/node_modules/@jackwener/opencli/dist/src/daemon.js'};state=null;return {stdout:''};}};
  assert.deepEqual(await controlRuntime('runtime-stop','/fixture/accounts.json',deps),{stopped:true});assert.equal(calls[0],'close');assert.ok(calls.some(c=>Array.isArray(c)&&c[0]==='kill'));
  calls.length=0;state={pid:12345,daemonVersion:'2.0.3'};
  await assert.rejects(controlRuntime('runtime-stop','/fixture/accounts.json',{...deps,execute:async()=>({stdout:'/other/daemon.js'})}),{code:'DAEMON_NOT_OWNED'});assert.deepEqual(calls,['close']);
  await assert.rejects(controlRuntime('runtime-stop','/fixture/accounts.json',{...deps,closeLogins:async()=>{throw Error('busy login');}}),/busy login/);
});
