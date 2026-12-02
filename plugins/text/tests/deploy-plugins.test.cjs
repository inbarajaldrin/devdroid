require('../../../test-support/home.cjs');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const source=path.resolve(__dirname,'../../..');

function fixture(t){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'deploy-plugins-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const repo=path.join(root,'source'),home=path.join(root,'remote home'),market=path.join(home,'market place'),bin=path.join(root,'bin'),log=path.join(root,'actions');
  for(const dir of [repo,home,bin])fs.mkdirSync(dir,{recursive:true});
  for(const name of ['tools','scripts','shared','plugins/sign-in','plugins/text/scripts/usage-alert.applescript']){
    const dest=path.join(repo,name);fs.mkdirSync(path.dirname(dest),{recursive:true});
    fs.cpSync(path.join(source,name),dest,{recursive:true,filter:file=>!file.split(path.sep).some(p=>['node_modules','__pycache__','tests'].includes(p))});
  }
  const env={...process.env,PATH:bin+path.delimiter+process.env.PATH,REMOTE_HOME:home,ACTION_LOG:log,HOME:root};
  const git=(cwd,...args)=>{const r=spawnSync('git',args,{cwd,env,encoding:'utf8'});assert.equal(r.status,0,r.stderr);return r.stdout.trim();};
  git(repo,'init','-q');git(repo,'config','user.name','Fixture');git(repo,'config','user.email','fixture@example.invalid');
  // These committed entrances stand in for installation and ping; all deployment orchestration is real.
  fs.writeFileSync(path.join(repo,'plugins/text/scripts/setup.cjs'),`require('node:fs').appendFileSync(process.env.ACTION_LOG,JSON.stringify(['engine',require('node:fs').readFileSync(__dirname+'/revision','utf8')])+'\\n');console.log('{"ok":true}');`);
  fs.writeFileSync(path.join(repo,'plugins/text/scripts/text.cjs'),`console.log('{"ok":true,"catchingUp":false}');`);
  fs.writeFileSync(path.join(repo,'plugins/text/scripts/revision'),'old');
  git(repo,'add','.');git(repo,'commit','-qm','old');
  const before=git(repo,'rev-parse','HEAD');git(root,'clone','-q',repo,market);
  // Bundle-born marketplaces have no useful upstream.
  git(market,'remote','remove','origin');
  fs.writeFileSync(path.join(repo,'plugins/text/scripts/revision'),'deployed');git(repo,'add','.');git(repo,'commit','-qm','deployed');
  const after=git(repo,'rev-parse','HEAD');
  const write=(name,value)=>{const file=path.join(home,name);fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,JSON.stringify(value));};
  write('.claude/plugins/known_marketplaces.json',{devdroid:{installLocation:market}});
  write('.claude/plugins/installed_plugins.json',{plugins:{'text@devdroid':[{}],'session-tools@devdroid':[{}],'other@elsewhere':[{}]}});
  write('.devdroid/text/config.json',{});write('.devdroid/text/rules.json',{});
  const shim=(name,body)=>{fs.writeFileSync(path.join(bin,name),'#!/usr/bin/env python3\n'+body,{mode:0o755});};
  shim('ssh',`import os,sys,subprocess,json\na=sys.argv[1:]\nwhile a and a[0]=='-o': a=a[2:]\nassert a.pop(0)=='fixture.invalid'\nwith open(os.environ['ACTION_LOG'],'a') as f:f.write(json.dumps(['ssh',a])+ '\\n')\nif os.environ.get('FAIL_CLEANUP') and a[0].startswith('rm -rf -- '):\n subprocess.run(a[0],shell=True,check=True)\n sys.exit('fixture cleanup failed')\ne=dict(os.environ,HOME=os.environ['REMOTE_HOME'])\nsys.exit(subprocess.run(a[0],shell=True,env=e,cwd=e['HOME']).returncode)\n`);
  shim('scp',`import os,sys,shutil,shlex,json\na=[v for v in sys.argv[1:] if v!='-q']\nwith open(os.environ['ACTION_LOG'],'a') as f:f.write(json.dumps(['scp',a])+'\\n')\ndef remote(p):\n if not p.startswith('fixture.invalid:'):return p\n p=shlex.split(p.split(':',1)[1])[0]\n return p if p.startswith('/') else os.path.join(os.environ['REMOTE_HOME'],p)\nfor s in a[:-1]:shutil.copy(remote(s),remote(a[-1]))\n`);
  shim('claude',`import os,sys,json,subprocess\nfrom pathlib import Path\nwith open(os.environ['ACTION_LOG'],'a') as f:f.write(json.dumps(['claude',sys.argv[1:]])+'\\n')\nif os.environ.get('DRIFT_MARKET') and sys.argv[1:3]==['plugin','marketplace']:subprocess.run(['git','checkout','--detach',os.environ['DRIFT_COMMIT']],cwd=os.environ['DRIFT_MARKET'],check=True,capture_output=True)\nif os.environ.get('FAIL_MARKETPLACE') and sys.argv[1:3]==['plugin','marketplace']:sys.exit('fixture marketplace failed')\nif (os.environ.get('FAIL_PLUGIN') or os.environ.get('FAIL_PLUGIN_NAME')==sys.argv[-1]) and sys.argv[1:3]==['plugin','update']:sys.exit('fixture plugin update failed')\nif os.environ.get('DIRTY_WHEN')==sys.argv[-1]:Path(os.environ['DIRTY_FILE']).write_text('concurrent edit')\nprint('updated')\n`);
  shim('systemctl',`import os,sys,json\nwith open(os.environ['ACTION_LOG'],'a') as f:f.write(json.dumps(['restart',sys.argv[1:]])+'\\n')\n`);
  return {repo,home,market,before,after,git,env,log,run:(only='text,plugins')=>spawnSync(process.execPath,[path.join(repo,'tools/deploy.mjs'),'--host','fixture.invalid','--only',only],{encoding:'utf8',env,timeout:20000}),events:()=>fs.existsSync(log)?fs.readFileSync(log,'utf8').trim().split('\n').map(JSON.parse):[]};
}

test('remote deployment installs the clean HEAD bundle and plugins before restarting engines',t=>{
  const f=fixture(t),r=f.run();assert.equal(r.status,0,r.stdout+r.stderr);
  assert.equal(f.git(f.market,'rev-parse','HEAD'),f.after);
  assert.equal(f.git(f.market,'rev-parse','--abbrev-ref','HEAD'),'HEAD');
  assert.match(r.stdout,new RegExp(f.before+' .*'+f.after));
  const calls=f.events(),plugins=calls.filter(c=>c[0]==='claude');
  assert.deepEqual(plugins.map(c=>c[1]),[['plugin','marketplace','update','devdroid'],['plugin','update','text@devdroid'],['plugin','update','session-tools@devdroid']]);
  assert.deepEqual(calls.find(c=>c[0]==='engine'),['engine','deployed']);
  assert.ok(calls.findIndex(c=>c[0]==='restart')>calls.findLastIndex(c=>c[0]==='claude'));
});

for(const kind of ['tracked','untracked','staged','not-git'])test(`remote ${kind} checkout is refused before changing engines or plugins`,t=>{
  const f=fixture(t);
  if(kind==='not-git')fs.rmSync(path.join(f.market,'.git'),{recursive:true,force:true});
  else {fs.writeFileSync(path.join(f.market,kind==='untracked'?'local.txt':'plugins/text/scripts/revision'),'local');if(kind==='staged')f.git(f.market,'add','.');}
  const r=f.run();assert.notEqual(r.status,0,r.stdout+r.stderr);
  assert.match(r.stdout+r.stderr,/local changes|git checkout/i);
  assert.equal(f.events().some(c=>['claude','engine','restart','scp'].includes(c[0])),false);
  if(kind!=='not-git')assert.equal(f.git(f.market,'rev-parse','HEAD'),f.before);
});

for(const kind of ['tracked','untracked','staged'])test(`local ${kind} changes refuse deployment before SSH`,t=>{
  const f=fixture(t);fs.writeFileSync(path.join(f.repo,kind==='untracked'?'local.txt':'plugins/text/scripts/revision'),'dirty');if(kind==='staged')f.git(f.repo,'add','.');
  const r=f.run();assert.notEqual(r.status,0,r.stdout+r.stderr);assert.match(r.stdout+r.stderr,/clean|local changes/i);assert.deepEqual(f.events(),[]);
});

test('plugin update failure prevents engine installation and restart',t=>{
  const f=fixture(t);f.env.FAIL_PLUGIN='1';const r=f.run();assert.notEqual(r.status,0,r.stdout+r.stderr);
  assert.equal(f.events().some(c=>['engine','restart'].includes(c[0])),false);
});

test('marketplace refresh must preserve the deployed commit before updating installed plugins',t=>{
  const f=fixture(t);f.env.DRIFT_MARKET=f.market;f.env.DRIFT_COMMIT=f.before;
  const r=f.run();assert.notEqual(r.status,0,r.stdout+r.stderr);
  assert.match(r.stdout+r.stderr,/marketplace update changed the deployed commit/);
  assert.equal(f.events().some(c=>['engine','restart'].includes(c[0]) || c[0]==='claude' && c[1][1]==='update'),false);
});

test('an ignored local path cannot be overwritten by checkout',t=>{
  const f=fixture(t),name='ignored-work.txt';
  fs.appendFileSync(path.join(f.market,'.git/info/exclude'),'\n'+name+'\n');
  fs.writeFileSync(path.join(f.market,name),'private local work');
  fs.writeFileSync(path.join(f.repo,name),'bundled version');f.git(f.repo,'add',name);f.git(f.repo,'commit','-qm','add bundled file');
  assert.equal(f.git(f.market,'status','--porcelain=v1','--untracked-files=all'),'');
  const r=f.run();assert.notEqual(r.status,0,r.stdout+r.stderr);
  assert.equal(fs.readFileSync(path.join(f.market,name),'utf8'),'private local work');
  assert.equal(f.git(f.market,'rev-parse','HEAD'),f.before);
  assert.equal(f.events().some(c=>['claude','engine','restart'].includes(c[0])),false);
});

for(const when of ['devdroid','text@devdroid','session-tools@devdroid'])test(`dirty checkout after ${when} is refused before further plugin copies or restart`,t=>{
  const f=fixture(t);f.env.DIRTY_WHEN=when;f.env.DIRTY_FILE=path.join(f.market,'plugins/text/scripts/revision');
  const r=f.run();assert.notEqual(r.status,0,r.stdout+r.stderr);assert.match(r.stdout+r.stderr,/local changes|dirty/i);
  assert.equal(f.events().some(c=>['engine','restart'].includes(c[0])),false);
  const copied=f.events().filter(c=>c[0]==='claude' && c[1][1]==='update').map(c=>c[1][2]);
  assert.deepEqual(copied,when==='devdroid'?[]:when==='text@devdroid'?['text@devdroid']:['text@devdroid','session-tools@devdroid']);
});

test('failed marketplace update reports the actual resulting commit and working tree',t=>{
  const f=fixture(t);Object.assign(f.env,{DRIFT_MARKET:f.market,DRIFT_COMMIT:f.before,FAIL_MARKETPLACE:'1'});
  const r=f.run();assert.notEqual(r.status,0);assert.equal(f.git(f.market,'rev-parse','HEAD'),f.before);
  assert.match(r.stdout+r.stderr,new RegExp(f.before+' -> '+f.before));assert.match(r.stdout+r.stderr,/working tree: clean/);assert.match(r.stdout+r.stderr,/completed plugins: none/);
});

test('failed plugin update reports completed updates and actual dirty state',t=>{
  const f=fixture(t);Object.assign(f.env,{FAIL_PLUGIN_NAME:'session-tools@devdroid',DIRTY_WHEN:'session-tools@devdroid',DIRTY_FILE:path.join(f.market,'plugins/text/scripts/revision')});
  const r=f.run();assert.notEqual(r.status,0);assert.match(r.stdout+r.stderr,/completed plugins: text@devdroid/);assert.match(r.stdout+r.stderr,/working tree:/);
});

test('cleanup failure preserves the plugin failure and commit receipt',t=>{
  const f=fixture(t);Object.assign(f.env,{FAIL_PLUGIN_NAME:'session-tools@devdroid',FAIL_CLEANUP:'1'});
  const r=f.run();assert.notEqual(r.status,0);assert.match(r.stdout+r.stderr,/fixture plugin update failed/);assert.match(r.stdout+r.stderr,/fixture cleanup failed/);
  assert.match(r.stdout+r.stderr,new RegExp(f.before+' -> '+f.after));assert.match(r.stdout+r.stderr,/completed plugins: text@devdroid/);
});
