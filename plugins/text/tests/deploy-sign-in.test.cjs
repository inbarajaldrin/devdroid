require('../../../test-support/home.cjs');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const source=path.resolve(__dirname,'../../..');

// Node 22 writes an ExperimentalWarning for SQLite to stderr on every sign-in setup; the result is on stdout.
test('deploy reports a healthy sign-in setup as ok when node warns on stderr',t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'deploy-sign-in-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  for(const name of ['tools','scripts','shared','plugins/sign-in','plugins/text/scripts/usage-alert.applescript']){
    const dest=path.join(root,name);fs.mkdirSync(path.dirname(dest),{recursive:true});
    fs.cpSync(path.join(source,name),dest,{recursive:true,filter:file=>!file.split(path.sep).some(p=>['node_modules','__pycache__','tests'].includes(p))});
  }
  fs.mkdirSync(path.join(root,'.devdroid/browser'),{recursive:true});fs.writeFileSync(path.join(root,'.devdroid/browser/install.json'),'{}');
  const preload=path.join(root,'isolate.cjs');
  fs.writeFileSync(preload,`const cp=require('node:child_process');
require('node:os').homedir=()=>${JSON.stringify(root)};
const run=cp.spawnSync;
cp.spawnSync=(bin,argv,options)=>{
  if(bin===process.execPath&&argv[0]?.endsWith('/plugins/sign-in/scripts/runtime-check.mjs'))return run(bin,argv,options);
  if(bin===process.execPath&&argv[0]?.endsWith('/plugins/sign-in/scripts/sign-in.mjs')&&argv[1]==='setup')
    return {status:0,stdout:JSON.stringify({ok:true,data:{healthy:true}},null,2)+'\\n',stderr:'(node:1) ExperimentalWarning: SQLite is an experimental feature and might change at any time\\n'};
  return {status:1,stdout:'',stderr:'Deployment action forbidden in test'};
};
require('node:module').syncBuiltinESMExports();\n`);
  const result=spawnSync(process.execPath,['--require',preload,path.join(root,'tools/deploy.mjs'),'--only','sign-in'],{encoding:'utf8',timeout:10000,env:{...process.env,HOME:root,SIGN_IN_HOME:path.join(root,'browser-state')}});
  assert.equal(result.status,0,result.stdout+result.stderr);
});
