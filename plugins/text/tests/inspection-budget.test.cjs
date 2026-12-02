const test=require('node:test'),assert=require('node:assert/strict');
const {Ask}=require('../engine/lib/ask.cjs');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');

const alive=pid=>{try{process.kill(pid,0);return true;}catch{return false;}};

test('inspection bounds the complete process handshake and returns unknown',async()=>{
  const ask=new Ask({directory:'/unused-fixture',script:'/fixture/ask.py',execute:async()=>{
    await new Promise(resolve=>setTimeout(resolve,900));return {stdout:'{"compactedAt":0}'};
  }});
  const start=performance.now(),info=await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  assert.equal(info.compactedAt,null);assert.ok(performance.now()-start<850);
});

for(const escaped of [false,true])test(`cancelled inspection reaps its roster child and ${escaped?'separate-session ':''}grandchild`,async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'inspection-tree-'));
  const ids=path.join(directory,'pids.json'),script=path.join(directory,'fixture_inspection.py');
  t.after(async()=>{if(fs.existsSync(ids))for(const pid of JSON.parse(fs.readFileSync(ids)))try{process.kill(pid,'SIGKILL');}catch{}fs.rmSync(directory,{recursive:true,force:true});});
  const source=path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py');
  const leaf="import os,signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(30)";
  const branch=`import json,os,signal,subprocess,sys,time\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\np=subprocess.Popen([sys.executable,'-c',${JSON.stringify(leaf)}],start_new_session=${escaped?'True':'False'})\nopen(${JSON.stringify(ids)},'w').write(json.dumps([os.getppid(),os.getpid(),p.pid]))\ntime.sleep(30)\n`;
  fs.writeFileSync(script,`import importlib.util,os,subprocess,sys\nfrom unittest.mock import patch\nos.environ['HOME']=${JSON.stringify(directory)}\nos.environ['CODEX_HOME']=${JSON.stringify(path.join(directory,'.codex'))}\nspec=importlib.util.spec_from_file_location('fixture_ask',${JSON.stringify(source)})\nask=importlib.util.module_from_spec(spec);spec.loader.exec_module(ask)\ndef roster():\n subprocess.run([sys.executable,'-c',${JSON.stringify(branch)}],capture_output=True)\n return []\nwith patch.object(ask,'native_roster',side_effect=roster):\n ask.main()\n`);
  const ask=new Ask({directory,script});
  const start=performance.now(),info=await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  assert.equal(info.compactedAt,null);assert.ok(performance.now()-start<1000);
  assert.ok(fs.existsSync(ids),'the harmless fixture process tree started');
  const pids=JSON.parse(fs.readFileSync(ids));
  assert.deepEqual(pids.filter(alive),[],'no inspection parent, child or grandchild may survive cancellation');
});
