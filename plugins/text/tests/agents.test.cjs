const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const {Engine} = require('../engine/lib/engine.cjs');
const {roster,handleOf,listText,resolve} = require('../engine/lib/agents.cjs');
const {write,read} = require('../engine/lib/store.cjs');
const rows={local:[{name:'example-worker-87',sessionId:'11111111-1111-4111-8111-111111111111',pid:1,status:'idle'},{name:'home-a2',sessionId:'22222222-2222-4222-8222-222222222222',pid:2},{name:'home-2e',sessionId:'33333333-3333-4333-8333-333333333333',pid:3},{name:'stopped job',sessionId:'44444444-4444-4444-8444-444444444444',state:'blocked'}],
  box:[{name:'Job hunt (2)',sessionId:'55555555-5555-4555-8555-555555555555',pid:9,status:'busy'}]};
const threads={local:[{id:'01a1aaaa-0000-7000-8000-00000000c0de',name:null,cwd:'/w/example-folder',status:'idle'},{id:'01a1bbbb-0000-7000-8000-00000000beef',name:null,cwd:'/w/example-folder',status:'active'},{id:'01a1cccc-0000-7000-8000-000000000001',name:'old',cwd:'/w/x',status:'notLoaded'}],box:[]};
const execute=async(bin,args)=>bin==='python3'?{stdout:JSON.stringify(threads[args.includes('--host')?args[args.indexOf('--host')+1]:'local'])}:{stdout:JSON.stringify(bin==='claude'?rows.local:rows[args[args.length-2]])};
test('agents keep their own names and named stopped sessions remain callable for either harness',async()=>{
  assert.equal(handleOf('agent-os-b6'),'agent-os-b6');assert.equal(handleOf('Job hunt (2)'),'job-hunt-2');assert.equal(handleOf('/backup-hardisk'),'backup-hardisk');
  const {agents}=await roster(['local','box'],'local',execute);
  assert.deepEqual(agents.map(a=>a.handle).sort(),['example-worker-87','home-2e','home-a2','job-hunt-2','stopped-job']);
  const shown=(await roster(['local','box'],'local',execute,'/ask.py')).agents.filter(a=>a.agent==='codex');
  assert.deepEqual(shown.map(a=>a.handle).sort(),['example-folder-beef','example-folder-c0de','old']);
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
test('the chat trigger and every running tag call each agent once',async t=>{
  for(const [label,triggers,text,ids] of [
    ['ownerEvery',{ownerEvery:true},'@helper status',[chatTarget.id,helperTarget.id]],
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
test('swipes, chat commands and help keep precedence over tags',async t=>{
  const f=callsFixture(t,{triggers:{ownerEvery:true},commands:{'/check':{type:'instruction',host:'local',text:'Check status'}}});
  await f.e.receive({id:'swipe',chat:'team@g.us',senders:['owner@lid'],text:'@helper @ai status',quotedOwn:true,quotedTarget:chatTarget});
  assert.deepEqual(f.asks.map(a=>a.target.id),[chatTarget.id]);
  await f.msg('team@g.us','/check @helper');assert.deepEqual(f.asks.map(a=>a.target.id),[chatTarget.id,chatTarget.id]);
  await f.msg('team@g.us','/help');assert.equal(f.asks.length,2);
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
test('unloaded Codex threads stay asleep when named or within the configured activity window',async()=>{
  const now=Date.parse('2026-12-01T12:00:00Z'),hour=3600000;
  const inputs=[
    ['recent',null,(now-hour)/1000],['boundary',null,now-24*hour],['expired',null,(now-24*hour-1)/1000],
    ['named','saved-agent',1],['missing',null,undefined],['invalid',null,'invalid'],['iso',null,new Date(now-hour).toISOString()],
  ].map(([id,name,updatedAt])=>({id,name,updatedAt,cwd:'/w/'+id,status:'notLoaded'}));
  inputs.push({id:'loaded',cwd:'/w/loaded',status:'idle'});
  const execute=async bin=>({stdout:JSON.stringify(bin==='python3'?inputs:[])});
  const list=await roster(['local'],'local',execute,'/ask.py',{now});
  assert.deepEqual(list.agents.map(a=>a.sessionId),['recent','boundary','named','iso','loaded']);
  assert.ok(list.agents.filter(a=>a.sessionId!=='loaded').every(a=>a.status==='asleep'));
  assert.match(listText(list,['local'],'asleep'),/@recent\s+Codex\s+asleep/);
  assert.doesNotMatch(listText(list,['local'],'asleep'),/@loaded/);
  const narrow=await roster(['local'],'local',execute,'/ask.py',{now,codexAsleepHours:0.5});
  assert.deepEqual(narrow.agents.map(a=>a.sessionId),['named','loaded']);
});
test('the engine passes its asleep window and clock to the roster',async t=>{
  const f=fixture(t),now=Date.parse('2026-12-01T12:00:00Z');f.e.now=()=>now;
  f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?[{id:'saved',status:'notLoaded',cwd:'/w/recent',updatedAt:now-2*3600000}]:[])});
  f.e.config.codexAsleepHours=1;assert.equal((await f.e.agentList(true)).agents.length,0);
  f.e.config.codexAsleepHours=3;assert.equal((await f.e.agentList(true)).agents[0].status,'asleep');
});
test('asleep window config rejects malformed values and accepts zero and fractional hours',t=>{
  for(const key of ['agentAsleepHours','codexAsleepHours']){
    for(const value of [-1,'24',null,Infinity,NaN])assert.throws(()=>fixture(t,{[key]:value}),{code:'INVALID_CONFIG'});
    for(const value of [0,0.5,24])assert.doesNotThrow(()=>fixture(t,{[key]:value}));
  }
});
test('the owner calls an asleep Codex thread alongside Claude using the ordinary delivery path',async t=>{
  const f=fixture(t);await f.msg('other@g.us','@example-worker-87 @old say hi');
  assert.deepEqual(f.asks.map(a=>a.target.agent).sort(),['claude','codex']);
  assert.ok(Object.values(f.e.state.deliveries).every(d=>d.status==='accepted'));
});
test('unknown tags are named once, privately, while matched agents still receive the message',async t=>{
  for(const [chat,privateChat,expected] of [['owner@lid',false,'owner@lid'],['team@g.us',false,'notices@g.us'],['team@g.us',true,'team@g.us']])await t.test(chat+privateChat,async t=>{
    const f=callsFixture(t,{private:privateChat,named:{alias:helperTarget}});f.e.config.noticeChat='notices@g.us';
    await f.msg(chat,'@helper @missing, @MISSING @other! @alias @ai status');
    assert.ok(f.asks.some(a=>a.target.id===helperTarget.id));
    const notes=f.sends.filter(s=>s.text.includes('Unknown agent tag:'));assert.equal(notes.length,1);
    assert.equal(notes[0].chat,expected);assert.match(notes[0].text,/@missing, @other/);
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
test('unknown tags are reported in swipes and commands without changing who they call',async t=>{
  const f=callsFixture(t,{commands:{'/check':{type:'instruction',host:'local',text:'Check status'}}});
  await f.e.receive({id:'swipe-unknown',chat:'team@g.us',senders:['owner@lid'],text:'@helper @missing status',quotedOwn:true,quotedTarget:chatTarget});
  await f.msg('team@g.us','/check @helper @missing');
  assert.deepEqual(f.asks.map(a=>a.target.id),[chatTarget.id,chatTarget.id]);
  assert.equal(f.sends.filter(s=>s.text.includes('Unknown agent tag: @missing')).length,2);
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
  const f=fixture(t);await f.msg('other@g.us','@example-folder-codex-beef check the figure');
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
    {id:'named',name:'kept',status:'notLoaded',updatedAt:1},
  ];
  const execute=async(bin,args)=>({stdout:JSON.stringify(bin==='python3'?data:data.map(({id,...row})=>({...row,sessionId:id,status:row.status==='notLoaded'?'stopped':row.status})))});
  const list=await roster(['local'],'local',execute,'/ask.py',{now,agentAsleepHours:24});
  for(const harness of ['claude','codex']){
    const agents=list.agents.filter(a=>a.agent===harness);
    assert.deepEqual(agents.map(a=>a.sessionId),data.filter(a=>a.id!=='old').map(a=>a.id));
    assert.equal(agents.find(a=>a.sessionId==='folder').name,'plain-folder');
    assert.equal(agents.find(a=>a.sessionId==='named').status,'asleep');
    assert.ok(agents.filter(a=>a.sessionId.includes('-')).every(a=>a.name.startsWith('same-') && a.name.endsWith('beef')));
  }
  // The same id on two hosts cannot be told apart by its ending; it must never route by guess.
  assert.ok(list.agents.filter(a=>a.sessionId.includes('-')).every(a=>!a.unique));
  const unique=await roster(['local'],'local',async bin=>({stdout:JSON.stringify(bin==='python3'?[data[1]]:[{...data[0],sessionId:data[0].id}])}),'/ask.py',{now});
  assert.equal(new Set(unique.agents.map(a=>a.name)).size,2);
  assert.ok(unique.agents.every(a=>a.unique && a.name===a.handle));
  const narrow=await roster(['local'],'local',execute,'/ask.py',{now,agentAsleepHours:0,codexAsleepHours:24});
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

test('Codex migration aliases and saved stamps use the thread id and canonical reply name',async t=>{
  const f=fixture(t,{legacyHost:'local'}),id=threads.local[1].id;
  for(const [n,text] of ['@example-folder-beef hello','@example-folder-codex-beef hello'].entries()) await f.e.receive({id:'alias'+n,chat:'owner@lid',senders:['owner@lid'],text});
  await f.e.receive({id:'stamp',chat:'owner@lid',senders:['owner@lid'],text:'follow up',quotedOwn:true,quotedText:'`Codex · example-folder-codex-beef`\n\nold\n\n_'+id+'_'});
  const bundle=read(f.rulesFile);bundle.rules[0].style='stamped';bundle.rules[0].target={kind:'standing',agent:'codex',host:'local',id:'example-folder-codex-beef'};write(f.rulesFile,bundle);
  await f.msg('team@g.us','@ai follow up');
  assert.equal(f.asks.length,4);assert.ok(f.asks.every(a=>a.target.id===id && a.target.name==='example-folder-beef'));
  for(const d of Object.values(f.e.state.deliveries)) await f.e.request({cmd:'respond',deliveryId:d.id,message:'Ready'});
  assert.ok(f.sends.filter(s=>s.text.includes('Ready')).every(s=>s.text.includes('Codex · example-folder-beef')));
  assert.ok(!f.sends.some(s=>s.text.includes('Unknown agent tag')));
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


test('an id-suffixed migration alias stays valid after the other folder agent leaves the roster',async()=>{
  const id=threads.local[1].id;
  const list=await roster(['local'],'local',async bin=>({stdout:JSON.stringify(bin==='python3'?[threads.local[1]]:[])}),'/ask.py');
  assert.equal(list.agents[0].name,'example-folder');
  for(const alias of ['example-folder','example-folder-codex','example-folder-codex-beef']) assert.equal(resolve(list.agents,alias).sessionId,id);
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

test('review 1: exact live UUIDs never resolve through another agent name, including external delivery',async t=>{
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

test('review 3: historical folder aliases and saved standing routes stay bound across rename, restart and replacement',async t=>{
  const f=fixture(t),a='11111111-1111-4111-8111-111111111111',b='22222222-2222-4222-8222-222222222222';
  let threads=[{id:a,cwd:'/work/project',status:'idle'}];
  const execute=async bin=>({stdout:JSON.stringify(bin==='python3'?threads:[])});
  f.e.agentExecute=execute;
  await f.e.agentList(true);
  const bundle=read(f.rulesFile);bundle.rules[0].target={kind:'standing',agent:'codex',host:'local',id:'project-codex'};write(f.rulesFile,bundle);
  await f.msg('team@g.us','@ai bind it');
  assert.equal(read(f.rulesFile).rules[0].target.id,a,'saved route is migrated to its exact UUID');
  threads=[{id:a,name:'renamed',cwd:'/work/project',status:'idle'},{id:b,cwd:'/work/project',status:'idle'}];
  const restarted=new Engine({config:f.e.config,rulesFile:f.rulesFile,stateFile:f.e.stateFile,ask:f.e.ask,wa:f.e.wa});restarted.agentExecute=execute;
  const list=await restarted.agentList(true);
  assert.equal(resolve(list.agents,'project-codex').sessionId,a);
  await restarted.receive({id:'after-rename',chat:'owner@lid',senders:['owner@lid'],text:'@project-codex follow up'});
  assert.equal(f.asks.at(-1).target.id,a);
  const old={kind:'standing',agent:'codex',host:'local',id:'project-codex'};
  const quotedText='_text:'+Buffer.from(JSON.stringify(old)).toString('base64url')+'_';
  await restarted.receive({id:'old-stamp',chat:'owner@lid',senders:['owner@lid'],text:'reply to old stamp',quotedOwn:true,quotedText});
  assert.equal(f.asks.at(-1).target.id,a);
  // Even an old stamp without a UUID follows the historical binding when that agent is absent.
  threads=[{id:b,cwd:'/work/project',status:'idle'}];await restarted.agentList(true);
  const target=await restarted.currentAgent({kind:'standing',agent:'codex',host:'local',id:'project-codex'});
  assert.equal(target.id,a);
  assert.notEqual(resolve((await restarted.agentList()).agents,'project-codex')?.sessionId,b);
});

test('review 3: saved UUID return addresses seed alias ownership before a renamed agent is listed',async t=>{
  const f=fixture(t),a='11111111-1111-4111-8111-111111111111',b='22222222-2222-4222-8222-222222222222';
  const bundle=read(f.rulesFile);bundle.rules[0].target={kind:'live',agent:'codex',host:'local',id:a,name:'project-codex'};write(f.rulesFile,bundle);
  f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?[{id:a,name:'renamed',cwd:'/work/project',status:'idle'},{id:b,cwd:'/work/project',status:'idle'}]:[])});
  assert.equal(resolve((await f.e.agentList(true)).agents,'project-codex').sessionId,a);
});

test('review 5: every displayed tag, including underscores and empty normalized names, is callable',async t=>{
  for(const agent of ['claude','codex']){
    const f=fixture(t),ids=['11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222'];
    const rows=[{id:ids[0],sessionId:ids[0],name:'_helper',cwd:'/work/helper',status:'idle'},{id:ids[1],sessionId:ids[1],name:'!!!',cwd:'/work/fallback',status:'idle'}];
    f.e.agentExecute=async bin=>({stdout:JSON.stringify((bin==='python3')===(agent==='codex')?rows:[])});
    const list=await f.e.agentList(true);assert.ok(list.agents.every(a=>a.handle.length>0));
    for(const a of list.agents)await f.msg('owner@lid','@'+a.handle+' status');
    assert.deepEqual(f.asks.map(a=>a.target.id),ids);
  }
});

test('review 3: a historically ambiguous alias stays blocked after one occupant leaves',async t=>{
  const f=fixture(t),a='11111111-1111-4111-8111-111111111111',b='22222222-2222-4222-8222-222222222222';
  let threads=[{id:a,cwd:'/work/project',status:'idle'},{id:b,cwd:'/work/project',status:'idle'}];
  f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?threads:[])});
  await f.e.agentList(true);
  threads=[{id:b,name:'project-codex',cwd:'/work/project',status:'idle'}];await f.e.agentList(true);
  await assert.rejects(f.e.currentAgent({kind:'standing',agent:'codex',host:'local',id:'project-codex'}),{code:'AGENT_UNRESOLVED'});
  assert.notEqual(resolve((await f.e.agentList()).agents,'project-codex')?.sessionId,b);
});

test('review 3: UUID-less saved aliases without historical evidence cannot bind to a replacement occupant',async t=>{
  const f=fixture(t),a='11111111-1111-4111-8111-111111111111',b='22222222-2222-4222-8222-222222222222';
  const bundle=read(f.rulesFile);bundle.rules[0].target={kind:'standing',agent:'codex',host:'local',id:'project-codex'};write(f.rulesFile,bundle);
  f.e.agentExecute=async bin=>({stdout:JSON.stringify(bin==='python3'?[{id:a,name:'renamed',cwd:'/work/project',status:'idle'},{id:b,cwd:'/work/project',status:'idle'}]:[])});
  await assert.rejects(f.msg('team@g.us','@ai held','friend@lid'),{code:'AGENT_UNRESOLVED'});
  assert.equal(f.asks.length,0);assert.equal(Object.values(f.e.state.failures)[0].status,'held');
  assert.equal(read(f.rulesFile).rules[0].target.id,'project-codex');
});
