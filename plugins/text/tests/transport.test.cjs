require('../../../test-support/home.cjs');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');
const {execFile}=require('node:child_process');
const {promisify}=require('node:util');
const { Ask, locateAsk } = require('../engine/lib/ask.cjs');
const { request, remote } = require('../engine/lib/client.cjs');
const { parse } = require('../scripts/text.cjs');
const { Engine } = require('../engine/lib/engine.cjs');
const { proxy } = require('../engine/lib/proxy.cjs');
const { write } = require('../engine/lib/store.cjs');
const {inputCompletion}=require('./helpers/engine-fixtures.cjs');
function temp(t) { const d = fs.mkdtempSync(path.join(os.tmpdir(), 'text-io-')); t.after(() => fs.rmSync(d, { recursive: true, force: true })); return d; }
test('real Unix client entrance delivers the complete request to a fake WhatsApp socket', async t => {
  const dir = temp(t), socket = path.join(dir, 'fake.sock');
  const payload = { cmd: 'send', chat: 'owner@lid', message: '`$HOME` $(x)\nnext', replyTo: 'reply', media: { kind: 'image', data: 'YWJj' } };
  const server = net.createServer(c => { c.once('data', data => { assert.deepEqual(JSON.parse(data), payload); c.end(JSON.stringify({ ok: true, id: 'sent' }) + '\n'); }); });
  await new Promise(resolve => server.listen(require('../engine/lib/socket.cjs').address(socket), resolve)); t.after(() => server.close());
  assert.deepEqual(await request(socket, payload), { ok: true, id: 'sent' });
});
test('SSH sends identical JSON options and binary attachments without shell interpolation', async t => {
  let actual;
  const payload = { cmd: 'send', account: 'us', replyTo: 'recipient-id', message: '$(not-a-command)', media: { kind: 'file', name: 'a b.txt', data: 'YWJj' } };
  const execute = (command, argv) => {
    assert.equal(command, 'ssh'); assert.equal(argv.at(-2), 'box'); assert.match(argv.at(-1), /accounts\/us\/runtime\/bin\/text-relay/);
    const child = new EventEmitter(); child.stdout = new PassThrough(); child.stderr = new PassThrough(); child.stdin = new PassThrough();
    let buffer = ''; child.stdin.on('data', d => buffer += d); child.stdin.on('finish', () => { actual = JSON.parse(buffer); child.stdout.write('{"ok":true}'); child.emit('close', 0); }); return child;
  };
  assert.equal((await remote('box', payload, execute)).ok, true); assert.deepEqual(actual, payload);
  assert.throws(() => remote('box;bad', payload, execute), { code: 'INVALID_HOST' });
  const file = path.join(temp(t), 'a.bin'); fs.writeFileSync(file, 'abc');
  const parsed = parse(['send', 'Mom', 'hello', '--plain', '--confirmed', '--file', file, '--reply-to', 'recipient-id', '--via', 'box'], {});
  assert.equal(parsed.payload.replyTo, 'recipient-id'); assert.equal(parsed.payload.media.data, 'YWJj'); assert.equal(parsed.via, 'box');
  assert.throws(() => parse(['send', 'Mom', 'hi', '--typo'], {}), { code: 'UNKNOWN_OPTION' });
  assert.throws(() => parse(['find', 'Mom', '--reply-to', 'id'], {}), { code: 'OPTION_NOT_APPLICABLE' });
  const origin = { kind: 'home', agent: 'claude', homeKey:'fixture-choice', rolePrompt:'Instructions chosen in the fixture setup conversation.', permissions:{allowedTools:[],permissionMode:'default'}, host: 'box', cwd: '/project' };
  assert.deepEqual(parse(['send', 'me', 'done'], { TEXT_TARGET: JSON.stringify(origin), CLAUDE_CODE_SESSION_ID: 'uuid' }).payload.target, origin);
});
test('/ask adapter uses prompt files, correct flags and persistent home handles', async t => {
  const directory = temp(t), homes = {}, calls = [];
  const ask = new Ask({ directory, script: '/fake/ask.py', execute: async (bin, args) => {
    if(bin==='claude')return {stdout:JSON.stringify([{name:'example/worker',sessionId:'11111111-1111-4111-8111-111111111111',status:'idle'}])};
    if(args.includes('--list'))return {stdout:'[]'};
    assert.equal(bin, 'python3'); assert.equal(args[0], '/fake/ask.py'); assert.ok(!args.includes('--message'));
    assert.equal(fs.readFileSync(args[args.indexOf('--prompt-file') + 1], 'utf8'), '`$(no)`\ntext');
    calls.push(args); if (args.includes('--start')) fs.writeFileSync(args[args.indexOf('--metadata') + 1], '{"threadId":"thread-uuid","status":"accepted"}');
    fs.writeFileSync(args[args.indexOf('--outcome')+1],JSON.stringify({version:1,kind:'accepted',code:'ENQUEUED'}));
    return { stdout: '', stderr: '' };
  } });
  const home = { kind: 'home', agent: 'codex', homeKey:'fixture-choice', rolePrompt:'Instructions chosen in the fixture setup conversation.', permissions:{sandbox:'read-only',approvalPolicy:'on-request'}, host: 'local', cwd: '/project' };
  await ask.deliver(home, '`$(no)`\ntext', homes); await ask.deliver({ ...home }, '`$(no)`\ntext', homes);
  assert.ok(calls[0].includes('--start')); assert.ok(calls[0].includes('--mid-turn')); assert.ok(calls[0].includes('--exact'));
  assert.equal(calls[1][calls[1].indexOf('--session') + 1], 'thread-uuid');
  assert.equal(calls[1][calls[1].indexOf('--cwd') + 1], '/project');
  await ask.deliver({ kind: 'live', agent: 'claude', host: 'local', id: 'uuid' }, '`$(no)`\ntext', homes);
  assert.ok(calls[2].includes('--exact'));
  await ask.deliver({ kind: 'standing', agent: 'claude', host: 'local', id: 'example/worker' }, '`$(no)`\ntext', homes);
  assert.ok(calls[3].includes('--ensure')); assert.equal(calls[3][calls[3].indexOf('--session')+1],'11111111-1111-4111-8111-111111111111');
  assert.deepEqual(fs.readdirSync(directory), ['workers.json']);
  assert.throws(() => locateAsk({ ASK_SCRIPT: '/missing/ask.py' }), { code: 'ASK_MISSING' });
});
test('signed linked/unlinked forwarding preserves mentions, draft approval, media and reply threads', async t => {
  const dir=temp(t),target={kind:'live',agent:'codex',id:'11111111-1111-4111-8111-111111111111',host:'box'};
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[{chat:'group@g.us',label:'Project',answerMode:'draft',target,allow:['friend@lid'],triggers:{mention:true}}]});
  const common={homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: '};
  const sends=[],asks=[],wire=[];let box;
  const linked=new Engine({config:{...common,host:'local',proxyReceivers:['box']},rulesFile,stateFile:path.join(dir,'local.json'),
    wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async(chat,text,options)=>{sends.push({chat,text,options});return {key:{id:options.id}};}},
    ask:{deliver:async()=>assert.fail('foreign target')},forward:async(host,req)=>{assert.equal(host,'box');wire.push(req);return box.request(req);}});
  box=new Engine({config:{...common,host:'box',linkedVia:'local'},rulesFile,stateFile:path.join(dir,'box.json'),
    wa:proxy({host:'local',directory:dir,send:async(_host,req)=>linked.request(req)}),
    forward:async(host,req)=>{assert.equal(host,'local');wire.push(req);return linked.request(req);},
    ask:{deliver:async(...args)=>{asks.push(args);return {status:'delivered'};}}});
  const m=require('../engine/lib/normalize.cjs').normalize({key:{id:'question',remoteJid:'group@g.us',participant:'friend@lid'},message:{extendedTextMessage:{text:'hi',contextInfo:{mentionedJid:['bot@lid']}}}},['bot@lid']);
  const complete=inputCompletion(box);
  await linked.receive(m);await complete();assert.equal(asks.length,1);
  const draft=await box.request({cmd:'respond',deliveryId:Object.keys(box.state.deliveries)[0],message:'answer'});
  assert.equal(sends[0].chat,'owner@lid');
  await linked.receive({id:'approval',chat:'owner@lid',senders:['owner@lid'],text:'send '+draft.draftId});
  assert.equal(sends[1].chat,'group@g.us');assert.equal(sends[1].options.quoted.key.id,'question');
  const signed=wire.find(r=>r.cmd==='relay-event');
  const victim=signed.envelope.payload.to==='local'?linked:box;
  await assert.rejects(victim.request(signed),{code:'RELAY_REPLAY'});
  const forged=structuredClone(signed);forged.envelope.payload.id='new-id';forged.envelope.payload.data.text='forged';
  await assert.rejects(victim.request(forged),{code:'UNTRUSTED_RELAY'});
});
test('a trigger and multiple tags reach local and linked agents once each through one signed input per host',async t=>{
  const dir=temp(t),engines={},asks=[],envelopes=[];
  const targets=[
    {kind:'live',agent:'claude',host:'local',id:'11111111-1111-4111-8111-111111111111',name:'chat-agent'},
    {kind:'live',agent:'claude',host:'box',id:'22222222-2222-4222-8222-222222222222',name:'helper'},
    {kind:'live',agent:'codex',host:'box',id:'33333333-3333-4333-8333-333333333333',name:'worker'},
  ];
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[{chat:'project@g.us',private:true,target:targets[0],triggers:{ownerEvery:true}}]});
  const network=async(host,req)=>{envelopes.push(req);return engines[host].request(req);};
  const common={homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: '};
  for(const host of ['local','box'])engines[host]=new Engine({config:{...common,host,...(host==='local'?{proxyReceivers:['box']}:{linkedVia:'local'})},rulesFile,stateFile:path.join(dir,host+'.json'),forward:network,
    wa:{messageId:require('./native-id.cjs').nativeId,send:async()=>assert.fail('no posts during delivery')},ask:{deliver:async(target,prompt)=>{asks.push({target,prompt});return {status:'delivered'};}}});
  engines.local.agentList=async()=>({agents:targets.map(target=>({...target,sessionId:target.id,handle:target.name,unique:true}))});
  engines.box.agentList=async()=>assert.fail('signed input carries the resolved running names');
  const complete=inputCompletion(engines.box);
  const message={id:'calls',chat:'project@g.us',senders:['owner@lid'],text:'@helper @worker @chat-agent @helper status'};
  const result=await engines.local.receive(message);
  assert.equal(result.deliveryIds.length,3);
  await complete();
  assert.deepEqual(asks.map(a=>a.target.id).sort(),targets.map(t=>t.id).sort());
  assert.equal(envelopes.filter(r=>r.envelope?.payload.kind==='inbound').length,1);
  assert.equal(Object.keys(engines.local.state.deliveries).length,1);assert.equal(Object.keys(engines.box.state.deliveries).length,2);
  await engines.local.receive(message);assert.equal(asks.length,3);
});
test('confirmed rule changes replicate with prepare/commit and block unsafe stale routing',async t=>{
  const dir=temp(t),bundle={version:1,rules:[]},engines={},sends=[];
  const network=async(host,req)=>engines[host].request(req);
  for(const host of ['local','box']){
    const rulesFile=path.join(dir,host+'-rules.json');write(rulesFile,bundle);
    engines[host]=new Engine({config:{host,homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: '},
      rulesFile,stateFile:path.join(dir,host+'-state.json'),forward:network,ask:{},wa:{messageId:require('./native-id.cjs').nativeId,send:async(chat,text,options)=>{sends.push({host,chat,text});return {key:{id:options.id}};}}});
  }
  const next={version:1,rules:[{chat:'project@g.us',label:'Project',private:true,target:{kind:'home',agent:'claude', homeKey:'fixture-choice', rolePrompt:'Instructions chosen in the fixture setup conversation.', permissions:{allowedTools:[],permissionMode:'default'},host:'box',cwd:'/project'},triggers:{every:true}}]};
  const proposed=await engines.local.request({cmd:'rules-set',bundle:next});
  assert.deepEqual(engines.box.rules(),bundle);
  await engines.local.receive({id:'approve-rules',chat:'owner@lid',senders:['owner@lid'],text:'confirm '+proposed.proposalId});
  assert.deepEqual(engines.box.rules(),next);assert.deepEqual(engines.local.rules(),next);
  assert.ok(sends.every(s=>s.chat==='owner@lid'));
  const again=await engines.local.request({cmd:'rules-set',bundle:{version:1,rules:[]}});
  write(engines.box.rulesFile,{version:1,rules:[{...next.rules[0],label:'Concurrent edit'}]});
  await assert.rejects(engines.local.receive({id:'conflict',chat:'owner@lid',senders:['owner@lid'],text:'confirm '+again.proposalId}),{code:'RULE_CONFLICT'});
  assert.deepEqual(engines.local.rules(),next);
});
test('SSH intake failures are held until the user resends and the peer dedupes input',async t=>{
  const dir=temp(t),engines={},sent=[],asks=[];
  const target={kind:'live',agent:'codex',id:'11111111-1111-4111-8111-111111111111',host:'box'};
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[{chat:'jobs@g.us',label:'Jobs',target,answerMode:'answer',allow:['friend@lid'],triggers:{every:true}}]});
  let offline=true;
  const network=async(host,req)=>{if(host==='box'&&offline)throw Object.assign(new Error('SSH offline'),{notDelivered:true});return engines[host].request(req);};
  for(const host of ['local','box'])engines[host]=new Engine({config:{host,homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: ',...(host==='local'?{proxyReceivers:['box']}:{linkedVia:'local'})},rulesFile,stateFile:path.join(dir,host+'.json'),forward:network,
    wa:{messageId:require('./native-id.cjs').nativeId,send:async(chat,text,options)=>{sent.push({chat,text});return {key:{id:options.id}};}},ask:{deliver:async()=>{asks.push('delivered');return {status:'delivered'};}}});
  const m={id:'forward-me',chat:'jobs@g.us',senders:['friend@lid'],text:'hi'};
  const complete=inputCompletion(engines.box);
  await assert.rejects(engines.local.receive(m),/offline/);assert.equal(engines.local.retryQueue.count(),0);assert.equal(sent[0].chat,'owner@lid');
  offline=false;await engines.local.retry();assert.equal(asks.length,0);
  const held=Object.values(engines.local.state.failures)[0];await engines.local.receive({id:'resend',chat:'owner@lid',senders:['owner@lid'],text:'resend '+held.id});await complete();assert.equal(asks.length,1);
  assert.equal((await engines.local.receive(m)).duplicate,true);assert.equal(asks.length,1);
});
test('a lost rule-commit acknowledgement cannot cause rollback of an already committed peer',async t=>{
  const dir=temp(t),engines={},bundle={version:1,rules:[]};let loseAck=true;
  const network=async(host,req)=>{const result=await engines[host].request(req);if(loseAck&&req.envelope?.payload.kind==='rules-commit'){loseAck=false;throw new Error('lost commit acknowledgement');}return result;};
  for(const host of ['local','box']){
    const rulesFile=path.join(dir,host+'rules.json');write(rulesFile,bundle);
    engines[host]=new Engine({config:{host,homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: '},rulesFile,stateFile:path.join(dir,host+'.json'),forward:network,ask:{},wa:{messageId:require('./native-id.cjs').nativeId,send:async(_c,_t,o)=>({key:{id:o.id}})}});
  }
  const next={version:1,rules:[{chat:'project@g.us',private:true,target:{kind:'home',agent:'claude', homeKey:'fixture-choice', rolePrompt:'Instructions chosen in the fixture setup conversation.', permissions:{allowedTools:[],permissionMode:'default'},host:'local',cwd:'/project'},triggers:{every:true}}]};
  const proposal=await engines.local.request({cmd:'rules-set',bundle:next});
  const own=(id,text)=>engines.local.receive({id,chat:'owner@lid',senders:['owner@lid'],text});
  const approved=await own('confirm1','confirm '+proposal.proposalId);assert.deepEqual(approved.pending,['box']);
  assert.deepEqual(engines.box.rules(),next);assert.deepEqual(engines.local.rules(),next);
  await assert.rejects(own('discard','discard '+proposal.proposalId),{code:'DRAFT_REQUIRED'});
  await engines.local.retry();assert.deepEqual(engines.local.state.proposals[proposal.proposalId].pending,[]);assert.deepEqual(engines.local.rules(),next);assert.equal(engines.local.state.prepared,undefined);
});
test('configured linkedVia sends enter the local owning engine rather than bypassing it over SSH',async t=>{
  const dir=temp(t),runtime=path.join(dir,'runtime'),shim=path.join(dir,'shim');fs.cpSync(path.resolve(__dirname,'..'),runtime,{recursive:true});fs.mkdirSync(shim);
  const marker=path.join(dir,'ssh-called');fs.writeFileSync(path.join(shim,'ssh'),'#!/bin/sh\ntouch '+JSON.stringify(marker)+'\nexit 78\n',{mode:0o700});
  write(path.join(dir,'config.json'),{host:'box',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',linkedVia:'local'});
  let got;const socket=path.join(dir,'engine.sock'),server=net.createServer(c=>c.once('data',data=>{got=JSON.parse(data);c.end('{"ok":true,"id":"fake"}\n');}));await new Promise(r=>server.listen(require('../engine/lib/socket.cjs').address(socket),r));t.after(()=>server.close());
  const env={...process.env,TEXT_HOME:dir,PATH:shim+':'+process.env.PATH};delete env.TEXT_ACCOUNT;
  const result=await promisify(execFile)(process.execPath,[path.join(runtime,'scripts/text.cjs'),'send','me','local first','--plain','--as','worker','--uuid','11111111-1111-4111-8111-111111111111','--agent','claude'],{env});
  assert.equal(JSON.parse(result.stdout).ok,true);assert.equal(got.cmd,'send');assert.equal(got.message,'local first');assert.equal(fs.existsSync(marker),false);
});
test('proxy keeps the linked transport positive non-delivery signal',async()=>{
  const p=proxy({host:'local',directory:'/unused',send:async()=>({ok:false,code:'WA_RECONNECTING',notDelivered:true,error:'Not submitted'})});
  await assert.rejects(p.resolve('me'),e=>e.code==='WA_RECONNECTING'&&e.notDelivered===true&&require('../engine/lib/failure.cjs').transient(e));
});
test('the receiving engine retains agent failures and accepts the user’s resend',async t=>{
  const dir=temp(t),engines={},sends=[],rulesFile=path.join(dir,'rules.json'),target={kind:'live',agent:'codex',host:'box',id:'11111111-1111-4111-8111-111111111111'};
  write(rulesFile,{version:1,rules:[{chat:'jobs@g.us',target,answerMode:'answer',allow:['friend@lid'],triggers:{every:true}}]});
  const common={homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: ',machines:['local','box']};
  const forward=async(host,req)=>{try{return await engines[host].request(req);}catch(e){return {ok:false,code:e.code,error:e.message,held:e.held,failureId:e.failureId,notDelivered:e.notDelivered};}};
  engines.local=new Engine({config:{...common,host:'local',proxyReceivers:['box']},rulesFile,stateFile:path.join(dir,'local.json'),forward,ask:{},wa:{messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true,linked:true}),send:async(chat,text)=>sends.push({chat,text})}});
  let fail=true,calls=0;const prompts=[];engines.box=new Engine({config:{...common,host:'box',linkedVia:'local'},rulesFile,stateFile:path.join(dir,'box.json'),forward,wa:proxy({host:'local',directory:dir,send:forward}),ask:{deliver:async(_target,prompt)=>{calls++;prompts.push(prompt);if(fail)throw Object.assign(new Error('unreachable'),{notDelivered:true});return {status:'delivered'};}}});
  const complete=inputCompletion(engines.box);
  assert.equal((await engines.local.receive({id:'original',chat:'jobs@g.us',senders:['friend@lid'],text:'question'})).status,'accepted');await complete();
  assert.equal(Object.keys(engines.local.state.failures).length,0);const held=Object.values(engines.box.state.failures);assert.equal(held.length,1);assert.ok(sends.every(s=>s.chat==='owner@lid'));
  fail=false;await engines.local.receive({id:'owner-resend',chat:'owner@lid',senders:['owner@lid'],text:'resend '+held[0].id});assert.equal(calls,2);assert.equal(engines.box.state.failures[held[0].id].status,'sent');
  engines.local.wa.download=async()=>{throw new Error('fetch failed');};
  await assert.rejects(engines.local.receive({id:'voice',chat:'jobs@g.us',senders:['friend@lid'],text:'voice question',media:{kind:'voice note',extension:'ogg'}}),{code:'MEDIA_INTAKE_FAILED'});
  const mediaHold=Object.values(engines.local.state.failures)[0];assert.equal(calls,2);assert.equal(mediaHold.acceptance,'not-delivered');
  const mediaFile=path.join(dir,'source.ogg');fs.writeFileSync(mediaFile,'voice bytes');engines.local.wa.download=async()=>mediaFile;
  await engines.local.receive({id:'resend-voice',chat:'owner@lid',senders:['owner@lid'],text:'resend '+mediaHold.id});await complete();assert.equal(calls,3);assert.match(prompts.at(-1),/Transcribe locally/);assert.equal(engines.local.state.failures[mediaHold.id].status,'sent');
});
test('JSON entrance requires cmd and preserves the documented inspection receipt',async t=>{
  const dir=temp(t),socket=path.join(dir,'engine.sock');let calls=0,actual;
  const server=net.createServer(c=>c.once('data',data=>{calls++;actual=JSON.parse(data);c.end('{"ok":true}\n');}));await new Promise(r=>server.listen(require('../engine/lib/socket.cjs').address(socket),r));t.after(()=>server.close());
  const invoke=(payload,options=[])=>{const p=promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),'request',...options],{env:{...process.env,TEXT_HOME:dir,TEXT_ACCOUNT:'main'}});p.child.stdin.end(JSON.stringify(payload));return p;};
  await assert.rejects(invoke({command:'failure-resolve'}),e=>e.stderr.includes('INVALID_REQUEST'));assert.equal(calls,0);
  await assert.rejects(invoke({cmd:'   '}),e=>e.stderr.includes('INVALID_REQUEST'));
  await assert.rejects(invoke({cmd:'failure-resolve',account:123}),e=>e.stderr.includes('INVALID_ACCOUNT'));
  await assert.rejects(invoke({cmd:'failure-resolve',account:'main'},['--account','us']),e=>e.stderr.includes('ACCOUNT_CONFLICT'));assert.equal(calls,0);
  const expected={cmd:'failure-resolve',id:'held-id',outcome:'accepted',evidence:'Inspected actual transcript',receipt:{sessionId:'actual-id'}};
  assert.equal(JSON.parse((await invoke(expected)).stdout).ok,true);assert.deepEqual(actual,expected);assert.equal(calls,1);
});
test("an agent's JSON send carries its own name; a job with no agent stays plain",async t=>{
  const dir=temp(t),socket=path.join(dir,'engine.sock');let actual;
  const server=net.createServer(c=>c.once('data',data=>{actual=JSON.parse(data);c.end('{"ok":true}\n');}));await new Promise(r=>server.listen(require('../engine/lib/socket.cjs').address(socket),r));t.after(()=>server.close());
  const base={...process.env,TEXT_HOME:dir,TEXT_ACCOUNT:'main'};delete base.CLAUDE_CODE_SESSION_ID;delete base.CODEX_THREAD_ID;delete base.CODEX_SESSION_ID;delete base.TEXT_TARGET;
  const invoke=(payload,env)=>{const p=promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),'request'],{env});p.child.stdin.end(JSON.stringify(payload));return p;};
  await invoke({cmd:'send',chat:'group@g.us',message:'hi'},{...base,CLAUDE_CODE_SESSION_ID:'11111111-1111-4111-8111-111111111111'});
  assert.equal(actual.target.id,'11111111-1111-4111-8111-111111111111');assert.equal(actual.target.agent,'claude');
  // Known only by its id, the session sends no placeholder name, so the engine uses its current one (it once showed as "Claude · claude").
  assert.equal(actual.name,undefined);
  await invoke({cmd:'send',chat:'group@g.us',message:'hi'},{...base,TEXT_TARGET:JSON.stringify({kind:'live',agent:'claude',host:'box',id:'11111111-1111-4111-8111-111111111111',name:'reviewer'})});
  assert.equal(actual.name,'reviewer');
  await invoke({cmd:'send',chat:'group@g.us',message:'reminder'},base);
  assert.equal(actual.target,undefined);
});
test('the CLI leaves a file over 24 MB on disk, and only the engine on this machine may send it',async t=>{
  const dir=temp(t),socket=path.join(dir,'engine.sock'),file=path.join(dir,'big.zip');let actual;
  fs.writeFileSync(file,'x');fs.truncateSync(file,30*1024*1024);
  const server=net.createServer(c=>{let b='';c.on('data',d=>{b+=d;if(b.includes('\n')){actual=JSON.parse(b);c.end('{"ok":true}\n');}});});await new Promise(r=>server.listen(require('../engine/lib/socket.cjs').address(socket),r));t.after(()=>server.close());
  const env={...process.env,TEXT_HOME:dir,TEXT_ACCOUNT:'main'};
  await promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),'send','group@g.us','','--file',file],{env});
  assert.equal(actual.media.data,undefined);assert.equal(actual.media.source,file);assert.equal(actual.media.size,30*1024*1024);
  await assert.rejects(promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),'send','group@g.us','','--file',file,'--via','box'],{env}),e=>e.stdout.includes('MEDIA_SIZE')||e.stderr.includes('MEDIA_SIZE'));
});
test('secondary-account proxy discovery and publication use one bound SSH entrance',async()=>{
  const calls=[],bound=require('../engine/lib/client.cjs').forAccount('us',async(host,payload)=>{calls.push({host,payload});return {ok:true,chat:'owner@lid',id:'message-id',ready:true,linked:true};});
  const p=proxy({host:'local',directory:'/unused',send:bound});await p.resolve('me');await p.status();await p.messageId();await bound('local',{cmd:'relay-event',envelope:{signed:'fake'}});
  assert.equal(calls.length,4);assert.ok(calls.every(c=>c.host==='local'&&c.payload.account==='us'));assert.deepEqual(calls[3].payload.envelope,{signed:'fake'});
  assert.throws(()=>bound('local',{cmd:'ping',account:'main'}),{code:'ACCOUNT_CONFLICT'});assert.equal(calls.length,4);
});
test('SSH preserves a held JSON receipt even when the remote CLI exits 1',async()=>{
  const expected={ok:false,code:'ASK_FAILED',held:true,failureId:'peer-held',error:'unreachable'};
  const execute=()=>{const child=new EventEmitter();child.stdout=new PassThrough();child.stderr=new PassThrough();child.stdin=new PassThrough();child.stdin.on('finish',()=>{child.stdout.write(JSON.stringify(expected));child.emit('close',1);});return child;};
  assert.deepEqual(await remote('box',{cmd:'send'},execute),expected);
});
test('SSH bounds an unresponsive peer without calling an uncertain send non-delivery',async()=>{
  const children=[];const execute=()=>{const c=new EventEmitter();c.stdout=new PassThrough();c.stderr=new PassThrough();c.stdin=new PassThrough();c.kill=signal=>{c.signal=signal;};children.push(c);return c;};
  await assert.rejects(remote('box',{cmd:'send'},execute,{timeoutMs:5}),e=>e.code==='SSH_ACCEPTANCE_UNKNOWN'&&e.notDelivered===false);
  await assert.rejects(remote('box',{cmd:'resolve',chat:'me'},execute,{timeoutMs:5}),e=>e.code==='SSH_ACCEPTANCE_UNKNOWN'&&e.notDelivered===true);
  assert.ok(children.every(c=>c.signal==='SIGTERM'));
});
test('with two numbers, the CLI leaves the choice of number to the engine and resolves a name only the other number knows',async t=>{
  const dir=temp(t),usDir=path.join(dir,'accounts','us');fs.mkdirSync(usDir,{recursive:true});
  const seen={main:[],us:[]};
  const serve=async(name,where)=>{const s=net.createServer(c=>c.once('data',d=>{seen[name].push(JSON.parse(d));c.end('{"ok":true,"id":"X"}\n');}));await new Promise(r=>s.listen(require('../engine/lib/socket.cjs').address(path.join(where,'engine.sock')),r));t.after(()=>s.close());};
  await serve('main',dir);await serve('us',usDir);
  fs.writeFileSync(path.join(dir,'config.json'),JSON.stringify({account:'main',ownerChat:'owner@s.whatsapp.net',othersAccount:'us'}));
  fs.writeFileSync(path.join(dir,'contacts.json'),JSON.stringify({'project@g.us':'Project'}));
  fs.writeFileSync(path.join(usDir,'contacts.json'),JSON.stringify({'friend@s.whatsapp.net':'Friend','project@g.us':'Project'}));
  const env={...process.env,TEXT_HOME:dir};delete env.TEXT_ACCOUNT;
  const send=async(...args)=>JSON.parse((await promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/text.cjs'),'send',...args,'--plain'],{env})).stdout);
  await send('friend@s.whatsapp.net','hi');await send('Friend','hi by name');await send('Project','update by name');
  await send('friend@s.whatsapp.net','chosen number','--account','us');await send('friend@s.whatsapp.net','agent number','--account','main');
  assert.equal(seen.us.length,1);assert.equal(seen.us[0].account,'us');assert.equal(seen.us[0].chooseNumber,undefined);
  assert.equal(seen.main.length,4);assert.deepEqual(seen.main.slice(0,3).map(p=>[p.chat,p.chooseNumber]),[['friend@s.whatsapp.net',true],['friend@s.whatsapp.net',true],['Project',true]]);
  assert.equal(seen.main[3].chooseNumber,undefined);
});
test('SSH that never reached the other machine counts as not delivered and is retried by itself',async()=>{
  const {transient}=require('../engine/lib/failure.cjs');
  const execute=()=>{const c=new EventEmitter();c.stdout=new PassThrough();c.stderr=new PassThrough();c.stdin=new PassThrough();c.stdin.on('finish',()=>{c.stderr.write('ssh: connect to host local port 22: Connection timed out\r\n');c.emit('close',255);});return c;};
  await assert.rejects(remote('box',{cmd:'send'},execute),e=>e.code==='SSH_UNREACHABLE'&&e.notDelivered===true&&transient(e));
  const refused=()=>{const c=new EventEmitter();c.stdout=new PassThrough();c.stderr=new PassThrough();c.stdin=new PassThrough();c.stdin.on('finish',()=>{c.stderr.write('remote engine crashed');c.emit('close',1);});return c;};
  await assert.rejects(remote('box',{cmd:'send'},refused),e=>e.code==='SSH_FAILED'&&!transient(e));
});
test('a linked machine retries a relayed message whose receipt was lost, and the far engine never sends it twice',async t=>{
  const dir=temp(t),engines={},sent=[];
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[]});
  let mode='lost-receipt';
  const network=async(host,req)=>{
    if(mode==='lost-receipt'){mode='ok';await engines[host].request(req);throw Object.assign(new Error('SSH returned no acceptance receipt'),{code:'SSH_ACCEPTANCE_UNKNOWN'});}
    if(mode==='never-arrived'){mode='ok';throw Object.assign(new Error('SSH returned no acceptance receipt'),{code:'SSH_ACCEPTANCE_UNKNOWN'});}
    return engines[host].request(req);
  };
  for(const host of ['local','box'])engines[host]=new Engine({config:{host,homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: ',...(host==='local'?{proxyReceivers:['box']}:{linkedVia:'local'})},rulesFile,stateFile:path.join(dir,host+'.json'),forward:network,
    wa:{messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true}),resolve:async c=>c,send:async(chat,text,options)=>{sent.push(options.id);return {key:{id:options.id}};}},ask:{deliver:async()=>({status:'delivered'})}});
  const target={kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111',host:'box'};
  await engines.box.request({cmd:'send',chat:'owner@lid',message:'one',target}).catch(()=>{});
  let f=Object.values(engines.box.state.failures).at(-1);assert.equal(f.status,'retrying');assert.equal(sent.length,1);
  await engines.box.retry();assert.equal(engines.box.state.failures[f.id].status,'sent');assert.equal(sent.length,1,'the far engine did not send it again');
  mode='never-arrived';await engines.box.request({cmd:'send',chat:'owner@lid',message:'two',target}).catch(()=>{});
  f=Object.values(engines.box.state.failures).at(-1);assert.equal(f.status,'retrying');assert.equal(sent.length,1);
  await engines.box.retry();assert.equal(engines.box.state.failures[f.id].status,'sent');assert.equal(sent.length,2,'sent once, on the retry');
});
test('a linked engine forwards respond for a delivery it does not hold to the machine it is linked through', async t => {
  const dir=temp(t),rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[]});
  const common={homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: '};
  const wire=[];
  const box=new Engine({config:{...common,host:'box',linkedVia:'local'},rulesFile,stateFile:path.join(dir,'box.json'),
    wa:proxy({host:'local',directory:dir,send:async()=>({ok:true})}),
    forward:async(host,req)=>{wire.push({host,req});return {ok:true,id:'answered-on-local'};},
    ask:{deliver:async()=>({status:'delivered'})}});
  // A delivery the Mac engine made for a session that now runs on box: box never saw it.
  const writtenAt=Date.now()-480000;
  assert.deepEqual(await box.request({cmd:'respond',deliveryId:'made-on-local',message:'answer',writtenAt}),{ok:true,id:'answered-on-local'});
  assert.equal(wire[0].host,'local');assert.equal(wire[0].req.cmd,'relay-event');assert.equal(wire[0].req.envelope.payload.kind,'reply');
  assert.deepEqual(wire[0].req.envelope.payload.data,{cmd:'respond',deliveryId:'made-on-local',message:'answer',writtenAt});
  const file=path.join(dir,'shot.png');fs.writeFileSync(file,'png-bytes');
  await box.request({cmd:'respond',deliveryId:'made-on-local',message:'with file',media:{kind:'image',source:file}});
  assert.equal(wire[1].req.envelope.payload.data.media.data,Buffer.from('png-bytes').toString('base64'));
  assert.deepEqual(await box.request({cmd:'respond-none',deliveryId:'made-on-local',reason:'nothing to answer here'}),{ok:true,id:'answered-on-local'});
  assert.equal(wire[2].req.envelope.payload.data.cmd,'respond-none');
  // Its own deliveries are still answered here, and an unknown one stays unknown on an unlinked engine.
  const alone=new Engine({config:{...common,host:'local'},rulesFile,stateFile:path.join(dir,'local.json'),wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,send:async()=>({key:{id:'x'}})},forward:async()=>assert.fail('home has no link'),ask:{deliver:async()=>({status:'delivered'})}});
  await assert.rejects(alone.request({cmd:'respond',deliveryId:'nobody',message:'x'}),{code:'UNKNOWN_DELIVERY'});
});
test('a message nothing should wake is passed on quietly: the peer\'s "no match" is not a failure',async t=>{
  const dir=temp(t),engines={},sent=[];
  const target={kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111',host:'box'};
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[{chat:'group@g.us',label:'Group',target,answerMode:'answer',allow:['friend@lid'],triggers:{keywords:['@ai']}}]});
  const network=async(host,req)=>engines[host].request(req);
  for(const host of ['local','box'])engines[host]=new Engine({config:{host,homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],machines:['local','box'],aiPrefix:'AI: ',...(host==='local'?{proxyReceivers:['box']}:{linkedVia:'local'})},rulesFile,stateFile:path.join(dir,host+'.json'),forward:network,
    wa:{messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true}),resolve:async c=>c,send:async(chat,text,options)=>{sent.push({chat,text});return {key:{id:options.id}};}},ask:{deliver:async()=>({status:'delivered'})}});
  await engines.local.receive({id:'plain-1',chat:'group@g.us',senders:['owner@lid'],text:'just a link, no wake word'});
  assert.equal(Object.values(engines.local.state.failures).length,0,'nothing held');
  assert.equal(sent.length,0,'no error posted');
});
test('a held-message report reaches the fixing agent on a machine linked to the home',async t=>{
  const dir=temp(t),engines={},asked=[];
  const target={kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111',host:'box'};
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[{chat:'notice@g.us',label:'Notices',private:true,target,triggers:{ownerEvery:true}}]});
  const network=async(host,req)=>engines[host].request(req);
  for(const host of ['local','box'])engines[host]=new Engine({config:{host,homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],noticeChat:'notice@g.us',machines:['local','box'],aiPrefix:'AI: ',...(host==='local'?{proxyReceivers:['box']}:{linkedVia:'local'})},rulesFile,stateFile:path.join(dir,host+'.json'),forward:network,
    wa:{messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true}),resolve:async c=>c,send:async(chat,text,options)=>({key:{id:options.id}})},ask:{deliver:async(t2,prompt)=>{asked.push(prompt);return {status:'delivered'};}}});
  await engines.local.reportFailure({host:'local',code:'SSH_UNREACHABLE',id:'f-1',reason:'link down'});
  assert.equal(asked.length,1);assert.match(asked[0],/Failure id: f-1/);
});

test('persistent home permissions survive adapter restart and changed choices refuse before delivery for either harness',async t=>{
  for(const agent of ['claude','codex']){
    const directory=temp(t),homes={},calls=[];
    const target={kind:'home',agent,host:'local',cwd:'/project',homeKey:'helper',permissions:agent==='claude'?{permissionMode:'plan',allowedTools:['Read']}:{sandbox:'read-only',approvalPolicy:'never'}};
    const options={directory,script:'/fixture/ask.py',execute:async(_bin,args)=>{
      calls.push(args);
      fs.writeFileSync(args[args.indexOf('--metadata')+1],JSON.stringify({sessionId:'11111111-1111-4111-8111-111111111111',status:'accepted'}));
      fs.writeFileSync(args[args.indexOf('--outcome')+1],JSON.stringify({version:1,kind:'accepted'}));
      return {stderr:''};
    }};
    await new Ask(options).deliver(target,'one',homes);
    await new Ask(options).deliver(target,'two',homes);
    assert.equal(calls.length,2);
    const permissions=agent==='claude'?{permissionMode:'bypassPermissions',allowedTools:[]}:{sandbox:'danger-full-access',approvalPolicy:'never'};
    await assert.rejects(new Ask(options).deliver({...target,permissions},'three',homes),{code:'ASK_WORKER_PERMISSIONS_CHANGED'});
    assert.equal(calls.length,2);
  }
});

test('native standing names resolve uniquely before exact delivery for either harness',async t=>{
  for(const agent of ['claude','codex'])for(const count of [0,1,2]){
    const directory=temp(t),ids=['11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222'],calls=[];
    const rows=ids.slice(0,count).map(id=>({id,sessionId:id,name:'Review Helper',status:'idle'}));
    const ask=new Ask({directory,script:'/fixture/ask.py',execute:async(bin,args)=>{
      if(args.includes('--json'))return {stdout:JSON.stringify(rows)};
      calls.push(args);assert.equal(args[args.indexOf('--session')+1],ids[0]);
      fs.writeFileSync(args[args.indexOf('--outcome')+1],JSON.stringify({version:1,kind:'accepted'}));return {stderr:''};
    }});
    const target={kind:'standing',agent,host:'local',id:'Review Helper'};
    if(count===1){await ask.deliver(target,'input',{});assert.ok(calls[0].includes('--exact'));}
    else {await assert.rejects(ask.deliver(target,'input',{}),{code:'AGENT_UNRESOLVED'});assert.equal(calls.length,0);}
  }
});
