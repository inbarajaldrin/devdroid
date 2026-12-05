import './environment.mjs';
import os from 'node:os';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
const exec=promisify(cp.execFile);
test('verified ownership survives initial readiness failure and a retry',async t=>{
  const dir=temp(t),extension=path.join(dir,'ext'),binary=path.join(dir,'chrome');fs.mkdirSync(extension);fs.writeFileSync(path.join(extension,'manifest.json'),JSON.stringify({version:'1.0.26'}));fs.writeFileSync(binary,'fake');
  const b={profileDir:path.join(dir,'profile'),port:19340,contextIds:[],disposable:true};
  const deps={root:dir,pid:async()=>null,compatible:async()=>{},execute:async()=>({stdout:JSON.stringify({profiles:[]})}),portFree:async()=>{},recover:async()=>{},layer:{binary:()=>binary,extension},pipe:()=>({stdio:[],send:async()=>assert.fail('not ready yet'),close:()=>{}}),ownership:async()=> 'owned-start',startCDP:async()=>{},launch:async()=>({pid:12345}),ready:f=>f(),probe:async()=>{throw Error('not ready');}};
  deps.launch=async(bin,args,options)=>{assert.ok(args.includes('--use-mock-keychain'));assert.ok(args.includes('--password-store=basic'));assert.ok(args.includes('--headless=new'));assert.equal(options.env.HOME,os.userInfo().homedir);return {pid:12345};};
  await assert.rejects(up('work',b,deps),/not ready/);const receipt=path.join(dir,'owned/work.json');assert.equal(read(receipt).start,'owned-start');
  await assert.rejects(up('work',b,{...deps,pid:async()=>12345}),/not ready/);assert.equal(read(receipt).pid,12345);
});
