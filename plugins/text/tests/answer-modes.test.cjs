require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const {write}=require('../engine/lib/store.cjs');
const {read}=require('../engine/lib/store.cjs');
const {deliveryFixture,answerFixture}=require('./helpers/engine-fixtures.cjs');

test('listen gives the owner a private reply handle and a quoteable notice',async t=>{
  const f=deliveryFixture(t,{answerMode:'listen'}),result=await f.engine.receive(f.message());assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'owner@lid');assert.ok(f.sends[0].text.includes('reply '+result.deliveryId));
  const id=Object.keys(f.engine.state.sent)[0];await f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'reply',quotedId:id}));assert.equal(f.asks.length,2);
});

test('an expired external response cannot post, while owner work remains answerable',async t=>{
  const f=deliveryFixture(t,{expiresAt:'2030-01-01T00:00:01Z'});f.engine.now=()=>Date.parse('2030-01-01T00:00:00Z');const result=await f.engine.receive(f.message());f.engine.now=()=>Date.parse('2030-01-01T00:00:02Z');
  await assert.rejects(f.engine.request({cmd:'respond',deliveryId:result.deliveryId,message:'late'}),{code:'RULE_EXPIRED'});const failures=f.sends.filter(s=>s.text.includes('Delivery failed'));assert.equal(failures.length,1);assert.equal(failures[0].chat,'owner@lid');
});

test('an owner request in a draft chat still produces only a private held draft',async t=>{
  const f=deliveryFixture(t,{answerMode:'draft',triggers:{keywords:['@agent']}});
  const delivered=await f.engine.receive(f.message({fromMe:true,senders:['owner@lid'],text:'@agent summary'}));
  const result=await f.engine.request({cmd:'respond',deliveryId:delivered.deliveryId,message:'summary'});
  assert.equal(result.held,true);assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
});

test('ordinary fromMe conversation in another-person DM is not an agent request',async t=>{
  const f=deliveryFixture(t,{chat:'contact@lid',answerMode:'draft'});
  const result=await f.engine.receive(f.message({fromMe:true,senders:['owner@lid'],text:'ordinary conversation'}));assert.ok(result.ignored);assert.equal(f.asks.length,0);
});

test('another-person reply defaults to plain AI-labelled text without a return address',async t=>{
  const f=deliveryFixture(t),input=await f.engine.receive(f.message());await f.engine.request({cmd:'respond',deliveryId:input.deliveryId,message:'fixture answer'});
  assert.equal(f.sends.at(-1).text,'AI: fixture answer');assert.ok(!f.sends.at(-1).text.includes(f.target.id));assert.ok(!f.sends.at(-1).text.includes(f.target.host));
});

test('a saved mode applies to the owner; listen and tell-me never answer in that chat',async t=>{
 for(const mode of ['listen','tell-me','draft','answer']){
  const f=answerFixture(t,{answerMode:mode}),result=await f.e.receive(f.message({senders:['owner@lid']}));
  if(mode==='tell-me'){assert.equal(f.asks.length,0);assert.ok(f.sends.every(s=>s.chat==='owner@lid'));continue;}
  assert.equal(f.asks.length,1);assert.equal(f.e.state.deliveries[result.deliveryId].mode,mode);
  if(mode==='listen'){
   await assert.rejects(f.e.request({cmd:'respond',deliveryId:result.deliveryId,message:'unasked'}),{code:'CONTEXT_ONLY'});
   await f.e.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'reply '+result.deliveryId}));
  }
  await f.e.request({cmd:'respond',deliveryId:result.deliveryId,message:'fixture reply'});
  assert.equal(f.sends.some(s=>s.chat===f.rule.chat),mode==='answer');
 }
});

test('an owner swipe in an unruled shared chat can only produce a private draft',async t=>{
 const f=answerFixture(t);write(f.rulesFile,{version:1,rules:[],permissions:{[f.rule.chat]:{send:'allow'}}});
 const sent=await f.e.request({cmd:'send',chat:f.rule.chat,message:'confirmed initial message',target:f.target,confirmed:true});
 const incoming=await f.e.receive(f.message({fromMe:true,senders:['owner@lid'],quotedId:sent.id,text:'follow up'}));
 const response=await f.e.request({cmd:'respond',deliveryId:incoming.deliveryId,message:'agent answer'});
 assert.equal(response.held,true);assert.equal(f.sends.filter(s=>s.chat===f.rule.chat).length,1);assert.equal(f.sends.at(-1).chat,'owner@lid');
});

test('a chat can let its agent read the owner own messages as context, only when chosen',async t=>{
 const f=answerFixture(t,{triggers:{keywords:['@ai'],ownerContext:true},answerMode:'answer'});
 await f.e.receive(f.message({id:'ctx-1',senders:['owner@lid'],fromMe:true,text:'ask it to make an image',key:{id:'ctx-1',fromMe:true}}));
 assert.equal(f.asks.length,1);assert.match(f.asks[0][1],/ · listen · via main · reply [0-9a-f-]+\]/);
 const g=answerFixture(t,{triggers:{keywords:['@ai']},answerMode:'answer'});
 await g.e.receive(g.message({id:'ctx-2',senders:['owner@lid'],fromMe:true,text:'ask it to make an image'}));assert.equal(g.asks.length,0);
});

test('a note to the owner from a person agent says whose chat it is about',async t=>{
 const f=answerFixture(t,{label:'Helper chat'});const id='33333333-3333-4333-8333-333333333333';f.rule.target.id;
 const bundle=JSON.parse(fs.readFileSync(f.rulesFile));bundle.rules[0].target={kind:'live',agent:'codex',host:'local.invalid',id};write(f.rulesFile,bundle);
 await f.e.request({cmd:'send',chat:'owner@lid',message:'He asked for a picture.',target:{kind:'live',agent:'codex',host:'local.invalid',id},style:'stamped'});
 assert.match(f.sends.at(-1).text,/^`Codex · Helper chat`/);
});
