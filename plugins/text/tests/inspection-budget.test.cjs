require('../../../test-support/home.cjs');
const test=require('node:test'),assert=require('node:assert/strict');
const {Ask,inspectProcess}=require('../engine/lib/ask.cjs');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {EventEmitter}=require('node:events');

const alive=pid=>{try{process.kill(pid,0);return true;}catch{return false;}};

test('the inspection adapter forwards the exact briefing content anchor and preserves its unknown fallback',async()=>{
 const anchor={id:'briefing-delivery',marker:'MESSAGE_'+'a'.repeat(32)};let argv;
 const ask=new Ask({directory:'/fixture',script:'/fixture/ask.py',log:()=>{},execute:async(_cmd,args)=>{argv=args;throw new Error('fixture inspector failed');}});
 assert.deepEqual(await ask.inspect({agent:'claude',id:'fixture'},undefined,anchor),{compactedAt:null,since:anchor.id,briefingMarker:anchor.marker,compactedSince:null});
 assert.deepEqual(argv.slice(argv.indexOf('--since'),argv.indexOf('--since')+2),['--since',anchor.id]);
 assert.equal(argv[argv.indexOf('--briefing-marker')+1],anchor.marker);
});

test('inspection logs a non-timeout failure once and keeps the unknown fallback',async()=>{
  const logs=[],error=Object.assign(new Error('exit 2'),{stderr:'ask.py: error: unrecognized arguments: --inspect --exact'});
  const ask=new Ask({directory:'/fixture',script:'/fixture/ask.py',log:entry=>logs.push(entry),execute:async()=>{throw error;}});
  for(let i=0;i<2;i++)assert.deepEqual(await ask.inspect({agent:'claude',id:'fixture'}),{compactedAt:null});
  assert.equal(logs.length,1);assert.equal(logs[0].code,'ASK_INSPECTION_FAILED');assert.match(logs[0].error,/unrecognized arguments/);
});

test('inspection timeout stays quiet',async()=>{
  const logs=[];
  const ask=new Ask({directory:'/fixture',script:'/fixture/ask.py',log:entry=>logs.push(entry),execute:async()=>{throw Object.assign(new Error('deadline'),{code:'ETIMEDOUT'});}});
  assert.equal((await ask.inspect({agent:'claude',id:'fixture'})).compactedAt,null);assert.deepEqual(logs,[]);
});

test('the process launcher preserves the outdated inspector diagnostic',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'inspection-outdated-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const script=path.join(directory,'old ask.py'),logs=[];
  fs.writeFileSync(script,'import argparse\np=argparse.ArgumentParser()\np.parse_args()\n');
  const ask=new Ask({directory,script,log:entry=>logs.push(entry)});
  assert.equal((await ask.inspect({agent:'claude',id:'fixture'})).compactedAt,null);
  assert.equal(logs.length,1);assert.match(logs[0].error,/unrecognized arguments: --inspect/);
});

async function waitUntil(check,message){
  const until=performance.now()+10000;
  while(!check()){
    assert.ok(performance.now()<until,message);
    await new Promise(resolve=>setTimeout(resolve,10));
  }
}
// Start through the production launcher and wait for the fixture's ready record before
// measuring cleanup. Python startup under parallel test load is not the cleanup contract.
async function preparedInspection(t,directory,script,ready){
  const running=inspectProcess('python3',[script,'--inspect','--exact','--session','11111111-1111-4111-8111-111111111111','--compaction-only'],{
    maxBuffer:1024*1024,detached:true,env:{...process.env,ASK_INSPECTION_DEADLINE_MS:String(Date.now()+15000),ASK_INSPECTION_OWN_GROUP:'1'}});
  running.catch(()=>{});
  t.after(()=>{if(running.child.exitCode===null && running.child.signalCode===null)try{process.kill(-running.child.pid,'SIGKILL');}catch{}});
  await waitUntil(()=>{try{return !!JSON.parse(fs.readFileSync(ready,'utf8'));}catch(e){if(e.code==='ENOENT' || e instanceof SyntaxError)return false;throw e;}},'the fixture must announce readiness');
  return new Ask({directory,script,execute:()=>running});
}

for(const outcome of ['success','failure'])test(`${outcome} cleans a helper left in the inspection group`,async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'inspection-finished-'));
  t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const file=path.join(directory,'helper.json'),script=path.join(directory,'inspect.py');
  // The helper ignores TERM and closes its pipes, so completion cannot depend on pipe inheritance.
  fs.writeFileSync(script,`import json,os,subprocess,sys\np=subprocess.Popen([sys.executable,'-c',"import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);print('ready',flush=True);time.sleep(10)"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)\np.stdout.readline();p.stdout.close()\nopen(${JSON.stringify(file)},'w').write(json.dumps({'pid':p.pid,'group':os.getpgrp()}))\nprint('{"compactedAt":123}',flush=True)\nsys.exit(${outcome==='success'?0:1})\n`);
  let helper;
  t.after(()=>{if(helper && alive(helper.pid))try{process.kill(helper.pid,'SIGKILL');}catch{}});
  const signals=[],kill=process.kill.bind(process);
  t.mock.method(process,'kill',(pid,signal)=>{
    if(pid<0 && signal!==0){kill(-pid,0);signals.push([pid,signal]);}
    return kill(pid,signal);
  });
  const ask=await preparedInspection(t,directory,script,file);
  const info=await ask.inspect({agent:'claude',id:'fixture'});
  helper=JSON.parse(fs.readFileSync(file));
  assert.deepEqual(signals,[[-helper.group,'SIGTERM'],[-helper.group,'SIGKILL']],'cleanup signals only the group whose leader is still alive');
  assert.equal(info.compactedAt,outcome==='success'?123:null);
  await waitUntil(()=>!alive(helper.pid),'the OS must reap the killed helper');
  assert.equal(alive(helper.pid),false,'a finished inspection must leave no helper alive');
});

test('a reaped inspection leader id is never signalled after reuse',async t=>{
  const signals=[];t.mock.method(process,'kill',(pid,signal)=>{signals.push([pid,signal]);});
  const child=Object.assign(new EventEmitter(),{pid:424242,exitCode:0,signalCode:null});
  const completed=Promise.resolve({stdout:'{"compactedAt":0}'});completed.child=child;
  const ask=new Ask({directory:'/fixture',script:'/fixture/ask.py',execute:()=>completed});
  await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  assert.deepEqual(signals,[],'the old id now belongs to an unrelated group');
});

test('timeout signals only the inspection group, once per stage, and never a reused id',async t=>{
  const child=Object.assign(new EventEmitter(),{pid:424242,exitCode:null,signalCode:null}),signals=[];
  let reject;const pending=new Promise((_resolve,fail)=>{reject=fail;});pending.child=child;
  t.mock.method(process,'kill',(pid,signal)=>{
    signals.push([pid,signal]);
    if(signal==='SIGKILL' && child.signalCode===null){child.signalCode='SIGKILL';child.emit('exit',null,'SIGKILL');reject(new Error('fixture cancelled'));}
  });
  const ask=new Ask({directory:'/fixture',script:'/fixture/ask.py',execute:()=>pending});
  assert.equal((await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'})).compactedAt,null);
  assert.deepEqual(signals,[[-424242,'SIGTERM'],[-424242,'SIGKILL']]);
});

test('inspection bounds the complete process handshake and returns unknown',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});
  const ask=new Ask({directory:'/unused-fixture',script:'/fixture/ask.py',execute:async()=>{
    await new Promise(resolve=>setTimeout(resolve,900));return {stdout:'{"compactedAt":0}'};
  }});
  const pending=ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  t.mock.timers.tick(750);assert.equal((await pending).compactedAt,null);
});

test('cancelled inspection terminates children that remain in its dedicated group',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'inspection-tree-'));
  const ids=path.join(directory,'pids.json'),groups=path.join(directory,'groups.json'),script=path.join(directory,'fixture_inspection.py');
  t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const source=path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py');
  const leaf="import os,signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(30)";
  const branch=`import json,os,signal,subprocess,sys,time\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\np=subprocess.Popen([sys.executable,'-c',${JSON.stringify(leaf)}])\nopen(${JSON.stringify(groups)},'w').write(json.dumps({'leader':int(os.environ['FIXTURE_INSPECTION_LEADER']),'group':os.getpgrp()}))\nopen(${JSON.stringify(ids)},'w').write(json.dumps([os.getpgrp(),os.getppid(),os.getpid(),p.pid]))\ntime.sleep(30)\n`;
  fs.writeFileSync(script,`import importlib.util,os,subprocess,sys\nfrom unittest.mock import patch\nos.environ['FIXTURE_INSPECTION_LEADER']=str(os.getppid())\nos.environ['HOME']=${JSON.stringify(directory)}\nos.environ['CODEX_HOME']=${JSON.stringify(path.join(directory,'.codex'))}\nspec=importlib.util.spec_from_file_location('fixture_ask',${JSON.stringify(source)})\nask=importlib.util.module_from_spec(spec);spec.loader.exec_module(ask)\ndef roster():\n subprocess.run([sys.executable,'-c',${JSON.stringify(branch)}],capture_output=True)\n return []\nwith patch.object(ask,'native_roster',side_effect=roster):\n ask.main()\n`);
  const ask=await preparedInspection(t,directory,script,ids);
  const info=await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  assert.equal(info.compactedAt,null);
  assert.ok(fs.existsSync(ids),'the harmless fixture process tree started');
  const pids=JSON.parse(fs.readFileSync(ids));
  const membership=JSON.parse(fs.readFileSync(groups));assert.equal(membership.group,membership.leader,'inspector really owns a new process group');
  await waitUntil(()=>!pids.some(alive),'the OS must reap the cancelled process tree');
  assert.deepEqual(pids.filter(alive),[],'no inspection parent, child or grandchild may survive cancellation');
});
