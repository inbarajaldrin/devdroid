require('./support/environment.cjs');
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const os=require('node:os');

function fixture(t,{runtimes=true,codex=true,accounts=['main','personal']}={}){
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'devdroid-update-'));t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  const env={...process.env,HOME:home,CLAUDE_CONFIG_DIR:path.join(home,'.claude'),CODEX_HOME:path.join(home,'.codex'),XDG_CACHE_HOME:path.join(home,'.cache'),XDG_CONFIG_HOME:path.join(home,'.config'),TEXT_HOME:path.join(home,'.devdroid/text'),SIGN_IN_HOME:path.join(home,'.devdroid/browser'),CAREER_HOME:path.join(home,'.devdroid/career'),FIXTURE_HOME:home,PATH:path.join(home,'bin')};
  const put=(file,data)=>{fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,typeof data==='string'?data:JSON.stringify(data));};
  const plugins=['devdroid','text','sign-in','career','docs'];
  const claude=plugins.map(name=>({id:name+'@devdroid',version:'1.0.0',scope:'user',enabled:name!=='docs',installPath:path.join(home,'claude-cache',name)}));
  const codexRows=codex?plugins.filter(n=>n!=='career').map(name=>({pluginId:name+'@devdroid',name,marketplaceName:'devdroid',installed:true,enabled:name!=='docs',version:'local',source:{source:'local',path:path.join(home,'marketplace/plugins',name)},marketplaceSource:{sourceType:'git',source:'https://github.com/example/market.git'}})):[];
  put(path.join(env.CODEX_HOME,'config.toml'),'# keep this comment\n[plugins."docs@devdroid"]\nenabled = false\n');
  put(path.join(home,'claude-list.json'),claude);put(path.join(home,'codex-list.json'),{installed:codexRows,available:[{name:'utils',marketplaceName:'devdroid',installed:false}]});
  put(path.join(env.CLAUDE_CONFIG_DIR,'plugins/known_marketplaces.json'),{devdroid:{source:{source:'github',repo:'example/market'},installLocation:path.join(home,'marketplace')}});
  for(const p of claude)put(path.join(p.installPath,'.claude-plugin/plugin.json'),{name:p.id.split('@')[0],version:'1.0.0'});
  for(const p of codexRows)put(path.join(env.CODEX_HOME,'plugins/cache/devdroid',p.name,'local/.codex-plugin/plugin.json'),{name:p.name,version:'1.0.0'});
  put(path.join(home,'marketplace/plugins/devdroid/.claude-plugin/plugin.json'),{name:'devdroid',version:'1.1.0'});
  if(runtimes){
    for(const account of accounts){const dir=account==='main'?env.TEXT_HOME:path.join(env.TEXT_HOME,'accounts',account);put(path.join(dir,'runtime/marker'),'old text '+account);put(path.join(dir,'config.json'),{account,custom:'keep'});put(path.join(dir,'rules.json'),{rules:[]});put(path.join(dir,'source-manifest.json'),{old:true});put(path.join(dir,'state.json'),{live:'preserve'});put(path.join(dir,'auth/creds.json'),{secret:'preserve'});}
    put(path.join(env.SIGN_IN_HOME,'install.json'),{old:true});put(path.join(env.SIGN_IN_HOME,'runtime/marker'),'old browser');put(path.join(env.SIGN_IN_HOME,'opencli/marker'),'old cli');put(path.join(env.SIGN_IN_HOME,'opencli-extension/marker'),'old extension');put(path.join(env.SIGN_IN_HOME,'profiles/person/marker'),'preserve login');
  }
  const fake=`#!${process.execPath}
const fs=require('node:fs'),path=require('node:path');const home=process.env.FIXTURE_HOME,args=process.argv.slice(2),bin=path.basename(process.argv[1]);
fs.appendFileSync(path.join(home,'calls.jsonl'),JSON.stringify({bin,args})+'\\n');
const read=f=>JSON.parse(fs.readFileSync(path.join(home,f),'utf8'));const put=(f,x)=>{fs.mkdirSync(path.dirname(f),{recursive:true});fs.writeFileSync(f,typeof x==='string'?x:JSON.stringify(x));};
const output=x=>console.log(JSON.stringify(x));
if(bin==='claude'&&args[1]==='list')output(read('claude-list.json'));
else if(bin==='codex'&&args[1]==='list')output(read('codex-list.json'));
else if(bin==='codex'&&args[1]==='marketplace'&&args[2]==='list')output({marketplaces:[{name:'devdroid',root:path.join(home,'marketplace'),marketplaceSource:{sourceType:'git',source:'https://github.com/example/market.git'}}]});
else if(bin==='claude'&&args[1]==='update'){
 if(process.env.FAIL_AT==='plugin'){console.error('plugin failed');process.exit(1);}
 const rows=read('claude-list.json');for(const p of rows.filter(p=>p.id===args[2])){p.version='1.1.0';put(path.join(p.installPath,'.claude-plugin/plugin.json'),{name:p.id.split('@')[0],version:p.version});}put(path.join(home,'claude-list.json'),rows);output({ok:true});
}
else if(bin==='codex'&&args[1]==='add'){const name=args[2].split('@')[0],root=path.join(process.env.CODEX_HOME,'plugins/cache/devdroid',name,'local');put(path.join(root,'.codex-plugin/plugin.json'),{name,version:'1.1.0'});if(name==='docs'){const file=path.join(process.env.CODEX_HOME,'config.toml');put(file,fs.readFileSync(file,'utf8').replace('enabled = false','enabled = true'));}output({plugin_id:args[2],name,version:'local',installed_path:root});}
else if(bin==='node'){
 const script=args[0],command=args[1];
 if(script.endsWith('setup.cjs')&&command==='install'){
  const base=args[args.indexOf('--directory')+1],account=args[args.indexOf('--account')+1],dir=account==='main'?base:path.join(base,'accounts',account);put(path.join(dir,'runtime/marker'),'new text '+account);put(path.join(dir,'source-manifest.json'),{new:true});
  if(process.env.FAIL_AT==='text-'+account){console.error('upgrade failed for '+account);process.exit(1);}output({ok:true});
 }else if(script.endsWith('sign-in.mjs')&&command==='setup'){put(path.join(process.env.SIGN_IN_HOME,'runtime/marker'),'new browser');put(path.join(process.env.SIGN_IN_HOME,'opencli/marker'),'new cli');put(path.join(process.env.SIGN_IN_HOME,'install.json'),{new:true});output({ok:true,data:{healthy:true}});}
 else if(command==='review-needed')output({ok:true,data:fs.existsSync(path.join(home,'review-needed.json'))?read('review-needed.json'):{count:0,logins:[]}});
 else if(command==='doctor'&&process.env.DOCTOR_BAD==='1'&&!script.includes('runtime/'))output({ok:false,issues:[{code:'BAD_HEALTH',error:'fake health failure'}],next:'run repair'});
 else output({ok:true,data:{healthy:true}});
}else if(bin==='launchctl'){
 const file=path.join(home,'launchd-state.json'),state=fs.existsSync(file)?JSON.parse(fs.readFileSync(file)):{};
 const target=args[args.length-1];if(args[0]==='print')console.log('state = '+(state[target]===false?'waiting':'running'));
 else {state[target]=args[0]!=='kill';put(file,state);}
}else if(bin==='systemctl'){}
else if(['claude','codex'].includes(bin)&&args[1]==='marketplace')output({ok:true});
else if(bin==='python3'&&args[0].endsWith('migration.py')){
 if(args[1]!=='preview'){console.error('Migration apply requires injected reviewed operations');process.exit(99);}
 const source=args[args.indexOf('--source')+1],operations=args.includes('--operations')?JSON.parse(fs.readFileSync(args[args.indexOf('--operations')+1],'utf8')):null;
 output({version:1,source,destination:path.join(home,'.devdroid/career'),layout:'harness',files:[],mappings:[],counts:{postings:0,applications:0,questions:0,chat:0,open_questions:0},require_phone:!args.includes('--web-only'),operations,digest:'fixture-reviewed-digest'});
}
else if(bin==='python3'&&args.includes('--record-defaults'))output(fs.existsSync(path.join(home,'role-default-review.json'))?read('role-default-review.json'):{roles:[],notices:[],defaults_token:'a'.repeat(64)});
else if(bin==='python3')output({ok:true,checks:[{check:'workspace',ok:true}]});
else {console.error('Forbidden fixture command: '+bin+' '+args.join(' '));process.exit(99);}
`;
  for(const name of ['claude','codex','node','python3','launchctl','systemctl','gh','curl','git','npm','ssh']){const file=path.join(home,'bin',name);put(file,fake);fs.chmodSync(file,0o700);}
  return {home,env,put,calls:()=>fs.existsSync(path.join(home,'calls.jsonl'))?fs.readFileSync(path.join(home,'calls.jsonl'),'utf8').trim().split('\n').map(JSON.parse):[],fetcher:async url=>({ok:true,json:async()=>url.endsWith('releases/latest')?{tag_name:'v1.1.0',body:'Release 1.1.0'}:{content:Buffer.from('# Changelog\n\n## 1.1.0\n\nNew update.\n\n## 1.0.0\n\nOld.').toString('base64')}})};
}
async function prepare(f){const {planUpdate}=await import('../scripts/update.mjs');return planUpdate({env:f.env,fetcher:f.fetcher});}
test('Career update reports changed defaults without acknowledging user overrides',async t=>{
  const f=fixture(t,{runtimes:false});
  f.put(path.join(f.env.CAREER_HOME,'settings.json'),{roles:{worker:{count:4}}});
  const report={roles:[],notices:[{role:'worker',code:'ROLE_DEFAULT_CHANGED',message:'Your override was kept.'}],defaults_token:'b'.repeat(64)};
  f.put(path.join(f.home,'role-default-review.json'),report);
  const plan=await prepare(f);
  assert.ok(!f.calls().some(c=>c.args.includes('--record-defaults')));
  const {applyUpdate}=await import('../scripts/update.mjs');
  const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});
  assert.equal(result.ok,true);
  assert.deepEqual(result.careerReview.roleDefaults,{state:'observed',notices:report.notices,token:report.defaults_token});
  const calls=f.calls().filter(c=>c.args.includes('roles'));
  assert.equal(calls.length,1);assert.ok(calls[0].args.includes('--record-defaults'));
  assert.ok(!f.calls().some(c=>c.args.includes('--acknowledge-defaults')));
});
test('unreadable role-default history is reported without undoing a finished update',async t=>{
  const f=fixture(t,{runtimes:false});
  f.put(path.join(f.env.CAREER_HOME,'settings.json'),{});
  f.put(path.join(f.home,'role-default-review.json'),{notices:'malformed'});
  const plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');
  const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});
  assert.equal(result.ok,true);assert.match(result.message,/need repair/);
  assert.equal(result.careerReview.roleDefaults.code,'ROLE_DEFAULTS_UNAVAILABLE');
  assert.ok(!f.calls().some(c=>c.args.includes('--acknowledge-defaults')));
});
test('preview has intervening notes and makes no mutations; applying requires confirmation',async t=>{
  const f=fixture(t),plan=await prepare(f);assert.match(plan.notes,/New update/);assert.doesNotMatch(plan.notes,/Old\./);assert.equal(plan.latest,'1.1.0');assert.ok(f.calls().every(c=>c.args.includes('list')));
  const {applyUpdate}=await import('../scripts/update.mjs');await assert.rejects(applyUpdate(plan,{env:f.env}),/confirm/i);assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'runtime/marker'),'utf8'),'old text main');
});
test('success updates both hosts, disabled plugins, every installed account and each doctor',async t=>{
  const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,true);assert.match(result.message,/all good on v1.1.0/);
  const calls=f.calls();assert.ok(calls.some(c=>c.bin==='codex'&&c.args.slice(0,3).join(' ')==='plugin marketplace upgrade'));assert.ok(calls.some(c=>c.bin==='claude'&&c.args[2]==='docs@devdroid'));
  assert.equal(calls.filter(c=>c.bin==='node'&&c.args[1]==='install').length,2);assert.ok(calls.filter(c=>c.args[1]==='install').every(c=>c.args.includes('--upgrade')));assert.ok(calls.some(c=>c.bin==='python3'&&c.args[0].endsWith('doctor.py')));
  assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'runtime/marker'),'utf8'),'new text main');assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'runtime/marker'),'utf8'),'new browser');assert.equal(JSON.parse(fs.readFileSync(path.join(f.env.TEXT_HOME,'auth/creds.json'))).secret,'preserve');assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'profiles/person/marker'),'utf8'),'preserve login');
  assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'accounts/personal/runtime/marker'),'utf8'),'new text personal');assert.equal(fs.existsSync(path.join(f.env.TEXT_HOME,'accounts/personal/accounts')),false);
  assert.equal(fs.readFileSync(path.join(f.env.CODEX_HOME,'config.toml'),'utf8'),'# keep this comment\n[plugins."docs@devdroid"]\nenabled = false\n');
  assert.ok(result.backup);assert.match(result.reload,/reload-plugins/);assert.match(result.reload,/restart/i);
  assert.deepEqual(result.signInReview,{count:0,logins:[]});assert.equal(result.signInReview.prompt,undefined);
});

test('career preview imports into standard home and applying requires reviewed operations',async t=>{
  const f=fixture(t),root=path.join(f.home,'Career');
  fs.mkdirSync(path.join(root,'harness/data/postings'),{recursive:true});
  const env={...f.env,CAREER_HOME:root};
  const {careerUpdate,planUpdate,applyUpdate}=await import('../scripts/update.mjs');
  const review=careerUpdate([{plugins:[{name:'career',path:'/installed/career'}]}],env);
  assert.equal(review.workspace,path.join(f.home,'.devdroid/career'));
  assert.equal(review.source,root);assert.equal(review.migration.status,'confirmation-required');
  assert.equal(review.workspaceChoice,undefined);assert.equal(review.migration.plan.require_phone,true);
  const plan=await planUpdate({env,fetcher:f.fetcher});
  const result=await applyUpdate(plan,{env,confirmed:true,platform:'darwin'});
  assert.equal(result.ok,false);assert.match(result.error,/reviewed operations/);
  assert.ok(!f.calls().some(c=>c.args.includes('carry')||c.args[1]==='update'||c.args[1]==='install'));
  assert.deepEqual(fs.readdirSync(root),['harness']);
});

test('confirmed update runs the reviewed career transaction after runtime health',async t=>{
  const f=fixture(t),root=path.join(f.home,'Career'),operations=path.join(f.home,'career-operations.json');
  fs.mkdirSync(path.join(root,'harness/data/postings'),{recursive:true});
  f.put(operations,Object.fromEntries(['quiesce','carry','switch','health','rollback'].map(n=>[n,['fixture-operation',n,'{home}']])));
  const env={...f.env,CAREER_HOME:root,CAREER_MIGRATION_OPERATIONS:operations};
  const {planUpdate,applyUpdate}=await import('../scripts/update.mjs'),plan=await planUpdate({env,fetcher:f.fetcher});
  let invoked=0;
  const result=await applyUpdate(plan,{env,confirmed:true,platform:'linux',careerRunner:async(plugin,args,actualEnv)=>{
    if(args[0]==='ready')return {ok:true,ready:true};
    invoked++;assert.equal(args[0],'apply');assert.equal(args.at(-1),'fixture-reviewed-digest');
    const approved=JSON.parse(fs.readFileSync(args[2],'utf8'));
    assert.deepEqual(approved,plan.career.migration.plan);
    assert.ok(f.calls().some(c=>c.args[1]==='doctor'));
    assert.equal(actualEnv,env);
    return {ok:true,workspace:plan.career.workspace,receipt:'/fixture/receipt.json'};
  }});
  assert.equal(result.ok,true);assert.equal(invoked,1);assert.equal(result.careerReview.migration.status,'complete');
  assert.ok(!f.calls().some(c=>c.bin==='python3'&&c.args[0].endsWith('doctor.py')));
});

test('career transaction failure restores already updated runtimes',async t=>{
  const f=fixture(t),root=path.join(f.home,'Career'),operations=path.join(f.home,'career-operations.json');
  fs.mkdirSync(path.join(root,'harness/data/postings'),{recursive:true});
  f.put(operations,Object.fromEntries(['quiesce','carry','switch','health','rollback'].map(n=>[n,['fixture',n]])));
  const env={...f.env,CAREER_HOME:root,CAREER_MIGRATION_OPERATIONS:operations};
  const {planUpdate,applyUpdate}=await import('../scripts/update.mjs');
  const result=await applyUpdate(await planUpdate({env,fetcher:f.fetcher}),{env,confirmed:true,platform:'linux',careerRunner:(plugin,args)=>{if(args[0]==='ready')return {ok:true,ready:true};throw Error('Career transaction rolled back; retained new evidence');}});
  assert.equal(result.ok,false);assert.equal(result.rolledBack,true);
  assert.match(result.error,/retained new evidence/);
  assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'runtime/marker'),'utf8'),'old browser');
});

test('unready phone holds the update before any plugin mutation',async t=>{
  const f=fixture(t),root=path.join(f.home,'Career'),operations=path.join(f.home,'career-operations.json');
  fs.mkdirSync(path.join(root,'harness/data/postings'),{recursive:true});
  f.put(operations,Object.fromEntries(['quiesce','carry','switch','health','rollback'].map(n=>[n,['fixture',n]])));
  const env={...f.env,CAREER_HOME:root,CAREER_MIGRATION_OPERATIONS:operations};
  const {planUpdate,applyUpdate}=await import('../scripts/update.mjs');
  const result=await applyUpdate(await planUpdate({env,fetcher:f.fetcher}),{env,confirmed:true,careerRunner:()=>({ok:true,ready:false})});
  assert.equal(result.ok,false);assert.match(result.error,/not ready/);
  assert.ok(!f.calls().some(c=>c.args[1]==='update'||c.args[1]==='install'||c.args[1]==='setup'));
});

test('unproven career rollback leaves runtimes stopped and reports recovery',async t=>{
  const f=fixture(t),root=path.join(f.home,'Career'),operations=path.join(f.home,'career-operations.json');
  fs.mkdirSync(path.join(root,'harness/data/postings'),{recursive:true});
  f.put(operations,Object.fromEntries(['quiesce','carry','switch','health','rollback'].map(n=>[n,['fixture',n]])));
  const env={...f.env,CAREER_HOME:root,CAREER_MIGRATION_OPERATIONS:operations};
  const {planUpdate,applyUpdate}=await import('../scripts/update.mjs');
  const result=await applyUpdate(await planUpdate({env,fetcher:f.fetcher}),{env,confirmed:true,platform:'linux',careerRunner:(plugin,args)=>{
    if(args[0]==='ready')return {ok:true,ready:true};
    throw Object.assign(Error('unproven ownership'),{report:{code:'MIGRATION_FAILED',rollback_complete:false,receipt:'/fixture/receipt.json'}});
  }});
  assert.equal(result.ok,false);assert.equal(result.rolledBack,false);
  assert.ok(result.rollbackErrors.some(e=>e.includes('remain stopped')));
  const calls=f.calls(),lastStop=calls.findLastIndex(c=>c.args.includes('stop')||c.args.includes('runtime-stop'));
  assert.ok(!calls.slice(lastStop+1).some(c=>c.args.includes('restart')||c.args.includes('runtime-start')));
});

test('career legacy selection is importer input; default legacy users are discovered',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs'),providers=[{plugins:[{name:'career',path:'/installed/career'}]}];
  const standard=path.join(f.home,'.devdroid/career');
  assert.equal(careerUpdate(providers,f.env).workspace,standard);
  const file=path.join(f.home,'.devdroid/career-workspace.json'),saved=path.join(f.home,'Existing Career');
  f.put(file,{version:1,workspace:saved});
  const env={...f.env};delete env.CAREER_HOME;
  assert.equal(careerUpdate(providers,env).source,saved);
  assert.equal(careerUpdate(providers,env).workspace,standard);
  assert.equal(careerUpdate(providers,f.env).source,undefined);
  fs.unlinkSync(file);
  const legacy=path.join(f.home,'Documents/Career');
  fs.mkdirSync(path.join(legacy,'harness/data/postings'),{recursive:true});
  assert.equal(careerUpdate(providers,env).source,legacy);
  assert.equal(careerUpdate([{plugins:[]}],env),undefined);
  fs.writeFileSync(file,'{"version":1,"workspace":"relative"}');
  assert.throws(()=>careerUpdate(providers,env),/Invalid career workspace/);
});
test('legacy code in the default career home is also reorganized',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  fs.mkdirSync(path.join(f.env.CAREER_HOME,'tools'),{recursive:true});
  const result=careerUpdate([{plugins:[{name:'career',path:'/installed/career'}]}],f.env);
  assert.equal(result.migration.plan.source,f.env.CAREER_HOME);
  assert.equal(result.workspace,f.env.CAREER_HOME);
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
test('failure rolls back all touched runtimes and metadata, restarts old services, preserves live state',async t=>{
  const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');f.env.FAIL_AT='text-personal';const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,false);assert.match(result.error,/personal/);assert.equal(result.rolledBack,true);assert.match(result.recovery,/v1.0.0/);
  for(const account of ['main','personal']){const dir=account==='main'?f.env.TEXT_HOME:path.join(f.env.TEXT_HOME,'accounts',account);assert.equal(fs.readFileSync(path.join(dir,'runtime/marker'),'utf8'),'old text '+account);assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir,'source-manifest.json'))),{old:true});assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir,'state.json'))),{live:'preserve'});}
  assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'runtime/marker'),'utf8'),'old browser');assert.deepEqual(JSON.parse(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'install.json'))),{old:true});assert.equal(fs.readFileSync(path.join(f.env.SIGN_IN_HOME,'opencli/marker'),'utf8'),'old cli');
});
test('plugin update failure leaves runtimes untouched and reports recovery',async t=>{
 const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');f.env.FAIL_AT='plugin';const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'darwin'});assert.equal(result.ok,false);assert.ok(!f.calls().some(c=>c.bin==='node'||c.bin==='launchctl'));assert.match(result.recovery,/v1.0.0/);
});
test('runtimes absent are skipped without installing or starting them',async t=>{
 const f=fixture(t,{runtimes:false}),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'linux'});assert.equal(result.ok,true);assert.deepEqual(result.skipped.sort(),['sign-in runtime not installed','text runtime not installed']);assert.equal(fs.existsSync(path.join(f.env.TEXT_HOME,'runtime')),false);assert.ok(!f.calls().some(c=>c.bin==='node'||c.bin==='systemctl'||c.bin==='launchctl'));
 assert.deepEqual(result.signInReview,{count:0,logins:[]});
});
test('a failed doctor rolls back and gives its diagnosis and fix',async t=>{
 const f=fixture(t),plan=await prepare(f),{applyUpdate}=await import('../scripts/update.mjs');f.env.DOCTOR_BAD='1';const result=await applyUpdate(plan,{env:f.env,confirmed:true,platform:'darwin'});assert.equal(result.ok,false);assert.match(result.error,/BAD_HEALTH|fake health failure/);assert.match(result.error,/repair/);assert.ok(f.calls().some(c=>c.bin==='launchctl'));assert.equal(fs.readFileSync(path.join(f.env.TEXT_HOME,'runtime/marker'),'utf8'),'old text main');
});
test('an explicit branch is kept through planning and provider refresh',async t=>{
 const f=fixture(t,{runtimes:false}),{planUpdate,applyUpdate}=await import('../scripts/update.mjs');f.env.DEVDROID_UPDATE_CHANNEL='prerelease';f.env.DEVDROID_UPDATE_REF='test-release';
 const plan=await planUpdate({env:f.env,fetcher:async url=>({ok:true,json:async()=>({content:Buffer.from(url.includes('CHANGELOG')?'## 1.1.0\n\nPreview.':'{"version":"1.1.0"}').toString('base64')})})});await applyUpdate(plan,{env:f.env,confirmed:true});
 assert.ok(f.calls().some(c=>c.bin==='claude'&&c.args.includes('example/market#test-release')));assert.ok(f.calls().some(c=>c.bin==='codex'&&c.args.includes('test-release')));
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
