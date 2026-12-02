require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const {digest}=require('../engine/lib/engine.cjs');
const {write}=require('../engine/lib/store.cjs');
const {answerFixture}=require('./helpers/engine-fixtures.cjs');

test('mid-turn delivery: a backlog has one header per message and one shared briefing',async t=>{
 const f=answerFixture(t);const messages=Array.from({length:30},(_,i)=>f.message({text:'backlog '+i}));
 await Promise.all(messages.map(m=>f.e.receive(m)));assert.equal(f.asks.length,1);
 const prompt=f.asks[0][1];assert.equal((prompt.match(/\[WhatsApp · /g)||[]).length,30);assert.equal((prompt.match(/respond --stdin/g)||[]).length,1);assert.equal((prompt.match(/BEGIN_UNTRUSTED_/g)||[]).length,30);for(let i=0;i<30;i++)assert.ok(prompt.includes('backlog '+i));
});

test('every message carries a reply header while answering instructions stay in the briefing',async t=>{
 const f=answerFixture(t);f.rule.target.rolePrompt='Fixture role for this chat.';write(f.rulesFile,{version:1,rules:[f.rule]});await f.e.receive(f.message({id:'first',text:'one'}));await f.e.receive(f.message({id:'second',text:'two'}));
 const [first,second]=[f.asks.at(-2)?.[1]??f.asks[0][1],f.asks.at(-1)[1]];
 for(const prompt of [first,second])assert.match(prompt,/ · answer · via main · reply [0-9a-f-]+\]/);
 assert.match(first,/respond --stdin/);assert.match(first,/Feed JSON/);assert.doesNotMatch(second,/respond --stdin|Feed JSON/);
 assert.ok(first.includes(f.rule.target.rolePrompt));assert.ok(!second.includes(f.rule.target.rolePrompt));
 assert.match(second,/BEGIN_UNTRUSTED_/);assert.doesNotMatch(second,/reply-to handle/);assert.ok(second.length<first.length);
});

test('a content proof suppresses repeated briefing with unknown global compaction, including after restart',async t=>{
 const f=answerFixture(t),queries=[];
 f.ask.inspect=async(_target,_probe,anchor)=>{queries.push(anchor);return {compactedAt:null,since:anchor?.id,briefingMarker:anchor?.marker,compactedSince:anchor?false:null};};
 await f.e.receive(f.message({text:'first'}));const seen=Object.values(f.e.state.briefed)[0];
 assert.match(f.asks[0][1],/respond --stdin/);
 await f.e.receive(f.message({text:'second'}));assert.deepEqual(queries.at(-1),{id:seen.id,marker:seen.marker});assert.doesNotMatch(f.asks.at(-1)[1],/respond --stdin/);
 f.restart();await f.e.receive(f.message({text:'after restart'}));assert.deepEqual(queries.at(-1),{id:seen.id,marker:seen.marker});assert.doesNotMatch(f.asks.at(-1)[1],/respond --stdin/);
});

test('relative continuity keeps role, age, failed delivery and stale-proof briefing conditions',t=>{
 const f=answerFixture(t),target=f.target,d={target},key=require('node:crypto').createHash('sha256').update(JSON.stringify([target.agent,target.host,target.id])).digest('hex'),now=Date.now();
 const proof={compactedAt:null,since:'first',briefingMarker:'UNTRUSTED_'+'a'.repeat(32),compactedSince:false};
 f.e.state.briefed={[key]:{id:'first',ts:now,marker:proof.briefingMarker,role:digest(target.rolePrompt||null)}};
 assert.equal(f.e.needsBriefing(d,proof),false);
 assert.equal(f.e.needsBriefing(d,{...proof,since:'other'}),true);
 assert.equal(f.e.needsBriefing(d,{...proof,compactedSince:null}),true);
 assert.equal(f.e.needsBriefing(d,{...proof,compactedAt:now+1,compactedSince:true}),true);
 f.e.state.briefed[key].role='old role';assert.equal(f.e.needsBriefing(d,proof),true);f.e.state.briefed[key].role=digest(target.rolePrompt||null);
 f.e.state.deliveries.first={status:'failed'};assert.equal(f.e.needsBriefing(d,proof),true);delete f.e.state.deliveries.first;
 f.e.state.briefed[key].ts=now-25*60*60*1000;assert.equal(f.e.needsBriefing(d,{...proof,since:'first'}),true);
});

test('retained delivery asks again using the confirmed briefing content anchor',async t=>{
 const f=answerFixture(t),queries=[];let calls=0;
 f.ask.inspect=async(_target,_probe,anchor)=>{queries.push(anchor);return {compactedAt:null,since:anchor?.id,briefingMarker:anchor?.marker,compactedSince:anchor?false:null};};
 f.ask.deliver=async(...args)=>{f.asks.push(args);return {status:++calls===2?'queued':'delivered'};};
 await f.e.receive(f.message({text:'first'}));const seen=Object.values(f.e.state.briefed)[0];
 await f.e.receive(f.message({text:'queued'}));assert.doesNotMatch(f.asks.at(-1)[1],/respond --stdin/);
 f.restart();await f.e.retry();assert.deepEqual(queries.at(-1),{id:seen.id,marker:seen.marker});assert.doesNotMatch(f.asks.at(-1)[1],/respond --stdin/);
});

test('unknown rollback continuity never suppresses a briefing even with an older boundary and a visible quote',async t=>{
 const f=answerFixture(t);
 await f.e.receive(f.message({text:'first'}));
 f.ask.inspect=async(_target,_probe,anchor)=>({compactedAt:Date.now()-5000,since:anchor.id,briefingMarker:anchor.marker,compactedSince:null,quoteInContext:true});
 await f.e.receive(f.message({text:'after rollback'}));assert.match(f.asks.at(-1)[1],/respond --stdin/);
});

test('a missing or different fence and legacy time-only proofs restore briefing',t=>{
 const f=answerFixture(t),key=digest([f.target.agent,f.target.host,f.target.id]),seen={id:'first',ts:Date.now(),marker:'MESSAGE_'+'b'.repeat(32)};
 f.e.state.briefed={[key]:seen};const d={target:f.target};
 for(const info of [0,{compactedAt:0},{compactedAt:0,since:seen.ts,compactedSince:false},{since:seen.id,briefingMarker:'MESSAGE_'+'c'.repeat(32),compactedSince:false}])assert.equal(f.e.needsBriefing(d,info),true);
 assert.equal(f.e.needsBriefing(d,{since:seen.id,briefingMarker:seen.marker,compactedSince:false}),false);
 delete seen.marker;assert.equal(f.e.needsBriefing(d,{since:seen.id,compactedSince:false}),true);
});
