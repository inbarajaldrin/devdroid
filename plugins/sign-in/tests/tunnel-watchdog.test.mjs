import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {EventEmitter,once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
const exec=promisify(cp.execFile);
test('detached watchdog owns and expires its foreground tunnel after caller death',async t=>{
  const hooks=[],lifecycle={after:fn=>hooks.push(fn)};t.after(async()=>{const errors=[];for(const hook of hooks.reverse())try{await hook();}catch(e){errors.push(e);}if(errors.length)throw new AggregateError(errors,'Test cleanup failed');});
  const dir=temp(lifecycle),stateFile=path.join(dir,'tunnel.json'),expireFile=path.join(dir,'expire'),doneFile=path.join(dir,'done.json'),ownedFile=path.join(dir,'owned.json');
  const fake=path.join(dir,'ssh.mjs'),keeper=path.join(dir,'keeper.mjs'),wrapper=path.join(dir,'caller.mjs');
  fs.writeFileSync(fake,`#!/usr/bin/env node
process.send({bound:true});setInterval(()=>{},1000);`,{mode:0o700});
  writeNew(stateFile,{open:[fake,'-M','-S',path.join(dir,'control'),'-N'],close:[fake,'-S',path.join(dir,'control'),'-O','exit','--','holder'],expiresAt:100,status:'opening'});
  fs.writeFileSync(keeper,`
import fs from 'node:fs';import {spawn} from 'node:child_process';import {once} from 'node:events';
import {expireTunnel} from ${JSON.stringify(new URL('../lib/sign-in.mjs',import.meta.url).href)};
import {ownForward} from ${JSON.stringify(new URL('../lib/tunnel.mjs',import.meta.url).href)};
import {atomicJSON,processStart} from ${JSON.stringify(new URL('../lib/core.mjs',import.meta.url).href)};
const paths=${JSON.stringify({stateFile,expireFile,doneFile,ownedFile})};let time=0,wake,child,exited,bound;
const owned={keeper:{pid:process.pid,start:processStart(process.pid)}};atomicJSON(paths.ownedFile,owned);
const watcher=fs.watch(${JSON.stringify(dir)},()=>{if(fs.existsSync(paths.expireFile)){time=100;wake?.();}});
try{
 await expireTunnel(paths.stateFile,{
  now:()=>time,delay:()=>new Promise(resolve=>{wake=resolve;if(time===100)resolve();}),
  start:state=>ownForward(state,{
   now:()=>time,delay:()=>exited,
   launch:(bin,args)=>{child=spawn(bin,args,{stdio:['ignore','ignore','ignore','ipc']});exited=new Promise(resolve=>{child.once('exit',resolve);child.once('error',resolve);});bound=once(child,'message').catch(()=>[{failed:true}]);child.once('spawn',()=>{owned.forward={pid:child.pid,start:processStart(child.pid)};atomicJSON(paths.ownedFile,owned);});return child;},
   execute:async()=>{const [message]=await Promise.race([bound,exited.then(()=>{throw Error('Fake forwarding stopped before readiness');})]);if(!message.bound)throw Error('Unexpected forwarding message');return {stdout:'',stderr:'Master running'};},
  }),
  ready:()=>{process.send({ready:true});},
 });
 atomicJSON(paths.doneFile,{ok:true});
}catch(e){atomicJSON(paths.doneFile,{ok:false,code:e.code||'WATCHDOG_FAILED'});process.exitCode=1;}
finally{watcher.close();}
`);
  fs.writeFileSync(wrapper,`import {spawn} from 'node:child_process';const c=spawn(process.execPath,${JSON.stringify([keeper])},{detached:true,stdio:['ignore','ignore','ignore','ipc']});let ready=false;c.on('message',m=>{ready=!!m.ready;process.send(m);});c.on('error',()=>process.exit(1));c.on('exit',()=>{if(!ready)process.exit(1);});c.unref();process.once('message',()=>process.kill(process.pid,'SIGKILL'));`);
  const done=new Promise((resolve,reject)=>{const watcher=fs.watch(dir,()=>{if(fs.existsSync(doneFile)){watcher.close();try{resolve(read(doneFile));}catch(e){reject(e);}}});lifecycle.after(()=>watcher.close());});
  const caller=cp.spawn(process.execPath,[wrapper],{stdio:['ignore','ignore','ignore','ipc']}),exited=once(caller,'exit');
  lifecycle.after(async()=>{if(caller.exitCode===null&&!caller.signalCode){caller.kill('SIGTERM');await exited;}if(fs.existsSync(ownedFile))for(const owner of Object.values(read(ownedFile)))if(owner.start&&processStart(owner.pid)===owner.start)try{process.kill(owner.pid,'SIGTERM');}catch{}});
  const [message]=await Promise.race([once(caller,'message'),exited.then(()=>{throw Error('Caller/keeper stopped before readiness');})]);assert.equal(message.ready,true);
  caller.send({die:true});const [,signal]=await exited;assert.equal(signal,'SIGKILL');
  assert.equal(read(stateFile).status,'open');const forward=read(ownedFile).forward;assert.doesNotThrow(()=>process.kill(forward.pid,0));
  fs.writeFileSync(expireFile,'expire');assert.deepEqual(await done,{ok:true});assert.equal(read(stateFile).status,'expired');
  assert.throws(()=>process.kill(forward.pid,0),e=>e.code==='ESRCH');
});
