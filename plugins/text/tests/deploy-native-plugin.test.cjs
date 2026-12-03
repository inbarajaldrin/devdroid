require('../../../test-support/home.cjs');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');

test('native Claude reinstall refreshes unchanged versions by content and preserves a disabled plugin',{timeout:60000},t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'deploy-native-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const market=path.join(root,'market'),home=path.join(root,'home'),config=path.join(home,'.claude'),plugin=path.join(market,'plugins/demo');
  fs.mkdirSync(path.join(plugin,'.claude-plugin'),{recursive:true});fs.mkdirSync(path.join(market,'.claude-plugin'),{recursive:true});fs.mkdirSync(home);
  fs.writeFileSync(path.join(plugin,'.claude-plugin/plugin.json'),JSON.stringify({name:'demo',version:'1.0.0',description:'Disposable deploy regression'}));
  fs.writeFileSync(path.join(plugin,'marker.txt'),'old');
  fs.writeFileSync(path.join(plugin,'obsolete.txt'),'removed from the deployed commit');
  fs.writeFileSync(path.join(market,'.claude-plugin/marketplace.json'),JSON.stringify({name:'devdroid',owner:{name:'Fixture'},plugins:[{name:'demo',source:'./plugins/demo',description:'Fixture'}]}));
  const env={...process.env,HOME:home,USERPROFILE:home,CLAUDE_CONFIG_DIR:config};delete env.CLAUDECODE;
  function run(bin,args,options={}){const out=spawnSync(bin,args,{cwd:market,env,encoding:'utf8',timeout:30000,...options});assert.equal(out.status,0,out.stdout+out.stderr);return out.stdout.trim();}
  const git=(...args)=>run('git',args);
  git('init','-q');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid');git('add','.');git('commit','-qm','old');
  run('claude',['plugin','marketplace','add',market]);run('claude',['plugin','install','demo@devdroid']);run('claude',['plugin','disable','demo@devdroid']);
  fs.writeFileSync(path.join(plugin,'marker.txt'),'new');fs.unlinkSync(path.join(plugin,'obsolete.txt'));git('add','.');git('commit','-qm','new');const commit=git('rev-parse','HEAD');
  const records=()=>JSON.parse(fs.readFileSync(path.join(config,'plugins/installed_plugins.json'))).plugins['demo@devdroid'];
  run('claude',['plugin','update','demo@devdroid']);assert.equal(fs.readFileSync(path.join(records()[0].installPath,'marker.txt'),'utf8'),'old');
  const bundle=path.join(root,'release.bundle');git('bundle','create',bundle,'HEAD');
  run('python3',[path.resolve(__dirname,'../../../tools/remote-plugins.py')],{input:JSON.stringify({action:'local-update',commit,bundle,source:market})});
  assert.equal(fs.readFileSync(path.join(records()[0].installPath,'marker.txt'),'utf8'),'new');assert.equal(records()[0].version,'1.0.0');
  assert.equal(fs.existsSync(path.join(records()[0].installPath,'obsolete.txt')),false);
  assert.equal(JSON.parse(fs.readFileSync(path.join(config,'settings.json'))).enabledPlugins['demo@devdroid'],false);
  assert.notEqual(git('rev-parse','--abbrev-ref','HEAD'),'HEAD','the source branch must remain attached');
});
