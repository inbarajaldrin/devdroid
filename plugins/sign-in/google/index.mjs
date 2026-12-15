import consoleSteps from './console-steps.json' with {type:'json'};
import * as cli from './cli.mjs';
import fs from 'node:fs';
import {insist,read,sessionState} from '../lib/core.mjs';
import {validateGoogle,googleService,validateRulings} from './contract.mjs';
import * as identity from './identity.mjs';
import {setupChoices,upgradeRulings} from './rulings.mjs';

export default {
 cli,
 mutationCheck:()=>import('./mutation-check.mjs'),
 async doctor(examine,root){await examine('google-workspace',async()=>(await import('./workspace.mjs')).doctorGoogle(root));},
 identities:{google:identity},
 // A login on a Google origin proves its account by the email on Google's own account page.
 newIdentity:origin=>identity.googleOrigin(origin)?{kind:'google',url:identity.ACCOUNT_PAGE,expected:{}}:null,
 // Re-recording a generic Google login records the Google email instead, without another sign-in.
 enrollmentIdentity(a,key){
   const i=a.sites[key]?.identity;
   if(i?.kind!=='generic'||!identity.googleOrigin(i.url))return i;
   return {kind:'google',url:identity.ACCOUNT_PAGE,expected:a.google?.expectedEmail?{name:a.google.expectedEmail}:{}};
 },
 accountFields:['google'],
 validateRulings,setupChoices,upgradeRulings,
 finishHuman:async(...args)=>(await import('./handoff.mjs')).finishHuman(...args),
 validateAccounts(accounts){
  const projects=new Map(),people=new Map(),googleEmails=new Set();
  for(const a of Object.values(accounts)){
    if(a.google){
      const g=a.google;validateGoogle(g);
      const emailKey=g.expectedEmail.toLowerCase();insist(!googleEmails.has(emailKey),'GOOGLE_CONFLICT','This email has multiple registered holders; the person must choose one before use');googleEmails.add(emailKey);
      if(g.project){insist(!people.has(g.person)||people.get(g.person)===g.project,'GOOGLE_CONFLICT','One project per person');insist(!projects.has(g.project)||projects.get(g.project)===g.person,'GOOGLE_CONFLICT','Project belongs to another person');people.set(g.person,g.project);projects.set(g.project,g.person);}
    }

  }
 },
 hasAuthorization:a=>!!a.google,
 hasService:(a,via,site)=>via==='google'&&Object.hasOwn(a.google?.services||{},site),
 service(a,via,site){insist(via==='google','USAGE','Unknown access route');return googleService(a,site);},
 serviceReady:s=>!!s.connectedAt,
 beforeSplit(a,keep){insist(!a.google||a.sites[keep].identity?.kind==='google','GOOGLE_SPLIT_KEEP','Keep the Google site on this profile to preserve its Google Workspace configuration');},
 get privateStatus(){return new Map([[identity.consoleAudience,v=>v&&Object.keys(v).join(',')==='section'&&typeof v.section==='string'&&v.section.length<=700],[identity.consoleClients,identity.validClients],[identity.consolePersonalLocation,identity.validPersonalLocation],[identity.consolePersonal,identity.validPersonal],[identity.consoleOutcome,['ready',...new Set(Object.values(consoleSteps).flatMap(s=>(s.outcomes||[]).map(o=>o.id)))]],[identity.consoleTestUsers,v=>Array.isArray(v)&&v.length<=100&&v.every(s=>typeof s==='string'&&/^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(s))],[identity.consoleAgreement,identity.validAgreement],[identity.consoleWizardStage,['app','audience','contact','finish','unknown']],[identity.consoleLegal,['ready','terms-required']],[identity.oauthOutcome,['pending','admin_policy_enforced','org_internal','test_user_required']]]);},
 privateLocation(account,result){try{
    const u=new URL(result),known=Object.values(consoleSteps).some(s=>s.paths?.includes(u.pathname)||s.detailPathPattern&&new RegExp(s.detailPathPattern).test(u.pathname))||/^\/apis\/(?:library\/[a-z][a-z0-9-]*\.googleapis\.com|api\/[a-z][a-z0-9-]*\.googleapis\.com\/overview)$/.test(u.pathname);
    const domain=u.origin===consoleSteps.domain.origin&&consoleSteps.domain.paths.includes(u.pathname);
    return ((u.origin==='https://console.cloud.google.com'||domain)&&known&&!u.hash&&!u.username&&!u.password&&[...u.searchParams].every(([k,v])=>k==='project'&&!domain&&v===account.google?.project||k==='authuser'&&(v===account.google?.expectedEmail||v==='0')||k==='pli'&&v==='1'||domain&&k===consoleSteps.domain.resourceParam&&new URL(v).protocol==='https:'&&!new URL(v).username&&!new URL(v).password&&!new URL(v).search&&!new URL(v).hash));

 }catch{return false;}},
 async afterBridge({name,a,purpose,dependencies:d,pinHandoff}){
    if(purpose==='google-console'){
      const page=sessionState(a,`google-console-${name}`,d.root);
      if(page.handoffFile&&fs.existsSync(page.handoffFile)){const handoff=read(page.handoffFile);await pinHandoff(a,page.handoffFile,handoff.generation,'human Google setup',d);}
    }
 },
};
