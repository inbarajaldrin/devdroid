import fs from 'node:fs';
import path from 'node:path';
import {ROOT,read,atomicJSON,stateLocked,processStart,run,insist} from './core.mjs';
import {worker} from './bridge-lifecycle.mjs';
import askLocation from './ask-location.cjs';
export const {locateAsk}=askLocation;

const validId=value=>typeof value==='string'&&value===value.trim()&&value.length>0&&value.length<=200&&!value.startsWith('-')&&!/[\x00-\x1f\x7f]/.test(value);
const uuid=value=>/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value);
export function notificationRequest(env=process.env,explicit){
  const opener={};
  if(validId(env.CLAUDE_CODE_SESSION_ID))opener.claudeSessionId=env.CLAUDE_CODE_SESSION_ID;
  if(validId(env.CODEX_THREAD_ID))opener.codexThreadId=env.CODEX_THREAD_ID;
  let recipient=opener.codexThreadId?{kind:'codex',id:opener.codexThreadId}:opener.claudeSessionId?{kind:'claude',id:opener.claudeSessionId}:null;
  if(explicit!==undefined){
    const match=/^(claude|codex):(.*)$/.exec(explicit);
    const id=match?match[2]:explicit;insist(validId(id),'USAGE','--notify needs an agent name or ID');
    recipient={kind:match?match[1]:recipient?.kind||'claude',id};
  }
  return {opener:Object.keys(opener).length?opener:null,recipient};
}
export function validateNotificationRequest(value){
  const record=v=>v&&typeof v==='object'&&!Array.isArray(v);
  insist(record(value)&&Object.keys(value).every(k=>['opener','recipient'].includes(k)),'USAGE','Invalid notification request');
  const {opener,recipient}=value;
  insist(opener===null||record(opener)&&Object.keys(opener).every(k=>['claudeSessionId','codexThreadId'].includes(k)&&validId(opener[k])),'USAGE','Invalid opener');
  insist(recipient===null||record(recipient)&&Object.keys(recipient).length===2&&['claude','codex'].includes(recipient.kind)&&validId(recipient.id),'USAGE','Invalid notification recipient');
  return value;
}
const reasons=new Set(['EXTENSION_NOT_RUNNING','LAUNCHER_FAILED','DAEMON_CONFLICT','BRIDGE_DISCONNECTED','BRIDGE_RUNNING','EXTERNAL_BRIDGE','CHECK_FAILED','PLAIN_CHROME_FAILED','PLAIN_CHROME_FORCED_CLOSE','PLAIN_CHROME_STILL_RUNNING','PLAIN_SIGN_IN_FAILED','SIGN_INS_PROTECTED','APPROVAL_WINDOW_FAILED','IDENTITY_MISMATCH','IDENTITY_UNKNOWN','IDENTITY_UNSETTLED','SIGNED_OUT','BLOCKED','SENSITIVE_SESSION','KEEPER_STOPPED','KEEPER_START_FAILED','KEEPER_FAILED','BRIDGE_NOT_RUNNING','BRIDGE_UNVERIFIED','ACCOUNT_CHANGED','HANDOFF_OWNER','HANDOFF_CHANGED']);
const loginName=account=>/^[a-z][a-z0-9-]{0,62}$/.test(account)?account:'configured login';
// What the agent does next about a sign-in that has ended or stopped, or null when nothing is left to do.
export function nextStep(state,{stopped=false}={}){
  const login=loginName(state.account),plain=state.method==='plain-chrome';
  if(stopped)return plain?`Run cancel-sign-in ${login}: it closes the window left open, saving what the user did there; then run open ${login} again.`:`Run finish ${login} to check the sign-in tab, or cancel-sign-in ${login} to end it.`;
  if(state.status==='needs-agent-review')return `Run finish ${login} and follow its review commands to confirm the sign-in.`;
  if(state.status==='no-answer')return `Run open ${login} when the user is ready.`;
  if(state.status!=='attention-required'||!plain||state.code==='IDENTITY_MISMATCH')return null;
  return {
    SIGNED_OUT:`Run open ${login} to sign in again.`,
    BRIDGE_RUNNING:`The login browser was busy with other work; run open ${login} once that work ends.`,
    EXTERNAL_BRIDGE:`Ask the user to quit the Chrome that has this login's profile open (from its Chrome menu), then run open ${login} again.`,
    PLAIN_CHROME_STILL_RUNNING:`Ask the user to quit the sign-in Chrome from its Chrome menu, then run finish ${login}.`,
    SIGN_INS_PROTECTED:'Follow the sign-in skill for SIGN_INS_PROTECTED: close Chrome, run carry with the previous store unlocked, then rerun setup.',
    PLAIN_CHROME_FAILED:`Run open ${login} again.`,APPROVAL_WINDOW_FAILED:`Run open ${login} again.`,PLAIN_SIGN_IN_FAILED:`Run open ${login} again.`,KEEPER_START_FAILED:`Run open ${login} again.`,
  }[state.code]||`Run finish ${login} to check the sign-in again.`;
}
export function notificationMessage(state){
  const login=loginName(state.account);
  let host='configured site';try{const u=new URL(state.origin);if(u.protocol==='https:')host=u.hostname;}catch{}
  if(state.status==='completed')return `Signed in: login ${login} (${host}). It is ready for drive.`;
  if(state.status==='cancelled')return `Sign-in cancelled: login ${login} (${host}).`;
  const next=nextStep({...state,code:reasons.has(state.code)?state.code:'SIGN_IN_FAILED'});
  if(state.status==='needs-agent-review')return `Sign-in window closed: login ${login} (${host}). ${next}`;
  if(state.status==='no-answer')return `Sign-in window closed unanswered after 20 minutes: login ${login} (${host}). ${next}`;
  return `Sign-in needs attention: login ${login} (${host}). Reason: ${reasons.has(state.code)?state.code:'SIGN_IN_FAILED'}.${next?' '+next:''}`;
}
export async function sendNotification(recipient,message,stateFile,{env=process.env,root=ROOT,execute=run,locate=locateAsk}={}){
  const script=locate(env,root),dir=fs.mkdtempSync(path.join(path.dirname(stateFile),'.notice-'));fs.chmodSync(dir,0o700);
  const prompt=path.join(dir,'prompt.txt'),outcome=path.join(dir,'outcome.json');
  try{
    fs.writeFileSync(prompt,message,{mode:0o600,flag:'wx'});
    const args=[script,'--session',recipient.id,'--prompt-file',prompt,'--raw','--no-wait','--outcome',outcome];
    if(recipient.kind==='codex')args.push('--codex',...(uuid(recipient.id)?['--mid-turn','--exact']:['--auto']));
    else if(uuid(recipient.id))args.push('--exact');
    let failed=false;try{await execute('python3',args,{env,timeout:30000,maxBuffer:1024*1024});}catch{failed=true;}
    let result;try{result=read(outcome);}catch{}
    if(result?.version===1&&result.kind==='accepted')return {status:'delivered',code:'ASK_ACCEPTED'};
    return {status:'failed',code:result?.version===1&&result.kind==='not-delivered'?'ASK_DELIVERY_FAILED':failed?'ASK_DELIVERY_FAILED':'ASK_ACCEPTANCE_UNKNOWN'};
  }finally{fs.rmSync(dir,{recursive:true,force:true});}
}
// A plain sign-in also ends when the agent must review it or nobody answered; a controlled one ends at these three.
const ended=s=>['completed','cancelled','attention-required'].includes(s.status)||s.method==='plain-chrome'&&['needs-agent-review','no-answer'].includes(s.status);
export async function notifyHandoff(stateFile,generation,{send=sendNotification,...dependencies}={}){
  try{
    const state=await stateLocked(stateFile,()=>{
      const s=read(stateFile);
      if(s.generation!==generation||!ended(s)||s.notification&&s.notification.status!=='pending')return null;
      s.notification=s.notify?{status:'sending',attemptedAt:new Date().toISOString(),pid:process.pid,start:processStart(process.pid)}:{status:'skipped',code:'NO_OPENER'};
      atomicJSON(stateFile,s);return s;
    });
    if(!state||!state.notify)return state?.notification;
    let result;try{result=await send(state.notify,notificationMessage(state),stateFile,dependencies);}catch(e){result={status:'failed',code:e.code==='ASK_MISSING'?'ASK_MISSING':'ASK_DELIVERY_FAILED'};}
    const delivered=result?.status==='delivered';
    const code=delivered?'ASK_ACCEPTED':['ASK_MISSING','ASK_DELIVERY_FAILED','ASK_ACCEPTANCE_UNKNOWN'].includes(result?.code)?result.code:'ASK_DELIVERY_FAILED';
    return await stateLocked(stateFile,()=>{
      const current=read(stateFile);if(current.generation!==generation)return null;
      current.notification={...current.notification,status:delivered?'delivered':'failed',code,finishedAt:new Date().toISOString()};atomicJSON(stateFile,current);return current.notification;
    });
  }catch{return {status:'failed',code:'NOTIFICATION_STATE_FAILED'};}
}
export async function scheduleNotification(stateFile,generation,{start=worker}={}){
  try{
    const state=read(stateFile);if(state.generation!==generation||state.notification&&state.notification.status!=='pending')return;
    if(!state.notify)return notifyHandoff(stateFile,generation);
    await start('sign-in-notice',stateFile,generation);
  }catch{
    try{await stateLocked(stateFile,()=>{const state=read(stateFile);if(state.generation===generation&&(!state.notification||state.notification.status==='pending')){state.notification={status:'failed',code:'NOTIFICATION_KEEPER_FAILED'};atomicJSON(stateFile,state);}});}catch{}
  }
}
