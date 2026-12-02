require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const {write}=require('../engine/lib/store.cjs');
const {read}=require('../engine/lib/store.cjs');
const {answerFixture}=require('./helpers/engine-fixtures.cjs');
const watch=require('../engine/lib/watch.cjs');

test('an owner message stays delivered while queued and gets read ticks once the agent answers; other people and failures never do',async t=>{
 const f=answerFixture(t),read=[];f.wa.markRead=async key=>{read.push(key.id);};
 const mine=await f.e.receive(f.message({id:'mine',key:{id:'mine'},senders:['owner@lid'],text:'hello'}));await new Promise(r=>setImmediate(r));assert.deepEqual(read,[],'queued for the agent is not read');
 await f.e.request({cmd:'respond-none',deliveryId:mine.deliveryId,reason:'nothing to answer here'});await new Promise(r=>setImmediate(r));assert.deepEqual(read,['mine']);
 f.ask.deliver=async()=>{throw new Error('refused');};
 await f.e.receive(f.message({id:'lost',key:{id:'lost'},senders:['owner@lid'],text:'again'})).catch(()=>{});await new Promise(r=>setImmediate(r));assert.deepEqual(read,['mine']);
 f.ask.deliver=async()=>({status:'delivered'});
 await f.e.receive(f.message({id:'theirs',key:{id:'theirs'},senderLabel:'Friend'})).catch(()=>{});await new Promise(r=>setImmediate(r));assert.ok(!read.includes('theirs'));
});

test('with one shared account, the owner\'s own message gets a ✅ when an agent answers it, in their chat and in groups',async t=>{
 const f=answerFixture(t),read=[],reacted=[];write(f.rulesFile,{version:1,rules:[f.rule,{chat:'owner@lid',target:f.target,private:true,triggers:{ownerEvery:true}}]});f.wa.markRead=async key=>{read.push(key.id);};f.wa.react=async(key,emoji)=>{reacted.push([key.id,key.remoteJid,key.fromMe,emoji]);};
 const g=await f.e.receive(f.message({id:'group-mine',key:{id:'group-mine',remoteJid:'room@g.us',fromMe:true},fromMe:true,senders:[],text:'hello'}));
 const c=await f.e.receive(f.message({id:'chat-mine',chat:'owner@lid',key:{id:'chat-mine',remoteJid:'owner@lid',fromMe:true},fromMe:true,senders:[],text:'hello there'}));
 await new Promise(r=>setImmediate(r));assert.deepEqual(reacted,[],'not before the agent answers');
 for(const x of [g,c])await f.e.request({cmd:'respond-none',deliveryId:x.deliveryId,reason:'nothing to answer here'});await new Promise(r=>setImmediate(r));
 assert.deepEqual(reacted,[['group-mine','room@g.us',true,'✅'],['chat-mine','owner@lid',true,'✅']]);assert.deepEqual(read,[]);
 // From the owner's other number, read ticks show it and nothing reacts.
 const o=await f.e.receive(f.message({id:'other-number',key:{id:'other-number',remoteJid:'room@g.us'},senders:['owner@lid'],text:'hi'}));await f.e.request({cmd:'respond-none',deliveryId:o.deliveryId,reason:'nothing to answer here'});await new Promise(r=>setImmediate(r));
 assert.deepEqual(read,['other-number']);assert.equal(reacted.length,2);
 // A linked machine asks the owning engine, which reacts for it.
 const calls=[];const {proxy}=require('../engine/lib/proxy.cjs');const p=proxy({host:'h',directory:'/unused',send:async(host,payload)=>{calls.push(payload);return {ok:true};}});
 await p.acknowledge({id:'ABCDEF1234',remoteJid:'room@g.us',fromMe:true});
 assert.equal((await f.e.request(calls[0])).ok,true);assert.deepEqual(reacted.at(-1),['ABCDEF1234','room@g.us',true,'✅']);
});

test('session history: a user turn or a mid-turn queued command carrying the delivery id is taken in; a queue entry is not',()=>{
 const id='11111111-2222-4333-8444-555555555555';
 assert.equal(watch.takenIn([{type:'queue-operation',operation:'enqueue',content:'[delivery '+id+']'}],id),false);
 assert.equal(watch.takenIn([{type:'user',message:{content:[{type:'text',text:'hello [delivery '+id+']'}]}}],id),true);
 assert.equal(watch.takenIn([{type:'user',toolUseResult:{},message:{content:'[delivery '+id+']'}}],id),false,'a tool result is not a turn');
 assert.equal(watch.takenIn([{type:'attachment',attachment:{type:'queued_command',prompt:'hello [delivery '+id+']'}}],id),true,'a message taken mid-turn is taken in');
 assert.equal(watch.takenIn([{type:'attachment',attachment:{type:'file',prompt:'[delivery '+id+']'}}],id),false);
});

test('session history: a question call with no result after it is the question the session waits on',()=>{
 const ask={type:'assistant',timestamp:'2026-11-26T00:20:00Z',message:{content:[{type:'tool_use',id:'q1',name:'AskUserQuestion',input:{questions:[{question:'What felt wrong?',options:[{label:'Too long'},{label:'Too slow'}]}]}}]}};
 const q=watch.pendingQuestion([ask,{type:'queue-operation'}]);assert.equal(q.id,'q1');assert.deepEqual(q.questions,[{question:'What felt wrong?',options:['Too long','Too slow']}]);
 assert.equal(watch.pendingQuestion([ask,{type:'user',message:{content:[{type:'tool_result',tool_use_id:'q1',content:'Too long'}]}}]),null);
 assert.match(watch.questionNotice('example-worker','peer.invalid','11111111-1111-4111-8111-111111111111',q),/@example-worker is waiting on a question[\s\S]*Too long \/ Too slow[\s\S]*ssh peer\.invalid, then claude attach 11111111/);
});

test('the engine ticks a message read when its agent takes it in, and tells the owner once when the agent waits on a question',async t=>{
 const f=answerFixture(t),read=[];f.wa.markRead=async key=>{read.push(key.id);};write(f.rulesFile,{version:1,rules:[f.rule,{chat:'owner@lid',target:f.target,private:true,triggers:{ownerEvery:true}}]});
 const r=await f.e.receive(f.message({id:'mine',chat:'owner@lid',key:{id:'mine',remoteJid:'owner@lid'},senders:['owner@lid'],text:'hello'}));await new Promise(x=>setImmediate(x));
 let entries=[{type:'assistant',message:{content:[{type:'tool_use',id:'q1',name:'AskUserQuestion',input:{questions:[{question:'Pick one',options:[{label:'A'}]}]}}]}}];
 const fake={...watch,sessionState:()=>({entries})};
 await f.e.watchSessions(fake);await f.e.watchSessions(fake);
 const notices=f.sends.filter(s=>/waiting on a question/.test(s.text));assert.equal(notices.length,1,'told once per question');assert.deepEqual(read,[],'still only queued');
 entries=[...entries,{type:'user',message:{content:'x'}},{type:'user',message:{content:'[delivery '+r.deliveryId+']'}}];
 await f.e.watchSessions(fake);await new Promise(x=>setImmediate(x));assert.deepEqual(read,['mine']);
});
