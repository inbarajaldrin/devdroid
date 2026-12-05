require('./support/environment.cjs');
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const {spawnSync}=require('node:child_process');
const career=path.resolve(__dirname,'../../career');
const providers=[{plugins:[{name:'career',path:career}]}];

function fixture(t){
  const home=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'career-ownership-')));
  t.after(()=>{
    function writable(folder){fs.chmodSync(folder,0o700);for(const entry of fs.readdirSync(folder,{withFileTypes:true})){
      const file=path.join(folder,entry.name);if(entry.isDirectory())writable(file);else if(!entry.isSymbolicLink())fs.chmodSync(file,0o600);
    }}
    writable(home);fs.rmSync(home,{recursive:true,force:true});
  });
  const put=(file,value)=>{fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,typeof value==='string'?value:JSON.stringify(value));};
  const seed=(root,harness)=>{
    const material=harness?path.join(root,'harness'):root;
    for(const name of ['postings','questions'])fs.mkdirSync(path.join(material,'data',name),{recursive:true});
    const artifact=harness?'applications/acme/2026-12_role':'data/applications/job';
    fs.mkdirSync(path.join(root,artifact),{recursive:true});
    put(path.join(material,'data/postings/job.json'),{id:'job',status:'applied',materials:{application_dir:harness?artifact:'applications/job'}});
    if(harness)put(path.join(material,'data/chat/thread.jsonl'),'{"n":1,"text":"fixture"}\n');
    else put(path.join(material,'data/chat.json'),[{n:1,text:'fixture'}]);
    put(path.join(material,'profile.yml'),'name: Fixture\n');
    put(path.join(material,harness?'STATE.md':'rulings.md'),'Fixture rulings\n');
    put(path.join(material,harness?'WRITING.md':'writing.md'),'Fixture voice\n');
    return root;
  };
  const root=seed(path.join(home,'Existing Career'),true),destination=path.join(home,'.devdroid/career');
  const env={...process.env,HOME:home,CAREER_HOME:root,CAREER_MIGRATION_WEB_ONLY:'confirmed'};
  const python=spawnSync(process.env.CAREER_PYTHON||'python3',['-c','import sys; print(sys.executable)'],{env,encoding:'utf8'});
  assert.equal(python.status,0,python.stderr);env.CAREER_PYTHON=python.stdout.trim();
  const registry=path.join(home,'.devdroid/career-writers.json');
  const files=(folder=home)=>{
    const result={};
    function visit(current){for(const entry of fs.readdirSync(current,{withFileTypes:true})){
      const file=path.join(current,entry.name);if(entry.isDirectory())visit(file);else result[path.relative(folder,file)]=fs.readFileSync(file).toString('base64');
    }}
    visit(folder);return result;
  };
  const policy=selected=>spawnSync(env.CAREER_PYTHON,[path.join(career,'tools/runtime.py'),'--require-writer',selected],{env,encoding:'utf8'});
  return {home,root,destination,env,registry,put,files,policy,seed};
}

test('legacy writer registries cannot enable a source; preview targets the standard home without writes',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  for(const entry of [{version:1,workspaces:{}},{version:1,workspaces:{[f.root]:{writer:'career',owner_extension:{keep:true}}}}]){
    f.put(f.registry,entry);const before=f.files();
    for(const selected of [f.root,path.join(f.root,'harness')]){
      const preview=careerUpdate(providers,{...f.env,CAREER_HOME:selected});
      assert.equal(preview.workspace,f.destination);assert.equal(preview.source,f.root);
      assert.equal(preview.layout,'career');assert.equal(preview.writerDecisionRequired,false);
      assert.equal(preview.migration.status,'confirmation-required');assert.equal(preview.migration.plan.destination,f.destination);
      assert.equal(preview.workspaceChoice,undefined);
      const guard=f.policy(selected);
      assert.equal(guard.status,1);assert.equal(JSON.parse(guard.stderr).code,'WORKSPACE_READ_ONLY');
    }
    assert.deepEqual(f.files(),before);
  }
});

test('malformed legacy registries confer no authority and an unavailable importer fails visibly',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  for(const invalid of [[],{version:1,workspaces:[]}]){
    f.put(f.registry,invalid);const before=f.files();
    assert.equal(careerUpdate(providers,f.env).migration.status,'confirmation-required');
    assert.equal(JSON.parse(f.policy(f.root).stderr).code,'WORKSPACE_READ_ONLY');
    assert.deepEqual(f.files(),before);
  }
  const before=f.files();
  assert.throws(()=>careerUpdate(providers,{...f.env,CAREER_PYTHON:path.join(f.home,'missing-python')}),/Career migration/);
  assert.deepEqual(f.files(),before);
});

test('malformed importer responses fail visibly without source or ownership writes',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  const fake=path.join(f.home,'fixture-python');
  fs.writeFileSync(fake,'#!'+process.execPath+'\nconsole.log(JSON.stringify({ok:true}));\n',{mode:0o700});
  const before=f.files();
  assert.throws(()=>careerUpdate(providers,{...f.env,CAREER_PYTHON:fake}),/invalid preview/);
  assert.deepEqual(f.files(),before);
});

test('native and saved legacy folders require import; an unchanged standard home needs no Python preview',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  const native=f.seed(path.join(f.home,'native'),false);
  assert.throws(()=>careerUpdate(providers,{...f.env,CAREER_HOME:native,CAREER_PYTHON:path.join(f.home,'unused-missing-python')}),/Career migration/);
  const selected=careerUpdate(providers,{...f.env,CAREER_HOME:native});
  assert.equal(selected.workspace,f.destination);assert.equal(selected.source,native);assert.equal(selected.migration.status,'confirmation-required');
  const env={...f.env,CAREER_PYTHON:path.join(f.home,'unused-missing-python')};delete env.CAREER_HOME;
  assert.equal(careerUpdate(providers,env).workspace,f.destination);
  assert.equal(careerUpdate(providers,env).migration,undefined);
  f.put(path.join(f.home,'.devdroid/career-workspace.json'),{version:1,workspace:native});
  assert.throws(()=>careerUpdate(providers,env),/Career migration/);
  env.CAREER_PYTHON=f.env.CAREER_PYTHON;
  assert.equal(careerUpdate(providers,env).migration.plan.source,native);
  assert.equal(careerUpdate([{plugins:[]}],env),undefined);
});

function operations(f){
  const file=path.join(f.home,'fixture-effects.cjs');
  f.put(file,`const fs=require('node:fs'),path=require('node:path');
const [effect,home]=process.argv.slice(2);
if(effect==='readiness')console.log(JSON.stringify({ready:true,protocol:1,web_ready:true,phone_ready:false}));
else if(effect==='health'&&process.env.FIXTURE_FAIL_HEALTH==='1'){
fs.writeFileSync(path.join(home,'data/new-submit-intent.json'),JSON.stringify({attempted_at:'uncertain fixture evidence'}));process.exitCode=1;
}else console.log(JSON.stringify({ok:true}));\n`);
  const config=path.join(f.home,'operations.json');
  f.put(config,Object.fromEntries(['readiness','quiesce','carry','switch','health','rollback'].map(name=>[name,[process.execPath,file,name,'{home}']])));
  return {...f.env,CAREER_MIGRATION_OPERATIONS:config};
}

test('only confirmed import switches the pointer; source remains a read-only retained archive',async t=>{
  const f=fixture(t),env=operations(f),{careerUpdate}=await import('../scripts/update.mjs');
  const source=f.files(f.root),plan=careerUpdate(providers,env).migration.plan,planFile=path.join(f.home,'plan.json');
  f.put(planFile,plan);
  const entry=path.join(career,'tools/migration.py');
  const before=f.files();
  let result=spawnSync(env.CAREER_PYTHON,[entry,'apply','--plan',planFile,'--confirm','standing-old-approval'],{env,encoding:'utf8'});
  assert.equal(result.status,1);assert.equal(JSON.parse(result.stderr).code,'MIGRATION_CONFIRM');
  assert.deepEqual(f.files(),before);
  result=spawnSync(env.CAREER_PYTHON,[entry,'apply','--plan',planFile,'--confirm',plan.digest],{env,encoding:'utf8'});
  assert.equal(result.status,0,result.stderr);assert.equal(JSON.parse(result.stdout).workspace,f.destination);
  assert.equal(JSON.parse(fs.readFileSync(path.join(f.home,'.devdroid/career-workspace.json'))).workspace,f.destination);
  assert.deepEqual(f.files(f.root),source);
  assert.equal(fs.statSync(path.join(f.root,'harness/profile.yml')).mode&0o222,0);
  assert.equal(JSON.parse(f.policy(f.root).stderr).code,'WORKSPACE_READ_ONLY');
  assert.equal(fs.existsSync(path.join(f.destination,'tools')),false);
});

test('failed confirmed import restores ownership pointer and retains uncertain post-switch evidence',async t=>{
  const f=fixture(t),env={...operations(f),FIXTURE_FAIL_HEALTH:'1'},{careerUpdate}=await import('../scripts/update.mjs');
  const pointer=path.join(f.home,'.devdroid/career-workspace.json');f.put(pointer,{version:1,workspace:f.root,owner_note:'keep'});
  const pointerBefore=fs.readFileSync(pointer),source=f.files(f.root),plan=careerUpdate(providers,env).migration.plan;
  const planFile=path.join(f.home,'plan.json');f.put(planFile,plan);
  const result=spawnSync(env.CAREER_PYTHON,[path.join(career,'tools/migration.py'),'apply','--plan',planFile,'--confirm',plan.digest],{env,encoding:'utf8'});
  assert.equal(result.status,1,result.stdout);const failure=JSON.parse(result.stderr);
  assert.equal(failure.code,'MIGRATION_FAILED');assert.equal(failure.rollback_complete,true);
  assert.deepEqual(fs.readFileSync(pointer),pointerBefore);assert.deepEqual(f.files(f.root),source);
  assert.equal(fs.existsSync(f.destination),false);
  const receipt=JSON.parse(fs.readFileSync(failure.receipt));assert.equal(receipt.status,'reconciliation_required');
  assert.equal(JSON.parse(fs.readFileSync(path.join(path.dirname(failure.receipt),'retained-home/data/new-submit-intent.json'))).attempted_at,'uncertain fixture evidence');
  assert.equal(JSON.parse(f.policy(f.root).stderr).code,'WORKSPACE_READ_ONLY');
});
