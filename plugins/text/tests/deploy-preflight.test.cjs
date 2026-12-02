require('../../../test-support/home.cjs');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const source=path.resolve(__dirname,'../../..');

function fixture(t){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'deploy-preflight-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  for(const name of ['tools','scripts','shared','plugins/sign-in','plugins/text/scripts/usage-alert.applescript']){
    const dest=path.join(root,name);fs.mkdirSync(path.dirname(dest),{recursive:true});
    fs.cpSync(path.join(source,name),dest,{recursive:true,filter:file=>!file.split(path.sep).some(p=>['node_modules','__pycache__','tests'].includes(p))});
  }
  const log=path.join(root,'actions.log'),checks=path.join(root,'checks.log'),preload=path.join(root,'isolate.cjs');
  fs.writeFileSync(preload,`const fs=require('node:fs'),cp=require('node:child_process');
require('node:os').homedir=()=>${JSON.stringify(root)};
const run=cp.spawnSync;
cp.spawnSync=(bin,argv,options)=>{
  if(bin===process.execPath && argv[0]?.endsWith('/plugins/sign-in/scripts/runtime-check.mjs')){
    fs.appendFileSync(${JSON.stringify(checks)},'checksum\\n');return run(bin,argv,options);
  }
  fs.appendFileSync(${JSON.stringify(log)},JSON.stringify([bin,argv])+'\\n');
  return {status:1,stdout:'',stderr:'Deployment action forbidden in test'};
};
require('node:module').syncBuiltinESMExports();\n`);
  return {root,log,checks,run:args=>spawnSync(process.execPath,['--require',preload,path.join(root,'tools/deploy.mjs'),...args],{encoding:'utf8',timeout:10000,env:{...process.env,HOME:root,SIGN_IN_HOME:path.join(root,'browser-state')}})};
}

for(const [name,file] of [
  ['canonical renderer','shared/mac-alert.applescript'],
  ['text renderer','plugins/text/scripts/usage-alert.applescript'],
  ['sign-in renderer','plugins/sign-in/lib/mac-alert.applescript'],
  ['runtime checksum','plugins/sign-in/README.md'],
  ['runtime file list','plugins/sign-in/lib/unrecorded.mjs']
])test(`deploy refuses stale ${name} before any deployment action`,t=>{
  const f=fixture(t);fs.appendFileSync(path.join(f.root,file),'\n');
  const result=f.run(['--host','fixture.invalid']);
  assert.equal(fs.existsSync(f.log),false,'preflight must run before SSH, copies, installs or plugin actions');
  assert.notEqual(result.status,0);
  assert.match(result.stdout+result.stderr,/preflight/i);
});

test('deploy accepts matching renderer copies and a current checksum manifest',t=>{
  const f=fixture(t),result=f.run(['--host','fixture.invalid','--only','plugins']);
  assert.equal(result.status,0,result.stderr+result.stdout);
  assert.equal(fs.existsSync(f.log),false);
  assert.equal(fs.readFileSync(f.checks,'utf8'),'checksum\n');
});

test('the vendor check CLI refuses drift when invoked through a symlink',t=>{
  const f=fixture(t),link=path.join(f.root,'linked-source');fs.symlinkSync(f.root,link,'dir');
  fs.appendFileSync(path.join(f.root,'shared/mac-alert.applescript'),'\n');
  const result=spawnSync(process.execPath,[path.join(link,'scripts/vendor-mac-alert.mjs'),'--check'],{encoding:'utf8',timeout:10000});
  assert.notEqual(result.status,0,'a symlinked invocation must still execute the check');
  assert.match(result.stderr,/differs from shared/);
});
