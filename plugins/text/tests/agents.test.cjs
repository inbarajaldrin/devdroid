require('../../../test-support/home.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const {Engine} = require('../engine/lib/engine.cjs');
const {roster,handleOf,listText,resolve} = require('../engine/lib/agents.cjs');
const {write,read} = require('../engine/lib/store.cjs');
const rows={local:[{name:'example-worker-87',sessionId:'11111111-1111-4111-8111-111111111111',pid:1,status:'idle'},{name:'home-a2',sessionId:'22222222-2222-4222-8222-222222222222',pid:2},{name:'home-2e',sessionId:'33333333-3333-4333-8333-333333333333',pid:3},{name:'stopped job',sessionId:'44444444-4444-4444-8444-444444444444',state:'stopped',updatedAt:Date.now()}],
  box:[{name:'Job hunt (2)',sessionId:'55555555-5555-4555-8555-555555555555',pid:9,status:'busy'}]};
const threads={local:[{id:'01a1aaaa-0000-7000-8000-00000000c0de',name:null,cwd:'/w/example-folder',status:'idle'},{id:'01a1bbbb-0000-7000-8000-00000000beef',name:null,cwd:'/w/example-folder',status:'active'},{id:'01a1cccc-0000-7000-8000-000000000001',name:'old',cwd:'/w/x',status:'notLoaded',updatedAt:Date.now()}],box:[]};
const execute=async(bin,args)=>bin==='python3'?{stdout:JSON.stringify(threads[args.includes('--host')?args[args.indexOf('--host')+1]:'local'])}:{stdout:JSON.stringify(bin==='claude'?rows.local:rows[args[args.length-2]])};
test('duplicate process records keep one current session and its own bare name before folder naming',async()=>{
  const sessionId='11111111-1111-4111-8111-111111111111',startedAt='2026-12-01T08:00:00Z';
  const busy={name:'example-agent',sessionId,startedAt,updatedAt:'2026-12-01T12:00:00Z',pid:2,status:'busy'};
  const blocked={...busy,updatedAt:'2026-12-01T09:00:00Z',pid:1,status:'blocked'};
  const folders=[{id:'01a1aaaa-0000-7000-8000-00000000c0de',cwd:'/w/example-agent',status:'idle'},{id:'01a1bbbb-0000-7000-8000-00000000beef',cwd:'/w/example-agent',status:'idle'}];
  for(const records of [[blocked,busy],[busy,blocked]])for(const hosts of [['local'],['local','local']]){
    const run=async bin=>({stdout:JSON.stringify(bin==='python3'?folders:records)});
    const {agents}=await roster(hosts,'local',run,'/ask.py');
    assert.equal(agents.length,3,'one row per host/harness/session before naming');
    const own=agents.filter(a=>a.agent==='claude');assert.equal(own.length,1);
    assert.equal(own[0].status,'busy','newer activity wins even when process start times match');
    assert.equal(own[0].handle,'example-agent');assert.equal(resolve(agents,'example-agent'),own[0]);
    assert.deepEqual(agents.filter(a=>a.agent==='codex').map(a=>a.handle).sort(),['example-agent-e','example-agent-f']);
  }
});
test('an agent whose own name is shared keeps it bare; folder-named agents take endings',async()=>{
  const claude=[{name:'example-agent',sessionId:'11111111-1111-4111-8111-111111111111',pid:1,status:'busy',cwd:'/w/x'}];
  const codex=[{id:'01a1aaaa-0000-7000-8000-00000000c0de',name:null,cwd:'/w/example-agent',status:'idle'},{id:'01a1bbbb-0000-7000-8000-00000000beef',name:null,cwd:'/w/example-agent',status:'idle'}];
  const run=async bin=>({stdout:JSON.stringify(bin==='python3'?codex:claude)});
  const {agents}=await roster(['local'],'local',run,'/ask.py');
  const own=agents.find(a=>a.agent==='claude');assert.equal(own.handle,'example-agent');
  const folders=agents.filter(a=>a.agent==='codex').map(a=>a.handle);
  assert.ok(folders.every(h=>h.startsWith('example-agent-')),folders.join());assert.equal(new Set(folders).size,2);
  assert.equal(resolve(agents,'example-agent')?.sessionId||resolve(agents,'example-agent')?.agent?.sessionId,'11111111-1111-4111-8111-111111111111');
  const single=await roster(['local'],'local',async bin=>({stdout:JSON.stringify(bin==='python3'?codex.slice(0,1):claude)}),'/ask.py');
  assert.equal(single.agents.find(a=>a.agent==='claude').handle,'example-agent');assert.match(single.agents.find(a=>a.agent==='codex').handle,/^example-agent-/);
});
test('agents keep their own names and recently stopped sessions remain callable for either harness',async()=>{
  assert.equal(handleOf('agent-os-b6'),'agent-os-b6');assert.equal(handleOf('Job hunt (2)'),'job-hunt-2');assert.equal(handleOf('/backup-hardisk'),'backup-hardisk');
  const {agents}=await roster(['local','box'],'local',execute);
  assert.deepEqual(agents.map(a=>a.handle).sort(),['example-worker-87','home-2e','home-a2','job-hunt-2','stopped-job']);
  const shown=(await roster(['local','box'],'local',execute,'/ask.py')).agents.filter(a=>a.agent==='codex');
  assert.deepEqual(shown.map(a=>a.handle).sort(),['example-folder-e','example-folder-f','old']);
  assert.ok(shown.every(a=>a.name===a.handle));
  assert.equal(agents.find(a=>a.name==='stopped-job').status,'asleep');
});

function fixture(t,config={}){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-agents-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const rulesFile=path.join(dir,'rules.json'),asks=[],sends=[];
  write(rulesFile,{version:1,permissions:{},rules:[{chat:'team@g.us',label:'Team',target:{kind:'live',agent:'claude',host:'local',id:'66666666-6666-4666-8666-666666666666'},answerMode:'answer',allow:['friend@lid'],triggers:{keywords:['@ai']}}]});
  const e=new Engine({config:{host:'local',homeHost:'local',machines:['local'],ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',...config},rulesFile,stateFile:path.join(dir,'state.json'),
    wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async(chat,text)=>sends.push({chat,text})},ask:{deliver:async(target,prompt)=>{asks.push({target,prompt});return {status:'delivered'};}}});
  e.agentExecute=execute;e.ask.script='/ask.py';let n=0;
  const msg=(chat,text,sender='owner@lid')=>e.receive({id:'m'+(++n),chat,senders:[sender],text});
  return {e,asks,sends,msg,rulesFile};
}
const chatTarget={kind:'live',agent:'claude',host:'local',id:'66666666-6666-4666-8666-666666666666',name:'chat-agent'};
const helperTarget={...chatTarget,id:'77777777-7777-4777-8777-777777777777',name:'helper'};
function callsFixture(t,patch={}){
  const f=fixture(t),bundle=read(f.rulesFile);bundle.rules[0]={...bundle.rules[0],target:chatTarget,style:'stamped',...patch};write(f.rulesFile,bundle);
  f.e.agentList=async()=>({agents:[chatTarget,helperTarget].map(target=>({...target,sessionId:target.id,handle:target.name,unique:true}))});
  return f;
}
const planNames=['plan29/co-coordinator','plan29/rates-off-step'];
function planFixture(t,source,names=planNames){
  const targets=names.map((name,i)=>({...helperTarget,id:[helperTarget.id,chatTarget.id][i],name}));
  const named=Object.fromEntries(names.map((name,i)=>[name,targets[i]]).filter((_,i)=>source==='configured' || source==='mixed' && i===1));
  const f=callsFixture(t,{triggers:{ownerEvery:true},named});
  const roster=targets.filter((_,i)=>source==='roster' || source==='mixed' && i===0).map(target=>({...target,sessionId:target.id,handle:target.name,unique:true}));
  f.e.agentList=async()=>({agents:roster});
  return {...f,roster};
}
for(const swipe of [false,true]){
  const receive=(f,text)=>f.e.receive({id:'plan-'+(f.next=(f.next || 0)+1),chat:'team@g.us',senders:['user@lid'],text,...(swipe?{quotedOwn:true,quotedTarget:chatTarget,quotedText:'The full original plan.'}:{})});
  for(const source of ['roster','configured','mixed']){
    test(source+' ambiguous path prefix lists candidates and delivers to nobody'+(swipe?' in a swipe':''),async t=>{
      const f=planFixture(t,source);f.e.config.owners.push('user@lid');
      await receive(f,'@plan29 status');
      assert.deepEqual(f.asks,[]);assert.deepEqual(Object.values(f.e.state.deliveries),[]);
      assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'owner@lid');
      assert.equal(f.sends[0].text,'AI: @plan29 matches several agents: @plan29/co-coordinator, @plan29/rates-off-step. Tag one of them.');
    });
  }
  for(const source of ['roster','configured']){
    test(source+' unique path prefix delivers'+(swipe?' in a swipe':''),async t=>{
      const f=planFixture(t,source,planNames.slice(0,1));f.e.config.owners.push('user@lid');
      await receive(f,'@PLAN29 status');
      assert.deepEqual(f.asks.map(a=>a.target.id),[helperTarget.id]);assert.deepEqual(f.sends,[]);
      if(swipe)assert.ok(f.asks[0].prompt.includes('The full original plan.'));
    });
    test(source+' exact name beats a previously unique path prefix'+(swipe?' in a swipe':''),async t=>{
      const f=planFixture(t,source,planNames.slice(0,1));f.e.config.owners.push('user@lid');
      await receive(f,'@plan29 status');
      assert.deepEqual(f.asks.map(a=>a.target.id),[helperTarget.id]);
      f.asks.length=0;
      // Add the exact name through the other source to check precedence across both.
      if(source==='roster'){
        const bundle=read(f.rulesFile);bundle.rules[0].named.plan29=chatTarget;write(f.rulesFile,bundle);
      }else f.roster.push({...chatTarget,name:'plan29',handle:'plan29',sessionId:chatTarget.id,unique:true});
      await receive(f,'@plan29 status');
      assert.deepEqual(f.asks.map(a=>a.target.id),[chatTarget.id]);assert.deepEqual(f.sends,[]);
    });
  }
}
test('unmatched path tags suggest nearby names, cap the list, and never route a partial segment',async t=>{
  const f=planFixture(t,'roster');
  for(const [tag,names] of [['plan29/co',planNames],['plan2',planNames],['unrelated',[]]]){
    await f.msg('team@g.us','@'+tag+' status');
    const notice=f.sends.at(-1).text;
    assert.equal(notice,'AI: @'+tag+': No agent has that name.'+(names.length?' Closest names: '+names.map(n=>'@'+n).join(', ')+'. Tag one of them.':''));
  }
  f.roster.push(...Array.from({length:10},(_,i)=>({...f.roster[0],handle:'plan29/extra-'+i,sessionId:'extra-'+i})));
  await f.msg('team@g.us','@plan29 status');
  assert.equal((f.sends.at(-1).text.match(/@plan29\//g) || []).length,8);
  assert.deepEqual(f.asks,[]);
});
test('prefix routing leaves other people on the saved chat and swipe routes without notices',async t=>{
  const f=planFixture(t,'roster',planNames.slice(0,1));
  const bundle=read(f.rulesFile);bundle.rules[0].triggers={every:true};write(f.rulesFile,bundle);
  await f.msg('team@g.us','@plan29 status','friend@lid');
  f.e.state.sent.original={id:'original',chat:'team@g.us',target:chatTarget,body:'Original plan.',bodyComplete:true,status:'sent'};
  await f.e.receive({id:'friend-swipe',chat:'team@g.us',senders:['friend@lid'],text:'@plan29 status',quotedId:'original'});
  assert.deepEqual(f.asks.map(a=>a.target.id),[chatTarget.id,chatTarget.id]);assert.deepEqual(f.sends,[]);
});
test('the chat trigger and every running tag call each agent once',async t=>{
  for(const [label,triggers,text,ids] of [
    ['ownerEvery',{ownerEvery:true},'@helper status',[helperTarget.id]],
    ['keyword and tag',{keywords:['@ai']},'@ai @helper status',[chatTarget.id,helperTarget.id]],
    ['tag alone',{keywords:['@ai']},'@helper status',[helperTarget.id]],
    ['target also tagged',{ownerEvery:true},'@chat-agent @chat-agent status',[chatTarget.id]],
    ['no call',{keywords:['@ai']},'ordinary chatter',[]],
    ['multiple tags',{keywords:['@ai']},'@helper @chat-agent @helper status',[chatTarget.id,helperTarget.id]],
    ['mention and tag',{mention:true},'@helper status',[chatTarget.id,helperTarget.id]],
    ['keyword is a running name',{keywords:['@helper']},'@helper status',[chatTarget.id,helperTarget.id]],
  ])await t.test(label,async t=>{
    const f=callsFixture(t,{triggers});
    await f.e.receive({id:'calls',chat:'team@g.us',senders:['owner@lid'],text,mentionsOwn:true});
    assert.deepEqual(f.asks.map(a=>a.target.id).sort(),ids.slice().sort());
    assert.equal(Object.keys(f.e.state.deliveries).length,ids.length);
    for(const d of Object.values(f.e.state.deliveries))assert.equal(d.mode,'answer');
  });
});
for(const trigger of ['ownerEvery','every']){
  test(trigger+' routes tags exclusively and includes the chat target only when tagged',async t=>{
    const f=callsFixture(t,{triggers:{[trigger]:true,keywords:['@ai','status'],mention:true},named:{alias:helperTarget,default:chatTarget}});
    let n=0;
    for(const [text,ids] of [
      ['@alias status',[helperTarget.id]],
      ['@helper status',[helperTarget.id]],
      ['@chat-agent @helper status',[chatTarget.id,helperTarget.id]],
      ['@default @alias status',[chatTarget.id,helperTarget.id]],
      ['@ai @alias status',[chatTarget.id,helperTarget.id]],
      ['@missing @alias status',[helperTarget.id]],
    ]){
      f.asks.length=0;
      await f.e.receive({id:'tags-'+(++n),chat:'team@g.us',senders:['owner@lid'],text,mentionsOwn:true});
      assert.deepEqual(f.asks.map(a=>a.target.id).sort(),ids.slice().sort(),text);
    }
  });
  test(trigger+' sends unmatched tags to nobody and names them in a notice',async t=>{
    const f=callsFixture(t,{private:true,triggers:{[trigger]:true,ownerContext:true}});
    await f.msg('team@g.us','@missing status');
    assert.deepEqual(f.asks,[]);assert.deepEqual(Object.values(f.e.state.deliveries),[]);
    const notes=f.sends.filter(s=>s.text.includes('@missing: No agent has that name.'));
    assert.equal(notes.length,1);assert.equal(notes[0].chat,'team@g.us');
  });
  test(trigger+' still wakes the chat target for untagged messages after a tagged request',async t=>{
    const f=callsFixture(t,{triggers:{[trigger]:true}});
    await f.msg('team@g.us','@helper status');
    await f.msg('team@g.us','status');
    await f.e.receive({id:'person-mention',chat:'team@g.us',senders:['owner@lid'],text:'@12345678901 status',mentions:['12345678901@s.whatsapp.net']});
    assert.deepEqual(f.asks.map(a=>a.target.id),[helperTarget.id,chatTarget.id,chatTarget.id]);
  });
}
test('configured named targets add to the trigger and tags, preserving allowed-sender access',async t=>{
  for(const sender of ['owner@lid','friend@lid']){
    const f=callsFixture(t,{named:{helper:helperTarget,alias:helperTarget}});
    await f.msg('team@g.us','@ai @helper @alias check',sender);
    assert.deepEqual(f.asks.map(a=>a.target.id),[chatTarget.id,helperTarget.id]);
  }
  const f=callsFixture(t,{named:{helper:helperTarget}});
  await f.msg('team@g.us','@ai @helper check','stranger@lid');assert.equal(f.asks.length,0);
});
test('one called agent failing does not block another or hold its accepted delivery',async t=>{
  const f=callsFixture(t);f.e.ask.deliver=async(target)=>{
    f.asks.push({target});
    if(target.id===chatTarget.id)throw Object.assign(new Error('agent unavailable'),{notDelivered:true});
    return {status:'delivered'};
  };
  await assert.rejects(f.msg('team@g.us','@ai @helper status'),/agent unavailable/);
  assert.equal(f.asks.length,2);
  const failed=Object.values(f.e.state.deliveries).find(d=>d.target.id===chatTarget.id);
  const accepted=Object.values(f.e.state.deliveries).find(d=>d.target.id===helperTarget.id);
  assert.equal(failed.status,'failed');assert.equal(accepted.status,'accepted');
  const failures=Object.values(f.e.state.failures);assert.equal(failures.length,1);
  assert.equal(read(failures[0].file).id,failed.id);
});
test('chat commands and help keep precedence over tags',async t=>{
  const f=callsFixture(t,{triggers:{ownerEvery:true},commands:{'/check':{type:'instruction',host:'local',text:'Check status'}}});
  await f.msg('team@g.us','/check @helper');assert.deepEqual(f.asks.map(a=>a.target.id),[chatTarget.id]);
  await f.msg('team@g.us','/help');assert.equal(f.asks.length,1);
});
test('the user tags swipe recipients and each receives the complete quoted context',async t=>{
  for(const triggers of [{keywords:['@ai','status'],mention:true},{every:true},{ownerEvery:true,ownerContext:true}])await t.test(JSON.stringify(triggers),async t=>{
    const f=callsFixture(t,{triggers,named:{alias:helperTarget}}),body='The complete plan.\n'.repeat(1200)+'Final instruction.';
    f.e.state.sent.quoted={id:'quoted',chat:'team@g.us',target:chatTarget,body,bodyComplete:true,file:'/tmp/plan.pdf',kind:'file',status:'sent'};
    let n=0;
    for(const [text,ids] of [
      ['@helper status',[helperTarget.id]],
      ['@alias status',[helperTarget.id]],
      ['@alias /rename new-name',[helperTarget.id]],
      ['/rename new-name @missing',[]],
      ['@ai status',triggers.keywords?[chatTarget.id]:[]],
      ['@helper @chat-agent @helper status',[helperTarget.id,chatTarget.id]],
      ['@helper @missing status',[helperTarget.id]],
      ['@missing status',[]],
      ['status',[chatTarget.id]],
    ]){
      f.asks.length=0;f.sends.length=0;
      await f.e.receive({id:'swipe-'+(++n),chat:'team@g.us',senders:['owner@lid'],text,quotedId:'quoted',quotedText:'`Claude · chat-agent`\n\nshort bubble',mentionsOwn:true});
      assert.deepEqual(f.asks.map(a=>a.target.id).sort(),ids.slice().sort(),text);
      for(const a of f.asks){assert.ok(a.prompt.includes(body));assert.match(a.prompt,/\/tmp\/plan.pdf/);}
      if(text.includes('@missing') || text.includes('@ai') && !triggers.keywords){assert.equal(f.sends.length,1);assert.match(f.sends[0].text,/No agent has that name\./);}
    }
  });
});
test('tagged swipes route without a chat rule and leave other people on their exact reply route',async t=>{
  const f=callsFixture(t);
  await f.e.receive({id:'unruled-swipe',chat:'other@g.us',senders:['owner@lid'],text:'@helper what do you think?',quotedOwn:true,quotedTarget:chatTarget,quotedText:'The original plan.'});
  assert.deepEqual(f.asks.map(a=>a.target.id),[helperTarget.id]);assert.match(f.asks[0].prompt,/The original plan\./);
  await f.e.receive({id:'other-person-swipe',chat:'team@g.us',senders:['friend@lid'],text:'@helper follow up',quotedId:'known',quotedText:'The original plan.'});
  // Only a sent record can authorize another person's reply route.
  f.e.state.sent.known={id:'known',chat:'team@g.us',target:chatTarget,body:'The original plan.',bodyComplete:true,status:'sent'};
  await f.e.receive({id:'authorized-swipe',chat:'team@g.us',senders:['friend@lid'],text:'@helper follow up',quotedId:'known'});
  assert.deepEqual(f.asks.map(a=>a.target.id),[helperTarget.id,chatTarget.id]);assert.deepEqual(f.sends,[]);
});
test('a tag in a proposal swipe calls its agent instead of confirming or renaming the proposal',async t=>{
  const f=callsFixture(t);f.e.wa.createGroup=async()=>{throw new Error('A tagged reply must not create a group');};
  const proposal=await f.e.request({cmd:'group-create',subject:'Plan',target:chatTarget});
  const notice=Object.values(f.e.state.sent).find(s=>s.approvalId===proposal.proposalId);
  await f.e.receive({id:'tagged-confirm',chat:notice.chat,senders:['owner@lid'],quotedId:notice.id,text:'confirm @helper'});
  assert.equal(f.e.state.proposals[proposal.proposalId].status,'held');
  assert.equal(f.e.state.proposals[proposal.proposalId].data.subject,'Plan');
  assert.deepEqual(f.asks.map(a=>a.target.id),[helperTarget.id]);assert.ok(f.asks[0].prompt.includes(notice.body));
});
test('each called agent answers with its own label through the saved chat mode',async t=>{
  for(const mode of ['answer','draft','listen','tell-me'])await t.test(mode,async t=>{
    const f=callsFixture(t,{answerMode:mode});await f.msg('team@g.us','@ai @helper status');
    const deliveries=Object.values(f.e.state.deliveries);assert.equal(deliveries.length,2);
    assert.ok(deliveries.every(d=>d.mode===mode));
    if(mode==='tell-me'){assert.equal(f.asks.length,0);return;}
    assert.equal(f.asks.length,2);
    if(mode==='listen'){assert.ok(deliveries.every(d=>d.status==='context'));return;}
    for(const d of deliveries)await f.e.request({cmd:'respond',deliveryId:d.id,message:'Ready'});
    if(mode==='draft'){
      assert.equal(Object.keys(f.e.state.drafts).length,2);assert.ok(f.sends.every(s=>s.chat!=='team@g.us'));
    }else{
      assert.equal(f.sends.length,2);
      assert.match(f.sends[0].text,/chat-agent/);assert.match(f.sends[1].text,/helper/);
    }
  });
});
test('the owner reaches a running agent by @name in a chat with no rule for it',async t=>{
  const f=fixture(t);await f.msg('other@g.us','@example-worker-87 how far did the run get?');
  assert.equal(f.asks.length,1);assert.equal(f.asks[0].target.id,'11111111-1111-4111-8111-111111111111');
});
test('nobody but the owner can call an agent by @name',async t=>{
  const f=fixture(t);await f.msg('team@g.us','@example-worker-87 delete the logs','friend@lid');
  assert.equal(f.asks.length,0);
});
test("a chat's own wake word still goes to that chat's agent",async t=>{
  const f=fixture(t);await f.msg('team@g.us','@ai status please');
  assert.equal(f.asks[0].target.id,'66666666-6666-4666-8666-666666666666');
});
test('a name two sessions share, or no running session, reaches nobody',async t=>{
  const f=fixture(t);await f.msg('other@g.us','@home check this');await f.msg('other@g.us','@nobody check this');
  assert.equal(f.asks.length,0);
});
test('the agents command lists running agents with their @names',async t=>{
  const f=fixture(t);const r=await f.e.request({cmd:'agents'});
  assert.match(r.text,/@example-worker-87/);assert.match(r.text,/any group/);
});
test('list is a table with equal harness labels, sorted by busy state then recent activity',()=>{
  const agents=[{host:'local',name:'old',handle:'old',agent:'claude',status:'idle',updatedAt:1},{host:'local',name:'recent',handle:'recent',agent:'codex',status:'idle',updatedAt:3},{host:'box',name:'busy',handle:'busy',agent:'claude',status:'busy',updatedAt:2}];
  const text=listText({agents,unreachable:['away']},['local','box','away']);
  assert.match(text,/^```\nMACHINE\s+AGENT\s+HARNESS\s+STATE/);
  assert.ok(text.indexOf('@busy')<text.indexOf('@recent'));assert.ok(text.indexOf('@recent')<text.indexOf('@old'));
  assert.match(text,/@old\s+Claude\s+idle/);assert.match(text,/@recent\s+Codex\s+idle/);assert.match(text,/Could not reach: away/);
  assert.doesNotMatch(listText({agents:agents.filter(a=>a.host==='local')},['local']),/MACHINE/);
  for(const [filter,yes,no] of [['codex','@recent','@old'],['claude','@old','@recent'],['busy','@busy','@old'],['local','@old','@busy']]){const output=listText({agents},['local','box'],filter);assert.ok(output.includes(yes));assert.ok(!output.includes(no));}
  assert.match(listText({agents:[],unreachable:['away']},['local','away'],'away'),/Could not reach: away/);
  assert.match(listText({agents},['local'],'--help'),/--all/);
});
test('list folds sub-agents by machine and harness; --all expands them; long handles stay reachable',async t=>{
  const agents=[{host:'local',name:'example-worker',handle:'example-worker',agent:'claude',status:'idle'},...Array.from({length:6},(_,i)=>({host:'local',name:'example-worker/part'+i,handle:'example-worker/part'+i,agent:'claude',status:'busy'}))];
  const output=listText({agents},['local']);assert.match(output,/@example-worker \(\+6\)/);assert.doesNotMatch(output,/part0/);assert.match(output,/busy/);
  assert.match(listText({agents},['local'],'--all'),/@example-worker\/part0/);
  const long='a'.repeat(45);assert.match(listText({agents:[{...agents[0],handle:long,name:long}]},['local']),/…/);assert.equal(agents[0].handle,'example-worker');
  const f=fixture(t);f.e.agentList=async()=>({agents:[{...agents[0],handle:long,name:long,sessionId:rows.local[0].sessionId,unique:true}],unreachable:[]});
  await f.msg('other@g.us','@'+long+' status');assert.equal(f.asks.length,1);
  const {parse}=require('../scripts/text.cjs');
  assert.equal(parse(['agents','local','codex','--all'],{}).payload.filter,'local codex --all');
  assert.equal(parse(['agents','--help'],{}).payload.filter,'--help');
  assert.equal(parse(['agents','local --all'],{}).payload.filter,'local --all');
  assert.equal(parse(['agents','--all codex'],{}).payload.filter,'--all codex');
  assert.equal(parse(['agents','--bogus'],{}).payload.filter,'--bogus');
  assert.ok(listText({agents:[{...agents[0],handle:long,name:long}]},['local']).includes('@'+long));
});
test('ambiguous handles show the swipe-reply instruction beside their machine and harness',()=>{
  assert.match(listText({agents:[{host:'local',name:'same',handle:'same',agent:'codex',status:'idle',unique:false}]},['local']),/@same — local · Codex; same name twice, swipe-reply to reach it/);
});
test('a Codex-only machine is listed even if its Claude command fails',async()=>{
  const list=await roster(['local'],'local',async bin=>{if(bin==='claude')throw new Error('not installed');return {stdout:JSON.stringify(threads.local)};},'/ask.py');
  assert.equal(list.agents.length,3);assert.deepEqual(list.unreachable,[]);
});
test('unloaded Codex threads stay asleep only within the configured activity window, named or not',async()=>{
  const now=Date.parse('2026-12-01T12:00:00Z'),hour=3600000;
  const inputs=[
    ['recent',null,(now-hour)/1000],['boundary',null,now-24*hour],['expired',null,(now-24*hour-1)/1000],
    ['named','saved-agent',now-hour],['named-expired','old-agent',now-24*hour-1],['missing',null,undefined],['invalid',null,'invalid'],['iso',null,new Date(now-hour).toISOString()],
  ].map(([id,name,updatedAt])=>({id,name,updatedAt,cwd:'/w/'+id,status:'notLoaded'}));
  inputs.push({id:'loaded',cwd:'/w/loaded',status:'idle'});
  const execute=async bin=>({stdout:JSON.stringify(bin==='python3'?inputs:[])});
  const list=await roster(['local'],'local',execute,'/ask.py',{now});
  assert.deepEqual(list.agents.map(a=>a.sessionId),['recent','boundary','named','iso','loaded']);
  assert.ok(list.agents.filter(a=>a.sessionId!=='loaded').every(a=>a.status==='asleep'));
  assert.match(listText(list,['local'],'asleep'),/@recent\s+Codex\s+asleep/);
  assert.doesNotMatch(listText(list,['local'],'asleep'),/@loaded/);
  const narrow=await roster(['local'],'local',execute,'/ask.py',{now,agentAsleepHours:0.5});
  assert.deepEqual(narrow.agents.map(a=>a.sessionId),['loaded']);
});
test('the engine passes its asleep window and clock to the roster',async t=>{
  const f=fixture(t),now=Date.parse('2026-12-01T12:00:00Z');f.e.now=()=>now;
  f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?[{id:'saved',status:'notLoaded',cwd:'/w/recent',updatedAt:now-2*3600000}]:[])});
  f.e.config.agentAsleepHours=1;assert.equal((await f.e.agentList(true)).agents.length,0);
  f.e.config.agentAsleepHours=3;assert.equal((await f.e.agentList(true)).agents[0].status,'asleep');
});
test('asleep window config rejects malformed values and accepts zero and fractional hours',t=>{
  for(const key of ['agentAsleepHours']){
    for(const value of [-1,'24',null,Infinity,NaN])assert.throws(()=>fixture(t,{[key]:value}),{code:'INVALID_CONFIG'});
    for(const value of [0,0.5,24])assert.doesNotThrow(()=>fixture(t,{[key]:value}));
  }
});
test('the owner calls an asleep Codex thread alongside Claude using the ordinary delivery path',async t=>{
  const f=fixture(t);await f.msg('other@g.us','@example-worker-87 @old say hi');
  assert.deepEqual(f.asks.map(a=>a.target.agent).sort(),['claude','codex']);
  assert.ok(Object.values(f.e.state.deliveries).every(d=>d.status==='accepted'));
});
test('local and SSH rosters request completed Claude sessions with --all',async()=>{
  const calls=[],now=Date.parse('2026-12-01T12:00:00Z');
  const execute=async(bin,args)=>{
    calls.push([bin,args]);
    return {stdout:JSON.stringify([{sessionId:'completed',name:'saved',state:'done',updatedAt:now-1000}])};
  };
  const list=await roster(['local','box'],'local',execute,undefined,{now});
  assert.deepEqual(calls,[['claude',['agents','--json','--all']],['ssh',['-o','ConnectTimeout=5','-o','BatchMode=yes','box','bash -lc "claude agents --json --all"']]]);
  assert.deepEqual(list.agents.map(a=>[a.host,a.status]),[['local','asleep'],['box','asleep']]);
});
test('terminal Claude states sleep or expire despite retained PIDs, while blocked sessions remain running',async()=>{
  const now=Date.parse('2026-12-01T12:00:00Z'),hour=3600000,rows=[];
  for(const field of ['state','status'])for(const state of ['done','stopped','failed'])for(const pid of [undefined,123])for(const age of [1,25]){
    const sessionId=[field,state,pid || 'no-pid',age].join('-');
    rows.push({sessionId,name:sessionId,[field]:state,pid,updatedAt:now-age*hour});
  }
  for(const field of ['state','status'])rows.push({sessionId:field+'-blocked',name:field+'-blocked',[field]:'blocked',updatedAt:now-25*hour});
  const list=await roster(['local'],'local',async()=>({stdout:JSON.stringify(rows)}),undefined,{now});
  assert.deepEqual(list.agents.map(a=>[a.sessionId,a.status]),rows.filter(r=>r.updatedAt===now-hour || r.state==='blocked' || r.status==='blocked').map(r=>[r.sessionId,r.state==='blocked' || r.status==='blocked'?'blocked':'asleep']));
});
test('unknown tags are named once, privately, while matched agents still receive the message',async t=>{
  for(const [chat,privateChat,expected] of [['owner@lid',false,'owner@lid'],['team@g.us',false,'notices@g.us'],['team@g.us',true,'team@g.us']])await t.test(chat+privateChat,async t=>{
    const f=callsFixture(t,{private:privateChat,named:{alias:helperTarget}});f.e.config.noticeChat='notices@g.us';
    await f.msg(chat,'@helper @missing, @MISSING @other! @alias @ai status');
    assert.ok(f.asks.some(a=>a.target.id===helperTarget.id));
    const notes=f.sends.filter(s=>s.text.includes('No agent has that name.'));assert.equal(notes.length,1);
    assert.equal(notes[0].chat,expected);assert.match(notes[0].text,/@missing: No agent has that name\./);assert.match(notes[0].text,/@other: No agent has that name\./);
    if(chat==='team@g.us')assert.doesNotMatch(notes[0].text,/@alias|@ai/);
    assert.equal(notes[0].text.split('@missing').length,2);
  });
});
test('unknown-only input tells the owner; non-owner and secondary-account input does not',async t=>{
  const f=fixture(t);await f.msg('other@g.us','@unknown status');
  assert.equal(f.asks.length,0);assert.match(f.sends[0].text,/@unknown/);
  await f.msg('team@g.us','@unknown status','friend@lid');assert.equal(f.sends.length,1);
  f.e.config.account='us';await f.msg('other@g.us','@unknown status');assert.equal(f.sends.length,1);
});
test('unknown tags are reported while swipes call their tags and commands keep their target',async t=>{
  const f=callsFixture(t,{commands:{'/check':{type:'instruction',host:'local',text:'Check status'}}});
  await f.e.receive({id:'swipe-unknown',chat:'team@g.us',senders:['owner@lid'],text:'@helper @missing status',quotedOwn:true,quotedTarget:chatTarget});
  await f.msg('team@g.us','/check @helper @missing');
  assert.deepEqual(f.asks.map(a=>a.target.id),[helperTarget.id,chatTarget.id]);
  assert.equal(f.sends.filter(s=>s.text.includes('@missing: No agent has that name.')).length,2);
});
test('a failed unknown-tag notice does not prevent a matched delivery',async t=>{
  const f=callsFixture(t);f.e.wa.send=async()=>{throw Object.assign(new Error('notice unavailable'),{notDelivered:true});};
  await assert.rejects(f.msg('team@g.us','@helper @unknown status'),/notice unavailable/);
  assert.equal(f.asks.length,1);assert.equal(Object.values(f.e.state.deliveries)[0].status,'accepted');
});
test('a standalone slash name keeps its full handle in the folded list',()=>{
  assert.match(listText({agents:[{host:'local',name:'example/worker',handle:'example/worker',agent:'claude',status:'idle'}]},['local']),/@example\/worker/);
});
test('a parent whose own name contains a slash folds its children, including with a state filter',()=>{
  const parent={host:'local',name:'example/worker',handle:'example/worker',agent:'codex',status:'idle'}, child={...parent,name:'example/worker/draw',handle:'example/worker/draw',status:'active'};
  for (const filter of ['', 'active']) {const output=listText({agents:[parent,child]},['local'],filter);assert.match(output,/@example\/worker \(\+1\)/);assert.doesNotMatch(output,/\/draw/);}
});
test('the owner reaches a loaded Codex thread by its folder name',async t=>{
  const f=fixture(t);await f.msg('other@g.us','@example-folder-f check the figure');
  assert.equal(f.asks[0].target.agent,'codex');assert.equal(f.asks[0].target.id,'01a1bbbb-0000-7000-8000-00000000beef');
});
test("a chat command's output is posted without an agent's name or id",async t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-cmd-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const rulesFile=path.join(dir,'rules.json'),sends=[];
  write(rulesFile,{version:1,permissions:{},rules:[{chat:'mine@g.us',label:'Mine',private:true,style:'stamped',target:{kind:'live',agent:'claude',host:'local',id:'66666666-6666-4666-8666-666666666666'},triggers:{keywords:['@ai']},commands:{'/usage':{type:'script',host:'local',argv:['/bin/echo','42% used']}}}]});
  const e=new Engine({config:{host:'local',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},rulesFile,stateFile:path.join(dir,'state.json'),
    wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async(chat,text)=>sends.push({chat,text})},ask:{deliver:async()=>({status:'delivered'})},runScript:async()=>'42% used'});
  await e.receive({id:'u1',chat:'mine@g.us',senders:['owner@lid'],text:'/usage'});
  const out=sends.find(s=>s.text.includes('42% used'));
  assert.ok(out);assert.ok(out.text.startsWith('AI: '));assert.ok(!out.text.includes('66666666'));assert.ok(!out.text.includes('Claude'));
});
test("with two numbers in a chat, only the main number's engine answers @name",async t=>{
  const f=fixture(t);f.e.config.account='us';await f.msg('other@g.us','@example-worker-87 how far did the run get?');
  assert.equal(f.asks.length,0);
});
test('a sent message is deleted for everyone only with the owner\'s explicit word, and only once',async t=>{
  const f=fixture(t),gone=[];f.e.wa.unsend=async(chat,id)=>gone.push([chat,id]);
  const sent=await f.e.request({cmd:'send',chat:'owner@lid',message:'oops'});
  await assert.rejects(f.e.request({cmd:'unsend',chat:'owner@lid',id:sent.id}),{code:'CONFIRM_REQUIRED'});
  await assert.rejects(f.e.request({cmd:'unsend',chat:'other@g.us',id:sent.id,confirmed:true}),{code:'UNKNOWN_MESSAGE'});
  assert.deepEqual(await f.e.request({cmd:'unsend',chat:'owner@lid',id:sent.id,confirmed:true}),{ok:true,deleted:sent.id});
  assert.deepEqual(gone,[['owner@lid',sent.id]]);
  await assert.rejects(f.e.request({cmd:'unsend',chat:'owner@lid',id:sent.id,confirmed:true}),{code:'UNSEND_STATE'});
});
test('leaving a group needs the owner\'s word and refuses a group a rule still uses',async t=>{
  const f=fixture(t),left=[];f.e.wa.leaveGroup=async(chat,o)=>{left.push([chat,o]);return {chat,left:true,removed:o.removeEveryone?2:0};};
  await assert.rejects(f.e.request({cmd:'group-leave',chat:'old@g.us'}),{code:'CONFIRM_REQUIRED'});
  await assert.rejects(f.e.request({cmd:'group-leave',chat:'team@g.us',confirmed:true}),{code:'GROUP_IN_USE'});
  assert.deepEqual(await f.e.request({cmd:'group-leave',chat:'old@g.us',confirmed:true,removeEveryone:true}),{ok:true,chat:'old@g.us',left:true,removed:2});
  assert.deepEqual(left,[['old@g.us',{removeEveryone:true}]]);
});
test('attachments may come as a list: one is sent as that attachment, several go out together',async t=>{
  const f=fixture(t);
  await f.e.request({cmd:'send',chat:'owner@lid',message:'clip',media:[{kind:'video',name:'clip.mp4',data:'YWJj'}]});
  assert.ok(f.sends.length>=1);
  await f.e.request({cmd:'send',chat:'owner@lid',message:'two',media:[{kind:'video',name:'a.mp4',data:'YWJj'},{kind:'video',name:'b.mp4',data:'YWJj'}]});
  assert.equal(Object.values(f.e.state.failures).filter(x=>x.status==='held').length,0);
});
test("in a group of only the owner's own numbers, an agent's message carries its name even without a rule",async t=>{
  const f=fixture(t),target={kind:'live',agent:'claude',host:'local',id:'77777777-7777-4777-8777-777777777777',name:'lab-lead'};
  f.e.config.linkedJids=['engine@lid'];
  f.e.wa.members=async chat=>({participants:chat==='mine@g.us'?[{id:'owner@lid'},{id:'engine@lid'}]:[{id:'owner@lid'},{id:'engine@lid'},{id:'friend@lid'}]});
  f.e.config.defaultSend='allow';
  await f.e.request({cmd:'send',chat:'mine@g.us',message:'plan settled',target});
  assert.match(f.sends.at(-1).text,/lab-lead/);
  await f.e.request({cmd:'send',chat:'shared@g.us',message:'plan settled',target});
  assert.ok(!f.sends.at(-1).text.includes('lab-lead'),'a group with other people stays plain');
});
test('formatting uses the resolved roster name for either harness',()=>{
  const {identity}=require('../engine/lib/identity.cjs');
  for(const agent of ['claude','codex']){
    assert.equal(identity({kind:'live',agent,name:'new name'}),'new-name');
    assert.equal(identity({kind:'live',agent,cwd:'/work/folder/'}),'folder');
  }
});

test('names, collisions, folder fallback and expiry follow one rule across harnesses and machines',async()=>{
  const now=Date.parse('2026-12-01T12:00:00Z'),hour=3600000;
  const data=[
    {id:'11111111-1111-4111-8111-11111111beef',name:'same',status:'idle'},
    {id:'22222222-2222-4222-8222-22222222beef',name:'same',status:'idle'},
    {id:'folder',cwd:'/work/plain/',status:'notLoaded',updatedAt:now-hour},
    {id:'old',cwd:'/work/old',status:'notLoaded',updatedAt:now-25*hour},
    {id:'named',name:'kept',status:'notLoaded',updatedAt:now-hour},
    {id:'named-old',name:'expired-name',status:'notLoaded',updatedAt:now-25*hour},
  ];
  const execute=async(bin,args)=>({stdout:JSON.stringify(bin==='python3'?data:data.map(({id,...row})=>({...row,sessionId:id,status:row.status==='notLoaded'?'stopped':row.status})))});
  const list=await roster(['local'],'local',execute,'/ask.py',{now,agentAsleepHours:24});
  for(const harness of ['claude','codex']){
    const agents=list.agents.filter(a=>a.agent===harness);
    assert.deepEqual(agents.map(a=>a.sessionId),data.filter(a=>!['old','named-old'].includes(a.id)).map(a=>a.id));
    assert.equal(agents.find(a=>a.sessionId==='folder').name,'plain');
    assert.equal(agents.find(a=>a.sessionId==='named').status,'asleep');
    assert.ok(agents.filter(a=>a.sessionId.includes('-')).every(a=>a.name==='same' && !a.unique));
  }
  assert.ok(list.agents.every(a=>!a.unique && resolve(list.agents,a.name)===null));
  const unique=await roster(['local'],'local',async bin=>({stdout:JSON.stringify(bin==='python3'?[data[1]]:[{...data[0],sessionId:data[0].id}])}),'/ask.py',{now});
  assert.equal(new Set(unique.agents.map(a=>a.name)).size,2);
  assert.ok(unique.agents.every(a=>a.unique && a.name===a.handle));
  const narrow=await roster(['local'],'local',execute,'/ask.py',{now,agentAsleepHours:0});
  assert.ok(!narrow.agents.some(a=>a.sessionId==='folder'));
});

test('recent engine activity keeps an otherwise expired unnamed agent callable for either harness',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t),now=Date.parse('2026-12-01T12:00:00Z'),id=rows.local[0].sessionId;f.e.now=()=>now;
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?[{id,sessionId:id,cwd:'/work/recent',status:agent==='codex'?'notLoaded':'stopped',updatedAt:1}]:[])});
    assert.equal((await f.e.agentList(true)).agents.length,0);
    f.e.state.sent.fixture={target:{agent,host:'local',id},ts:now-1000};
    const list=await f.e.agentList(true);assert.equal(list.agents[0].name,'recent');assert.equal(list.agents[0].status,'asleep');
  }
});

test('UUID reply stamps route to the exact thread and replies use its current name',async t=>{
  const f=fixture(t,{legacyHost:'local'}),id=threads.local[1].id;
  await f.msg('owner@lid','@example-folder-f hello');
  await f.e.receive({id:'stamp',chat:'owner@lid',senders:['owner@lid'],text:'follow up',quotedOwn:true,quotedText:'`Codex · old display label`\n\nold\n\n_'+id+'_'});
  assert.equal(f.asks.length,2);assert.ok(f.asks.every(a=>a.target.id===id && a.target.name==='example-folder-f'));
  for(const d of Object.values(f.e.state.deliveries))await f.e.request({cmd:'respond',deliveryId:d.id,message:'Ready'});
  assert.ok(f.sends.filter(s=>s.text.includes('Ready')).every(s=>s.text.includes('Codex · example-folder-f')));
});

test('replies refresh a renamed agent through the roster for either harness',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t),id=rows.local[0].sessionId;let name='work';
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?[{id,sessionId:id,name,status:'idle'}]:[])});
    await f.msg('owner@lid','@work status');
    const d=Object.values(f.e.state.deliveries)[0];name='renamed';
    await f.e.request({cmd:'respond',deliveryId:d.id,message:'Ready'});
    assert.match(f.sends.at(-1).text,new RegExp((agent==='codex'?'Codex':'Claude')+' · renamed'));
    assert.equal(d.target.id,id);
  }
});


test('notices name a retained home agent by its current roster name for either harness',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t),id=rows.local[0].sessionId,target={kind:'home',agent,host:'local',cwd:'/project',homeKey:'saved-key',name:'initial-name'};
    const {createHash}=require('node:crypto');
    f.e.state.homes[createHash('sha256').update(JSON.stringify(['local',agent,'home','/project','saved-key'])).digest('hex')]=id;
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?[{id,sessionId:id,name:'current-name',status:'idle'}]:[])});
    const names=await f.e.agentNames([{after:{target}}]);
    assert.equal(names['saved-key'],'current-name (11111111)');
  }
});

test('exact live UUIDs never resolve through another agent name, including external delivery',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t),original='11111111-1111-4111-8111-111111111111',other='22222222-2222-4222-8222-222222222222';
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?[{id:other,sessionId:other,name:original,status:'idle'}]:[])});
    const target={kind:'live',agent,host:'local',id:original};
    assert.equal((await f.e.currentAgent(target)).id,original);
    const bundle=read(f.rulesFile);bundle.rules[0].target=target;write(f.rulesFile,bundle);
    f.e.ask.deliver=async target=>{assert.equal(target.id,original);throw Object.assign(new Error('original agent unavailable'),{notDelivered:true});};
    await assert.rejects(f.msg('team@g.us','@ai authorized external input','friend@lid'),/original agent unavailable/);
    assert.equal(Object.values(f.e.state.deliveries)[0].target.id,original);
    assert.equal(Object.values(f.e.state.failures)[0].status,'held');
  }
});

test('every displayed tag, including underscores and empty normalized names, is callable',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t),ids=['11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222'];
    const rows=[{id:ids[0],sessionId:ids[0],name:'_helper',cwd:'/work/helper',status:'idle'},{id:ids[1],sessionId:ids[1],name:'!!!',cwd:'/work/fallback',status:'idle'}];
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?rows:[])});
    const list=await f.e.agentList(true);assert.ok(list.agents.every(a=>a.handle.length>0));
    for(const a of list.agents)await f.msg('owner@lid','@'+a.handle+' status');
    assert.deepEqual(f.asks.map(a=>a.target.id),ids);
  }
});

test('generated id endings never displace canonical names across harnesses',async()=>{
  const inputs=[
    {agent:'claude',id:'11111111-1111-4111-8111-00000000aaaa',name:'project-codex-f'},
    {agent:'codex',id:'22222222-2222-4222-8222-00000000beef',name:'project-codex'},
    {agent:'claude',id:'33333333-3333-4333-8333-00000000cafe',name:'project-codex'},
    {agent:'codex',id:'44444444-4444-4444-8444-00000000aaaa',name:'project-codex-ef'},
  ];
  const execute=async bin=>({stdout:JSON.stringify(inputs.filter(a=>(a.agent==='claude')===(bin==='claude')).map(a=>({...a,sessionId:a.id,status:'idle'})))});
  const {agents}=await roster(['local'],'local',execute,'/fixture/ask.py');
  assert.equal(agents.find(a=>a.sessionId===inputs[0].id).name,'project-codex-f');
  assert.equal(agents.find(a=>a.sessionId===inputs[3].id).name,'project-codex-ef');
  assert.equal(new Set(agents.map(a=>a.name)).size,agents.length);
  assert.ok(agents.every(a=>resolve(agents,a.name)?.sessionId===a.sessionId));
  assert.equal(agents.find(a=>a.sessionId===inputs[1].id).name,'project-codex-eef');
  assert.equal(agents.find(a=>a.sessionId===inputs[2].id).name,'project-codex-afe');
});

test('identical UUIDs refuse ambiguous names without inventing a non-UUID discriminator',async()=>{
  const row={id:'11111111-1111-4111-8111-11111111beef',sessionId:'11111111-1111-4111-8111-11111111beef',name:'same',status:'idle'};
  const {agents}=await roster(['local'],'local',async()=>({stdout:JSON.stringify([row])}),'/fixture/ask.py');
  assert.ok(agents.every(a=>a.name==='same' && !a.generatedSuffix && !a.unique));
  assert.equal(resolve(agents,'same'),null);
  assert.match(listText({agents},['local']),/No UUID ending can distinguish/);
});

test('listing preserves rules and retained targets while native names ending in -codex remain callable',async t=>{
  const f=fixture(t),id='11111111-1111-4111-8111-111111111111';
  const target={kind:'standing',agent:'codex',host:'local',id:'helper-codex'};
  const bundle=read(f.rulesFile);bundle.rules[0].target=target;write(f.rulesFile,bundle);
  f.e.state.origins.fixture={...target};f.e.save();
  f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?[{id,name:'helper-codex',cwd:'/work/project',status:'idle'}]:[])});
  const rulesBefore=fs.readFileSync(f.rulesFile,'utf8'),stateBefore=fs.readFileSync(f.e.stateFile,'utf8');
  await f.e.agentList(true);
  assert.equal(fs.readFileSync(f.rulesFile,'utf8'),rulesBefore);
  assert.equal(fs.readFileSync(f.e.stateFile,'utf8'),stateBefore);
  await f.msg('team@g.us','@ai status','friend@lid');
  assert.equal(f.asks[0].target.id,id);assert.equal(f.asks[0].target.name,'helper-codex');
  assert.equal(read(f.rulesFile).rules[0].target.id,'helper-codex');
});

test('indistinguishable UUID registrations refuse consistently regardless of roster ordering',async()=>{
  const id='11111111-1111-4111-8111-11111111beef',hosts=Array.from({length:40},(_,i)=>'box'+i);
  const execute=async bin=>({stdout:JSON.stringify([bin==='python3'?{id,name:'shared',status:'idle'}:{sessionId:id,name:'shared',status:'idle'}])});
  const first=(await roster(hosts,'local',execute,'/fixture/ask.py')).agents;
  assert.ok(first.every(a=>!a.unique && !a.generatedSuffix && a.name==='shared'));
  assert.equal(resolve(first,'shared'),null);
  const second=(await roster([...hosts].reverse(),'local',execute,'/fixture/ask.py')).agents;
  const identities=rows=>rows.map(a=>JSON.stringify([a.host,a.agent,a.sessionId,a.name])).sort();
  assert.deepEqual(identities(first),identities(second));
});

test('unnamed agents answer to their canonical folder tag without synthetic harness endings',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t),id='11111111-1111-4111-8111-111111111111';
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?[{id,sessionId:id,cwd:'/work/project',status:'idle'}]:[])});
    await f.msg('owner@lid','@project-'+agent+' status');assert.equal(f.asks.length,0);
    await f.msg('owner@lid','@project status');assert.equal(f.asks.length,1);assert.equal(f.asks[0].target.id,id);
  }
});

const suffixIds=['11111111-1111-4111-8111-00000001beef','22222222-2222-4222-8222-00000002beef','33333333-3333-4333-8333-00000003beef'];
async function helpers(ids, extra=[]){
  return (await roster(['local'],'local',async bin=>({stdout:JSON.stringify(bin==='python3'?[...ids.map(id=>({id,name:'helper',status:'idle'})),...extra]:[])}),'/fixture/ask.py')).agents;
}

test('same-name groups compute distinguishing UUID endings together and stale tags cannot transfer when a member leaves',async()=>{
  const first=await helpers(suffixIds);
  assert.deepEqual(first.map(a=>a.handle),['helper-1beef','helper-2beef','helper-3beef']);
  for(const a of first)assert.ok(a.sessionId.endsWith(a.handle.slice('helper-'.length)));
  const after=await helpers(suffixIds.slice(1));
  assert.equal(resolve(after,first[0].handle),null);
  assert.equal(resolve(after,'helper-beef'),null);
  for(const a of first.slice(1))assert.equal(resolve(after,a.handle)?.sessionId,a.sessionId);
});

test('joining members cannot take existing generated names or make an ambiguous UUID ending callable',async()=>{
  const first=await helpers(suffixIds.slice(1));
  const joined=await helpers(suffixIds);
  for(const a of first)assert.equal(resolve(joined,a.handle)?.sessionId,a.sessionId);
  const d='44444444-4444-4444-8444-00000011beef';
  const collision=await helpers([...suffixIds,d]);
  assert.deepEqual(collision.map(a=>a.handle),['helper-01beef','helper-02beef','helper-03beef','helper-11beef']);
  assert.equal(resolve(collision,'helper-1beef'),null);
  assert.equal(resolve(collision,'helper-beef'),null);
  for(const a of first)assert.equal(resolve(collision,a.handle)?.sessionId,a.sessionId);
});

test('standing targets using an absent agent generated name stay held with the UUID-ending reason',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t);let ids=[...suffixIds];
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?ids.map(id=>({id,sessionId:id,name:'helper',status:'idle'})):[])});
    const initial=(await f.e.agentList(true)).agents;
    const savedName=initial.find(a=>a.sessionId===suffixIds[0]).handle;
    const bundle=read(f.rulesFile);bundle.rules[0].target={kind:'standing',agent,host:'local',id:savedName};write(f.rulesFile,bundle);
    ids=ids.slice(1);await f.e.agentList(true);
    await assert.rejects(f.msg('team@g.us','@ai follow up','friend@lid'),error=>error.code==='AGENT_UNRESOLVED' && error.message.includes('UUID ending'));
    assert.equal(f.asks.length,0);assert.equal(Object.values(f.e.state.failures)[0].status,'held');
    assert.equal(read(f.rulesFile).rules[0].target.id,savedName);
  }
});

test('UUID-ending refusal notes do not stop another valid tag from receiving its message',async t=>{
  const f=fixture(t);f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?suffixIds.slice(1).map(id=>({id,name:'helper',status:'idle'})):[])});
  await f.msg('owner@lid','@helper-beef @helper-2beef status');
  assert.deepEqual(f.asks.map(a=>a.target.id),[suffixIds[1]]);
  assert.ok(f.sends.some(s=>s.text.includes('UUID ending') && s.text.includes('ambiguous')));
});

test('generated suffix uniqueness is checked across harnesses before applying a standing target scope',async t=>{
  const f=fixture(t);f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?[{id:suffixIds[1],name:'helper',status:'idle'}]:[{sessionId:suffixIds[2],name:'helper',status:'idle'}])});
  await assert.rejects(f.e.currentAgent({kind:'standing',agent:'codex',host:'local',id:'helper-beef'}),error=>error.code==='AGENT_UNRESOLVED' && error.message.includes('ambiguous'));
  const found=await f.e.currentAgent({kind:'standing',agent:'codex',host:'local',id:'helper-2beef'});
  assert.equal(found.id,suffixIds[1]);
});

test('current generated names retain their UUID owner when another base name overlaps their ending',async()=>{
  const ids=['11111111-1111-4111-8111-00000000beef','22222222-2222-4222-8222-00000000beef'];
  const list=await helpers(ids,[{id:'33333333-3333-4333-8333-00000000beef',name:'helper-1',status:'idle'}]);
  const a=list.find(a=>a.sessionId===ids[0]);
  assert.equal(a.generatedSuffix,'1-00000000beef');
  assert.equal(resolve(list,a.handle)?.sessionId,ids[0]);
});

test('generated lookup validates the appended text against the UUID rather than trusting its label metadata',async()=>{
  const list=await helpers(suffixIds);
  list[0].handle=list[0].name='helper-cafe';
  assert.equal(resolve(list,'helper-cafe'),null);
});

function savedRouteFixture(t,agent='codex'){
  const f=fixture(t);f.e.config.confirmRuleChanges=false;let ids=[...suffixIds];
  f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?ids.map(id=>({id,sessionId:id,name:'helper',status:'idle'})):[])});
  return {...f,agent,target:{kind:'standing',agent,host:'local',id:'helper-1beef'},replace(next){ids=next;}};
}

test('saving generated default and named targets pins full UUIDs before a departed suffix can be reused',async t=>{
  for(const agent of ['claude','codex']){
    const f=savedRouteFixture(t,agent),bundle=read(f.rulesFile);
    bundle.rules[0].target=f.target;bundle.rules[0].named={second:{...f.target,id:'helper-2beef'}};
    const original=JSON.stringify(bundle);await f.e.request({cmd:'rules-set',bundle});
    const saved=read(f.rulesFile).rules[0];
    assert.equal(saved.target.kind,'live');assert.equal(saved.target.id,suffixIds[0]);assert.equal(saved.named.second.id,suffixIds[1]);
    assert.equal(JSON.stringify(bundle),original,'normalizing a proposal does not mutate its caller');
    const d='44444444-4444-4444-8444-00000011beef';f.replace([...suffixIds.slice(1),d]);
    const list=await f.e.agentList(true);assert.equal(resolve(list.agents,'helper-1beef').sessionId,d,'typed tags use the current roster');
    f.e.ask.deliver=async target=>{f.asks.push({target});if(target.id===suffixIds[0])throw Object.assign(new Error('saved agent unavailable'),{notDelivered:true});return {status:'delivered'};};
    await assert.rejects(f.msg('team@g.us','@ai follow the saved rule','friend@lid'),/saved agent unavailable/);
    assert.equal(f.asks.at(-1).target.id,suffixIds[0]);assert.equal(Object.values(f.e.state.failures)[0].status,'held');
    await f.msg('team@g.us','@second named rule','friend@lid');assert.equal(f.asks.at(-1).target.id,suffixIds[1]);
  }
});

test('saving a missing or ambiguous generated route refuses the complete rule update',async t=>{
  for(const id of ['helper-beef','helper-9beef']){
    const f=savedRouteFixture(t),bundle=read(f.rulesFile),before=fs.readFileSync(f.rulesFile,'utf8');
    bundle.rules[0].named={bad:{...f.target,id}};
    await assert.rejects(f.e.request({cmd:'rules-set',bundle}),error=>error.code==='INVALID_SAVED_TARGET' && error.message.includes('UUID ending'));
    assert.equal(fs.readFileSync(f.rulesFile,'utf8'),before);assert.equal(Object.keys(f.e.state.proposals).length,0);
  }
});

test('an actual native name with a UUID-like ending remains a named standing target when saved',async t=>{
  const f=savedRouteFixture(t),bundle=read(f.rulesFile);bundle.rules[0].target=f.target;
  f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?[{id:suffixIds[0],name:'helper-1beef',status:'idle'}]:[])});
  await f.e.request({cmd:'rules-set',bundle});
  assert.deepEqual(read(f.rulesFile).rules[0].target,f.target);
});

test('a rule proposal pins its generated reference before approval and duplicate requests do not rebind it',async t=>{
  const f=savedRouteFixture(t),bundle=read(f.rulesFile);f.e.config.confirmRuleChanges=true;bundle.rules[0].target=f.target;
  const proposed=await f.e.request({cmd:'rules-set',bundle});assert.equal(proposed.held,true);
  assert.equal(f.e.state.proposals[proposed.proposalId].data.bundle.rules[0].target.id,suffixIds[0]);
  f.replace([...suffixIds.slice(1),'44444444-4444-4444-8444-00000011beef']);await f.e.agentList(true);
  const again=await f.e.request({cmd:'rules-set',bundle});assert.equal(again.proposalId,proposed.proposalId);
  await f.msg('owner@lid','confirm '+proposed.proposalId);
  assert.equal(read(f.rulesFile).rules[0].target.id,suffixIds[0]);
});

test('group listener proposals pin generated references before a later owner confirmation',async t=>{
  const f=savedRouteFixture(t);f.e.wa.createGroup=async()=>({id:'pinned@g.us',name:'Pinned'});
  const proposed=await f.e.request({cmd:'group-create',subject:'Pinned',target:f.target});
  assert.equal(f.e.state.proposals[proposed.proposalId].data.target.id,suffixIds[0]);
  f.replace([...suffixIds.slice(1),'44444444-4444-4444-8444-00000011beef']);await f.e.agentList(true);
  await f.msg('owner@lid','confirm '+proposed.proposalId);
  assert.equal(read(f.rulesFile).rules.find(r=>r.chat==='pinned@g.us').target.id,suffixIds[0]);
});

test('queued draft and number-choice routes pin generated send targets before persisting them',async t=>{
  const f=savedRouteFixture(t),bundle=read(f.rulesFile);bundle.rules[0].answerMode='draft';write(f.rulesFile,bundle);
  const draft=await f.e.request({cmd:'send',chat:'team@g.us',target:f.target,message:'Keep the return address'});
  assert.equal(f.e.state.drafts[draft.draftId].target.id,suffixIds[0]);
  f.e.config.othersAccount='own';
  const choice=await f.e.request({cmd:'send',chat:'new-person@lid',chooseNumber:true,target:f.target,message:'Choose a number'});
  assert.equal(f.e.state.proposals[choice.proposalId].data.requests[0].target.id,suffixIds[0]);
});

test('generated request routes keep a held request identity while the retained operation uses the full UUID',async t=>{
  const f=savedRouteFixture(t);f.e.wa.resolve=async()=>{throw new Error('mock address lookup failed');};
  const req=()=>({cmd:'send',chat:'team@g.us',target:{...f.target},message:'Retain this exact origin'});
  await assert.rejects(f.e.request(req()),/mock address lookup failed/);
  const failure=Object.values(f.e.state.failures)[0];assert.equal(read(failure.file).request.target.id,suffixIds[0]);
  f.replace([...suffixIds.slice(1),'44444444-4444-4444-8444-00000011beef']);
  await assert.rejects(f.e.request(req()),{code:'HELD_MESSAGE_EXISTS'});
  assert.equal(Object.keys(f.e.state.failures).length,1);
});

test('saving an unrelated rule edit leaves an existing named route unchanged',async t=>{
  const f=savedRouteFixture(t),before=read(f.rulesFile);before.rules[0].target=f.target;write(f.rulesFile,before);
  f.e.agentExecute=async()=>({stdout:'[]'});
  f.e.ask.script=undefined; // An offline dependency leaves the preview using its saved name.
  const bundle=read(f.rulesFile);bundle.rules[0].label='Updated label';
  await f.e.request({cmd:'rules-set',bundle});
  assert.deepEqual(read(f.rulesFile).rules[0].target,f.target);
});

test('replicated rule saves send already pinned UUID targets to every peer',async t=>{
  const f=fixture(t,{machines:['local','box'],confirmRuleChanges:false}),peerRules=path.join(path.dirname(f.rulesFile),'peer/rules.json');
  write(peerRules,read(f.rulesFile));
  const peer=new Engine({config:{...f.e.config,host:'box'},rulesFile:peerRules,stateFile:path.join(path.dirname(peerRules),'state.json'),wa:f.e.wa,ask:f.e.ask,forward:async(_host,req)=>f.e.request(req)});
  f.e.forward=async(_host,req)=>peer.request(req);
  f.e.agentExecute=async(bin,args)=>({stdout:JSON.stringify(bin==='python3' && !args.includes('--host')?suffixIds.map(id=>({id,name:'helper',status:'idle'})):[])});
  peer.agentExecute=async()=>{throw new Error('replicas must not re-resolve the coordinator binding');};
  const bundle=read(f.rulesFile);bundle.rules[0].target={kind:'standing',agent:'codex',host:'local',id:'helper-1beef'};
  await f.e.request({cmd:'rules-set',bundle});
  assert.equal(read(f.rulesFile).rules[0].target.id,suffixIds[0]);
  assert.deepEqual(read(peerRules),read(f.rulesFile));
});
