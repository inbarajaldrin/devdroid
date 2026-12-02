require('../../../test-support/home.cjs');
const {timerNotice}=require('./helpers/notices.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), net = require('node:net');
const {Engine} = require('../engine/lib/engine.cjs');
const {write} = require('../engine/lib/store.cjs');
const {request} = require('../engine/lib/client.cjs');
const day = 86400000;
const target = {kind:'live',agent:'claude',host:'local',id:'11111111-1111-4111-8111-111111111111'};

async function fixture(t, {timer=true,two=true,privateChat=false}={}) {
  const root=fs.mkdtempSync('/tmp/text-notices-'), engines={}, options={}, servers={}, sends={main:[],us:[]}, asks={main:[],us:[]};
  let now=Date.parse('2035-01-01T00:00:00Z'), serial=0, dropReceipt=false;
  const rule={chat:'contact@lid',label:'Contact',target,allow:['contact@lid'],answerMode:'draft',triggers:{keywords:['@ai']},
    ...(privateChat?{chat:'private@g.us',private:true}:{}),...(timer?{expiresAt:new Date(now+day).toISOString(),timerDurationMs:7*day}:{})};
  for (const account of ['main','us']) {
    const dir=account==='main'?root:path.join(root,'accounts',account), config={host:'local',homeHost:'local',account,ownerChat:'owner@lid',noticeChat:'notices@g.us',owners:['owner@lid'],aiPrefix:'AI: ',...(account==='main'&&two?{othersAccount:'us'}:{})};
    write(path.join(dir,'config.json'),config);
    write(path.join(dir,'rules.json'),{version:1,rules:account==='us'?[rule,{chat:'notices@g.us',private:true,target,triggers:{every:true}}]:[],permissions:{[rule.chat]:{send:'allow'}}});
    options[account]={config,rulesFile:path.join(dir,'rules.json'),stateFile:path.join(dir,'state.json'),now:()=>now,
      wa:{messageId:require('./native-id.cjs').nativeId,status:async()=>({ready:true}),resolve:async chat=>chat,send:async(chat,text,opts)=>{sends[account].push({chat,text,opts});return {key:{id:opts.id}};}},
      ask:{deliver:async(...args)=>{asks[account].push(args);return {status:'delivered'};}}};
    engines[account]=new Engine(options[account]);
  }
  const start=async account=>{
    const server=net.createServer(conn=>{
      let buffer='',handled=false;
      conn.on('error',()=>{});
      conn.on('data',async data=>{
        buffer+=data; if(handled||!buffer.includes('\n'))return;handled=true;
        const req=JSON.parse(buffer.split('\n')[0]);let result;
        try{result=await engines[account].request(req);}catch(e){result={ok:false,code:e.code,error:e.message,notDelivered:e.notDelivered,held:e.held,failureId:e.failureId};}
        if(req.cmd==='account-event' && req.envelope.payload.kind===dropReceipt){dropReceipt=false;conn.end();return;}
        conn.end(JSON.stringify(result)+'\n');
      });
    });
    await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(path.join(path.dirname(options[account].stateFile),'engine.sock'),resolve);});
    servers[account]=server;
  };
  const stop=async account=>{if(servers[account]){await new Promise(resolve=>servers[account].close(resolve));delete servers[account];}};
  t.after(async()=>{for(const account of Object.keys(servers))await stop(account);fs.rmSync(root,{recursive:true,force:true});});
  await start('main');await start('us');
  const message=(text,quotedId,extra={})=>({id:'owner-'+(++serial),chat:'notices@g.us',senders:['owner@lid'],text,quotedId,...extra});
  return {root,engines,options,sends,asks,rule,start,stop,message,setNow:value=>{now=value;},expire:()=>{now=Date.parse(rule.expiresAt);},
    restart:account=>{engines[account]=new Engine(options[account]);},dropNextReceipt:(kind='notice-publish')=>{dropReceipt=kind;},
    reply:(text,id,extra)=>engines.main.receive(message(text,id,extra))};
}

test('the us account posts timer notices through the agent socket, preserving text and message IDs',async t=>{
  const f=await fixture(t);f.setNow(Date.parse(f.rule.expiresAt)-3600000);await f.engines.us.retry();
  f.expire();await f.engines.us.retry();
  assert.equal(f.sends.us.length,0);assert.equal(f.sends.main.length,2);
  const timer=Object.values(f.engines.us.state.timers)[0];
  assert.deepEqual(f.sends.main.map(s=>s.opts.id),[timer.warningId,timer.endedId]);
  assert.match(f.sends.main[0].text,/Agent timer for .* ends in .*, at /);assert.match(f.sends.main[1].text,/Agent timer ended for /);
  for(const s of f.sends.main){assert.equal(s.chat,'notices@g.us');assert.match(s.text,/Swipe-reply renew/);assert.equal(f.engines.main.state.sent[s.opts.id].noticeOwner,'us');}
  f.restart('main');f.restart('us');await f.engines.us.retry();assert.equal(f.sends.main.length,2);
});

for(const command of ['renew','renew 30d']) test(command+' is routed to the timer owner once, with confirmation from the agent',async t=>{
  const f=await fixture(t);f.expire();await f.engines.us.retry();const id=f.sends.main[0].opts.id;
  const m=f.message(command,id);
  assert.equal((await f.engines.us.receive({...m,fromMe:true})).ignored,'notice-reply-on-agent');
  await Promise.all([f.engines.main.receive({...m}),f.engines.main.receive({...m})]);
  const duration=(command==='renew'?7:30)*day;
  assert.equal(f.engines.us.rules().rules[0].expiresAt,new Date(Date.parse(f.rule.expiresAt)+duration).toISOString());
  assert.equal(f.engines.main.rules().rules.length,0);assert.equal(f.sends.us.length,0);
  assert.equal(f.sends.main.filter(s=>timerNotice(s.text,'renewed','Contact')).length,1);
  await f.engines.us.receive({...m,fromMe:true});await f.engines.main.receive({...m});
  assert.equal(f.sends.main.filter(s=>timerNotice(s.text,'renewed','Contact')).length,1);
});

test('a stranger or a quote in another chat cannot route an owner decision',async t=>{
  const f=await fixture(t);f.expire();await f.engines.us.retry();const id=f.sends.main[0].opts.id;
  await f.reply('renew 30d',id,{senders:['contact@lid']});
  await f.reply('renew 30d',id,{chat:'owner@lid'});
  assert.equal(f.engines.us.rules().rules[0].expiresAt,f.rule.expiresAt);
});

for(const verb of ['send','discard']) test('a quoted draft '+verb+' is routed to its owning account',async t=>{
  const f=await fixture(t,{timer:false});
  const draft=await f.engines.us.request({cmd:'send',chat:f.rule.chat,message:'Draft body',target,confirmed:true});
  assert.equal(f.sends.us.length,0);const id=f.sends.main.at(-1).opts.id;
  const m=f.message(verb,id);await f.engines.us.receive({...m,fromMe:true});await f.engines.main.receive(m);await f.engines.main.receive(m);
  assert.equal(f.engines.us.state.drafts[draft.draftId].status,verb==='send'?'sent':'discarded');
  assert.equal(f.sends.us.length,verb==='send'?1:0);
  if(verb==='send'){assert.equal(f.sends.us[0].chat,f.rule.chat);assert.match(f.sends.us[0].text,/Draft body/);}
});

test('a revision swipe-reply reaches the original draft and its agent',async t=>{
  const f=await fixture(t,{timer:false});const draft=await f.engines.us.request({cmd:'send',chat:f.rule.chat,message:'Draft body',target,confirmed:true});
  const result=await f.reply('Please make it shorter',f.sends.main.at(-1).opts.id);
  assert.equal(f.asks.main.length,0);assert.equal(f.asks.us.length,1);
  assert.equal(f.engines.us.state.deliveries[result.deliveryId].revisingDraftId,draft.draftId);
  await f.engines.us.request({cmd:'respond',deliveryId:result.deliveryId,message:'Shorter body'});
  assert.match(f.sends.main.at(-1).text,/Shorter body/);assert.equal(f.sends.us.length,0);
});

test('a quoted proposal confirmation applies only the owning account rules',async t=>{
  const f=await fixture(t,{timer:false}), bundle=f.engines.us.rules();bundle.rules[0].label='Updated';
  const p=await f.engines.us.request({cmd:'rules-set',bundle});assert.ok(p.held);
  await f.reply('confirm',f.sends.main.at(-1).opts.id);
  assert.equal(f.engines.us.rules().rules[0].label,'Updated');assert.equal(f.engines.main.rules().rules.length,0);
  assert.match(f.sends.main.at(-1).text,/Rules saved/);assert.equal(f.sends.us.length,0);
});

for(const verb of ['resend','discard']) test('failure notices and quoted '+verb+' keep the failure on its owning account',async t=>{
  const f=await fixture(t,{timer:false});f.options.us.ask.deliver=async()=>{throw Object.assign(new Error('fixture unavailable'),{notDelivered:true});};
  await assert.rejects(f.engines.us.receive({id:'contact-input',chat:f.rule.chat,senders:['contact@lid'],text:'@ai help'}),/fixture unavailable/);
  const failure=Object.values(f.engines.us.state.failures)[0];assert.match(f.sends.main.at(-1).text,/Delivery failed/);
  f.options.us.ask.deliver=async()=>({status:'delivered'});
  await f.reply(verb,f.sends.main.at(-1).opts.id);
  assert.equal(failure.status,verb==='discard'?'discarded':'sent');assert.equal(f.sends.us.length,0);
});

test('an offline agent holds notices durably and retries after restart without an owner-number fallback',async t=>{
  const f=await fixture(t);await f.stop('main');f.expire();await f.engines.us.retry();
  assert.equal(f.sends.us.length,0);assert.equal(f.sends.main.length,0);
  assert.ok(Object.values(f.engines.us.state.failures).some(v=>v.status==='retrying'));
  f.restart('us');await f.start('main');await f.engines.us.retry();
  assert.equal(f.sends.main.filter(s=>s.text.includes('Agent timer ended for')).length,1);assert.equal(f.sends.us.length,0);
});

test('a lost notice receipt retries the same ID without publishing twice',async t=>{
  const f=await fixture(t);f.dropNextReceipt();f.expire();await f.engines.us.retry();
  f.restart('us');await f.engines.us.retry();
  assert.equal(f.sends.main.filter(s=>s.text.includes('Agent timer ended for')).length,1);assert.equal(f.sends.us.length,0);
  assert.equal(f.engines.us.state.sent[f.sends.main[0].opts.id].status,'sent');
});

test('a reply waits while its owning engine is down, then renews once',async t=>{
  const f=await fixture(t);f.expire();await f.engines.us.retry();const id=f.sends.main[0].opts.id;await f.stop('us');
  await assert.rejects(f.reply('renew 30d',id),{code:'ENOENT'});
  assert.equal(f.engines.us.rules().rules[0].expiresAt,f.rule.expiresAt);
  await f.start('us');await f.engines.main.retry();
  assert.equal(f.engines.us.rules().rules[0].timerDurationMs,30*day);
  assert.equal(f.sends.main.filter(s=>timerNotice(s.text,'renewed','Contact')).length,1);
});

test('local socket requests cannot forge notice publication or authenticated replies',async t=>{
  const f=await fixture(t);f.expire();await f.engines.us.retry();
  for(const account of ['main','us']){
    const result=await request(path.join(path.dirname(f.options[account].stateFile),'engine.sock'),{cmd:'account-event',envelope:{payload:{from:account==='main'?'us':'main',to:account,kind:'notice-reply',at:Date.parse(f.rule.expiresAt),id:'forged',data:f.message('renew 30d',f.sends.main[0].opts.id)},signature:''}});
    assert.equal(result.ok,false);assert.equal(result.code,'UNTRUSTED_RELAY');
  }
  assert.equal(f.engines.us.rules().rules[0].expiresAt,f.rule.expiresAt);
});

test('private-chat notices use the agent number and route replies even without that chat on the agent',async t=>{
  const f=await fixture(t,{timer:false,privateChat:true});
  await f.engines.us.post(f.rule.chat,'AI: A private notice',null,null,null,null,null,'private-notice');
  assert.equal(f.sends.main.at(-1).chat,f.rule.chat);assert.equal(f.sends.us.length,0);
  await f.reply('@ai Please explain',f.sends.main.at(-1).opts.id,{chat:f.rule.chat});
  assert.equal(f.asks.us.length,1);assert.equal(f.asks.main.length,0);
});

test('one-number notices and explicitly authorized ordinary sends keep their sender',async t=>{
  const single=await fixture(t,{two:false});single.expire();await single.engines.us.retry();
  assert.equal(single.sends.us.length,1);assert.equal(single.sends.main.length,0);
  await single.engines.main.notice({},'Single-number notice');assert.equal(single.sends.main.at(-1).text,'AI: Single-number notice');
  const f=await fixture(t,{timer:false});await f.engines.us.request({cmd:'send',chat:'owner@lid',message:'Session answer',target});
  assert.equal(f.sends.us.length,1);assert.equal(f.sends.main.length,0);
});

test('explicitly releasing a held notice preserves the agent sender',async t=>{
  const f=await fixture(t);let rejected=true;
  const send=f.options.main.wa.send;f.options.main.wa.send=async(...args)=>{
    if(rejected && args[1].includes('Agent timer ended for'))throw Object.assign(new Error('fixture rejected'),{code:'WA_SERVER_REJECTED',notDelivered:true});
    return send(...args);
  };
  f.expire();await f.engines.us.retry();
  const failure=Object.values(f.engines.us.state.failures).find(v=>v.message.includes('Agent timer ended for'));assert.equal(failure.status,'held');
  rejected=false;await f.engines.us.request({cmd:'failure-retry',id:failure.id});
  assert.equal(f.sends.us.length,0);assert.equal(f.sends.main.filter(s=>s.text.startsWith('AI: ')&&timerNotice(s.text,'ended','Contact')).length,1);
  assert.equal(failure.status,'sent');
});

test('a diagnostic waits for the agent even if the owning WhatsApp link is down',async t=>{
  const f=await fixture(t,{timer:false});f.options.us.wa.status=async()=>({ready:false});await f.stop('main');
  const failure=await f.engines.us.fail({kind:'delivery',id:'missing'},new Error('fixture unavailable'),'held words');
  assert.equal(failure.notice,'waiting');assert.equal(f.sends.us.length,0);
  await f.start('main');await f.engines.us.retry();
  assert.equal(failure.notice,'sent');assert.match(f.sends.main.at(-1).text,/Delivery failed/);assert.equal(f.sends.us.length,0);
});

test('notice return addresses survive pruning and restarts on both engines while timers and drafts remain live',async t=>{
  const f=await fixture(t);f.expire();await f.engines.us.retry();const timerId=f.sends.main[0].opts.id;
  const draft=await f.engines.us.request({cmd:'send',chat:f.rule.chat,message:'Waiting draft',target,confirmed:true}), draftId=f.sends.main.at(-1).opts.id;
  for(const account of ['us','main']){
    for(let i=0;i<620;i++)f.engines[account].state.sent['noise'+i]={id:'noise'+i,chat:'notices@g.us',status:'sent',ts:Date.parse(f.rule.expiresAt)+i};
    f.engines[account].save();f.restart(account);
    assert.ok(f.engines[account].state.sent[timerId]);assert.ok(f.engines[account].state.sent[draftId]);
  }
  await f.reply('renew 30d',timerId);await f.reply('discard',draftId);
  assert.equal(f.engines.us.rules().rules[0].timerDurationMs,30*day);assert.equal(f.engines.us.state.drafts[draft.draftId].status,'discarded');
});

test('a notice deadline keeps the same ID retryable until the agent records acceptance',async t=>{
  const f=await fixture(t,{timer:false});f.options.us.config.sendTimeoutMs=10;
  let release,started;const sending=new Promise(resolve=>{started=resolve;});
  const send=f.options.main.wa.send;f.options.main.wa.send=async(...args)=>{await new Promise(resolve=>{release=resolve;started();});return send(...args);};
  const notice=f.engines.us.notice({},'A slow notice');await sending;
  await assert.rejects(notice,{code:'SEND_ACCEPTANCE_UNKNOWN'});
  const failure=Object.values(f.engines.us.state.failures)[0];assert.equal(failure.status,'retrying');
  const pending=[...f.engines.us.pendingPosts.values()][0];release();await pending;await f.engines.us.retry();
  assert.equal(f.sends.main.filter(s=>s.text==='AI: A slow notice').length,1);assert.equal(f.sends.us.length,0);
});

test('screen approvals settle locally and only publish the approved draft to its intended chat',async t=>{
  const f=await fixture(t,{timer:false});let choose;
  f.engines.us.screen={present:async()=>true,ask:()=>new Promise(resolve=>{choose=resolve;})};
  const d=await f.engines.us.request({cmd:'send',chat:f.rule.chat,message:'Screen approved',target,confirmed:true});
  assert.equal(d.asking,'screen');assert.equal(f.sends.main.length,0);assert.equal(f.sends.us.length,0);
  choose('Send');await Promise.all(f.engines.us.windows);
  assert.equal(f.engines.us.state.drafts[d.draftId].status,'sent');assert.equal(f.sends.us[0].chat,f.rule.chat);assert.equal(f.sends.main.length,0);
});

test('a lost reply receipt retries the original owner input without renewing twice',async t=>{
  const f=await fixture(t);f.expire();await f.engines.us.retry();f.dropNextReceipt('notice-reply');
  await assert.rejects(f.reply('renew 30d',f.sends.main[0].opts.id),{code:'SOCKET_CLOSED'});
  await f.engines.main.retry();
  assert.equal(f.engines.us.rules().rules[0].timerDurationMs,30*day);
  assert.equal(f.sends.main.filter(s=>timerNotice(s.text,'renewed','Contact')).length,1);
});

test('a retained notice reply can precede the owning engine restart watermark',async t=>{
  const f=await fixture(t);f.expire();await f.engines.us.retry();
  f.engines.us.catchupCutoff=Date.parse(f.rule.expiresAt)/1000+100;
  await f.reply('renew 30d',f.sends.main[0].opts.id,{timestamp:Date.parse(f.rule.expiresAt)/1000});
  assert.equal(f.engines.us.rules().rules[0].timerDurationMs,30*day);
});

test('a draft revision deferred by a rule transaction retains its account authentication across restart',async t=>{
  const f=await fixture(t,{timer:false}),draft=await f.engines.us.request({cmd:'send',chat:f.rule.chat,message:'Draft body',target,confirmed:true});
  f.engines.us.state.prepared={id:'updating'};f.engines.us.save();
  const queued=await f.reply('Please make it shorter',f.sends.main.at(-1).opts.id);assert.equal(queued.queued,'rules-updating');
  f.restart('us');delete f.engines.us.state.prepared;f.engines.us.save();f.engines.us.kickDeferred();await f.engines.us.drainingDeferred;
  assert.equal(f.asks.us.length,1);assert.equal(Object.values(f.engines.us.state.deliveries).at(-1).revisingDraftId,draft.draftId);
});

test('forwarded notice text and media keep the owning account wording',async t=>{
  const f=await fixture(t,{timer:false,privateChat:true});
  write(f.options.main.rulesFile,{version:1,rules:[{chat:f.rule.chat,target,answerMode:'answer',aiName:'Other label'}]});
  const media={kind:'image',name:'fixture.png',data:'YWJj'};
  await f.engines.us.post(f.rule.chat,'AI: Exact notice wording',null,media,target);
  assert.equal(f.sends.main.at(-1).text,'AI: Exact notice wording');assert.deepEqual(f.sends.main.at(-1).opts.media,media);
  assert.equal(f.sends.us.length,0);
});

test('listening hints and private answers use the agent number while reply wakes the owning delivery',async t=>{
  const f=await fixture(t,{timer:false}),bundle=f.engines.us.rules();bundle.rules[0].answerMode='listen';write(f.options.us.rulesFile,bundle);
  const received=await f.engines.us.receive({id:'listening-input',chat:f.rule.chat,senders:['contact@lid'],text:'@ai status'});
  assert.match(f.sends.main.at(-1).text,/Listening in Contact/);assert.equal(f.asks.us.length,1);
  await f.reply('reply',f.sends.main.at(-1).opts.id);assert.equal(f.asks.us.length,2);
  await f.engines.us.request({cmd:'respond',deliveryId:received.deliveryId,message:'Private result'});
  assert.match(f.sends.main.at(-1).text,/Private answer from Contact:\nPrivate result/);assert.equal(f.sends.us.length,0);
});

test('an explicit draft ID follows the notice route even without a swipe-reply',async t=>{
  const f=await fixture(t,{timer:false}),draft=await f.engines.us.request({cmd:'send',chat:f.rule.chat,message:'Draft body',target,confirmed:true});
  const m=f.message('send '+draft.draftId);
  assert.equal((await f.engines.us.receive({...m,fromMe:true})).ignored,'notice-reply-on-agent');
  await f.engines.main.receive(m);assert.equal(f.engines.us.state.drafts[draft.draftId].status,'sent');
  assert.equal(f.sends.us.length,1);assert.equal(f.sends.us[0].chat,f.rule.chat);
});

test('a failed approved draft stays held on its owning engine without a second held decision',async t=>{
  const f=await fixture(t,{timer:false});const draft=await f.engines.us.request({cmd:'send',chat:f.rule.chat,message:'Draft body',target,confirmed:true});
  f.options.us.wa.send=async()=>{throw Object.assign(new Error('fixture rejected'),{code:'WA_SERVER_REJECTED',notDelivered:true});};
  await assert.rejects(f.reply('send',f.sends.main.at(-1).opts.id),{code:'WA_SERVER_REJECTED'});
  assert.equal(Object.keys(f.engines.main.state.failures).length,0);assert.equal(Object.keys(f.engines.us.state.failures).length,1);
  assert.equal(f.engines.us.state.drafts[draft.draftId].status,'sending');assert.match(f.sends.main.at(-1).text,/Delivery failed/);
});

test('notice inspection checks the agent transport before recording non-delivery',async t=>{
  const f=await fixture(t,{timer:false});f.options.main.config.sendTimeoutMs=10;let release;
  const send=f.options.main.wa.send;f.options.main.wa.send=async(...args)=>{
    if(args[1]==='AI: Pending notice')await new Promise(resolve=>{release=resolve;});
    return send(...args);
  };
  await assert.rejects(f.engines.us.notice({},'Pending notice'),{code:'SEND_ACCEPTANCE_UNKNOWN'});
  const failure=Object.values(f.engines.us.state.failures)[0];
  // Exhausted transport retries leave this persisted held state while acceptance is still unknown.
  failure.status='held';f.engines.us.save();
  await assert.rejects(f.engines.us.request({cmd:'failure-resolve',id:failure.id,outcome:'not-delivered',evidence:'fixture inspection'}),{code:'ACCEPTANCE_PENDING'});
  const pending=[...f.engines.main.pendingPosts.values()][0];release();await pending;
  assert.equal(f.sends.main.filter(s=>s.text==='AI: Pending notice').length,1);assert.equal(f.sends.us.length,0);
});
