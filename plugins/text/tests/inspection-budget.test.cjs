const test=require('node:test'),assert=require('node:assert/strict');
const {Ask}=require('../engine/lib/ask.cjs');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {EventEmitter}=require('node:events');

const alive=pid=>{try{process.kill(pid,0);return true;}catch{return false;}};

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
  const info=await new Ask({directory,script}).inspect({agent:'claude',id:'fixture'});
  helper=JSON.parse(fs.readFileSync(file));
  assert.deepEqual(signals,[[-helper.group,'SIGTERM'],[-helper.group,'SIGKILL']],'cleanup signals only the group whose leader is still alive');
  assert.equal(info.compactedAt,outcome==='success'?123:null);
  const until=performance.now()+200;
  while(alive(helper.pid)&&performance.now()<until)await new Promise(resolve=>setTimeout(resolve,2));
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

test('inspection bounds the complete process handshake and returns unknown',async()=>{
  const ask=new Ask({directory:'/unused-fixture',script:'/fixture/ask.py',execute:async()=>{
    await new Promise(resolve=>setTimeout(resolve,900));return {stdout:'{"compactedAt":0}'};
  }});
  const start=performance.now(),info=await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  assert.equal(info.compactedAt,null);assert.ok(performance.now()-start<850);
});

test('cancelled inspection terminates children that remain in its dedicated group',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'inspection-tree-'));
  const ids=path.join(directory,'pids.json'),groups=path.join(directory,'groups.json'),script=path.join(directory,'fixture_inspection.py');
  t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const source=path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py');
  const leaf="import os,signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(2)";
  const branch=`import json,os,signal,subprocess,sys,time\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\np=subprocess.Popen([sys.executable,'-c',${JSON.stringify(leaf)}])\nopen(${JSON.stringify(groups)},'w').write(json.dumps({'leader':int(os.environ['FIXTURE_INSPECTION_LEADER']),'group':os.getpgrp()}))\nopen(${JSON.stringify(ids)},'w').write(json.dumps([os.getpgrp(),os.getppid(),os.getpid(),p.pid]))\ntime.sleep(2)\n`;
  fs.writeFileSync(script,`import importlib.util,os,subprocess,sys\nfrom unittest.mock import patch\nos.environ['FIXTURE_INSPECTION_LEADER']=str(os.getppid())\nos.environ['HOME']=${JSON.stringify(directory)}\nos.environ['CODEX_HOME']=${JSON.stringify(path.join(directory,'.codex'))}\nspec=importlib.util.spec_from_file_location('fixture_ask',${JSON.stringify(source)})\nask=importlib.util.module_from_spec(spec);spec.loader.exec_module(ask)\ndef roster():\n subprocess.run([sys.executable,'-c',${JSON.stringify(branch)}],capture_output=True)\n return []\nwith patch.object(ask,'native_roster',side_effect=roster):\n ask.main()\n`);
  const ask=new Ask({directory,script});
  const start=performance.now(),info=await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  assert.equal(info.compactedAt,null);assert.ok(performance.now()-start<1000);
  assert.ok(fs.existsSync(ids),'the harmless fixture process tree started');
  const pids=JSON.parse(fs.readFileSync(ids));
  const membership=JSON.parse(fs.readFileSync(groups));assert.equal(membership.group,membership.leader,'inspector really owns a new process group');
  const until=performance.now()+100;
  while(pids.some(alive)&&performance.now()<until)await new Promise(resolve=>setTimeout(resolve,2));
  assert.deepEqual(pids.filter(alive),[],'no inspection parent, child or grandchild may survive cancellation');
});
