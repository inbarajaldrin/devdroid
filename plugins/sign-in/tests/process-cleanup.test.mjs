import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {HOME} from '../lib/core.mjs';
import support from '../../../test-support/processes.cjs';

const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function ready(file){const end=Date.now()+10000;while(!fs.existsSync(file)){if(Date.now()>end)throw Error('Process fixture did not start');await pause(20);}return JSON.parse(fs.readFileSync(file));}
function fixture(t,mode){
  fs.mkdirSync(HOME,{recursive:true,mode:0o700});
  const root=fs.mkdtempSync(path.join(HOME,'process-fixture-')),registry=fs.mkdtempSync(path.join(process.env.DEVDROID_TEST_PROCESS_REGISTRY,'fixture-')),readyFile=path.join(root,'ready.json');
  t.after(()=>support.audit(registry));
  const daemon=path.join(root,'daemon.mjs'),controller=path.join(root,'controller.mjs'),worker=path.join(root,'worker.mjs');
  fs.writeFileSync(controller,`import fs from 'node:fs';fs.writeFileSync(${JSON.stringify(readyFile)},JSON.stringify([process.ppid,process.pid]));setInterval(()=>{},1000);`);
  fs.writeFileSync(daemon,`import {spawn} from 'node:child_process';spawn(process.execPath,[${JSON.stringify(controller)}],{detached:true,stdio:'ignore'}).unref();setInterval(()=>{},1000);`);
  fs.writeFileSync(worker,`
    import {testProcesses} from ${JSON.stringify(new URL('./environment.mjs',import.meta.url).href)};
    import test from 'node:test';import fs from 'node:fs';import {spawn} from 'node:child_process';
    test('fixture', {timeout:2000},async t=>{
      testProcesses(t);
      const timer=setInterval(()=>{},1000);t.after(()=>clearInterval(timer));
      spawn(process.execPath,[${JSON.stringify(daemon)}],{detached:true,stdio:'ignore'}).unref();
      while(!fs.existsSync(${JSON.stringify(readyFile)}))await new Promise(r=>setTimeout(r,20));
      ${mode==='failure'?'throw Error("Deliberate fixture failure");':'await new Promise(()=>{});'}
    });
  `);
  if(mode==='killed')fs.writeFileSync(worker,`
    import ${JSON.stringify(new URL('./environment.mjs',import.meta.url).href)};
    import {spawn} from 'node:child_process';
    spawn(process.execPath,[${JSON.stringify(daemon)}],{detached:true,stdio:'ignore'}).unref();setInterval(()=>{},1000);
  `);
  const env={...process.env,DEVDROID_TEST_PROCESS_SCOPE:'',DEVDROID_TEST_PROCESS_REGISTRY:registry};delete env.NODE_TEST_CONTEXT;
  const child=spawn(process.execPath,[...(mode==='killed'?[]:['--test']),worker],{stdio:['ignore','pipe','pipe'],env});
  let output='';child.stdout.on('data',data=>output+=data);child.stderr.on('data',data=>output+=data);
  const exited=once(child,'exit');
  return {child,exited,registry,readyFile,output:()=>output};
}

for(const mode of ['failure','timeout'])test(`fixture teardown waits for detached descendants after ${mode}`,{timeout:20000},async t=>{
  testProcesses(t);
  const f=fixture(t,mode),pids=await ready(f.readyFile).catch(error=>{throw Error(error.message+'\n'+f.output());});
  const [code]=await f.exited;assert.notEqual(code,0,f.output());
  assert.match(f.output(),mode==='failure'?/Deliberate fixture failure/:/timed out/);
  await support.audit(f.registry);
  const live=support.processes();assert.ok(pids.every(pid=>!live.some(p=>p.pid===pid&&!p.state.startsWith('Z'))));
});

test('suite audit fails and cleans up when a killed worker leaves detached descendants',{timeout:20000},async t=>{
  testProcesses(t);
  const f=fixture(t,'killed'),pids=await ready(f.readyFile);
  f.child.kill('SIGKILL');await f.exited;
  await assert.rejects(support.audit(f.registry),/Test process leak:/);
  await support.audit(f.registry);
  const live=support.processes();assert.ok(pids.every(pid=>!live.some(p=>p.pid===pid&&!p.state.startsWith('Z'))));
});

test('cleanup never signals a live PID with a mismatched process receipt',async t=>{
  testProcesses(t);
  const child=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],{detached:true,stdio:'ignore'});
  await once(child,'spawn');
  const scope=support.createScope(path.join(HOME,'unowned-receipts'),[]),proof=support.processes().find(p=>p.pid===child.pid);
  fs.writeFileSync(path.join(scope,child.pid+'.json'),JSON.stringify({...proof,start:'a different process'}));
  await support.cleanup(scope);
  assert.ok(support.processes().some(p=>support.same(proof,p)));
});

test('suite audit detects a canonical test-home process without a spawn receipt',async t=>{
  testProcesses(t);
  const root=fs.mkdtempSync(path.join(HOME,'unrecorded-')),registry=fs.mkdtempSync(path.join(process.env.DEVDROID_TEST_PROCESS_REGISTRY,'fixture-'));
  support.createScope(registry,[root]);t.after(()=>support.audit(registry));
  const script=path.join(fs.realpathSync(root),'daemon.mjs'),readyFile=path.join(root,'ready.json');
  fs.writeFileSync(script,`import fs from 'node:fs';fs.writeFileSync(${JSON.stringify(readyFile)},'[]');setInterval(()=>{},1000);`);
  const child=spawn(process.execPath,[script],{detached:true,stdio:'ignore',env:{...process.env,NODE_OPTIONS:'',DEVDROID_TEST_PROCESS_SCOPE:''}}),exited=once(child,'exit');
  await ready(readyFile);
  await assert.rejects(support.audit(registry),/Test process leak:/);
  await exited;await support.audit(registry);
});
