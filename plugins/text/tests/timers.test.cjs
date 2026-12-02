require('../../../test-support/home.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const {Engine} = require('../engine/lib/engine.cjs');
const {write} = require('../engine/lib/store.cjs');
const {match} = require('../engine/lib/rules.cjs');
const day = 86400000;
function fixture(t, config = {}, overrides = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(),'text-timers-')); t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  let now = Date.parse('2035-01-01T00:00:00Z'), serial = 0;
  const rule = {chat:'project@g.us',label:'Project',target:{kind:'standing',agent:'codex',host:'local',id:'11111111-1111-4111-8111-111111111111'},allow:['friend@lid'],answerMode:'answer',triggers:{keywords:['@ai']},expiresAt:new Date(now+7*day).toISOString(),timerDurationMs:7*day,...overrides};
  const rulesFile=path.join(dir,'rules.json'), stateFile=path.join(dir,'state.json'), sends=[];
  write(rulesFile,{version:1,rules:[rule],permissions:{[rule.chat]:{help:'allow',send:'ask'}}});
  const options={config:{host:'local',homeHost:'local',ownerChat:'owner@lid',noticeChat:'notices@g.us',owners:['owner@lid'],aiPrefix:'AI: ',...config},rulesFile,stateFile,now:()=>now,
    wa:{messageId:require('./native-id.cjs').nativeId,send:async(chat,text)=>{sends.push({chat,text});return {};},resolve:async c=>c},ask:{}};
  let e=new Engine(options);
  return {options,sends,rule,setNow:n=>{now=n;},get e(){return e;},restart:()=>{e=new Engine(options);},
    reply:(text,id,sender='owner@lid',chat=options.config.noticeChat || options.config.ownerChat)=>e.receive({id:'in'+(++serial),chat,senders:[sender],text,quotedId:id})};
}
test('a timer notice names the agent by its saved name when the live lookup cannot find it',async t=>{
  const f=fixture(t), expiry=Date.parse(f.rule.expiresAt);
  write(f.options.rulesFile,{version:1,rules:[{...f.rule,target:{...f.rule.target,name:'example-agent'}}],permissions:{[f.rule.chat]:{help:'allow',send:'ask'}}});f.restart();
  f.setNow(expiry-3600000);await f.e.retry();
  assert.match(f.sends[0].text,/answered by example-agent \(11111111\)/);
});
test('timers warn once at the configured threshold, end once, survive restart and keep the rule',async t=>{
  const f=fixture(t), expiry=Date.parse(f.rule.expiresAt);
  f.setNow(expiry-3600001);await f.e.retry();assert.equal(f.sends.length,0);
  f.setNow(expiry-3600000);await f.e.retry();assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'notices@g.us');assert.match(f.sends[0].text,/Agent timer for .* ends in .*, at /);assert.doesNotMatch(f.sends[0].text,/T\d\d:\d\d:\d\dZ/,'people read a local time, not a raw timestamp');
  f.restart();await f.e.retry();assert.equal(f.sends.length,1);
  f.setNow(expiry);await f.e.retry();assert.equal(f.sends.length,2);assert.match(f.sends[1].text,/Agent timer ended for /);
  f.setNow(expiry+day);await f.e.retry();f.restart();await f.e.retry();assert.equal(f.sends.length,2);
  assert.deepEqual(f.e.rules().rules[0],f.rule);
  const m={chat:f.rule.chat,senders:['friend@lid'],text:'@ai hello'};
  assert.equal(match(f.e.rules(),m,f.options.config,expiry).reason,'expired');
  assert.equal(match(f.e.rules(),{...m,senders:['owner@lid']},f.options.config,expiry).kind,'deliver');
});
for(const stage of ['warning','ended']) test('renew from the '+stage+' notice starts immediately and keeps all settings',async t=>{
  const f=fixture(t), expiry=Date.parse(f.rule.expiresAt), now=expiry+(stage==='ended'?1:-3600000);
  f.setNow(now);await f.e.retry();const timer=Object.values(f.e.state.timers)[0], id=timer[stage==='ended'?'endedId':'warningId'];
  await f.reply('renew',id);
  assert.deepEqual(f.e.rules(),{version:1,rules:[{...f.rule,expiresAt:new Date(now+7*day).toISOString()}],permissions:{[f.rule.chat]:{help:'allow',send:'ask'}}});
  assert.match(f.sends.at(-1).text,/Renewed the agent timer for “Project” until /);
  f.setNow(expiry+1);await f.e.retry();assert.equal(f.sends.filter(s=>s.text.includes('Agent timer ended for')).length,stage==='ended'?1:0);
  await f.reply('renew 90d',id);assert.match(f.sends.at(-1).text,/timer has changed/);
});
for(const days of [7,30,90]) test('explicit renew '+days+'d saves that duration for the next renewal',async t=>{
  const f=fixture(t);let now=Date.parse(f.rule.expiresAt);f.setNow(now);await f.e.retry();
  await f.reply('renew '+days+'d',Object.values(f.e.state.timers)[0].endedId);
  assert.equal(f.e.rules().rules[0].timerDurationMs,days*day);
  now+=days*day;f.setNow(now);f.restart();await f.e.retry();
  const latest=Object.values(f.e.state.timers).find(timer=>timer.expiresAt===f.e.rules().rules[0].expiresAt);
  await f.reply('renew',latest.endedId);assert.equal(Date.parse(f.e.rules().rules[0].expiresAt),now+days*day);
});
test('timer options, fallback chat, legacy durations, and offline expiry',async t=>{
  const f=fixture(t,{noticeChat:undefined,timerNoticeMinutes:120},{timerDurationMs:undefined}), expiry=Date.parse(f.rule.expiresAt);
  f.setNow(expiry-7200000);await f.e.retry();assert.equal(f.sends[0].chat,'owner@lid');
  const id=Object.values(f.e.state.timers)[0].warningId;
  await f.reply('renew',id);assert.match(f.sends.at(-1).text,/no saved length/);
  await f.reply('renew 30d',id);assert.equal(f.e.rules().rules[0].timerDurationMs,30*day);
  const g=fixture(t);g.setNow(Date.parse(g.rule.expiresAt)+day);await g.e.retry();assert.equal(g.sends.length,1);assert.match(g.sends[0].text,/Agent timer ended for /);
  const peer=fixture(t,{host:'box',homeHost:'local'});peer.setNow(Date.parse(peer.rule.expiresAt));await peer.e.retry();assert.equal(peer.sends.length,0);
});
test('only an owner quoting a notice in its own chat can renew a timer',async t=>{
  const f=fixture(t);f.setNow(Date.parse(f.rule.expiresAt));await f.e.retry();const id=Object.values(f.e.state.timers)[0].endedId;
  await f.reply('renew 90d',id,'friend@lid');assert.equal(f.e.rules().rules[0].expiresAt,f.rule.expiresAt);
  await f.reply('renew 90d',id,'owner@lid','owner@lid');assert.equal(f.e.rules().rules[0].expiresAt,f.rule.expiresAt);
  await assert.rejects(f.e.request({cmd:'approve',id}),{code:'TRANSPORT_ONLY'});
});
test('rules-set records a new timer duration through the normal approval path',async t=>{
  const f=fixture(t,{}, {expiresAt:undefined,timerDurationMs:undefined});
  const bundle=f.e.rules();bundle.rules[0].expiresAt='2035-01-31T00:00:00.000Z';
  const proposed=await f.e.request({cmd:'rules-set',bundle});assert.equal(proposed.held,true);
  assert.equal(f.e.state.proposals[proposed.proposalId].data.bundle.rules[0].timerDurationMs,30*day);
  f.setNow(Date.parse('2035-01-01T00:05:00Z'));assert.equal((await f.e.request({cmd:'rules-set',bundle})).proposalId,proposed.proposalId);
  await f.reply('confirm '+proposed.proposalId);assert.equal(f.e.rules().rules[0].timerDurationMs,30*day);
  assert.equal((await f.e.request({cmd:'rules-set',bundle})).unchanged,true);
});
test('renew remains ordinary agent input when the quoted message is not a timer notice',async t=>{
  const f=fixture(t),target=f.rule.target;let delivered=0;f.options.ask.deliver=async()=>{delivered++;return {status:'delivered'};};
  const sent=await f.e.request({cmd:'send',chat:'owner@lid',message:'Should I renew the project?',target});
  await f.reply('renew',sent.id,'owner@lid','owner@lid');assert.equal(delivered,1);
});
test('a failed warning cannot be sent after the timer ended',async t=>{
  const f=fixture(t),expiry=Date.parse(f.rule.expiresAt);let warnings=0;
  f.options.wa.send=async(chat,text)=>{if(text.startsWith('AI: Agent timer for “Project”')){warnings++;throw Object.assign(new Error('rejected'),{code:'WA_SERVER_REJECTED',notDelivered:true});}f.sends.push({chat,text});return {};};
  f.setNow(expiry-3600000);await f.e.retry();assert.equal(warnings,1);
  const failure=Object.values(f.e.state.failures).find(f=>f.message?.includes('Agent timer for'));
  f.setNow(expiry);await f.e.retry();assert.equal(f.sends.filter(s=>s.text.includes('Agent timer ended for')).length,1);
  await f.e.request({cmd:'failure-retry',id:failure.id});assert.equal(warnings,1);
});
test('each timer notice follows the current notice chat choice',async t=>{
  const f=fixture(t),expiry=Date.parse(f.rule.expiresAt);f.setNow(expiry-3600000);await f.e.retry();assert.equal(f.sends.at(-1).chat,'notices@g.us');
  f.options.config.noticeChat='separate-notices@g.us';f.setNow(expiry);await f.e.retry();assert.equal(f.sends.at(-1).chat,'separate-notices@g.us');
});
