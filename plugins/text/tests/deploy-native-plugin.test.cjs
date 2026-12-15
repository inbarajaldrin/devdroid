require('../../../test-support/home.cjs');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');

test('a directory marketplace is deployed in place: Claude reads the deployed checkout and a disabled plugin stays disabled',{timeout:60000},t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'deploy-native-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const market=path.join(root,'market'),home=path.join(root,'home'),config=path.join(home,'.claude'),plugin=path.join(market,'plugins/demo');
  fs.mkdirSync(path.join(plugin,'.claude-plugin'),{recursive:true});fs.mkdirSync(path.join(market,'.claude-plugin'),{recursive:true});fs.mkdirSync(home);
  fs.writeFileSync(path.join(plugin,'.claude-plugin/plugin.json'),JSON.stringify({name:'demo',version:'1.0.0',description:'Disposable deploy regression'}));
  fs.writeFileSync(path.join(plugin,'marker.txt'),'old');
  fs.writeFileSync(path.join(plugin,'obsolete.txt'),'removed from the deployed commit');
  fs.writeFileSync(path.join(market,'.claude-plugin/marketplace.json'),JSON.stringify({name:'devdroid',owner:{name:'Fixture'},plugins:[{name:'demo',source:'./plugins/demo',description:'Fixture'}]}));
  const legacy=path.join(market,'plugins/docs');fs.mkdirSync(path.join(legacy,'.claude-plugin'),{recursive:true});
  fs.writeFileSync(path.join(legacy,'.claude-plugin/plugin.json'),JSON.stringify({name:'docs',version:'1.0.0'}));
  const catalog=JSON.parse(fs.readFileSync(path.join(market,'.claude-plugin/marketplace.json')));
  catalog.plugins.push({name:'docs',source:'./plugins/docs'});fs.writeFileSync(path.join(market,'.claude-plugin/marketplace.json'),JSON.stringify(catalog));
  const env={...process.env,HOME:home,USERPROFILE:home,CLAUDE_CONFIG_DIR:config};delete env.CLAUDECODE;
  function run(bin,args,options={}){const out=spawnSync(bin,args,{cwd:market,env,encoding:'utf8',timeout:30000,...options});assert.equal(out.status,0,out.stdout+out.stderr);return out.stdout.trim();}
  const git=(...args)=>run('git',args);
  git('init','-q');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid');git('add','.');git('commit','-qm','old');
  run('claude',['plugin','marketplace','add',market]);run('claude',['plugin','install','demo@devdroid']);run('claude',['plugin','disable','demo@devdroid']);
  run('claude',['plugin','install','docs@devdroid']);run('claude',['plugin','disable','docs@devdroid']);
  fs.rmSync(legacy,{recursive:true});catalog.plugins=catalog.plugins.filter(p=>p.name!=='docs');
  for(const name of ['apple-docs','windows-docs']){
    const p=path.join(market,'plugins',name);fs.mkdirSync(path.join(p,'.claude-plugin'),{recursive:true});
    fs.writeFileSync(path.join(p,'.claude-plugin/plugin.json'),JSON.stringify({name,version:'1.0.0'}));
    fs.mkdirSync(path.join(p,'skills',name),{recursive:true});fs.writeFileSync(path.join(p,'skills',name,'SKILL.md'),'---\nname: '+name+'\ndescription: Fixture\n---\nFixture skill.\n');
    catalog.plugins.push({name,source:'./plugins/'+name});
  }
  fs.writeFileSync(path.join(market,'.claude-plugin/marketplace.json'),JSON.stringify(catalog));
  fs.writeFileSync(path.join(plugin,'marker.txt'),'new');fs.unlinkSync(path.join(plugin,'obsolete.txt'));git('add','.');git('commit','-qm','new');const commit=git('rev-parse','HEAD');
  const records=()=>JSON.parse(fs.readFileSync(path.join(config,'plugins/installed_plugins.json'))).plugins['demo@devdroid'];
  const bundle=path.join(root,'release.bundle');git('bundle','create',bundle,'HEAD');
  run('python3',[path.resolve(__dirname,'../../../tools/remote-plugins.py')],{input:JSON.stringify({action:'local-update',commit,bundle,source:market})});
  // Claude Code reads a directory marketplace's plugins in place, so the deployed checkout is what loads.
  assert.match(run('claude',['plugin','list']),new RegExp('Read from: '+path.join(market,'plugins/demo').replace(/[.*+?^${}()|[\]\\]/g,'\\$&')));
  assert.equal(fs.readFileSync(path.join(plugin,'marker.txt'),'utf8'),'new');assert.equal(records()[0].version,'1.0.0');
  assert.equal(JSON.parse(fs.readFileSync(path.join(config,'settings.json'))).enabledPlugins['demo@devdroid'],false);
  const installed=JSON.parse(fs.readFileSync(path.join(config,'plugins/installed_plugins.json'))).plugins;
  assert.ok(!installed['docs@devdroid']);
  const expected=process.platform==='darwin'?['apple-docs']:process.platform==='win32'?['windows-docs']:['apple-docs','windows-docs'];
  for(const name of expected){
    assert.ok(installed[name+'@devdroid']);assert.equal(JSON.parse(fs.readFileSync(path.join(config,'settings.json'))).enabledPlugins[name+'@devdroid'],false);
    assert.match(run('claude',['plugin','details',name+'@devdroid']),/Skills \(1\)/);
  }
  assert.notEqual(git('rev-parse','--abbrev-ref','HEAD'),'HEAD','the source branch must remain attached');
});
