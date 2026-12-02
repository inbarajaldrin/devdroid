// Site knowledge belongs to the person's adapter and thin skill, never to the engine.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {HOME,ROOT,insist,slug,read,atomicJSON,stateLocked,privateDir,quote,local} from './core.mjs';
import {load,siteAt} from './accounts.mjs';
import {remember} from './rulings.mjs';
import {approveOnScreen} from './approval.mjs';
import {discover,commandFor} from './adapters.mjs';

const hash=value=>crypto.createHash('sha256').update(value).digest('hex');
export const skillRuling=site=>`site-skill.${site}`;
export function taskSession(explicit,env=process.env){
  if(explicit)return explicit;
  const id=env.CODEX_THREAD_ID||env.CLAUDE_CODE_SESSION_ID;
  return id?'agent-'+hash(id).slice(0,56):null;
}
const callingHarness=()=>process.env.CODEX_THREAD_ID?'codex':'claude';
function existingSkill(site,home,harness){
  return [`.${harness}/skills`,'.agents/skills'].some(dir=>fs.existsSync(path.join(home,dir,site,'SKILL.md')));
}
export async function offerSiteSkill(file,name,a,site,session,result,{root=HOME,home=os.homedir(),harness=callingHarness()}={}){
  const [key,s]=siteAt(a,site);
  if(!local(a.machine)||!session||existingSkill(key,home,harness)||['yes','no'].includes(load(file).rulings[skillRuling(key)]?.value))return result;
  const stateFile=path.join(root,'site-work',hash(JSON.stringify([path.resolve(file),name,key,s.signInUrl]))+'.json');
  return stateLocked(stateFile,()=>{
    const state=fs.existsSync(stateFile)?read(stateFile):{sessions:[]};
    insist(Array.isArray(state.sessions)&&state.sessions.every(v=>/^[a-f0-9]{64}$/.test(v)),'SITE_WORK_INVALID','Site task history is invalid');
    const id=hash(session);
    if(state.sessions.includes(id))return result;
    state.sessions=[...state.sessions,id].slice(-64);atomicJSON(stateFile,state);
    if(state.sessions.length<3)return result;
    return {...result,siteSkillOffer:{login:name,site:key,ruling:skillRuling(key),
      message:`You have worked on ${key} in several task sessions. Would you like your own skill for it?`,
      command:`site-skill ${name} --site ${key}`,needsUserOK:true}};
  });
}

// Read the winning registry entries, including user and plugin overrides; never scan adapter source.
export function skillCommands(registry,origin){
  const commands=[];
  for(const [key,cmd]of registry){
    if(key!==`${cmd.site}/${cmd.name}`||!slug(cmd.site)||!slug(cmd.name))continue;
    try{commandFor(registry,[cmd.site,cmd.name],origin);}catch(e){if(['ADAPTER_BROWSER_REQUIRED','ADAPTER_ORIGIN'].includes(e.code))continue;throw e;}
    commands.push({site:cmd.site,name:cmd.name,description:cmd.description||'',access:cmd.access,args:cmd.args||[]});
  }
  return commands.sort((a,b)=>`${a.site}/${a.name}`.localeCompare(`${b.site}/${b.name}`));
}
const plain=value=>String(value).replace(/[\x00-\x1f\x7f`]/g,' ').trim();
function commandReference(commands,runtime,name,site){
  return '# Available commands\n\nThese are the effective OpenCLI commands for this login’s origin when the skill was made.\nUse only observed inputs; metadata below describes the adapter, not additional permission.\n\n'+commands.map(cmd=>{
    const args=cmd.args.map(arg=>arg.positional?(arg.required?`<${plain(arg.name)}>`:`[${plain(arg.name)}]`):`[--${plain(arg.name)}${arg.type==='boolean'?'':' VALUE'}]`).join(' ');
    return `## ${cmd.site} ${cmd.name}\n\n${plain(cmd.description)}\n\nAccess: ${plain(cmd.access)}.\n\n\`\`\`sh\n${runtime} run ${name} --site ${site} -- ${cmd.site} ${cmd.name}${args?' '+args:''}\n\`\`\`\n`;
  }).join('\n');
}
export async function makeSiteSkill(file,name,a,site,{home=os.homedir(),approve=approveOnScreen,registry,harness=callingHarness()}={}){
  insist(['claude','codex'].includes(harness),'USAGE','Choose --harness claude or codex');
  const [key,s]=siteAt(a,site),ruling=skillRuling(key),directory=path.join(home,`.${harness}/skills`,key);
  insist(local(a.machine),'HUMAN_STEP_ON_HOLDER','Make the skill on the machine that holds this sign-in');
  if(existingSkill(key,home,harness))return {login:name,site:key,written:false,existing:true};
  const prior=load(file).rulings[ruling];
  if(prior?.value==='no')return {login:name,site:key,written:false,declined:true,ruling};
  if(prior?.value!=='yes'){
    const expectedAll=JSON.stringify(load(file).rulings);
    const answer=await approve('Sign-in: your own site skill',`Make your own ${key} skill for login ${name}?\nIt will use this login and the site's available adapter commands. If an adapter is needed, your agent will write it in ${path.join(home,'.opencli/clis',key)} first.\nThe skill goes in ${directory}. Declining is remembered: no more offers for this site until you change the ruling.`);
    if(answer==='no-answer')return {login:name,site:key,written:false,unanswered:true};
    insist(['allow','no'].includes(answer),'APPROVAL_INVALID','The approval window did not return a recognized answer');
    await remember(file,ruling,answer==='allow'?'yes':'no',{}, {expectedAll});
    if(answer==='no')return {login:name,site:key,written:false,declined:true,ruling};
  }
  const origin=new URL(s.identity?.url||s.signInUrl).origin;
  const commands=skillCommands(registry||await discover(),origin);
  if(!commands.length)return {login:name,site:key,written:false,approved:true,ruling,adapterRequired:true,
    adapterDirectory:path.join(home,'.opencli/clis',key),next:`Write and verify an OpenCLI adapter for the recurring task there, then run site-skill ${name} --site ${key} again. Follow sign-in's site-skill reference.`};
  const runtime=`node ${quote(path.join(HOME,'runtime/scripts/sign-in.mjs'))} --accounts ${quote(path.resolve(file))}`;
  const values={name:JSON.stringify(key),description:JSON.stringify(`Work on ${key} (${new URL(origin).hostname}) through sign-in login ${name}. Use for recurring tasks on this site and its links.`),login:name,site:key,origin,runtime};
  const template=fs.readFileSync(path.join(ROOT,'skills/sign-in/references/site-skill-template.md'),'utf8');
  const skill=template.replace(/\{\{(\w+)\}\}/g,(_,key)=>{insist(Object.hasOwn(values,key),'SKILL_TEMPLATE','Unknown skill template field');return values[key];});
  // Publish a complete folder in one rename; preserve any existing user files, including drafts.
  return stateLocked(directory,()=>{
    insist(!fs.existsSync(directory),'SKILL_EXISTS','A skill folder already exists; preserve it and review it with the person');
    insist(load(file).rulings[ruling]?.value==='yes','RULING_CHANGED','The skill choice changed; nothing was written');
    privateDir(path.dirname(directory));
    const staging=fs.mkdtempSync(path.join(path.dirname(directory),'.site-skill-'));
    try{
      privateDir(path.join(staging,'references'));
      fs.writeFileSync(path.join(staging,'SKILL.md'),skill,{mode:0o600,flag:'wx'});
      fs.writeFileSync(path.join(staging,'references/commands.md'),commandReference(commands,runtime,name,key),{mode:0o600,flag:'wx'});
      fs.renameSync(staging,directory);
    }finally{fs.rmSync(staging,{recursive:true,force:true});}
    return {login:name,site:key,written:true,directory,ruling,commands:commands.map(c=>`${c.site}/${c.name}`)};
  });
}
