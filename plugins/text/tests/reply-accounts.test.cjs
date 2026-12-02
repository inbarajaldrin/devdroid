const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net');
const {promisify}=require('node:util'),{execFile}=require('node:child_process');
const {Engine}=require('../engine/lib/engine.cjs'),{write}=require('../engine/lib/store.cjs');
async function fixture(t,{distinct=false,agent='claude',mode='answer'}={}){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'reply-accounts-')),engines={},prompts=[],sends=[],servers=[];
  t.after(async()=>{await Promise.all(servers.map(s=>new Promise(r=>s.close(r))));fs.rmSync(root,{recursive:true,force:true});});
  const chat='room@g.us',targets={};
  for(const account of ['main','second']){
    const target=targets[account]={kind:'live',agent,host:'box',id:distinct && account==='second'?'22222222-2222-4222-8222-222222222222':'11111111-1111-4111-8111-111111111111'};
    const dir=account==='main'?root:path.join(root,'accounts',account);
    const config={host:'box',homeHost:'box',account,ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',...(account==='main'?{othersAccount:'second'}:{})};
    write(path.join(dir,'config.json'),config);
    write(path.join(dir,'rules.json'),{version:1,rules:[{chat,label:'Workshop',target,answerMode:mode,triggers:{every:true}}]});
    const engine=engines[account]=new Engine({config,rulesFile:path.join(dir,'rules.json'),stateFile:path.join(dir,'state.json'),
      ask:{inspect:async()=>({compactedAt:0}),deliver:async(_t,p)=>{prompts.push(p);return {status:'delivered'};}},
      wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async(c,text,opts)=>{sends.push({account,chat:c,text});return {key:{id:opts.id}};}}});
    const server=net.createServer(c=>{let buffer='';c.on('error',()=>{});c.on('data',async data=>{
      buffer+=data;if(!buffer.includes('\n'))return;const req=JSON.parse(buffer.split('\n')[0]);buffer='';
      let result;try{result=await engine.request(req);}catch(e){result={ok:false,code:e.code,error:e.message};}c.end(JSON.stringify(result)+'\n');
    });});
    await new Promise(r=>server.listen(require('../engine/lib/socket.cjs').address(path.join(dir,'engine.sock')),r));servers.push(server);
  }
  let serial=0;
  const receive=account=>engines[account].receive({id:'m'+ ++serial,chat,senders:['owner@lid'],senderLabel:'Aldrin',text:'hello'});
  const invoke=async(payload,{account,request=false,caller}={})=>{
    const env={...process.env,TEXT_HOME:root};
    for(const key of ['TEXT_ACCOUNT','TEXT_TARGET','CLAUDE_CODE_SESSION_ID','CODEX_THREAD_ID','CODEX_SESSION_ID'])delete env[key];
    if(caller)env[caller.agent==='codex'?'CODEX_THREAD_ID':'CLAUDE_CODE_SESSION_ID']=caller.id;
    const child=promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),...(request?['request']:['respond','--stdin']),...(account?['--account',account]:[])],{env});
    child.child.stdin.end(JSON.stringify(payload));return JSON.parse((await child).stdout);
  };
  return {root,engines,prompts,sends,receive,invoke,targets};
}
test('alternating accounts always identify their account in compact headers',async t=>{
  const f=await fixture(t);
  for(const account of ['main','second','main']){
    const {deliveryId}=await f.receive(account),header=f.prompts.at(-1).split('\n')[0];
    assert.ok(header.includes(' · via '+account+' · '));assert.equal(header.split(deliveryId).length-1,1);
  }
  assert.doesNotMatch(f.prompts.at(-1),/respond --stdin/);
});
test('respond resolves the reply id across accounts through the actual CLI and local sockets',async t=>{
  const f=await fixture(t);
  const a=await f.receive('main'),b=await f.receive('second'),c=await f.receive('main');
  await f.invoke({deliveryId:a.deliveryId,message:'first answer'},{account:'second'});
  await f.invoke({deliveryId:b.deliveryId,message:'second answer'});
  await f.invoke({cmd:'respond',deliveryId:c.deliveryId,message:'third answer'},{request:true,account:'second'});
  assert.deepEqual(f.sends.map(s=>s.account),['main','second','main']);
  assert.deepEqual(f.sends.map(s=>s.chat),['room@g.us','room@g.us','room@g.us']);
});
test('respond-none resolves the reply id and unknown ids refuse',async t=>{
  const f=await fixture(t),{deliveryId}=await f.receive('second');
  await f.invoke({cmd:'respond-none',deliveryId,reason:'No answer is needed.'},{request:true});
  assert.equal(f.engines.second.state.deliveries[deliveryId].responded,true);assert.equal(f.sends.length,0);
  await assert.rejects(f.engines.main.request({cmd:'respond-none',deliveryId:'unknown',reason:'No answer is needed.'}),{code:'UNKNOWN_DELIVERY'});
});
test('ambiguous reply ids refuse before either account sends or closes a delivery',async t=>{
  const f=await fixture(t),{deliveryId}=await f.receive('main');
  f.engines.second.state.deliveries[deliveryId]=structuredClone(f.engines.main.state.deliveries[deliveryId]);f.engines.second.save();
  const before=JSON.stringify(f.engines.main.state.deliveries);
  await assert.rejects(f.engines.main.request({cmd:'respond',deliveryId,message:'wrong account'}),{code:'AMBIGUOUS_DELIVERY'});
  assert.equal(JSON.stringify(f.engines.main.state.deliveries),before);
  assert.equal(f.sends.length,0);assert.ok(!f.engines.main.state.deliveries[deliveryId].responded);assert.ok(!f.engines.second.state.deliveries[deliveryId].responded);
});

test('cross-account routing preserves listen restrictions and refuses duplicate responses',async t=>{
  const f=await fixture(t),e=f.engines.second;
  const rule=e.rules().rules[0];rule.answerMode='listen';write(e.rulesFile,{version:1,rules:[rule]});
  const {deliveryId}=await f.receive('second');
  assert.equal((await f.engines.main.request({cmd:'respond',deliveryId,message:'too early'})).code,'CONTEXT_ONLY');
  assert.equal(f.sends.filter(s=>s.chat==='room@g.us').length,0);
  await f.engines.main.request({cmd:'respond-none',deliveryId,reason:'Context only, no answer.'});
  assert.equal((await f.engines.main.request({cmd:'respond-none',deliveryId,reason:'Context only, no answer.'})).code,'ALREADY_RESPONDED');
});

const snapshot=f=>Object.fromEntries(Object.entries(f.engines).map(([account,e])=>[account,{state:JSON.stringify(e.state),disk:fs.readFileSync(e.stateFile,'utf8')} ]));
const notYours=error=>JSON.parse(error.stdout || error.stderr || '{}').code==='NOT_YOUR_DELIVERY';
for(const agent of ['claude','codex'])for(const mode of ['answer','listen'])for(const cmd of ['respond','respond-none'])
test(`${agent} cannot ${cmd} another agent’s ${mode} delivery through either account`,async t=>{
  const f=await fixture(t,{distinct:true,agent,mode});
  for(const victim of ['main','second']){
    const {deliveryId}=await f.receive(victim),other=victim==='main'?'second':'main',before=snapshot(f),sent=f.sends.length;
    for(const account of ['main','second']){
      const payload=cmd==='respond'?{deliveryId,message:'Not my assignment.'}:{cmd,deliveryId,reason:'Not my assignment.'};
      await assert.rejects(f.invoke(payload,{account,request:cmd==='respond-none',caller:f.targets[other]}),notYours);
      assert.deepEqual(snapshot(f),before);assert.equal(f.sends.length,sent);
    }
  }
});
test('JSON replies use harness identity even when their receipt claims the assigned agent',async t=>{
  const f=await fixture(t,{distinct:true}),{deliveryId}=await f.receive('second'),before=snapshot(f);
  for(const cmd of ['respond','respond-none']){
    await assert.rejects(f.invoke({cmd,deliveryId,message:'Forged receipt.',reason:'Forged receipt.',receipt:{sessionId:f.targets.second.id}},
      {request:true,caller:f.targets.main}),notYours);
    assert.deepEqual(snapshot(f),before);
  }
});
for(const agent of ['claude','codex'])test(`${agent} can answer and close only its own deliveries across accounts`,async t=>{
  const f=await fixture(t,{distinct:true,agent});
  for(const account of ['main','second']){
    const wrongAccount=account==='main'?'second':'main',caller=f.targets[account],first=await f.receive(account),second=await f.receive(account);
    assert.equal((await f.invoke({deliveryId:first.deliveryId,message:'My answer.'},{account:wrongAccount,caller})).ok,true);
    assert.equal((await f.invoke({cmd:'respond-none',deliveryId:second.deliveryId,reason:'My delivery needs no answer.'},{request:true,account:wrongAccount,caller})).closed,second.deliveryId);
  }
  assert.deepEqual(f.sends.map(s=>s.account),['main','second']);
});
test('a same-id receipt from the other harness is refused without changing the assigned delivery',async t=>{
  const f=await fixture(t),{deliveryId}=await f.receive('main'),before=snapshot(f);
  await assert.rejects(f.invoke({deliveryId,message:'Different harness.'},{caller:{agent:'codex',id:f.targets.main.id}}),notYours);
  assert.deepEqual(snapshot(f),before);
});

test('a mismatched caller cannot reconcile a failed delivery or confirm its pending briefing',async t=>{
  const f=await fixture(t,{distinct:true}),{deliveryId}=await f.receive('main'),d=f.engines.main.state.deliveries[deliveryId];
  d.status='failed';d.briefing={ts:Date.now(),role:'pending'};f.engines.main.state.failures.fixture={id:'fixture',status:'held',deliveryId};f.engines.main.save();
  const before=snapshot(f);
  await assert.rejects(f.invoke({deliveryId,message:'Not assigned.'},{account:'second',caller:f.targets.second}),notYours);
  assert.deepEqual(snapshot(f),before);
});
test('a persistent target uses its recorded transport assignment, never the caller’s proposed id',async t=>{
  const f=await fixture(t,{distinct:true}),{deliveryId}=await f.receive('second'),e=f.engines.second,d=e.state.deliveries[deliveryId];
  d.target={kind:'home',agent:'claude',host:'box',cwd:'/fixture/workshop',homeKey:'workshop'};
  d.receipt={status:'delivered',sessionId:f.targets.second.id};e.save();const before=snapshot(f);
  await assert.rejects(f.invoke({cmd:'respond-none',deliveryId,reason:'Not assigned.'},{request:true,caller:f.targets.main}),notYours);
  assert.deepEqual(snapshot(f),before);
  assert.equal((await f.invoke({cmd:'respond-none',deliveryId,reason:'Nothing to answer.'},{request:true,caller:f.targets.second})).closed,deliveryId);
});
test('an unverified persistent target cannot adopt the reply caller as its assignment',async t=>{
  const f=await fixture(t),{deliveryId}=await f.receive('main'),e=f.engines.main,d=e.state.deliveries[deliveryId];
  d.target={kind:'home',agent:'claude',host:'box',cwd:'/fixture/workshop',homeKey:'workshop'};d.status='failed';d.receipt={status:'failed'};e.save();
  const before=snapshot(f);
  await assert.rejects(f.invoke({deliveryId,message:'Assign me from my own receipt.'},{caller:f.targets.main}),notYours);
  assert.deepEqual(snapshot(f),before);
});
test('an unavailable destination still retains a cross-account answer for recovery',async t=>{
  const f=await fixture(t),{deliveryId}=await f.receive('second');
  f.engines.main.reachAccount=async()=>{throw Object.assign(new Error('fixture socket unavailable'),{code:'ECONNREFUSED'});};
  await assert.rejects(f.engines.main.request({cmd:'respond',deliveryId,message:'Keep this answer.'}),error=>error.held===true);
  assert.equal(Object.values(f.engines.main.state.failures).length,1);
  assert.ok(Object.values(f.engines.main.state.failures)[0].requestKey);
});
