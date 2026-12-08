require('../../../test-support/home.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const {Engine} = require('../engine/lib/engine.cjs');
const {proxy} = require('../engine/lib/proxy.cjs');
const {write} = require('../engine/lib/store.cjs');
const {machines} = require('../engine/lib/machines.cjs');
const {inputCompletion}=require('./helpers/engine-fixtures.cjs');

const ids={home:'11111111-1111-4111-8111-111111111111',receiver:'22222222-2222-4222-8222-222222222222',replica:'33333333-3333-4333-8333-333333333333','move-only':'44444444-4444-4444-8444-444444444444'};
function fixture(t) {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'reachable-engines-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  machines({home:root,add:Object.keys(ids),localHost:'home'});
  const engines={},deliveries=[],contacts=[],probes=[],posts=[];
  const network=async(host,req)=>{
    contacts.push({host,req});
    assert.ok(engines[host],'No transport route exists to '+host);
    return engines[host].request(req);
  };
  const common={homeHost:'home',machines:['home','receiver','replica'],ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '};
  for(const host of ['home','receiver']){
    const directory=path.join(root,host),rulesFile=path.join(directory,'rules.json');
    write(rulesFile,{version:1,rules:[]});
    engines[host]=new Engine({config:{...common,host,...(host==='home'?{proxyReceivers:['receiver']}:{linkedVia:'home'})},
      rulesFile,stateFile:path.join(directory,'state.json'),forward:network,
      wa:host==='receiver'?proxy({host:'home',directory,send:network}):{messageId:require('./native-id.cjs').nativeId,send:async(chat,text)=>{posts.push({chat,text});return {key:{id:'fixture'}};}},
      ask:{script:'/fixture/ask.py',inspect:async()=>({}),deliver:async(target)=>{deliveries.push({host,target});return {status:'delivered'};}}});
    engines[host].agentExecute=async(bin,args)=>{
      const remote=bin==='ssh'?args.at(-2):bin==='python3'&&args.includes('--host')?args[args.indexOf('--host')+1]:host;
      probes.push(remote);
      return {stdout:JSON.stringify(bin==='python3'?[]:[{name:remote+'-worker',sessionId:ids[remote],pid:1,status:'idle'}])};
    };
  }
  return {root,engines,deliveries,contacts,probes,posts};
}

test('every agent advertised by either linked engine is delivered through the real signed intake',async t=>{
  const f=fixture(t);
  const complete=inputCompletion(f.engines.receiver);
  for(const host of ['home','receiver']){
    const list=await f.engines[host].request({cmd:'agents'});
    assert.deepEqual(list.agents.map(a=>a.host).sort(),['home','receiver']);
    for(const agent of list.agents){
      const before=f.deliveries.length;
      const result=await f.engines.home.receive({id:host+'-'+agent.host,chat:'owner@lid',senders:['owner@lid'],text:'@'+agent.handle+' status'});
      assert.equal(result.ok,true);
      await complete();
      assert.equal(f.deliveries.length,before+1);
      assert.equal(f.deliveries.at(-1).host,agent.host);
      assert.equal(f.deliveries.at(-1).target.id,agent.sessionId);
    }
  }
  const inbound=f.contacts.filter(c=>c.req.cmd==='relay-event'&&c.req.envelope.payload.kind==='inbound');
  assert.equal(inbound.length,2);
  assert.ok(inbound.every(c=>c.host==='receiver'&&c.req.envelope.payload.from==='home'&&c.req.envelope.signature));
  assert.ok(!f.probes.includes('replica')&&!f.probes.includes('move-only'));
  assert.ok(f.contacts.every(c=>['home','receiver'].includes(c.host)));
  assert.ok(JSON.parse(fs.readFileSync(path.join(f.root,'.devdroid/machines.json'))).hosts.includes('move-only'));
});

test('replication-only and registry-only tags get an unmatched-agent notice without contact',async t=>{
  const f=fixture(t);
  await f.engines.home.receive({id:'unknown',chat:'owner@lid',senders:['owner@lid'],text:'@replica-worker @move-only-worker status'});
  assert.ok(f.posts.some(p=>p.text==='AI: @replica-worker: No agent has that name.\n@move-only-worker: No agent has that name.'));
  assert.equal(f.deliveries.length,0);
  assert.ok(!f.probes.includes('replica')&&!f.probes.includes('move-only'));
  assert.ok(f.contacts.every(c=>['home','receiver'].includes(c.host)));
});

test('a configured replication peer does not gain sending-side inbound authority',async t=>{
  const f=fixture(t),home=f.engines.home;
  write(home.rulesFile,{version:1,rules:[{chat:'owner@lid',private:true,target:{kind:'live',agent:'claude',host:'replica',id:ids.replica},triggers:{every:true}}]});
  const result=await home.receive({id:'not-routed',chat:'owner@lid',senders:['owner@lid'],text:'status'});
  assert.equal(result.ignored,'foreign-host');
  assert.equal(f.deliveries.length,0);
  assert.ok(!f.contacts.some(c=>c.host==='replica'));
});

test('the real inbound authorization still rejects reverse forwarding from a receiver',async t=>{
  const f=fixture(t);
  await assert.rejects(f.engines.receiver.relay('home','inbound',{id:'reverse',chat:'owner@lid',senders:['owner@lid'],text:'@home-worker status'}),{code:'UNTRUSTED_RELAY'});
  assert.equal(f.deliveries.length,0);
});
