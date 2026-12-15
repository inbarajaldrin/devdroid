require('../../../test-support/home.cjs');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const { Readable } = require('node:stream');
const {EventEmitter}=require('node:events');
const { normalize } = require('../engine/lib/normalize.cjs');
async function fixture(t, extra = {}) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'text-baileys-')); t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const handlers = {}, sends = [], delivered = [], timers = [], exits = [], errors = [];
  const sock = { ws:new EventEmitter(), user: { id: '100:2@s.whatsapp.net', lid: '200@lid' }, ev: { on: (name, callback) => handlers[name] = callback },
    sendMessage: async (chat, content, options) => { sends.push({ chat, content, options }); if(!deps.manualAck)queueMicrotask(()=>sock.ws.emit('CB:ack,class:message',{tag:'ack',attrs:{class:'message',id:options.messageId}}));return { key: { remoteJid: chat, id: options.messageId, fromMe: true } }; },
    groupFetchAllParticipating: async () => ({ 'project@g.us': { subject: 'Project' } }),
    groupMetadata: async () => ({ subject: 'Project', participants: [{ id: 'friend@lid', phoneNumber: '123@s.whatsapp.net', lid: 'friend@lid' }] }), end() {} };
  const deps = { default: opts => { deps.socketOptions = opts; return sock; }, useMultiFileAuthState: async () => { if (deps.failAuth) throw new Error('reconnect failed'); return { state: { creds: deps.unlinked ? {} : { me: { id: '100@s.whatsapp.net' } } }, saveCreds: async () => {} }; },
    DisconnectReason: { loggedOut: 401, restartRequired: 515 }, Browsers: { macOS: name => name }, fetchLatestBaileysVersion: async () => ({ version: [1,2,3] }),
    downloadMediaMessage: async (...args) => deps.download ? deps.download(...args) : Readable.from([Buffer.from('media bytes')]), pino: () => ({}), qrcode: {}, setTimeout: fn => { timers.push(fn); },
    toWebpSticker: async file => ({ out: file, animated: true }), gifToMp4: file => file, generateMessageIDV2: require('./native-id.cjs').nativeId };
  Object.assign(deps, extra);
  const { transport } = await import('../engine/baileys/transport.mjs');
  const options = { directory, config: { ownerChat: 'owner@lid', ownerNumbers: ['123'] }, dependencies: deps,
    onMessage: async (raw, linked) => delivered.push(normalize(raw, linked)), onError: e => errors.push(e), onExit: c => exits.push(c) };
  const wa = await transport(options); t.after(() => wa.close());
  await handlers['connection.update']({ connection: 'open' });
  return { wa, transport, options, directory, handlers, sock, sends, delivered, timers, exits, errors, deps };
}
test('the WhatsApp Web version comes from WhatsApp Web first, then Baileys\' list', async t => {
  const web = await fixture(t, { fetchLatestWaWebVersion: async () => ({ version: [2, 3000, 9] }) });
  assert.deepEqual(web.deps.socketOptions.version, [2, 3000, 9]);
  const fallback = await fixture(t, { fetchLatestWaWebVersion: async () => ({ version: [2, 3000, 1], error: new Error('offline') }) });
  assert.deepEqual(fallback.deps.socketOptions.version, [1, 2, 3]);
  const thrown = await fixture(t, { fetchLatestWaWebVersion: async () => { throw new Error('offline'); } });
  assert.deepEqual(thrown.deps.socketOptions.version, [1, 2, 3]);
});

test('fake Baileys preserves animated WebP, video detection, case-insensitive MIME and ptt', async t => {
  const f = await fixture(t), data = Buffer.from('bytes').toString('base64');
  assert.match(f.wa.messageId(),/^3EB0[A-F0-9]{18}$/);
  for (const media of [{ kind:'sticker',name:'anim.WEBP',data },{ kind:'image',name:'clip.MP4',data },{ kind:'file',name:'REPORT.PDF',data },{ kind:'audio',name:'voice.ogg',data,ptt:true }]) {
    await f.wa.send('project@g.us','AI: caption',{ id:'D3D0'+String(f.sends.length).padStart(28,'0'),media });
  }
  assert.equal(f.sends[0].content.isAnimated,true); assert.ok(f.sends[2].content.video);
  assert.equal(f.sends[3].content.mimetype,'application/pdf'); assert.equal(f.sends[4].content.ptt,true);
  assert.ok(f.sends[1].options.quoted); assert.ok(f.sends[5].options.quoted);
  const { toWebpSticker } = await import('../engine/baileys/media.mjs');
  const passthrough = await toWebpSticker('/fake/animation.webp',{ sharp: () => ({ metadata: async () => ({ pages: 4 }) }) });
  assert.deepEqual(passthrough,{ out:'/fake/animation.webp',animated:true });
});
test('typed inbound voice/images/video/documents retain extensions and own-send echoes are suppressed', async t => {
  const f=await fixture(t);
  const raw={key:{id:'voice',remoteJid:'project@g.us',participant:'friend@lid'},message:{audioMessage:{ptt:true,mimetype:'audio/ogg'}}};
  f.handlers['messages.upsert']({messages:[raw]});
  await new Promise(r=>setImmediate(r));
  const m=f.delivered[0];assert.deepEqual(m.media,{type:'audioMessage',kind:'voice note',extension:'ogg'});
  const file=await f.wa.download(m);assert.equal(path.extname(file),'.ogg');assert.equal(fs.readFileSync(file,'utf8'),'media bytes');
  assert.equal(await f.wa.download(m),file);
  for (const [content,extension] of [[{imageMessage:{mimetype:'image/png'}},'png'],[{videoMessage:{}},'mp4'],[{documentMessage:{fileName:'Report.PDF'}},'PDF']]) assert.equal(normalize({key:{},message:content},[]).media.extension,extension);
  await f.wa.send('owner@lid','done',{id:'own-send'});
  f.handlers['messages.upsert']({messages:[{key:{id:'own-send',remoteJid:'owner@lid',fromMe:true},message:{conversation:'done'}}]});
  assert.equal(f.delivered.length,1);
});
test('Baileys backlog bursts have at most four active deliveries across event batches',async t=>{
  const f=await fixture(t);let active=0,maximum=0,completed=0;
  const wa=await f.transport({...f.options,onMessage:async()=>{active++;maximum=Math.max(active,maximum);await new Promise(r=>setImmediate(r));active--;completed++;}});t.after(()=>wa.close());
  const messages=Array.from({length:260},(_,i)=>({key:{id:'backlog-'+i},message:{conversation:'fixture'}}));
  f.handlers['messages.upsert']({messages});f.handlers['messages.upsert']({messages:messages.slice(0,4)});
  while(completed<264)await new Promise(r=>setImmediate(r));assert.ok(maximum<=4);assert.equal(completed,264);
});
test('every item in a received backlog is durable before waiting behind active work',async t=>{
 const f=await fixture(t);let finish,started=0;const gate=new Promise(r=>finish=r);
 const wa=await f.transport({...f.options,onMessage:async()=>{started++;await gate;}});t.after(()=>wa.close());
 const messages=Array.from({length:40},(_,i)=>({key:{id:'durable-'+i,remoteJid:'project@g.us',participant:'friend@lid'},message:{conversation:'fixture '+i}}));
 f.handlers['messages.upsert']({messages});
 try{const dir=path.join(f.directory,'intake');assert.equal(fs.existsSync(dir)?fs.readdirSync(dir).length:0,40);await new Promise(r=>setImmediate(r));assert.equal(started,4);wa.close();assert.ok(fs.readdirSync(dir).length>=36);}finally{finish();}
});
test('the pinned receiver persists decrypted content before its delivery receipt, even with buffered upserts',async t=>{
  const f=await fixture(t),{receiver}=require('./receiver-fixture.cjs');
  let receipted=false;
  const r=receiver(f.directory,f.deps.socketOptions.retainInbound,{sendReceipt:async()=>{
    const files=fs.readdirSync(path.join(f.directory,'intake')).map(n=>JSON.parse(fs.readFileSync(path.join(f.directory,'intake',n))));
    assert.equal(files.length,1);assert.equal(files[0].message.text,'original text');assert.equal(files[0].message.unreadable,false);receipted=true;
  }});
  await r.handler({attrs:{id:'received',from:'project@g.us',participant:'person@lid',t:String(r.msg.messageTimestamp)}});
  assert.equal(receipted,true);assert.deepEqual(r.calls,['upsert']);await f.wa.drain();
});
test('the pinned receiver refuses acknowledgements on durable-write failure and journals no-upsert stubs',async t=>{
  const f=await fixture(t),{receiver}=require('./receiver-fixture.cjs');
  const r=receiver(f.directory,raw=>{if(raw.message)throw Object.assign(new Error('disk full'),{code:'INBOUND_DURABILITY'});});
  await assert.rejects(r.handler({attrs:{id:'received',from:'project@g.us'}}),{code:'INBOUND_DURABILITY'});assert.deepEqual(r.calls,[]);
  let durableStub=false;
  const stub=receiver(f.directory,f.deps.socketOptions.retainInbound,{getBinaryNodeChild:()=>({attrs:{type:'msmsg'}}),sendMessageAck:async()=>{
    const saved=fs.readdirSync(path.join(f.directory,'intake')).map(n=>JSON.parse(fs.readFileSync(path.join(f.directory,'intake',n))));durableStub=saved.some(v=>v.message.unreadable);
  }});
  await stub.handler({attrs:{id:'unreadable',from:'project@g.us',participant:'person@lid',t:'1796059800'}});
  assert.equal(durableStub,true);
  await f.wa.drain();
});
test('catching-up status covers offline handover and outstanding local intake',async t=>{
  const f=await fixture(t);assert.equal((await f.wa.status()).catchingUp,true);
  await f.handlers['connection.update']({receivedPendingNotifications:true});assert.equal((await f.wa.status()).catchingUp,false);
  f.handlers['messages.upsert']({messages:[{key:{id:'late',remoteJid:'owner@lid'},message:{conversation:'hello'}}]});
  assert.equal((await f.wa.status()).catchingUp,true);await f.wa.drain();assert.equal((await f.wa.status()).catchingUp,false);
});
test('catching-up includes offline nodes waiting inside Baileys after server handover',async t=>{
  const f=await fixture(t),{receiver}=require('./receiver-fixture.cjs'),offline=[];
  const r=receiver(f.directory,f.deps.socketOptions.retainInbound,{offlineNodeProcessor:{enqueue:(_type,node)=>offline.push(node)}});
  r.scope.config.finishInbound=f.deps.socketOptions.finishInbound;
  await r.handler({attrs:{id:'received',from:'project@g.us',participant:'person@lid',offline:'1'}});
  await f.handlers['connection.update']({receivedPendingNotifications:true});await f.wa.drain();
  assert.equal((await f.wa.status()).catchingUp,true);assert.equal((await f.wa.status()).decodingPending,1);
  // The SDK now starts the queued node's decryption.
  delete offline[0].attrs.offline;await r.handler(offline[0]);await f.wa.drain();assert.equal((await f.wa.status()).catchingUp,false);
});
test('a duplicate dispatching result cannot erase the active intake journal',async t=>{
  const f=await fixture(t);const wa=await f.transport({...f.options,onMessage:async()=>({ok:true,duplicate:true,status:'dispatching'})});t.after(()=>wa.close());
  f.handlers['messages.upsert']({messages:[{key:{id:'active',remoteJid:'owner@lid'},message:{conversation:'keep'}}]});
  await wa.drain();assert.equal(fs.readdirSync(path.join(f.directory,'intake')).length,1);
});
test('the dependency hook is idempotent and refuses receiver drift without changing the package',async t=>{
  const f=await fixture(t),{seedReceiver}=require('./receiver-fixture.cjs'),{patch}=require('../engine/baileys/durable.cjs'),root=path.join(f.directory,'patched');seedReceiver(root);
  const file=path.join(root,'lib/Socket/messages-recv.js'),before=fs.readFileSync(file,'utf8');patch(root);assert.equal(fs.readFileSync(file,'utf8'),before);
  const drift=require('./receiver-fixture.cjs').pristineReceiver().replace('await decrypt();','await anotherDecrypt();');fs.writeFileSync(file,drift);
  assert.throws(()=>patch(root),/pinned receiver changed/);assert.equal(fs.readFileSync(file,'utf8'),drift);
});
test('pre-receipt capture uses Baileys addressing without changing its receipt keys',async t=>{
  const cleanMessage=require(path.join(process.env.TEXT_BAILEYS_PACKAGE,'lib/Utils/process-message.js')).cleanMessage;
  const f=await fixture(t,{cleanMessage}),{receiver}=require('./receiver-fixture.cjs');
  const r=receiver(f.directory,f.deps.socketOptions.retainInbound);r.scope.config.finishInbound=f.deps.socketOptions.finishInbound;
  r.msg.key.remoteJid='123:4@s.whatsapp.net';r.msg.key.participant='456:8@s.whatsapp.net';
  await r.handler({attrs:{id:'received',from:r.msg.key.remoteJid,participant:r.msg.key.participant}});await f.wa.drain();
  assert.equal(f.delivered.length,1);assert.equal(f.delivered[0].chat,'123@s.whatsapp.net');assert.ok(f.delivered[0].senders.includes('456@s.whatsapp.net'));
  assert.equal(r.msg.key.remoteJid,'123:4@s.whatsapp.net');assert.equal((await f.wa.status()).decodingPending,0);
});
test('an own-device envelope uses its recipient chat and retains aliases without false unreadables',async t=>{
  const f=await fixture(t),{receiver}=require('./receiver-fixture.cjs');
  const r=receiver(f.directory,f.deps.socketOptions.retainInbound);r.scope.config.finishInbound=f.deps.socketOptions.finishInbound;
  r.msg.key={id:'received',remoteJid:'person@lid',remoteJidAlt:'123@s.whatsapp.net',fromMe:true};
  await r.handler({attrs:{id:'received',from:'bot@s.whatsapp.net',recipient:'person@lid',recipient_pn:'123@s.whatsapp.net',t:'1796059800'}});
  await f.wa.drain();assert.equal(f.delivered.length,1);assert.equal(f.delivered[0].text,'original text');assert.equal(f.delivered[0].chat,'person@lid');assert.equal((await f.wa.status()).decodingPending,0);
  assert.equal(fs.readdirSync(path.join(f.directory,'intake')).length,0);
});
test('a disconnect leaves unacknowledged envelopes journaled for redelivery without declaring them unreadable',async t=>{
  const f=await fixture(t),{receiver}=require('./receiver-fixture.cjs');
  const r=receiver(f.directory,f.deps.socketOptions.retainInbound,{offlineNodeProcessor:{enqueue(){}}});r.scope.config.finishInbound=f.deps.socketOptions.finishInbound;
  await r.handler({attrs:{id:'received',from:'project@g.us',participant:'person@lid',offline:'1'}});
  assert.equal((await f.wa.status()).decodingPending,1);
  await f.handlers['connection.update']({connection:'close',lastDisconnect:{error:{output:{statusCode:500}}}});await f.wa.drain();
  assert.equal(f.delivered.length,0);assert.equal(fs.readdirSync(path.join(f.directory,'intake')).length,1);
});
test('a real encoded placeholder resend is durable before its protocol wrapper is receipted',async t=>{
  const proto=require(path.join(process.env.TEXT_BAILEYS_PACKAGE,'WAProto/index.js')).proto;
  const f=await fixture(t,{proto}),{receiver}=require('./receiver-fixture.cjs');
  const original={id:'missing',chat:'project@g.us',key:{id:'missing',remoteJid:'project@g.us',participant:'person@lid'},timestamp:1796059800,receivedAt:Date.now()-60000};
  require('../engine/lib/store.cjs').write(path.join(f.directory,'state.json'),{unreadable:{'project@g.us:missing':{message:original,status:'pending'}}});
  const bytes=proto.WebMessageInfo.encode({key:{id:'missing'},message:{conversation:'the resent words'}}).finish();
  let durable=false;
  const r=receiver(f.directory,f.deps.socketOptions.retainInbound,{sendReceipt:async()=>{
    durable=fs.readdirSync(path.join(f.directory,'intake')).map(n=>JSON.parse(fs.readFileSync(path.join(f.directory,'intake',n)))).some(v=>v.message.id==='missing'&&v.message.text==='the resent words'&&v.message.timestamp===original.timestamp);
  }});
  r.msg.message={protocolMessage:{peerDataOperationRequestResponseMessage:{peerDataOperationResult:[{placeholderMessageResendResponse:{webMessageInfoBytes:bytes}}]}}};
  await r.handler({attrs:{id:'received',from:'project@g.us',participant:'person@lid'}});assert.equal(durable,true);await f.wa.drain();
  const recovered=f.delivered.find(m=>m.id==='missing');assert.ok(recovered);assert.equal(recovered.chat,original.chat);assert.equal(recovered.receivedAt,original.receivedAt);
});
test('acknowledged msmsg add-ons and hidden decryption failures stay audit-only',async t=>{
  const f=await fixture(t),{receiver}=require('./receiver-fixture.cjs');
  for(const [id,attrs] of [['addon',{type:'msmsg'}],['hidden',{type:'msg','decrypt-fail':'hide'}]]){
    const r=receiver(f.directory,f.deps.socketOptions.retainInbound,{getBinaryNodeChild:()=>({attrs}),isJidStatusBroadcast:()=>false,retryMutex:{mutex:fn=>fn()},ws:{isOpen:true},sendRetryRequest:async()=>{},retryRequestDelayMs:0,MISSING_KEYS_ERROR_TEXT:'missing',NO_MESSAGE_FOUND_ERROR_TEXT:'empty'});
    r.scope.config.beforeInboundAck=f.deps.socketOptions.beforeInboundAck;r.scope.config.finishInbound=f.deps.socketOptions.finishInbound;
    r.msg.key.id=id;r.msg.message=undefined;r.msg.messageStubType=2;r.msg.messageStubParameters=['failed'];
    await r.handler({attrs:{id,from:'project@g.us',participant:'person@lid',t:'1796059800'}});await f.wa.drain();
    assert.ok(r.calls.includes('ack'));const m=f.delivered.find(m=>m.id===id);assert.ok(m);assert.equal(m.auditOnly,true);assert.equal(m.unreadable,true);
  }
});
test('a socket write stays pending until server acknowledgement and ERROR 463 refuses it',async t=>{
  const f=await fixture(t);f.deps.manualAck=true;let done=false;const sending=f.wa.send('project@g.us','fixture',{id:'server-refusal'}).finally(()=>done=true);
  await new Promise(r=>setImmediate(r));assert.equal(done,false);assert.equal(typeof f.handlers['messages.update'],'function');
  f.handlers['messages.update']([{key:{id:'server-refusal'},update:{status:0,messageStubParameters:['463']}}]);
  await assert.rejects(sending,e=>e.code==='WA_SERVER_REJECTED' && e.serverCode==='463' && e.notDelivered===true);
  const accepted=f.wa.send('project@g.us','fixture',{id:'server-ack'});await new Promise(r=>setImmediate(r));
  f.handlers['messages.update']([{key:{id:'server-ack'},update:{status:2}}]);assert.equal((await accepted).key.id,'server-ack');
});
test('native server acks complete group sends without a messages.update receipt',async t=>{
  const f=await fixture(t);f.deps.manualAck=true;f.options.config.serverAckMs=10;
  const sending=f.wa.send('project@g.us','fixture',{id:'native-server-ack'});await new Promise(r=>setImmediate(r));f.sock.ws.emit('CB:ack,class:message',{tag:'ack',attrs:{class:'message',id:'native-server-ack'}});
  assert.equal((await sending).key.id,'native-server-ack');
});
test('linking and credential rewrites tighten an existing readable auth directory',async t=>{
  const f=await fixture(t),auth=path.join(f.directory,'auth');fs.chmodSync(auth,0o755);const creds=path.join(auth,'creds.json');fs.writeFileSync(creds,'{}',{mode:0o644});
  const wa=await f.transport({...f.options,login:true,phone:'00000000000'});t.after(()=>wa.close());await f.handlers['creds.update']({});
  assert.equal(fs.statSync(auth).mode&0o777,0o700);assert.equal(fs.statSync(creds).mode&0o777,0o600);
});
test('a QR link passes every rotated code on, while a phone link asks for one code',async t=>{
  const f=await fixture(t),seen=[];const wa=await f.transport({...f.options,login:true,onQr:async code=>{seen.push(code);}});t.after(()=>wa.close());
  await f.handlers['connection.update']({qr:'first'});await f.handlers['connection.update']({qr:'second'});
  assert.deepEqual(seen,['first','second']);
});
test('interrupted downloads leave no trusted final file and equal ids in different chats cannot share a cache',async t=>{
  const f=await fixture(t);let calls=0;
  f.deps.download=async()=>{calls++;return Readable.from(['complete']);};
  // A legacy partial must never count as a completed download.
  fs.mkdirSync(path.join(f.directory,'media'));fs.writeFileSync(path.join(f.directory,'media/fixture.ogg'),'partial');
  const message={id:'fixture',chat:'one@g.us',media:{extension:'ogg'},raw:{message:{audioMessage:{}}}};
  const a=await f.wa.download(message);assert.equal(fs.readFileSync(a,'utf8'),'complete');const b=await f.wa.download({...message,chat:'two@g.us'});assert.notEqual(a,b);assert.equal(calls,2);
});
test('expired-media replay gives the re-upload path binary media keys',async t=>{
  const f=await fixture(t);let uploaded=false;
  f.sock.updateMediaMessage=async raw=>{assert.ok(raw.message.audioMessage.mediaKey instanceof Uint8Array);uploaded=true;};
  f.deps.download=async(raw,_kind,_options,context)=>{await context.reuploadRequest(raw);return Readable.from(['reuploaded']);};
  const raw={message:{audioMessage:{mediaKey:Buffer.alloc(32,1).toString('base64')}}};await f.wa.download({id:'replay',chat:'one@g.us',media:{extension:'ogg'},raw});assert.equal(uploaded,true);
});
test('disconnect reconnect failure exits 1; logout and unlinked startup exit 0 without restart loops',async t=>{
  const f=await fixture(t);
  await f.handlers['connection.update']({connection:'close',lastDisconnect:{error:{output:{statusCode:500}}}});
  assert.equal(f.timers.length,1);
  f.deps.failAuth=true;
  await f.timers[0]();assert.deepEqual(f.exits,[1]);assert.match(f.errors[0].message,/reconnect failed/);
  const g=await fixture(t);await g.handlers['connection.update']({connection:'close',lastDisconnect:{error:{output:{statusCode:401}}}});
  assert.deepEqual(g.exits,[0]);assert.equal(g.timers.length,0);
  g.deps.unlinked=true;
  await assert.rejects(g.transport(g.options),e=>e.code==='NOT_LINKED'&&e.exitCode===0);
});
test('contact index and members expose the live phone/LID/name map to the user',async t=>{
  const f=await fixture(t);f.handlers['contacts.upsert']([{id:'123@s.whatsapp.net',name:'Friend'}]);
  const members=await f.wa.members('project@g.us');assert.equal(members.participants[0].name,'Friend');assert.equal(members.participants[0].lid,'friend@lid');
  assert.ok((await f.wa.find('Project')).some(c=>c.id==='project@g.us'));
});
test('reconnecting is proven non-delivery; expired login and socket acceptance errors never get automatic retry authority',async t=>{
  const f=await fixture(t);
  await f.handlers['connection.update']({connection:'close',lastDisconnect:{error:{output:{statusCode:500}}}});
  await assert.rejects(f.wa.send('owner@lid','held',{id:'A'}),e=>e.code==='WA_RECONNECTING'&&e.notDelivered===true);assert.equal(f.sends.length,0);
  await f.handlers['connection.update']({connection:'open'});f.sock.sendMessage=async()=>{throw new Error('socket closed after write');};
  await assert.rejects(f.wa.send('owner@lid','uncertain',{id:'B'}),e=>e.notDelivered!==true);
  await f.handlers['connection.update']({connection:'close',lastDisconnect:{error:{output:{statusCode:401}}}});
  await assert.rejects(f.wa.send('owner@lid','held',{id:'C'}),e=>e.code==='LOGIN_EXPIRED'&&e.notDelivered===true);
});
test('status posts and channels never reach an agent',async t=>{
  const f=await fixture(t);
  f.handlers['messages.upsert']({messages:[
    {key:{id:'status',remoteJid:'status@broadcast',remoteJidAlt:'friend@s.whatsapp.net',participant:'friend@lid'},message:{conversation:'my status'}},
    {key:{id:'channel',remoteJid:'news@newsletter'},message:{conversation:'channel post'}},
    {key:{id:'chat',remoteJid:'project@g.us',participant:'friend@lid'},message:{conversation:'hello'}}]});
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(f.delivered.map(m=>m.id),['chat']);
});
test('find reuses the group list for a while and survives a WhatsApp rate limit',async t=>{
  const f=await fixture(t);let fetches=0;
  f.sock.groupFetchAllParticipating=async()=>{fetches++;if(fetches>1)throw new Error('rate-overlimit');return {'project@g.us':{subject:'Project'}};};
  assert.ok((await f.wa.find('Project')).some(c=>c.id==='project@g.us'));
  assert.ok((await f.wa.find('proj')).some(c=>c.id==='project@g.us'));
  assert.equal(fetches,1);
});
test('a new group is created with only the owner and becomes findable',async t=>{
  const f=await fixture(t);const calls=[];
  f.sock.groupCreate=async(subject,participants)=>{calls.push([subject,participants]);return {id:'new@g.us',subject};};
  assert.deepEqual(await f.wa.createGroup('devdroid'),{id:'new@g.us',name:'devdroid'});
  assert.deepEqual(calls,[['devdroid',[]]]);
  assert.ok((await f.wa.find('devdroid')).some(c=>c.id==='new@g.us'));
});
test('adding a member reports WhatsApp refusals',async t=>{
  const f=await fixture(t);let status='200';
  f.sock.groupParticipantsUpdate=async(jid,people,action)=>[{jid:people[0],status,action}];
  assert.deepEqual(await f.wa.addToGroup('project@g.us','123@s.whatsapp.net'),{chat:'project@g.us',added:'123@s.whatsapp.net'});
  status='403';await assert.rejects(f.wa.addToGroup('project@g.us','123@s.whatsapp.net'),{code:'GROUP_ADD_FAILED'});
});
test('a new group holds the account the owner reads and never lists the sending account itself',async t=>{
  const f=await fixture(t);const calls=[];
  f.sock.groupCreate=async(subject,participants)=>{calls.push(participants);return {id:'g2@g.us',subject};};
  await f.wa.createGroup('paper',['reader@s.whatsapp.net','100@s.whatsapp.net','200@lid']);
  assert.deepEqual(calls,[['reader@s.whatsapp.net']]);
});
test('received files larger than 25 MB are saved, streamed to disk',async t=>{
  const f=await fixture(t);const chunk=Buffer.alloc(1024*1024,1);
  f.deps.download=async()=>Readable.from((function*(){for(let i=0;i<26;i++)yield chunk;})());
  const raw={key:{id:'big',remoteJid:'project@g.us',participant:'friend@lid'},message:{documentMessage:{fileName:'model.zip'}}};
  f.handlers['messages.upsert']({messages:[raw]});await new Promise(r=>setImmediate(r));
  const file=await f.wa.download(f.delivered.at(-1));assert.equal(fs.statSync(file).size,26*1024*1024);
});
test('an edited message is read with its new text, so an edit can add a wake word',()=>{
  const {normalize}=require('../engine/lib/normalize.cjs');
  const edit={key:{id:'edit-1',remoteJid:'project@g.us',participant:'friend@lid'},message:{protocolMessage:{type:14,key:{id:'orig'},editedMessage:{conversation:'find the link @ai'}}}};
  assert.equal(normalize(edit,[]).text,'find the link @ai');
  const wrapped={key:{id:'edit-2',remoteJid:'project@g.us'},message:{editedMessage:{message:{protocolMessage:{type:14,editedMessage:{extendedTextMessage:{text:'@ai again'}}}}}}};
  assert.equal(normalize(wrapped,[]).text,'@ai again');
});
test('a live media key arriving as a typed byte array reaches the downloader intact',async t=>{
  const f=await fixture(t);let seen;
  f.deps.download=async raw=>{seen=raw.message.imageMessage.mediaKey;return Readable.from([Buffer.from('image bytes')]);};
  const key=new Uint8Array([1,2,3,4]);
  const raw={key:{id:'live-img',remoteJid:'project@g.us',participant:'friend@lid'},message:{imageMessage:{mediaKey:key,mimetype:'image/jpeg'}}};
  f.handlers['messages.upsert']({messages:[raw]});await new Promise(r=>setImmediate(r));
  await f.wa.download(f.delivered.at(-1));
  assert.ok(ArrayBuffer.isView(seen));assert.deepEqual([...seen],[1,2,3,4]);
});
test('a large file is streamed from disk with no caption; a changed file is refused', async t => {
  const f = await fixture(t), file = path.join(f.directory, 'model.zip');
  fs.writeFileSync(file, Buffer.alloc(1024, 1)); fs.truncateSync(file, 46 * 1024 * 1024);
  await f.wa.send('project@g.us', '', { id: 'D3D0' + '1'.padStart(28, '0'), media: { kind: 'file', name: 'model.zip', source: file, size: 46 * 1024 * 1024 } });
  const sent = f.sends.at(-1).content;
  assert.deepEqual(sent.document, { url: file }); assert.equal(sent.fileName, 'model.zip'); assert.ok(!sent.caption);
  await assert.rejects(f.wa.send('project@g.us', '', { id: 'D3D0' + '2'.padStart(28, '0'), media: { kind: 'file', name: 'model.zip', source: file, size: 5 } }), { code: 'INVALID_MEDIA' });
});
test('ending a group from a number that is not its admin names the admin and changes nothing', async t => {
  const f = await fixture(t); let removed = 0, left = 0;
  f.sock.groupParticipantsUpdate = async () => { removed++; return []; }; f.sock.groupLeave = async () => { left++; };
  f.sock.groupMetadata = async () => ({ subject: 'Old', participants: [{ id: '100@s.whatsapp.net', admin: null }, { id: '300@s.whatsapp.net', phoneNumber: '300@s.whatsapp.net', admin: 'superadmin' }] });
  await assert.rejects(f.wa.leaveGroup('old@g.us', { removeEveryone: true }), e => e.code === 'NOT_GROUP_ADMIN' && /admin is 300@s\.whatsapp\.net/.test(e.message));
  assert.equal(removed, 0); assert.equal(left, 0);
});
test('several attachments go out as consecutive messages, the caption on the first, each with its own id', async t => {
  const f = await fixture(t), data = Buffer.from('bytes').toString('base64'), before = f.sends.length;
  await f.wa.send('project@g.us', 'AI: two clips', { id: 'D3D0' + '7'.padStart(28, '0'), media: [{ kind: 'video', name: 'a.mp4', data }, { kind: 'video', name: 'b.mp4', data }] });
  const sent = f.sends.slice(before);
  assert.equal(sent.length, 2); assert.equal(sent[0].content.caption, 'AI: two clips'); assert.ok(!sent[1].content.caption);
  assert.notEqual(sent[0].options.messageId, sent[1].options.messageId);
});
test('a ✅ reaction goes on the exact message, and its echo is not input', async t => {
  const f = await fixture(t), key = { remoteJid: 'project@g.us', id: 'OWNERMSG1', fromMe: true };
  await f.wa.react(key, '✅');
  assert.deepEqual(f.sends.at(-1).content, { react: { text: '✅', key } });
  assert.equal(normalize({ key: { ...key, id: 'ECHO1' }, message: { reactionMessage: { key, text: '✅' } } }, []).text, '');
});
test('WhatsApp actions pass through by name: forwarding a recent message, older history, and plain JSON answers', async t => {
  const f = await fixture(t);
  await assert.rejects(f.wa.act('noSuchMethod', []), { code: 'UNKNOWN_ACTION' });
  const newsletterArgs=['Updates','Project news'];
  f.sock.newsletterCreate=async(...args)=>({args});
  assert.equal(f.wa.classifyAction('newsletterCreate',newsletterArgs).need,'word');
  assert.deepEqual(await f.wa.act('newsletterCreate',newsletterArgs),{args:newsletterArgs});
  f.handlers['messages.upsert']({ messages: [{ key: { remoteJid: 'project@g.us', id: 'SEEN1', participant: 'friend@lid' }, message: { conversation: 'forward me' } }] });
  await f.wa.act('sendMessage', ['owner@lid', { forward: { remoteJid: 'project@g.us', id: 'SEEN1' } }, { messageId: 'D3D0' + '1'.repeat(28) }]);
  assert.equal(f.sends.at(-1).content.forward.message.conversation, 'forward me');assert.equal(f.sends.at(-1).options.messageId, 'D3D0' + '1'.repeat(28));
  await assert.rejects(f.wa.act('sendMessage', ['owner@lid', { forward: { remoteJid: 'project@g.us', id: 'NEVER' } }]), { code: 'FORWARD_UNKNOWN' });
  f.sock.groupInviteCode = async () => 'CODE123';f.sock.profilePictureUrl = async () => ({ thumb: Buffer.from('ab') });
  assert.equal(await f.wa.act('groupInviteCode', ['project@g.us']), 'CODE123');
  assert.deepEqual(await f.wa.act('profilePictureUrl', ['friend@lid']), { thumb: Buffer.from('ab').toString('base64') });
  f.deps.proto = { HistorySync: { HistorySyncType: { ON_DEMAND: 6 } } };
  f.sock.fetchMessageHistory = async (count, key) => { queueMicrotask(() => f.handlers['messaging-history.set']({ syncType: 6, messages: [{ key: { remoteJid: key.remoteJid, id: 'OLD1', participant: 'friend@lid' }, messageTimestamp: 5, message: { conversation: 'from last year' } }] })); };
  const history = await f.wa.act('fetchMessageHistory', [10, { remoteJid: 'project@g.us', id: 'SEEN1', fromMe: false }, 1000]);
  assert.deepEqual(history.messages.map(m => [m.id, m.text]), [['OLD1', 'from last year']]);
  // Asked again, what was kept answers without the phone, which sends each stretch only once.
  let asked = 0; f.sock.fetchMessageHistory = async () => { asked++; };
  const again = await f.wa.act('fetchMessageHistory', [1, { remoteJid: 'project@g.us', id: 'SEEN1', fromMe: false }, 1000]);
  assert.deepEqual(again.messages.map(m => m.id), ['OLD1']); assert.equal(asked, 0);
  // A direct chat is asked at its phone-number address, and an empty participant is dropped.
  let sentKey; f.sock.fetchMessageHistory = async (count, key) => { sentKey = key; queueMicrotask(() => f.handlers['messaging-history.set']({ syncType: 6, messages: [] })); };
  await f.wa.act('fetchMessageHistory', [5, { remoteJid: '123@lid', remoteJidAlt: '15550@s.whatsapp.net', id: 'D1', fromMe: false, participant: '' }, 1000]);
  assert.deepEqual(sentKey, { remoteJid: '15550@s.whatsapp.net', id: 'D1', fromMe: false });
});
