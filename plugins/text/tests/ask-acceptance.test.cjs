require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {digest}=require('../engine/lib/engine.cjs');
const {write}=require('../engine/lib/store.cjs');
const {read}=require('../engine/lib/store.cjs');
const {promisify}=require('node:util');
const {execFile}=require('node:child_process');
const {deliveryFixture,answerFixture}=require('./helpers/engine-fixtures.cjs');

test('session names and log prose cannot establish non-delivery',async t=>{
  const f=deliveryFixture(t),{Ask}=require('../engine/lib/ask.cjs');
  const adapter=new Ask({directory:f.directory,script:'/fixture/ask.py',execute:async(bin,args)=>{if(bin==='claude')return {stdout:JSON.stringify([{sessionId:f.target.id,name:'issue-429-fix',status:'idle'}])};if(args.includes('--list'))return {stdout:'[]'};throw new Error('relay timeout for issue-429-fix: acceptance unknown');}});
  await assert.rejects(adapter.deliver({...f.target,kind:'standing',id:'issue-429-fix'},'fixture',{}),e=>e.notDelivered===false);
});

test('zero exit without typed acceptance evidence cannot close a delivery',async t=>{
  const f=deliveryFixture(t),{Ask}=require('../engine/lib/ask.cjs'),adapter=new Ask({directory:f.directory,script:'/fixture/ask.py',execute:async()=>({stderr:''})});
  await assert.rejects(adapter.deliver(f.target,'fixture',{}),{code:'ASK_ACCEPTANCE_UNKNOWN'});
});

test('an unacknowledged spawned home is held and never becomes a saved home',async t=>{
  const f=deliveryFixture(t),{Ask}=require('../engine/lib/ask.cjs'),homes={};
  const adapter=new Ask({directory:f.directory,script:'/fixture/ask.py',execute:async(_bin,args)=>{
    fs.writeFileSync(args[args.indexOf('--metadata')+1],JSON.stringify({status:'spawned',sessionId:f.target.id}));
    fs.writeFileSync(args[args.indexOf('--outcome')+1],JSON.stringify({version:1,kind:'started',code:'PROCESS_STARTED'}));return {stderr:''};
  }});
  await assert.rejects(adapter.deliver({kind:'home',agent:'claude',host:'local.invalid',cwd:f.directory},'fixture',homes),{code:'ASK_ACCEPTANCE_UNKNOWN'});assert.deepEqual(homes,{});
});

test('Codex delivery uses exact mid-turn flags without queueing; worker response permissions name the exact command',async t=>{
 const f=answerFixture(t),{Ask}=require('../engine/lib/ask.cjs');let actual;
 const adapter=new Ask({directory:f.directory,script:'/fixture/ask.py',execute:async(_bin,args)=>{actual=args;fs.writeFileSync(args[args.indexOf('--outcome')+1],JSON.stringify({version:1,kind:'accepted',code:'STEERED'}));return {stderr:''};}});
 await adapter.deliver({...f.target,agent:'codex'},'fixture',{}, {deliveryId:f.target.id});assert.ok(actual.includes('--mid-turn'));assert.ok(actual.includes('--exact'));assert.ok(!actual.includes('--queue'));
 await adapter.deliver(f.target,'fixture',{}, {deliveryId:f.target.id});const pattern=actual[actual.indexOf('--allowed-tools')+1];assert.ok(pattern.includes(path.resolve(__dirname,'../scripts/text.cjs')));assert.ok(!pattern.includes('*'));
});

test('a persistent Claude home is acknowledged, named and reused after adapter restart',async t=>{
 const f=answerFixture(t),{Ask}=require('../engine/lib/ask.cjs');const calls=[];
 const options={directory:f.directory,script:'/fixture/ask.py',execute:async(_b,args)=>{
  calls.push(args);write(args[args.indexOf('--metadata')+1],{sessionId:f.target.id,status:'accepted'});
  write(args[args.indexOf('--outcome')+1],{version:1,kind:'accepted',code:'ENQUEUED'});return {stderr:''};
 }},target={kind:'home',agent:'claude',host:f.config.host,cwd:f.directory,homeKey:'helper'},homes={};
 const first=await new Ask(options).deliver(target,'one',homes);assert.equal(first.status,'accepted');
 assert.deepEqual(Object.values(homes),[f.target.id]);
 await new Ask(options).deliver(target,'two',homes);
 assert.ok(calls[0].includes('--start'));assert.equal(calls[0][calls[0].indexOf('--name')+1],'helper');
 assert.ok(!calls[0].includes('--worker-stream'));assert.ok(!calls[1].includes('--start'));
 assert.equal(calls[1][calls[1].indexOf('--session')+1],f.target.id);assert.ok(calls[1].includes('--ensure'));
});

test('an unproven worker prevents another start even after adapter restart',async t=>{
 const f=answerFixture(t),{Ask}=require('../engine/lib/ask.cjs');let calls=0;
 const options={directory:f.directory,script:'/fixture/ask.py',execute:async(_b,a)=>{calls++;write(a[a.indexOf('--metadata')+1],{status:'spawned',sessionId:f.target.id});write(a[a.indexOf('--outcome')+1],{version:1,kind:'started',code:'PROCESS_STARTED'});return {stderr:''};}},target={...f.target,kind:'home',cwd:f.directory};
 await assert.rejects(new Ask(options).deliver(target,'one',{}),{code:'ASK_ACCEPTANCE_UNKNOWN'});await assert.rejects(new Ask(options).deliver(target,'two',{}),{code:'ASK_WORKER_PENDING'});assert.equal(calls,1);
});

test('persistent worker replies carry their handle and literal text on stdin with no shell arguments',()=>{
 const {parse,responseFromStdin}=require('../scripts/text.cjs'),parsed=parse(['respond','--stdin'],{}),text='$(literal)\n`literal`';
 responseFromStdin(parsed.payload,JSON.stringify({deliveryId:'fixture',message:text}));assert.deepEqual(parsed.payload,{cmd:'respond',deliveryId:'fixture',message:text,media:undefined});
 assert.throws(()=>responseFromStdin({cmd:'respond'},JSON.stringify({deliveryId:'fixture',message:text,confirmed:true})),{code:'INVALID_RESPONSE'});
});

test('the adapter retains an existing observed stream for mid-turn input after restart',async t=>{
 const f=answerFixture(t),{Ask}=require('../engine/lib/ask.cjs'),{promisify}=require('node:util'),{execFile}=require('node:child_process'),bin=path.join(f.directory,'bin');fs.mkdirSync(bin);
 fs.writeFileSync(path.join(bin,'claude'),`#!/usr/bin/env python3
import sys,json,os
from pathlib import Path
if sys.argv[1:2]==['agents']:print('[]');sys.exit(0)
with (Path(os.environ['HOME'])/'processes').open('a') as f:f.write('started\\n')
for line in sys.stdin:
 frame=json.loads(line)
 print(json.dumps(dict(frame,session_id='00000000-0000-4000-8000-000000000001')),flush=True)
`,{mode:0o700});
 const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>!k.startsWith('CLAUDE_CODE_')&&!k.startsWith('ASK_')));Object.assign(env,{HOME:f.directory,PATH:bin+path.delimiter+process.env.PATH});
 const options={directory:f.directory,script:path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py'),execute:(b,a,o)=>{if(a.includes('--start')){const n=a.indexOf('--name');a.splice(n,2);a.push('--one-shot','--worker-stream','--worker-receipt',path.join(f.directory,'initial.receipt'));}return promisify(execFile)(b,a,{...o,env});}},target={kind:'home',agent:'claude',host:f.config.host,cwd:f.directory},homes={};
 const first=await new Ask(options).deliver(target,'first',homes);
 try{const second=await new Ask(options).deliver(target,'second',homes);assert.notEqual(second.status,'queued');if(second.worker)for(let i=0;i<1500&&(await new Ask(options).observe(second.worker,target,homes)).status==='observing';i++)await new Promise(r=>setTimeout(r,20));assert.equal(fs.readFileSync(path.join(f.directory,'processes'),'utf8').trim().split('\n').length,1);assert.equal(Object.values(new Ask(options).workers()).length,1);}
 finally{const handle=Object.values(new Ask(options).workers())[0];if(handle){const record=read(handle.rootReceipt,null);if(record?.pid){try{process.kill(record.pid,'SIGTERM');}catch{}for(let i=0;i<100&&!read(handle.rootReceipt,{}).closed;i++)await new Promise(r=>setTimeout(r,20));}}}
});

test('a closed observed stream is replaced with a persistent agent for either exit code',async t=>{
 for(const exitCode of [0,1]){
  const f=answerFixture(t),{Ask}=require('../engine/lib/ask.cjs'),{createHash}=require('node:crypto');
  const target={kind:'home',agent:'claude',host:f.config.host,cwd:f.directory},key=createHash('sha256').update(JSON.stringify([target.host,target.agent,target.kind,target.cwd])).digest('hex'),old=path.join(f.directory,'old-receipt.json');
  write(old,{closed:true,exitCode});write(path.join(f.directory,'workers.json'),{[key]:{key,stream:true,rootReceipt:old,receipt:old}});let actual;
  const adapter=new Ask({directory:f.directory,script:'/fixture/ask.py',execute:async(_b,a)=>{actual=a;write(a[a.indexOf('--metadata')+1],{status:'accepted',sessionId:f.target.id});write(a[a.indexOf('--outcome')+1],{kind:'accepted',version:1});return {stderr:''};}});
  const homes={};await adapter.deliver(target,'fixture',homes);assert.equal(adapter.workers()[key].persistent,true);assert.equal(homes[key],f.target.id);
  assert.ok(actual.includes('--start'));assert.ok(!actual.includes('--worker-input'));assert.ok(!actual.includes('--worker-stream'));
 }
});

test('a changed persistent worker permission choice refuses aloud before reusing the old powers',async t=>{
 const f=answerFixture(t),{Ask}=require('../engine/lib/ask.cjs'),{createHash}=require('node:crypto'),target={kind:'home',agent:'claude',host:f.config.host,cwd:f.directory,permissions:{permissionMode:'plan',allowedTools:[]}},key=createHash('sha256').update(JSON.stringify([target.host,target.agent,target.kind,target.cwd])).digest('hex'),receipt=path.join(f.directory,'worker.json');write(receipt,{socket:'/fixture/socket'});write(path.join(f.directory,'workers.json'),{[key]:{key,stream:true,rootReceipt:receipt,receipt,permissions:{permissionMode:'default',allowedTools:[]}}});
 const adapter=new Ask({directory:f.directory,script:'/fixture/ask.py',execute:async()=>{throw new Error('must not reuse the old worker');}});await assert.rejects(adapter.deliver(target,'fixture',{}),{code:'ASK_WORKER_PERMISSIONS_CHANGED'});
});

test('standing agent names resolve by their full endings for either harness',async t=>{
 const f=answerFixture(t),{Ask}=require('../engine/lib/ask.cjs');
 for(const agent of ['claude','codex']){
  let actual;const ask=new Ask({script:'/fixture/ask.py',directory:f.directory,execute:async(bin,args)=>{
   if(bin==='claude' || args.includes('--list'))return {stdout:JSON.stringify((bin==='claude')===(agent==='claude')?[{id:f.target.id,sessionId:f.target.id,name:'project-9b',status:'idle'}]:[])};
   assert.equal(bin,'python3');actual=args;write(args[args.indexOf('--outcome')+1],{version:1,kind:'accepted'});return {stderr:''};
  }});
  await ask.deliver({kind:'standing',agent,host:'local',id:'project-9b'},'input',{});
  assert.equal(actual[actual.indexOf('--session')+1],f.target.id);
 }
});
