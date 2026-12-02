import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {EventEmitter,once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
const exec=promisify(cp.execFile);
test('read parser rejects profile overrides in every position and mutation commands',t=>{
  const {a}=config(t),s=a.sites.portal;
  for(const args of [
    ['browser','--session','task','extract','--profile=foreign'],['browser','--profile','foreign','--session','task','extract'],['browser','--session','task','extract','--pro=foreign'],
    ...['chrome','bind','unbind'].map(op=>['browser','--session','task',op,'[1]']),['browser','--session','login-human','extract'],
  ])assert.throws(()=>readCommand(args,s));
  // Commands that change the page parse, and are marked as needing the person's grant.
  for(const op of ['check','uncheck','select','click','drag','keys','upload','some-future-command'])assert.ok(readCommand(['browser','--session','task',op,'[1]'],s).change);
  assert.ok(readCommand(['browser','--session','task','dialog','accept','--text','Avery'],s).change);
  assert.deepEqual(readCommand(['browser','--session','task','extract'],s),['browser','--session','task','--window','background','extract']);
});
