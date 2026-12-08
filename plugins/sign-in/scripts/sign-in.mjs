#!/usr/bin/env node
import { realpathSync } from 'node:fs';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {canAskOnScreen,promptOnScreen} from '../lib/approval.mjs';
import { insist, Refusal, read, local, machineId, atomicJSON, locked, safeMessage,processStart,assertReadable } from '../lib/core.mjs';
import { load, validate, accountsPath, accountAt, siteAt, permission, create, grant,addSite,splitAccount,drivable } from '../lib/accounts.mjs';
import { check, open, bridge, window, propose, drive, finish, launch, signInFile,handoffOwner,enroll,readCommand,cancelHandoff,agentLook } from '../lib/sign-in.mjs';
import {notificationRequest,validateNotificationRequest} from '../lib/notifications.mjs';
import {withBridge} from '../lib/bridge-lifecycle.mjs';
import {browserContext,needsAccountEvidence} from '../lib/browser-context.mjs';
import {identityAssurance,confirmedMarker} from '../browser/identity.mjs';
import { migrate } from '../lib/migrate.mjs';
import { readMarker } from '../lib/carry.mjs';
import extension from '../extensions.mjs';
const siteCLI=extension.cli;
import {remember} from '../lib/rulings.mjs';
export const HELP=`sign-in [--accounts FILE] [--on-holder EXPECTED_ID] COMMAND
  machine
  migrate --registry FILE [--identities FILE] [--sites-from FILE] [--login LOGIN] (--login imports that one bridge into an existing accounts file)
  list | overview | bridge-up-all
  review-needed (logins without learned cookies, a site account check or a confirmed check URL; opens no browser)
  check|observe|finish|open|sign-in-status|cancel-sign-in ACCOUNT [--site SITE]
    open: [--device laptop|phone] [--approve] [--inspect-only] [--notify NAME_OR_ID] [--controlled] [--agent-machine STABLE_ID]
    open: sign in through plain Chrome on the login's profile; --controlled explicitly watches in the controlled browser
  display LOGIN [--site SITE] (holder display diagnostics for the verified browser context; never opens Chrome)
  context ACCOUNT --site SITE --url HTTPS_URL [--action read|fill|upload] (owned browser and site grant; no employer sign-in claim)
  bridge|show|wake|bridge-down ACCOUNT
    show: [--session TASK] (give one agent task's page its own window, for a step only the person may take)
  drive LOGIN [--site SITE] -- browser --session TASK COMMAND ...
  run LOGIN [--site SITE] [--session TASK] -- SITE COMMAND args ...
  site-skill LOGIN [--site SITE] [--harness claude|codex] (offer your own thin skill in an approval window; a saved no stays quiet)
  download LOGIN --session TASK --click TARGET --to PATH|HOST:PATH [--pick FROM=TO,...] [--set KEY=VALUE,...]
  download LOGIN --adapter SITE [--click TARGET] --to PATH|HOST:PATH
    (a file the page offers goes straight to an owner-only file (600), never through the agent; only field names come back)
  create ACCOUNT --from ACCOUNT_JSON
  add-site [LOGIN] --site SITE --origin HTTPS_ORIGIN
  remove LOGIN (permanently delete this login after confirmation on its holder's screen)
  split ACCOUNT --keep SITE [--names JSON_FILE]
  cookies LOGIN --to PATH|HOST:PATH [--site SITE] (the login's site cookies as a Netscape file only the owner can read, for a tool such as yt-dlp; allowed once per login and place in a window)
  carry LOGIN [--to SSH_ALIAS] (bring a Chrome for Testing login's sign-in into Google Chrome; with --to, copy it to another of the owner's machines: asked in an approval window unless the owner runs it)
    carry: [--source-browser ABSOLUTE_CFT_EXECUTABLE] [--offline] (local only: an imported profile names the Chrome for Testing that can read it; --offline visits no website and leaves its sign-in checks unverified)
  grant ACCOUNT --site SITE --action ACTION --resource EXACT_RESOURCE [--why TEXT] (asked by an agent: an approval window on the person's screen)
  ask LOGIN [--site SITE] --why TEXT [-- browser --session TASK COMMAND ...] (one Allow; an attached changing command runs once, never saved)
  enroll LOGIN [--site SITE] [--session signin-review] [--cookie-names FILE] (confirm the inspected page; cookie names contain only host and name)
  propose ACCOUNT [--site SITE] [--via ROUTE]
  permission ACCOUNT --site SITE --action ACTION [--resource EXACT_RESOURCE] [--via ROUTE]
  setup [--sites WORDS|none|ask] ${siteCLI.setupOptions.map(k=>`[--${k} yes|no|ask]`).join(' ')} [--accounts-from FILE]
    Saves each human answer once before installing. Answers are choices, not grants.
${siteCLI.help}  doctor
  runtime-stop | runtime-start (quiesce owned idle browsers and daemon, or start the installed daemon; no login opens)
  accounts-upgrade
  ruling KEY [--value ANSWER] [--remove] (on-screen approval; yes/no/ask or a fact)
Permissions are advisory rules for agents, not a shell security boundary.
No command enters credentials. Only site-skill writes a new skill after the person's yes. QR-on-the-same-phone is unsupported.`;
// Whether a login came over from Chrome for Testing, or needs one fresh sign-in because it could not.
function carryState(a){if(!local(a.machine))return {};const m=readMarker(a.bridge.profileDir);return m?.signInAgain?{carry:'sign-in-again'}:m?.carried?{carry:'carried'}:{};}
export function parse(argv){
  const args=[...argv];let file,onHolder=false;
  while(['--accounts','--on-holder'].includes(args[0])){if(args.shift()==='--accounts'){insist(!file,'USAGE','Duplicate --accounts');file=args.shift();insist(file&&!file.startsWith('-'),'USAGE','--accounts needs a file');}else{insist(!onHolder,'USAGE','Duplicate --on-holder');onHolder=args.shift();insist(/^[a-f0-9]{64}$/.test(onHolder||''),'USAGE','Expected stable holder ID required');}}
  const cmd=args.shift(),definitions={
    machine:[0,[]],migrate:[0,['registry','identities','sites-from','login']],list:[0,[]],overview:[0,[]],'bridge-up-all':[0,[]],'review-needed':[0,[]],
    display:[1,['site']],check:[1,['site']],observe:[1,['site']],context:[1,['site','url','action']],open:[1,['site','device','approve','inspect-only','notify','plain','controlled','agent-machine']],bridge:[1,[]],window:[1,['site','notify','notification-request']],finish:[1,['site']],
    'sign-in-status':[1,['site']],'cancel-sign-in':[1,['site']],drive:[1,['site','policy']],run:[1,['site','session']],'site-skill':[1,['site','harness']],download:[1,['site','session','adapter','click','to','pick','set']],show:[1,['session']],wake:[1,[]],'bridge-down':[1,[]],
    create:[1,['from']],remove:[1,[]],'add-site':[-1,['site','origin','shared','disposable']],carry:[1,['to','source-browser','offline']],cookies:[1,['site','to']],'carry-in':[1,[]],split:[1,['keep','names']],grant:[1,['site','action','resource','via','why']],ask:[1,['site','why']],revoke:[1,['site','action','resource','via']],enroll:[1,['site','session','cookie-names']],propose:[1,['site','via']],permission:[1,['site','action','resource','via']],setup:[0,['accounts-from','sites',...siteCLI.setupOptions]],doctor:[0,[]],
    'accounts-upgrade':[0,[]],ruling:[1,['value','remove']],
    'runtime-stop':[0,[]],'runtime-start':[0,[]],
  };
  const definition=definitions[cmd]||siteCLI.definition(cmd,args);insist(definition,'USAGE',HELP);const [count,allowed]=definition,values=[],options={};let rest=[];
  while(args.length){const item=args.shift();if(item==='--'){insist(['drive','run','ask'].includes(cmd)||siteCLI.takesRest(cmd),'USAGE','This command does not take trailing arguments');rest=args.splice(0);break;}
    if(item.startsWith('--')){const key=item.slice(2);insist(allowed.includes(key)&&!Object.hasOwn(options,key),'USAGE','Unknown or duplicate option');if(['approve','inspect-only','plain','controlled','remove','finish','shared','offline','disposable'].includes(key))options[key]=true;else{const v=args.shift();insist(v&&!v.startsWith('--'),'USAGE','Option needs a value');options[key]=v;}}
    else values.push(item);
  }
  insist(count===-1?values.length<=1:values.length===count,'USAGE',HELP);
  insist(!(options.plain&&(options.controlled||options['inspect-only'])),'USAGE','Choose plain sign-in or a controlled view');
  const selected=siteCLI.parsed(cmd,values,options,rest);
  return {cmd,file:accountsPath(file),...selected,options,onHolder,rest};
}
async function human(work){
  canAskOnScreen();
  return work(async(message,options={})=>{
    const answer=await promptOnScreen('Sign-in',message,{value:'yes',...options});
    insist(answer.allowed,answer.timeout?'APPROVAL_UNANSWERED':'APPROVAL_DECLINED',answer.timeout?'The approval window timed out; ask again. Nothing was approved':'The person cancelled the approval window; nothing was approved');
    return answer.value;
  });
}
async function dispatch(argv,dependencies={}){
  if(!argv.length||argv.length===1&&argv[0]==='--help')return {usage:HELP};
  const {cmd,file,name,route,options:o,onHolder,rest}=parse(argv);
  insist(!onHolder||machineId()===onHolder,'WRONG_MACHINE','Delegation reached a different platform ID');
  if(cmd==='machine')return {id:machineId(),note:'Stable platform identifier; hostnames are labels only'};
  if(cmd==='runtime-stop'||cmd==='runtime-start')return dependencies.runtimeControl?dependencies.runtimeControl(cmd,file):(await import('../lib/setup.mjs')).controlRuntime(cmd,file);
  if(cmd==='migrate'){insist(o.registry,'USAGE','Supply --registry');return migrate(file,o.registry,{identitiesFile:o.identities,sitesFile:o['sites-from'],login:o.login});}
  if(cmd==='setup'||cmd==='doctor'){
    if(cmd==='setup')return siteCLI.setup(file,o,human);
    return (await import('../lib/setup.mjs')).doctor(file);
  }
  if(siteCLI.early(cmd,route))return siteCLI.explain();
  if(cmd==='accounts-upgrade')return locked(file,()=>{const data=load(file);atomicJSON(file,data);return {upgraded:true,accounts:Object.keys(data.accounts),rulingsSaved:true,profilesMoved:false,needsSplit:Object.entries(data.accounts).filter(([,a])=>Object.keys(a.sites).length>1).map(([account])=>({account,command:`split ${account} --keep SITE`}))};});
  if(cmd==='ruling'&&!o.value&&!o.remove&&fs.existsSync(file)){const records=load(file).rulings;if(Object.hasOwn(records,name))return {ruling:name,record:records[name]};}
  if(cmd==='ruling')return human(async ask=>{
    const parts=name.split('.'),d=fs.existsSync(file)?load(file):null;
    if([...siteCLI.holderRulings,'instructions','grant'].includes(parts[0])&&d?.accounts[parts[1]])insist(local(d.accounts[parts[1]].machine),'HUMAN_STEP_ON_HOLDER','Change this account ruling on its holder, then sync the controller');
    if(o.remove){await ask(`Forget saved ruling ${name}?`,{value:undefined});return locked(file,()=>{const d=load(file);delete d.rulings[name];validate(d);atomicJSON(file,d);return {removed:name};});}
    let value=await ask(`Saved ruling ${name}. Recommendation: allow only what you want; no and ask are saved too.`,{value:o.value??String(d?.rulings[name]?.value??'yes')});
    if(name==='setup.sites')value=value==='ask'?'ask':value==='none'?[]:value.split(',');
    return {ruling:name,record:await remember(file,name,value)};
  });
  if(cmd==='create'){insist(o.from,'USAGE','Supply --from');return create(file,name,read(path.resolve(o.from)));}
  if(cmd==='add-site')return addSite(file,name,o.site,o.origin,{shared:o.shared,disposable:o.disposable});
  if(cmd==='split')return splitAccount(file,name,{keep:o.keep,names:o.names?read(path.resolve(o.names)):{}});
  // The receiving end of carry --to: the carried state arrives on stdin over ssh, never as an argument.
  if(cmd==='carry-in'){const carry=await import('../lib/carry.mjs');return carry.receive(file,name,await carry.readPayload());}
  if(cmd==='review-needed')return (await import('../lib/whoami.mjs')).reviewNeeded(fs.existsSync(file)?load(file):{accounts:{}},dependencies.reviewNeeded);
  const data=load(file);
  if(cmd==='list')return Object.entries(data.accounts).map(([account,a])=>({account,machine:a.machine.id,driveBlocked:!!a.bridge.driveBlocked,primary:a.primary,legacyMultiSite:Object.keys(a.sites).length>1,...(Object.keys(a.sites).length>1?{splitCommand:`split ${account} --keep SITE`}:{}),sites:Object.entries(a.sites).map(([site,s])=>({site,probe:!!s.identity,probeKind:s.identity?.kind||null,...identityAssurance(s.identity),identityRecorded:!!s.identity?.recordedAt,identityEnrolled:s.identity?.kind!=='generic'&&!!s.identity&&Object.keys(s.identity.expected||{}).some(k=>!['authenticated','site'].includes(k)),...(s.identity?.kind==='generic'?{markerEnrolled:!!confirmedMarker(s.identity)}:{})})),...siteCLI.list(a),permissions:a.permissions,...carryState(a)}));
  if(cmd==='overview')return (await import('../browser/ext-bridge.mjs')).command(file,'state');
  if(cmd==='bridge-up-all'){const result=[];for(const [login,a]of Object.entries(data.accounts))if(local(a.machine))result.push(await main(['--accounts',file,'bridge',login]));return result;}
  const a=accountAt(data,name);insist(!onHolder||(local(a.machine)&&machineId()===onHolder),'WRONG_MACHINE','Delegated command reached the wrong stable machine; correct SSH routing');
  if(cmd==='remove'){
    if(!local(a.machine))return (await import('../lib/core.mjs')).remote(a,['remove',name]);
    return (await import('../lib/login-removal.mjs')).removeLogin(file,name,dependencies.remove);
  }
  if(cmd==='site-skill')return (await import('../lib/site-skills.mjs')).makeSiteSkill(file,name,a,o.site,{...dependencies.siteSkill,...(o.harness?{harness:o.harness}:{})});
  if(siteCLI.handles(cmd))return siteCLI.dispatch({cmd,file,name,route,options:o,rest,data,a},human);
  if(cmd==='cookies'){if(!local(a.machine))return (await import('../lib/core.mjs')).remote(a,['cookies',name,...(o.site?['--site',o.site]:[]),'--to',o.to]);return (await import('../lib/export-cookies.mjs')).exportCookies(file,name,a,o);}
  if(cmd==='carry'){
    insist(!o.to||!o['source-browser']&&!o.offline,'USAGE','Use --source-browser and --offline only for a local carry');
    const carry=await import('../lib/carry.mjs');return o.to?carry.carryTo(file,name,a,o.to):carry.carryHere(file,name,a,{sourceBrowser:o['source-browser'],offline:o.offline});
  }
  if(cmd==='check'||cmd==='observe'){
    if(cmd==='check'&&!local(a.machine)){drivable(a);return (await import('../lib/core.mjs')).remote(a,['check',name,'--site',o.site||a.primary]);}
    try{return await check(file,name,a,o.site,{observe:cmd==='observe'});}
    catch(e){if(cmd==='check'&&e.code==='CHECK_URL_UNCLEAR')return agentLook(file,name,a,o.site||a.primary,e);throw e;}
  }
  if(cmd==='open')return open(file,name,a,o.site,o,dependencies);
  if(cmd==='bridge')return bridge(file,name,a);
  if(cmd==='context')return browserContext(file,name,a,o.site,{url:o.url,action:o.action,...dependencies.context});
  if(cmd==='display')return (await import('../lib/display.mjs')).displayDiagnostic(file,name,a,o.site,dependencies.display);
  if(cmd==='window')return window(file,name,a,o.site,{request:o['notification-request']?validateNotificationRequest(JSON.parse(o['notification-request'])):notificationRequest(process.env,o.notify)});
  if(cmd==='finish')return finish(file,name,a,o.site);
  if(cmd==='run')return (await import('../lib/adapters.mjs')).runAdapter(file,name,a,o.site,rest,{taskSession:o.session});
  if(cmd==='download'){if(!local(a.machine))return (await import('../lib/core.mjs')).remote(a,['download',name,...['site','session','adapter','click','to','pick','set'].flatMap(k=>o[k]?['--'+k,o[k]]:[])]);return (await import('../lib/download.mjs')).privateDownload(file,name,a,o);}
  if(cmd==='drive'){insist(!o.policy||o.policy==='private-pages-v1','PAGE_POLICY_MISMATCH','Unsupported private-page policy');const result=await drive(file,name,a,o.site,rest);return o.policy?{pagePolicy:'private-pages-v1',result}:result;}
  // show --session hands one agent task's page to the person (a step only they may take): its tab gets a window of its own.
  if(['show','wake','bridge-down'].includes(cmd)){const session=cmd==='show'?o.session:undefined;if(!local(a.machine))return (await import('../lib/core.mjs')).remote(a,[cmd,name,...(session?['--session',session]:[])]);return launch(file,name,cmd,session);}
  if(cmd==='sign-in-status'||cmd==='cancel-sign-in'){
    if(!local(a.machine))return (await import('../lib/core.mjs')).remote(a,[cmd,name,'--site',o.site||a.primary]);
    const [key]=siteAt(a,o.site),stateFile=signInFile(file,name,a,key),state=read(stateFile);
    insist(JSON.stringify(state.owner)===JSON.stringify(handoffOwner(file,name,a,key)),'HANDOFF_OWNER','State belongs to a different account source');
    if(cmd==='cancel-sign-in')await cancelHandoff(stateFile,state,a);
    const current=read(stateFile),dead=current.status==='waiting-for-user'&&(!current.workerStart||processStart(current.pid)!==current.workerStart);
    return {account:name,site:key,status:dead?'attention-required':current.status,code:dead?'KEEPER_STOPPED':current.code,session:current.session,opener:current.opener||null,notify:current.notify||null,notification:current.notification||null};
  }
  if(cmd==='grant'){
    insist(!o.via,'USAGE','API access is governed by provider consent; grant applies to browser work');
    insist(local(a.machine),'HUMAN_STEP_ON_HOLDER','Run grant on the machine that holds this sign-in');
    // For a site that keeps the sign-in only in the person's tab, a fresh check always looks signed out;
    // then the live sign-in tab is checked instead. A different account showing still refuses.
    const prove=async()=>{
      if(!needsAccountEvidence(siteAt(a,o.site)[1]))return browserContext(file,name,a,o.site);
      try{return await check(file,name,a,o.site);}catch(e){if(!['SIGNED_OUT','IDENTITY_LOADING','MARKER_NOT_ON_PAGE'].includes(e.code))throw e;
        try{return await drive(file,name,a,o.site,['browser','--session','signin','get','title']);}catch(tab){if(['SIGNIN_TAB_UNKNOWN','SIGNIN_TAB_NOT_READY'].includes(tab.code))throw e;throw tab;}}};
    const {approveOnScreen,grantMessage,canAskOnScreen}=await import('../lib/approval.mjs');canAskOnScreen();
    return grant(file,name,{...o,prove,ask:async()=>{const answer=await approveOnScreen('Sign-in permission',grantMessage({name,...o}));if(answer==='allow')return `I allow this in the sign-in approval window (${new Date().toISOString()})`;
      // A decline or an unanswered window answers only this request; nothing is saved, so the agent can ask again later.
      throw new Refusal(answer==='no'?'GRANT_DECLINED':'GRANT_UNANSWERED',answer==='no'?'The person did not allow this; nothing was changed':'Nobody answered the approval window within 10 minutes; nothing was changed');}});
  }
  if(cmd==='ask'){
    insist(typeof o.why==='string'&&o.why.trim(),'USAGE','Say what you are about to do with --why');
    // One question, one answer, nothing saved: the next final step asks again.
    insist(local(a.machine),'HUMAN_STEP_ON_HOLDER','Ask on the machine that holds this sign-in, or ask the person in chat');
    const {approveOnScreen,askMessage}=await import('../lib/approval.mjs');
    if(rest.length){
      const [site,s]=siteAt(a,o.site),command=readCommand(rest,s);
      const approve=async operation=>{
        const message=askMessage({name,why:o.why})+`\n\nSite: ${operation.site}\nPage: ${operation.url}\nCommand: ${JSON.stringify(operation.command)}${operation.script!==undefined?'\nScript:\n'+operation.script:''}`;
        const answer=await (dependencies.approve||approveOnScreen)('Sign-in: approve one operation',message);
        insist(answer==='allow',answer==='no'?'APPROVAL_DECLINED':'APPROVAL_UNANSWERED','This operation was not approved; nothing was changed');
        return true;
      };
      if(!command.change)await approve({site,url:s.identity?.url||s.signInUrl,command:command.slice(5)});
      const result=await drive(file,name,a,o.site,rest,{...dependencies.drive,...(command.change?{approve}:{})});
      return {account:name,allowed:true,saved:false,result};
    }
    const answer=await approveOnScreen('Sign-in: your agent asks first',askMessage({name,why:o.why}));
    return {account:name,allowed:answer==='allow',answer:answer==='allow'?'allowed':answer==='no'?'declined':'unanswered',saved:false};
  }
  if(cmd==='revoke')return human(async ask=>{await ask(`Revoke ${name}/${o.site}, action ${o.action}, resource ${o.resource||'unspecified'}${o.via?' via '+o.via:''}?`,{value:undefined});insist(local(a.machine),'HUMAN_STEP_ON_HOLDER','Revoke on the holder');return (await import('../lib/accounts.mjs')).revokeGrant(file,name,o);});
  if(cmd==='enroll')return enroll(file,name,o.site,{session:o.session,...(o['cookie-names']?{cookieNames:read(path.resolve(o['cookie-names']))}:{})});
  if(cmd==='propose'){insist(!o.via||siteCLI.via(o.via),'USAGE','Unknown access route');const proposals=await import('../lib/sign-in.mjs');if(data.rulings[`instructions.${name}.${o.site||a.primary}`]?.value==='no')return proposals.instructionProposal(name,o.site||a.primary,{},data.rulings);if(o.via){const proof=await siteCLI.prove(file,name,a,o.site);return proposals.instructionProposal(name,o.site,proof,data.rulings);}return propose(file,name,a,o.site);}
  if(cmd==='permission'){
    insist(o.site&&o.action,'USAGE','Supply --site and --action');
    const decision=siteCLI.permission({file,name,a,data,options:o},false);if(decision)return decision;
    if(!local(a.machine)){const proof=await (await import('../lib/core.mjs')).remote(a,['permission',name,...Object.entries(o).flatMap(([k,v])=>['--'+k,v])]);insist(proof?.account===name&&typeof proof.needsUserOK==='boolean'&&proof.advisory===true,'PERMISSION_UNVERIFIED','The holder did not return an account permission decision');return proof;}
    const localDecision=siteCLI.permission({file,name,a,data,options:o},true);if(localDecision)return localDecision;
    return {account:name,...permission(a,o.site,o.action,o.resource,o.via)};
  }
}
export async function main(argv,dependencies={}){
  if(!argv.length||argv.length===1&&argv[0]==='--help')return dispatch(argv,dependencies);
  const parsed=parse(argv),{cmd,file,name,route,options:o,onHolder,rest}=parsed;
  const managed=cmd==='ask'&&rest.length||['check','observe','context','open','window','finish','enroll','drive','run','download','cookies','bridge','show','wake','cancel-sign-in','propose','grant'].includes(cmd)||siteCLI.managed(cmd,route);
  if(!managed)return dispatch(argv,dependencies);
  if(cmd==='open'||cmd==='window')notificationRequest(process.env,o.notify);
  insist(!onHolder||machineId()===onHolder,'WRONG_MACHINE','Delegation reached a different platform ID');
  const a=accountAt(load(file),name);
  if(['grant','propose'].includes(cmd)&&siteCLI.via(o.via))return dispatch(argv);
  if(cmd==='propose'&&load(file).rulings[`instructions.${name}.${o.site||a.primary}`]?.value==='no')return dispatch(argv);
  if(!local(a.machine))return dispatch(argv);
  if(!['bridge','show','wake'].includes(cmd))drivable(a);
  if(['check','observe','context','open','window','finish','enroll','drive','run','download','cancel-sign-in'].includes(cmd))siteAt(a,o.site);
  if(cmd==='cancel-sign-in'){
    const result=await (await import('../lib/plain.mjs')).cancelPlain(file,name,a,o.site);
    if(result)return result;
  }
  if(cmd==='download'&&o.session)assertReadable(a,o.session);
  if(cmd==='run'){
    const adapters=await import('../lib/adapters.mjs'),s=siteAt(a,o.site)[1];
    insist(s.identity,'IDENTITY_UNCONFIGURED','Configure identity before running an adapter');
    adapters.commandFor(await adapters.discover(),rest,s.identity.url);
  }
  if(cmd==='drive'||cmd==='ask'&&rest.length){
    const s=siteAt(a,o.site)[1];insist(s.identity,'IDENTITY_UNCONFIGURED','Configure identity before driving');
    const command=readCommand(rest,s);assertReadable(a,command[2]);
    insist(!o.policy||o.policy==='private-pages-v1','PAGE_POLICY_MISMATCH','Unsupported private-page policy');
  }
  siteCLI.beforeBridge(cmd,route,o);
  if(cmd==='grant')(await import('../lib/approval.mjs')).canAskOnScreen();
  if(cmd==='open'&&o.device==='phone')return dispatch(argv,dependencies);
  // Plain sign-in closes the login's own browser and runs Chrome without it, so it never holds that browser open.
  if(cmd==='open'&&!o.controlled&&!o['inspect-only'])return dispatch(argv,dependencies);
  return (dependencies.withBridge||withBridge)(file,name,a,siteCLI.purpose(cmd,route),()=>dispatch(argv,dependencies));
}
// An outdated cached copy hands every command to the installed runtime instead of running its own code.
const staleTarget=process.argv[1]&&realpathSync(path.resolve(process.argv[1]))===realpathSync(fileURLToPath(import.meta.url))?(await import('../lib/stale-copy.mjs')).staleCopy(path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')):null;
if(staleTarget){const {spawnSync}=await import('node:child_process');const r=spawnSync(process.execPath,[staleTarget,...process.argv.slice(2)],{stdio:'inherit'});process.exit(r.status??1);}
else if(process.argv[1]&&realpathSync(path.resolve(process.argv[1]))===realpathSync(fileURLToPath(import.meta.url)))main(process.argv.slice(2)).then(data=>console.log(JSON.stringify({ok:true,data:process.argv.includes('--on-holder')?{holdingMachine:machineId(),result:data}:data},null,2))).catch(e=>{console.error(JSON.stringify({ok:false,code:e.code||'SIGN_IN_FAILED',error:safeMessage(e.message),...(e.detail?{detail:e.detail}:{})},null,2));process.exitCode=1;});
