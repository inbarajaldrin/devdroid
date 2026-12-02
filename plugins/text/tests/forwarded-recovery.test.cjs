require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const net=require('node:net');
const {write}=require('../engine/lib/store.cjs');
const {deliveryFixture}=require('./helpers/engine-fixtures.cjs');

test('restart during a proxy forward retains uncertain input instead of finishing foreign work',async t=>{
  const f=deliveryFixture(t);write(f.options.rulesFile,{version:1,rules:[{...f.rule,target:{...f.target,host:'peer.invalid'}}]});f.config.proxyReceivers=['peer.invalid'];let finish;
  f.options.forward=async()=>new Promise(r=>finish=r);f.restart();
  const input=f.engine.receive(f.message());await new Promise(r=>setImmediate(r));f.restart();
  try{await f.engine.retry();const failures=Object.values(f.engine.state.failures);assert.equal(failures.length,1);assert.equal(failures[0].acceptance,'unknown');assert.equal(f.sends.at(-1).chat,'owner@lid');}
  finally{finish({ok:true,status:'accepted'});await input;}
});

test('forwarded resend preserves replay and refuses a peer ignored receipt',async t=>{
  const f=deliveryFixture(t);write(f.options.rulesFile,{version:1,rules:[{...f.rule,target:{...f.target,host:'peer.invalid'}}]});f.config.proxyReceivers=['peer.invalid'];let fail=true,forwarded;
  f.options.forward=async(_host,req)=>{if(fail)throw Object.assign(new Error('fixture offline'),{notDelivered:true});forwarded=req.envelope.payload.data;return {ok:true,ignored:'history-before-install'};};f.restart();
  await assert.rejects(f.engine.receive(f.message()));const held=Object.values(f.engine.state.failures)[0];fail=false;
  await assert.rejects(f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'resend '+held.id})),{code:'ROUTE_CLOSED'});
  assert.equal(forwarded.replay,true);assert.ok(Object.values(f.engine.state.failures).some(f=>f.status==='held'));
});

test('owner conversation in a person\'s chat, passed on while the peer was offline, is settled by the peer\'s no-match on resend',async t=>{
  const f=deliveryFixture(t,{chat:'friend@s.whatsapp.net',allow:['friend@s.whatsapp.net']});write(f.options.rulesFile,{version:1,rules:[{...f.rule,target:{...f.target,host:'peer.invalid'}}]});f.config.proxyReceivers=['peer.invalid'];let fail=true;
  f.options.forward=async()=>{if(fail)throw Object.assign(new Error('fixture offline'),{notDelivered:true});return {ok:true,ignored:'no-match'};};f.restart();
  await assert.rejects(f.engine.receive(f.message({chat:'friend@s.whatsapp.net',senders:['owner@lid'],fromMe:true,text:'just reached my place'})));
  const held=Object.values(f.engine.state.failures).find(x=>x.status==='held');assert.ok(held,'held while the peer was offline');
  assert.equal(JSON.parse(require('node:fs').readFileSync(held.file,'utf8')).passOn,true,'recorded as a pass-on');
  fail=false;await f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'resend '+held.id}));
  assert.ok(!Object.values(f.engine.state.failures).some(x=>x.status==='held'),'the peer\'s no-match settles it instead of a new hold');
});
