require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const net=require('node:net');
const path=require('node:path');
const {request}=require('../engine/lib/client.cjs');
const {proxy}=require('../engine/lib/proxy.cjs');
const {write}=require('../engine/lib/store.cjs');
const {deliveryFixture,inputCompletion}=require('./helpers/engine-fixtures.cjs');

async function linkedFixture(t){
  const home=deliveryFixture(t),receiver=deliveryFixture(t);
  home.config.host='home.invalid';home.config.homeHost='home.invalid';home.config.proxyReceivers=[receiver.config.host];
  receiver.config.linkedVia=home.config.host;receiver.config.homeHost=home.config.host;
  write(home.options.rulesFile,{version:1,rules:[receiver.rule]});
  const socket=path.join(receiver.directory,'engine.sock');
  home.options.forward=async(_host,req)=>request(socket,req);
  receiver.options.forward=async(_host,req)=>home.engine.request(req);
  receiver.options.wa=proxy({host:home.config.host,directory:receiver.directory,send:receiver.options.forward});
  home.restart();receiver.restart();
  const complete=inputCompletion(receiver.engine);
  const server=net.createServer(conn=>{
    let buffer='',handled=false;conn.on('error',()=>{});
    conn.on('data',async data=>{
      buffer+=data;const end=buffer.indexOf('\n');if(handled || end<0)return;handled=true;
      const req=JSON.parse(buffer.slice(0,end));if(req.cmd==='fixture-hang')return;
      let result;
      try{result=await receiver.engine.request(req);}
      catch(e){result={ok:false,code:e.code,error:e.message,notDelivered:e.notDelivered,held:e.held,failureId:e.failureId};}
      conn.end(JSON.stringify(result)+'\n');
    });
  });
  await new Promise(resolve=>server.listen(require('../engine/lib/socket.cjs').address(socket),resolve));
  t.after(()=>new Promise(resolve=>server.close(resolve)));
  return {home,receiver,socket,complete};
}

test('forwarded photo is acknowledged before inspection and hand-off outlast the real client timeout',async t=>{
  const {home,receiver,socket,complete}=await linkedFixture(t);
  const inspect=Promise.withResolvers(),deliver=Promise.withResolvers(),started=Promise.withResolvers();
  receiver.ask.inspect=()=>inspect.promise;
  receiver.ask.deliver=async(...args)=>{receiver.asks.push(args);started.resolve();return deliver.promise;};
  const download=receiver.options.wa.download;let attachment;
  receiver.options.wa.download=async message=>{attachment=await download(message);return attachment;};
  const photo=path.join(home.directory,'photo.jpg');fs.writeFileSync(photo,'fixture photo');home.wa.download=async()=>photo;
  const message=home.message({media:{kind:'image',extension:'jpg'}});
  const forwarded=home.engine.receive(message).then(result=>({result}),error=>({error}));
  try{
    const outcome=await forwarded;assert.ifError(outcome.error);assert.equal(outcome.result.status,'accepted');
    assert.equal(home.engine.state.inbound[message.chat+':'+message.id].status,'forwarded');
    assert.equal(Object.keys(home.engine.state.failures).length,0);
    assert.equal(receiver.asks.length,0,'acceptance precedes inspection completing');
    const saved=JSON.parse(fs.readFileSync(receiver.options.stateFile,'utf8'));
    const deliveries=Object.values(saved.deliveries);assert.equal(deliveries.length,1);assert.match(deliveries[0].prompt,/fixture input/);
    assert.equal(fs.readFileSync(attachment,'utf8'),'fixture photo');
    const duplicate=await home.engine.relay(receiver.config.host,'inbound',{...message,forwardedAttachment:Buffer.from('fixture photo').toString('base64'),replay:true});
    assert.equal(duplicate.duplicate,true);assert.equal(Object.keys(receiver.engine.state.deliveries).length,1);
    inspect.resolve({});await started.promise;assert.equal(receiver.asks.length,1);
    await assert.rejects(request(socket,{cmd:'fixture-hang'}),{code:'SOCKET_TIMEOUT'});
    assert.equal(Object.values(receiver.engine.state.deliveries)[0].status,'dispatching','hand-off remains pending beyond the client timeout');
    assert.equal(Object.keys(home.engine.state.failures).length,0);
  }finally{inspect.resolve({});deliver.resolve({status:'delivered'});await forwarded;await complete();}
  assert.equal(Object.values(receiver.engine.state.deliveries)[0].status,'accepted');
  assert.equal(Object.keys(receiver.engine.state.failures).length,0);
});

test('after relay acceptance an agent failure is retained and reported by the receiving engine',async t=>{
  const {home,receiver,complete}=await linkedFixture(t),handoff=Promise.withResolvers(),started=Promise.withResolvers();
  receiver.ask.deliver=()=>{started.resolve();return handoff.promise;};
  const message=home.message();
  try{
    const receipt=await home.engine.receive(message);assert.equal(receipt.status,'accepted');
  }finally{await started.promise;handoff.reject(Object.assign(new Error('fixture agent unavailable'),{code:'ASK_UNAVAILABLE',notDelivered:true}));await complete();}
  assert.equal(Object.keys(home.engine.state.failures).length,0);
  const failure=Object.values(receiver.engine.state.failures).find(f=>f.deliveryId);
  assert.equal(failure.status,'held');assert.equal(failure.error.code,'ASK_UNAVAILABLE');assert.equal(failure.notice,'sent');
  assert.ok(home.sends.some(s=>/ASK_UNAVAILABLE/.test(s.text)));
});

test('a receiving engine refuses failed attachment intake before acknowledging a forward',async t=>{
  const {home,receiver,complete}=await linkedFixture(t);
  const photo=path.join(home.directory,'photo.jpg');fs.writeFileSync(photo,'fixture photo');home.wa.download=async()=>photo;
  receiver.options.wa.download=async()=>{throw new Error('fixture attachment write failed');};
  const message=home.message({media:{kind:'image',extension:'jpg'}});
  await assert.rejects(home.engine.receive(message),{code:'MEDIA_INTAKE_FAILED'});
  await complete();
  assert.equal(receiver.asks.length,0);
  assert.equal(home.engine.state.inbound[message.chat+':'+message.id].status,'failed');
});

test('restart during a proxy forward retains uncertain input instead of finishing foreign work',async t=>{
  const f=deliveryFixture(t);write(f.options.rulesFile,{version:1,rules:[{...f.rule,target:{...f.target,host:'peer.invalid'}}]});f.config.proxyReceivers=['peer.invalid'];let finish;
  f.options.forward=async()=>new Promise(r=>finish=r);f.restart();
  const input=f.engine.receive(f.message());await new Promise(r=>setImmediate(r));f.restart();
  try{await f.engine.retry();const failures=Object.values(f.engine.state.failures);assert.equal(failures.length,1);assert.equal(failures[0].acceptance,'unknown');assert.equal(f.sends.at(-1).chat,'owner@lid');}
  finally{finish({ok:true,status:'accepted'});await input;}
});

test('forwarded resend preserves replay and refuses a peer ignored receipt',async t=>{
  const f=deliveryFixture(t);write(f.options.rulesFile,{version:1,rules:[{...f.rule,target:{...f.target,host:'peer.invalid'}}]});f.config.proxyReceivers=['peer.invalid'];let fail=true,forwarded;
  f.options.forward=async(_host,req)=>{if(fail)throw Object.assign(new Error('fixture offline'),{notDelivered:true});forwarded=req.envelope.payload.data;return {ok:true,ignored:'history-before-install'};};f.restart();
  await assert.rejects(f.engine.receive(f.message()));const held=Object.values(f.engine.state.failures)[0];fail=false;
  await assert.rejects(f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'resend '+held.id})),{code:'ROUTE_CLOSED'});
  assert.equal(forwarded.replay,true);assert.ok(Object.values(f.engine.state.failures).some(f=>f.status==='held'));
});

test('owner conversation in a person\'s chat, passed on while the peer was offline, is settled by the peer\'s no-match on resend',async t=>{
  const f=deliveryFixture(t,{chat:'friend@s.whatsapp.net',allow:['friend@s.whatsapp.net']});write(f.options.rulesFile,{version:1,rules:[{...f.rule,target:{...f.target,host:'peer.invalid'}}]});f.config.proxyReceivers=['peer.invalid'];let fail=true;
  f.options.forward=async()=>{if(fail)throw Object.assign(new Error('fixture offline'),{notDelivered:true});return {ok:true,ignored:'no-match'};};f.restart();
  await assert.rejects(f.engine.receive(f.message({chat:'friend@s.whatsapp.net',senders:['owner@lid'],fromMe:true,text:'just reached my place'})));
  const held=Object.values(f.engine.state.failures).find(x=>x.status==='held');assert.ok(held,'held while the peer was offline');
  assert.equal(JSON.parse(require('node:fs').readFileSync(held.file,'utf8')).passOn,true,'recorded as a pass-on');
  fail=false;await f.engine.receive(f.message({chat:'owner@lid',senders:['owner@lid'],text:'resend '+held.id}));
  assert.ok(!Object.values(f.engine.state.failures).some(x=>x.status==='held'),'the peer\'s no-match settles it instead of a new hold');
});
