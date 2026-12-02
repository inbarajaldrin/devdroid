import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {EventEmitter,once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
const exec=promisify(cp.execFile);
test('symlinked parents reserve a missing profile leaf before any directory exists',async t=>{
  const {file,dir,a}=config(t);a.bridge.driveBlocked=true;atomicJSON(file,{version:1,accounts:{work:a}});const parent=path.dirname(a.bridge.profileDir);fs.mkdirSync(parent,{recursive:true});const alias=path.join(dir,'same-parent');fs.symlinkSync(parent,alias);
  const b=account(dir,'other');b.bridge.contextIds=[];b.bridge.port++;b.bridge.profileDir=path.join(alias,'work');
  await assert.rejects(create(file,'other',b,{execute:async()=>({stdout:JSON.stringify({profiles:[]})})}),{code:'ACCOUNTS_CONFLICT'});assert.equal(read(file).accounts.other,undefined);assert.equal(read(file).accounts.work.bridge.driveBlocked,true);
});
