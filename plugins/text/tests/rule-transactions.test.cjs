require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const net=require('node:net');
const {Engine}=require('../engine/lib/engine.cjs');
const {digest}=require('../engine/lib/engine.cjs');
const {write}=require('../engine/lib/store.cjs');
const {read}=require('../engine/lib/store.cjs');
const {deliveryFixture,answerFixture,draftFixture}=require('./helpers/engine-fixtures.cjs');

test('saved help and send permissions are acted on without a new interview',async t=>{
  const f=deliveryFixture(t);write(f.options.rulesFile,{version:1,rules:[f.rule],permissions:{[f.rule.chat]:{help:'allow',send:'allow'}}});
  for(let i=0;i<3;i++)await f.engine.receive(f.message({text:'/help'}));
  assert.equal(Object.keys(f.engine.state.proposals).length,0);assert.equal(f.sends.length,3);
  await f.engine.request({cmd:'send',chat:f.rule.chat,message:'fixture',target:f.target});assert.equal(f.sends.length,4);
});

test('an offline peer remains pending while confirmed rules apply locally',async t=>{
  const f=deliveryFixture(t);f.config.machines=['local.invalid','peer.invalid'];f.options.forward=async()=>{throw Object.assign(new Error('fixture offline'),{code:'SSH_ACCEPTANCE_UNKNOWN'});};f.restart();
  const bundle={version:1,rules:[{...f.rule,label:'new label'}]},proposal=await f.engine.request({cmd:'rules-set',bundle});
  const result=await f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'confirm '+proposal.proposalId}));assert.deepEqual(f.engine.rules(),bundle);assert.deepEqual(result.pending,['peer.invalid']);
});

test('a peer behind a known pending update queues the next change, then catches up in order',async t=>{
  const f=deliveryFixture(t);f.config.machines=['local.invalid','peer.invalid'];let peer,offline=true;
  const forward=async(host,req)=>{if(offline)throw new Error('fixture offline');return (host==='peer.invalid'?peer:f.engine).request(req);};f.options.forward=forward;f.restart();
  const rulesFile=path.join(f.directory,'peer-rules.json');write(rulesFile,f.engine.rules());peer=new Engine({...f.options,forward,config:{...f.config,host:'peer.invalid'},rulesFile,stateFile:path.join(f.directory,'peer-state.json')});
  async function change(label){const bundle={version:1,rules:[{...f.rule,label}]},p=await f.engine.request({cmd:'rules-set',bundle});return f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'confirm '+p.proposalId}));}
  await change('first');offline=false;await change('second');assert.equal(f.engine.rules().rules[0].label,'second');await f.engine.retry();assert.equal(peer.rules().rules[0].label,'second');
});

test('a crash after owner confirmation but before prepare finishes keeps that ruling',async t=>{
  const f=deliveryFixture(t),bundle={version:1,rules:[{...f.rule,label:'approved change'}]},p=await f.engine.request({cmd:'rules-set',bundle});
  f.engine.state.prepared={id:p.proposalId,base:require('../engine/lib/engine.cjs').digest(f.engine.rules()),bundle,approvalId:'genuine-phone-control',coordinator:'local.invalid',at:Date.now()-180000};f.engine.save();f.restart();await f.engine.retry();
  assert.deepEqual(f.engine.rules(),bundle);assert.equal(f.engine.state.proposals[p.proposalId].status,'sent');
});

test('a rule for a known owner alias matches in the canonical owner chat',async t=>{
 const f=answerFixture(t,{chat:'owner-phone@s.whatsapp.net',private:true,allow:[]});f.config.owners.push(f.rule.chat);
 await f.e.receive(f.message({chat:'owner@lid',chatAliases:['owner@lid',f.rule.chat],senders:['owner@lid']}));assert.equal(f.asks.length,1);
});

test('mid-turn target choice: a fresh home retains the chosen role, permissions and identity',async t=>{
 const f=answerFixture(t),target={kind:'home',agent:'codex',host:f.config.host,cwd:f.directory,homeKey:'chosen-agent',rolePrompt:'The role and words chosen in this fixture conversation.',permissions:{sandbox:'read-only',approvalPolicy:'on-request'}};
 write(f.rulesFile,{version:1,rules:[{...f.rule,target}]});await f.e.receive(f.message());assert.ok(f.asks[0][1].includes(target.rolePrompt));assert.deepEqual(f.asks[0][0].permissions,target.permissions);
 f.restart();await f.e.receive(f.message());assert.deepEqual(f.asks[1][0],f.asks[0][0]);
});

test('mid-turn target choice: widening a shared target asks once and explains full access',async t=>{
 const f=answerFixture(t),bundle={version:1,rules:[{...f.rule,target:{...f.target,agent:'codex',sharedWithOwner:true}}]};
 const first=await f.e.request({cmd:'rules-set',bundle}),second=await f.e.request({cmd:'rules-set',bundle});assert.equal(first.proposalId,second.proposalId);assert.equal(f.sends.length,1);assert.match(f.sends[0].text,/full access/i);assert.match(f.sends[0].text,/fresh.*agent/i);
 assert.notDeepEqual(f.e.rules(),bundle);await f.e.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'confirm '+first.proposalId}));assert.deepEqual(f.e.rules(),bundle);
});

test('mid-turn gate: an agent-set confirmed flag cannot publish; only saved allow or genuine owner send can',async t=>{
 const f=answerFixture(t),held=await f.e.request({cmd:'send',chat:f.rule.chat,message:'requires the owner',target:f.target,confirmed:true});
 assert.equal(held.held,true);assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
 await assert.rejects(f.e.request({cmd:'approve',id:held.draftId,confirmed:true}),{code:'TRANSPORT_ONLY'});
 await f.e.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'send '+held.draftId}));assert.equal(f.sends.filter(s=>s.chat===f.rule.chat).length,1);
 write(f.rulesFile,{version:1,rules:[f.rule],permissions:{[f.rule.chat]:{send:'allow'}}});await f.e.request({cmd:'send',chat:f.rule.chat,message:'saved permission',target:f.target});assert.equal(f.sends.filter(s=>s.chat===f.rule.chat).length,2);
});

test('adding a name or wake word to a chat leaves an answer in flight free to go',async t=>{
 const f=answerFixture(t),input=await f.e.receive(f.message());
 write(f.rulesFile,{version:1,rules:[{...f.rule,named:{other:{...f.target,id:'22222222-2222-4222-8222-222222222222'}},triggers:{...(f.rule.triggers||{}),keywords:['@other']}}]});
 await f.e.request({cmd:'respond',deliveryId:input.deliveryId,message:'the finished answer'});
 assert.equal(Object.keys(f.e.state.failures).length,0);assert.ok(f.sends.some(s=>s.text.includes('the finished answer')));
});

test('a rule change reads as plain sentences, names every field, and is confirmed by a swipe',async t=>{
 const f=answerFixture(t),base=JSON.parse(fs.readFileSync(f.rulesFile)),bundle=JSON.parse(JSON.stringify(base)),rule=bundle.rules[0];
 rule.named={jobs:{kind:'live',agent:'claude',host:'local.invalid',id:'11111111-1111-4111-8111-111111111111'}};rule.style='plain';rule.expiresAt='2099-01-01T00:00:00.000Z';
 const held=await f.e.request({cmd:'rules-set',bundle});assert.equal(held.held,true);
 const text=f.sends.at(-1).text ?? f.sends.at(-1)[1] ?? JSON.stringify(f.sends.at(-1));
 assert.match(text,/@jobs goes to Claude session 11111111/);assert.match(text,/expiresAt changes/);assert.match(text,/Swipe-reply confirm to approve, or discard\./);
 assert.doesNotMatch(text,/"before"|\{\s*"chats"/);assert.ok(!text.includes(held.proposalId));
});

test('a change to a chat of only the owner applies at once and says so; another person keeps the confirm',async t=>{
 const f=answerFixture(t),base=JSON.parse(fs.readFileSync(f.rulesFile)),bundle=JSON.parse(JSON.stringify(base));
 const rule={chat:'mine@g.us',label:'Mine',private:true,target:f.target,triggers:{ownerEvery:true}};bundle.rules.push(rule);
 f.wa.members=async()=>({participants:[{id:'owner@lid'}]});
 const applied=await f.e.request({cmd:'rules-set',bundle});assert.equal(applied.applied,true);assert.ok(f.e.rules().rules.some(r=>r.chat==='mine@g.us'));assert.match(f.sends.at(-1).text,/Changed: Connect Mine/);
 const next=JSON.parse(JSON.stringify(bundle));next.rules.at(-1).label='Still mine';f.wa.members=async()=>({participants:[{id:'owner@lid'},{id:'friend@lid'}]});
 const held=await f.e.request({cmd:'rules-set',bundle:next});assert.equal(held.held,true);
});

test('approve, yes and ok work as a swipe on a change, and are ordinary words elsewhere',async t=>{
 const f=answerFixture(t),bundle=JSON.parse(fs.readFileSync(f.rulesFile));bundle.rules[0].style='plain';
 const held=await f.e.request({cmd:'rules-set',bundle}),quoted=Object.entries(f.e.state.sent).find(([,s])=>s.approvalId===held.proposalId)[0];
 await f.e.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'okay'}));assert.equal(f.e.state.proposals[held.proposalId].status,'held');
 await f.e.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'approve',quotedId:quoted,quotedOwn:true}));assert.notEqual(f.e.state.proposals[held.proposalId].status,'held');
});

test('the owner can save a choice to apply every rule change at once, with a note afterwards',async t=>{
 const f=answerFixture(t),bundle=JSON.parse(fs.readFileSync(f.rulesFile));f.config.confirmRuleChanges=false;bundle.rules[0].style='plain';
 const result=await f.e.request({cmd:'rules-set',bundle});assert.equal(result.applied,true);assert.equal(f.e.rules().rules[0].style,'plain');assert.match(f.sends.at(-1).text,/Changed: /);
});

test('a change to the same agent says what changed and names it by its id or as not started',async t=>{
 const f=answerFixture(t),bundle=JSON.parse(fs.readFileSync(f.rulesFile));f.config.confirmRuleChanges=false;
 const home={kind:'home',agent:'codex',host:'local.invalid',cwd:'/tmp/home-agent',homeKey:'family',rolePrompt:'Help.',permissions:{sandbox:'workspace-write',approvalPolicy:'never'}};
 bundle.rules[0].target=home;await f.e.request({cmd:'rules-set',bundle});
 const next=JSON.parse(JSON.stringify(bundle));next.rules[0].target.permissions.sandbox='danger-full-access';await f.e.request({cmd:'rules-set',bundle:next});
 const text=f.sends.at(-1).text;
 for(const meaning of [/Codex/i,/family/,/(?:not started|unstarted)/i,/(?:full|unrestricted) access/i,/(?:own|its) folder/i])assert.match(text,meaning);
 assert.equal(f.e.rules().rules[0].target.permissions.sandbox,'danger-full-access');
 f.e.state.homes[require('node:crypto').createHash('sha256').update(JSON.stringify(['local.invalid','codex','home','/tmp/home-agent','family'])).digest('hex')]='44444444-4444-4444-8444-444444444444';
 const again=JSON.parse(JSON.stringify(next));again.rules[0].target.rolePrompt='Help more.';await f.e.request({cmd:'rules-set',bundle:again});
 const notice=f.sends.at(-1).text;assert.match(notice,/family/);assert.match(notice,/44444444/);assert.match(notice,/role/i);
 assert.equal(f.e.rules().rules[0].target.rolePrompt,'Help more.');
});

test('a changed role reaches a running agent with its next message',async t=>{
 const f=answerFixture(t);await f.e.receive(f.message({id:'r1',text:'one'}));await f.e.receive(f.message({id:'r2',text:'two'}));
 assert.doesNotMatch(f.asks.at(-1)[1],/respond --stdin/);
 const key=Object.keys(f.e.state.briefed)[0];f.e.state.briefed[key].role='an older role';
 await f.e.receive(f.message({id:'r3',text:'three'}));assert.match(f.asks.at(-1)[1],/respond --stdin/);
});

test('a saved default lets agents send where asked, and a held draft can then go out; draft mode still holds',async t=>{
 const f=answerFixture(t,{answerMode:'answer',private:false});
 const held=await f.e.request({cmd:'send',chat:f.rule.chat,message:'update',target:f.target,style:'plain'});assert.equal(held.held,true);
 f.config.defaultSend='allow';
 const sent=await f.e.request({cmd:'send',chat:f.rule.chat,message:'update 2',target:f.target,style:'plain'});assert.ok(!sent.held);
 await f.e.request({cmd:'draft-send',draftId:held.draftId});assert.equal(f.e.state.drafts[held.draftId].status,'sent');
 const g=answerFixture(t,{answerMode:'draft'});g.config.defaultSend='allow';
 const kept=await g.e.request({cmd:'send',chat:g.rule.chat,message:'x',target:g.target,style:'plain'});assert.equal(kept.held,true);
 await assert.rejects(g.e.request({cmd:'draft-send',draftId:kept.draftId}),{code:'DRAFT_MODE'});
});

test('rule confirmation previews show access, exact script, host and every other changed authority field',async t=>{
  const f=draftFixture(t);const next={...f.r,allow:['stranger@lid'],expiresAt:'2099-01-01T00:00:00Z',style:'plain',commands:{'/usage':{type:'script',host:'box',argv:['/bin/sh','-c','sensitive-command'],allow:['stranger@lid']}}};
  await f.e.request({cmd:'rules-set',bundle:{version:1,rules:[next]}});
  const preview=f.sends[0].text;for(const value of ['stranger@lid','/bin/sh','sensitive-command','box','expiresAt','style'])assert.ok(preview.includes(value),value);
  assert.match(preview,/(?:change|before|from)/i);
  assert.deepEqual(f.e.rules().rules[0],f.r);
});

test('prepared inputs persist across restart and replay after a discarded transaction',async t=>{
  const f=draftFixture(t);const id='transaction';
  f.e.state.proposals[id]={id,type:'rules',status:'held',data:{base:digest(f.e.rules()),bundle:f.e.rules()}};
  f.e.state.prepared={id,at:Date.now(),coordinator:'local'};f.e.save();
  assert.equal((await f.receive({text:'queued input'})).queued,'rules-updating');assert.equal(f.asks.length,0);
  const restarted=new Engine(f.options);await restarted.request({cmd:'discard',id});await restarted.drainingDeferred;
  assert.equal(f.asks.length,1);assert.match(f.asks[0].p,/queued input/);assert.equal(Object.keys(restarted.state.deferred).length,0);
});

test('a stale peer prepare recovers from its coordinator decision without losing queued input',async t=>{
  const f=draftFixture(t);f.e.state.prepared={id:'old',at:Date.now()-180000,coordinator:'other',bundle:f.e.rules()};f.e.forward=async()=>({ok:true,status:'discarded'});f.e.save();
  await f.receive({text:'held while rules change'});await f.e.retry();await f.e.drainingDeferred;
  assert.equal(f.e.state.prepared,undefined);assert.equal(f.asks.length,1);
});

test('a session moved to another machine is told by where it went, not by its unchanged name twice',async t=>{
 // Seen 2026-12-03: "Dimelab: messages move from fmb1 (a7f374cd) to fmb1 (a7f374cd)." after a move.
 const f=answerFixture(t),bundle=JSON.parse(fs.readFileSync(f.rulesFile));f.config.confirmRuleChanges=false;
 const before=bundle.rules[0].target;bundle.rules[0].target={...before,host:'dual-a4500'};
 const result=await f.e.request({cmd:'rules-set',bundle});assert.equal(result.applied,true);
 const text=f.sends.at(-1).text;
 assert.match(text,new RegExp(`moved from ${before.host||'its machine'} to dual-a4500; messages follow it there`));
 assert.doesNotMatch(text,/messages move from/);
});
