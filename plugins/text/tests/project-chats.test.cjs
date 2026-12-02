require('../../../test-support/home.cjs');
const {test}=require('node:test'), assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {Engine}=require('../engine/lib/engine.cjs'),{write}=require('../engine/lib/store.cjs');
const target={kind:'live',agent:'codex',host:'local',id:'11111111-1111-4111-8111-111111111111'};
function fixture(t){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-projects-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const rulesFile=path.join(dir,'rules.json');write(rulesFile,{version:1,rules:[]});
  const sends=[],groups=[],options={config:{host:'local',homeHost:'local',noticeChat:'devdroid@g.us',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},rulesFile,stateFile:path.join(dir,'state.json'),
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
  await f.reply('discard '+p.proposalId);assert.equal((await f.e.request(f.request)).mode,'direct');
});
test('inspection recovers a created group or reopens a proven failed creation for owner confirmation',async t=>{
  const f=fixture(t);let calls=0;f.options.wa.createGroup=async()=>{calls++;throw new Error('lost receipt');};
  const p=await f.e.request(f.request);await assert.rejects(f.reply('confirm '+p.proposalId));
  f.options.wa.members=async()=>({subject:'Shared Lab',participants:[{id:'owner@lid'},{id:'friend@lid'}]});
  await assert.rejects(f.e.request({cmd:'group-resolve',id:p.proposalId,outcome:'created',chat:'shared@g.us',evidence:'Membership inspected'}),{code:'INSPECTION_REQUIRED'});
  f.options.wa.members=async()=>({subject:'Found Lab',participants:[{id:'owner@lid'}]});
  const recovered=await f.e.request({cmd:'group-resolve',id:p.proposalId,outcome:'created',chat:'found@g.us',evidence:'Group listing and membership inspected'});
  assert.equal(recovered.group.id,'found@g.us');assert.equal(f.e.rules().projects,undefined);
  await f.reply('confirm '+p.proposalId);assert.equal(f.e.rules().projects[f.request.project].chat,'found@g.us');assert.equal(calls,1);
  const g=fixture(t);g.options.wa.createGroup=async()=>{throw new Error('not created');};const q=await g.e.request(g.request);await assert.rejects(g.reply('confirm '+q.proposalId));
  await assert.rejects(g.e.request({cmd:'group-resolve',id:q.proposalId,outcome:'not-created'}),{code:'INSPECTION_REQUIRED'});
  await g.e.request({cmd:'group-resolve',id:q.proposalId,outcome:'not-created',evidence:'Transport rejected before creating any group'});
  g.options.wa.createGroup=async subject=>({id:'retry@g.us',name:subject});await g.reply('confirm '+q.proposalId);assert.equal(g.e.rules().projects[g.request.project].chat,'retry@g.us');
});
test('a rules conflict after group creation retains that group and never proposes a duplicate',async t=>{
  const f=fixture(t),apply=f.e.applyRules.bind(f.e);let conflict=true;
  f.e.applyRules=async(...args)=>{if(conflict)throw Object.assign(new Error('peer rule conflict'),{code:'RULE_CONFLICT'});return apply(...args);};
  const p=await f.e.request(f.request);await assert.rejects(f.reply('confirm '+p.proposalId),{code:'RULE_CONFLICT'});assert.equal(f.groups.length,1);
  const held=await f.e.request(f.request);assert.equal(held.proposalId,p.proposalId);assert.equal(held.group.id,f.groups[0].group.id);
  conflict=false;await f.reply('confirm '+p.proposalId);assert.equal(f.groups.length,1);assert.equal(f.e.rules().projects[f.request.project].mode,'group');
});
test('a failed or interrupted group proposal can choose direct, and multiline project keys refuse',async t=>{
  const f=fixture(t),p=await f.e.request(f.request),notice=Object.values(f.e.state.sent).find(s=>s.approvalId===p.proposalId);
  f.e.state.proposals[p.proposalId].status='creating';f.e.save();f.restart();await f.reply('direct '+p.proposalId,notice.id);assert.equal(f.e.rules().projects[f.request.project].mode,'direct');
  await assert.rejects(f.e.request({...f.request,project:'one\ntwo'}),{code:'INVALID_REQUEST'});
});
test('group recovery refuses notices, wired chats and other project groups',async t=>{
  const f=fixture(t),p=await f.e.request(f.request);f.e.state.proposals[p.proposalId].status='failed';
  f.options.wa.members=async()=>({subject:'Existing',participants:[{id:'owner@lid'}]});
  const bundle=f.e.rules();bundle.rules=[{chat:'wired@g.us',private:true,target}];bundle.projects={other:{mode:'group',chat:'other@g.us',subject:'Other'}};write(f.options.rulesFile,bundle);
  for(const chat of ['devdroid@g.us','wired@g.us','other@g.us'])await assert.rejects(f.e.request({cmd:'group-resolve',id:p.proposalId,outcome:'created',chat,evidence:'Group membership inspected'}),{code:'GROUP_IN_USE'});
  assert.equal(f.e.state.proposals[p.proposalId].group,undefined);
});
test('group recovery preserves a known receipt and refuses a rule transaction before or during inspection',async t=>{
  const f=fixture(t),p=await f.e.request(f.request),proposal=f.e.state.proposals[p.proposalId];proposal.status='failed';proposal.group={id:'original@g.us',name:'Original'};
  const req={cmd:'group-resolve',id:p.proposalId,outcome:'created',chat:'replacement@g.us',evidence:'Group membership inspected'};
  await assert.rejects(f.e.request(req),{code:'INSPECTION_REQUIRED'});assert.equal(proposal.group.id,'original@g.us');
  f.e.state.prepared={id:p.proposalId,at:Date.now()};await assert.rejects(f.e.request({...req,chat:'original@g.us'}),{code:'RULE_CONFLICT'});delete f.e.state.prepared;
  f.options.wa.members=async()=>{f.e.state.prepared={id:p.proposalId,at:Date.now()};return {subject:'Original',participants:[{id:'owner@lid'}]};};
  await assert.rejects(f.e.request({...req,chat:'original@g.us'}),{code:'RULE_CONFLICT'});assert.deepEqual(proposal.group,{id:'original@g.us',name:'Original'});
  delete f.e.state.prepared;f.options.wa.members=async()=>{f.e.pendingGroups.add(p.proposalId);return {subject:'Original',participants:[{id:'owner@lid'}]};};
  await assert.rejects(f.e.request({...req,chat:'original@g.us'}),{code:'GROUP_CREATION_PENDING'});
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
  const engines={local:f.e},network=async(host,req)=>engines[host].request(req);
  f.options.config.proxyReceivers=['box'];f.options.config.machines=['local','box'];f.options.forward=network;
  // Build both relay endpoints after their peer configuration is chosen.
  engines.local=new Engine(f.options);
  engines.box=new Engine({...f.options,config:{...f.options.config,host:'box',linkedVia:'local',proxyReceivers:[]},rulesFile:peerRules,stateFile:path.join(remoteDir,'state.json'),forward:network,wa:require('../engine/lib/proxy.cjs').proxy({host:'local',directory:remoteDir,send:network})});
  const request={...f.request,target:{...target,host:'box'}},p=await engines.box.request(request);assert.equal(p.held,true);assert.equal(f.groups.length,0);
  await engines.local.receive({id:'approve-peer-group',chat:'devdroid@g.us',senders:['owner@lid'],text:'confirm '+p.proposalId});
  assert.equal(f.groups.length,1);assert.deepEqual(engines.box.rules().projects,engines.local.rules().projects);assert.equal(engines.box.rules().rules[0].target.host,'box');
  assert.equal((await engines.box.request(request)).saved,true);
});
