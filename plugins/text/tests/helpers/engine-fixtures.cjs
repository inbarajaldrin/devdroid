const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {Engine}=require('../../engine/lib/engine.cjs'),{write}=require('../../engine/lib/store.cjs'),{nativeId}=require('../native-id.cjs');
function inputCompletion(engine){
  const receive=engine.receive.bind(engine),pending=[];
  engine.receive=(...args)=>{const work=receive(...args);pending.push(work);return work;};
  return ()=>Promise.allSettled(pending.splice(0));
}
function deliveryFixture(t,rule={}){
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-delivery-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const target={kind:'live',agent:'claude',host:'local.invalid',id:'00000000-0000-4000-8000-000000000001',name:'fixture'};
  const r={chat:'room@g.us',target,answerMode:'answer',allow:['contact@lid'],triggers:{every:true},...rule};
  const rulesFile=path.join(directory,'rules.json'),stateFile=path.join(directory,'state.json');write(rulesFile,{version:1,permissions:{[r.chat]:{send:'allow'}},rules:[r]});
  const sends=[],asks=[];const config={host:'local.invalid',homeHost:'local.invalid',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '};
  const wa={messageId:require('../native-id.cjs').nativeId,status:async()=>({ready:true,linked:true}),resolve:async c=>c==='me'?config.ownerChat:c,send:async(chat,text,options)=>sends.push({chat,text,options})};
  const ask={deliver:async(...args)=>{asks.push(args);return {status:'delivered'};}};
  const options={config,wa,ask,rulesFile,stateFile};let engine=new Engine(options),sequence=0;
  const message=(m={})=>({id:'input-'+(++sequence),chat:r.chat,senders:['contact@lid'],text:'fixture input',...m});
  return {directory,target,rule:r,config,wa,ask,sends,asks,options,message,get engine(){return engine;},restart(){engine=new Engine(options);return engine;}};
}

function answerFixture(t,overrides={}){
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-answer-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
 const target={kind:'live',agent:'claude',host:'local.invalid',id:'00000000-0000-4000-8000-000000000001',name:'fixture'};
 const rule={chat:'room@g.us',target,allow:['contact@lid'],triggers:{every:true},answerMode:'answer',...overrides};
 const config={host:'local.invalid',homeHost:'local.invalid',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},sends=[],asks=[];
 const rulesFile=path.join(directory,'rules.json'),stateFile=path.join(directory,'state.json');write(rulesFile,{version:1,rules:[rule]});
 const wa={messageId:nativeId,status:async()=>({ready:true,linked:true}),resolve:async c=>c==='me'?config.ownerChat:c,send:async(chat,text,options)=>{sends.push({chat,text,options});return {key:{id:options.id}};}};
 const ask={inspect:async(_target,_probe,anchor)=>({compactedAt:0,since:anchor?.id,briefingMarker:anchor?.marker,compactedSince:anchor?false:null}),deliver:async(...args)=>{asks.push(args);return {status:'delivered'};}};const options={config,rulesFile,stateFile,wa,ask};let engine=new Engine(options),serial=0;
 return {directory,target,rule,config,rulesFile,stateFile,wa,ask,asks,sends,options,get e(){return engine;},restart(){engine=new Engine(options);return engine;},message:m=>({id:'input-'+(++serial),chat:rule.chat,senders:['contact@lid'],text:'fixture input',...m})};
}

function draftFixture(t, rule) {
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-draft-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const target={kind:'live',agent:'claude',host:'local',id:'11111111-1111-4111-8111-111111111111',name:'reviewer'};
  const rulesFile=path.join(dir,'rules.json'),stateFile=path.join(dir,'state.json');
  const r={chat:'team@g.us',label:'Team',target,answerMode:'draft',allow:['friend@lid'],triggers:{every:true},...rule};
  write(rulesFile,{version:1,rules:[r]});const sends=[],asks=[];
  const options={config:{host:'local',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},rulesFile,stateFile,
    wa:{messageId:require('../native-id.cjs').nativeId,resolve:async c=>c,send:async(chat,text,opts)=>{sends.push({chat,text,opts});return {key:{id:opts.id}};}},ask:{deliver:async(t,p)=>{asks.push({t,p});return {status:'delivered'};}}};
  const e=new Engine(options);let n=0;
  const receive=m=>e.receive({id:'input'+(++n),chat:r.chat,senders:['friend@lid'],text:'hello',...m});
  const owner=text=>receive({chat:'owner@lid',senders:['owner@lid'],text});
  return {e,options,dir,r,target,sends,asks,receive,owner};
}
module.exports={deliveryFixture,answerFixture,draftFixture,inputCompletion};
