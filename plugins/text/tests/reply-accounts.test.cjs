const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net');
const {promisify}=require('node:util'),{execFile}=require('node:child_process');
const {Engine}=require('../engine/lib/engine.cjs'),{write}=require('../engine/lib/store.cjs');
async function fixture(t){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'reply-accounts-')),engines={},prompts=[],sends=[],servers=[];
  t.after(async()=>{await Promise.all(servers.map(s=>new Promise(r=>s.close(r))));fs.rmSync(root,{recursive:true,force:true});});
  const target={kind:'live',agent:'claude',host:'box',id:'11111111-1111-4111-8111-111111111111'},chat='room@g.us';
  for(const account of ['main','second']){
    const dir=account==='main'?root:path.join(root,'accounts',account);
    const config={host:'box',homeHost:'box',account,ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',...(account==='main'?{othersAccount:'second'}:{})};
    write(path.join(dir,'config.json'),config);
    write(path.join(dir,'rules.json'),{version:1,rules:[{chat,label:'Workshop',target,answerMode:'answer',triggers:{every:true}}]});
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
  const invoke=async(payload,{account,request=false}={})=>{
    const env={...process.env,TEXT_HOME:root};delete env.TEXT_ACCOUNT;
    const child=promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),...(request?['request']:['respond','--stdin']),...(account?['--account',account]:[])],{env});
    child.child.stdin.end(JSON.stringify(payload));return JSON.parse((await child).stdout);
  };
  return {root,engines,prompts,sends,receive,invoke};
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
