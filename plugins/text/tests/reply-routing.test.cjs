require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const {digest}=require('../engine/lib/engine.cjs');
const {write}=require('../engine/lib/store.cjs');
const {read}=require('../engine/lib/store.cjs');
const {deliveryFixture,answerFixture,draftFixture}=require('./helpers/engine-fixtures.cjs');

test('a foreign quoted preview does not produce a competing approval error',async t=>{
  const f=deliveryFixture(t);f.config.homeHost='peer.invalid';const result=await f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],quotedId:'foreign-preview',text:'send'}));
  assert.equal(result.ignored,'foreign-approval');assert.equal(f.sends.length,0);
});

test('a matching migrated sent-index entry still addresses its known session name',async t=>{
  const f=deliveryFixture(t,{triggers:{keywords:['@agent']}});f.config.legacyHost=f.config.host;f.engine.state.sent['indexed-message']={id:'indexed-message',chat:f.rule.chat,session:'example/worker',text:'`example/worker`\n\nprevious answer',status:'sent',legacy:true};f.engine.save();
  await f.engine.receive(f.message({senders:['owner@lid'],text:'follow up',quotedId:'indexed-message',quotedOwn:true,quotedText:'`example/worker`\n\nprevious answer'}));assert.equal(f.asks.length,1);assert.equal(f.asks[0][0].id,'example/worker');
  const codex={...f.target,agent:'codex'};assert.deepEqual(require('../engine/lib/rules.cjs').indexedRoute({legacy:true,uuid:codex.id},{legacyTargets:{[codex.id]:codex}}),codex);
});

test('short hex words and numbered replies are agent input rather than approvals',async t=>{
 const f=answerFixture(t);write(f.rulesFile,{version:1,rules:[{...f.rule,chat:'owner@lid',private:true,allow:[]}]});
 const sent=await f.e.request({cmd:'send',chat:'me',message:'Choose option one or two',target:f.target});
 for(const text of ['ask dad','send 2','discard 1','reply bad','deny ace','send 5'])await f.e.receive(f.message({chat:'owner@lid',senders:['owner@lid'],quotedId:sent.id,text}));
 assert.equal(f.asks.length,6);assert.equal(f.sends.length,1);
});

test('a fresh agent signs its messages with its roster name and thread id',t=>{
 const f=answerFixture(t),target={kind:'home',agent:'codex',host:'local',cwd:'/tmp/agent',homeKey:'helper',rolePrompt:'r',permissions:{sandbox:'read-only',approvalPolicy:'never'}};
 f.e.state.homes[require('node:crypto').createHash('sha256').update(JSON.stringify(['local','codex','home','/tmp/agent','helper'])).digest('hex')]='33333333-3333-4333-8333-333333333333';
 const text=f.e.format('Here it is.','stamped',target);assert.match(text,/^`Codex · helper`\n/);assert.match(text,/_33333333-3333-4333-8333-333333333333_$/);
});

test('the not-routed hint comes only for this engine own frames, and in place in an owner-only chat',async t=>{
 const f=answerFixture(t),bundle=JSON.parse(fs.readFileSync(f.rulesFile));f.config.confirmRuleChanges=false;
 bundle.rules.push({chat:'mine@g.us',label:'Mine',private:true,target:f.target,triggers:{keywords:['@x']}});await f.e.request({cmd:'rules-set',bundle});
 const before=f.sends.length;
 await f.e.receive(f.message({id:'h1',chat:'mine@g.us',senders:['owner@lid'],text:'hello',quotedId:'not-ours',quotedText:'`other@box`\n\nhi'}));
 assert.equal(f.sends.length,before);
 f.e.state.sent.ours={chat:'mine@g.us',status:'sent'};
 await f.e.receive(f.message({id:'h2',chat:'mine@g.us',senders:['owner@lid'],text:'hello',quotedId:'ours',quotedText:'`fixture@box`\n\nhi'}));
 assert.equal(f.sends.at(-1).chat,'mine@g.us');assert.match(f.sends.at(-1).text,/not routed/);
});

test('unruled outsiders cannot gain an implicit answer mode by replying to a confirmed outbound message',async t=>{
  const f=draftFixture(t);const sent=await f.e.request({cmd:'send',chat:'mom@lid',message:'late',style:'plain',target:f.target,confirmed:true});
  const reply=await f.receive({chat:'mom@lid',senders:['mom@lid'],text:'call me',quotedOwn:true,quotedId:sent.id});
  assert.equal(reply.ignored,'not-allowed');assert.equal(f.asks.length,0);assert.equal(f.sends.length,1);
});

test('ordinary owner swipe-replies send/confirm/reply/discard reach their agent instead of being swallowed',async t=>{
  const f=draftFixture(t);const sent=await f.e.request({cmd:'send',chat:'owner@lid',message:'Should I send?',target:f.target});
  for(const text of ['send','confirm','reply','discard'])await f.receive({chat:'owner@lid',senders:['owner@lid'],text,quotedId:sent.id,quotedOwn:true});
  assert.equal(f.asks.length,4);
});
