require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {write}=require('../engine/lib/store.cjs');
const {deliveryFixture,answerFixture}=require('./helpers/engine-fixtures.cjs');

test('a real-sized concurrent backlog does not hold unrouted chatter or lose routed input',async t=>{
  const f=deliveryFixture(t),results=await Promise.allSettled(Array.from({length:260},(_,i)=>f.engine.receive(f.message({chat:'unrouted@g.us',text:'chatter '+i}))).concat(f.engine.receive(f.message({text:'routed question'}))));
  assert.equal(results.filter(r=>r.status==='rejected').length,0);assert.equal(f.asks.length,1);assert.equal(f.sends.length,0);assert.equal(Object.keys(f.engine.state.failures).length,0);
});

test('one target backlog cannot occupy another target’s pool slot',async t=>{
  const f=deliveryFixture(t),other={...f.rule,chat:'other@g.us',target:{...f.target,id:'00000000-0000-4000-8000-000000000002'}};write(f.options.rulesFile,{version:1,rules:[f.rule,other]});let release,started=false;
  const gate=new Promise(r=>release=r);f.ask.deliver=async target=>{if(target.id===f.target.id)await gate;else started=true;return {status:'delivered'};};
  const work=Array.from({length:6},()=>f.engine.receive(f.message()));await new Promise(r=>setImmediate(r));work.push(f.engine.receive(f.message({chat:other.chat})));
  try{for(let i=0;i<30&&!started;i++)await new Promise(r=>setImmediate(r));assert.equal(started,true);}finally{release();await Promise.all(work);}
});

test('queued Codex input has a durable capacity bound and overflow is held visibly',async t=>{
  const f=deliveryFixture(t);f.config.deliveryCapacity=2;f.ask.deliver=async()=>({status:'queued'});
  await f.engine.receive(f.message());await f.engine.receive(f.message());await assert.rejects(f.engine.receive(f.message()),{code:'DELIVERY_BUSY'});
  assert.equal(Object.values(f.engine.state.deliveries).filter(d=>d.status==='queued').length,2);assert.equal(Object.values(f.engine.state.failures).length,1);assert.equal(f.sends.at(-1).chat,'owner@lid');
  write(f.options.rulesFile,{version:1,rules:[{...f.rule,answerMode:'tell-me'}]});assert.equal((await f.engine.receive(f.message())).notifyOnly,true);
});

test('reactivation preserves the installation boundary and accepts unhandled backlog',async t=>{
 const f=answerFixture(t),now=Date.now();f.e.state.firstSeenAt=Math.floor(now/1000)-4*86400;f.e.state.lastHandledTs=Math.floor(now/1000)-3*86400;f.e.save();
 const {resumePoint}=require('../scripts/setup.cjs');assert.equal(typeof resumePoint,'function');await resumePoint({directory:f.directory,now:()=>now});f.restart();
 await f.e.receive(f.message({timestamp:Math.floor(now/1000)-2*86400}));assert.equal(f.asks.length,1);
 await f.e.receive(f.message({timestamp:Math.ceil(now/1000)+1}));assert.equal(f.asks.length,2);
});

test('preparing a rule update never admits unrelated chatter to deferred intake',async t=>{
 const f=answerFixture(t);await f.e.startup();f.e.state.prepared={id:'fixture-transaction',bundle:f.e.rules(),coordinator:'peer.invalid',at:Date.now()};f.e.save();
 for(let i=0;i<230;i++)await f.e.receive(f.message({chat:'unrouted@g.us',senders:['stranger@lid'],text:'ordinary conversation'}));
 assert.equal(Object.keys(f.e.state.failures).length,0);assert.equal(f.sends.length,0);assert.equal(fs.readdirSync(path.join(f.directory,'intake')).length,0);
});

test('a listen backlog has a private notice bound while every message still reaches its agent',async t=>{
 const f=answerFixture(t,{answerMode:'listen'});await f.e.receiveBatch(Array.from({length:30},()=>f.message()));assert.equal(Object.keys(f.e.state.deliveries).length,30);assert.equal(f.asks.length,1);assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'owner@lid');
});

test('mid-turn rate: large backlog blocks are bounded in size and spaced per exact target',async t=>{
 t.mock.timers.enable({apis:['Date','setTimeout'],now:Date.parse('2035-01-01T00:00:00Z')});
 const f=answerFixture(t),times=[];f.ask.deliver=async(...args)=>{times.push(Date.now());f.asks.push(args);return {status:'delivered'};};
 const flush=()=>new Promise(resolve=>setImmediate(resolve));
 let complete=false;
 const pending=f.e.receiveBatch(Array.from({length:40},(_,i)=>f.message({text:String(i)+' '+('x'.repeat(5000))})));
 pending.then(()=>{complete=true;},()=>{complete=true;});
 for(let i=0;i<50&&!times.length;i++)await flush();
 assert.equal(times.length,1);
 t.mock.timers.tick(249);await flush();assert.equal(times.length,1,'the next batch waits for its target interval');
 for(let i=0;i<100&&!complete;i++){t.mock.timers.tick(i===0?1:250);await flush();}
 assert.equal(complete,true);await pending;
 assert.ok(f.asks.length>=4);assert.ok(f.asks.every(a=>a[1].length<=64000));assert.equal(f.asks.reduce((n,a)=>n+a[3].deliveryIds.length,0),40);assert.ok(times.slice(1).every((v,i)=>v-times[i]>=250));
});

test('backlog attachment downloads share the same bounded work pool',async t=>{
 const f=answerFixture(t);let active=0,maximum=0,release;const gate=new Promise(r=>release=r);f.wa.download=async()=>{active++;maximum=Math.max(maximum,active);await gate;active--;return '/fixture/voice.ogg';};
 const work=f.e.receiveBatch(Array.from({length:20},()=>f.message({media:{kind:'voice note',extension:'ogg'}})));for(let i=0;i<3;i++)await new Promise(r=>setImmediate(r));const before=maximum;release();await work;assert.ok(before<=4);assert.ok(maximum<=4);
});
