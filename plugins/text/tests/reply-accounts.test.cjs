require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net');
const {promisify}=require('node:util'),{execFile}=require('node:child_process');
const {Engine}=require('../engine/lib/engine.cjs'),{write}=require('../engine/lib/store.cjs');
const {inputCompletion}=require('./helpers/engine-fixtures.cjs');
async function fixture(t,{distinct=false,agent='claude',mode='answer',linked=false}={}){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'reply-accounts-')),engines={},options={},prompts=[],sends=[],servers=[];
  t.after(async()=>{await Promise.all(servers.map(s=>new Promise(r=>s.close(r))));fs.rmSync(root,{recursive:true,force:true});});
  const chat='room@g.us',targets={};
  for(const account of ['main','second']){
    const target=targets[account]={kind:'live',agent,host:'box',id:distinct && account==='second'?'22222222-2222-4222-8222-222222222222':'11111111-1111-4111-8111-111111111111'};
    const dir=account==='main'?root:path.join(root,'accounts',account);
    const config={host:'box',homeHost:'box',account,ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',...(account==='main'?{othersAccount:'second',...(linked?{machines:['box','link'],proxyReceivers:['link']}:{})}:{})};
    write(path.join(dir,'config.json'),config);
    write(path.join(dir,'rules.json'),{version:1,rules:[{chat,label:'Workshop',target,answerMode:mode,triggers:{every:true}}]});
    options[account]={config,rulesFile:path.join(dir,'rules.json'),stateFile:path.join(dir,'state.json'),
      ask:{inspect:async(_target,_probe,anchor)=>({compactedAt:0,since:anchor?.id,briefingMarker:anchor?.marker,compactedSince:anchor?false:null}),deliver:async(_t,p)=>{prompts.push(p);return {status:'delivered',[agent==='claude'?'sessionId':'threadId']:target.id};}},
      wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async(c,text,opts)=>{sends.push({account,chat:c,text});return {key:{id:opts.id}};}}};
    engines[account]=new Engine(options[account]);
    const server=net.createServer(c=>{let buffer='';c.on('error',()=>{});c.on('data',async data=>{
      buffer+=data;if(!buffer.includes('\n'))return;const req=JSON.parse(buffer.split('\n')[0]);buffer='';
      let result;try{result=await engines[account].request(req);}catch(e){result={ok:false,code:e.code,error:e.message};}c.end(JSON.stringify(result)+'\n');
    });});
    await new Promise(r=>server.listen(require('../engine/lib/socket.cjs').address(path.join(dir,'engine.sock')),r));servers.push(server);
  }
  let serial=0;
  const receive=account=>engines[account].receive({id:'m'+ ++serial,chat,senders:['owner@lid'],senderLabel:'Owner',text:'hello'});
  const invoke=async(payload,{account,request=false,caller,relay=false}={})=>{
    const env={...process.env,TEXT_HOME:root};
    for(const key of ['TEXT_ACCOUNT','TEXT_TARGET','CLAUDE_CODE_SESSION_ID','CODEX_THREAD_ID','CODEX_SESSION_ID'])delete env[key];
    if(caller)env[caller.agent==='codex'?'CODEX_THREAD_ID':'CLAUDE_CODE_SESSION_ID']=caller.id;
    const child=promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),...(request?['request',...(relay?['--relay']:[])]:['respond','--stdin']),...(account?['--account',account]:[])],{env});
    child.child.stdin.end(JSON.stringify(payload));return JSON.parse((await child).stdout);
  };
  return {root,engines,prompts,sends,receive,invoke,targets,restart:account=>engines[account]=new Engine(options[account])};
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
  delete d.assignment;d.target={kind:'home',agent:'claude',host:'box',cwd:'/fixture/workshop',homeKey:'workshop'};
  d.receipt={status:'delivered',sessionId:f.targets.second.id};e.save();const before=snapshot(f);
  await assert.rejects(f.invoke({cmd:'respond-none',deliveryId,reason:'Not assigned.'},{request:true,caller:f.targets.main}),notYours);
  assert.deepEqual(snapshot(f),before);
  assert.equal((await f.invoke({cmd:'respond-none',deliveryId,reason:'Nothing to answer.'},{request:true,caller:f.targets.second})).closed,deliveryId);
});
test('an unverified persistent target cannot adopt the reply caller as its assignment',async t=>{
  const f=await fixture(t),{deliveryId}=await f.receive('main'),e=f.engines.main,d=e.state.deliveries[deliveryId];
  delete d.assignment;d.target={kind:'home',agent:'claude',host:'box',cwd:'/fixture/workshop',homeKey:'workshop'};d.status='failed';d.receipt={status:'failed'};e.save();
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

for(const agent of ['claude','codex'])test(`${agent}: the relay flag cannot erase or replace the CLI caller`,async t=>{
  const f=await fixture(t,{distinct:true,agent,mode:'listen'}),{deliveryId}=await f.receive('second'),before=snapshot(f);
  for(const cmd of ['respond','respond-none'])for(const receipt of [undefined,{[agent==='claude'?'sessionId':'threadId']:f.targets.second.id}]){
    await assert.rejects(f.invoke({cmd,deliveryId,message:'Bypass.',reason:'Bypass verification.',...(receipt?{receipt}:{})},
      {request:true,relay:true,caller:f.targets.main}),notYours);
    assert.deepEqual(snapshot(f),before);
  }
});
for(const agent of ['claude','codex'])for(const retained of [false,true])
test(`${agent}: ${retained?'retained legacy':'fresh'} deliveries belong to the continuation actually reached`,async t=>{
  const f=await fixture(t,{agent}),b={agent,id:'33333333-3333-4333-8333-333333333333'},field=agent==='claude'?'sessionId':'threadId';
  f.engines.second.ask.deliver=async()=>({status:'delivered',[field]:b.id});
  for(const cmd of ['respond','respond-none']){
    const {deliveryId}=await f.receive('second');let d=f.engines.second.state.deliveries[deliveryId];
    assert.deepEqual(d.assignment,b);
    if(retained){delete d.assignment;f.engines.second.save();f.restart('second');d=f.engines.second.state.deliveries[deliveryId];}
    const before=snapshot(f);
    await assert.rejects(f.invoke({cmd,deliveryId,message:'Stale route.',reason:'Stale routing identity.'},{request:true,caller:f.targets.second}),notYours);
    assert.deepEqual(snapshot(f),before);
    const result=await f.invoke({cmd,deliveryId,message:'Continuation answer.',reason:'Continuation has no answer.'},{request:true,caller:b});
    assert.equal(result.ok,true);
    if(!retained)assert.deepEqual(d.assignment,b);
  }
});
test('queued retry records the continuation’s concrete transport assignment',async t=>{
  const f=await fixture(t),b={agent:'claude',id:'33333333-3333-4333-8333-333333333333'};let attempts=0;
  f.engines.second.ask.deliver=async()=>++attempts===1?{status:'queued'}:{status:'delivered',sessionId:b.id};
  const {deliveryId}=await f.receive('second');f.restart('second');await f.engines.second.retry();
  assert.deepEqual(f.engines.second.state.deliveries[deliveryId].assignment,b);
  assert.equal((await f.invoke({cmd:'respond-none',deliveryId,reason:'Continuation received it.'},{request:true,caller:b})).ok,true);
});
test('engine-signed replies preserve caller identity through the CLI transport and enforce continuation assignment',async t=>{
  const f=await fixture(t,{linked:true}),b={agent:'claude',id:'33333333-3333-4333-8333-333333333333'};
  f.engines.second.ask.deliver=async()=>({status:'delivered',sessionId:b.id});
  const rulesFile=path.join(f.root,'bridge/rules.json');write(rulesFile,{version:1,rules:[]});
  let envelope;
  const bridge=new Engine({config:{host:'link',homeHost:'box',linkedVia:'box',machines:['box','link'],ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},
    rulesFile,stateFile:path.join(f.root,'bridge/state.json'),wa:{},ask:{},
    forward:async(_host,req)=>{envelope=req.envelope;return f.invoke(req,{request:true,relay:true,caller:f.targets.main}).catch(e=>JSON.parse(e.stdout));}});
  f.engines.main.forward=async(_host,req)=>bridge.request(req);
  for(const cmd of ['respond','respond-none']){
    const {deliveryId}=await f.receive('second'),before=snapshot(f);
    await assert.rejects(bridge.request({cmd,deliveryId,message:'Wrong route.',reason:'Wrong route identity.',receipt:{sessionId:f.targets.second.id}}),{code:'NOT_YOUR_DELIVERY'});
    assert.deepEqual(snapshot(f),before);
    assert.equal((await bridge.request({cmd,deliveryId,message:'Signed reply.',reason:'Signed no-answer reply.',receipt:{sessionId:b.id}})).ok,true);
    assert.equal(envelope.payload.kind,'reply');
    const tampered=structuredClone(envelope);tampered.payload.data.receipt.sessionId=f.targets.second.id;
    await assert.rejects(f.engines.main.request({cmd:'relay-event',envelope:tampered}),{code:'UNTRUSTED_RELAY'});
  }
});

for(const agent of ['claude','codex'])test(`${agent}: signed inbound and retained linked deliveries follow the transport assignment`,async t=>{
  const f=await fixture(t,{linked:true}),dir=path.join(f.root,'linked-engine'),b={agent,id:'44444444-4444-4444-8444-444444444444'};
  const a={kind:'live',agent,host:'link',id:f.targets.main.id};
  const options={config:{host:'link',homeHost:'box',linkedVia:'box',machines:['box','link'],ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},
    rulesFile:path.join(dir,'rules.json'),stateFile:path.join(dir,'state.json'),wa:{},
    ask:{inspect:async(_target,_probe,anchor)=>({compactedAt:0,since:anchor?.id,briefingMarker:anchor?.marker,compactedSince:anchor?false:null}),deliver:async()=>({status:'delivered',[agent==='claude'?'sessionId':'threadId']:b.id})},
    forward:async(_host,req)=>f.engines.main.request(req)};
  write(options.rulesFile,{version:1,rules:[{chat:'room@g.us',target:a,answerMode:'answer',triggers:{every:true}}]});
  let linked=new Engine(options);f.engines.main.forward=async(_host,req)=>linked.request(req);
  const complete=inputCompletion(linked);
  for(const retained of [false,true]){
    const {deliveryId}=await f.engines.main.relay('link','inbound',{id:'linked-'+retained,chat:'room@g.us',senders:['owner@lid'],text:'hello'});
    await complete();
    if(retained){delete linked.state.deliveries[deliveryId].assignment;linked.save();linked=new Engine(options);}
    const before=JSON.stringify(linked.state),cmd='respond-none';
    await assert.rejects(linked.request({cmd,deliveryId,reason:'The old route cannot close.',receipt:{[agent==='claude'?'sessionId':'threadId']:a.id}}),{code:'NOT_YOUR_DELIVERY'});
    assert.equal(JSON.stringify(linked.state),before);
    assert.equal((await linked.request({cmd,deliveryId,reason:'The continuation received this.',receipt:{[agent==='claude'?'sessionId':'threadId']:b.id}})).closed,deliveryId);
  }
});

for(const lostAck of [false,true])test(`the real ask adapter records a followed assignment${lostAck?' despite a lost acknowledgement':''}`,async t=>{
  const {Ask}=require('../engine/lib/ask.cjs'),f=await fixture(t),e=f.engines.second,b={agent:'claude',id:'55555555-5555-4555-8555-555555555555'};
  e.agentExecute=async()=>({stdout:'[]'});
  e.ask=new Ask({directory:path.dirname(e.stateFile),script:'/fixture/ask.py',execute:async(_bin,args)=>{
    if(args.includes('--inspect'))return {stdout:'{"compactedAt":0}'};
    write(args[args.indexOf('--metadata')+1],{sessionId:b.id,status:'delivered'});
    write(args[args.indexOf('--outcome')+1],{version:1,kind:'accepted',code:'ENQUEUED'});
    if(lostAck)throw Object.assign(new Error('fixture acknowledgement lost'),{killed:true});
    return {stdout:'',stderr:''};
  }});
  let deliveryId;
  if(lostAck){await assert.rejects(f.receive('second'),{code:'ASK_ACCEPTANCE_UNKNOWN'});deliveryId=Object.keys(e.state.deliveries)[0];}
  else ({deliveryId}=await f.receive('second'));
  assert.deepEqual(e.state.deliveries[deliveryId].assignment,b);const before=snapshot(f);
  await assert.rejects(f.invoke({deliveryId,message:'Old routing id.'},{caller:f.targets.second}),notYours);assert.deepEqual(snapshot(f),before);
  assert.equal((await f.invoke({deliveryId,message:'The transport reached me.'},{caller:b})).ok,true);
});

for(const agent of ['claude','codex'])for(const restarted of [false,true])for(const cmd of ['respond','respond-none'])
test(`${agent}: ${cmd} before acknowledgement ${restarted?'survives restart':'is accepted'} from the concrete recipient`,async t=>{
  const {Ask}=require('../engine/lib/ask.cjs'),f=await fixture(t),e=f.engines.second,b={agent,id:'66666666-6666-4666-8666-666666666666'},field=agent==='claude'?'sessionId':'threadId';
  const rule=e.rules().rules[0];rule.target.agent=agent;write(e.rulesFile,{version:1,rules:[rule]});e.agentExecute=async()=>({stdout:'[]'});
  let ready;const submitted=new Promise(r=>ready=r);let inside;
  e.ask=new Ask({directory:path.dirname(e.stateFile),script:'/fixture/ask.py',execute:async(_bin,args,options)=>{
    if(args.includes('--inspect'))return {stdout:'{"compactedAt":0}'};
    if(options.env.ASK_ASSIGNMENT_FILE)write(options.env.ASK_ASSIGNMENT_FILE,b);
    ready();
    if(restarted)return new Promise(()=>{}); // The old engine is gone; its transport remains in flight.
    const d=Object.values(e.state.deliveries)[0];
    inside=await e.request({cmd,deliveryId:d.id,message:'An early answer.',reason:'An early no-answer reply.',receipt:{[field]:b.id}});
    write(args[args.indexOf('--metadata')+1],{[field]:b.id,status:'delivered'});write(args[args.indexOf('--outcome')+1],{version:1,kind:'accepted',code:'ENQUEUED'});
    return {stdout:'',stderr:''};
  }});
  const incoming=f.receive('second');void incoming.catch(()=>{});await submitted;
  if(restarted){
    f.restart('second');const current=f.engines.second,d=Object.values(current.state.deliveries)[0];
    inside=await current.request({cmd,deliveryId:d.id,message:'An early answer.',reason:'An early no-answer reply.',receipt:{[field]:b.id}});
  }else await incoming;
  assert.equal(inside.ok,true);assert.equal(inside.queued,undefined,'a published assignment permits an immediate answer');
  const current=f.engines.second,d=Object.values(current.state.deliveries)[0];assert.equal(d.responded,true);assert.deepEqual(d.assignment,b);
  assert.ok(Object.values(current.state.failures).every(x=>x.acceptance!=='unknown'));
  assert.ok(f.sends.every(x=>x.chat==='room@g.us'),'verified early replies need no interruption notice');
});
for(const agent of ['claude','codex'])for(const restarted of [false,true])for(const cmd of ['respond','respond-none'])
test(`${agent}: an unknown outcome retains its concrete recipient ${restarted?'after restart':'before restart'} for ${cmd}`,async t=>{
  const {Ask}=require('../engine/lib/ask.cjs'),f=await fixture(t),e=f.engines.second,b={agent,id:'77777777-7777-4777-8777-777777777777'},field=agent==='claude'?'sessionId':'threadId';
  const rule=e.rules().rules[0];rule.target.agent=agent;write(e.rulesFile,{version:1,rules:[rule]});e.agentExecute=async()=>({stdout:'[]'});
  e.ask=new Ask({directory:path.dirname(e.stateFile),script:'/fixture/ask.py',execute:async(_bin,args)=>{
    if(args.includes('--inspect'))return {stdout:'{"compactedAt":0}'};
    write(args[args.indexOf('--metadata')+1],{[field]:b.id,status:'unknown'});write(args[args.indexOf('--outcome')+1],{version:1,kind:'unknown',code:'ACCEPTANCE_UNKNOWN',[field]:b.id});
    throw new Error('fixture unknown acknowledgement');
  }});
  await assert.rejects(f.receive('second'),{code:'ASK_ACCEPTANCE_UNKNOWN'});
  if(restarted)f.restart('second');const current=f.engines.second,d=Object.values(current.state.deliveries)[0],failure=Object.values(current.state.failures)[0];
  assert.deepEqual(d.assignment,b);assert.equal(d.status,'failed');assert.equal(failure.acceptance,'unknown');
  assert.equal(Object.keys(current.state.briefed || {}).length,0);
  const before=snapshot(f);await assert.rejects(f.invoke({cmd,deliveryId:d.id,message:'Wrong caller.',reason:'Wrong recipient.'},{request:true,caller:{agent,id:f.targets.second.id}}),notYours);assert.deepEqual(snapshot(f),before);
  assert.equal((await f.invoke({cmd,deliveryId:d.id,message:'The actual answer.',reason:'The actual recipient has no answer.'},{request:true,caller:b})).ok,true);
  assert.equal(d.responded,true);assert.equal(failure.acceptance,'accepted');assert.equal(failure.status,'sent');
});
for(const agent of ['claude','codex'])for(const restarted of [false,true])test(`${agent}: an early reply waits durably for assignment ${restarted?'across restart':'until transport returns'}`,async t=>{
  const {Ask}=require('../engine/lib/ask.cjs'),f=await fixture(t),e=f.engines.second,b={agent,id:'99999999-9999-4999-8999-999999999999'},field=agent==='claude'?'sessionId':'threadId';
  const rule=e.rules().rules[0];rule.target.agent=agent;write(e.rulesFile,{version:1,rules:[rule]});e.agentExecute=async()=>({stdout:'[]'});
  let ready,assignmentFile;const retained=new Promise(r=>ready=r);
  e.ask=new Ask({directory:path.dirname(e.stateFile),script:'/fixture/ask.py',execute:async(_bin,args,options)=>{
    if(args.includes('--inspect'))return {stdout:'{"compactedAt":0}'};
    assignmentFile=options.env.ASK_ASSIGNMENT_FILE;const d=Object.values(e.state.deliveries)[0];
    const result=await e.request({cmd:'respond-none',deliveryId:d.id,reason:'The actual recipient has no answer.',receipt:{[field]:b.id}});
    assert.equal(result.queued,true);assert.ok(!d.responded);ready();
    if(restarted)return new Promise(()=>{});
    write(assignmentFile,b);write(args[args.indexOf('--metadata')+1],{[field]:b.id,status:'delivered'});write(args[args.indexOf('--outcome')+1],{version:1,kind:'accepted',code:'ENQUEUED'});return {stdout:''};
  }});
  const input=f.receive('second');void input.catch(()=>{});await retained;
  if(restarted){f.restart('second');write(assignmentFile,b);await f.engines.second.retry();}else await input;
  await f.engines.second.drainEarlyReplies();const d=Object.values(f.engines.second.state.deliveries)[0];
  assert.equal(d.responded,true);assert.equal(Object.values(f.engines.second.state.pendingReplies)[0].status,'sent');
});

for(const agent of ['claude','codex'])test(`${agent}: deferred callers cannot choose the assignment`,async t=>{
  const {Ask}=require('../engine/lib/ask.cjs'),f=await fixture(t),e=f.engines.second,b={agent,id:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'},field=agent==='claude'?'sessionId':'threadId';
  const rule=e.rules().rules[0];rule.target.agent=agent;write(e.rulesFile,{version:1,rules:[rule]});e.agentExecute=async()=>({stdout:'[]'});
  e.ask=new Ask({directory:path.dirname(e.stateFile),script:'/fixture/ask.py',execute:async(_bin,args,options)=>{
    if(args.includes('--inspect'))return {stdout:'{"compactedAt":0}'};const d=Object.values(e.state.deliveries)[0];
    for(const id of [f.targets.second.id,b.id])assert.equal((await e.request({cmd:'respond-none',deliveryId:d.id,reason:'Waiting for verified assignment.',receipt:{[field]:id}})).queued,true);
    assert.ok(!d.responded);write(options.env.ASK_ASSIGNMENT_FILE,b);
    write(args[args.indexOf('--metadata')+1],{[field]:b.id,status:'delivered'});write(args[args.indexOf('--outcome')+1],{version:1,kind:'accepted',code:'ENQUEUED'});return {stdout:''};
  }});
  await f.receive('second');await e.drainEarlyReplies();
  const entries=Object.values(e.state.pendingReplies);assert.equal(entries[0].error.code,'NOT_YOUR_DELIVERY');assert.equal(entries[1].status,'sent');assert.deepEqual(Object.values(e.state.deliveries)[0].assignment,b);assert.equal(f.sends.length,0);
});
for(const agent of ['claude','codex'])for(const source of ['metadata','outcome'])test(`${agent}: unknown ${source} alone preserves the concrete identity without acceptance`,async t=>{
  const {Ask}=require('../engine/lib/ask.cjs'),f=await fixture(t),e=f.engines.second,b={agent,id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'},field=agent==='claude'?'sessionId':'threadId';
  const rule=e.rules().rules[0];rule.target.agent=agent;write(e.rulesFile,{version:1,rules:[rule]});e.agentExecute=async()=>({stdout:'[]'});
  e.ask=new Ask({directory:path.dirname(e.stateFile),script:'/fixture/ask.py',execute:async(_bin,args)=>{
    if(args.includes('--inspect'))return {stdout:'{"compactedAt":0}'};
    if(source==='metadata')write(args[args.indexOf('--metadata')+1],{[field]:b.id,status:'unknown'});
    write(args[args.indexOf('--outcome')+1],{version:1,kind:'unknown',code:'ACCEPTANCE_UNKNOWN',...(source==='outcome'?{[field]:b.id}:{})});throw new Error('uncertain fixture');
  }});
  await assert.rejects(f.receive('second'),{code:'ASK_ACCEPTANCE_UNKNOWN'});assert.deepEqual(Object.values(e.state.deliveries)[0].assignment,b);assert.equal(Object.values(e.state.failures)[0].acceptance,'unknown');assert.equal(Object.keys(e.state.briefed || {}).length,0);
});
