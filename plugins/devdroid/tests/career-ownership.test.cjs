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
  t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  const root=path.join(home,'Existing Career');
  fs.mkdirSync(path.join(root,'harness/data/postings'),{recursive:true});
  const env={...process.env,HOME:home,CAREER_HOME:root};
  const python=spawnSync(process.env.CAREER_PYTHON||'python3',['-c','import sys; print(sys.executable)'],{env,encoding:'utf8'});
  assert.equal(python.status,0,python.stderr);
  env.CAREER_PYTHON=python.stdout.trim();
  const registry=path.join(home,'.devdroid/career-writers.json');
  const put=value=>{fs.mkdirSync(path.dirname(registry),{recursive:true});fs.writeFileSync(registry,JSON.stringify(value));};
  const files=()=>{
    const result={};
    function visit(folder){for(const entry of fs.readdirSync(folder,{withFileTypes:true})){
      const p=path.join(folder,entry.name);if(entry.isDirectory())visit(p);else result[path.relative(home,p)]=fs.readFileSync(p,'utf8');
    }}
    visit(home);return result;
  };
  return {home,root,env,registry,put,files};
}

test('shared Python policy reports read-only and enabled harness ownership without writes',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  let before=f.files();
  const off=careerUpdate(providers,f.env);
  assert.equal(off.workspace,f.root);assert.equal(off.readOnly,true);assert.equal(off.writerDecisionRequired,true);
  assert.equal(off.reorganisation.status,'pending-decision');assert.equal(off.reorganisation.automatic,false);
  assert.deepEqual(f.files(),before);
  f.put({version:1,workspaces:{[f.root]:{writer:'career',owner_extension:{keep:true}}}});
  before=f.files();
  for(const selected of [f.root,path.join(f.root,'harness')]){
    const enabled=careerUpdate(providers,{...f.env,CAREER_HOME:selected});
    assert.equal(enabled.workspace,f.root);assert.equal(enabled.readOnly,false);assert.equal(enabled.writerDecisionRequired,false);
    assert.equal(enabled.reorganisation.status,'pending-decision');assert.equal(enabled.reorganisation.automatic,false);
    assert.ok(enabled.health.includes('--offline'));
    assert.equal(enabled.carry.automatic,false);
  }
  assert.deepEqual(f.files(),before);
});

test('invalid registry and unavailable Python never manufacture ownership',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  for(const invalid of [[],{version:1,workspaces:[]}]){
    f.put(invalid);const before=f.files();
    assert.throws(()=>careerUpdate(providers,f.env),/Cannot inspect Career writer ownership.*Unreadable writer registry/);
    assert.deepEqual(f.files(),before);
  }
  assert.throws(()=>careerUpdate(providers,{...f.env,CAREER_PYTHON:path.join(f.home,'missing-python')}),/Cannot inspect Career writer ownership/);
});

test('malformed shared-policy responses fail visibly',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  const fake=path.join(f.home,'fixture-python');
  fs.writeFileSync(fake,'#!'+process.execPath+'\nconsole.log(JSON.stringify({ok:true}));\n',{mode:0o700});
  const before=f.files();
  assert.throws(()=>careerUpdate(providers,{...f.env,CAREER_PYTHON:fake}),/invalid or unavailable policy response/);
  assert.deepEqual(f.files(),before);
});

test('native, saved and default workspace choices retain their existing behavior',async t=>{
  const f=fixture(t),{careerUpdate}=await import('../scripts/update.mjs');
  const native=path.join(f.home,'native');fs.mkdirSync(native);
  const env={...f.env,CAREER_PYTHON:path.join(f.home,'unused-missing-python'),CAREER_HOME:native};
  const chosen=careerUpdate(providers,env);
  assert.equal(chosen.workspace,native);assert.equal(chosen.layout,'career');assert.equal(chosen.readOnly,false);
  assert.equal(chosen.writerDecisionRequired,false);assert.equal(chosen.reorganisation,undefined);
  delete env.CAREER_HOME;
  assert.equal(careerUpdate(providers,env).workspace,path.join(f.home,'.devdroid/career'));
  const saved=path.join(f.home,'.devdroid/career-workspace.json');fs.mkdirSync(path.dirname(saved),{recursive:true});
  fs.writeFileSync(saved,JSON.stringify({version:1,workspace:native}));
  assert.equal(careerUpdate(providers,env).workspace,native);
  assert.equal(careerUpdate([{plugins:[]}],env),undefined);
});
