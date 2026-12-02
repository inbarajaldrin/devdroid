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

test('the guidance returns after a compaction, a day, or a delivery that failed',t=>{
 t.mock.timers.enable({apis:['Date'],now:Date.parse('2035-01-01T00:00:00Z')});
 const f=answerFixture(t),target={agent:'claude',host:'local',id:'a'},d={target};
 assert.equal(f.e.needsBriefing(d),true);
 const key=Object.keys(f.e.state.briefed||{});f.e.state.briefed={};
 const brief=ts=>{f.e.state.briefed={};f.e.state.briefed[require('node:crypto').createHash('sha256').update(JSON.stringify(['claude','local','a'])).digest('hex')]={id:'x',ts};};
 const now=Date.now();brief(now);assert.equal(f.e.needsBriefing(d,0),false);assert.equal(f.e.needsBriefing(d),true);
 assert.equal(f.e.needsBriefing(d,now+1000),true);
 brief(now-23*60*60*1000);assert.equal(f.e.needsBriefing(d,0),false);
 brief(now-25*60*60*1000);assert.equal(f.e.needsBriefing(d,0),true);
 brief(now);f.e.state.deliveries.x={status:'failed'};assert.equal(f.e.needsBriefing(d,0),true);
});
