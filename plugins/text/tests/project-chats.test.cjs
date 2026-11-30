const {test}=require('node:test'), assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {Engine}=require('../engine/lib/engine.cjs'),{write}=require('../engine/lib/store.cjs');
const target={kind:'live',agent:'codex',host:'mac',id:'11111111-1111-4111-8111-111111111111'};
function fixture(t){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-projects-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[]});
  const sends=[],groups=[],options={config:{host:'mac',homeHost:'mac',noticeChat:'devdroid@g.us',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},rulesFile,stateFile:path.join(dir,'state.json'),
    wa:{messageId:require('./native-id.cjs').nativeId,send:async(chat,text)=>{sends.push({chat,text});return {};},resolve:async c=>c,createGroup:async(subject,participants)=>{const group={id:'project'+groups.length+'@g.us',name:subject};groups.push({group,participants});return group;}},ask:{}};
  let e=new Engine(options),serial=0;
  const request={cmd:'group-create',project:'/work/lab',subject:'Lab',target};
  return {options,sends,groups,request,get e(){return e;},restart:()=>{e=new Engine(options);},reply:(text,quotedId,sender='owner@lid',chat='devdroid@g.us')=>e.receive({id:'in'+(++serial),chat,senders:[sender],text,quotedId})};
}
test('a lasting project asks once, accepts an owner-chosen name, and reuses its group after restart',async t=>{
  const f=fixture(t),proposed=await f.e.request({...f.request,confirmed:true});assert.equal(proposed.held,true);assert.equal(f.groups.length,0);
  const notice=Object.values(f.e.state.sent).find(s=>s.approvalId===proposed.proposalId);assert.equal(notice.chat,'devdroid@g.us');assert.match(notice.text,/confirm NAME/);
  assert.equal((await f.e.request({...f.request,subject:'Another proposal'})).proposalId,proposed.proposalId);
  await f.reply('confirm Robot Lab',notice.id,'friend@lid');assert.equal(f.groups.length,0);
  const result=await f.reply('confirm Robot Lab',notice.id);assert.equal(result.group.name,'Robot Lab');assert.deepEqual(f.groups[0].participants,['owner@lid']);
  const rule=f.e.rules().rules[0];assert.deepEqual(rule.target,target);assert.equal(rule.private,true);assert.deepEqual(rule.triggers,{ownerEvery:true});
  f.restart();const reused=await f.e.request(f.request);assert.equal(reused.saved,true);assert.equal(reused.group.name,'Robot Lab');assert.equal(f.groups.length,1);
  assert.equal(f.options.config.noticeChat,'devdroid@g.us');assert.equal(f.sends.at(-1).chat,'devdroid@g.us');
});
test('direct is a persistent per-project choice; short-lived agents use direct without asking',async t=>{
  const f=fixture(t),temporary=await f.e.request({...f.request,temporary:true});assert.equal(temporary.chat,'owner@lid');assert.equal(f.sends.length,0);assert.equal(f.groups.length,0);
  const p=await f.e.request(f.request),notice=Object.values(f.e.state.sent).find(s=>s.approvalId===p.proposalId);
  await f.reply('direct',notice.id);assert.deepEqual(f.e.rules().projects['/work/lab'],{mode:'direct'});
  f.restart();const reused=await f.e.request(f.request);assert.equal(reused.saved,true);assert.equal(reused.chat,'owner@lid');assert.equal(f.groups.length,0);
  const other=await f.e.request({...f.request,project:'/work/other'});assert.equal(other.held,true);
});
test('screen group approval can hand the name choice to a WhatsApp reply',async t=>{
  const f=fixture(t),buttons=[];f.e.screen={present:async()=>true,ask:async(title,preview,choices)=>{buttons.push(choices);return 'Change name';}};
  const p=await f.e.request(f.request);await Promise.all(f.e.windows);assert.equal(f.groups.length,0);assert.deepEqual(buttons[0],['Direct chat','Change name','Create group']);
  const notice=Object.values(f.e.state.sent).find(s=>s.approvalId===p.proposalId);await f.reply('confirm New Lab',notice.id);assert.equal(f.groups[0].group.name,'New Lab');
});
test('a lost group creation receipt does not create a second group on a repeated request',async t=>{
  const f=fixture(t);let calls=0;f.options.wa.createGroup=async()=>{calls++;throw new Error('receipt lost');};
  const p=await f.e.request(f.request);await assert.rejects(f.reply('confirm '+p.proposalId),/receipt lost/);
  f.restart();const pending=await f.e.request(f.request);assert.equal(pending.status,'failed');assert.equal(calls,1);
});
test('project changes use rule confirmation, validate choices, and keep default notices in their chosen group',async t=>{
  const f=fixture(t),bundle=f.e.rules();bundle.projects={'/work/lab':{mode:'direct'}};
  const p=await f.e.request({cmd:'rules-set',bundle});assert.equal(p.held,true);assert.match(f.sends[0].text,/Project chat choices/);
  assert.equal(f.e.rules().projects,undefined);await f.reply('confirm '+p.proposalId);assert.equal(f.e.rules().projects['/work/lab'].mode,'direct');
  await assert.rejects(f.e.request({cmd:'rules-set',bundle:{...bundle,projects:{x:{mode:'group',chat:'friend@lid',subject:'Oops'}}}}),{code:'INVALID_PROJECT'});
});
test('a linked machine forwards the whole group proposal and synchronizes the approved project choice',async t=>{
  const f=fixture(t),remoteDir=fs.mkdtempSync(path.join(os.tmpdir(),'text-project-peer-'));t.after(()=>fs.rmSync(remoteDir,{recursive:true,force:true}));
  const peerRules=path.join(remoteDir,'rules.json');write(peerRules,{version:1,rules:[]});
  const engines={mac:f.e},network=async(host,req)=>engines[host].request(req);
  f.options.config.proxyReceivers=['box'];f.options.config.machines=['mac','box'];f.options.forward=network;
  // Build both relay endpoints after their peer configuration is chosen.
  engines.mac=new Engine(f.options);
  engines.box=new Engine({...f.options,config:{...f.options.config,host:'box',linkedVia:'mac',proxyReceivers:[]},rulesFile:peerRules,stateFile:path.join(remoteDir,'state.json'),forward:network,wa:require('../engine/lib/proxy.cjs').proxy({host:'mac',directory:remoteDir,send:network})});
  const request={...f.request,target:{...target,host:'box'}},p=await engines.box.request(request);assert.equal(p.held,true);assert.equal(f.groups.length,0);
  await engines.mac.receive({id:'approve-peer-group',chat:'devdroid@g.us',senders:['owner@lid'],text:'confirm '+p.proposalId});
  assert.equal(f.groups.length,1);assert.deepEqual(engines.box.rules().projects,engines.mac.rules().projects);assert.equal(engines.box.rules().rules[0].target.host,'box');
  assert.equal((await engines.box.request(request)).saved,true);
});
