#!/usr/bin/env node
import { realpathSync } from 'node:fs';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFile,spawnSync} from 'node:child_process';
import {promisify} from 'node:util';
import {ROOT,read,write,version,compare,locations,settings,installedVersion,marketplaceSource,githubRepo,latestRelease,contents,notesBetween,redact} from './common.mjs';

const execute=promisify(execFile);
const hasCommand=(name,env)=>(env.PATH||'').split(path.delimiter).some(dir=>{
  const candidates=process.platform==='win32'?[name,name+'.exe']:[name];
  return candidates.some(file=>{try{fs.accessSync(path.join(dir,file),fs.constants.X_OK);return true;}catch{return false;}});
});
async function run(bin,args,{env=process.env,cwd,timeout=120000,json=false}={}) {
  let result;
  try{result=await execute(bin,args,{env,cwd,encoding:'utf8',timeout,maxBuffer:8*1024*1024});}
  catch(error){
    let report;for(const stream of [error.stdout,error.stderr])try{report=JSON.parse(stream);break;}catch{/* the CLI may return plain diagnostics */}
    throw Object.assign(Error(redact(`${bin} ${args.join(' ')} failed: ${(error.stderr||error.stdout||error.message).trim()}`,env)),{report});
  }
  if(!json)return result.stdout;
  let data;
  try{data=JSON.parse(result.stdout);}catch{throw Error(`${bin} returned invalid JSON. Update ${bin} and retry.`);}
  if(data.ok===false||data.data?.healthy===false)throw Object.assign(Error(redact(JSON.stringify(data),env)),{report:data});
  return JSON.parse(redact(JSON.stringify(data),env));
}
const manifestVersion=(root,host)=>version(read(path.join(root,`.${host}-plugin/plugin.json`)).version);
function claudePlugins(rows){
  if(!Array.isArray(rows))throw Error('Unrecognized claude plugin list JSON; update Claude Code.');
  return rows.filter(p=>p.id?.endsWith('@devdroid')).map(p=>{
    if(!['user','project','local','managed'].includes(p.scope)||!path.isAbsolute(p.readFromFolder||p.installPath||''))throw Error('Unrecognized devdroid installation: '+p.id);
    return {name:p.id.split('@')[0],id:p.id,scope:p.scope,path:p.readFromFolder||p.installPath,version:p.version,enabled:p.enabled,...(p.projectPath?{projectPath:p.projectPath}:{})};
  });
}
function codexPlugins(rows,env){
  if(!Array.isArray(rows.installed))throw Error('Unrecognized codex plugin list JSON; update Codex.');
  return rows.installed.filter(p=>p.marketplaceName==='devdroid').map(p=>{
    const root=path.join(locations(env).codex,'plugins/cache/devdroid',p.name,p.version||'local');
    return {name:p.name,id:p.pluginId,path:root,version:read(path.join(root,'.codex-plugin/plugin.json')).version||p.version||'unnumbered',enabled:p.enabled};
  });
}
async function discover(env){
  const providers=[];
  if(hasCommand('claude',env)){
    const plugins=claudePlugins(await run('claude',['plugin','list','--json'],{env,json:true}));
    if(plugins.length){const known=read(path.join(locations(env).claude,'plugins/known_marketplaces.json')).devdroid;providers.push({host:'claude',plugins,repo:githubRepo(known?.source),root:known.installLocation});}
  }
  if(hasCommand('codex',env)){
    const plugins=codexPlugins(await run('codex',['plugin','list','--json'],{env,json:true}),env);
    if(plugins.length){const data=await run('codex',['plugin','marketplace','list','--json'],{env,json:true}),market=data.marketplaces?.find(m=>m.name==='devdroid');providers.push({host:'codex',plugins,repo:githubRepo(market?.marketplaceSource),root:market?.root});}
  }
  if(!providers.length)throw Error('No installed devdroid plugins found with an available Claude Code or Codex CLI.');
  return providers;
}
const docsNote='docs is now two plugins, apple-docs and windows-docs, so you only carry the one you use. The update keeps the one that fits this machine; ask for the other anytime.';
function docsPlugins(platform){
  if(platform==='darwin')return ['apple-docs'];
  if(platform==='win32')return ['windows-docs'];
  if(platform==='linux')return ['apple-docs','windows-docs'];
  throw Error('docs migration supports macOS, Windows and Linux.');
}
export async function planUpdate({env=process.env,fetcher=fetch,platform=process.platform}={}){
  const config=settings(env),providers=await discover(env),repo=config.source||providers[0].repo;
  if(!config.source&&providers.some(p=>p.repo!==repo))throw Error('Claude Code and Codex use different devdroid sources. Choose DEVDROID_UPDATE_SOURCE explicitly.');
  const installed=installedVersion(),release=await latestRelease({repo,settings:config,fetcher,env});
  if(!release)throw Error('No eligible devdroid release found for this channel.');
  const changelog=release.changelog?release.notes:await contents(repo,'CHANGELOG.md',release.ref,fetcher,env);
  const notes=notesBetween(changelog,installed,release.latest);
  if(compare(release.latest,installed)>0&&!notes)throw Error('CHANGELOG.md has no release notes between the installed and selected versions.');
  const migrations=providers.flatMap(p=>p.plugins.filter(x=>x.name==='docs').map(x=>({host:p.host,scope:x.scope,projectPath:x.projectPath,from:'docs',to:docsPlugins(platform)})));
  const migrationNotes=migrations.length&&!notes.includes(docsNote)?'\n\n'+docsNote:'';
  return {format:1,installed,latest:release.latest,repo,ref:release.ref,channel:config.channel,notes:redact((notes||'Already on this version; verify plugins and runtimes.')+migrationNotes,env),providers,migrations,career:careerUpdate(providers,env),createdAt:Date.now()};
}
function runtimes(env){
  const dirs=locations(env),result=[];
  if(fs.existsSync(path.join(dirs.browser,'install.json')))result.push({kind:'sign-in',root:dirs.browser,files:['runtime','opencli','opencli-extension','install.json','accounts.json']});
  const accounts=[['main',dirs.text]];
  const secondary=path.join(dirs.text,'accounts');
  if(fs.existsSync(secondary))for(const entry of fs.readdirSync(secondary,{withFileTypes:true}))if(entry.isDirectory())accounts.push([entry.name,path.join(secondary,entry.name)]);
  for(const [account,root]of accounts)if(fs.existsSync(path.join(root,'runtime'))){
    if(!/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$/.test(account)||!fs.existsSync(path.join(root,'config.json'))||!fs.existsSync(path.join(root,'rules.json')))throw Error('Incomplete text account '+account+'; run its setup doctor and repair before updating.');
    result.push({kind:'text',account,root,base:dirs.text,files:['runtime','config.json','source-manifest.json','service']});
  }
  return result;
}
function backupRuntime(runtime,folder,env,platform){
  const entries=runtime.files.map(name=>({from:path.join(runtime.root,name),to:path.join(folder,name)}));
  if(runtime.kind==='text'){
    const suffix=runtime.account==='main'?'':runtime.account;
    const registered=platform==='darwin'?path.join(locations(env).home,'Library/LaunchAgents',`com.devdroid.text${suffix?'.'+suffix:''}.plist`):path.join(env.XDG_CONFIG_HOME||path.join(locations(env).home,'.config'),'systemd/user',`devdroid-text${suffix?'-'+suffix:''}.service`);
    entries.push({from:registered,to:path.join(folder,'registered-service')});
  }
  fs.mkdirSync(folder,{recursive:true,mode:0o700});
  for(const entry of entries){entry.present=fs.existsSync(entry.from);if(entry.present)fs.cpSync(entry.from,entry.to,{recursive:true,preserveTimestamps:true});}
  return {...runtime,entries,folder};
}
function restoreRuntime(backup){
  for(const entry of backup.entries){fs.rmSync(entry.from,{recursive:true,force:true});if(entry.present)fs.cpSync(entry.to,entry.from,{recursive:true,preserveTimestamps:true});}
}
async function textService(runtime,action,{env,platform}){
  const suffix=runtime.account==='main'?'':runtime.account;
  if(platform==='darwin'){
    const target=`gui/${process.getuid()}/com.devdroid.text${suffix?'.'+suffix:''}`;
    if(action==='stop'&&!/state = running/.test(await run('launchctl',['print',target],{env,timeout:5000})))return;
    await run('launchctl',action==='stop'?['kill','SIGTERM',target]:['kickstart','-k',target],{env,timeout:20000});
    if(action==='stop'){
      const deadline=Date.now()+20000;
      while(/state = running/.test(await run('launchctl',['print',target],{env,timeout:5000}))){
        if(Date.now()>=deadline)throw Error('text '+runtime.account+' did not stop; inspect its service before updating');
        await new Promise(resolve=>setTimeout(resolve,100));
      }
    }
  }
  else if(platform==='linux')await run('systemctl',['--user',action==='stop'?'stop':'restart',`devdroid-text${suffix?'-'+suffix:''}.service`],{env,timeout:20000});
  else throw Error('Runtime updates support macOS and Linux.');
}
const sourceFor=(providers,name)=>providers.flatMap(p=>p.plugins).find(p=>p.name===name)?.path;
function careerMigration(plugin,args,env){
  const result=spawnSync(env.CAREER_PYTHON||'python3',[path.join(plugin,'tools/migration.py'),...args],{env,encoding:'utf8',timeout:args[0]==='apply'?3600000:120000,maxBuffer:32*1024*1024});
  let report;try{report=JSON.parse(result.status===0?result.stdout:result.stderr);}catch{}
  if(result.error||result.status!==0||!report||report.ok===false)throw Object.assign(Error(redact('Career migration: '+(report?.error||result.error?.message||'importer unavailable or invalid response'),env)),{report});
  return report;
}
export function careerUpdate(providers,env=process.env){
  const plugin=sourceFor(providers,'career');if(!plugin)return undefined;
  const home=locations(env).home,workspace=path.join(home,'.devdroid/career'),config=path.join(home,'.devdroid/career-workspace.json');
  let selected;
  if(!env.CAREER_HOME&&fs.existsSync(config)){
    selected=JSON.parse(fs.readFileSync(config,'utf8'));
    if(selected?.version!==1||!path.isAbsolute(selected.workspace||''))throw Error('Invalid career workspace selection; repair career-workspace.json before updating.');
  }
  let source=path.resolve(env.CAREER_HOME||selected?.workspace||workspace);
  if(path.basename(source)==='harness'&&fs.existsSync(path.join(source,'data/postings')))source=path.dirname(source);
  // Existing users with no old selection still get an importer preview.
  const legacy=path.join(home,'Documents/Career');
  if(source===workspace&&!fs.existsSync(workspace)&&fs.existsSync(path.join(legacy,'harness/data/postings')))source=legacy;
  let migration;
  const legacyDefault=source===workspace&&['tools','scripts','app','web','prompts'].some(name=>fs.existsSync(path.join(source,name)));
  if(source!==workspace||legacyDefault){
    const args=['preview','--source',source];
    if(env.CAREER_MIGRATION_OPERATIONS)args.push('--operations',env.CAREER_MIGRATION_OPERATIONS);
    if(env.CAREER_MIGRATION_MAIL_ACCOUNT)args.push('--mail-account',env.CAREER_MIGRATION_MAIL_ACCOUNT);
    if(env.CAREER_MIGRATION_MAIL_QUERY)args.push('--mail-query',env.CAREER_MIGRATION_MAIL_QUERY);
    if(env.CAREER_MIGRATION_COMPANY_TEMPLATES)args.push('--company-templates',env.CAREER_MIGRATION_COMPANY_TEMPLATES);
    if(env.CAREER_MIGRATION_SITE_MAPPING)args.push('--site-mapping',env.CAREER_MIGRATION_SITE_MAPPING);
    if(env.CAREER_MIGRATION_BINDING_CATALOG)args.push('--binding-catalog',env.CAREER_MIGRATION_BINDING_CATALOG);
    if(env.CAREER_MIGRATION_CHOICES)args.push('--choices',env.CAREER_MIGRATION_CHOICES);
    if(env.CAREER_MIGRATION_WEB_ONLY==='confirmed')args.push('--web-only');
    migration=careerMigration(plugin,args,env);
    if(migration.version!==1||migration.source!==source||migration.destination!==workspace||typeof migration.digest!=='string')throw Error('Career importer returned an invalid preview.');
  }
  return {workspace,source:migration?source:undefined,layout:'career',readOnly:false,
    runtimeProvider:'sign-in pinned OpenCLI and Chrome; jobs shared login',
    migration:migration?{status:'confirmation-required',plan:migration,
      note:'One confirmed copy/verify/carry/service/health transaction; original jobs archive retained read-only after success. Non-job projects stay in the original folder.'}:undefined,
    writerDecisionRequired:false,
    health:[env.CAREER_PYTHON||'python3',path.join(plugin,'tools/career.py'),'--home',workspace,'check']};
}

function keepCodexDisabled(plugin,env){
  if(plugin.enabled!==false)return;
  const file=path.join(locations(env).codex,'config.toml'),text=fs.readFileSync(file,'utf8');
  const headers=[...text.matchAll(/^\s*\[([^\]\n]+)\][^\n]*(?:\n|$)/gm)];
  const target=headers.findIndex(m=>['plugins.'+JSON.stringify(plugin.id),"plugins.'"+plugin.id+"'"].includes(m[1].trim()));
  if(target<0)throw Error('Codex did not write a plugin settings table for '+plugin.id+'; its previous config was restored.');
  const begin=headers[target].index+headers[target][0].length,end=headers[target+1]?.index??text.length;
  const section=text.slice(begin,end);
  if(!/^[ \t]*enabled[ \t]*=[ \t]*(true|false)[ \t]*(?:#.*)?$/m.test(section))throw Error('Cannot preserve the disabled setting for '+plugin.id+'; its previous config was restored. Use a [plugins.'+JSON.stringify(plugin.id)+'] table with enabled = false, then retry.');
  const changed=text.slice(0,begin)+section.replace(/^([ \t]*enabled[ \t]*=[ \t]*)true([ \t]*(?:#.*)?)$/m,'$1false$2')+text.slice(end);
  const temporary=file+'.devdroid-'+process.pid;
  try{fs.writeFileSync(temporary,changed,{mode:0o600,flag:'wx'});fs.renameSync(temporary,file);}finally{fs.rmSync(temporary,{force:true});}
}
async function addCodex(plugin,env){
  const configFile=path.join(locations(env).codex,'config.toml'),before=fs.existsSync(configFile)?fs.readFileSync(configFile):null;
  let added;
  try{added=await run('codex',['plugin','add',plugin.id,'--json'],{env,json:true});}
  finally{if(plugin.enabled===false)try{keepCodexDisabled(plugin,env);}catch(error){if(before)fs.writeFileSync(configFile,before,{mode:0o600});else fs.rmSync(configFile,{force:true});throw error;}}
  if(!path.isAbsolute(added.installed_path||''))throw Error('Codex returned no installed_path');
  plugin.path=added.installed_path;
}
async function migrateDocs(provider,{env,platform,latest,completed}){
  const legacy=provider.plugins.filter(p=>p.name==='docs');
  if(!legacy.length)return;
  const targets=docsPlugins(platform),host=provider.host;
  for(const old of legacy){
    if(host==='claude'&&old.scope==='managed')throw Error('docs is policy-managed; ask your administrator to replace it with '+targets.join(' and ')+'.');
    for(const name of targets){
      const existing=provider.plugins.find(p=>p.name===name&&p.scope===old.scope&&p.projectPath===old.projectPath);
      if(existing){if(manifestVersion(existing.path,host)!==latest)throw Error(name+' did not install v'+latest);continue;}
      const plugin={...old,name,id:name+'@devdroid'};
      if(host==='claude'){
        await run(host,['plugin','install',plugin.id,'--scope',old.scope],{env,cwd:old.projectPath});
        if(old.enabled===false)await run(host,['plugin','disable',plugin.id,'--scope',old.scope],{env,cwd:old.projectPath});
        const installed=claudePlugins(await run(host,['plugin','list','--json'],{env,json:true}));
        const row=installed.find(p=>p.id===plugin.id&&p.scope===old.scope&&p.projectPath===old.projectPath);
        if(!row)throw Error('Replacement plugin was not installed in the original docs scope: '+plugin.id);
        Object.assign(plugin,row);
      }else await addCodex(plugin,env);
      if(manifestVersion(plugin.path,host)!==latest)throw Error(plugin.id+' did not install v'+latest+'; docs was kept.');
      provider.plugins.push(plugin);completed.push(host+':'+plugin.id);
    }
    await run(host,['plugin',host==='claude'?'uninstall':'remove',old.id,...(host==='claude'?['--scope',old.scope]:[])],{env,cwd:old.projectPath});
    provider.plugins=provider.plugins.filter(p=>p!==old);
    completed.push(host+':removed '+old.id);
  }
}
async function runtimeCommand(runtime,command,providers,env,extra=[]){
  const root=sourceFor(providers,runtime.kind);
  if(!root)throw Error(`Installed ${runtime.kind} runtime has no installed plugin; install that plugin before updating.`);
  if(runtime.kind==='text'){
    const args=[path.join(root,'scripts/setup.cjs'),command,'--directory',runtime.base,'--account',runtime.account];
    if(command==='install')args.push('--upgrade','--config',path.join(runtime.root,'config.json'),'--rules',path.join(runtime.root,'rules.json'));
    args.push(...extra);
    return run('node',args,{env:command==='install'?{...env,TEXT_DEFER_BACKUP_PRUNE:'1'}:env,json:true,timeout:command==='install'?600000:30000});
  }
  return run('node',[path.join(root,'scripts/sign-in.mjs'),command],{env,json:true,timeout:command==='setup'?600000:30000});
}
async function stop(runtime,providers,options){if(runtime.kind==='text')await textService(runtime,'stop',options);else await runtimeCommand(runtime,'runtime-stop',providers,options.env);}
async function start(runtime,providers,options){if(runtime.kind==='text')await textService(runtime,'start',options);else await runtimeCommand(runtime,'runtime-start',providers,options.env);}
async function health(runtime,providers,env){
  const deadline=Date.now()+20000;
  while(true)try{return await runtimeCommand(runtime,'doctor',providers,env);}catch(error){
    if(runtime.kind!=='text'||error.report?.checks?.runtime!==true||error.report?.checks?.service!==false||Date.now()>=deadline)throw error;
    await new Promise(resolve=>setTimeout(resolve,250));
  }
}
function recovery(plan){
  const ref='v'+plan.installed;
  return `To return plugins to v${plan.installed}, use the previous repository and tag for each host: `+plan.providers.map(p=>p.host==='claude'?`claude plugin marketplace add ${p.repo}#${ref}; claude plugin marketplace update devdroid; `+p.plugins.map(x=>`claude plugin update ${x.id} --scope ${x.scope}${x.projectPath?' (from '+x.projectPath+')':''}`).join('; '):`codex plugin marketplace add ${p.repo} --ref ${ref}; codex plugin marketplace upgrade devdroid; `+p.plugins.map(x=>'codex plugin add '+x.id).join('; ')).join(' | ')+'. Keep the runtime backup until verified.';
}
export async function applyUpdate(plan,{env=process.env,confirmed=false,platform=process.platform,careerRunner=careerMigration}={}){
  if(!confirmed)throw Error('Review the release notes and confirm before applying (apply --plan FILE --yes).');
  if(plan.format!==1||!Array.isArray(plan.providers)||!plan.providers.length||!/^[\w.-]+\/[\w.-]+$/.test(plan.repo)||typeof plan.ref!=='string'||plan.ref.startsWith('-')||/[\r\n\0]/.test(plan.ref))throw Error('Invalid update plan.');
  version(plan.installed);version(plan.latest);
  if(compare(plan.latest,plan.installed)<0)throw Error('The selected version is older. Choose the previous tag explicitly using the recovery commands.');
  if(Date.now()-plan.createdAt>3600000)throw Error('Update plan is over an hour old. Run plan again and review its release notes.');
  const dirs=locations(env);fs.mkdirSync(dirs.cache,{recursive:true,mode:0o700});
  const lock=path.join(dirs.cache,'update.lock');
  try{fs.mkdirSync(lock);}catch{throw Error('Another devdroid update is running. If interrupted, inspect '+lock+' and backups before removing the lock.');}
  const textInstalls=[],pruned=[];
  const options={env,platform},backups=[],stopped=[],completed=[],doctors=[],skipped=[];
  let backup,providers;
  const reload='Claude Code: run /reload-plugins. Codex: restart the session and review changed hooks in /hooks.';
  try{
    providers=await discover(env);
    const identity=ps=>JSON.stringify(ps.map(p=>({host:p.host,plugins:p.plugins.map(x=>({id:x.id,scope:x.scope,path:x.path,version:x.version,projectPath:x.projectPath,enabled:x.enabled})),repo:p.repo})));
    if(identity(providers)!==identity(plan.providers))throw Error('Installed plugins changed since the preview. Run plan again.');
    const careerPreview=careerUpdate(providers,env);
    if(JSON.stringify(careerPreview)!==JSON.stringify(plan.career))throw Error('Career migration inputs changed since preview. Run plan again.');
    if(plan.career?.migration){
      const commands=plan.career.migration.plan.operations;
      if(!commands||['quiesce','carry','switch','health','rollback'].some(name=>!Array.isArray(commands[name])||!commands[name].length))throw Error('Career migration requires reviewed operations for quiesce, carry, switch, health and rollback. Set CAREER_MIGRATION_OPERATIONS and preview again.');
    }
    if(plan.career?.migration){
      const file=path.join(dirs.cache,'career-readiness-plan.json');
      write(file,plan.career.migration.plan);
      const readiness=await careerRunner(sourceFor(providers,'career'),['ready','--plan',file],env);
      if(readiness.ok!==true||readiness.ready!==true)throw Error('Career website and selected phone are not ready; update waits.');
    }
    const installedRuntimes=runtimes(env);
    for(const runtime of installedRuntimes)if(!sourceFor(providers,runtime.kind))throw Error('No installed '+runtime.kind+' plugin for its existing runtime.');
    for(const kind of ['sign-in','text'])if(!installedRuntimes.some(r=>r.kind===kind))skipped.push(kind+' runtime not installed');
    // Pin the reviewed ref so a newer commit cannot silently replace the approved release.
    for(const provider of providers){
      const host=provider.host;
      if(host==='claude'){
        await run(host,['plugin','marketplace','add',`${plan.repo}#${plan.ref}`],{env});
        await run(host,['plugin','marketplace','update','devdroid'],{env});
      }else{
        await run(host,['plugin','marketplace','add',plan.repo,'--ref',plan.ref],{env});
        await run(host,['plugin','marketplace','upgrade','devdroid'],{env});
      }
      for(const plugin of provider.plugins.filter(p=>p.name!=='docs')){
        if(host==='claude')await run(host,['plugin','update',plugin.id,'--scope',plugin.scope],{env,cwd:plugin.projectPath});
        else await addCodex(plugin,env);
        completed.push(host+':'+plugin.id);
      }
      if(host==='claude')provider.plugins=claudePlugins(await run(host,['plugin','list','--json'],{env,json:true}));
      await migrateDocs(provider,{env,platform,latest:plan.latest,completed});
    }
    // Re-read Claude's paths after updates; the versioned cache path changes at a release.
    const claude=providers.find(p=>p.host==='claude');
    if(claude)claude.plugins=claudePlugins(await run('claude',['plugin','list','--json'],{env,json:true}));
    for(const provider of providers)for(const plugin of provider.plugins)if(manifestVersion(plugin.path,provider.host)!==plan.latest)throw Error(`${provider.host} ${plugin.id} did not install v${plan.latest}; runtimes were not changed.`);
    backup=path.join(dirs.cache,'backups',new Date().toISOString().replaceAll(':','-')+'-'+process.pid);
    // Stop every affected runtime before copying source or changing installed code.
    for(const runtime of installedRuntimes){await stop(runtime,providers,options);stopped.push(runtime);}
    for(const runtime of installedRuntimes)backups.push(backupRuntime(runtime,path.join(backup,runtime.kind+(runtime.account?'-'+runtime.account:'')),env,platform));
    if(backups.length)write(path.join(backup,'receipt.json'),{installed:plan.installed,latest:plan.latest,backups});
    for(const runtime of installedRuntimes){
      let pendingSetup,installed;
      try{installed=await runtimeCommand(runtime,runtime.kind==='text'?'install':'setup',providers,env);}
      catch(error){
        // A protected login refusal is recoverable only if a fresh doctor proves
        // the installed runtime healthy and confirms that same login is blocked.
        if(runtime.kind!=='sign-in'||error.report?.code!=='EXTENSION_MIGRATION_PENDING'||error.report?.detail?.code!=='EXTENSION_MIGRATION_PENDING'||typeof error.report.detail.login!=='string')throw error;
        pendingSetup=error;
      }
      if(runtime.kind==='text')textInstalls.push({runtime,backup:installed?.backup});
      await start(runtime,providers,options);
      const result=await health(runtime,providers,env);
      if(pendingSetup&&!(result.data?.healthy===true&&result.data.extensionMigrations?.some(m=>m.code==='EXTENSION_MIGRATION_PENDING'&&m.login===pendingSetup.report.detail.login)))throw pendingSetup;
      doctors.push({plugin:runtime.kind,account:runtime.account,result});
    }
    const career=sourceFor(providers,'career');
    let careerReview=plan.career;
    if(career&&!careerReview.migration)doctors.push({plugin:'career',result:await run(env.CAREER_PYTHON||'python3',[path.join(career,'tools/doctor.py')],{env:{...env,CAREER_HOME:careerReview.workspace},json:true,timeout:120000})});
    let signInReview=sourceFor(providers,'sign-in')?{count:0,logins:[]}:undefined;
    const signIn=installedRuntimes.find(r=>r.kind==='sign-in');
    if(signIn){
      const {data}=await runtimeCommand(signIn,'review-needed',providers,env);
      if(!Number.isSafeInteger(data?.count)||data.count<0||!Array.isArray(data.logins)||data.count!==data.logins.length)throw Error('sign-in returned an invalid review inventory');
      signInReview={...data,...(data.count?{prompt:`${data.count} logins need a one-time check after this update; check them now?`}:{})};
    }
    if(careerReview?.migration){
      const migrationPlan=path.join(backup,'career-plan.json');
      write(migrationPlan,careerReview.migration.plan);
      const result=await careerRunner(career,['apply','--plan',migrationPlan,'--confirm',careerReview.migration.plan.digest],env);
      if(result.ok!==true||result.workspace!==careerReview.workspace)throw Error('Career migration did not report a verified switch.');
      careerReview={...careerReview,migration:{...careerReview.migration,status:'complete',result}};
      doctors.push({plugin:'career',result:{ok:true,transaction:result.receipt}});
    }
    if(career&&fs.existsSync(path.join(careerReview.workspace,'settings.json'))){
      try{
        const roles=await run(env.CAREER_PYTHON||'python3',[path.join(career,'tools/career.py'),'--home',careerReview.workspace,'roles','--record-defaults'],{env,json:true,timeout:120000});
        if(!Array.isArray(roles?.roles)||!Array.isArray(roles?.notices)||!/^[a-f0-9]{64}$/.test(roles.defaults_token||''))throw Error('Career returned invalid role-default observations.');
        careerReview={...careerReview,roleDefaults:{state:'observed',notices:roles.notices,token:roles.defaults_token}};
      }catch(error){
        // Reporting cannot undo a completed migration or dismiss its old notices.
        careerReview={...careerReview,roleDefaults:{state:'unavailable',code:'ROLE_DEFAULTS_UNAVAILABLE',error:redact(error.message,env)}};
      }
    }
    const signInMigrations=doctors.find(d=>d.plugin==='sign-in')?.result.data?.extensionMigrations;
    const migrationReport=signInMigrations?.length?{signInMigrations}:{};
    const attention=[
      ...(signInMigrations?.length?[`${signInMigrations.length} login extension migrations need attention. See signInMigrations; those logins remain blocked`]:[]),
      ...(careerReview?.roleDefaults?.state==='unavailable'?['Career role-default observations need repair']:[])];
    const success={ok:true,message:attention.length?`Updated to v${plan.latest}; ${attention.join('; ')}`:'all good on v'+plan.latest,backup,completed,doctors,skipped,reload,signInReview,careerReview,...migrationReport};
    try{
      write(path.join(dirs.cache,'last-update.json'),{...success,version:plan.latest});
      fs.rmSync(path.join(dirs.cache,'update.json'),{force:true});
    }catch(error){success.receiptWarning=redact('Update and health completed; status file could not be recorded: '+error.message,env);}
    // Cleanup follows publication and every health check. Cleanup failures must not roll back a healthy release.
    for(const {runtime,backup:keep} of textInstalls){
      try{pruned.push({account:runtime.account,...await runtimeCommand(runtime,'prune-backups',providers,env,keep?['--keep-backup',keep]:[])});}
      catch(error){pruned.push({account:runtime.account,error:redact(error.message,env)});}
    }
    return {...success,pruned};
  }catch(error){
    const rollbackErrors=[];
    for(const saved of [...backups].reverse()){
      try{await stop(saved,providers,options);restoreRuntime(saved);}catch(e){rollbackErrors.push(saved.kind+': '+e.message);}
    }
    const careerOwnershipUnproven=error.report?.code==='MIGRATION_FAILED'&&error.report.rollback_complete===false;
    if(careerOwnershipUnproven)rollbackErrors.push('Career ownership is unproven; runtimes remain stopped until migration recovery: '+error.report.receipt);
    for(const runtime of careerOwnershipUnproven?[]:stopped){
      try{await start(runtime,providers,options);const previous=providers.map(p=>({...p,plugins:p.plugins.map(x=>({...x,path:x.name===runtime.kind?path.join(runtime.root,'runtime'):x.path}))}));await health(runtime,previous,env);}
      catch(e){rollbackErrors.push(runtime.kind+(runtime.account?' '+runtime.account:'')+': '+e.message);}
    }
    const result={ok:false,error:redact(error.message,env),rolledBack:backups.length>0&&rollbackErrors.length===0,rollbackErrors:rollbackErrors.map(e=>redact(e,env)),backup,completed,doctors,skipped,recovery:recovery(plan),reload};
    write(path.join(dirs.cache,'last-update.json'),result);return result;
  }finally{fs.rmdirSync(lock);}
}

async function main(){
  const [command,...args]=process.argv.slice(2);
  if(command==='plan'&&args.length===0){const plan=await planUpdate();const file=path.join(locations().cache,'update-plan.json');write(file,plan);console.log(JSON.stringify({...plan,planFile:file},null,2));return;}
  if(command==='apply'&&args.length===3&&args[0]==='--plan'&&args[2]==='--yes'){
    const result=await applyUpdate(read(args[1]),{confirmed:true});console.log(JSON.stringify(result,null,2));if(!result.ok)process.exitCode=1;return;
  }
  throw Error('Usage: node scripts/update.mjs plan | apply --plan FILE --yes');
}
if(process.argv[1]&&realpathSync(fileURLToPath(import.meta.url))===realpathSync(path.resolve(process.argv[1])))main().catch(error=>{console.error(redact(error.message));process.exitCode=1;});
