#!/usr/bin/env node
import { realpathSync } from 'node:fs';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {ROOT,read,write,semver,version,compare,locations,settings,marketplaceSource,githubRepo,tomlTable,latestRelease,contents,github,notesBetween,redact} from './common.mjs';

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
// Codex lists the version its marketplace offers, not the one installed, so read the installed folder.
function codexFolder(env,name,listed){
  const base=path.join(locations(env).codex,'plugins/cache/devdroid',name);
  const folders=fs.existsSync(base)?fs.readdirSync(base,{withFileTypes:true}).filter(e=>e.isDirectory()).map(e=>e.name):[];
  return path.join(base,folders.includes(listed)?listed:folders.length===1?folders[0]:listed||'local');
}
function codexPlugins(rows,env){
  if(!Array.isArray(rows.installed))throw Error('Unrecognized codex plugin list JSON; update Codex.');
  const plugins=rows.installed.filter(p=>p.marketplaceName==='devdroid').map(p=>{
    const root=codexFolder(env,p.name,p.version);
    return {name:p.name,id:p.pluginId,path:root,version:read(path.join(root,'.codex-plugin/plugin.json'),{}).version||p.version||'unnumbered',enabled:p.enabled};
  });
  // Codex stops listing an installed plugin its marketplace no longer offers, such as docs, which
  // the marketplace replaces with apple-docs and windows-docs; its settings table and cached copy remain, and `codex plugin remove` still removes it.
  const file=path.join(locations(env).codex,'config.toml'),config=fs.existsSync(file)?fs.readFileSync(file,'utf8'):'';
  const table=tomlTable(config,'plugins.docs@devdroid'),root=codexFolder(env,'docs');
  if(!plugins.some(p=>p.name==='docs')&&(Object.keys(table).length||fs.existsSync(path.dirname(root))))
    plugins.push({name:'docs',id:'docs@devdroid',path:root,version:read(path.join(root,'.codex-plugin/plugin.json'),{}).version||'unnumbered',enabled:table.enabled!==false});
  return plugins;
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
// The plugins each app's marketplace offers at a tag, by name.
const marketplaceFiles={claude:'.claude-plugin/marketplace.json',codex:'.agents/plugins/marketplace.json'};
async function tagOffers(repo,tag,providers,fetcher,env){
  const offers={};
  for(const {host} of providers){
    const names=JSON.parse(await contents(repo,marketplaceFiles[host],tag,fetcher,env)).plugins?.map(p=>p?.name);
    if(!Array.isArray(names)||!names.every(n=>typeof n==='string'))throw Error('No plugin list in '+marketplaceFiles[host]+' at '+tag);
    offers[host]=names;
  }
  return offers;
}
const docsNote='docs is now two plugins, apple-docs and windows-docs, so you only carry the one you use. The update installs the one for this machine (both on Linux); ask for the other anytime.';
function docsPlugins(platform){
  if(platform==='darwin')return ['apple-docs'];
  if(platform==='win32')return ['windows-docs'];
  if(platform==='linux')return ['apple-docs','windows-docs'];
  throw Error('docs migration supports macOS, Windows and Linux.');
}
export async function planUpdate({env=process.env,fetcher=fetch,platform=process.platform}={}){
  const config=settings(env),providers=await discover(env),repo=config.source||providers[0].repo;
  if(!config.source&&providers.some(p=>p.repo!==repo))throw Error('Claude Code and Codex use different devdroid sources. Choose DEVDROID_UPDATE_SOURCE explicitly.');
  // The oldest installed plugin decides which notes are new, not the core running this: after the
  // unnumbered release the core is installed once by hand, already on the latest version.
  const installed=providers.flatMap(p=>p.plugins).map(p=>semver.test(p.version)?p.version:'unnumbered').reduce((a,b)=>compare(a,b)<=0?a:b);
  const release=await latestRelease({repo,settings:config,fetcher,env});
  if(!release)throw Error('No eligible devdroid release found for this channel.');
  const changelog=release.changelog?release.notes:await contents(repo,'CHANGELOG.md',release.ref,fetcher,env);
  const notes=notesBetween(changelog,installed,release.latest);
  // Recovery names only a tag the source repository has, and returns each app to the plugins that
  // tag offers; both are read now so a failure needs no network. Without both it names no tag.
  const tagged=installed!=='unnumbered'&&await github(repo,'git/ref/tags/'+encodeURIComponent('v'+installed),fetcher,env).then(()=>true,()=>false);
  const installedOffers=tagged?await tagOffers(repo,'v'+installed,providers,fetcher,env).catch(()=>undefined):undefined;
  const installedTag=Boolean(installedOffers);
  if(compare(release.latest,installed)>0&&!notes)throw Error('CHANGELOG.md has no release notes between the installed and selected versions.');
  const migrations=providers.flatMap(p=>p.plugins.filter(x=>x.name==='docs').map(x=>({host:p.host,scope:x.scope,projectPath:x.projectPath,from:'docs',to:docsPlugins(platform)})));
  const migrationNotes=migrations.length&&!notes.includes(docsNote)?'\n\n'+docsNote:'';
  return {format:1,installed,installedTag,installedOffers,latest:release.latest,repo,ref:release.ref,channel:config.channel,notes:redact((notes||'Already on this version; verify plugins and runtimes.')+migrationNotes,env),providers,migrations,createdAt:Date.now()};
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
  // Codex has reported this path as installedPath and, in older releases, installed_path.
  const installedPath=added.installedPath||added.installed_path;
  if(!path.isAbsolute(installedPath||''))throw Error('Codex returned no installed path for '+plugin.id);
  plugin.path=installedPath;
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
// The marketplace source to register: the current one moved to the reviewed ref when it points at
// the same repository, else the chosen GitHub repository.
function pinnedSource(repo,ref,current){
  if(current&&githubRepo(current)===repo)return {...current,ref};
  return {source:'github',repo,ref};
}
const claudeAddArgument=source=>(source.source==='github'?source.repo:source.url)+'#'+source.ref;
// Neither host adds a marketplace again from another ref: Claude Code refuses a registration that
// differs from its declaration in user settings, and Codex refuses a second source. So the updater
// moves the declared ref first, then registers or refreshes it; a refused step puts the file back.
async function withRestore(file,change,step){
  const before=fs.existsSync(file)?fs.readFileSync(file):null;
  try{change();await step();}
  catch(error){if(before)fs.writeFileSync(file,before,{mode:0o600});else fs.rmSync(file,{force:true});throw error;}
}
async function pinClaude(plan,env){
  const dirs=locations(env),file=path.join(dirs.claude,'settings.json'),declared=read(file,{});
  const entry=declared.extraKnownMarketplaces?.devdroid,known=read(path.join(dirs.claude,'plugins/known_marketplaces.json'),{}).devdroid;
  const source=pinnedSource(plan.repo,plan.ref,entry?.source||known?.source);
  if(!['github','git'].includes(source.source))throw Error('Claude Code registers the devdroid marketplace from a '+source.source+' source; add it from its GitHub repository to update it.');
  await withRestore(file,()=>{if(entry)write(file,{...declared,extraKnownMarketplaces:{...declared.extraKnownMarketplaces,devdroid:{...entry,source}}});},async()=>{
    await run('claude',['plugin','marketplace','add',claudeAddArgument(source)],{env});
  });
  await run('claude',['plugin','marketplace','update','devdroid'],{env});
}
// Sets string keys in one TOML table, keeping every other line, comment and table as it was.
function setTomlKeys(text,table,values){
  const lines=text.split('\n'),name=table.split('.');
  const header=lines.findIndex(line=>{const m=line.match(/^\s*\[([^\]]+)\]\s*(?:#.*)?$/);return m&&m[1].split('.').map(s=>s.trim().replace(/^["'](.*)["']$/,'$1')).join('.')===name.join('.');});
  if(header<0)throw Error('No ['+table+'] table');
  let end=lines.findIndex((line,i)=>i>header&&/^\s*\[/.test(line));if(end<0)end=lines.length;
  for(const [key,value]of Object.entries(values)){
    const at=lines.findIndex((line,i)=>i>header&&i<end&&new RegExp('^\\s*'+key+'\\s*=').test(line));
    if(at>=0)lines[at]=key+' = '+JSON.stringify(value);else{lines.splice(header+1,0,key+' = '+JSON.stringify(value));end++;}
  }
  return lines.join('\n');
}
async function pinCodex(plan,env){
  const file=path.join(locations(env).codex,'config.toml'),text=fs.existsSync(file)?fs.readFileSync(file,'utf8'):'';
  const table=tomlTable(text,'marketplaces.devdroid');
  if(!table.source)await run('codex',['plugin','marketplace','add',plan.repo,'--ref',plan.ref],{env});
  else{
    if(table.source_type&&table.source_type!=='git')throw Error('Codex registers the devdroid marketplace from a '+table.source_type+' source; add it from its GitHub repository to update it.');
    const source=githubRepo(table)===plan.repo?table.source:`https://github.com/${plan.repo}.git`;
    await withRestore(file,()=>fs.writeFileSync(file,setTomlKeys(text,'marketplaces.devdroid',{source,ref:plan.ref}),{mode:0o600}),
      ()=>run('codex',['plugin','marketplace','upgrade','devdroid'],{env}));
    return;
  }
  await run('codex',['plugin','marketplace','upgrade','devdroid'],{env});
}
// What each app has once an update stops: what it lists, and in Codex every devdroid settings
// table too, because Codex stops listing a plugin its marketplace no longer offers. An app that
// cannot be read is taken as the update last left it.
async function afterFailure(env,fallback){
  let found=[];try{found=await discover(env);}catch{/* fall back to what the update last saw */}
  const codex=found.find(p=>p.host==='codex'),file=path.join(locations(env).codex,'config.toml');
  if(codex&&fs.existsSync(file)){
    const text=fs.readFileSync(file,'utf8');
    for(const m of text.matchAll(/^\s*\[plugins\.(?:"([^"]+@devdroid)"|'([^']+@devdroid)')\]/gm)){
      const id=m[1]||m[2];
      if(!codex.plugins.some(p=>p.id===id))codex.plugins.push({name:id.split('@')[0],id,enabled:tomlTable(text,'plugins.'+id).enabled!==false});
    }
  }
  return fallback.map(p=>found.find(f=>f.host===p.host)||p);
}
const listNames=names=>names.length<2?names[0]:names.slice(0,-1).join(', ')+' and '+names.at(-1);
// Following the recovery returns each app to the plugins it had before the update, as far as the
// installed release's tag offers them: plugins it had are updated back, or installed again when
// the update removed them (docs), and plugins it did not have are removed (dependencies the update
// installed, apple-docs and windows-docs, and the core when that tag has none). Each command
// matches the app's state when the update stopped, so each one succeeds.
function recovery(plan,current=plan.providers){
  if(plan.installed==='unnumbered'||!plan.installedTag||!plan.installedOffers)return `${plan.installed==='unnumbered'?'The unnumbered release':'The installed release'} has no tag to return to, so plugins this update changed stay on v${plan.latest}. Fix the reported problem, then run the update again. Keep the runtime backup until verified.`;
  const ref='v'+plan.installed,missing=new Set();
  const same=(a,b)=>a.id===b.id&&(a.scope||'')===(b.scope||'')&&(a.projectPath||'')===(b.projectPath||'');
  const scope=x=>` --scope ${x.scope}${x.projectPath?' (from '+x.projectPath+')':''}`;
  const steps=plan.providers.map(p=>{
    const offered=new Set(plan.installedOffers[p.host]||[]),keep=p.plugins.filter(x=>offered.has(x.name));
    for(const x of p.plugins)if(!offered.has(x.name))missing.add(x.name);
    const now=(current.find(c=>c.host===p.host)||p).plugins;
    // The core goes last, after the plugins that depend on it.
    const extra=now.filter(x=>!keep.some(k=>same(k,x))).sort((a,b)=>(a.name==='devdroid')-(b.name==='devdroid'));
    if(p.host==='claude'){
      const commands=[];
      for(const k of keep){
        const found=now.find(x=>same(x,k));
        if(!found){commands.push('claude plugin install '+k.id+scope(k));if(k.enabled===false)commands.push('claude plugin disable '+k.id+scope(k));}
        else{commands.push('claude plugin update '+k.id+scope(k));if(found.enabled!==k.enabled)commands.push(`claude plugin ${k.enabled===false?'disable':'enable'} ${k.id}${scope(k)}`);}
      }
      for(const x of extra)commands.push('claude plugin uninstall '+x.id+scope(x));
      return `Claude Code: set extraKnownMarketplaces.devdroid.source.ref to "${ref}" in its settings.json if it is declared there, then run claude plugin marketplace add ${p.repo}#${ref}; claude plugin marketplace update devdroid; `+commands.join('; ');
    }
    return `Codex: set ref = "${ref}" under [marketplaces.devdroid] in config.toml, then run codex plugin marketplace upgrade devdroid; `+[...extra.map(x=>'codex plugin remove '+x.id),...keep.map(x=>'codex plugin add '+x.id+(x.enabled===false?` (it was disabled: set enabled = false under [plugins."${x.id}"] in config.toml afterwards)`:''))].join('; ');
  });
  const names=[...missing].sort((a,b)=>(b==='devdroid')-(a==='devdroid')).map(n=>n==='devdroid'?'devdroid core':n);
  // The pin holds each app on a tag without the core, so updating again starts by taking it out.
  const hosts=plan.providers.map(p=>p.host),claude=plan.providers.find(p=>p.host==='claude');
  const again=missing.has('devdroid')?` To update again later, take the ref these steps set back out of ${[hosts.includes('claude')&&'settings.json',hosts.includes('codex')&&'config.toml'].filter(Boolean).join(' and ')}, then install the core again: `+[claude&&`in Claude Code, run claude plugin marketplace add ${claude.repo}, claude plugin marketplace update devdroid and claude plugin install devdroid@devdroid --scope user`,hosts.includes('codex')&&'in Codex, run codex plugin marketplace upgrade devdroid and codex plugin add devdroid@devdroid'].filter(Boolean).join('; ')+'. Then update as usual.':'';
  const gone=names.length?` ${ref} has no ${listNames(names)}, so these steps remove ${names.length>1?'them':'it'}.${again}`:'';
  return `To return plugins to ${ref}, pin the devdroid marketplace back to ${ref} in each app, then put back the plugins it had before this update.${gone} `+steps.join(' | ')+'. Keep the runtime backup until verified.';
}
export async function applyUpdate(plan,{env=process.env,confirmed=false,platform=process.platform}={}){
  if(!confirmed)throw Error('Review the release notes and confirm before applying (apply --plan FILE --yes).');
  if(plan.format!==1||!Array.isArray(plan.providers)||!plan.providers.length||!/^[\w.-]+\/[\w.-]+$/.test(plan.repo)||typeof plan.ref!=='string'||plan.ref.startsWith('-')||/[\r\n\0]/.test(plan.ref))throw Error('Invalid update plan.');
  if(plan.installed!=='unnumbered')version(plan.installed);version(plan.latest);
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
    const installedRuntimes=runtimes(env);
    for(const runtime of installedRuntimes)if(!sourceFor(providers,runtime.kind))throw Error('No installed '+runtime.kind+' plugin for its existing runtime.');
    for(const kind of ['sign-in','text'])if(!installedRuntimes.some(r=>r.kind===kind))skipped.push(kind+' runtime not installed');
    // Pin the reviewed ref so a newer commit cannot silently replace the approved release.
    for(const provider of providers){
      const host=provider.host;
      if(host==='claude')await pinClaude(plan,env);else await pinCodex(plan,env);
      for(const plugin of provider.plugins.filter(p=>p.name!=='docs')){
        if(host==='claude')await run(host,['plugin','update',plugin.id,'--scope',plugin.scope],{env,cwd:plugin.projectPath});
        else await addCodex(plugin,env);
        completed.push(host+':'+plugin.id);
      }
      if(host==='claude')provider.plugins=claudePlugins(await run(host,['plugin','list','--json'],{env,json:true}));
      // A plugin left on another version stops the update here, before docs moves or the next app changes.
      for(const plugin of provider.plugins.filter(p=>p.name!=='docs'))if(manifestVersion(plugin.path,host)!==plan.latest)throw Error(`${host} ${plugin.id} did not install v${plan.latest}; runtimes were not changed.`);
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
    // Like the runtimes, career is checked once it is set up; its setup writes the workspace settings.
    const career=sourceFor(providers,'career');
    if(career&&fs.existsSync(path.join(dirs.career,'settings.json')))doctors.push({plugin:'career',result:await run('python3',[path.join(career,'tools/doctor.py')],{env,json:true,timeout:120000})});
    else if(career)skipped.push('career not set up');
    let signInReview=sourceFor(providers,'sign-in')?{count:0,logins:[]}:undefined;
    const signIn=installedRuntimes.find(r=>r.kind==='sign-in');
    if(signIn){
      const {data}=await runtimeCommand(signIn,'review-needed',providers,env);
      if(!Number.isSafeInteger(data?.count)||data.count<0||!Array.isArray(data.logins)||data.count!==data.logins.length)throw Error('sign-in returned an invalid review inventory');
      signInReview={...data,...(data.count?{prompt:`${data.count} logins need a one-time check after this update; check them now?`}:{})};
    }
    const signInMigrations=doctors.find(d=>d.plugin==='sign-in')?.result.data?.extensionMigrations;
    const migrationReport=signInMigrations?.length?{signInMigrations}:{};
    write(path.join(dirs.cache,'last-update.json'),{ok:true,version:plan.latest,backup,completed,doctors,skipped,signInReview,...migrationReport});
    fs.rmSync(path.join(dirs.cache,'update.json'),{force:true});
    // Cleanup follows publication and every health check. Cleanup failures must not roll back a healthy release.
    for(const {runtime,backup:keep} of textInstalls){
      try{pruned.push({account:runtime.account,...await runtimeCommand(runtime,'prune-backups',providers,env,keep?['--keep-backup',keep]:[])});}
      catch(error){pruned.push({account:runtime.account,error:redact(error.message,env)});}
    }
    return {ok:true,pruned,message:signInMigrations?.length?`Updated to v${plan.latest}; ${signInMigrations.length} login extension migrations need attention. See signInMigrations; those logins remain blocked`:'all good on v'+plan.latest,backup,completed,doctors,skipped,reload,signInReview,...migrationReport};
  }catch(error){
    const rollbackErrors=[];
    for(const saved of [...backups].reverse()){
      try{await stop(saved,providers,options);restoreRuntime(saved);}catch(e){rollbackErrors.push(saved.kind+': '+e.message);}
    }
    for(const runtime of stopped){
      try{await start(runtime,providers,options);const previous=providers.map(p=>({...p,plugins:p.plugins.map(x=>({...x,path:x.name===runtime.kind?path.join(runtime.root,'runtime'):x.path}))}));await health(runtime,previous,env);}
      catch(e){rollbackErrors.push(runtime.kind+(runtime.account?' '+runtime.account:'')+': '+e.message);}
    }
    const result={ok:false,error:redact(error.message,env),rolledBack:backups.length>0&&rollbackErrors.length===0,rollbackErrors:rollbackErrors.map(e=>redact(e,env)),backup,completed,doctors,skipped,recovery:recovery(plan,await afterFailure(env,providers||plan.providers)),reload};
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
