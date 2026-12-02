import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {EventEmitter,once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
const exec=promisify(cp.execFile);
test('a wrong physical receiver cannot accept its own different local account record',async t=>{
  const sender=fakeCLI(t),receiver=config(t),data=read(sender.file);data.accounts.work.machine.id='f'.repeat(64);data.accounts.work.machine.ssh='wrong-destination';data.accounts.work.machine.cli=path.join(ROOT,'scripts/sign-in.mjs');atomicJSON(sender.file,data);
  const script=path.join(sender.dir,'wrong-ssh.mjs');fs.writeFileSync(script,`#!/usr/bin/env node\nimport {spawnSync} from 'node:child_process';const r=spawnSync(process.execPath,${JSON.stringify([path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',receiver.file,'--on-holder','f'.repeat(64),'check','work'])},{env:process.env,encoding:'utf8'});process.stdout.write(r.stdout);process.stderr.write(r.stderr);process.exit(r.status);`,{mode:0o700});
  await assert.rejects(exec(process.execPath,[path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',sender.file,'check','work'],{env:{...sender.env,SSH_BIN:script}}),e=>JSON.parse(e.stderr).code==='WRONG_MACHINE');
});
