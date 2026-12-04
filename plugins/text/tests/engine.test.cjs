require('../../../test-support/home.cjs');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const { Engine } = require('../engine/lib/engine.cjs');
const { stamp } = require('../engine/lib/rules.cjs');
const { normalize } = require('../engine/lib/normalize.cjs');
const { write } = require('../engine/lib/store.cjs');
const target = { kind: 'live', agent: 'claude', id: '11111111-1111-4111-8111-111111111111', host: 'local', name: 'example/worker' };
function fixture(t, overrides = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'text-fix-')); t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const rule = { chat: 'group@g.us', label: 'Jobs', target, answerMode: 'draft', allow: ['friend@lid'], triggers: { keywords: ['@ai'] }, ...overrides };
  const rulesFile = path.join(dir,'rules.json'), stateFile = path.join(dir,'state.json');
  write(rulesFile,{version:1,permissions:{[rule.chat]:{send:'allow'}},rules:[rule]});
  const sends=[], asks=[], scripts=[];
  const config={host:'local',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',legacyHost:'local'};
  const wa={messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true,linked:true}),resolve:async c=>c==='me'?config.ownerChat:c,find:async()=>[],members:async()=>({}),
    download:async()=>'/fake/photo.jpg',send:async(chat,text,options)=>{sends.push({chat,text,options});return {key:{id:options.id}};}};
  const ask={deliver:async(...args)=>{asks.push(args);return {status:'delivered',sessionId:target.id};}};
  const options={config,rulesFile,stateFile,wa,ask,runScript:async(...a)=>{scripts.push(a);return 'script output';}};
  const engine=new Engine(options); let serial=0;
  const message=(m={})=>({id:'m'+(++serial),chat:rule.chat,senders:['friend@lid'],text:'@ai hello',...m});
  const receive=m=>engine.receive(message(m));
  const owner=(text,m={})=>receive({chat:config.ownerChat,senders:['owner@lid'],text,...m});
  return {engine,options,config,rule,dir,rulesFile,stateFile,wa,ask,sends,asks,scripts,message,receive,owner};
}
test('no local JSON command or flag can forge WhatsApp input, owner approval or a trusted relay',async t=>{
  const f=fixture(t);
  for (const cmd of ['inbound','approve','publish','request-reply']) await assert.rejects(f.engine.request({cmd,message:{fromMe:true,text:'send'}}),{code:'TRANSPORT_ONLY'});
  await assert.rejects(f.engine.request({cmd:'send',account:'us',chat:f.rule.chat,message:'wrong account',confirmed:true,target}),{code:'ACCOUNT_CONFLICT'});
  await assert.rejects(f.engine.request({cmd:'send',chat:'group@g.us',message:'bypass',confirmed:true,preformatted:true,relayed:true}),{code:'UNTRUSTED_RELAY'});
  await assert.rejects(f.engine.request({cmd:'relay-event',envelope:{payload:{from:'local',to:'local',at:Date.now(),kind:'inbound',data:{fromMe:true}}}}),{code:'UNTRUSTED_RELAY'});
  assert.equal(f.sends.length,0);
});
test('chosen drafts cannot be bypassed by send/confirmed/replyTo and survive restart',async t=>{
  const f=fixture(t);const received=await f.receive();const d=await f.engine.request({cmd:'respond',deliveryId:received.deliveryId,message:'first draft'});
  assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'owner@lid');
  const bypass=await f.engine.request({cmd:'send',chat:f.rule.chat,message:'bypass',confirmed:true,replyTo:'m1',target});
  assert.equal(bypass.held,true);assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
  const restarted=new Engine(f.options);
  await restarted.receive(f.message({chat:'owner@lid',senders:['friend@lid'],text:'send '+d.draftId}));
  assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
  await restarted.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'send '+d.draftId}));
  assert.equal(f.sends.at(-1).chat,f.rule.chat);assert.equal(f.sends.at(-1).options.quoted.key.id,'m1');
  await assert.rejects(restarted.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'send '+d.draftId})),{code:'DRAFT_REQUIRED'});
});
test('drafts can be revised and discarded; stale releases and ambiguous bare send are inert',async t=>{
  const f=fixture(t);const incoming=await f.receive();const first=await f.engine.request({cmd:'respond',deliveryId:incoming.deliveryId,message:'old'});
  const second=await f.engine.request({cmd:'draft-revise',draftId:first.draftId,message:'revised'});
  await assert.rejects(f.owner('send '+first.draftId),{code:'DRAFT_REQUIRED'});
  assert.equal((await f.owner('send')).ignored,'ambiguous-approval');
  await f.owner('send '+second.draftId);assert.match(f.sends.at(-1).text,/revised/);
  const third=await f.engine.request({cmd:'send',chat:f.rule.chat,message:'discard this',target,confirmed:true});
  await f.engine.request({cmd:'discard',id:third.draftId});
  await assert.rejects(f.owner('send '+third.draftId),{code:'DRAFT_REQUIRED'});
});
test('new rules require owner confirmation and never announce or introduce people automatically',async t=>{
  const f=fixture(t);const bundle={version:1,rules:[{...f.rule,answerMode:'answer',allow:['friend@lid','new@lid']}]};
  const proposal=await f.engine.request({cmd:'rules-set',bundle,confirmed:true});
  assert.equal(f.engine.rules().rules[0].answerMode,'draft');assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
  await f.owner('confirm '+proposal.proposalId);assert.equal(f.engine.rules().rules[0].answerMode,'answer');
  assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
  const note=await f.engine.request({cmd:'announce',chat:f.rule.chat});
  assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
  await f.owner('send '+note.proposalId);assert.equal(f.sends.at(-1).chat,f.rule.chat);
  assert.doesNotMatch(f.sends.at(-1).text,/friend@lid|new@lid|11111111|local/);
});
test('help is proposed privately, contains no people/session/machine identifiers, and sends only after confirmation',async t=>{
  const f=fixture(t);const result=await f.receive({text:'/help'});
  assert.ok(result.held);assert.equal(f.asks.length,0);assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
  await f.owner('allow '+result.proposalId);
  const help=f.sends.at(-1);assert.equal(help.chat,f.rule.chat);assert.match(help.text,/Jobs/);assert.doesNotMatch(help.text,/friend@lid|11111111|local/);
});
test('tell-me notifies only; listen delivers context and answers only after the owner asks in their own chat',async t=>{
  const notify=fixture(t,{answerMode:'tell-me'});await notify.receive();
  assert.equal(notify.asks.length,0);assert.equal(notify.scripts.length,0);assert.equal(notify.sends[0].chat,'owner@lid');
  await assert.rejects(notify.engine.request({cmd:'send',chat:notify.rule.chat,message:'escape',confirmed:true,target}),{code:'CONTEXT_ONLY'});
  const f=fixture(t,{answerMode:'listen'});const incoming=await f.receive();
  await assert.rejects(f.engine.request({cmd:'respond',deliveryId:incoming.deliveryId,message:'too early'}),{code:'CONTEXT_ONLY'});
  await f.owner('reply '+incoming.deliveryId);assert.equal(f.asks.length,2);
  await f.engine.request({cmd:'respond',deliveryId:incoming.deliveryId,message:'requested answer'});
  assert.equal(f.sends.at(-1).chat,'owner@lid');
});
test('owner messages keep their chat mode despite expiry; expired external wiring stays closed',async t=>{
  const f=fixture(t,{answerMode:'tell-me',expiresAt:'2000-01-01T00:00:00Z'});
  assert.equal((await f.receive()).ignored,'expired');
  await f.receive({senders:['owner@lid']});assert.equal(f.asks.length,0);assert.equal(f.sends.at(-1).chat,'owner@lid');
});
test('delivery/script/media failures are visible privately and media failure retains the original text',async t=>{
  const f=fixture(t,{answerMode:'answer'});f.ask.deliver=async()=>{throw new Error('quota');};
  await assert.rejects(f.receive(),/quota/);assert.match(f.sends.at(-1).text,/Delivery failed.*quota/);assert.equal(f.sends.at(-1).chat,'owner@lid');
  f.ask.deliver=async(...args)=>{f.asks.push(args);return {status:'delivered'};};f.wa.download=async()=>{throw new Error('download refused');};
  await assert.rejects(f.receive({text:'@ai voice',media:{kind:'voice note',extension:'ogg'}}),{code:'MEDIA_INTAKE_FAILED'});
  assert.match(f.sends.at(-1).text,/voice.*download refused/);assert.match(f.sends.at(-1).text,/@ai voice/);assert.equal(f.asks.length,0);
  write(f.rulesFile,{version:1,rules:[{...f.rule,commands:{'/bad':{type:'script',host:'local',argv:['/bad']}}}]});
  f.engine.runScript=async()=>{throw new Error('script failed');};
  await assert.rejects(f.receive({text:'/bad',senders:['owner@lid']}),/script failed/);assert.match(f.sends.at(-1).text,/script failed/);
});
test('not-routed hint matches live trigger/rate and never spams ordinary chatter or third parties',async t=>{
  const f=fixture(t);await f.receive({chat:'mom@lid',senders:['owner@lid'],text:'dinner?'});assert.equal(f.sends.length,0);
  const quote=String.fromCharCode(96)+'unresolved'+String.fromCharCode(96);
  await f.receive({senders:['owner@lid'],text:'answer',quotedText:quote,quotedOwn:true});
  await f.receive({senders:['owner@lid'],text:'answer again',quotedText:quote,quotedOwn:true});
  await f.receive({senders:['owner@lid'],text:'other account',quotedText:quote,quotedOwn:false});
  assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'owner@lid');assert.doesNotMatch(f.sends[0].text,/@g.us/);
});
test('reactions and protocol events never route under every-message rules; captionless typed media does',async t=>{
  const f=fixture(t,{triggers:{every:true},answerMode:'answer'});
  for (const content of [{reactionMessage:{text:'👍'}},{protocolMessage:{type:0}},{senderKeyDistributionMessage:{}}]) {
    const m=normalize({key:{id:Math.random().toString(),remoteJid:f.rule.chat,participant:'friend@lid'},message:content},[]);
    assert.equal((await f.engine.receive(m)).ignored,'non-content');
  }
  await f.receive({text:'',media:{kind:'voice note',extension:'ogg'}});assert.match(f.asks[0][1],/Transcribe locally/);
});
test('swipe-replies win over commands and help, including live stamps predating the switch',async t=>{
  const f=fixture(t,{answerMode:'answer',commands:{'/usage':{type:'script',host:'local',argv:['/usr/bin/uptime']}}});
  for (const text of ['/usage','/help']) await f.receive({senders:['owner@lid'],text,quotedOwn:true,quotedText:'\x60example/worker\x60\n\nold message\n\n_'+target.id+'_'});
  assert.equal(f.asks.length,2);assert.equal(f.scripts.length,0);assert.equal(f.sends.length,0);
  assert.equal(f.asks[0][0].id,target.id);assert.match(f.asks[0][1],/old message/);
});
test('commands preserve literal arguments and script commands use no agent',async t=>{
  const f=fixture(t,{answerMode:'answer',commands:{'/usage':{type:'script',host:'local',argv:['/usr/bin/printf','%s']},'/review':{type:'instruction',host:'local',text:'Review project'}}});
  await f.receive({text:'/usage $(literal)',senders:['owner@lid']});assert.deepEqual(f.scripts[0],[['/usr/bin/printf','%s'],'$(literal)']);assert.equal(f.asks.length,0);
  await f.receive({text:'/review module',senders:['owner@lid']});assert.match(f.asks[0][1],/Review project/);assert.match(f.asks[0][1],/module/);
});
test('bounded agent work runs concurrently and an unresolved delivery never stalls a send',async t=>{
  const f=fixture(t,{answerMode:'answer',triggers:{every:true},named:{second:{...target,id:'22222222-2222-4222-8222-222222222222'}}});
  f.engine.pool.limit=2;const releases=[];let active=0,max=0;
  f.ask.deliver=async()=>{active++;max=Math.max(max,active);await new Promise(resolve=>releases.push(resolve));active--;return {status:'delivered'};};
  const first=f.receive({text:'first'}),second=f.receive({text:'@second second'}),third=f.receive({text:'third'});
  for(let i=0;i<20&&active<2;i++)await new Promise(resolve=>setImmediate(resolve));assert.equal(active,2);
  const sent=await f.engine.request({cmd:'send',chat:'me',message:'build done',style:'plain'});assert.ok(sent.id);assert.equal(active,2);
  releases.splice(0).forEach(resolve=>resolve());await new Promise(resolve=>setImmediate(resolve));releases.splice(0).forEach(resolve=>resolve());
  await Promise.all([first,second,third]);assert.equal(max,2);
});
test('agent refusals stay held even with the obsolete retry flag; only owner resend releases them',async t=>{
  const f=fixture(t);let fail=true,calls=0;
  f.ask.deliver=async()=>{calls++;if(fail){const e=new Error('offline before delivery');e.retryable=true;e.notDelivered=true;throw e;}return {status:'delivered'};};
  await assert.rejects(f.receive(),/offline/);assert.equal(f.engine.retryQueue.count(),0);
  fail=false;await f.engine.retry();assert.equal(calls,1);
  const held=Object.values(f.engine.state.failures)[0];await f.owner('resend '+held.id);assert.equal(calls,2);
  f.ask.deliver=async()=>{throw new Error('quota');};await assert.rejects(f.receive(),/quota/);assert.equal(f.engine.retryQueue.count(),0);
});
test('state retains capped stubs instead of full Baileys thumbnails, and dedupes after restart',async t=>{
  const f=fixture(t);for(let i=0;i<650;i++) await f.receive({id:'noise'+i,text:'ordinary',raw:{thumbnail:'x'.repeat(20000)}});
  const saved=JSON.parse(fs.readFileSync(f.stateFile));assert.ok(Object.keys(saved.inbound).length<=600);assert.doesNotMatch(JSON.stringify(saved),/thumbnail/);
  const restarted=new Engine(f.options);assert.equal((await restarted.receive(f.message({id:'noise649',text:'ordinary'}))).duplicate,true);
});
test('quoted context omits visible messages of any age and includes absent messages in full',async t=>{
  const f=fixture(t,{answerMode:'answer'});const probes=[];
  f.ask.inspect=async(_target,probe)=>{if(probe)probes.push(probe);return {quoteInContext:true};};
  const first=await f.engine.request({cmd:'send',chat:f.rule.chat,confirmed:true,target,message:'first body',media:{kind:'file',name:'report.pdf',data:'YWJj'}});
  const latest=await f.engine.request({cmd:'send',chat:f.rule.chat,confirmed:true,target,message:'latest body'});
  await f.receive({quotedId:latest.id,quotedOwn:true,quotedText:f.sends.at(-1).text,text:'@ai newest'});assert.doesNotMatch(f.asks.at(-1)[1],/Replying to/);
  f.engine.state.sent[first.id].ts-=1000;
  await f.receive({quotedId:first.id,quotedOwn:true,quotedText:'first body',text:'@ai older'});assert.doesNotMatch(f.asks.at(-1)[1],/Replying to|first body|report.pdf/);
  assert.equal(probes.at(-1).messageId,first.id);assert.equal(probes.at(-1).text,'first body');
  f.ask.inspect=async()=>({quoteInContext:false});
  await f.receive({quotedId:first.id,quotedOwn:true,quotedText:'first body',text:'@ai compacted'});assert.match(f.asks.at(-1)[1],/first body/);assert.match(f.asks.at(-1)[1],/report.pdf/);assert.doesNotMatch(f.asks.at(-1)[1],/_11111111/);
  assert.match(f.asks[0][1],/\[WhatsApp · .* · answer · via main · reply [0-9a-f-]+\]/);
});

test('unreadable history includes the complete sent body after restart',async t=>{
  const f=fixture(t,{answerMode:'answer'}),body='long answer\n'.repeat(2200)+'final line';
  const sent=await f.engine.request({cmd:'send',chat:f.rule.chat,confirmed:true,target,message:body});
  assert.ok(f.engine.state.sent[sent.id].text.includes(body));
  f.ask.inspect=async()=>{throw new Error('history unavailable');};
  const restarted=new Engine(f.options);
  await restarted.receive(f.message({quotedId:sent.id,quotedOwn:true,quotedText:'short bubble',text:'follow up'}));
  assert.ok(f.asks.at(-1)[1].includes(body));assert.doesNotMatch(f.asks.at(-1)[1],/before your context was compacted/);
});

test('header none preserves the exact body in both quote probe and fallback',async t=>{
  const f=fixture(t,{answerMode:'answer'}),body='*Do not deploy*\n\nUse staging.';let probe;
  const sent=await f.engine.request({cmd:'send',chat:f.config.ownerChat,confirmed:true,target,header:'none',message:body});
  f.ask.inspect=async(_target,p)=>{if(p)probe=p;return {quoteInContext:null};};
  await f.receive({chat:f.config.ownerChat,senders:['owner@lid'],quotedId:sent.id,quotedOwn:true,quotedText:body,text:'follow up'});
  assert.equal(probe.text,body);
  assert.ok(f.asks.at(-1)[1].includes(body));
  assert.equal(f.engine.state.sent[sent.id].body,body);
});

for(const agent of ['claude','codex'])test(`${agent}: a labelled video send probes its unlabelled body against native receipt evidence`,async t=>{
  const actualTarget={...target,agent},f=fixture(t,{answerMode:'answer',target:actualTarget});
  const body=('The complete video message.\n'+'Detailed explanation. '.repeat(60)).slice(0,1020);
  const sent=await f.engine.request({cmd:'send',chat:f.rule.chat,target:actualTarget,style:'plain',message:body,media:{kind:'video',name:'demo.mp4',data:'YWJj'}});
  const hit=f.engine.state.sent[sent.id];assert.equal(hit.body,body);assert.notEqual(hit.sourceText,body);assert.ok(hit.sourceText.includes(body));
  const command="MSG=$(cat <<'EOF'\n"+body+'\nEOF\n)\ntimeout 120 node ~/.devdroid/text/runtime/scripts/text.cjs send owner@lid "$MSG" --video /tmp/demo.mp4; echo rc=$?';
  const output=JSON.stringify({ok:true,id:sent.id})+'\nrc=0';
  const rows=agent==='claude'?[
    {type:'system',subtype:'compact_boundary',uuid:'boundary',timestamp:'2026-10-25T12:00:00Z'},
    {type:'assistant',uuid:'call',parentUuid:'boundary',message:{content:[{type:'tool_use',id:'tool1',input:{command}}]}},
    {type:'user',uuid:'result',parentUuid:'call',message:{content:[{type:'tool_result',tool_use_id:'tool1',content:output}]}}
  ]:[{type:'compacted',timestamp:'2026-10-25T12:00:00Z',payload:{replacement_history:[]}},
    {type:'response_item',payload:{type:'function_call',call_id:'tool1',arguments:JSON.stringify({cmd:command})}},
    {type:'response_item',payload:{type:'function_call_output',call_id:'tool1',output}}];
  const file=path.join(f.dir,agent==='claude'?`.claude/projects/fixture/${target.id}.jsonl`:`.codex/sessions/rollout-${target.id}.jsonl`);
  fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,rows.map(JSON.stringify).join('\n')+'\n');
  const scripts=path.resolve(__dirname,'../../session-tools/skills/ask/scripts');let observed;
  f.ask.inspect=async(_target,probe)=>{
    if(!probe)return {compactedAt:1792929600000};
    assert.equal(probe.text,body);assert.equal(probe.messageId,sent.id);
    observed=JSON.parse(require('node:child_process').execFileSync('python3',['-c',`import sys,json;sys.path.insert(0,${JSON.stringify(scripts)});from context_history import inspect_history;print(json.dumps(inspect_history(${JSON.stringify(target.id)},${JSON.stringify(agent)},json.load(sys.stdin))))`],{input:JSON.stringify(probe),env:{...process.env,HOME:f.dir,CODEX_HOME:path.join(f.dir,'.codex')},encoding:'utf8'}));
    return observed;
  };
  await f.receive({quotedId:sent.id,quotedOwn:true,quotedText:hit.text,text:'@ai follow up'});
  assert.equal(observed.quoteInContext,true);assert.doesNotMatch(f.asks.at(-1)[1],/Replying to|Detailed explanation\./);
});

test('ordinary input does not inspect quote history',async t=>{
  const f=fixture(t,{answerMode:'answer'});const probes=[];
  f.ask.inspect=async(_target,probe)=>{probes.push(probe);return {compactedAt:0};};
  await f.receive();assert.deepEqual(probes,[undefined]);
});

test('ordinary input restores full briefing and saved role after compaction',async t=>{
  const role='Fixture role: verify staging before release.',f=fixture(t,{answerMode:'answer',target:{...target,rolePrompt:role}});let compactedAt=0;
  f.ask.inspect=async(_target,probe,anchor)=>{assert.equal(probe,undefined);return {compactedAt,since:anchor?.id,briefingMarker:anchor?.marker,compactedSince:!!compactedAt};};
  await f.receive();await f.receive();assert.ok(!f.asks.at(-1)[1].includes(role));assert.doesNotMatch(f.asks.at(-1)[1],/respond --stdin/);
  compactedAt=Date.now()+1000;await f.receive();
  const prompt=f.asks.at(-1)[1];assert.match(prompt,/never interpolate WhatsApp content/);assert.ok(prompt.includes(role));assert.match(prompt,/Feed JSON/);
});

test('unknown compaction restores the briefing on ordinary input',async t=>{
  const f=fixture(t,{answerMode:'answer'});f.ask.inspect=async()=>({compactedAt:null});
  await f.receive();await f.receive();assert.match(f.asks.at(-1)[1],/never interpolate WhatsApp content/);
});

test('continuity at inspection controls briefing despite compaction just before admission',async t=>{
  const f=fixture(t,{answerMode:'answer'});let admissions=0;
  f.ask.inspect=async(_target,_probe,anchor)=>({compactedAt:0,since:anchor?.id,briefingMarker:anchor?.marker,compactedSince:anchor?false:null});
  f.ask.deliver=async(_target,prompt)=>{
    assert.equal(prompt.includes('respond --stdin'),admissions===0);admissions++;
    return {status:'delivered'};
  };
  await f.receive();await f.receive();assert.equal(admissions,2);
});
test('owner aliases and plain-message return targets stay exact',async t=>{
  const f=fixture(t,{chat:'friend@s.whatsapp.net',answerMode:'answer'});
  const incoming=await f.receive({chat:'friend@lid',chatAliases:['friend@lid','friend@s.whatsapp.net'],text:'@ai hi'});assert.ok(incoming.deliveryId);
  const sent=await f.engine.request({cmd:'send',chat:f.rule.chat,style:'plain',confirmed:true,target,message:'plain answer'});
  await f.receive({quotedId:sent.id,quotedOwn:true,text:'follow up'});assert.equal(f.asks.length,2);assert.equal(f.asks[1][0].id,target.id);
});
test('project-group notifications follow the chosen stamped style; userChat cannot bypass draft mode',async t=>{
  const f=fixture(t,{private:true,answerMode:'answer',style:'stamped'});
  await f.engine.request({cmd:'send',chat:f.rule.chat,confirmed:true,target,message:'project update'});
  assert.match(f.sends[0].text,/^`Claude( · [^`]+)?`\n/);
  write(f.rulesFile,{version:1,rules:[{...f.rule,answerMode:'draft'}]});f.config.userChat=f.rule.chat;
  const held=await f.engine.request({cmd:'send',chat:f.rule.chat,confirmed:true,target,message:'must wait'});
  assert.ok(held.held);assert.equal(f.sends.at(-1).chat,'owner@lid');
});
test('restart catch-up uses installation boundary and message keys for out-of-order input',async t=>{
  const f=fixture(t,{answerMode:'answer',triggers:{every:true}});const initial=f.engine.state.firstSeenAt;
  const message=m=>f.message({text:'hello',...m});
  await f.engine.receive(message({id:'newer',timestamp:initial+10}));await f.engine.receive(message({id:'concurrent-older',timestamp:initial+5}));assert.equal(f.asks.length,2);
  const restarted=new Engine(f.options);
  await restarted.receive(message({id:'unhandled-backlog',timestamp:initial+5}));assert.equal(f.asks.length,3);
  assert.equal((await restarted.receive(message({id:'newer',timestamp:initial+10}))).duplicate,true);
  await restarted.receive(message({id:'after-downtime',timestamp:initial+20}));assert.equal(f.asks.length,4);
});
module.exports={fixture,target};
test('with a notice chat, the engine posts its notices there and accepts approvals there, never in the owner chat',async t=>{
  const f=fixture(t,{answerMode:'answer'});f.config.noticeChat='notices@g.us';f.ask.deliver=async()=>{throw new Error('quota');};
  await assert.rejects(f.receive(),/quota/);
  assert.match(f.sends.at(-1).text,/Delivery failed.*quota/);assert.equal(f.sends.at(-1).chat,'notices@g.us');
  assert.ok(f.sends.every(s=>s.chat!=='owner@lid'));
  assert.equal(f.engine.ownerSpace('notices@g.us'),true);assert.equal(f.engine.ownerSpace('group@g.us'),false);
});
test('group-add only adds the owner\'s own accounts',async t=>{
  const f=fixture(t);const added=[];f.wa.addToGroup=async(chat,p)=>{added.push([chat,p]);return {chat,added:p};};
  await assert.rejects(f.engine.request({cmd:'group-add',chat:'notices@g.us',participant:'stranger@s.whatsapp.net'}),{code:'NOT_OWNER'});
  assert.equal((await f.engine.request({cmd:'group-add',chat:'notices@g.us',participant:'owner@lid'})).added,'owner@lid');
  assert.deepEqual(added,[['notices@g.us','owner@lid']]);
});
test('an agent can close a delivery that needs no answer, with its reason and nothing posted',async t=>{
  const f=fixture(t,{answerMode:'answer'});await f.receive();
  const id=Object.keys(f.engine.state.deliveries).at(-1), sent=f.sends.length;
  await assert.rejects(f.engine.request({cmd:'respond-none',deliveryId:id,reason:'no'}),{code:'REASON_REQUIRED'});
  assert.equal((await f.engine.request({cmd:'respond-none',deliveryId:id,reason:'an echo of our own post'})).closed,id);
  assert.equal(f.sends.length,sent);assert.equal(f.engine.state.deliveries[id].noResponse.reason,'an echo of our own post');
  await assert.rejects(f.engine.request({cmd:'respond',deliveryId:id,message:'late'}),{code:'ALREADY_RESPONDED'});
});
test('a script command can run longer and reply with the image it names on its first line',async t=>{
  const img=path.join(fs.mkdtempSync(path.join(os.tmpdir(),'text-img-')),'usage.png');fs.writeFileSync(img,'png bytes');
  const f=fixture(t,{answerMode:'answer',commands:{'/usage':{type:'script',host:'local',argv:['/usr/bin/true'],timeoutSeconds:300,image:'first-line'}}});
  f.options.runScript=async(argv,args,opts)=>{f.scripts.push([argv,args,opts]);return img+'\nSeats under 90%: one, two.';};f.engine.runScript=f.options.runScript;
  await f.receive({senders:['owner@lid'],text:'/usage'});
  assert.equal(f.scripts.at(-1)[2].timeoutSeconds,300);
  const sent=f.sends.at(-1);assert.match(sent.text,/Seats under 90%/);assert.equal(sent.options.media.kind,'image');assert.equal(sent.options.media.name,'usage.png');
});
test('script timeouts and image settings are validated',async t=>{
  const {validate:validateRules}=require('../engine/lib/rules.cjs');
  const bundle=c=>({version:1,rules:[{chat:'g@g.us',label:'G',target,answerMode:'answer',commands:{'/x':{type:'script',host:'local',argv:['/bin/true'],...c}}}]});
  for (const bad of [{timeoutSeconds:0},{timeoutSeconds:601},{image:'last-line'}]) assert.throws(()=>validateRules(bundle(bad)),{code:'INVALID_COMMAND'});
});
test('all stamped agents carry their roster name',async t=>{
  const id='11111111-1111-4111-8111-111111111111';
  assert.ok(stamp({kind:'live',agent:'claude',host:'local',id},'devdroid-07','hi').startsWith('`Claude · devdroid-07`\n'));
  assert.ok(stamp({kind:'home',agent:'codex',host:'local',id,homeKey:'helper'},'helper','hi',{},'Family (US)').startsWith('`Codex · helper`\n'));
  assert.ok(stamp({kind:'home',agent:'codex',host:'local',id,homeKey:'helper'},'helper','hi').startsWith('`Codex · helper`\n'));
});
test('shared help starts with an approved introduction and keeps its generated commands',async t=>{
  const f=fixture(t,{aiName:'Helper',answerMode:'answer'}),bundle=f.engine.rules();bundle.permissions['group@g.us'].help='allow';bundle.rules[0].helpIntro='I help this group organize its project.';
  const p=await f.engine.request({cmd:'rules-set',bundle});assert.equal(p.held,true);assert.equal(f.engine.rules().rules[0].helpIntro,undefined);
  assert.match(f.sends.at(-1).text,/I help this group organize its project/);assert.equal(f.sends.filter(s=>s.chat==='group@g.us').length,0);
  await f.owner('confirm '+p.proposalId);await f.receive({text:'/help'});
  const shared=f.sends.at(-1);assert.equal(shared.chat,'group@g.us');assert.match(shared.text,/^Helper — I help this group organize its project\.\n\nJobs:/);assert.match(shared.text,/Commands: \/help/);
  const {help}=require('../engine/lib/rules.cjs');assert.doesNotMatch(help(bundle.rules[0],{owner:true}),/I help this group/);
});
test('an introduction in a new shared rule is previewed and still asks when automatic rule changes are enabled',async t=>{
  const f=fixture(t);f.config.confirmRuleChanges=false;const bundle=f.engine.rules();bundle.rules.push({...f.rule,chat:'new@g.us',aiName:'Helper',helpIntro:'Ask me about the project.'});
  const p=await f.engine.request({cmd:'rules-set',bundle});assert.equal(p.held,true);assert.match(f.sends.at(-1).text,/\/help starts with "Ask me about the project\."/);
});
test('help introductions validate a short single line and use shared-help privacy filtering',()=>{
  const {validate,help}=require('../engine/lib/rules.cjs'),rule={chat:'project@g.us',target,answerMode:'answer'};
  for(const intro of ['', 'a'.repeat(121),'one\ntwo','one\rtwo','```',123])assert.throws(()=>validate({version:1,rules:[{...rule,helpIntro:intro}]}),{code:'INVALID_HELP_INTRO'});
  validate({version:1,rules:[{...rule,helpIntro:'a'.repeat(120)}]});
  const output=help({...rule,helpIntro:'Agent '+target.id+' for +15555555555.'},{shared:true});assert.ok(output.startsWith('Agent [private] for [private].'));assert.ok(!output.includes(target.id));
});
test('group-create starts the group with the owner\'s reading account',async t=>{
  const f=fixture(t);const made=[];f.wa.createGroup=async(subject,people)=>{made.push(people);return {id:'g@g.us',name:subject};};
  const proposal=await f.engine.request({cmd:'group-create',subject:'Paper'});assert.equal(made.length,0);
  await f.owner('confirm '+proposal.proposalId);
  assert.deepEqual(made,[[f.config.ownerChat]]);
});
test('a wake word counts anywhere in the message, as a whole word',async t=>{
  const f=fixture(t,{answerMode:'answer',allow:[]});
  for (const text of ['can you find the link @ai','@ai: find it','find it @ai.']) {await f.receive({senders:['owner@lid'],text});}
  const before=f.asks.length;
  for (const text of ['write to email@ai.invalid','tell @aim about it','no wake word here']) await f.receive({senders:['owner@lid'],text});
  assert.equal(before,3);assert.equal(f.asks.length,3);
});
test('a linked machine sends read ticks through the owning engine',async t=>{
  const f=fixture(t);const marked=[];f.wa.markRead=async key=>marked.push(key);
  await assert.rejects(f.engine.request({cmd:'mark-read',key:{id:'x'}}),{code:'INVALID_REQUEST'});
  assert.equal((await f.engine.request({cmd:'mark-read',key:{id:'ABCDEF1234',remoteJid:'group@g.us',participant:'owner@lid'}})).ok,true);
  assert.deepEqual(marked,[{remoteJid:'group@g.us',id:'ABCDEF1234',participant:'owner@lid',fromMe:false}]);
  const calls=[];const {proxy}=require('../engine/lib/proxy.cjs');
  const p=proxy({host:'local',directory:'/unused',send:async(host,payload)=>{calls.push(payload);return {ok:true};}});
  await p.markRead({id:'ABCDEF1234',remoteJid:'group@g.us'});assert.equal(calls[0].cmd,'mark-read');
});
test('notices about the owner\'s own private group stay in that group; other chats use the notice chat',async t=>{
  const f=fixture(t,{answerMode:'answer',private:true,allow:[]});f.config.noticeChat='notices@g.us';
  f.ask.deliver=async()=>{throw new Error('quota');};
  await assert.rejects(f.receive({senders:['owner@lid'],text:'@ai status'}),/quota/);
  assert.match(f.sends.at(-1).text,/Delivery failed.*quota/);assert.equal(f.sends.at(-1).chat,'group@g.us');
  assert.equal(f.engine.noticeChat('elsewhere@g.us'),'notices@g.us');assert.equal(f.engine.ownerSpace('group@g.us'),true);
});
test('an approved project group sends the owner\'s plain messages to its agent',async t=>{
  const f=fixture(t);f.wa.createGroup=async subject=>({id:'new@g.us',name:subject});
  const target={kind:'live',agent:'claude',host:'local',id:'11111111-1111-4111-8111-111111111111'};
  const proposed=await f.engine.request({cmd:'group-create',subject:'Lab',target});
  const made=await f.owner('confirm '+proposed.proposalId);
  assert.deepEqual(made.listener,target);
  const rule=f.engine.rules().rules.find(r=>r.chat==='new@g.us');
  assert.equal(rule.private,true);assert.deepEqual(rule.triggers,{ownerEvery:true});assert.deepEqual(rule.target,target);
  const quiet=await f.engine.request({cmd:'group-create',subject:'Quiet',target,listen:false});await f.owner('confirm '+quiet.proposalId);
  assert.equal(f.engine.rules().rules.filter(r=>r.label==='Quiet').length,0);
});
test('at the screen, the owner approves in a window; away or unanswered, it goes to WhatsApp',async t=>{
  const f=fixture(t);const asked=[];let present=true,answer='Allow';
  f.engine.screen={present:async()=>present,ask:async(title,message,buttons)=>{asked.push(buttons);return answer;}};
  const notices=()=>f.sends.filter(s=>s.chat===f.config.ownerChat).map(s=>s.text);
  const bundle=f.engine.rules();bundle.rules=bundle.rules.map(r=>({...r,label:'Renamed'}));
  const r1=await f.engine.request({cmd:'rules-set',bundle});
  assert.equal(r1.asking,'screen');await Promise.all(f.engine.windows);
  assert.deepEqual(asked.at(-1),["Don't allow",'Allow']);assert.equal(f.engine.rules().rules[0].label,'Renamed');
  assert.ok(!notices().some(n=>n.includes('Swipe-reply')),'no WhatsApp question while at the screen');
  answer=null;const p=await f.engine.propose('send',{chat:'group@g.us',text:'hi'},'Post this?','send');
  assert.equal(p.asking,'screen');await Promise.all(f.engine.windows);
  assert.ok(notices().some(n=>n.includes('Post this?')),'unanswered goes to WhatsApp');
  present=false;const q=await f.engine.propose('send',{chat:'group@g.us',text:'hi'},'Post that?','send');
  assert.equal(q.asking,'whatsapp');
  answer="Don't post";present=true;const d=await f.engine.propose('send',{chat:'group@g.us',text:'hi'},'Post again?','send');
  await Promise.all(f.engine.windows);assert.equal(f.engine.state.proposals[d.proposalId].status,'discarded');
});
const swipe={quotedOwn:true,quotedText:'\x60example/worker\x60\n\nold message\n\n_'+target.id+'_'};
test('the owner renames a swiped session in place and sees its new stamp',async t=>{
  const f=fixture(t,{private:true,allow:[],answerMode:'answer'}),renames=[];
  f.ask.rename=async(t,name)=>{renames.push([t.id,name]);return {sessionId:t.id,name,previous:'example/worker'};};
  f.engine.state.origins['claude:'+target.id]={...target};
  await f.receive({...swipe,senders:['owner@lid'],text:'/rename shiny'});
  assert.deepEqual(renames,[[target.id,'shiny']]);assert.equal(f.engine.state.origins['claude:'+target.id].name,'shiny');assert.equal(f.asks.length,0);
  const said=f.sends.at(-1);assert.equal(said.chat,f.rule.chat);assert.ok(said.text.startsWith('\x60Claude · shiny\x60\n\nRenamed from example/worker to shiny.'));
  assert.equal(Object.values(f.engine.state.sent).at(-1).target.id,target.id);
  await f.receive({...swipe,senders:['owner@lid'],text:'/rename'});assert.match(f.sends.at(-1).text,/Give the new name/);
  // Unaddressed in a chat that goes to one agent and only the owner reads, /rename renames that agent.
  await f.receive({senders:['owner@lid'],text:'/rename loose'});assert.match(f.sends.at(-1).text,/Renamed from .* to loose/);
  assert.equal(renames.length,2);
  f.ask.rename=async()=>{throw Object.assign(new Error('no session record found for '+target.id),{code:'RENAME_FAILED'});};
  await f.receive({...swipe,senders:['owner@lid'],text:'/rename again'});
  assert.match(f.sends.at(-1).text,/Could not rename that session: no session record found for its id/);assert.doesNotMatch(f.sends.at(-1).text,/11111111/);
});
test('a rename from someone else in a group reaches neither ask nor the agent',async t=>{
  const f=fixture(t,{answerMode:'answer',named:{codex:{...target,agent:'codex',id:'22222222-2222-4222-8222-222222222222'}}}),renames=[];
  f.ask.rename=async(...a)=>{renames.push(a);return {name:'x'};};
  f.engine.state.sent.A1B2C3D4E5F60718={id:'A1B2C3D4E5F60718',chat:f.rule.chat,text:'old message',target,status:'sent'};
  assert.equal((await f.receive({quotedId:'A1B2C3D4E5F60718',quotedText:'old message',senders:['friend@lid'],text:'/rename taken'})).ignored,'rename-not-allowed');
  assert.equal((await f.receive({senders:['friend@lid'],text:'@codex /rename taken'})).ignored,'rename-not-allowed');
  assert.equal(renames.length+f.asks.length+f.sends.length,0);
  await f.receive({senders:['owner@lid'],text:'@codex /rename taken'});
  assert.equal(renames.length,1);assert.equal(renames[0][0].agent,'codex');assert.match(f.sends.at(-1).text,/Renamed to x/);
});
test('owner /help in a chat only they read lists what they can do there, without a permission question',async t=>{
  const f=fixture(t,{private:true,allow:[],answerMode:'answer',label:'Desk',commands:{'/usage':{type:'script',host:'local',argv:['/usr/bin/uptime']}}});
  f.ask.inspect=async t=>({name:t.id===target.id?'example/worker':undefined});
  await f.receive({senders:['owner@lid'],text:'/help'});
  const shown=f.sends.at(-1);assert.equal(shown.chat,f.rule.chat);assert.equal(f.sends.length,1);
  // Approvals work in a private chat too, so its help names them.
  for(const part of [/^AI: Only you are in this chat/,/example\/worker \(Claude on local\)/,/\/rename/,/\/help, \/usage/,/Approvals:/])assert.match(shown.text,part);
  await f.owner('/help');assert.equal(f.sends.at(-1).chat,'owner@lid');assert.match(f.sends.at(-1).text,/Approvals:/);
});
test('a chat with other people shows the AI under the label chosen for it, never a session name or id',async t=>{
  const f=fixture(t,{answerMode:'answer',aiName:'robo AI'});
  await f.engine.request({cmd:'send',chat:'group@g.us',message:'hello all'});
  assert.match(f.sends.at(-1).text,/^robo AI — hello all/);
  await f.engine.request({cmd:'send',chat:'group@g.us',message:'from a session',target,style:'stamped',name:'example/worker'});
  assert.equal(f.sends.at(-1).text,'robo AI — from a session');
  const incoming=await f.receive();await f.engine.request({cmd:'respond',deliveryId:incoming.deliveryId,message:'an answer'});
  assert.equal(f.sends.at(-1).text,'robo AI — an answer');
  // The owner's own chat keeps the general prefix.
  await f.engine.request({cmd:'send',chat:'me',message:'for you'});assert.match(f.sends.at(-1).text,/^AI: for you/);
  const bundle=f.engine.rules();bundle.rules[0].aiName='bad\nname';
  await assert.rejects(f.engine.request({cmd:'rules-set',bundle}),{code:'INVALID_AI_NAME'});
  // Setup asks the label for every new chat with other people.
  const next=f.engine.rules();next.rules.push({chat:'other@g.us',label:'Other',target,answerMode:'answer',triggers:{keywords:['@ai']}});
  await assert.rejects(f.engine.request({cmd:'rules-set',bundle:next}),{code:'AI_NAME_REQUIRED'});
  next.rules.at(-1).aiName='Other AI';assert.ok((await f.engine.request({cmd:'rules-set',bundle:next})).held);
});
test('a message header is the chat label, the owner\'s own text or none; words the owner did not write go header-less only after "send this?"',async t=>{
  const f=fixture(t,{answerMode:'answer',aiName:'robo AI'});
  await f.engine.request({cmd:'send',chat:'group@g.us',message:'scheduled note',header:'label'});assert.equal(f.sends.at(-1).text,'robo AI — scheduled note');
  await f.engine.request({cmd:'send',chat:'group@g.us',message:'scheduled note',header:{text:'Reminder'}});assert.equal(f.sends.at(-1).text,'Reminder — scheduled note');
  await assert.rejects(f.engine.request({cmd:'send',chat:'group@g.us',message:'x',header:{text:'two\nlines'}}),{code:'INVALID_HEADER'});
  // The owner's own chat needs no confirm.
  await f.engine.request({cmd:'send',chat:'me',message:'just for me',header:'none'});assert.equal(f.sends.at(-1).text,'just for me');
  // An agent's words with no header wait for the owner, whatever the send permission.
  const sent=f.sends.length,held=await f.engine.request({cmd:'send',chat:'group@g.us',message:'agent wording',header:'none',target});
  assert.ok(held.held);assert.equal(f.sends.length,sent+1);assert.equal(f.sends.at(-1).chat,'owner@lid');
  assert.match(f.sends.at(-1).text,/(?:no|without).*header/i);
  assert.match(f.sends.at(-1).text,/(?:not.*your.*words|agent.*wording)/i);
  await assert.rejects(f.engine.request({cmd:'draft-send',draftId:held.draftId}),{code:'CONFIRM_REQUIRED'});
  await f.owner('send '+held.draftId);assert.equal(f.sends.at(-1).chat,'group@g.us');assert.equal(f.sends.at(-1).text,'agent wording');
  // Once confirmed, the same words are the owner's; so are words from one of the owner's own messages.
  await f.engine.request({cmd:'send',chat:'group@g.us',message:'agent wording',header:'none',target});assert.equal(f.sends.at(-1).text,'agent wording');
  await f.owner('text the group for me: running ten minutes late');
  await f.engine.request({cmd:'send',chat:'group@g.us',message:'running ten minutes late',header:'none',target});
  assert.equal(f.sends.at(-1).chat,'group@g.us');assert.equal(f.sends.at(-1).text,'running ten minutes late');
  // Someone else's words in the chat are not the owner's.
  await f.receive({text:'friend says this'});const other=await f.engine.request({cmd:'send',chat:'group@g.us',message:'friend says this',header:'none',target});assert.ok(other.held);
});
test('a chat command answers under the header chosen for it at setup',async t=>{
  const usage={type:'script',host:'local',argv:['/usr/bin/true']};
  const f=fixture(t,{answerMode:'answer',aiName:'robo AI',allow:['friend@lid'],commands:{'/usage':{...usage,header:{text:'Usage'}},'/quiet':{...usage,header:'none'},'/plain':usage}});
  await f.receive({text:'/usage',senders:['owner@lid']});assert.equal(f.sends.at(-1).text,'Usage — script output');assert.equal(f.sends.at(-1).chat,'group@g.us');
  await f.receive({text:'/plain',senders:['owner@lid']});assert.equal(f.sends.at(-1).text,'robo AI — script output');
  const before=f.sends.length;await f.receive({text:'/quiet',senders:['owner@lid']});
  assert.equal(f.sends.length,before+1);assert.equal(f.sends.at(-1).chat,'owner@lid');assert.match(f.sends.at(-1).text,/with no header\?/);
  const draft=Object.values(f.engine.state.drafts).find(d=>d.confirmWords&&d.status==='held');await f.owner('send '+draft.id);
  assert.equal(f.sends.at(-1).chat,'group@g.us');assert.equal(f.sends.at(-1).text,'script output');
  const bundle=f.engine.rules();bundle.rules[0].commands['/quiet'].header='loud';
  await assert.rejects(f.engine.request({cmd:'rules-set',bundle}),{code:'INVALID_HEADER'});
  const {parse}=require('../scripts/text.cjs');
  assert.equal(parse(['send','me','hi','--header','none'],{}).payload.header,'none');
  assert.deepEqual(parse(['send','me','hi','--header-text','From the desk'],{}).payload.header,{text:'From the desk'});
  assert.throws(()=>parse(['send','me','hi','--header','loud'],{}),{code:'OPTION_VALUE'});
});
test('with two numbers, the owner chooses once per person which number speaks to them, and can change it',async t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-numbers-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const usDir=path.join(dir,'accounts','us');fs.mkdirSync(usDir,{recursive:true});
  write(path.join(usDir,'contacts.json'),{'friend@lid':'Friend'});
  const sends={main:[],us:[]},engines={};
  for(const [account,where] of [['main',dir],['us',usDir]]){
    const rulesFile=path.join(where,'rules.json');write(rulesFile,{version:1,rules:[]});
    const config={host:'local',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',defaultSend:'allow',account,...(account==='main'?{othersAccount:'us'}:{})};
    engines[account]=new Engine({config,rulesFile,stateFile:path.join(where,'state.json'),ask:{deliver:async()=>({status:'delivered'})},reachAccount:(name,req)=>engines[name].request(req),
      wa:{messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true}),resolve:async c=>c==='me'?'owner@lid':c,send:async(chat,text,options)=>{sends[account].push({chat,text});return {key:{id:options.id}};}}});
  }
  const main=engines.main,send=(chat,message,extra={})=>main.request({cmd:'send',chat,message,chooseNumber:true,target,...extra});
  const owner=(text)=>main.receive({id:'o'+Math.random().toString(16).slice(2,10),chat:'owner@lid',senders:['owner@lid'],text});
  const first=await send('friend@lid','hello');assert.ok(first.held);
  const choice=sends.main.at(-1).text;assert.match(choice,/Friend/);assert.match(choice,/(?:number|account)/i);
  assert.match(choice,/(?:agent|AI).*(?:never|not|first)/i);assert.doesNotMatch(choice,/Your number has never/);
  const second=await send('friend@lid','and again');assert.equal(second.proposalId,first.proposalId);
  const quiet=sends.main.length;assert.ok((await owner('own')).ignored);assert.equal(sends.main.length,quiet);
  await owner('own '+first.proposalId);
  assert.deepEqual(sends.us.map(x=>x.chat),['friend@lid','friend@lid']);assert.match(sends.us[0].text,/hello/);assert.match(sends.us[1].text,/and again/);
  assert.deepEqual(main.rules().speakers,{'friend@lid':'us'});
  const third=await send('friend@lid','third');assert.equal(third.account,'us');assert.equal(sends.us.length,3);
  // The agent's number for someone else; the owner's own chat and the agent's own number are never asked about.
  const other=await send('stranger@lid','hi stranger');await owner('agent '+other.proposalId);assert.equal(sends.main.filter(x=>x.chat==='stranger@lid').length,1);
  const strangerChoice=sends.main.find(x=>/stranger/.test(x.text)&&/(?:number|account)/i.test(x.text));assert.ok(strangerChoice);
  assert.match(strangerChoice.text,/(?:your|owner).*(?:never|not|first)/i);
  const asked=Object.keys(main.state.proposals).length;await send('me','for the owner');await send('friend@lid','reply here',{replyTo:undefined,chooseNumber:false});
  assert.equal(Object.keys(main.state.proposals).length,asked);
  // Changing the saved choice is a rule change the owner confirms.
  const bundle=main.rules();bundle.speakers['friend@lid']='main';const change=await main.request({cmd:'rules-set',bundle});assert.ok(change.held);
  const changed=sends.main.at(-1).text;for(const value of ['friend@lid','main','us'])assert.ok(changed.includes(value));
  assert.equal(main.rules().speakers['friend@lid'],'us','the proposed speaker change still awaits approval');
  await owner('confirm '+change.proposalId);await send('friend@lid','now from the agent');assert.equal(sends.main.at(-1).chat,'friend@lid');
  await assert.rejects(main.request({cmd:'rules-set',bundle:{...bundle,speakers:{'friend':'us'}}}),{code:'INVALID_SPEAKER'});
});
test('WhatsApp actions pass through; only the boundary is fixed: reads and the owner\'s own view are free, sends follow send permission, the rest waits for the owner\'s word',async t=>{
  const f=fixture(t,{answerMode:'answer',aiName:'robo AI'}),acted=[];f.wa.classifyAction=require('../engine/baileys/actions.cjs').classify;f.wa.act=async(action,args)=>{acted.push([action,args]);return {done:action};};
  const act=(action,...args)=>f.engine.request({cmd:'act',action,args});
  assert.deepEqual((await act('groupMetadata','group@g.us')).result,{done:'groupMetadata'});
  await act('chatModify',{archive:true,lastMessages:[]},'group@g.us');await act('sendPresenceUpdate','composing','group@g.us');await act('onWhatsApp','15550000000');
  assert.equal(acted.length,4);
  // Affects other people: the owner's explicit word first.
  const notices=f.sends.length,remove=await act('groupParticipantsUpdate','group@g.us',['someone@lid'],'remove');
  assert.ok(remove.held);assert.equal(acted.length,4);assert.equal(f.sends.length,notices+1);assert.equal(f.sends.at(-1).chat,'owner@lid');assert.match(f.sends.at(-1).text,/change group members in Jobs/);
  await f.owner('confirm '+remove.proposalId);assert.deepEqual(acted.at(-1),['groupParticipantsUpdate',['group@g.us',['someone@lid'],'remove']]);
  for(const [action,...args] of [['groupLeave','group@g.us'],['groupRevokeInvite','group@g.us'],['updateBlockStatus','friend@lid','block'],['sendMessage','group@g.us',{delete:{remoteJid:'group@g.us',id:'ABC',fromMe:false}}],['sendMessage','status@broadcast',{text:'status words'}],['sendMessage','group@g.us',{disappearingMessagesInChat:86400}]])
    assert.ok((await act(action,...args)).held,action);
  assert.equal(acted.length,5);
  // Sending follows the chat's permission; a reaction carries no words and goes now.
  await act('sendMessage','group@g.us',{react:{text:'👍',key:{remoteJid:'group@g.us',id:'XYZ'}}});assert.equal(acted.at(-1)[0],'sendMessage');
  const id=acted.at(-1)[1][2].messageId;assert.equal(f.engine.state.sent[id].status,'sent');
  assert.equal((await f.engine.receive({id,chat:'group@g.us',fromMe:true,text:'@ai echo'})).ignored,'echo');
  // Words the agent wrote wait for "send this?"; once allowed they go.
  const poll=await act('sendMessage','group@g.us',{poll:{name:'Lunch where?',values:['here','there'],selectableCount:1}});assert.ok(poll.held);
  await f.owner('confirm '+poll.proposalId);assert.equal(acted.at(-1)[1][1].poll.name,'Lunch where?');
  write(f.rulesFile,{...f.engine.rules(),permissions:{'group@g.us':{send:'deny'}}});
  await assert.rejects(act('sendMessage','group@g.us',{react:{text:'👍',key:{remoteJid:'group@g.us',id:'XYZ'}}}),{code:'CONFIRM_REQUIRED'});
  // The owner's own chat is theirs.
  const before=acted.length;await act('sendMessage','owner@lid',{location:{degreesLatitude:1,degreesLongitude:2}});assert.equal(acted.length,before+1);
  // Unclassified capabilities still reach approval, then pass through unchanged.
  for (const [action, ...args] of [['newsletterCreate','Updates','Project news'], ['sendMessage','group@g.us',{newContent:{value:'hello'}}], ['sendMessage','group@g.us',{text:'a',poll:{name:'b'}}]]) {
    const before=acted.length, held=await act(action,...args);
    assert.ok(held.held);assert.equal(acted.length,before);
    await f.owner('confirm '+held.proposalId);
    assert.equal(acted.at(-1)[0],action);assert.deepEqual(acted.at(-1)[1].slice(0,args.length),args);
  }
  await assert.rejects(act('sendMessage','not a chat',{text:'a'}),{code:'INVALID_REQUEST'});
});
test('a linked machine passes WhatsApp actions to the engine that holds the link',async t=>{
  const f=fixture(t),forwarded=[];f.config.linkedVia='box';f.engine.forward=async(host,req)=>{forwarded.push([host,req]);return {ok:true,held:true};};
  await f.engine.request({cmd:'act',action:'groupLeave',args:['group@g.us']});assert.deepEqual(forwarded,[['box',{cmd:'act',action:'groupLeave',args:['group@g.us']}]]);
});
test("with two numbers in a chat, only the number holding the chat's rule answers /help",async t=>{
  const f=fixture(t);f.config.account='us';
  const before=f.sends.length;
  await f.engine.receive({id:'h-us',chat:'other@g.us',senders:['owner@lid'],text:'/help'});
  assert.equal(f.sends.length,before,'the second number stays silent in a chat it has no rule for');
  await f.engine.receive({id:'h-us2',chat:'group@g.us',senders:['owner@lid'],text:'/help'});
  assert.equal(f.sends.length,before+1,'it still answers in a chat whose rule it holds');
});
