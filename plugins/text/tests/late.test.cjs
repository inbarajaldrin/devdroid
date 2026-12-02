require('../../../test-support/home.cjs');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {Engine}=require('../engine/lib/engine.cjs');
const {normalize}=require('../engine/lib/normalize.cjs');
const {write,read}=require('../engine/lib/store.cjs');
const {retain}=require('../engine/lib/intake.cjs');
const {nativeId}=require('./native-id.cjs');
const target={kind:'live',agent:'claude',host:'local',id:'11111111-1111-4111-8111-111111111111'};
function fixture(t,config={}){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-late-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  let clock=Date.parse('2026-11-30T17:38:00Z');
  const sends=[],asks=[],rule={chat:'project@g.us',label:'Project',answerMode:'answer',target,allow:['person@lid'],triggers:{every:true}};
  const options={config:{host:'local',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],noticeChat:'notices@g.us',aiPrefix:'AI: ',timeZone:'UTC',...config},rulesFile:path.join(dir,'rules.json'),stateFile:path.join(dir,'state.json'),now:()=>clock,
    wa:{messageId:nativeId,status:async()=>({ready:true,linked:true}),resolve:async c=>c==='me'?'owner@lid':c,send:async(chat,text,opts)=>{sends.push({chat,text,opts});return {key:{id:opts.id}};}},
    ask:{deliver:async(target,prompt)=>{asks.push(prompt);return {status:'delivered'};}}};
  write(options.rulesFile,{version:1,rules:[rule]});
  const engine=new Engine(options);engine.state.firstSeenAt=clock/1000-86400;engine.catchupCutoff=engine.state.firstSeenAt;engine.save();
  const message=(extra={})=>({id:'question',chat:rule.chat,senders:['person@lid'],senderLabel:'Person',text:'hello',timestamp:clock/1000,receivedAt:clock,...extra});
  return {dir,engine,options,sends,asks,message,get now(){return clock;},advance:ms=>clock+=ms};
}
test('inbound timestamps survive normalization, intake, records and delivery; only late prompts show times',async t=>{
  const f=fixture(t),sent=f.now/1000-480;
  const m=normalize({key:{id:'question',remoteJid:'project@g.us',participant:'person@lid'},pushName:'Person',messageTimestamp:{toString:()=>String(sent)},receivedAt:f.now,delayReason:'WhatsApp was down',message:{conversation:'hello'}},[]);
  retain(f.engine.intakeDirectory,m);
  assert.equal(read(path.join(f.engine.intakeDirectory,fs.readdirSync(f.engine.intakeDirectory)[0])).message.timestamp,sent);
  const result=await f.engine.receive(m),d=f.engine.state.deliveries[result.deliveryId],inbound=f.engine.state.inbound['project@g.us:question'];
  assert.equal(inbound.message.timestamp,sent);assert.equal(inbound.message.receivedAt,f.now);
  assert.equal(d.timestamp,sent);assert.equal(d.receivedAt,f.now);assert.equal(d.agentDeliveredAt,f.now);
  assert.match(f.asks[0],/^\[WhatsApp[^\n]+\]\n\[sent /);
  assert.match(f.asks[0],/sent Nov 30, 5:30 PM UTC, reached engine .*5:38 PM UTC, delivered .*5:38 PM UTC \(8 min late; WhatsApp was down\)/);
  await f.engine.receive(f.message({id:'ontime'}));assert.doesNotMatch(f.asks[1],/min late|reached engine/);
});
test('lateness uses the configurable strict threshold in both directions',async t=>{
  const f=fixture(t,{lateMessageMinutes:3});
  await f.engine.receive(f.message({id:'boundary',timestamp:f.now/1000-180}));assert.doesNotMatch(f.asks.at(-1),/min late/);
  await f.engine.receive(f.message({id:'over',timestamp:f.now/1000-181}));assert.match(f.asks.at(-1),/3 min late/);
  const timing=require('../engine/lib/timing.cjs');
  assert.equal(timing.outbound(f.options.config,f.now-180000,f.now),'');assert.match(timing.outbound(f.options.config,f.now-180001,f.now),/_written/);
  assert.throws(()=>new Engine({...f.options,config:{...f.options.config,lateMessageMinutes:-1}}),{code:'INVALID_CONFIG'});
});
test('outbound held retry across restart keeps its written time and adds one italic lateness line',async t=>{
  const f=fixture(t),send=f.options.wa.send,written=f.now;
  f.options.wa.send=async()=>{throw Object.assign(new Error('reconnecting'),{code:'WA_RECONNECTING',notDelivered:true});};
  await assert.rejects(f.engine.request({cmd:'send',chat:'me',message:'build done',style:'plain'}));
  f.advance(11*60000);f.options.wa.send=send;
  const restarted=new Engine(f.options);await restarted.startup();
  const post=f.sends.find(s=>s.text.includes('build done'));assert.ok(post);assert.match(post.text,/build done\n\n_written .*5:38 PM UTC, sent .*5:49 PM UTC \(WhatsApp was down\)_$/);
  const record=restarted.state.sent[post.opts.id];assert.equal(record.writtenAt,written);assert.equal(record.sentAt,f.now);assert.equal((post.text.match(/_written/g)||[]).length,1);
  await restarted.request({cmd:'send',chat:'me',message:'on time',style:'plain'});assert.equal(f.sends.at(-1).text,'AI: on time');
});
test('outbound timing includes time spent reaching the engine and survives signed forwarding',async t=>{
  const f=fixture(t),writtenAt=f.now-480000;
  f.options.config.linkedVia='home';f.options.config.machines=['local','home'];
  let source,home;
  f.options.forward=async(_host,req)=>home.request(req);
  source=new Engine(f.options);
  home=new Engine({...f.options,stateFile:path.join(f.dir,'home.json'),config:{...f.options.config,host:'home',homeHost:'home',linkedVia:undefined,proxyReceivers:['local']},forward:async(_host,req)=>source.request(req)});
  await source.request({cmd:'send',chat:'me',message:'from afar',style:'plain',writtenAt});
  assert.match(f.sends.at(-1).text,/from afar\n\n_written .*5:30 PM UTC, sent .*5:38 PM UTC_/);
  assert.equal(home.state.sent[f.sends.at(-1).opts.id].writtenAt,writtenAt);
});
test('undecryptable input waits for resend; a decrypted copy cancels its notice and delivers once',async t=>{
  const f=fixture(t),stub=f.message({text:'',unreadable:true});
  await f.engine.receive(stub);assert.equal(f.asks.length,0);await f.engine.retry();assert.equal(f.sends.length,0);
  f.advance(45000);await f.engine.receive(f.message());f.advance(60000);await f.engine.retry();
  assert.equal(f.asks.length,1);assert.equal(f.sends.length,0);assert.equal(f.engine.state.unreadable['project@g.us:question'].status,'recovered');
  assert.equal((await f.engine.receive(f.message())).duplicate,true);
  assert.equal(Object.values(f.engine.state.deliveries)[0].receivedAt,stub.receivedAt);
});
test('an unreadable message survives restart and reports chat, sender, time and resend after grace',async t=>{
  const f=fixture(t);await f.engine.receive(f.message({text:'',unreadable:true}));f.advance(61000);
  const restarted=new Engine(f.options);await restarted.startup();
  assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'notices@g.us');assert.match(f.sends[0].text,/Project from Person at .*5:38 PM UTC couldn't be read.*resend/);
  await restarted.retry();assert.equal(f.sends.length,1);
  await restarted.receive(f.message());assert.equal(f.asks.length,1);
});
test('unknown-chat unreadables are recorded without notices; owner messages do get notices',async t=>{
  const f=fixture(t,{unreadableGraceMs:0});
  await f.engine.receive(f.message({id:'unknown',chat:'unknown@lid',text:'',unreadable:true}));await f.engine.retry();assert.equal(f.sends.length,0);
  assert.ok(f.engine.state.unreadable['unknown@lid:unknown']);
  await f.engine.receive(f.message({id:'owner',chat:'owner@lid',senders:['owner@lid'],text:'',unreadable:true}));await f.engine.retry();assert.equal(f.sends.length,1);
});
test('old history is recorded with an owner notice while out-of-order backlog survives restart',async t=>{
  const f=fixture(t);await f.engine.receive(f.message({id:'later'}));
  const restarted=new Engine(f.options);await restarted.receive(f.message({id:'earlier',timestamp:f.now/1000-480}));assert.equal(f.asks.length,2);
  await restarted.receive(f.message({id:'history',timestamp:restarted.state.firstSeenAt-1}));assert.equal(f.asks.length,2);
  const notice=f.sends.at(-1).text;assert.match(notice,/(?:before|predat).*(?:install|engine)/i);assert.match(notice,/resend/i);
  assert.equal(restarted.state.inbound['project@g.us:history'].status,'ignored');
  await restarted.receive(f.message({id:'history',timestamp:restarted.state.firstSeenAt-1}));assert.equal(f.sends.length,1);
});
test('dedupe keys survive pruning well beyond 600 inbound payloads and a restart',async t=>{
  const f=fixture(t);await f.engine.receive(f.message());
  for(let i=0;i<650;i++)f.engine.state.inbound['project@g.us:noise'+i]={message:{id:'noise'+i,chat:'project@g.us'},status:'ignored',ts:f.now+i};
  f.engine.save();assert.ok(Object.keys(f.engine.state.inbound).length<=600);
  const restarted=new Engine(f.options);assert.equal((await restarted.receive(f.message())).duplicate,true);assert.equal(f.asks.length,1);
});
test('SIGTERM during pinned-receiver intake preserves the acknowledged input for restart',async t=>{
  const f=fixture(t),script=path.join(f.dir,'signal.cjs');
  fs.writeFileSync(script,`
const {EventEmitter}=require('node:events');
const {receiver}=require(${JSON.stringify(path.join(__dirname,'receiver-fixture.cjs'))});
const {stopWork}=require(${JSON.stringify(path.resolve(__dirname,'../engine/daemon.cjs'))});
(async()=>{
  const {transport}=await import(${JSON.stringify(require('node:url').pathToFileURL(path.resolve(__dirname,'../engine/baileys/transport.mjs')).href)});
  const ev=new EventEmitter(),sock={ev,ws:new EventEmitter(),end(){},user:{id:'bot@s.whatsapp.net'}};
  let settings;
  const dependencies={default:opts=>{settings=opts;return sock;},useMultiFileAuthState:async()=>({state:{creds:{me:{id:'bot@s.whatsapp.net'}}},saveCreds:async()=>{}}),Browsers:{macOS:()=>''},DisconnectReason:{},pino:()=>({})};
  const wa=await transport({directory:${JSON.stringify(f.dir)},config:{},dependencies,onMessage:()=>new Promise(()=>{}),onError:e=>{throw e;}});
  process.once('SIGTERM',async()=>{await stopWork({pendingPosts:new Map()},wa,20);process.exit(0);});
  const r=receiver(${JSON.stringify(f.dir)},settings.retainInbound,{sendReceipt:async()=>{process.kill(process.pid,'SIGTERM');}});
  r.scope.config.finishInbound=settings.finishInbound;r.msg.messageTimestamp=${f.now/1000-480};
  await r.handler({attrs:{id:'received',from:'project@g.us',participant:'person@lid',t:String(r.msg.messageTimestamp)}});
  setInterval(()=>{},1000);
})().catch(e=>{console.error(e);process.exit(1);});
`);
  await require('node:util').promisify(require('node:child_process').execFile)(process.execPath,[script],{timeout:10000});
  const files=fs.readdirSync(f.engine.intakeDirectory);assert.equal(files.length,1);
  assert.equal(read(path.join(f.engine.intakeDirectory,files[0])).message.text,'original text');
  const restarted=new Engine(f.options);await restarted.startup();assert.equal(f.asks.length,1);assert.match(f.asks[0],/original text/);
  assert.equal(fs.readdirSync(f.engine.intakeDirectory).length,0);
});
test('ping exposes catch-up without changing the transport status',async t=>{
  const f=fixture(t);f.options.wa.status=async()=>({ready:true,linked:true,catchingUp:true,intakePending:7});
  const status=await f.engine.request({cmd:'ping'});assert.equal(status.catchingUp,true);assert.equal(status.intakePending,7);
});
test('a known own-message echo resolves its envelope placeholder without a false notice',async t=>{
  const f=fixture(t,{unreadableGraceMs:0});await f.engine.receive(f.message({text:'',unreadable:true}));
  assert.equal((await f.engine.receive(f.message({fromMe:true,text:'AI: engine echo'}))).ignored,'echo');
  await f.engine.retry();assert.equal(f.sends.length,0);assert.equal(f.engine.state.unreadable['project@g.us:question'].status,'echo');
});
test('restart recovery keeps non-content and known own echoes ignored',async t=>{
  const f=fixture(t);
  retain(f.engine.intakeDirectory,f.message({id:'protocol',text:'',raw:{message:{protocolMessage:{}}}}));
  retain(f.engine.intakeDirectory,f.message({id:'own',fromMe:true,text:'AI: a prior engine post'}));
  const restarted=new Engine(f.options);await restarted.startup();
  assert.equal(Object.keys(restarted.state.failures).length,0);assert.equal(f.sends.length,0);assert.equal(f.asks.length,0);assert.equal(fs.readdirSync(f.engine.intakeDirectory).length,0);
});
test('a successful resend cancels an unreadable notice held through an outage',async t=>{
  const f=fixture(t),send=f.options.wa.send;let offline=true;
  f.options.wa.status=async()=>({ready:!offline});
  f.options.wa.send=async(...args)=>{if(offline)throw Object.assign(new Error('link down'),{code:'WA_RECONNECTING',notDelivered:true});return send(...args);};
  await f.engine.receive(f.message({text:'',unreadable:true}));f.advance(90000);await f.engine.retry();
  const item=f.engine.state.unreadable['project@g.us:question'];assert.equal(item.status,'notice-held');const failure=f.engine.state.failures[item.failureId];assert.equal(failure.status,'retrying');
  await f.engine.receive(f.message());offline=false;await f.engine.retry();assert.equal(f.asks.length,1);assert.equal(f.sends.length,0);assert.equal(failure.status,'discarded');assert.equal(f.engine.retryQueue.count(),0);
});
test('ignored add-ons are audited without resend notices and unacknowledged envelopes await redelivery',async t=>{
  const f=fixture(t,{unreadableGraceMs:0});await f.engine.receive(f.message({text:'',unreadable:true,auditOnly:true}));await f.engine.retry();assert.equal(f.sends.length,0);assert.equal(f.engine.state.unreadable['project@g.us:question'].status,'recorded');
  retain(f.engine.intakeDirectory,f.message({id:'waiting',text:'',unreadable:true,raw:{envelopeOnly:true}}));
  const restarted=new Engine(f.options);await restarted.startup();f.advance(180000);await restarted.retry();assert.equal(f.sends.length,0);assert.equal(fs.readdirSync(f.engine.intakeDirectory).length,1);
  await restarted.receive(f.message({id:'waiting'}));assert.equal(f.asks.length,1);assert.equal(fs.readdirSync(f.engine.intakeDirectory).length,0);
});
test('resend recovery survives a notice already in flight, including a later send failure',async t=>{
  for(const fail of [false,true]){
    const f=fixture(t,{unreadableGraceMs:0}),send=f.options.wa.send;let release,started;
    const gate=new Promise(r=>release=r),sending=new Promise(r=>started=r);
    f.options.wa.send=async(...args)=>{started();await gate;if(fail)throw Object.assign(new Error('down'),{code:'WA_RECONNECTING',notDelivered:true});return send(...args);};
    await f.engine.receive(f.message({text:'',unreadable:true}));const retry=f.engine.retry();await sending;
    await f.engine.receive(f.message());release();await retry;
    assert.equal(f.engine.state.unreadable['project@g.us:question'].status,'recovered');assert.equal(f.engine.retryQueue.count(),0);assert.equal(f.asks.length,1);
    if(fail){assert.equal(f.sends.length,0);assert.ok(Object.values(f.engine.state.failures).every(f=>f.status==='discarded'));}
  }
});
test('intake recovery ignores unruled chatter and keeps the installation boundary for old history',async t=>{
  const f=fixture(t);retain(f.engine.intakeDirectory,f.message({id:'chatter',chat:'outsider@lid'}));
  retain(f.engine.intakeDirectory,f.message({id:'old-history',timestamp:f.engine.state.firstSeenAt-1}));
  const restarted=new Engine(f.options);await restarted.startup();
  assert.equal(Object.keys(restarted.state.failures).length,0);assert.equal(f.asks.length,0);assert.equal(f.sends.length,1);assert.match(f.sends[0].text,/(?:before|predat).*(?:install|engine)/i);
  assert.equal(restarted.state.inbound['project@g.us:old-history'].status,'ignored');assert.equal(fs.readdirSync(f.engine.intakeDirectory).length,0);
});

test('late timing follows each compact header in a batch and retained dispatch',async t=>{
  const f=fixture(t);await f.engine.receiveBatch([f.message({id:'late-a',timestamp:f.now/1000-480}),f.message({id:'late-b',timestamp:f.now/1000-481})]);
  assert.equal(f.asks.length,1);assert.equal((f.asks[0].match(/^\[WhatsApp[^\n]+\]\n\[sent /gm)||[]).length,2);
  const d=Object.values(f.engine.state.deliveries)[0];await f.engine.dispatch(d);
  assert.match(f.asks.at(-1),/^\[WhatsApp[^\n]+\]\n\[sent /);assert.equal((f.asks.at(-1).match(/\[sent /g)||[]).length,1);
});
