import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {EventEmitter,once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
const exec=promisify(cp.execFile);
test('unknown process inspection never steals a live operation lock',async t=>{
  const dir=temp(t),file=path.join(dir,'op');let entered=false;
  await locked(file,async()=>{const original=cp.execFileSync;cp.execFileSync=function(bin,...args){if(bin==='ps')throw Error('inspection unavailable');return original.call(this,bin,...args);};syncBuiltinESMExports();try{await assert.rejects(locked(file,async()=>{entered=true;}),{code:'BUSY'});}finally{cp.execFileSync=original;syncBuiltinESMExports();}});assert.equal(entered,false);
});
