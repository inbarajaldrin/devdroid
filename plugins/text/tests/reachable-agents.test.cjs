const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const {Engine} = require('../engine/lib/engine.cjs');
const {write} = require('../engine/lib/store.cjs');
const {machines} = require('../engine/lib/machines.cjs');

function fixture(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(),'reachable-agents-'));
  t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  machines({home,add:['origin','peer','receiver','move-only'],localHost:'origin'});
  const config = {host:'origin',homeHost:'origin',machines:['origin','peer'],proxyReceivers:['receiver'],
    agentMachines:['origin','peer','receiver','move-only'],ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '};
  const sends=[],probes=[],forwarded=[],rulesFile=path.join(home,'rules.json');
  write(rulesFile,{version:1,rules:[]});
  const engine = new Engine({config,rulesFile,stateFile:path.join(home,'state.json'),ask:{script:'/fixture/ask.py',inspect:async()=>({}),deliver:async()=>assert.fail('no local agent was addressed')},
    wa:{messageId:require('./native-id.cjs').nativeId,send:async(chat,text)=>{sends.push({chat,text});return {key:{id:'fixture'}};}}});
  engine.agentExecute = async(bin,args)=>{
    const host=bin==='ssh'?args.at(-2):bin==='python3'&&args.includes('--host')?args[args.indexOf('--host')+1]:'origin';
    probes.push(host);
    const name=host==='move-only'?'worker':host+'-worker';
    return {stdout:JSON.stringify(bin==='python3'?[]:[{name,sessionId:'11111111-1111-4111-8111-111111111111',pid:1,status:'idle'}])};
  };
  engine.relay=async(host,kind,payload)=>{forwarded.push({host,kind,payload});return {ok:true,status:'forwarded',deliveryId:'fixture-delivery'};};
  return {engine,home,sends,probes,forwarded};
}
test('/list probes only text engines and never advertises a move-only worker',async t=>{
  const f=fixture(t),list=await f.engine.request({cmd:'agents'});
  assert.ok(!list.agents.some(a=>a.host==='move-only'));
  assert.ok(!f.probes.includes('move-only'));
  assert.deepEqual(f.engine.agentHosts().sort(),['origin','peer','receiver']);
  assert.ok(JSON.parse(fs.readFileSync(path.join(f.home,'.devdroid/machines.json'))).hosts.includes('move-only'));
});
test('a tag on a registry-only machine produces the existing unknown-agent note',async t=>{
  const f=fixture(t);
  await f.engine.receive({id:'unknown',chat:'owner@lid',senders:['owner@lid'],text:'@worker status'});
  assert.ok(f.sends.some(s=>s.text.includes('Unknown agent tag: @worker')));
  assert.equal(f.forwarded.length,0);
  assert.equal(Object.keys(f.engine.state.deliveries).length,0);
});
for(const host of ['peer','receiver'])test(`a callable ${host} agent has an inbound delivery route`,async t=>{
  const f=fixture(t),result=await f.engine.receive({id:host,chat:'owner@lid',senders:['owner@lid'],text:`@${host}-worker status`});
  assert.equal(result.status,'forwarded');
  assert.equal(f.forwarded.length,1);
  assert.equal(f.forwarded[0].host,host);
  assert.equal(f.forwarded[0].kind,'inbound');
});
