require('./support/environment.cjs');
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const os=require('node:os');

function fixture(t,{runtimes=true,codex=true,accounts=['main','personal'],legacyDocs=false,scope='user',docsEnabled=false,offers=['devdroid','session-tools','dev-tools','utils','docs','apple-docs','windows-docs','text','sign-in','career']}={}){
  const home=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'devdroid-update-')));t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  const env={...process.env,HOME:home,CLAUDE_CONFIG_DIR:path.join(home,'.claude'),CODEX_HOME:path.join(home,'.codex'),XDG_CACHE_HOME:path.join(home,'.cache'),XDG_CONFIG_HOME:path.join(home,'.config'),TEXT_HOME:path.join(home,'.devdroid/text'),SIGN_IN_HOME:path.join(home,'.devdroid/browser'),CAREER_HOME:path.join(home,'.devdroid/career'),FIXTURE_HOME:home,PATH:path.join(home,'bin')};
  const put=(file,data)=>{fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,typeof data==='string'?data:JSON.stringify(data));};
  const docs=legacyDocs?'docs':'apple-docs',plugins=['devdroid','text','sign-in','career',docs];
  const claude=plugins.map(name=>({id:name+'@devdroid',version:'1.0.0',scope:name===docs?scope:'user',enabled:name===docs?docsEnabled:true,installPath:path.join(home,'claude-cache',name),...(name===docs&&scope!=='user'?{projectPath:path.join(home,'project')}:{})}));
  fs.mkdirSync(path.join(home,'project'));
  const codexRows=codex?plugins.filter(n=>n!=='career').map(name=>({pluginId:name+'@devdroid',name,marketplaceName:'devdroid',installed:true,enabled:name===docs?docsEnabled:true,version:'local',source:{source:'local',path:path.join(home,'marketplace/plugins',name)},marketplaceSource:{sourceType:'git',source:'https://github.com/example/market.git'}})):[];
  put(path.join(env.CODEX_HOME,'config.toml'),'# keep this comment\n[plugins."'+docs+'@devdroid"]\nenabled = '+docsEnabled+'\n');
  put(path.join(home,'claude-list.json'),claude);put(path.join(home,'codex-list.json'),{installed:codexRows,available:[{name:'utils',marketplaceName:'devdroid',installed:false}]});
  put(path.join(env.CLAUDE_CONFIG_DIR,'plugins/known_marketplaces.json'),{devdroid:{source:{source:'github',repo:'example/market'},installLocation:path.join(home,'marketplace')}});
  for(const p of claude)put(path.join(p.installPath,'.claude-plugin/plugin.json'),{name:p.id.split('@')[0],version:'1.0.0'});
  for(const p of codexRows)put(path.join(env.CODEX_HOME,'plugins/cache/devdroid',p.name,'local/.codex-plugin/plugin.json'),{name:p.name,version:'1.0.0'});
  put(path.join(home,'marketplace/plugins/devdroid/.claude-plugin/plugin.json'),{name:'devdroid',version:'1.1.0'});
  if(runtimes){
    for(const account of accounts){const dir=account==='main'?env.TEXT_HOME:path.join(env.TEXT_HOME,'accounts',account);put(path.join(dir,'runtime/marker'),'old text '+account);put(path.join(dir,'config.json'),{account,custom:'keep'});put(path.join(dir,'rules.json'),{rules:[]});put(path.join(dir,'source-manifest.json'),{old:true});put(path.join(dir,'state.json'),{live:'preserve'});put(path.join(dir,'auth/creds.json'),{secret:'preserve'});}
    put(path.join(env.CAREER_HOME,'settings.json'),{});put(path.join(env.SIGN_IN_HOME,'install.json'),{old:true});put(path.join(env.SIGN_IN_HOME,'runtime/marker'),'old browser');put(path.join(env.SIGN_IN_HOME,'opencli/marker'),'old cli');put(path.join(env.SIGN_IN_HOME,'opencli-extension/marker'),'old extension');put(path.join(env.SIGN_IN_HOME,'profiles/person/marker'),'preserve login');
  }
  const fake=`#!${process.execPath}
const fs=require('node:fs'),path=require('node:path');const home=process.env.FIXTURE_HOME,args=process.argv.slice(2),bin=path.basename(process.argv[1]);
fs.appendFileSync(path.join(home,'calls.jsonl'),JSON.stringify({bin,args})+'\\n');
const read=f=>JSON.parse(fs.readFileSync(path.join(home,f),'utf8'));const put=(f,x)=>{fs.mkdirSync(path.dirname(f),{recursive:true});fs.writeFileSync(f,typeof x==='string'?x:JSON.stringify(x));};
const output=x=>console.log(JSON.stringify(x));
// The version each app installs follows the tag its marketplace is pinned to (1.1.0 by default).
const ref=()=>{if(bin==='claude')return fs.existsSync(path.join(home,'claude-ref'))?fs.readFileSync(path.join(home,'claude-ref'),'utf8'):'';const m=fs.readFileSync(path.join(process.env.CODEX_HOME,'config.toml'),'utf8').match(/\\[marketplaces\\.devdroid\\][^\\[]*?ref = "([^"]*)"/);return m?m[1]:'';};
const served=()=>/^v\\d/.test(ref())?ref().slice(1):'1.1.0';
const offered=id=>{const file=path.join(home,'offers.json');if(!fs.existsSync(file))return true;const list=read('offers.json')[ref()];return !list||list.includes(id.split('@')[0]);};
if(['update','install','add'].includes(args[1])&&args[2]&&!offered(args[2])){console.error('Plugin "'+args[2].split('@')[0]+'" not found');process.exit(1);}
// Like Claude Code, installing a release also installs the plugins it depends on.
const pullDependencies=(rows,id,version)=>{const deps=fs.existsSync(path.join(home,'deps.json'))?read('deps.json')[version]?.[id]||[]:[];for(const dep of deps)if(!rows.some(r=>r.id===dep&&r.scope==='user')){const root=path.join(home,'claude-cache',dep);rows.push({id:dep,scope:'user',enabled:true,version,installPath:root});put(path.join(root,'.claude-plugin/plugin.json'),{name:dep.split('@')[0],version});}};
if(process.env.FAIL_AT==='docs-install'&&(!process.env.FAIL_APP||process.env.FAIL_APP===bin)&&['install','add'].includes(args[1])&&args[2]==='windows-docs@devdroid'){console.error('replacement install failed');process.exit(1);}
if(bin==='claude'&&args[1]==='list')output(read('claude-list.json'));
else if(bin==='codex'&&args[1]==='list'){
 const rows=read('codex-list.json'),config=fs.readFileSync(path.join(process.env.CODEX_HOME,'config.toml'),'utf8');
 for(const row of rows.installed){const section=config.split('[plugins.'+JSON.stringify(row.pluginId)+']')[1]?.split('\\n[')[0];if(section)row.enabled=section.includes('enabled = true');}
 // Like real Codex, a plugin its marketplace no longer offers (such as docs) is not listed.
 rows.installed=rows.installed.filter(row=>row.name!=='docs');output(rows);
}
else if(bin==='codex'&&args[1]==='marketplace'&&args[2]==='list')output({marketplaces:[{name:'devdroid',root:path.join(home,'marketplace'),marketplaceSource:{sourceType:'git',source:'https://github.com/example/market.git'}}]});
else if(bin==='claude'&&args[1]==='update'){
 if(process.env.FAIL_AT==='plugin'){console.error('plugin failed');process.exit(1);}
 const rows=read('claude-list.json'),scope=args[args.indexOf('--scope')+1];for(const p of rows.filter(p=>p.id===args[2]&&p.scope===scope)){if(process.env.STALE_PLUGIN!==p.id)p.version=served();put(path.join(p.installPath,'.claude-plugin/plugin.json'),{name:p.id.split('@')[0],version:p.version});pullDependencies(rows,p.id,p.version);}put(path.join(home,'claude-list.json'),rows);output({ok:true});
}
else if(bin==='claude'&&args[1]==='install'){
 const rows=read('claude-list.json'),scope=args[args.indexOf('--scope')+1],root=path.join(home,'claude-cache',args[2]);
 const row={id:args[2],scope,enabled:true,version:process.env.STALE_DOCS?'1.0.0':served(),installPath:root,...(scope!=='user'?{projectPath:process.cwd()}:{})};
 rows.push(row);pullDependencies(rows,row.id,row.version);put(path.join(root,'.claude-plugin/plugin.json'),{name:args[2].split('@')[0],version:row.version});put(path.join(home,'claude-list.json'),rows);output({ok:true});
}
else if(bin==='claude'&&args[1]==='disable'){
 const rows=read('claude-list.json'),targets=rows.filter(r=>r.id===args[2]&&r.scope===args[args.indexOf('--scope')+1]);
 if(!targets.length||targets.every(r=>r.enabled===false)){console.error('Plugin "'+args[2]+'" is already disabled');process.exit(1);}
 for(const row of targets)row.enabled=false;put(path.join(home,'claude-list.json'),rows);output({ok:true});
}
else if(bin==='claude'&&args[1]==='uninstall'){
 const rows=read('claude-list.json'),keep=rows.filter(r=>r.id!==args[2]||r.scope!==args[args.indexOf('--scope')+1]);
 if(keep.length===rows.length){console.error('Plugin "'+args[2]+'" not found in installed plugins');process.exit(1);}
 put(path.join(home,'claude-list.json'),keep);output({ok:true});
}
else if(bin==='codex'&&args[1]==='add'){
 const name=args[2].split('@')[0],root=path.join(process.env.CODEX_HOME,'plugins/cache/devdroid',name,'local');put(path.join(root,'.codex-plugin/plugin.json'),{name,version:process.env.STALE_DOCS&&name.endsWith('-docs')?'1.0.0':served()});
 const file=path.join(process.env.CODEX_HOME,'config.toml'),header='[plugins.'+JSON.stringify(args[2])+']';let config=fs.readFileSync(file,'utf8');
 const start=config.indexOf(header);if(start<0)config+='\\n'+header+'\\nenabled = true\\n';else {const end=config.indexOf('\\n[',start+1);config=config.slice(0,start)+config.slice(start,end<0?undefined:end).replace('enabled = false','enabled = true')+(end<0?'':config.slice(end));}put(file,config);
 const rows=read('codex-list.json');if(!rows.installed.some(r=>r.pluginId===args[2]))rows.installed.push({pluginId:args[2],name,marketplaceName:'devdroid',installed:true,enabled:true,version:'local'});put(path.join(home,'codex-list.json'),rows);
 output({pluginId:args[2],name,marketplaceName:'devdroid',version:'local',installedPath:root});
}
else if(bin==='codex'&&args[1]==='remove'){
 const rows=read('codex-list.json');
 if(!rows.installed.some(r=>r.pluginId===args[2])&&!fs.readFileSync(path.join(process.env.CODEX_HOME,'config.toml'),'utf8').includes('[plugins.'+JSON.stringify(args[2])+']')){console.error('plugin '+args[2]+' is not installed');process.exit(1);}
 rows.installed=rows.installed.filter(r=>r.pluginId!==args[2]);put(path.join(home,'codex-list.json'),rows);
 // Removal also drops the plugin's settings table and cached copy.
 const file=path.join(process.env.CODEX_HOME,'config.toml'),config=fs.readFileSync(file,'utf8'),header='[plugins.'+JSON.stringify(args[2])+']',start=config.indexOf(header);
 if(start>=0){const end=config.indexOf('\\n[',start+1);put(file,config.slice(0,start)+(end<0?'':config.slice(end+1)));}
 fs.rmSync(path.join(process.env.CODEX_HOME,'plugins/cache/devdroid',args[2].split('@')[0]),{recursive:true,force:true});output({ok:true});
}
else if(bin==='node'){
 const script=args[0],command=args[1];
 if(script.endsWith('setup.cjs')&&command==='install'){
  if(process.env.TEXT_DEFER_BACKUP_PRUNE!=='1'){console.error('cleanup must wait for health');process.exit(1);}
  const base=args[args.indexOf('--directory')+1],account=args[args.indexOf('--account')+1],dir=account==='main'?base:path.join(base,'accounts',account);put(path.join(dir,'runtime/marker'),'new text '+account);put(path.join(dir,'source-manifest.json'),{new:true});
  if(process.env.FAIL_AT==='text-'+account){console.error('upgrade failed for '+account);process.exit(1);}output({ok:true,backup:path.join(dir,'runtime-backup-100')});
 }else if(script.endsWith('sign-in.mjs')&&command==='setup'){
  put(path.join(process.env.SIGN_IN_HOME,'runtime/marker'),'new browser');put(path.join(process.env.SIGN_IN_HOME,'opencli/marker'),'new cli');put(path.join(process.env.SIGN_IN_HOME,'install.json'),{new:true});
  if(process.env.SIGN_IN_SETUP_FAILURE){console.error(JSON.stringify({ok:false,code:process.env.SIGN_IN_SETUP_FAILURE==='pending'?'EXTENSION_MIGRATION_PENDING':'INSTALL_CHANGED',error:'setup refused',detail:read('extension-migrations.json')[0]}));process.exit(1);}
  output({ok:true,data:{healthy:true}});
 }
 else if(command==='review-needed')output({ok:true,data:fs.existsSync(path.join(home,'review-needed.json'))?read('review-needed.json'):{count:0,logins:[]}});
 else if(command==='doctor'&&process.env.DOCTOR_BAD==='1'&&!script.includes('runtime/'))output({ok:false,issues:[{code:'BAD_HEALTH',error:'fake health failure'}],next:'run repair'});
 else if(command==='doctor'&&script.endsWith('sign-in.mjs')&&process.env.SIGN_IN_DOCTOR_BAD&&!script.includes('runtime/')){console.error(JSON.stringify({ok:false,code:'DOCTOR_FAILED',detail:{healthy:false,checks:[{name:'installed-files',ok:false,code:'INSTALL_CHANGED'}],extensionMigrations:read('extension-migrations.json')}}));process.exit(1);}
 else if(command==='doctor'&&script.endsWith('sign-in.mjs')&&fs.existsSync(path.join(home,'extension-migrations.json')))output({ok:true,data:{healthy:true,extensionMigrations:read('extension-migrations.json')}});
 else output({ok:true,data:{healthy:true}});
}else if(bin==='launchctl'){
 const file=path.join(home,'launchd-state.json'),state=fs.existsSync(file)?JSON.parse(fs.readFileSync(file)):{};
 const target=args[args.length-1];if(args[0]==='print')console.log('state = '+(state[target]===false?'waiting':'running'));
 else {state[target]=args[0]!=='kill';put(file,state);}
}else if(bin==='systemctl'){}
// Like the real hosts, neither adds the marketplace again from a source its configuration does not declare.
else if(bin==='claude'&&args[1]==='marketplace'&&args[2]==='add'){
 const settings=path.join(process.env.CLAUDE_CONFIG_DIR,'settings.json'),declared=fs.existsSync(settings)?JSON.parse(fs.readFileSync(settings,'utf8')).extraKnownMarketplaces?.devdroid?.source:null;
 if(declared&&args[3]!==declared.repo+(declared.ref?'#'+declared.ref:'')){console.error('Cannot add marketplace "devdroid": its source does not match its extraKnownMarketplaces entry');process.exit(1);}
 put(path.join(home,'claude-ref'),args[3].split('#')[1]||'');output({ok:true});
}
else if(bin==='codex'&&args[1]==='marketplace'&&args[2]==='add'&&fs.readFileSync(path.join(process.env.CODEX_HOME,'config.toml'),'utf8').includes('[marketplaces.devdroid]')){console.error("marketplace 'devdroid' is already added from a different source");process.exit(1);}
else if(['claude','codex'].includes(bin)&&args[1]==='marketplace')output({ok:true});
else if(bin==='python3'&&process.env.CAREER_DOCTOR_BAD){output({ok:false,checks:[{check:'profile',ok:false}]});process.exit(1);}
else if(bin==='python3')output({ok:true,checks:[{check:'workspace',ok:true}]});
else {console.error('Forbidden fixture command: '+bin+' '+args.join(' '));process.exit(99);}
`;
  for(const name of ['claude','codex','node','python3','launchctl','systemctl','gh','curl','git','npm','ssh']){const file=path.join(home,'bin',name);put(file,fake);fs.chmodSync(file,0o700);}
  return {home,env,put,calls:()=>fs.existsSync(path.join(home,'calls.jsonl'))?fs.readFileSync(path.join(home,'calls.jsonl'),'utf8').trim().split('\n').map(JSON.parse):[],fetcher:async url=>({ok:true,json:async()=>url.endsWith('releases/latest')?{tag_name:'v1.1.0',body:'Release 1.1.0'}:url.includes('/git/ref/tags/')?{ref:'refs/tags/v1.0.0'}:url.includes('marketplace.json')?{content:Buffer.from(JSON.stringify({plugins:offers.map(name=>({name}))})).toString('base64')}:{content:Buffer.from('# Changelog\n\n## 1.1.0\n\nNew update.\n\n## 1.0.0\n\nOld.').toString('base64')}})};
}
async function prepare(f){const {planUpdate}=await import('../scripts/update.mjs');return planUpdate({env:f.env,fetcher:f.fetcher});}
test('preview has intervening notes and makes no mutations; applying requires confirmation',async t=>{
  const f=fixture(t),plan=await prepare(f);assert.match(plan.notes,/New update/);assert.doesNotMatch(plan.notes,/Old\./);assert.equal(plan.latest,'1.1.0');assert.ok(f.calls().every(c=>c.args.includes('list')));
  const {applyUpdate}=await import('../scripts/update.mjs');await assert.rejects(applyUpdate(plan,{env:f.env}),/confirm/i);assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'runtime/marker'),'utf8'),'old text main');
});
test('success updates both hosts, disabled plugins, every installed account and each doctor',async t=>{
  const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,true);assert.match(result.message,/all good on v1.1.0/);
  const calls=f.calls();assert.ok(calls.some(c=>c.bin==='codex'&&c.args.slice(0,3).join(' ')==='plugin marketplace upgrade'));assert.ok(calls.some(c=>c.bin==='claude'&&c.args[2]==='apple-docs@devdroid'));
  assert.equal(calls.filter(c=>c.bin==='node'&&c.args[1]==='install').length,2);assert.ok(calls.filter(c=>c.args[1]==='install').every(c=>c.args.includes('--upgrade')));assert.ok(calls.some(c=>c.bin==='python3'&&c.args[0].endsWith('doctor.py')));
  assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'runtime/marker'),'utf8'),'new text main');assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'runtime/marker'),'utf8'),'new browser');assert.equal(JSON.parse(fs.readFileSync(path.join(f.env.TEXT_HOME,'auth/creds.json'))).secret,'preserve');assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'profiles/person/marker'),'utf8'),'preserve login');
  assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'accounts/personal/runtime/marker'),'utf8'),'new text personal');assert.equal(fs.existsSync(path.join(f.env.TEXT_HOME,'accounts/personal/accounts')),false);
  assert.match(fs.readFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'utf8'),/^# keep this comment\n\[plugins\."apple-docs@devdroid"\]\nenabled = false\n/);
  const cleanup=calls.filter(c=>c.bin==='node'&&c.args[1]==='prune-backups');
  assert.equal(cleanup.length,2);
  assert.ok(cleanup.every(c=>c.args.includes('--keep-backup')&&c.args.at(-1).endsWith('runtime-backup-100')));
  assert.ok(cleanup.every(c=>calls.indexOf(c)>calls.findLastIndex(x=>x.args.includes('doctor')||x.args[0]?.endsWith('doctor.py'))));
  assert.ok(result.backup);assert.match(result.reload,/reload-plugins/);assert.match(result.reload,/restart/i);
  assert.deepEqual(result.signInReview,{count:0,logins:[]});assert.equal(result.signInReview.prompt,undefined);
});
test('legacy docs becomes the platform plugins in both apps, preserving scope and disabled choices',async t=>{
  const {planUpdate,applyUpdate}=await import('../scripts/update.mjs');
  for(const [platform,scope,docsEnabled,expected]of [['darwin','user',false,['apple-docs']],['win32','project',true,['windows-docs']],['linux','local',false,['apple-docs','windows-docs']]]){
    const f=fixture(t,{legacyDocs:true,runtimes:false,scope,docsEnabled});
    const plan=await planUpdate({env:f.env,fetcher:f.fetcher,platform});
    assert.match(plan.notes,/docs is now two plugins/);
    const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform});assert.equal(result.ok,true,result.error);
    const claude=JSON.parse(fs.readFileSync(path.join(f.home,'claude-list.json'))),codex=JSON.parse(fs.readFileSync(path.join(f.home,'codex-list.json'))).installed;
    for(const rows of [claude,codex])assert.ok(!rows.some(r=>(r.id||r.pluginId)==='docs@devdroid'));
    assert.deepEqual(claude.filter(r=>r.id.endsWith('-docs@devdroid')).map(r=>[r.id,r.scope,r.enabled]),expected.map(n=>[n+'@devdroid',scope,docsEnabled]));
    for(const name of expected)assert.match(fs.readFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'utf8'),new RegExp('\\[plugins\\."'+name+'@devdroid"\\]\\s+enabled = '+docsEnabled));
    assert.deepEqual(codex.filter(r=>r.name.endsWith('-docs')).map(r=>r.name),expected);
    // Codex no longer lists docs; the updater found it by its settings table and removed it.
    assert.doesNotMatch(fs.readFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'utf8'),/"docs@devdroid"/);assert.equal(fs.existsSync(path.join(f.env.CODEX_HOME,'plugins/cache/devdroid/docs')),false);
    assert.ok(!f.calls().some(c=>c.args[1]==='update'&&c.args[2]==='docs@devdroid'));
    const again=await planUpdate({env:f.env,fetcher:f.fetcher,platform});assert.ok(!again.providers.some(p=>p.plugins.some(x=>x.name==='docs')));
  }
});
test('a missing or stale replacement leaves legacy docs installed',async t=>{
  const {applyUpdate}=await import('../scripts/update.mjs');
  for(const [app,fail]of [['claude','FAIL_AT'],['claude','STALE_DOCS'],['codex','FAIL_AT']]){
    const f=fixture(t,{legacyDocs:true,runtimes:false});f.env[fail]=fail==='FAIL_AT'?'docs-install':'1';f.env.FAIL_APP=app;
    const result=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,false);
    const rows=JSON.parse(fs.readFileSync(path.join(f.home,app+'-list.json')));
    assert.ok((app==='claude'?rows:rows.installed).some(r=>(r.id||r.pluginId)==='docs@devdroid'));
    assert.ok(!f.calls().some(c=>c.bin===app&&['uninstall','remove'].includes(c.args[1])&&c.args[2]==='docs@devdroid'));
    if(fail==='FAIL_AT'){
      delete f.env.FAIL_AT;
      const retry=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'linux'});assert.equal(retry.ok,true,retry.error);
    }
  }
});
test('migration keeps an independently installed replacement and its enabled choice',async t=>{
  const f=fixture(t,{legacyDocs:true,runtimes:false}),name='apple-docs',id=name+'@devdroid';
  const claude=JSON.parse(fs.readFileSync(path.join(f.home,'claude-list.json'))),row={id,version:'1.0.0',scope:'user',enabled:true,installPath:path.join(f.home,'claude-cache',name)};
  claude.push(row);f.put(path.join(f.home,'claude-list.json'),claude);f.put(path.join(row.installPath,'.claude-plugin/plugin.json'),{name,version:'1.0.0'});
  const codex=JSON.parse(fs.readFileSync(path.join(f.home,'codex-list.json')));codex.installed.push({pluginId:id,name,marketplaceName:'devdroid',installed:true,enabled:true,version:'local'});f.put(path.join(f.home,'codex-list.json'),codex);
  f.put(path.join(f.env.CODEX_HOME,'plugins/cache/devdroid',name,'local/.codex-plugin/plugin.json'),{name,version:'1.0.0'});
  fs.appendFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'\n[plugins."apple-docs@devdroid"]\nenabled = true\n');
  const {applyUpdate}=await import('../scripts/update.mjs'),result=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'darwin'});assert.equal(result.ok,true,result.error);
  assert.equal(JSON.parse(fs.readFileSync(path.join(f.home,'claude-list.json'))).find(r=>r.id===id).enabled,true);
  assert.match(fs.readFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'utf8'),/\[plugins\."apple-docs@devdroid"\]\s+enabled = true/);
  assert.ok(!f.calls().some(c=>c.bin==='claude'&&c.args[1]==='install'&&c.args[2]===id));
});
test('a successful update offers one review with the inventory count; a failed update never offers it',async t=>{
  const f=fixture(t),inventory={count:2,logins:[{account:'spotify',sites:['spotify']},{account:'yc',sites:['yc']}]};
  f.put(path.join(f.home,'review-needed.json'),inventory);
  const {applyUpdate}=await import('../scripts/update.mjs'),result=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'linux'});
  assert.equal(result.ok,true);assert.deepEqual(result.signInReview,{...inventory,prompt:'2 logins need a one-time check after this update; check them now?'});
  assert.equal(f.calls().filter(c=>c.args[1]==='review-needed').length,1);
  assert.ok(!f.calls().some(c=>c.args[1]==='finish'||c.args.includes('browser')));
  const failed=fixture(t);failed.env.FAIL_AT='plugin';
  const error=await applyUpdate(await prepare(failed),{env:failed.env,confirmed:true,platform:'linux'});
  assert.equal(error.ok,false);assert.equal(error.signInReview,undefined);assert.ok(!failed.calls().some(c=>c.args[1]==='review-needed'));
});
test('a safely deferred login migration completes updates and retains its actionable report',async t=>{
 for(const failure of ['', 'pending']){
  const f=fixture(t),pending=[{login:'portal',code:'EXTENSION_MIGRATION_PENDING',step:'Extensions.uninstall',message:'Close the login Chrome, check the desktop key store, then run sign-in setup again. The original profile was left unchanged; browser control remains blocked.',retry:['setup']}];
  f.env.SIGN_IN_SETUP_FAILURE=failure;
  f.put(path.join(f.home,'extension-migrations.json'),pending);
  const {applyUpdate}=await import('../scripts/update.mjs'),result=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'linux'});
  assert.equal(result.ok,true,result.error);assert.deepEqual(result.signInMigrations,pending);assert.match(result.message,/need attention/);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(f.env.XDG_CACHE_HOME,'devdroid/last-update.json'))).signInMigrations,pending);
  assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'profiles/person/marker'),'utf8'),'preserve login');
  assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'runtime/marker'),'utf8'),'new browser');
  assert.equal(f.calls().filter(c=>c.args[1]==='setup').length,1);
 }
});
test('pending logins cannot hide an installation failure from update rollback',async t=>{
 for(const failure of ['setup','doctor']){
  const f=fixture(t);f.put(path.join(f.home,'extension-migrations.json'),[{login:'portal',code:'EXTENSION_MIGRATION_PENDING',retry:['setup']}]);
  f.env.SIGN_IN_SETUP_FAILURE=failure==='setup'?'integrity':'pending';
  if(failure==='doctor')f.env.SIGN_IN_DOCTOR_BAD='1';
  const {applyUpdate}=await import('../scripts/update.mjs'),result=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'linux'});
  assert.equal(result.ok,false);assert.equal(result.rolledBack,true);
  assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'runtime/marker'),'utf8'),'old browser');
  assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'profiles/person/marker'),'utf8'),'preserve login');
 }
});
test('failure rolls back all touched runtimes and metadata, restarts old services, preserves live state',async t=>{
  const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');f.env.FAIL_AT='text-personal';const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,false);assert.match(result.error,/personal/);assert.equal(result.rolledBack,true);assert.match(result.recovery,/v1.0.0/);
  for(const account of ['main','personal']){const dir=account==='main'?f.env.TEXT_HOME:path.join(f.env.TEXT_HOME,'accounts',account);assert.equal(fs.readFileSync(path.join(dir,'runtime/marker'),'utf8'),'old text '+account);assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir,'source-manifest.json'))),{old:true});assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir,'state.json'))),{live:'preserve'});}
  assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'runtime/marker'),'utf8'),'old browser');assert.deepEqual(JSON.parse(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'install.json'))),{old:true});assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'opencli/marker'),'utf8'),'old cli');
});
test('plugin update failure leaves runtimes untouched and reports recovery',async t=>{
 const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');f.env.FAIL_AT='plugin';const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'darwin'});assert.equal(result.ok,false);assert.ok(!f.calls().some(c=>c.bin==='node'||c.bin==='launchctl'));assert.match(result.recovery,/v1.0.0/);
});
test('runtimes absent are skipped without installing or starting them',async t=>{
 const f=fixture(t,{runtimes:false}),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,true);assert.deepEqual(result.skipped.sort(),['career not set up','sign-in runtime not installed','text runtime not installed']);assert.equal(fs.existsSync(path.join(f.env.TEXT_HOME,'runtime')),false);assert.ok(!f.calls().some(c=>c.bin==='node'||c.bin==='systemctl'||c.bin==='launchctl'));
 assert.deepEqual(result.signInReview,{count:0,logins:[]});
});
test('a failed doctor rolls back and gives its diagnosis and fix',async t=>{
 const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');f.env.DOCTOR_BAD='1';const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'darwin'});assert.equal(result.ok,false);assert.ok(!f.calls().some(c=>c.args[1]==='prune-backups'));assert.match(result.error,/BAD_HEALTH|fake health failure/);assert.match(result.error,/repair/);assert.ok(f.calls().some(c=>c.bin==='launchctl'));assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'runtime/marker'),'utf8'),'old text main');
});
test('an explicit branch is kept through planning and provider refresh',async t=>{
 const f=fixture(t,{runtimes:false}),{planUpdate,applyUpdate}=await import('../scripts/update.mjs');f.env.DEVDROID_UPDATE_CHANNEL='prerelease';f.env.DEVDROID_UPDATE_REF='test-release';
 const plan=await planUpdate({env:f.env,fetcher:async url=>({ok:true,json:async()=>({content:Buffer.from(url.includes('CHANGELOG')?'## 1.1.0\n\nPreview.':'{"version":"1.1.0"}').toString('base64')})})});await applyUpdate(plan,{env:f.env,confirmed:true});
 assert.ok(f.calls().some(c=>c.bin==='claude'&&c.args.includes('example/market#test-release')));assert.ok(f.calls().some(c=>c.bin==='codex'&&c.args.includes('test-release')));
});
test('a marketplace declared in Claude settings and Codex config moves to the reviewed tag in place, and the rollback hint does the same',async t=>{
  const f=fixture(t,{runtimes:false}),{applyUpdate}=await import('../scripts/update.mjs');
  const settings=path.join(f.env.CLAUDE_CONFIG_DIR,'settings.json'),config=path.join(f.env.CODEX_HOME,'config.toml');
  f.put(settings,JSON.stringify({enabledPlugins:{'text@devdroid':true},extraKnownMarketplaces:{devdroid:{source:{source:'github',repo:'example/market'}},other:{source:{source:'github',repo:'a/b'}}}},null,2));
  fs.writeFileSync(config,'[marketplaces.devdroid] # pinned\nsource_type = "git"\nsource = "https://github.com/example/market.git"\nref = "v1.0.0"\n\n'+fs.readFileSync(config,'utf8'));
  const plan=await prepare(f),result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,true,result.error);
  const after=JSON.parse(fs.readFileSync(settings,'utf8'));
  assert.deepEqual(after.extraKnownMarketplaces,{devdroid:{source:{source:'github',repo:'example/market',ref:'v1.1.0'}},other:{source:{source:'github',repo:'a/b'}}});assert.deepEqual(after.enabledPlugins,{'text@devdroid':true});
  assert.ok(f.calls().some(c=>c.bin==='claude'&&c.args.join(' ')==='plugin marketplace add example/market#v1.1.0'));
  assert.match(fs.readFileSync(config,'utf8'),/^\[marketplaces\.devdroid\] # pinned\nsource_type = "git"\nsource = "https:\/\/github\.com\/example\/market\.git"\nref = "v1\.1\.0"\n/);
  assert.ok(!f.calls().some(c=>c.bin==='codex'&&c.args[2]==='add'));assert.ok(f.calls().some(c=>c.bin==='codex'&&c.args.join(' ')==='plugin marketplace upgrade devdroid'));
  const failed=fixture(t,{runtimes:false});failed.put(path.join(failed.env.CLAUDE_CONFIG_DIR,'settings.json'),JSON.stringify({extraKnownMarketplaces:{devdroid:{source:{source:'github',repo:'example/market'}}}}));failed.env.FAIL_AT='plugin';
  const error=await applyUpdate(await prepare(failed),{env:failed.env,confirmed:true,platform:'linux'});assert.equal(error.ok,false);
  assert.match(error.recovery,/extraKnownMarketplaces\.devdroid\.source\.ref to "v1\.0\.0"/);assert.match(error.recovery,/ref = "v1\.0\.0" under \[marketplaces\.devdroid\]/);assert.doesNotMatch(error.recovery,/codex plugin marketplace add/);
  // Codex's add enables its target, so the hint says how to keep a disabled plugin disabled.
  assert.match(error.recovery,/codex plugin add apple-docs@devdroid \(it was disabled: set enabled = false under \[plugins\."apple-docs@devdroid"\] in config\.toml afterwards\)/);
});
test('a failed update from a release with no tag in the repository names no tag to return to',async t=>{
 // 0.1.0 was published without a tag; recovery must not send the user to one.
 const f=fixture(t),{planUpdate,applyUpdate}=await import('../scripts/update.mjs'),fetcher=f.fetcher;
 const plan=await planUpdate({env:f.env,fetcher:async(url,options)=>url.includes('/git/ref/tags/')?{ok:false,status:404}:fetcher(url,options)});
 f.env.FAIL_AT='plugin';const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,false);
 assert.match(result.recovery,/no tag to return to.*Fix the reported problem, then run the update again/);assert.doesNotMatch(result.recovery,/v1\.0\.0/);
});
test('private source override is previewed and used by both hosts; token stays out of disk and argv',async t=>{
 const f=fixture(t,{runtimes:false}),{planUpdate,applyUpdate}=await import('../scripts/update.mjs');const token='private-fixture-secret';f.env.GH_TOKEN=token;f.env.DEVDROID_UPDATE_SOURCE='example/private-trial';f.env.DEVDROID_UPDATE_CHANNEL='prerelease';
 const plan=await planUpdate({env:f.env,fetcher:async(url,options)=>{assert.match(url,/example\/private-trial/);assert.equal(options.headers.Authorization,'Bearer '+token);return {ok:true,json:async()=>url.includes('releases?')?[{tag_name:'v1.1.0',body:'Trial'}]:{content:Buffer.from('## 1.1.0\n\nTrial.').toString('base64')},};}});
 assert.equal(plan.repo,'example/private-trial');assert.ok(!JSON.stringify(plan).includes(token));const result=await applyUpdate(plan,{env:f.env,confirmed:true});assert.equal(result.ok,true);assert.ok(!JSON.stringify(result).includes(token));assert.ok(!JSON.stringify(f.calls()).includes(token));assert.ok(!fs.readFileSync(path.join(f.env.XDG_CACHE_HOME,'devdroid/last-update.json'),'utf8').includes(token));assert.ok(f.calls().some(c=>c.args.includes('example/private-trial#v1.1.0')));
});
test('private repository without authentication gives a plain fix before any update',async t=>{
 const f=fixture(t,{runtimes:false}),{planUpdate}=await import('../scripts/update.mjs');f.env.DEVDROID_UPDATE_SOURCE='example/private-trial';delete f.env.GH_TOKEN;delete f.env.GITHUB_TOKEN;
 await assert.rejects(planUpdate({env:f.env,fetcher:async()=>({ok:false,status:404})}),/gh auth login.*GH_TOKEN/);assert.ok(f.calls().every(c=>c.bin==='gh'||c.args.includes('list')));
});
test('career installed but never set up does not fail the update; a set-up career that fails its doctor still does',async t=>{
 const {applyUpdate}=await import('../scripts/update.mjs');
 const f=fixture(t,{runtimes:false});f.env.CAREER_DOCTOR_BAD='1';
 const result=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'linux'});
 assert.equal(result.ok,true,result.error);assert.ok(result.skipped.includes('career not set up'));assert.ok(!f.calls().some(c=>c.bin==='python3'));
 f.put(path.join(f.env.CAREER_HOME,'settings.json'),{});
 const failed=await applyUpdate(await prepare(f),{env:f.env,confirmed:true,platform:'linux'});
 assert.equal(failed.ok,false);assert.match(failed.error,/"check":"profile"/);
});
// The public unnumbered release has no core: the person installs the core by hand, while Claude
// Code reports every other plugin by its commit.
function unnumbered(f){
 const rows=JSON.parse(fs.readFileSync(path.join(f.home,'claude-list.json')));
 for(const row of rows)if(row.id!=='devdroid@devdroid')row.version='f8fe6c5de2ad';
 f.put(path.join(f.home,'claude-list.json'),rows);
 return f.fetcher;
}
test('an update from the unnumbered release shows the notes of every release up to the latest',async t=>{
 const f=fixture(t,{legacyDocs:true,runtimes:false}),{planUpdate}=await import('../scripts/update.mjs');
 const plan=await planUpdate({env:f.env,fetcher:unnumbered(f),platform:'linux'});
 assert.equal(plan.installed,'unnumbered');assert.match(plan.notes,/^## 1\.1\.0/m);assert.match(plan.notes,/^## 1\.0\.0/m);
});
test('a failed update from the unnumbered release neither pins the version just installed nor names removed docs',async t=>{
 const f=fixture(t,{legacyDocs:true,runtimes:false}),{planUpdate,applyUpdate}=await import('../scripts/update.mjs');
 f.put(path.join(f.env.CAREER_HOME,'settings.json'),{});f.env.CAREER_DOCTOR_BAD='1';
 const result=await applyUpdate(await planUpdate({env:f.env,fetcher:unnumbered(f),platform:'linux'}),{env:f.env,confirmed:true,platform:'linux'});
 assert.equal(result.ok,false);assert.ok(result.completed.includes('claude:removed docs@devdroid'));
 assert.doesNotMatch(result.recovery,/#v1\.|"v1\./);assert.doesNotMatch(result.recovery,/(?<![-\w])docs@devdroid/);
});
// Each app's devdroid plugins as a person would check them: Claude Code's list, and Codex's list,
// settings tables and cached copies (Codex keeps a table and copy it no longer lists).
function plugins(f){
 const config=fs.readFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'utf8'),cache=path.join(f.env.CODEX_HOME,'plugins/cache/devdroid');
 const enabled=id=>{const section=config.split('[plugins.'+JSON.stringify(id)+']')[1]?.split('\n[')[0];return section?section.includes('enabled = true'):true;};
 const codex=JSON.parse(fs.readFileSync(path.join(f.home,'codex-list.json'))).installed.map(r=>[r.pluginId,enabled(r.pluginId),JSON.parse(fs.readFileSync(path.join(cache,r.name,'local/.codex-plugin/plugin.json'))).version]).sort();
 return {
  claude:JSON.parse(fs.readFileSync(path.join(f.home,'claude-list.json'))).map(r=>[r.id,r.scope,r.version,r.enabled,r.projectPath||'']).sort(),
  codex,codexTables:[...config.matchAll(/^\[plugins\."([^"]+)"\]/gm)].map(m=>m[1]).filter(id=>!codex.some(r=>r[0]===id)),
  codexCache:fs.readdirSync(cache).filter(name=>!codex.some(r=>r[0]===name+'@devdroid')),
 };
}
// Do what the printed recovery says, as a person would: set the refs it names, then run each
// command after "then run", from the folder a "(from DIR)" note names. Every command must succeed.
function followRecovery(f,text){
 const ref=text.match(/pin the devdroid marketplace back to (v[\d.]+)/)[1],config=path.join(f.env.CODEX_HOME,'config.toml');
 const toml=fs.readFileSync(config,'utf8'),pinned=/(\[marketplaces\.devdroid\][^[]*?ref = )"[^"]*"/;
 fs.writeFileSync(config,pinned.test(toml)?toml.replace(pinned,'$1"'+ref+'"'):toml.replace('[marketplaces.devdroid]\n','[marketplaces.devdroid]\nref = "'+ref+'"\n'));
 for(const part of text.split(' | '))for(let step of part.slice(part.indexOf('then run ')+9).replace(/\. Keep the runtime backup until verified\.$/,'').split('; ')){
  let cwd=f.home,disabled;
  const off=step.match(/^(.*) \(it was disabled: set enabled = false under \[plugins\."(.+)"\] in config\.toml afterwards\)$/);if(off)[,step,disabled]=off;
  const from=step.match(/^(.*) \(from (.*)\)$/);if(from)[,step,cwd]=from;
  const [bin,...args]=step.split(' '),run=require('node:child_process').spawnSync(path.join(f.home,'bin',bin),args,{cwd,env:f.env,encoding:'utf8'});
  assert.equal(run.status,0,step+' failed: '+run.stderr);
  if(disabled)fs.writeFileSync(config,fs.readFileSync(config,'utf8').replace('[plugins.'+JSON.stringify(disabled)+']\nenabled = true','[plugins.'+JSON.stringify(disabled)+']\nenabled = false'));
 }
}
test('following the recovery after a late failure returns each app to exactly the plugins it had, without what the old release lacks',async t=>{
 // The installed 1.0.0 tag has no core (it was installed by hand from 1.1.0) and still has docs,
 // and 1.1.0's career pulls session-tools in. The update fails at the end, after docs has moved.
 const f=fixture(t,{legacyDocs:true,runtimes:false,scope:'project',offers:['session-tools','dev-tools','utils','docs','text','sign-in','career']}),{planUpdate,applyUpdate}=await import('../scripts/update.mjs');
 const rows=JSON.parse(fs.readFileSync(path.join(f.home,'claude-list.json')));rows.find(r=>r.id==='devdroid@devdroid').version='1.1.0';f.put(path.join(f.home,'claude-list.json'),rows);
 f.put(path.join(f.home,'claude-cache/devdroid/.claude-plugin/plugin.json'),{name:'devdroid',version:'1.1.0'});
 f.put(path.join(f.home,'deps.json'),{'1.1.0':{'career@devdroid':['session-tools@devdroid']}});f.put(path.join(f.home,'offers.json'),{'v1.0.0':['session-tools','dev-tools','utils','docs','text','sign-in','career']});
 fs.appendFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'\n[marketplaces.devdroid]\nsource_type = "git"\nsource = "https://github.com/example/market.git"\n');
 const before=plugins(f);
 f.put(path.join(f.env.CAREER_HOME,'settings.json'),{});f.env.CAREER_DOCTOR_BAD='1';
 const result=await applyUpdate(await planUpdate({env:f.env,fetcher:f.fetcher,platform:'darwin'}),{env:f.env,confirmed:true,platform:'darwin'});
 assert.equal(result.ok,false);assert.ok(result.completed.includes('claude:removed docs@devdroid'));
 assert.match(result.recovery,/v1\.0\.0 has no devdroid core, so these steps remove it\. To update again later, take the ref these steps set back out of settings\.json and config\.toml, then install the core again: in Claude Code, run claude plugin marketplace add example\/market, claude plugin marketplace update devdroid and claude plugin install devdroid@devdroid --scope user; in Codex, run codex plugin marketplace upgrade devdroid and codex plugin add devdroid@devdroid\. Then update as usual\./);
 followRecovery(f,result.recovery);
 const after=plugins(f),core=r=>r[0]!=='devdroid@devdroid';
 assert.deepEqual(after.claude,before.claude.filter(core).map(r=>[r[0],r[1],'1.0.0',r[3],r[4]]));
 assert.deepEqual(after.codex,before.codex.filter(core).map(r=>[r[0],r[1],'1.0.0']));
 assert.deepEqual([after.codexTables,after.codexCache],[[],[]]);
 // Updating again later: take the ref back out, install the core as the recovery says, then update.
 const config=path.join(f.env.CODEX_HOME,'config.toml');fs.writeFileSync(config,fs.readFileSync(config,'utf8').replace(/^ref = .*\n/m,''));
 for(const app of result.recovery.match(/then install the core again: (.*)\. Then update as usual\./)[1].split('; '))for(const step of app.replace(/^in [\w ]+, run /,'').split(/, | and /)){
  const [bin,...args]=step.split(' '),run=require('node:child_process').spawnSync(path.join(f.home,'bin',bin),args,{cwd:f.home,env:f.env,encoding:'utf8'});
  assert.equal(run.status,0,step+' failed: '+run.stderr);
 }
 delete f.env.CAREER_DOCTOR_BAD;
 const again=await applyUpdate(await planUpdate({env:f.env,fetcher:f.fetcher,platform:'darwin'}),{env:f.env,confirmed:true,platform:'darwin'});assert.equal(again.ok,true,again.error);
});
test('a plugin that did not install the new release stops the update before docs move or the other app changes',async t=>{
 const f=fixture(t,{legacyDocs:true,runtimes:false}),{planUpdate,applyUpdate}=await import('../scripts/update.mjs');
 fs.appendFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'\n[marketplaces.devdroid]\nsource_type = "git"\nsource = "https://github.com/example/market.git"\n');
 const before=plugins(f);f.env.STALE_PLUGIN='text@devdroid';
 const result=await applyUpdate(await planUpdate({env:f.env,fetcher:f.fetcher,platform:'darwin'}),{env:f.env,confirmed:true,platform:'darwin'});
 assert.equal(result.ok,false);assert.match(result.error,/claude text@devdroid did not install v1\.1\.0/);
 assert.ok(!f.calls().some(c=>c.args[1]==='install'&&c.args[2]==='apple-docs@devdroid'));assert.ok(!f.calls().some(c=>c.bin==='codex'&&['add','remove'].includes(c.args[1])));
 delete f.env.STALE_PLUGIN;followRecovery(f,result.recovery);
 assert.deepEqual(plugins(f),before);
});
