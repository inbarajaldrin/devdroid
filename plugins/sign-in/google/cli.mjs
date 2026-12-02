import {canAskOnScreen,promptOnScreen} from '../lib/approval.mjs';
import {insist,local,Refusal} from '../lib/core.mjs';
import {setupChoices} from './rulings.mjs';
import {scopeDenied} from './contract.mjs';
export const help="  google explain\n  google opt-in ACCOUNT (on-screen approval; can be added after setup)\n  google project ACCOUNT [--project OWN_PROJECT] [--client-file PRIVATE_DOWNLOAD] [--audience testing|production|personal] (on-screen approval; omitted project is read privately from the client download)\n  google console ACCOUNT --step project|api|consent|desktop|production|testusers|iam|branding|domain|personal|projects|clients [--api API]\n    [--field ACCESSIBLE_NAME --value TEXT | --click ACCESSIBLE_NAME]\n  google connect ACCOUNT --service WORD --api API --scope EXACT_SCOPE [--replace-scope OLD_SCOPE] (on-screen approval)\n  google website ACCOUNT [--github OWNER/OWNER.github.io | --url HTTPS_HOME --to DIRECTORY_OR_HOST:PATH] [--app-name NAME --contact EMAIL --scope EXACT_SCOPES] [--phase authorize|preview|publish|check|apply] [--verification-file PRIVATE_FILE]\n  google check ACCOUNT --service WORD\n  google call ACCOUNT --service WORD [--action ACTION --resource EXACT_RESOURCE] [--input-file PRIVATE_JSON] [-- RESOURCE... METHOD OPTIONS | +HELPER OPTIONS]\n  google read ACCOUNT --service WORD -- RESOURCE... get|list [--params JSON]\n  grant ACCOUNT ... --via google grants API actions, separately from browser actions.\n  google change ACCOUNT [--email EMAIL | --client-file PRIVATE_DOWNLOAD | --block admin|unknown|clear]\n  google revoke ACCOUNT [--service WORD [--scope SCOPE | --action ACTION --resource EXACT_RESOURCE]]\n  google sync ACCOUNT (controller: copy nonsecret metadata from its proven holder)\n  google console ACCOUNT --finish (on-screen approval: complete handoff)\n  revoke ACCOUNT --site SITE --action ACTION --resource EXACT_RESOURCE [--via google] (on-screen approval)\n";
export const setupOptions=['google'];
export function definition(cmd,args){return cmd==='google'?[args[0]==='explain'?1:2,['service','api','scope','replace-scope','project','client-file','audience','app-name','contact','github','url','to','authorized-domain','verification-file','phase','step','field','value','click','expect','email','block','action','resource','finish','input-file','read-only']]:undefined;}
export const takesRest=cmd=>cmd==='google';
export function parsed(cmd,values,options,rest){
  if(cmd==='google'){
    const allowedRoutes={explain:[], 'opt-in':[],project:['project','client-file','audience'],website:['app-name','contact','scope','github','url','to','authorized-domain','verification-file','phase'],console:['step','api','field','value','click','expect','finish'],connect:['service','api','scope','replace-scope'],check:['service','expect'],read:['service','expect'],call:['service','expect','action','resource','input-file','read-only'],change:['email','client-file','block'],revoke:['service','scope','action','resource'],metadata:[],sync:[]};
    insist(Object.hasOwn(allowedRoutes,values[0])&&Object.keys(options).every(k=>allowedRoutes[values[0]].includes(k))&&(!rest.length||['read','call'].includes(values[0])),'USAGE','Unknown Google route or option');
  }
 return cmd==='google'?{name:values[1],route:values[0]}:{name:values[0]};
}
export async function setup(file,o,human){
  // A pop-up is needed only for a choice not saved yet: a machine with no screen sets up from its saved choices.
  const interview=await setupChoices(file,{ask:message=>human(ask=>ask(message,{value:/yes\/no\/ask/.test(message)?o.google||'no':o.sites||'none'}))});
  if(!interview.complete)return interview;
  return {...await (await import('../lib/setup.mjs')).setup(file,o['accounts-from']),interview};
}
export const early=(cmd,route)=>cmd==='google'&&route==='explain';
export async function explain(){return (await import('./workspace.mjs')).explanation;}
export const handles=cmd=>cmd==='google';
export async function dispatch({cmd,file,name,route,options:o,rest,data,a}){
  const human=async work=>{
    insist(local(a.machine),'HUMAN_STEP_ON_HOLDER','Answer the approval window on the login holder');
    canAskOnScreen();
    return work(async (message, options={})=>{
      const fact=/Which Google email|one-word name/.test(message);
      const answer=await promptOnScreen('Sign-in: Google Workspace',`${message}\n\nAccount: ${a.google?.expectedEmail||name}\nProject: ${a.google?.project||o.project||'not yet chosen'}`,{value:fact?'':/Answer yes, no, or ask/.test(message)?'yes':undefined,...options});
      if(!answer.allowed)throw new Refusal(answer.timeout?'GOOGLE_APPROVAL_UNANSWERED':'GOOGLE_APPROVAL_REQUIRED',answer.timeout?'The approval window timed out; ask again. Nothing was committed':'The person cancelled the approval window; no pending action was committed');
      return options.fields&&answer.fields?options.fields.map(f=>answer.fields[f.label]):answer.value;
    });
  };
  if(cmd==='google'){
    const g=await import('./workspace.mjs');
    const expected=g.googleContract(name,a);
    insist(!o.expect||/^[a-f0-9]{64}$/.test(o.expect)&&o.expect===expected,'GOOGLE_REMOTE_CONTRACT','Controller and holder disagree about the Google account, project or scopes; no operation was performed');
    const reply=result=>o.expect?{googleContract:expected,result}:result;
    if(route==='opt-in')return human(ask=>g.optIn(file,name,{ask}));
    if(route==='project')return human(async ask=>{
      const before=JSON.stringify((await import('../lib/accounts.mjs')).load(file));let audience=o.audience||a.google?.audience?.mode||(a.google?.productionConfirmedAt?'production':'testing');
      insist(['testing','production','personal'].includes(audience),'GOOGLE_AUDIENCE','Choose testing, production or personal');
      const proposed=o.project||(o['client-file']?g.clientProject(o['client-file']):a.google?.project);
      const importing=o['client-file']?` and install its private Desktop client, with the ${audience} audience confirmed${audience==='testing'?' and your proven account saved as a test user':''}`:'';
      const replacing=a.google?.project&&a.google.project!==proposed?` This replaces the unused record ${a.google.project} with the Personal setup project; no Cloud project is deleted.`:'';
      const answer=await ask(`Record this as your own Google Cloud project${importing}?${replacing} ${o['client-file']?'Project ID | Audience (testing, production or personal)':'Project ID'}`,{value:o['client-file']?`${proposed} | ${audience}`:proposed,fields:[{label:'Project ID',value:proposed||''},...(o['client-file']?[{label:'Audience (testing, production or personal)',value:audience}]:[])]});
      let project=Array.isArray(answer)?answer[0]:answer;if(o['client-file']){const parts=Array.isArray(answer)?answer:answer.split(' | ');insist(parts.length===2&&['testing','production','personal'].includes(parts[1]),'GOOGLE_AUDIENCE','Keep the project ID and actual audience separated by |');[project,audience]=parts;}
      insist(JSON.stringify((await import('../lib/accounts.mjs')).load(file))===before,'GOOGLE_ACCOUNT_CHANGED','Account or saved choices changed while the window was open');
      return g.configureProject(file,name,a,{project,clientFile:o['client-file'],audience,ask:async()=> 'yes'});
    });
    if(route==='website')return (await import('./website.mjs')).website(file,name,o);
    if(route==='metadata')return g.googleMetadata(file,name,a);
    if(route==='sync')return g.syncGoogle(file,name,a);
    if(route==='console'&&o.finish)return human(async ask=>{await ask('Finish this Console handoff after your review? Only you accept Google Terms of Service, a legal agreement in your name, and Google OAuth consent in the browser.');return (await import('../lib/human-lease.mjs')).finishHuman(file,name,a);});
    if(route==='console')return reply(await g.consoleStep(file,name,a,o));
    if(route==='connect')return human(ask=>g.connect(file,name,a,o,{ask}));
    if(route==='call'){
      insist(!o['input-file']||!rest.length,'USAGE','Choose trailing arguments or --input-file');
      const privateInput=!!o['input-file'];
      // Inline discovery params remain useful for public identifiers and queries.
      // Bodies and helper inputs with options enter through a private file.
      insist(privateInput||!rest.some(v=>v==='--json'||v.startsWith('--json='))&&(!rest[0]?.startsWith('+')||rest.length===1),'GOOGLE_PRIVATE_INPUT_REQUIRED','Use --input-file with a private UTF-8 JSON array for bodies and helper options');
      const args=privateInput?(o['input-file']==='-'?await g.callStream():g.callInput(o['input-file'])):rest;
      const operation=ask=>g.callGoogle(file,name,a,o.service,args,{action:o.action,resource:o.resource,privateInput,readOnly:!!o['read-only']},{ask});
      const asks=local(a.machine)&&['setup.google',`service.${name}.${o.service}`,`scope.${name}.${o.service}`].some(k=>data.rulings[k]?.value==='ask'||!data.rulings[k]&&!k.startsWith('scope.'));
      return reply(await (asks?human(operation):operation()));
    }
    if(['check','read'].includes(route)){const operation=ask=>route==='check'?g.checkGoogle(file,name,a,o.service,{ask}):g.readGoogle(file,name,a,o.service,rest,{ask});const asks=['setup.google',`service.${name}.${o.service}`,`scope.${name}.${o.service}`].some(k=>data.rulings[k]?.value==='ask'||!data.rulings[k]&&!k.startsWith('scope.'));return reply(await (asks?human(operation):operation()));}
    if(route==='change')return human(async ask=>{
      const key=o.email?'email':o.block?'block':'client-file';
      const value=await ask(`Change this Google login's ${key}?`,{value:o[key]});
      return g.changeGoogle(file,name,{[key]:value},{ask});
    });
    if(route==='revoke')return human(async ask=>{await ask(`Revoke Google access: ${JSON.stringify(o)}?`);return g.revokeGoogle(file,name,o);});
  }

}
export const list=a=>((a.google?{google:{person:a.google.person,identity:a.google.expectedEmail,project:a.google.project,services:a.google.services}}:{}));
export const via=via=>via==='google';
export async function prove(file,name,a,site){return (await import('./workspace.mjs')).checkGoogle(file,name,a,site);}
export function permission({file,name,a,data,options:o},localOnly){
    if(o.via==='google'&&data.rulings['setup.google']?.value==='no')return {account:name,allowed:false,needsUserOK:true,ask:false,reason:'google-control-declined',advisory:true};

 if(localOnly){
    if(o.via==='google'){const rule=data.rulings[`service.${name}.${o.site}`],scopes=data.rulings[`scope.${name}.${o.site}`],blocked=data.rulings[`blocked.${name}`]?.value;const denied=rule?.value==='no'||['admin','unknown'].includes(blocked)||scopeDenied(scopes,a.google?.services[o.site]?.scopes||[]);if(denied)return {account:name,allowed:false,needsUserOK:true,ask:false,reason:'google-service-disabled',advisory:true};if(rule?.value==='ask'||data.rulings['setup.google']?.value==='ask'||scopes?.value==='ask'||!rule)return {account:name,allowed:false,needsUserOK:true,ask:true,reason:'google-human-choice-required',advisory:true};}

 }
}
export const managed=(cmd,route)=>cmd==='google'&&['console','connect'].includes(route);
export function beforeBridge(cmd,route,o){if(cmd==='google'&&(route==='connect'||o.finish||o.click))canAskOnScreen();}
export const purpose=(cmd,route)=>cmd==='google'?`google-${route}`:cmd;
export const holderRulings=['email','blocked','service','scope','console'];
