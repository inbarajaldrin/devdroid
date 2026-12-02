import fs from 'node:fs';
import path from 'node:path';
import {HOME,read,locked,atomicJSON,insist,sessionState,setSessionState} from '../lib/core.mjs';
import {load,canonical} from '../lib/accounts.mjs';
import {stateLocked,bridgeOperation} from '../lib/sign-in.mjs';
export async function finishHuman(file,name,a,root=HOME){
 file=canonical(file);root=canonical(root);const session=`google-console-${name}`,owner={machine:a.machine.id,port:a.bridge.port,profile:a.bridge.profileDir};
 return stateLocked(bridgeOperation(a),()=>locked(file,async()=>{
  const current=load(file).accounts[name];insist(current&&JSON.stringify({machine:current.machine.id,port:current.bridge.port,profile:current.bridge.profileDir})===JSON.stringify(owner),'HANDOFF_OWNER','The account holder changed; the handoff was left open');
  const s=sessionState(a,session,root);insist(s.sourceFile===file&&s.sourceAccount===name&&(s.humanActive||s.pendingAction||s.handoffFile),'HANDOFF_OWNER','Only the original account source can finish this Console handoff');
  if(s.handoffFile){const handoffFile=canonical(s.handoffFile);insist(handoffFile.startsWith(path.join(root,'human-leases')+path.sep),'HANDOFF_OWNER','Invalid lease source');await stateLocked(handoffFile,()=>{const state=read(handoffFile);insist(canonical(state.file)===file&&state.name===name&&state.session===session&&JSON.stringify(state.owner)===JSON.stringify(owner),'HANDOFF_OWNER','This human lease belongs to another account source');atomicJSON(handoffFile,{...state,status:'completed'});});}
  setSessionState(a,session,{pendingAction:null,humanActive:false},root);return {finished:true};
 }));
}
