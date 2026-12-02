require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {write}=require('../engine/lib/store.cjs');
const {createExternalQueue}=require('../engine/lib/external-queue.cjs');
const {deliveryFixture,answerFixture,draftFixture}=require('./helpers/engine-fixtures.cjs');

test('a repeated send immediately after restart recovers the original uncertainty first',async t=>{
  const f=deliveryFixture(t),request={cmd:'send',chat:f.rule.chat,message:'original content',target:f.target,confirmed:true};let finish,calls=0;
  f.wa.send=async chat=>{if(chat===f.rule.chat){calls++;return new Promise(r=>finish=r);}};
  const original=f.engine.request({...request});await new Promise(r=>setImmediate(r));
  f.restart();f.wa.send=async chat=>{if(chat===f.rule.chat)calls++;};
  try{await assert.rejects(f.engine.request({...request}),{code:'HELD_MESSAGE_EXISTS'});assert.equal(calls,1);}
  finally{finish();await original;}
});

test('disconnected retry cycles do not spend attempts or turn an outage into manual work',async t=>{
  const f=deliveryFixture(t);let calls=0;f.wa.status=async()=>({ready:false});f.wa.send=async()=>{calls++;throw Object.assign(new Error('fixture reconnecting'),{code:'WA_RECONNECTING',notDelivered:true});};
  await assert.rejects(f.engine.request({cmd:'send',chat:'me',message:'outage',style:'plain'}));const initial=calls;
  for(let i=0;i<121;i++)await f.engine.retry();assert.equal(calls,initial);assert.equal(f.engine.retryQueue.count(),1);
});

test('a finished answer survives a rule edit or expiry as a visible held message',async t=>{
 for(const change of ['label','expiry']){
  const f=answerFixture(t,change==='expiry'?{expiresAt:new Date(Date.now()+60000).toISOString()}:{}),input=await f.e.receive(f.message());
  if(change==='label')write(f.rulesFile,{version:1,rules:[{...f.rule,label:'changed label'}]});else f.e.now=()=>Date.now()+120000;
  await assert.rejects(f.e.request({cmd:'respond',deliveryId:input.deliveryId,message:'the finished answer'}),{code:change==='label'?'RULE_CHANGED':'RULE_EXPIRED'});
  const failures=Object.values(f.e.state.failures);assert.equal(failures.length,1);assert.equal(failures[0].message,'the finished answer');assert.equal(failures[0].acceptance,'not-delivered');assert.ok(f.sends.some(s=>s.chat==='owner@lid'&&s.text.includes('the finished answer')));assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
 }
});

test('an engine timeout followed by an ack timeout produces one uncertainty notice',async t=>{
 t.mock.timers.enable({apis:['setTimeout']});
 const f=answerFixture(t);f.config.sendTimeoutMs=5;write(f.rulesFile,{...f.e.rules(),permissions:{[f.rule.chat]:{send:'allow'}}});let reject;
 f.wa.send=async(chat,text,options)=>{if(chat===f.rule.chat)return new Promise((_r,j)=>reject=j);f.sends.push({chat,text,options});};
 const pending=f.e.request({cmd:'send',chat:f.rule.chat,message:'fixture',target:f.target});
 const refused=assert.rejects(pending,{code:'SEND_ACCEPTANCE_UNKNOWN'});
 for(let i=0;i<50&&!reject;i++)await new Promise(r=>setImmediate(r));assert.equal(typeof reject,'function');
 t.mock.timers.tick(5);await refused;assert.equal(f.sends.length,1);
 reject(Object.assign(new Error('ack deadline elapsed'),{code:'WA_ACK_UNKNOWN'}));for(let i=0;i<3;i++)await new Promise(r=>setImmediate(r));assert.equal(f.sends.length,1);assert.equal(Object.values(f.e.state.failures).length,1);
});

test('a held message whose non-delivery is proven goes out again without the owner',async t=>{
 const f=answerFixture(t);let fail=true;f.ask.deliver=async(...a)=>{if(fail){const e=new Error('resume failed');e.code='ASK_FAILED';throw e;}f.asks.push(a);return {status:'delivered'};};
 await f.e.receive(f.message({id:'held-1',senders:['owner@lid'],text:'please print'})).catch(()=>{});
 const failure=Object.values(f.e.state.failures).find(x=>x.status==='held');assert.ok(failure);
 await assert.rejects(f.e.request({cmd:'failure-retry',id:failure.id}),{code:'ACCEPTANCE_UNKNOWN'});
 if(failure.acceptance!=='not-delivered')await f.e.request({cmd:'failure-resolve',id:failure.id,outcome:'not-delivered',evidence:'claude could not resume a stale session name'});
 fail=false;const before=f.asks.length;await f.e.request({cmd:'failure-retry',id:failure.id});
 assert.equal(f.asks.length,before+1);assert.equal(f.e.state.failures[failure.id].status,'sent');
});

test('whoever handled a held message another way can close it, with a reason',async t=>{
 const f=answerFixture(t);f.ask.deliver=async()=>{const e=new Error('resume failed');e.code='ASK_FAILED';throw e;};
 await f.e.receive(f.message({id:'held-2',senders:['owner@lid'],text:'please'})).catch(()=>{});
 const failure=Object.values(f.e.state.failures).find(x=>x.status==='held');
 await assert.rejects(f.e.request({cmd:'failure-discard',id:failure.id}),{code:'REASON_REQUIRED'});
 await f.e.request({cmd:'failure-discard',id:failure.id,reason:'sent another way already'});
 assert.equal(f.e.state.failures[failure.id].status,'discarded');assert.equal(f.e.state.failures[failure.id].discardReason,'sent another way already');
});

test('a resend refused before sending leaves the same message held, with no new copy or alert',async t=>{
 const f=answerFixture(t);const file=path.join(path.dirname(f.e.stateFile),'held-named.json');
 fs.writeFileSync(file,JSON.stringify({kind:'request',request:{cmd:'send',chat:'Plan Anything',message:'hi'}}));
 f.e.state.failures.named={id:'named',status:'held',acceptance:'not-delivered',file,message:'hi',ts:1};
 const count=Object.keys(f.e.state.failures).length,sent=f.sends.length;
 await assert.rejects(f.e.request({cmd:'failure-retry',id:'named'}),{code:'CHAT_RECONFIRM_REQUIRED'});
 assert.equal(f.e.state.failures.named.status,'held');
 assert.equal(Object.keys(f.e.state.failures).length,count);assert.equal(f.sends.length,sent);
});

test('a failed message can be closed too, and a message that went out later only leaves its held copy to remove',async t=>{
 const f=answerFixture(t),file=name=>{const p=path.join(f.directory,name+'.json');fs.writeFileSync(p,'{}');return p;};
 f.e.state.failures.failed1={id:'failed1',status:'failed',notice:'sent',file:file('failed1')};
 f.e.state.failures.sent1={id:'sent1',status:'sent',notice:'sent',file:file('sent1')};
 f.e.state.failures.done1={id:'done1',status:'discarded',file:file('done1')};f.e.save();
 await f.e.request({cmd:'failure-discard',id:'failed1',reason:'stale, handled another way'});
 assert.equal(f.e.state.failures.failed1.status,'discarded');assert.equal(fs.existsSync(f.e.state.failures.failed1.file),false);
 const r=await f.e.request({cmd:'failure-discard',id:'sent1'});assert.equal(r.cleaned,'sent1');assert.equal(f.e.state.failures.sent1.status,'sent');assert.equal(fs.existsSync(f.e.state.failures.sent1.file),false);
 await assert.rejects(f.e.request({cmd:'failure-discard',id:'done1',reason:'again, twice over'}),{code:'FAILURE_NOT_HELD'});
});

test('a dead retry target cannot starve another target and exhausted items get one final notice',async t=>{
  const f=draftFixture(t),attempts=[],expired=[];let round=0;
  const q=createExternalQueue({file:path.join(f.dir,'queue.json'),maxAttempts:2,deliver:async r=>{attempts.push(r.id);return {ok:r.id==='B'&&round>0,err:'offline'};},log:()=>{},exhausted:async i=>expired.push(i.id)});
  q.enqueue({id:'A',route:{id:'A'},message:'a'});q.enqueue({id:'B',route:{id:'B'},message:'b'});
  await q.drain();round++;await q.drain();assert.deepEqual(attempts,['A','B','A','B']);assert.deepEqual(expired,['A']);assert.equal(q.count(),0);
});
