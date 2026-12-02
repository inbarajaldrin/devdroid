const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {Engine}=require('../engine/lib/engine.cjs'),{Relay}=require('../engine/lib/relay.cjs'),{write}=require('../engine/lib/store.cjs');

for(const agent of ['claude','codex'])for(const linked of [false,true])test(`${agent}: releasing a retained ${linked?'linked-host':'local'} delivery installs essential instructions once`,async t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'retained-guidance-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const target={kind:'live',agent,host:'box',id:'11111111-1111-4111-8111-111111111111'},rulesFile=path.join(dir,'rules.json'),stateFile=path.join(dir,'state.json');
  const rule={chat:'room@g.us',target,allow:['friend@lid'],triggers:{every:true},answerMode:'answer'};write(rulesFile,{version:1,rules:[rule]});
  const config={host:'box',homeHost:'box',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',...(linked?{linkedVia:'link',machines:['box','link']}:{})};
  const sender=new Relay({host:'link',peers:['box'],keyFor:async()=>null}),calls=[];
  const ask={inspect:async()=>({compactedAt:0}),deliver:async()=>{throw Object.assign(new Error('fixture offline'),{notDelivered:true});}};
  const wa={messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true}),resolve:async x=>x,send:async(_c,_t,o)=>({key:{id:o.id}})};
  const forward=async(_host,req)=>req.cmd==='ingress-key'?{ok:true,publicKey:sender.publicKey}:{ok:true};
  const options={config,rulesFile,stateFile,ask,wa,forward};let engine=new Engine(options);
  await assert.rejects(engine.receive({id:'input',chat:rule.chat,senders:['friend@lid'],text:'fixture question'}),/fixture offline/);
  const failure=Object.values(engine.state.failures)[0],d=Object.values(engine.state.deliveries)[0];
  d.prompt='Retained fixture question\n[delivery '+d.id+', mode answer, respond --stdin as before]';engine.save();
  engine=new Engine(options);ask.deliver=async(_target,prompt)=>{calls.push(prompt);return {status:'delivered'};};
  const owner={id:'owner-release',chat:config.ownerChat,senders:['owner@lid'],text:'resend '+failure.id};
  if(linked)await engine.request({cmd:'relay-event',envelope:sender.seal('box','inbound',owner)});else await engine.receive(owner);
  const script=path.resolve(__dirname,'../scripts/text.cjs');
  assert.ok(calls[0].includes(script));assert.match(calls[0],/Feed JSON.*"deliveryId".*"message"/);assert.match(calls[0],/Mode: answer/);
  await engine.dispatch(engine.state.deliveries[d.id]);
  const updated=engine.state.deliveries[d.id];updated.prompt=updated.prompt.replace(script,'/old-host/runtime/text.cjs');
  await engine.dispatch(updated);assert.ok(calls.at(-1).includes(script));assert.ok(!calls.at(-1).includes('/old-host/runtime/text.cjs'));
  for(const prompt of calls)assert.equal((prompt.match(/Feed JSON/g)||[]).length,1);
});
