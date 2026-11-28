import fs from 'node:fs';
import {insist,local} from '../lib/core.mjs';
import {setupChoices} from './rulings.mjs';
import {setupInterview,scopeDenied} from './contract.mjs';
export const help="  google explain\n  google opt-in ACCOUNT (human terminal; can be added after setup)\n  google project ACCOUNT --project OWN_PROJECT [--client-file PRIVATE_DOWNLOAD] (human)\n  google console ACCOUNT --step project|api|consent|desktop|production|iam [--api API]\n    [--field ACCESSIBLE_NAME --value TEXT | --click ACCESSIBLE_NAME]\n  google connect ACCOUNT --service WORD --api API --scope EXACT_SCOPE [--replace-scope OLD_SCOPE] (human)\n  google check ACCOUNT --service WORD\n  google read ACCOUNT --service WORD -- RESOURCE... get|list [--params JSON]\n  grant ACCOUNT ... --via google grants API actions, separately from browser actions.\n  google change ACCOUNT [--email EMAIL | --client-file PRIVATE_DOWNLOAD | --block admin|unknown|clear]\n  google revoke ACCOUNT [--service WORD [--scope SCOPE | --action ACTION --resource EXACT_RESOURCE]]\n  google sync ACCOUNT (controller: copy nonsecret metadata from its proven holder)\n  google console ACCOUNT --finish (human: complete handoff)\n  revoke ACCOUNT --site SITE --action ACTION --resource EXACT_RESOURCE [--via google] (human)\n";
export const setupOptions=['google'];
export function definition(cmd,args){return cmd==='google'?[args[0]==='explain'?1:2,['service','api','scope','replace-scope','project','client-file','step','field','value','click','expect','email','block','action','resource','finish']]:undefined;}
export const takesRest=cmd=>cmd==='google';
export function parsed(cmd,values,options,rest){
  if(cmd==='google'){
    const allowedRoutes={explain:[], 'opt-in':[],project:['project','client-file'],console:['step','api','field','value','click','expect','finish'],connect:['service','api','scope','replace-scope'],check:['service','expect'],read:['service','expect'],change:['email','client-file','block'],revoke:['service','scope','action','resource'],metadata:[],sync:[]};
    insist(Object.hasOwn(allowedRoutes,values[0])&&Object.keys(options).every(k=>allowedRoutes[values[0]].includes(k))&&(!rest.length||values[0]==='read'),'USAGE','Unknown Google route or option');
  }
 return cmd==='google'?{name:values[1],route:values[0]}:{name:values[0]};
}
export async function setup(file,o,human){
 const {load}=await import('../lib/accounts.mjs');

      const r=fs.existsSync(file)?load(file).rulings:{};
      if(!r['setup.sites']||r['setup.sites'].value==='ask'||!r['setup.google']){
        // The person's answers given in chat, passed as flags, are saved like terminal answers.
        if(!process.stdin.isTTY&&o.sites&&o.google){const interview=await setupChoices(file,{sites:o.sites,google:o.google});if(!interview.complete)return interview;const layer=await import('../lib/setup.mjs');return {...await layer.setup(file,o['accounts-from']),interview};}
        if(!process.stdin.isTTY){const value=r['setup.sites']?.value,interview=setupInterview({...o,sites:Array.isArray(value)?value.join(',')||'none':value==='ask'?undefined:o.sites});return {...interview,complete:false,saved:false,requiresHuman:true,humanEntrance:'Ask the person each question in chat, then pass their answers as --sites and --google.'};}
      }
      const interview=r['setup.sites']&&r['setup.sites'].value!=='ask'&&r['setup.google']?{complete:true,sites:r['setup.sites'].value,google:r['setup.google'].value,saved:true}:await human(ask=>setupChoices(file,{ask,...o}));if(!interview.complete)return interview;const layer=await import('../lib/setup.mjs');return {...await layer.setup(file,o['accounts-from']),interview};

}
export const early=(cmd,route)=>cmd==='google'&&route==='explain';
export async function explain(){return (await import('./workspace.mjs')).explanation;}
export const handles=cmd=>cmd==='google';
export async function dispatch({cmd,file,name,route,options:o,rest,data,a},human){
  if(cmd==='google'){
    const g=await import('./workspace.mjs');
    const expected=g.googleContract(name,a);
    insist(!o.expect||/^[a-f0-9]{64}$/.test(o.expect)&&o.expect===expected,'GOOGLE_REMOTE_CONTRACT','Controller and holder disagree about the Google account, project or scopes; no operation was performed');
    const reply=result=>o.expect?{googleContract:expected,result}:result;
    if(route==='opt-in')return human(ask=>g.optIn(file,name,{ask}));
    if(route==='project')return human(ask=>g.configureProject(file,name,a,{project:o.project,clientFile:o['client-file'],ask}));
    if(route==='metadata')return g.googleMetadata(file,name,a);
    if(route==='sync')return g.syncGoogle(file,name,a);
    if(route==='console'&&o.finish)return human(async()=>{insist(local(a.machine),'HUMAN_STEP_ON_HOLDER','Finish on the holder');return (await import('../lib/human-lease.mjs')).finishHuman(file,name,a);});
    if(route==='console')return reply(await g.consoleStep(file,name,a,o));
    if(route==='connect')return human(ask=>g.connect(file,name,a,o,{ask}));
    if(['check','read'].includes(route)){const operation=ask=>route==='check'?g.checkGoogle(file,name,a,o.service,{ask}):g.readGoogle(file,name,a,o.service,rest,{ask});const asks=['setup.google',`service.${name}.${o.service}`,`scope.${name}.${o.service}`].some(k=>data.rulings[k]?.value==='ask'||!data.rulings[k]&&!k.startsWith('scope.'));return reply(await (asks?human(operation):operation()));}
    if(route==='change')return human(ask=>g.changeGoogle(file,name,o,{ask}));
    if(route==='revoke')return human(()=>g.revokeGoogle(file,name,o));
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
export function beforeBridge(cmd,route,o){if(cmd==='google'&&(route==='connect'||o.finish))insist(process.stdin.isTTY&&process.stdout.isTTY,'HUMAN_TERMINAL_REQUIRED','Google consent and private handoff completion belong to the person');}
export const purpose=(cmd,route)=>cmd==='google'?`google-${route}`:cmd;
export const holderRulings=['email','blocked','service','scope'];
