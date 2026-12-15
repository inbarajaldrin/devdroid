#!/usr/bin/env node
const fs = require('node:fs');
const pinnable = file => file && /[\\/]\.(?:claude|codex)[\\/]plugins[\\/]cache[\\/]/.test(file) ? undefined : file;
const os = require('node:os');
const path = require('node:path');
const { promisify } = require('node:util');
const { execFile, spawn } = require('node:child_process');
const { read, write } = require('../engine/lib/store.cjs');
const { validate, hostOK } = require('../engine/lib/rules.cjs');
const { insist } = require('../engine/lib/errors.cjs');
const { request, remote } = require('../engine/lib/client.cjs');
const { convert, parseEnv } = require('../engine/lib/convert.cjs');
const { accountDirectory, runtimeDirectory } = require('../engine/lib/account.cjs');
const { ensureSocketFree } = require('../engine/lib/socket.cjs');
const { locateAsk } = require('../engine/lib/ask.cjs');
const services = require('../engine/lib/service.cjs');
const {createRequire}=require('node:module');
const {literals}=require('../engine/lib/dependencies.cjs');
const run = promisify(execFile);
const plugin = path.resolve(__dirname, '..');
function sourceHashes(folder){
  const result={},hash=require('node:crypto').createHash;
  function visit(dir){for(const entry of fs.readdirSync(dir,{withFileTypes:true})){if(['node_modules','bin','__pycache__'].includes(entry.name))continue;const file=path.join(dir,entry.name);if(entry.isDirectory())visit(file);else if(entry.isFile())result[path.relative(folder,file)]=hash('sha256').update(fs.readFileSync(file)).digest('hex');}}
  visit(folder);return result;
}
function entrances(directory, missingOnly = false) {
  const bin = path.join(directory,'runtime/bin'); fs.mkdirSync(bin,{recursive:true,mode:0o700});
  const quote = s => "'" + s.replaceAll("'", "'\\''") + "'";
  for (const [name,script,args] of [['text-relay','text.cjs','request --relay'],['text-setup','setup.cjs','"$@"']]) {
    const file = path.join(bin,name);
    if (missingOnly && fs.existsSync(file)) continue;
    fs.writeFileSync(file,`#!/bin/sh\nexec ${quote(process.execPath)} ${quote(path.join(directory,'runtime/scripts',script))} ${args}\n`,{mode:0o700});
  }
}
function configOK(c) {
  require('../engine/lib/timing.cjs').validate(c || {}, insist);
  // Messages are labelled with the platform's name unless the user chose another label.
  if (c && c.aiPrefix === undefined) c.aiPrefix = 'devdroid — ';
  insist(c && hostOK(c.host) && hostOK(c.homeHost) && /@(s\.whatsapp\.net|lid)$/.test(c.ownerChat || '') && (!c.noticeChat || /@g\.us$/.test(c.noticeChat)) && (!c.othersAccount || /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$/.test(c.othersAccount)) && Array.isArray(c.owners) && c.owners.length && c.aiPrefix,
    'INVALID_CONFIG', 'Config needs host, homeHost, ownerChat JID and owners JIDs; a noticeChat must be a group; othersAccount names an account');
  insist(c.owners.every(j => typeof j === 'string' && /@(s\.whatsapp\.net|lid)$/.test(j)) && typeof c.aiPrefix === 'string' && !!c.aiPrefix.trim(), 'INVALID_CONFIG', 'User identities need JIDs and AI prefix must be visible text');
  insist(!c.machines || Array.isArray(c.machines) && c.machines.length > 0 && c.machines.every(hostOK) && c.machines.includes(c.host), 'INVALID_CONFIG', 'machines must include this host');
  insist(!c.linkedVia || hostOK(c.linkedVia) && c.linkedVia !== c.host, 'INVALID_CONFIG', 'linkedVia must be a different SSH alias');
  insist(!c.userChat || /@(s\.whatsapp\.net|lid|g\.us)$/.test(c.userChat), 'INVALID_CONFIG', 'userChat must be an exact user-selected chat JID');
  insist((c.proxyReceivers || []).every(hostOK) && !(c.proxyReceivers || []).includes(c.host), 'INVALID_CONFIG', 'Invalid proxyReceivers');
  if(c.account!==undefined)accountDirectory('/unused',c.account);
  insist(c.linger===undefined || typeof c.linger==='boolean','INVALID_CONFIG','linger must save the user’s yes/no choice');
  insist(c.sendTimeoutMs===undefined || Number.isInteger(c.sendTimeoutMs)&&c.sendTimeoutMs>0&&c.sendTimeoutMs<=60000,'INVALID_CONFIG','sendTimeoutMs must be 1–60000 milliseconds');
  insist(c.timerNoticeMinutes===undefined || Number.isInteger(c.timerNoticeMinutes)&&c.timerNoticeMinutes>=0,'INVALID_CONFIG','timerNoticeMinutes must be a nonnegative whole number');
  return c;
}
function installedAccounts(root){
  const folder=path.join(root,'accounts');
  return fs.existsSync(folder)?fs.readdirSync(folder,{withFileTypes:true}).filter(e=>e.isDirectory() && fs.existsSync(path.join(folder,e.name,'config.json'))).map(e=>e.name):[];
}
function inferAccountRoute(main,root,account){
  if(!main || main.othersAccount)return main;
  const others=[...new Set([...installedAccounts(root),...(account==='main'?[]:[account])])];
  insist(others.length<=1,'OTHERS_ACCOUNT_AMBIGUOUS','Set othersAccount in the main config to the chosen own-number account before installing with multiple secondary accounts');
  return others.length?{...configOK(main),othersAccount:others[0]}:main;
}
function publishInstallation(root,work){
  const lock=path.join(root,'.install.lock');
  try{fs.mkdirSync(lock,{mode:0o700});}catch(e){insist(e.code!=='EEXIST','INSTALL_BUSY','Another installation owns '+lock+'; retry after it finishes, or inspect an interrupted installation before removing its lock');throw e;}
  try{return work();}finally{fs.rmdirSync(lock);}
}
// Count file bytes without following links, including links inside a backup.
function backupBytes(file){
  const stat=fs.lstatSync(file);
  if(stat.isSymbolicLink())return 0;
  return stat.isDirectory()?fs.readdirSync(file).reduce((sum,name)=>sum+backupBytes(path.join(file,name)),0):stat.isFile()?stat.size:0;
}
function pruneBackups(directory,keepBackup){
  const report={count:0,bytes:0};
  const backups=fs.readdirSync(directory,{withFileTypes:true})
    .filter(e=>e.isDirectory() && /^runtime-backup-[0-9]+$/.test(e.name))
    .map(e=>({name:e.name,time:BigInt(e.name.slice('runtime-backup-'.length))}))
    .sort((a,b)=>a.time>b.time?-1:a.time<b.time?1:a.name.localeCompare(b.name));
  const keep=new Set(backups.slice(0,3).map(e=>e.name));
  if(keepBackup)keep.add(path.basename(keepBackup));
  for(const {name} of backups){
    if(keep.has(name))continue;
    const file=path.join(directory,name);
    try{const bytes=backupBytes(file);fs.rmSync(file,{recursive:true});report.count++;report.bytes+=bytes;}
    catch(e){(report.errors||=[]).push({name,error:e.message});}
  }
  return report;
}
async function install({ directory, config, bundle, execute = run, env = process.env, upgrade = false, migration, platform = process.platform }) {
  services.definition({directory,platform});
  if (migration) {
    config = { ...migration.config, ...config, owners: [...new Set([...(migration.config?.owners || []), ...(config.owners || [])])], legacyTargets: { ...migration.legacyTargets, ...config.legacyTargets } };
    bundle ||= migration.bundle;
  }
  configOK(config); bundle=require('../engine/lib/rules.cjs').validateWiring(config,validate(bundle));
  const existing = fs.existsSync(path.join(directory, 'runtime')),saved=fs.existsSync(path.join(directory,'config.json')) || fs.existsSync(path.join(directory,'rules.json')) || fs.existsSync(path.join(directory,'state.json'));
  insist(!(existing||saved) || upgrade, 'ALREADY_INSTALLED', 'Saved installation exists; use --upgrade to preserve its rules and state');
  if(existing && upgrade){
    const baseline=read(path.join(directory,'source-manifest.json'),null);
    insist(baseline,'RUNTIME_BASELINE_MISSING','No source baseline exists; inspect and merge this runtime in place before upgrading');
    const current=sourceHashes(path.join(directory,'runtime')),changed=[...new Set([...Object.keys(baseline),...Object.keys(current)])].filter(n=>baseline[n]!==current[n]);
    insist(!changed.length,'CUSTOMIZED_RUNTIME','Preserve and merge user changes in place before upgrading: '+changed.join(', '));
  }
  const account=config.account || 'main',runtimeRoot=account==='main'?directory:path.resolve(directory,'../..');
  const mainFile=path.join(runtimeRoot,'config.json');
  const configFile=path.join(directory,'config.json'),before=read(configFile,{});
  inferAccountRoute(account==='main'?{...before,...config}:read(mainFile,null),runtimeRoot,account);
  // A path inside an installed plugin copy changes with every plugin update, so it is looked up at start instead of saved.
  const dependency=locateAsk(env),askScript=pinnable(dependency);
  require('../engine/lib/machines.cjs').machines({
    home: env.HOME || os.homedir(), localHost: config.host,
    add: [config.host, config.homeHost, ...(config.machines || [])], legacyConfig: config
  });
  if(!fs.existsSync(path.join(directory,'rules.json'))){
    const agents=require('../engine/lib/agents.cjs');
    bundle=await agents.pinSavedRules(bundle,{rules:[]},()=>agents.roster(require('../engine/lib/machines.cjs').textHosts(config),config.host,execute,dependency,{agentAsleepHours:config.agentAsleepHours}));
  }
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
  fs.chmodSync(directory,0o700);
  const stage = fs.mkdtempSync(path.join(directory, 'install-'));
  try {
    for (const name of ['engine', 'skills', 'scripts', '.claude-plugin','LICENSE']) if(fs.existsSync(path.join(plugin,name)))fs.cpSync(path.join(plugin, name), path.join(stage, name), { recursive: true, filter: p => !p.split(path.sep).includes('node_modules') && !p.split(path.sep).includes('__pycache__') });
    await execute('npm', ['ci', '--no-audit', '--no-fund'], { cwd: path.join(stage, 'engine/baileys'), maxBuffer: 1024 * 1024 });
    await execute(process.execPath,[path.join(stage,'engine/baileys/durable.cjs'),'--verify',path.join(stage,'engine/baileys/node_modules/baileys')]);
    const {backup,service}=publishInstallation(runtimeRoot,()=>{
      // Re-read under the root lock: staging cannot overwrite choices made while npm ran.
      const current=read(configFile,{}),merged={...current};
      for(const [key,value] of Object.entries(config))if(JSON.stringify(current[key])===JSON.stringify(before[key]))merged[key]=value;
      const main=account==='main'?merged:read(mainFile,null),mainUpdate=inferAccountRoute(main,runtimeRoot,account);
      config=configOK(account==='main'?mainUpdate:merged);
      const backup=existing?path.join(directory,'runtime-backup-'+Date.now()):null;
      if(backup)fs.renameSync(path.join(directory,'runtime'),backup);
      fs.renameSync(stage,path.join(directory,'runtime'));
      entrances(directory);
      write(configFile,{...config,runtimeRoot,askScript});
      if(account!=='main' && mainUpdate!==main)write(mainFile,mainUpdate);
      write(path.join(directory,'source-manifest.json'),sourceHashes(path.join(directory,'runtime')));
      if(!fs.existsSync(path.join(directory,'rules.json')))write(path.join(directory,'rules.json'),bundle);
      if(!fs.existsSync(path.join(directory,'state.json')) && migration)write(path.join(directory,'state.json'),{inbound:{},sent:migration.sent || {},deliveries:{},drafts:{},homes:{},hints:{}});
      return {backup,service:services.stage({directory,account,platform,linger:config.linger,env:{...env,ASK_SCRIPT:askScript}})};
    });
    if(upgrade){try{service.interactive=await services.makeInteractive({directory,account,platform,linger:config.linger,env:{...env,ASK_SCRIPT:askScript},execute});}catch(e){service.interactive={changed:false,error:e.message};}}
    const pruned=env.TEXT_DEFER_BACKUP_PRUNE==='1' || service.interactive?.error
      ? {count:0,bytes:0,deferred:true}
      : publishInstallation(runtimeRoot,()=>pruneBackups(directory,backup));
    return { ok: true, directory, backup, pruned, service, serviceInstalled: false, linked: false };
  } finally { fs.rmSync(stage, { recursive: true, force: true }); }
}
async function doctor({ directory, roundTripId, call = request, forward = remote, execute = run, platform = process.platform, env = process.env, rulesTimeoutMs = 2000, rulesBudgetMs = 5000 }) {
  const issues=[];let config;
  for(const [name,check] of [['config.json',configOK],['rules.json',validate]])try{const value=check(read(path.join(directory,name),null));if(name==='config.json')config=value;}catch(e){issues.push({code:e.code || 'INVALID_INPUT',file:path.join(directory,name),error:e.message});}
  if(config && !issues.length)try{const bundle=read(path.join(directory,'rules.json'),null),canonical=require('../engine/lib/rules.cjs').validateWiring(config,bundle);if(JSON.stringify(bundle)!==JSON.stringify(canonical))issues.push({code:'OWNER_RULE_ALIAS',file:path.join(directory,'rules.json'),error:'Use the canonical ownerChat address for the user rule; its other address belongs in aliases.'});}catch(e){issues.push({code:e.code || 'INVALID_WIRING',file:path.join(directory,'rules.json'),error:e.message});}
  if(issues.length)return {ok:false,checks:{config:!!config,rules:!issues.some(i=>i.file.endsWith('rules.json')),runtime:false},issues,failures:[],next:'Repair the reported files in place, preserving user changes, then run doctor again.'};
  const creds = read(path.join(directory, 'auth/creds.json'), {});
  // Two numbers on one machine need the main config to name the other account, or its notices and replies have no route.
  if(!config.linkedVia && (config.account || 'main')==='main'){
    const others=installedAccounts(directory);
    if(others.length && !others.includes(config.othersAccount))issues.push({code:'OTHERS_ACCOUNT_MISSING',file:path.join(directory,'config.json'),error:'This machine runs the account'+(others.length>1?'s ':' ')+others.join(', ')+' beside the agent number, but config.json names '+(config.othersAccount?'"'+config.othersAccount+'"':'no othersAccount')+'. Set othersAccount to the account that is the person’s own number, then repair.'});
  }
  // Every linked account must share the home's exact bundle before replicated changes can prepare.
  const accountDirectories=[directory,...((config.account || 'main')==='main'?installedAccounts(directory).map(a=>accountDirectory(directory,a)):[])];
  const rulesDeadline=Date.now()+rulesBudgetMs;
  const compareRules=async folder=>{
    const file=path.join(folder,'rules.json');let current;
    try{
      current=configOK(read(path.join(folder,'config.json'),null));
      if(!current.linkedVia || current.host===current.homeHost)return;
      const bundle=require('../engine/lib/rules.cjs').canonicalRules(current,validate(read(file,null)));
      const timeoutMs=Math.min(rulesTimeoutMs,rulesDeadline-Date.now());
      insist(timeoutMs>0,'RULES_CHECK_FAILED','The shared rule diagnostic budget was exhausted');
      let timer,home;
      try{
        home=await Promise.race([
          forward(current.homeHost,{cmd:'rules-get',account:current.account || 'main'},undefined,{timeoutMs}),
          new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('The home rule diagnostic timed out')),timeoutMs);})
        ]);
      }finally{clearTimeout(timer);}
      insist(home?.ok,'RULES_CHECK_FAILED',home?.error || 'The home returned no rules');
      validate(home.bundle);
      if(JSON.stringify(bundle)!==JSON.stringify(home.bundle))issues.push({code:'RULES_MISMATCH',file,account:current.account || 'main',homeHost:current.homeHost,error:'Account '+(current.account || 'main')+' rules differ from '+current.homeHost+'. Back up '+file+' and inspect both bundles; reconcile this account’s rules.json with the home’s reviewed bundle on every machine, then run doctor before changing rules. A rules-set proposal cannot repair a base mismatch (RULE_CONFLICT).'});
    }catch(e){issues.push({code:'RULES_CHECK_FAILED',file,account:current?.account || 'main',error:'Could not compare rules with '+(current?.homeHost || 'the home')+': '+e.message+'. Restore access or repair this account’s files, then run doctor again.'});}
  };
  // Two independent reads at a time share one budget; local diagnostics cannot queue behind SSH defaults.
  let nextAccount=0;
  await Promise.all(Array.from({length:Math.min(2,accountDirectories.length)},async()=>{
    while(nextAccount<accountDirectories.length)await compareRules(accountDirectories[nextAccount++]);
  }));
  for(const file of require('../engine/lib/auth.cjs').inspect(path.join(directory,'auth')))issues.push({code:'AUTH_PERMISSIONS',file,error:'Credentials must be owner-only (directory 0700, files 0600). Tighten their modes before linking.'});
  let service;
  try { service = await call(path.join(directory, 'engine.sock'), { cmd: 'ping' }); } catch (e) { service = { ok: false, error: e.message }; }
  const state = read(path.join(directory, 'state.json'), { inbound: {}, deliveries: {}, sent: {} });
  const manager = await services.inspect({ directory, account: config.account, execute, platform,env,linger:config.linger,askScript:config.askScript });
  if(platform==='linux' && !manager.lingering && config.linger!==false)issues.push({code:'LINGER_DISABLED',error:manager.next || 'Could not verify lingering. The service may stop after logout.'});
  if(manager.code==='NODE_MISSING')issues.push({code:manager.code,error:manager.error});
  const activated=services.registered({directory,account:config.account,platform,env});
  if(manager.staleAskOverride || fs.existsSync(activated) && fs.readFileSync(activated,'utf8').includes('ASK_SCRIPT') && !fs.readFileSync(activated,'utf8').includes(config.askScript || 'NO_CONFIGURED_ASK'))issues.push({code:'SERVICE_ENV_STALE',file:activated,error:'Activated service overrides /ask with an old path. Update that override or re-register the staged service with the user present; no reload was performed.'});
  let dependency;
  try { dependency = require('../engine/lib/ask.cjs').resolveAsk(config,env); } catch (e) { issues.push({ code: e.code, error: e.message }); }
  if(dependency){const flags=new Set([...fs.readFileSync(dependency,'utf8').matchAll(/^\s*\w+\.add_argument\(["'](--[^"']+)["']/gm)].map(m=>m[1]));const missing=['--name','--start','--outcome','--exact','--mid-turn','--worker-receipt','--worker-stream','--worker-input'].filter(f=>!flags.has(f));if(missing.length)issues.push({code:'ASK_CAPABILITY',error:'Update the separate /ask dependency; missing '+missing.join(', ')});}
  if(dependency)try {
    const {stdout=''}=await execute('python3',[dependency,'--help'],{env,timeout:5000,maxBuffer:262144});
    const flags=new Set(stdout.match(/--[a-z][a-z-]+\b/g) || []);
    const missing=['--inspect','--exact','--context-file','--compaction-only','--since','--briefing-marker'].filter(flag=>!flags.has(flag));
    if(missing.length)issues.push({code:'ASK_OUTDATED',file:dependency,error:'Resolved /ask lacks inspection flags: '+missing.join(', '),fix:'deploy the plugins to this machine'});
  } catch(e) { issues.push({code:'ASK_OUTDATED',file:dependency,error:'Could not probe /ask inspection support: '+String(e.stderr || e.message).trim().slice(0,500),fix:'deploy the plugins to this machine'}); }
  const runtime = path.join(directory,'runtime');
  if (!fs.existsSync(runtime)) issues.push({code:'RUNTIME_MISSING', file:runtime});
  else {
    async function check(folder) {
      for (const entry of fs.readdirSync(folder,{withFileTypes:true})) {
        if (['node_modules','.git','__pycache__'].includes(entry.name)) continue;
        const file = path.join(folder,entry.name);
        if (entry.isDirectory()) await check(file);
        else if (/\.(cjs|mjs|js)$/.test(file)) try {
          await execute(process.execPath,['--check',file],{timeout:10000,maxBuffer:262144});
          const source=fs.readFileSync(file,'utf8'),deps=createRequire(file);
          for(const spec of literals(source))try{deps.resolve(spec);}catch(e){issues.push({code:spec.startsWith('.') || !['baileys','pino','sharp','qrcode-terminal','link-preview-js'].includes(spec)?'CUSTOMIZATION_BROKEN':'DEPENDENCIES_MISSING',file,error:'Cannot resolve '+spec+': '+e.message});}
        }
        catch (e) { issues.push({code:'CUSTOMIZATION_BROKEN',file,error:e.stderr || e.message}); }
      }
    }
    await check(runtime);
    for (const name of ['text-relay','text-setup']) {
      const file=path.join(runtime,'bin',name);
      if (!fs.existsSync(file)) issues.push({code:'ENTRANCE_MISSING',file});
      else try { await execute('/bin/sh',['-n',file],{timeout:5000,maxBuffer:262144}); }
      catch(e) { issues.push({code:'CUSTOMIZATION_BROKEN',file,error:e.stderr || e.message}); }
      if(fs.existsSync(file)){const executable=fs.readFileSync(file,'utf8').match(/^exec '([^']+)'/m)?.[1];if(executable)try{fs.accessSync(executable,fs.constants.X_OK);}catch{issues.push({code:'NODE_MISSING',file,error:'Entrance executable is missing: '+executable});}}
    }
    for(const name of ['package.json','package-lock.json'])try { read(path.join(runtime,'engine/baileys',name),null) || insist(false,'DEPENDENCY_MANIFEST','Missing dependency manifest'); }
    catch (e) { issues.push({code:'DEPENDENCY_MANIFEST',file:path.join(runtime,'engine/baileys',name),error:e.message}); }
    if (!fs.existsSync(path.join(runtime,'engine/baileys/node_modules/baileys'))) issues.push({code:'DEPENDENCIES_MISSING',error:'Run setup repair to install the runtime dependencies'});
    else try{await execute('npm',['ls','--omit=dev','--json'],{cwd:path.join(runtime,'engine/baileys'),timeout:10000,maxBuffer:262144});}catch(e){issues.push({code:e.code===1?'DEPENDENCIES_MISSING':'DEPENDENCY_CHECK_FAILED',error:e.stderr || e.message});}
    if(fs.existsSync(path.join(runtime,'engine/baileys/durable.cjs'))) {
      const receiver=path.join(runtime,'engine/baileys/node_modules/baileys/lib/Socket/messages-recv.js');
      if(!fs.existsSync(receiver) || !fs.readFileSync(receiver,'utf8').includes('textDurableIntake: true'))issues.push({code:'DEPENDENCIES_MISSING',file:receiver,error:'The durable intake hook is missing; setup repair reinstalls dependencies with the checked hook'});
    }
  }
  for(const [name,source] of Object.entries(services.definition({directory,account:config.account,platform,env}).templates)){
    const file=path.join(directory,'service',name);if(!fs.existsSync(file))continue;
    const contents=fs.readFileSync(file,'utf8');if(name.endsWith('.service')?!/^\[Service\]$/m.test(contents)||!/^ExecStart=.+$/m.test(contents):!contents.includes('<plist')||!contents.includes('<key>ProgramArguments</key>'))issues.push({code:'SERVICE_TEMPLATE_BROKEN',file,error:'Repair the customized service definition in place; it was preserved.'});
    const executable=name.endsWith('.service')?contents.match(/^ExecStart="([^"]+)"/m)?.[1]:contents.match(/<key>ProgramArguments<\/key><array><string>([^<]+)<\/string>/)?.[1];
    if(executable)try{fs.accessSync(executable.replaceAll('%%','%').replaceAll('$$','$').replaceAll('&amp;','&').replaceAll('&quot;','"'),fs.constants.X_OK);}catch{issues.push({code:'NODE_MISSING',file,error:'Service executable is missing: '+executable});}
  }
  const failures = Object.values(state.failures || {}).filter(f => ['held','resending','retrying','released-uncertain','attempting'].includes(f.status));
  const receipt = roundTripId ? Object.values(state.deliveries || {}).find(d => d.replyTo === roundTripId && d.receipt && !d.receipt.verifiedBy && d.responseReceipt?.ok && !d.responseReceipt.verifiedBy && state.sent?.[d.responseReceipt.id]?.status === 'sent') : null;
  const checks = { config: true, rules: !issues.some(i=>['RULES_MISMATCH','RULES_CHECK_FAILED'].includes(i.code)), link: config.linkedVia ? !!service.linked : !!(creds.me?.id && creds.account), service: !!service.ok && !!service.ready,
    manager: !!manager.ok, runtime: !issues.length, roundTrip: roundTripId ? !!receipt : 'not-verified' };
  return { ok: checks.link && checks.service && checks.manager && checks.runtime && checks.roundTrip === true, checks, manager, engine:service, dependency, issues,
    failures: failures.map(({id,status,message,error,notice,noticeError,acceptance,evidence,file,deliveryId}) => ({id,status,message,error,notice,noticeError,acceptance,evidence,file,deliveryId})),
    next: receipt ? 'Matched inbound /ask receipt found; confirm the agent’s actual reply in the live chat.' : 'With the user present, send a unique stamped probe, swipe-reply from the phone, then pass its inbound message id as --round-trip. Doctor never sends a message.' };
}
async function resumePoint({directory,now=Date.now}){
  await ensureSocketFree(path.join(directory,'engine.sock'));
  const file=path.join(directory,'state.json'),state=read(file,{inbound:{},sent:{},deliveries:{},drafts:{},homes:{},hints:{}});
  // Reactivation records an observation, never a new boundary that could discard unhandled input.
  state.reactivatedAt=now();write(file,state);
  return {ok:true,resumePoint:state.reactivatedAt/1000,serviceChanged:false};
}
async function repair(options) {
  const { directory, execute = run, env = process.env, platform = process.platform } = options;
  const before = await doctor(options);
  const config = configOK(read(path.join(directory,'config.json'),null));
  const askScript = pinnable(locateAsk({ ...env, ASK_SCRIPT: env.ASK_SCRIPT || (fs.existsSync(config.askScript || '') ? config.askScript : undefined) }));
  // Repair plumbing around the installed source, preserving every customization.
  const runtime = path.join(directory,'runtime');
  insist(fs.existsSync(path.join(runtime,'engine/baileys/package-lock.json')), 'RUNTIME_MISSING', 'Install a runtime before repairing it');
  const blockers = before.issues.filter(i => !['DEPENDENCIES_MISSING','ASK_MISSING','ENTRANCE_MISSING','SERVICE_ENV_STALE'].includes(i.code));
  if (blockers.length) return {ok:false,before,issues:blockers,next:'Repair the reported files in place, preserving the user’s changes, then run repair and doctor again. No held message was resent.'};
  let dependencyBackup;
  if(before.issues.some(i=>i.code==='DEPENDENCIES_MISSING')){
    const engine=path.join(runtime,'engine/baileys'),stage=fs.mkdtempSync(path.join(directory,'repair-dependencies-'));
    try{
      for(const name of ['package.json','package-lock.json','durable.cjs'])if(fs.existsSync(path.join(engine,name)))fs.copyFileSync(path.join(engine,name),path.join(stage,name));
      await execute('npm',['ci','--no-audit','--no-fund'],{cwd:stage,maxBuffer:1024*1024});
      if(fs.existsSync(path.join(stage,'durable.cjs')))await execute(process.execPath,[path.join(stage,'durable.cjs'),'--verify',path.join(stage,'node_modules/baileys')]);
      insist(fs.existsSync(path.join(stage,'node_modules')),'DEPENDENCY_INSTALL_FAILED','npm did not create dependencies; original runtime remains intact');
      if(fs.existsSync(path.join(engine,'node_modules'))){dependencyBackup=path.join(directory,'dependencies-backup-'+Date.now());fs.renameSync(path.join(engine,'node_modules'),dependencyBackup);}
      fs.renameSync(path.join(stage,'node_modules'),path.join(engine,'node_modules'));
    }finally{fs.rmSync(stage,{recursive:true,force:true});}
  }
  write(path.join(directory,'config.json'),{...config,askScript});
  entrances(directory,true);
  const service = services.stage({directory,account:config.account,platform,linger:config.linger,env:{...env,ASK_SCRIPT:askScript}});
  // An engine running as a background job is made interactive and reloaded, so agents it starts can ask on screen.
  try{service.interactive=await services.makeInteractive({directory,account:config.account,platform,linger:config.linger,env:{...env,ASK_SCRIPT:askScript},execute});}catch(e){service.interactive={changed:false,error:e.message};}
  const after = await doctor({...options,execute,env,platform});
  let notices;
  if (after.checks.runtime && after.checks.service && after.failures.some(f=>f.notice !== 'sent')) {
    try { notices=await (options.call || request)(path.join(directory,'engine.sock'),{cmd:'failure-notices'}); }
    catch(e) { notices={ok:false,error:e.message}; }
  }
  return {ok:after.checks.runtime && notices?.ok !== false,before,after,service,dependencyBackup,notices,next:'Repair preserves source and custom service settings. It reports held failures privately without releasing their work. Linking needs the user present. On macOS, repair can reload this runtime’s installed service to apply ProcessType Interactive. Inspect unknown acceptance before the user’s WhatsApp resend.'};
}
// An interrupted link leaves credentials WhatsApp never accepted, which would end every later attempt.
function setAsideUnfinishedLink(directory) {
  const auth = path.join(directory, 'auth'), creds = read(path.join(auth, 'creds.json'), null);
  if (creds && !creds.account) fs.renameSync(auth, `${auth}.interrupted-${Date.now()}`);
}
function openQrWindow(directory) {
  if (process.platform !== 'darwin') return null;
  const source = path.join(__dirname, 'qr-window.swift'), binary = path.join(directory, 'qr-window'), file = path.join(directory, 'link-qr');
  if (!fs.existsSync(binary) || fs.statSync(source).mtimeMs > fs.statSync(binary).mtimeMs)
    require('node:child_process').execFileSync('swiftc', ['-O', '-parse-as-library', source, '-o', binary], { stdio: 'ignore' });
  const show = text => { fs.writeFileSync(file + '.tmp', text + '\n', { mode: 0o600 }); fs.renameSync(file + '.tmp', file); };
  fs.rmSync(file, { force: true });
  spawn(binary, [file, '--title', 'Link WhatsApp', '--hint', 'WhatsApp > Linked devices > Link a device', '--code-only'], { detached: true, stdio: 'ignore' }).unref();
  return { show };
}
function pairRemote(host, phone, execute = spawn, account = 'main') {
  insist(hostOK(host) && /^\d{8,15}$/.test(phone), 'PAIR_ARGUMENT', 'Pairing needs an SSH alias and country-code phone digits');
  accountDirectory('/unused', account);
  // The pairing stream is shown here. The remote setup uses its own runtime and auth.
  const runtime = account === 'main' ? '$HOME/.devdroid/text/runtime' : '$HOME/.devdroid/text/accounts/' + account + '/runtime';
  const child=execute('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', host,
    '"' + runtime + '/bin/text-setup" link --phone-stdin' + (account === 'main' ? '' : ' --account ' + account)], { stdio: ['pipe','inherit','inherit'] });
  child.stdin.end(phone+'\n');return child;
}
// A machine that relays through the home keeps the WhatsApp device it was once linked with, unused. Logging it out
// removes it from the phone's Linked devices; it is done only when this engine relays, its device is the same
// number's but not the device the home uses, and the person has confirmed, since it cannot be undone.
async function unlinkStale({directory,confirmed=false,execute=run}){
  const config=read(path.join(directory,'config.json'),null);
  insist(config?.linkedVia,'NOT_A_RELAY','This engine holds the WhatsApp link itself; nothing here is stale');
  const mine=read(path.join(directory,'auth','creds.json'),null)?.me?.id;
  if(!mine)return {ok:true,status:'nothing-linked'};
  const account=config.account||'main',rel=account==='main'?'.devdroid/text/auth/creds.json':`.devdroid/text/accounts/${account}/auth/creds.json`;
  const home=(await execute('ssh',['-o','BatchMode=yes',config.linkedVia,`python3 -c "import json,os;print(json.load(open(os.path.expanduser('~/${rel}'))).get('me',{}).get('id',''))"`],{timeout:30000})).stdout.trim();
  insist(home,'HOME_UNKNOWN','Could not read the home engine’s device; nothing was changed');
  const number=x=>x.split('@')[0].split(':')[0],device=x=>x.split('@')[0];
  insist(number(home)===number(mine),'ACCOUNT_MISMATCH','This folder belongs to a different number than its home account; nothing was changed');
  insist(device(home)!==device(mine),'SAME_DEVICE','This is the device the home uses; it is not stale');
  insist(confirmed,'CONFIRMATION_REQUIRED',`Logging out device ${device(mine).split(':')[1]} of the number ending ${number(mine).slice(-4)} removes it from the phone’s Linked devices for good; run again with --confirmed`);
  const out=JSON.parse((await execute(process.execPath,[path.join(__dirname,'../engine/baileys/unlink.mjs'),path.join(directory,'auth')],{timeout:120000})).stdout.trim().split('\n').pop());
  insist(['logged-out','already-gone','not-linked'].includes(out.status),'UNLINK_FAILED','WhatsApp did not confirm the logout ('+out.status+'); the credentials were left in place');
  const moved=path.join(directory,'auth.retired-'+Date.now());fs.renameSync(path.join(directory,'auth'),moved);
  return {ok:true,status:out.status,device:device(mine).split(':')[1],numberEnding:number(mine).slice(-4),credentialsMovedTo:moved};
}
async function installRemote({host,config,bundle,migration,upgrade=false,execute=spawn,env=process.env}){
  insist(hostOK(host),'INVALID_HOST','Choose one SSH host before installing');configOK(config);if(bundle)validate(bundle);
  const stage=fs.mkdtempSync(path.join(env.TMPDIR || os.tmpdir(),'text-remote-install-'));
  try{
    for(const name of ['engine','skills','scripts','.claude-plugin','LICENSE'])if(fs.existsSync(path.join(plugin,name)))fs.cpSync(path.join(plugin,name),path.join(stage,'plugin',name),{recursive:true,filter:p=>!p.split(path.sep).some(n=>['node_modules','__pycache__'].includes(n))});
    write(path.join(stage,'config.json'),config);if(bundle)write(path.join(stage,'rules.json'),bundle);if(migration)write(path.join(stage,'migration.json'),migration);
    const bootstrap=`import json,os,sys,tarfile,tempfile,subprocess\nfrom pathlib import Path\nwith tempfile.TemporaryDirectory(prefix='text-install-') as d:\n with tarfile.open(fileobj=sys.stdin.buffer,mode='r|') as archive:\n  for member in archive:\n   p=Path(member.name)\n   if p.is_absolute() or '..' in p.parts or not(member.isfile() or member.isdir()):raise ValueError('Unsafe archive member')\n   archive.extract(member,d)\n args=['node',str(Path(d)/'plugin/scripts/setup.cjs'),'install','--config',str(Path(d)/'config.json'),'--account',${JSON.stringify(config.account || 'main')},'--directory',os.environ.get('TEXT_HOME') or str(Path.home()/'.devdroid/text')]\n args+=['--migration',str(Path(d)/'migration.json')] if (Path(d)/'migration.json').exists() else ['--rules',str(Path(d)/'rules.json')]\n ${upgrade?"args+=['--upgrade']":"pass"}\n sys.exit(subprocess.run(args).returncode)\n`;
    const quote=s=>"'"+s.replaceAll("'","'\\''")+"'";
    const child=execute('ssh',['-o','BatchMode=yes','-o','ConnectTimeout=15',host,'bash -lc '+quote('python3 -c '+quote(bootstrap))],{stdio:['pipe','pipe','pipe']});
    let stdout='',stderr='';child.stdout.on('data',b=>stdout+=b);child.stderr.on('data',b=>stderr+=b);
    const done=new Promise((resolve,reject)=>{child.once('error',reject);child.once('close',code=>{if(code===0)try{resolve(JSON.parse(stdout));}catch{reject(new Error('REMOTE_INSTALL_RECEIPT: '+stdout));}else reject(new Error('REMOTE_INSTALL_FAILED: '+stderr));});});
    const archive=spawn('tar',['-cf','-','-C',stage,'.'],{stdio:['ignore','pipe','pipe']});archive.stdout.pipe(child.stdin);archive.on('error',e=>child.stdin.destroy(e));
    return await done;
  }finally{fs.rmSync(stage,{recursive:true,force:true});}
}
async function discover(execute = run,{env=process.env,selected=[]}={}) {
  const hosts = new Set();
  const config = path.join(env.HOME || os.homedir(), '.ssh/config');
  if (fs.existsSync(config)) for (const line of fs.readFileSync(config, 'utf8').split('\n')) {
    const m = line.match(/^\s*Host\s+(.+)$/i); if (m) for (const h of m[1].split(/\s+/)) if (hostOK(h)) hosts.add(h);
  }
  try { const result = await execute('tailscale', ['status', '--json']); for (const peer of Object.values(JSON.parse(result.stdout).Peer || {})) if (peer.HostName && hostOK(peer.HostName)) hosts.add(peer.HostName); } catch (e) { if (e.code !== 'ENOENT') return { hosts: [...hosts], tailscaleError: e.stderr || e.message }; }
  const checked = [];
  for(const host of selected){insist(hostOK(host),'INVALID_HOST','Choose a valid SSH alias');hosts.add(host);}
  for (const host of hosts) {
    if(!selected.includes(host)){checked.push({host,checked:false});continue;}
    try {
      // Probes carry the vendored reader so remote lookup follows the same contract.
      const reader=JSON.stringify(fs.readFileSync(path.join(__dirname,'../engine/lib/ask_location.py'),'utf8'));
      const probe=`import json\nfrom pathlib import Path\nreader={'__name__':'ask_location'}\nexec(${reader},reader)\ntry:\n reader['locate_ask']()\n installed=True\nexcept reader['AskMissing']:\n installed=False\nprint(json.dumps({'textInstalled':(Path.home()/'.devdroid/text/runtime/bin/text-setup').is_file(),'askInstalled':installed}))`;
      const quote=s=>"'"+s.replaceAll("'","'\\''")+"'";
      const result=await execute('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=3', host, 'bash -lc '+quote('python3 -c '+quote(probe))]); checked.push({ host, reachable: true,...JSON.parse(result.stdout) }); }
    catch (e) { checked.push({ host, reachable: false, error: e.stderr || e.message }); }
  }
  return { hosts: checked };
}
async function main() {
  if(process.argv.length===3 && process.argv[2]==='--help'){console.log('text setup: prune-backups [--directory DIR] [--account NAME] [--keep-backup PATH] (after a healthy update)\nvalidate --config FILE --rules FILE\nunlink-stale [--directory DIR] [--account NAME] [--confirmed] (log out this relaying machine\'s old, unused WhatsApp device)\ninstall --config FILE (--rules FILE | --migration FILE) [--upgrade] [--host HOST]\ndoctor [--round-trip ID] | resume-point | repair | discover [--host HOST] | convert --source FILE --host HOST --output FILE | sync-rules --host HOST | link --phone-stdin [--host HOST]\nUse --directory DIR for local runtime operations; remote setup uses its default destination. --account NAME selects an account.\nSee skills/text/references/operations.md for config format, optional conversion inputs and the user-present live round.');return;}
  const [cmd, ...args] = process.argv.slice(2), flags = {};
  for (let i = 0; i < args.length; i++) {
    if (['--upgrade','--phone-stdin','--window','--confirmed'].includes(args[i])) {insist(!flags[args[i]],'SETUP_OPTION','Repeated option'); flags[args[i]] = true; continue; }
    insist(args[i]!=='--phone','PHONE_STDIN_REQUIRED','Use --phone-stdin so phone digits never appear in process listings');
    insist(['--keep-backup', '--directory', '--account', '--config', '--rules', '--source', '--output', '--host', '--round-trip', '--env', '--plist', '--sent-index', '--migration'].includes(args[i]) && args[i + 1] && !flags[args[i]], 'SETUP_OPTION', 'Unknown, repeated or missing setup option'); flags[args[i]] = args[++i];
  }
  const options = { 'prune-backups':['--directory','--keep-backup'], 'unlink-stale':['--directory','--confirmed'], validate:['--config','--rules','--directory'], install: ['--directory', '--host','--config', '--rules', '--upgrade', '--migration'], doctor: ['--directory', '--round-trip'], 'resume-point':['--directory'], repair: ['--directory', '--round-trip'], discover: ['--host'], convert: ['--source', '--output', '--host', '--env', '--plist', '--sent-index'], 'sync-rules': ['--directory', '--rules', '--host'], link: ['--directory', '--host', '--phone-stdin', '--window'] };
  insist(options[cmd], 'SETUP_COMMAND', 'Use validate, install, doctor, repair, resume-point, discover, convert, sync-rules, link, unlink-stale or prune-backups');
  for (const flag of Object.keys(flags)) insist(flag === '--account' || options[cmd].includes(flag), 'OPTION_NOT_APPLICABLE', `${flag} does not apply to ${cmd}`);
  insist(!(['link','install'].includes(cmd) && flags['--host'] && flags['--directory']), 'REMOTE_DIRECTORY_UNSUPPORTED', 'Remote setup uses the host’s installed default runtime');
  const installedDirectory = path.resolve(__dirname, '../..');
  const installed = read(path.join(installedDirectory, 'config.json'), {});
  const directory = runtimeDirectory(flags['--directory'] || process.env.TEXT_HOME, flags['--account'] || process.env.TEXT_ACCOUNT || installed.account || 'main', installedDirectory);
  let result;
  if(cmd==='prune-backups') {
    const root=(flags['--account'] || 'main')==='main'?directory:path.resolve(directory,'../..');
    result={ok:true,pruned:publishInstallation(root,()=>pruneBackups(directory,flags['--keep-backup']))};
  }
  else if (cmd === 'install') result = await (flags['--host']?installRemote:install)({ directory,host:flags['--host'], config: { ...read(flags['--config'], null), account: flags['--account'] || process.env.TEXT_ACCOUNT || 'main' }, bundle: flags['--rules'] ? read(flags['--rules'], null) : undefined, upgrade: flags['--upgrade'], migration: flags['--migration'] ? read(flags['--migration'], null) : undefined });
  else if(cmd==='validate'){insist(flags['--config']&&flags['--rules'],'VALIDATE_ARGUMENT','validate needs --config and --rules');const config=configOK(read(flags['--config'],null));result={ok:true,bundle:require('../engine/lib/rules.cjs').validateWiring(config,validate(read(flags['--rules'],null)))};}
  else if (cmd === 'unlink-stale') result=await unlinkStale({directory,confirmed:!!flags['--confirmed']});
  else if (cmd === 'resume-point') result=await resumePoint({directory});
  else if (cmd === 'doctor') result = await doctor({ directory, roundTripId: flags['--round-trip'] });
  else if (cmd === 'repair') result = await repair({ directory, roundTripId: flags['--round-trip'] });
  else if (cmd === 'discover') result = await discover(run,{selected:flags['--host']?[flags['--host']]:[]});
  else if (cmd === 'convert') {
    insist(flags['--source'] && flags['--host'] && flags['--output'], 'CONVERT_ARGUMENT', 'convert needs --source, --host and --output');
    let legacyEnv = flags['--env'] ? parseEnv(fs.readFileSync(flags['--env'], 'utf8')) : {};
    if (flags['--plist']) {
      const result = await run('python3', ['-c', 'import plistlib,json,sys;print(json.dumps(plistlib.load(open(sys.argv[1],"rb")).get("EnvironmentVariables",{})))', flags['--plist']]);
      legacyEnv = { ...legacyEnv, ...JSON.parse(result.stdout) };
    }
    result = convert(read(flags['--source'], null), flags['--host'], legacyEnv, flags['--sent-index'] ? read(flags['--sent-index'], {}) : {}); write(flags['--output'], result);
  } else if (cmd === 'sync-rules') {
    insist(hostOK(flags['--host']), 'INVALID_HOST', 'sync-rules needs --host');
    const bundle = validate(read(flags['--rules'] || path.join(directory, 'rules.json'), null));
    result = await remote(flags['--host'], { cmd: 'rules-set', bundle });
  } else if (cmd === 'link') {
    process.umask(0o077);
    insist(!flags['--phone-stdin']!==!flags['--window'],'PAIR_ARGUMENT','link needs --phone-stdin or --window');
    let input='';if(flags['--phone-stdin'])for await(const chunk of process.stdin){input+=chunk;insist(input.length<=32,'PAIR_ARGUMENT','Enter only country-code phone digits');}const phone=input.trim();
    insist(flags['--window'] || /^\d{8,15}$/.test(phone), 'PAIR_ARGUMENT', 'Provide country-code phone digits on stdin');
    if (flags['--host']) {
      insist(phone,'PAIR_ARGUMENT','Remote linking uses --phone-stdin');
      const child = pairRemote(flags['--host'], phone, spawn, flags['--account'] || 'main');
      await new Promise((resolve, reject) => { child.on('error', reject); child.on('exit', c => c === 0 ? resolve() : reject(new Error(`Remote linking exited ${c}`))); }); return;
    }
    await ensureSocketFree(path.join(directory, 'engine.sock'));
    const config = configOK(read(path.join(directory, 'config.json'), null));
    insist(!config.linkedVia, 'PROXY_CONFIG', 'This machine is configured to use a linked sender');
    const { transport } = await import('../engine/baileys/transport.mjs');
    setAsideUnfinishedLink(directory);
    const window=flags['--window']?openQrWindow(directory):null;
    let wa;
    try { await new Promise((resolve, reject) => {
      transport({ directory, config, login: true, phone: phone || undefined, onMessage: async () => {},
        onQr: window ? window.show : undefined,
        onExit: () => reject(Object.assign(new Error('WhatsApp ended the link before it finished; run link again'), { code: 'LINK_INTERRUPTED' })),
        onCode: async code => {
          console.log(JSON.stringify({ pairingCode: code, host: config.host, phoneAction: 'WhatsApp > Linked devices > Link with phone number' }));
          if (config.pairCodeVia) {
            const receipt = await require('../engine/lib/client.cjs').forAccount(config.account || 'main')(config.pairCodeVia, { cmd: 'send', chat: config.ownerChat, style: 'plain', confirmed: true, message: `Pair ${config.host}: ${code}` });
            insist(receipt.ok, 'PAIR_NOTICE_FAILED', receipt.error || 'Linked sender could not post the code');
          }
        },
        onReady: async () => {
          // Check the event's persisted identity before reporting link success.
          const creds = read(path.join(directory, 'auth/creds.json'), {});
          insist(creds.me?.id, 'LINK_PERSISTENCE', 'Connection opened before saved identity; check doctor after credentials persist');
          window?.show('done');
          console.log(JSON.stringify({ ok: true, linked: true, roundTrip: 'not-verified' })); wa?.close(); resolve();
        }, onError: reject }).then(api => { wa = api; }).catch(reject);
    }); } catch (e) { window?.show('failed ' + e.message); throw e; } finally { wa?.close(); } return;
  } else insist(false, 'SETUP_COMMAND', 'Use validate, install, doctor, repair, resume-point, discover, convert, sync-rules, link, unlink-stale or prune-backups');
  console.log(JSON.stringify(result)); if (result.ok === false) process.exitCode = 1;
}
if (require.main === module) main().catch(e => { console.error(JSON.stringify({ ok: false, code: e.code || 'SETUP_FAILED', error: e.message })); process.exitCode = 1; });
module.exports = { install, installRemote,doctor, resumePoint,repair, configOK, pairRemote, discover, unlinkStale };
