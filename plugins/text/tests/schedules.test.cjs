require('../../../test-support/home.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const {Engine} = require('../engine/lib/engine.cjs');
const {write} = require('../engine/lib/store.cjs');
const {runScript} = require('../engine/lib/script.cjs');
const {validate,validateWiring,help} = require('../engine/lib/rules.cjs');
function fixture(t, schedules, start='2035-01-01T00:00:00Z', config={}) {
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-schedules-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  let now=Date.parse(start), calls=0;
  const rule={chat:'user@lid',private:true,target:{kind:'live',agent:'codex',host:'local',id:'11111111-1111-4111-8111-111111111111'},schedules};
  const sends=[], asks=[], options={config:{host:'local',homeHost:'local',ownerChat:rule.chat,noticeChat:'notices@g.us',owners:[rule.chat],aiPrefix:'AI: ',timeZone:'UTC',...config},
    rulesFile:path.join(dir,'rules.json'),stateFile:path.join(dir,'state.json'),now:()=>now,
    runScript:async(...args)=>{calls++;return runScript(...args);},
    ask:{deliver:async(...args)=>{asks.push(args);return {status:'delivered'};}},
    wa:{messageId:require('./native-id.cjs').nativeId,resolve:async c=>c,status:async()=>({ready:true}),send:async(chat,text)=>{sends.push({chat,text});return {};}}};
  write(options.rulesFile,{version:1,rules:[rule]});let engine=new Engine(options);
  return {dir,rule,options,sends,asks,get e(){return engine;},get calls(){return calls;},at:date=>{now=Date.parse(date);},restart:()=>{engine=new Engine(options);}};
}
const script=(when,code="console.log('agenda')",extra={})=>({type:'script',host:'local',argv:[process.execPath,'-e',code],when,header:{text:'My day'},...extra});
test('daily schedules run once late after downtime; weekdays and headers survive restart without waking an agent',async t=>{
  const f=fixture(t,{agenda:script({daily:'04:00',weekdays:[1,2,3,4,5]})});
  await f.e.retry();assert.equal(f.calls,0);
  f.at('2035-01-01T06:00:00Z');f.restart();await Promise.all([f.e.retry(),f.e.retry()]);
  assert.equal(f.calls,1);assert.equal(f.asks.length,0);assert.equal(f.sends.length,1);assert.match(f.sends[0].text,/My day[\s\S]*agenda/);
  f.restart();await f.e.retry();assert.equal(f.calls,1);
  f.at('2035-01-08T06:00:00Z');await f.e.retry();assert.equal(f.calls,2);
  f.restart();await f.e.retry();assert.equal(f.calls,2);
  assert.equal(Object.values(f.e.state.schedules)[0].next,Date.parse('2035-01-09T04:00:00Z'));
});
test('weekends wait for Monday; DST gaps run at the first available minute and folds fire only once',async t=>{
  for(const [start,when,before,due,next] of [
    ['2035-01-05T23:00:00Z',{daily:'04:00',weekdays:[1,2,3,4,5]},'2035-01-08T08:59:00Z','2035-01-08T09:00:00Z','2035-01-09T09:00:00Z'],
    ['2026-03-08T05:00:00Z',{daily:'02:30'},'2026-03-08T06:59:00Z','2026-03-08T07:00:00Z','2026-03-09T06:30:00Z'],
    ['2026-11-01T04:00:00Z',{daily:'01:30'},'2026-11-01T05:29:00Z','2026-11-01T05:30:00Z','2026-11-02T06:30:00Z']
  ]) {
    const f=fixture(t,{daily:script(when)},start,{timeZone:'America/New_York'});
    f.at(before);await f.e.retry();assert.equal(f.calls,0);
    f.at(due);await f.e.retry();assert.equal(f.calls,1);
    f.restart();assert.equal(Object.values(f.e.state.schedules)[0].next,Date.parse(next));
    if(when.daily==='01:30'){f.at('2026-11-01T06:30:00Z');await f.e.retry();assert.equal(f.calls,1);}
  }
});
test('missed intervals collapse to one, preserve their cadence, and empty image output posts nothing',async t=>{
  const f=fixture(t,{pings:script({everyMinutes:5},"process.stderr.write('nothing due')",{image:'first-line'})});
  f.rule.target.agent='claude';write(f.options.rulesFile,{version:1,rules:[f.rule]});f.restart();
  f.at('2035-01-03T00:02:00Z');f.restart();await f.e.retry();assert.equal(f.calls,1);assert.equal(f.sends.length,0);assert.equal(f.asks.length,0);
  assert.equal(Object.values(f.e.state.schedules)[0].next,Date.parse('2035-01-03T00:05:00Z'));
  f.restart();await f.e.retry();assert.equal(f.calls,1);
  f.at('2035-01-03T00:05:00Z');await f.e.retry();assert.equal(f.calls,2);assert.equal(f.sends.length,0);
  await f.e.watchSessions({sessionState:()=>{throw Error('A script must not inspect an agent session');}});
});
for(const [name,code,extra] of [['exit',"process.stderr.write('calendar failed');process.exit(7)",{}],['timeout','setTimeout(()=>{},10000)',{timeoutSeconds:1}]])test(name+' is held with its reason and reported once after restart',async t=>{
  const f=fixture(t,{agenda:script({everyMinutes:5},code,extra)});
  f.at('2035-01-01T00:05:00Z');await f.e.retry();
  assert.equal(f.calls,1);assert.equal(f.sends.length,1);assert.equal(f.sends[0].chat,'notices@g.us');
  assert.match(f.sends[0].text,name==='exit'?/calendar failed/:/SCRIPT_TIMEOUT/);
  assert.equal(Object.values(f.e.state.failures).length,1);
  f.restart();await f.e.retry();assert.equal(f.sends.length,1);assert.equal(f.calls,1);
});
test('argv stays literal without a shell; a script runs only on its configured host',async t=>{
  const marker=path.join(os.tmpdir(),'schedule-shell-'+process.pid);
  t.after(()=>fs.rmSync(marker,{force:true}));
  const literal='$(touch '+marker+'); `touch '+marker+'`';
  const f=fixture(t,{local:script({everyMinutes:1},'',{argv:[process.execPath,'-e','console.log(process.argv[1])',literal]}),foreign:script({everyMinutes:1},"throw Error('must not run')",{host:'box'})});
  f.at('2035-01-01T00:01:00Z');await f.e.retry();
  assert.equal(f.calls,1);assert.equal(fs.existsSync(marker),false);assert.equal(f.sends[0].chat,f.rule.chat);assert.equal(f.sends[0].text.trim(),'My day — '+literal);
  const remote=fixture(t,{foreign:f.rule.schedules.foreign},'2035-01-01T00:00:00Z',{host:'box'});
  remote.at('2035-01-01T00:01:00Z');await remote.e.retry();assert.equal(remote.calls,1);assert.match(remote.sends[0].text,/must not run/);
});
test('instruction schedules use the target and an unreachable target is reported once',async t=>{
  const f=fixture(t,{brief:{type:'instruction',host:'local',text:'Prepare my day',when:{everyMinutes:1},header:'none'}});
  f.at('2035-01-01T00:01:00Z');await f.e.retry();assert.equal(f.asks.length,1);assert.match(f.asks[0][1],/Prepare my day/);assert.equal(f.calls,0);
  const g=fixture(t,f.rule.schedules);g.options.ask.deliver=async()=>{throw Object.assign(new Error('target host unreachable'),{code:'SSH_UNREACHABLE'});};
  g.at('2035-01-01T00:01:00Z');await g.e.retry();assert.equal(g.sends.length,1);assert.match(g.sends[0].text,/target host unreachable/);
  g.restart();await g.e.retry();assert.equal(g.sends.length,1);
});
test('rules-get/set list, pause, resume and remove schedules; private help shows them and shared help hides them',async t=>{
  const f=fixture(t,{agenda:script({everyMinutes:1})});
  async function update(edit){const {bundle}=await f.e.request({cmd:'rules-get'});edit(bundle.rules[0]);const p=await f.e.request({cmd:'rules-set',bundle});if(p.held)await f.e.receive({id:require('node:crypto').randomUUID(),chat:'notices@g.us',senders:['user@lid'],text:'confirm '+p.proposalId});}
  assert.match(help(f.rule,{owner:true}),/Schedule agenda: active/);assert.doesNotMatch(help(f.rule,{shared:true}),/Schedule agenda/);
  await update(r=>{r.schedules.agenda.paused=true;});f.sends.length=0;f.at('2035-01-01T00:05:00Z');f.restart();await f.e.retry();assert.equal(f.calls,0);
  await update(r=>{r.schedules.agenda.paused=false;});await f.e.retry();assert.equal(f.calls,1);
  await update(r=>{delete r.schedules.agenda;});f.at('2035-01-02T00:00:00Z');await f.e.retry();assert.equal(f.calls,1);assert.deepEqual(f.e.state.schedules,{});
});
test('an interrupted schedule is held once on restart without executing again',async t=>{
  const f=fixture(t,{agenda:script({everyMinutes:1})});
  let started;const start=new Promise(resolve=>{started=resolve;});
  const pending=[];f.e.runScript=()=>new Promise(resolve=>{pending.push(resolve);started();});
  f.at('2035-01-01T00:01:00Z');const running=f.e.retry();
  let timer;
  try {await Promise.race([start,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Schedule did not start')),3000);})]);}
  finally {clearTimeout(timer);}
  f.restart();await f.e.retry();assert.equal(f.calls,0);assert.equal(f.sends.length,1);assert.match(f.sends[0].text,/ACCEPTANCE_UNKNOWN/);
  await f.e.retry();assert.equal(f.sends.length,1);
  // Complete the old process's empty result so the fixture leaves no running work.
  pending[0]('');await running;
});
test('saved chat modes govern scheduled commands',async t=>{
  for(const mode of ['draft','listen','tell-me']) {
    const f=fixture(t,{agenda:script({everyMinutes:1})});
    f.rule.chat='room@g.us';f.rule.answerMode=mode;write(f.options.rulesFile,{version:1,rules:[f.rule]});f.restart();
    f.at('2035-01-01T00:01:00Z');await f.e.retry();
    assert.ok(f.sends.every(s=>s.chat!==f.rule.chat));assert.equal(f.calls,mode==='tell-me'?0:1);
    if(mode==='draft')assert.equal(Object.values(f.e.state.drafts).length,1);
  }
});
test('malformed timing, commands and unknown hosts refuse rule saves',async t=>{
  const f=fixture(t,{});
  for(const s of [script({daily:'25:00'}),script({everyMinutes:0}),script({daily:'09:00',weekdays:[]}),script({daily:'09:00'},{},{timeZone:'invalid/zone'}),script({daily:'09:00'},'',{argv:['relative']} )]){
    assert.throws(()=>validate({version:1,rules:[{...f.rule,schedules:{bad:s}}]}),{code:s.argv[0]==='relative'?'INVALID_COMMAND':'INVALID_SCHEDULE'});
  }
  assert.throws(()=>validateWiring(f.options.config,{version:1,rules:[{...f.rule,schedules:{bad:script({everyMinutes:1},'',{host:'unknown'})}}]}),{code:'UNKNOWN_RULE_HOST'});
  await assert.rejects(f.e.request({cmd:'rules-set',bundle:{version:1,rules:[{...f.rule,schedules:{bad:script({everyMinutes:1},'',{host:'unknown'})}}]}}),{code:'UNKNOWN_RULE_HOST'});
});
test('a header-less schedule posts the words its rule listed as the user\'s own; other output waits, and such a rule needs no AI name',async t=>{
  const listed=(code,words)=>script({everyMinutes:1},code,{header:'none',words});
  const f=fixture(t,{church:listed("console.log('Leaving for church')",['Leaving for church','Leaving for church now']),other:listed("console.log('Something else')",['Leaving for church'])});
  f.rule.chat='family@g.us';f.rule.private=false;f.rule.answerMode='answer';write(f.options.rulesFile,{version:1,rules:[f.rule]});f.restart();
  f.at('2035-01-01T00:01:00Z');await f.e.retry();
  assert.deepEqual(f.sends.filter(s=>s.chat==='family@g.us').map(s=>s.text),['Leaving for church']);
  // A script's post names no agent, so a swipe-reply to it reaches nobody.
  assert.equal(Object.values(f.e.state.sent).find(s=>s.chat==='family@g.us').target,null);
  assert.equal(Object.values(f.e.state.drafts).filter(d=>d.confirmWords).length,1);
  assert.throws(()=>validate({version:1,rules:[{...f.rule,schedules:{bad:script({everyMinutes:1},'',{words:['x']})}}]}),{code:'INVALID_SCHEDULE'});
  // A new chat with other people needs an AI name only when an agent can speak there.
  const quiet={chat:'friends@g.us',target:f.rule.target,answerMode:'answer',schedules:{church:listed("console.log('hi')",['hi'])}};
  const saved=await f.e.request({cmd:'rules-set',bundle:{version:1,rules:[f.rule,quiet]}});assert.ok(saved.ok,saved.code);
  await assert.rejects(f.e.request({cmd:'rules-set',bundle:{version:1,rules:[f.rule,{...quiet,triggers:{keywords:['@ai']}}]}}),{code:'AI_NAME_REQUIRED'});
});
