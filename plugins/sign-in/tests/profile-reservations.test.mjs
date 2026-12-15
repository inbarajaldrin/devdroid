import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import cp from 'node:child_process';import {syncBuiltinESMExports} from 'node:module';import {promisify} from 'node:util';import {EventEmitter,once} from 'node:events';
import {readCommand,keepSignIn,handoffOwner,signInFile,window as signInWindow} from '../lib/sign-in.mjs';
import {locked,atomicJSON,read,processStart,ROOT,writeNew} from '../lib/core.mjs';import {create} from '../lib/accounts.mjs';import {up} from '../browser/ext-bridge.mjs';import {config,account,temp,observed,fakeCLI} from './support.mjs';
import {reserveAlias,load} from '../lib/accounts.mjs';
import {removeLogin} from '../lib/login-removal.mjs';
const exec=promisify(cp.execFile);
test('symlinked parents reserve a missing profile leaf before any directory exists',async t=>{
  const {file,dir,a}=config(t);a.bridge.driveBlocked=true;atomicJSON(file,{version:1,accounts:{work:a}});const parent=path.dirname(a.bridge.profileDir);fs.mkdirSync(parent,{recursive:true});const alias=path.join(dir,'same-parent');fs.symlinkSync(parent,alias);
  const b=account(dir,'other');b.bridge.contextIds=[];b.bridge.port++;b.bridge.profileDir=path.join(alias,'work');
  await assert.rejects(create(file,'other',b,{execute:async()=>({stdout:JSON.stringify({profiles:[]})})}),{code:'ACCOUNTS_CONFLICT'});assert.equal(read(file).accounts.other,undefined);assert.equal(read(file).accounts.work.bridge.driveBlocked,true);
});

// OpenCLI 2.0.3's list shape and rename semantics: one alias per context, replacing the target alias.
function profiles(t) {
  const f=config(t),store=path.join(f.dir,'browser-profiles.json');
  atomicJSON(store,{version:1,aliases:{work:'orphan'}});
  const live=new Set();let interrupted=false;
  const execute=async(bin,args)=>{
    const saved=read(store);
    if(args[1]==='rename'){
      const [, ,id,alias]=args;
      assert.ok(load(f.file).accounts.work.bridge.contextIds.includes(id),'ownership must be saved before rename');
      for(const [key,value]of Object.entries(saved.aliases))if(value===id&&key!==alias)delete saved.aliases[key];
      saved.aliases[alias]=id;atomicJSON(store,saved);
      if(interrupted)throw Error('interrupted after rename');
      return {stdout:JSON.stringify({contextId:id,alias})};
    }
    assert.deepEqual(args,['profile','list']);
    return {stdout:JSON.stringify({daemonRunning:true,daemonStale:false,profiles:[...new Set([...Object.values(saved.aliases),...live])].map(contextId=>({contextId,alias:Object.keys(saved.aliases).find(k=>saved.aliases[k]===contextId),default:false,connected:live.has(contextId)}))})};
  };
  return {...f,store,live,execute,interrupt:()=>{interrupted=true;}};
}
test('orphan recovery and a rename interrupted before readiness keep both contexts durably owned',async t=>{
  const f=profiles(t);
  await reserveAlias(f.file,'work',undefined,{execute:f.execute});
  assert.ok(load(f.file).accounts.work.bridge.contextIds.includes('orphan'));
  f.interrupt();
  await assert.rejects(reserveAlias(f.file,'work','new-context',{execute:f.execute}),/interrupted after rename/);
  assert.equal(read(f.store).aliases.work,'new-context');
  assert.ok(load(f.file).accounts.work.bridge.contextIds.includes('new-context'));
  await reserveAlias(f.file,'work',undefined,{execute:f.execute});
});
test('another login claim or a live foreign context refuses recovery without changing accounts or aliases',async t=>{
  const f=profiles(t),data=load(f.file),other=account(f.dir,'other');other.bridge.contextIds=['orphan'];data.accounts.other=other;atomicJSON(f.file,data);
  const before=fs.readFileSync(f.file,'utf8'),aliases=fs.readFileSync(f.store,'utf8');
  await assert.rejects(reserveAlias(f.file,'work',undefined,{execute:f.execute}),{code:'ALIAS_COLLISION'});
  // Even proof of the current browser cannot steal another login's recorded context.
  await assert.rejects(reserveAlias(f.file,'work','orphan',{execute:f.execute}),{code:'ALIAS_COLLISION'});
  assert.equal(fs.readFileSync(f.file,'utf8'),before);assert.equal(fs.readFileSync(f.store,'utf8'),aliases);
  delete data.accounts.other;data.accounts.work.bridge.contextIds.push('orphan');atomicJSON(f.file,data);f.live.add('orphan');
  await assert.rejects(reserveAlias(f.file,'work',undefined,{execute:f.execute}),{code:'ALIAS_COLLISION'});
  await assert.rejects(reserveAlias(f.file,'work','different-profile',{execute:f.execute}),{code:'ALIAS_COLLISION'});
  assert.equal(fs.readFileSync(f.store,'utf8'),aliases);
  await reserveAlias(f.file,'work','orphan',{execute:f.execute});
});
test('remove releases the login alias before deleting its record, so the same login can be created again',async t=>{
  const f=profiles(t);await reserveAlias(f.file,'work',undefined,{execute:f.execute});
  await removeLogin(f.file,'work',{root:f.dir,home:path.join(f.dir,'home'),approve:async()=> 'allow',stop:async()=>{},pid:async()=>null,execute:f.execute});
  assert.equal(load(f.file).accounts.work,undefined);assert.equal(read(f.store).aliases.work,undefined);
  assert.match(Object.keys(read(f.store).aliases)[0],/^released-/);
  const fresh=account(f.dir);fresh.bridge.contextIds=[];
  await create(f.file,'work',fresh,{execute:f.execute});assert.ok(load(f.file).accounts.work);
});
test('remove never releases another login context, and a failed release retains the login and profile',async t=>{
  const f=profiles(t),data=load(f.file);data.accounts.other=account(f.dir,'other');data.accounts.other.bridge.contextIds=['orphan'];atomicJSON(f.file,data);
  fs.mkdirSync(f.a.bridge.profileDir,{recursive:true});
  const deps={root:f.dir,home:path.join(f.dir,'home'),approve:async()=> 'allow',stop:async()=>{},pid:async()=>null,execute:f.execute};
  await assert.rejects(removeLogin(f.file,'work',deps),{code:'ALIAS_COLLISION'});
  assert.ok(load(f.file).accounts.work);assert.ok(fs.existsSync(f.a.bridge.profileDir));assert.equal(read(f.store).aliases.work,'orphan');
  delete data.accounts.other;atomicJSON(f.file,data);
  await assert.rejects(removeLogin(f.file,'work',{...deps,execute:async(bin,args)=>{if(args[1]==='rename')throw Error('rename failed');return f.execute(bin,args);}}),/rename failed/);
  assert.ok(load(f.file).accounts.work);assert.ok(fs.existsSync(f.a.bridge.profileDir));assert.equal(read(f.store).aliases.work,'orphan');
});
