// Browser ownership and site grants are independent of employer authentication.
import {insist,local,remote} from './core.mjs';
import {load,accountAt,siteAt,drivable} from './accounts.mjs';
import {ownerAccess} from './daemon.mjs';
import {verify} from './sign-in.mjs';
import {grantedAt} from '../browser/adapter-runner.mjs';

export const needsAccountEvidence=s=>s.identity?.kind!=='generic'||!!s.identity?.recordedAt||
  !!s.identity?.signInCookies?.length||!!s.identity?.checkUrl||!!s.identity?.expected?.marker;

export async function browserContext(file,name,a,site,{url,action='read',prove=verify,guard=ownerAccess}={}){
  drivable(a);const [key,s]=siteAt(a,site);
  insist(['read','fill','upload'].includes(action),'CONTEXT_ACTION','Choose read, fill or upload; a grant never authorizes final submission');
  let here;try{here=new URL(url||s.identity?.url||s.signInUrl);}catch{}
  const origin=new URL(s.identity?.url||s.signInUrl).origin;
  insist(here?.protocol==='https:'&&!here.username&&!here.password&&here.origin===origin,'CONTEXT_ORIGIN','The operation must stay on the registered site origin');
  // Query/fragment values are not needed to prove browser ownership or path grants.
  const resource=here.origin+here.pathname;
  if(!local(a.machine)){
    const proof=await remote(a,['context',name,'--site',key,'--url',resource,'--action',action]);
    insist(proof?.account===name&&proof.site===key&&proof.status==='browser-context'&&proof.origin===origin&&
      proof.resource===resource&&proof.action===action&&typeof proof.contextId==='string'&&proof.contextId&&
      (action==='read'||proof.granted===true),'CONTEXT_UNVERIFIED','The holder did not prove the requested browser context');
    return proof;
  }
  await guard(a.machine);
  const proof=await prove(file,name,a);
  insist(proof?.verified===true&&proof.name===a.bridge.name&&proof.port===a.bridge.port&&
    typeof proof.contextId==='string'&&proof.contextId,'BRIDGE_UNVERIFIED','The configured browser context is not proven');
  // Re-read after asynchronous verification: a revoked grant cannot become a receipt.
  const current=accountAt(load(file),name);drivable(current);
  insist(current.machine.id===a.machine.id&&current.bridge.port===a.bridge.port&&current.bridge.name===a.bridge.name&&
    current.bridge.profileDir===a.bridge.profileDir&&JSON.stringify(siteAt(current,key)[1])===JSON.stringify(s),
    'CONTEXT_CHANGED','The account or site changed while proving browser ownership');
  const granted=action==='read'||grantedAt(current.permissions,key,resource,action);
  insist(granted,'GRANT_REQUIRED','Changing this public or signed-in page needs the person’s site grant');
  return {account:name,site:key,status:'browser-context',contextId:proof.contextId,origin,resource,action,
    granted:action!=='read',authentication:'not-asserted'};
}
