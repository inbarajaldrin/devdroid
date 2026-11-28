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
 get privateStatus(){return new Map([[identity.consoleAgreement,identity.validAgreement],[identity.consoleWizardStage,['app','audience','contact','finish','unknown']],[identity.consoleLegal,['ready','terms-required']],[identity.oauthOutcome,['pending','admin_policy_enforced','org_internal']]]);},
 privateLocation(account,result){try{
    const u=new URL(result),known=/^\/(?:auth\/(?:clients(?:\/create)?|overview(?:\/create)?|audience)|apis\/(?:library\/[a-z][a-z0-9-]*\.googleapis\.com|api\/[a-z][a-z0-9-]*\.googleapis\.com\/overview)|iam-admin\/iam|projectcreate)$/.test(u.pathname);
    return (u.origin==='https://console.cloud.google.com'&&known&&!u.hash&&!u.username&&!u.password&&[...u.searchParams].every(([k,v])=>k==='project'&&v===account.google?.project||k==='authuser'&&(v===account.google?.expectedEmail||v==='0')||k==='pli'&&v==='1'));

 }catch{return false;}},
 async afterBridge({name,a,purpose,dependencies:d,pinHandoff}){
    if(purpose==='google-console'){
      const page=sessionState(a,`google-console-${name}`,d.root);
      if(page.handoffFile&&fs.existsSync(page.handoffFile)){const handoff=read(page.handoffFile);await pinHandoff(a,page.handoffFile,handoff.generation,'human Google setup',d);}
    }
 },
};
