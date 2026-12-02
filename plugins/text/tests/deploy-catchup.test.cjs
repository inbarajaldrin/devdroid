require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {write}=require('../engine/lib/store.cjs');
function temp(t){const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-deploy-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));return dir;}
test('catch-up waiting observes completion and refuses a bounded timeout',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});
  const {waitForCatchup}=await import('../../../tools/text-catchup.mjs');
  let clock=0,calls=0;const reports=[];
  const options={now:()=>clock,wait:async ms=>clock+=ms,report:s=>reports.push(s),timeoutMs:2000};
  await waitForCatchup(async()=>({ok:true,catchingUp:++calls<3}),options);assert.equal(calls,3);assert.equal(reports.length,1);
  await assert.rejects(waitForCatchup(async()=>({ok:true,catchingUp:true}),options),/restart skipped/);
  await assert.rejects(waitForCatchup(async()=>null,options),/Cannot inspect/);
  const silent=waitForCatchup(()=>new Promise(()=>{}),{timeoutMs:20});
  t.mock.timers.tick(20);await assert.rejects(silent,/did not answer.*restart skipped/);
});
test('deploy waits for catch-up before invoking its restart command',async t=>{
  const f={dir:temp(t)},preload=path.join(f.dir,'deploy-preload.cjs'),log=path.join(f.dir,'deploy.log');
  write(path.join(f.dir,'.devdroid/text/config.json'),{});write(path.join(f.dir,'.devdroid/text/rules.json'),{});
  fs.writeFileSync(preload,`
const fs=require('node:fs'),os=require('node:os'),cp=require('node:child_process');
os.homedir=()=>${JSON.stringify(f.dir)};
let pings=0;
cp.spawnSync=(bin,argv)=>{
  fs.appendFileSync(${JSON.stringify(log)},JSON.stringify({bin,argv})+'\\n');
  if(argv.some(a=>a.endsWith('/text.cjs')))return {status:0,stdout:JSON.stringify({ok:true,catchingUp:++pings<2})};
  return {status:0,stdout:'{"ok":true}'};
};
require('node:module').syncBuiltinESMExports();
`);
  const result=await require('node:util').promisify(require('node:child_process').execFile)(process.execPath,['--require',preload,path.resolve(__dirname,'../../../tools/deploy.mjs'),'--only','text'],{timeout:10000});
  assert.match(result.stdout,/catching up; waiting/);
  const calls=fs.readFileSync(log,'utf8').trim().split('\n').map(JSON.parse),pings=calls.filter(c=>c.argv.some(a=>a.endsWith('/text.cjs'))),last=calls.at(-1);
  assert.equal(pings.length,2);assert.ok(['bash','systemctl'].includes(last.bin));assert.match(JSON.stringify(last.argv),/kickstart|restart/);
});
