import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { main } from '../scripts/sign-in.mjs';
import { config, account } from './support.mjs';
import { load } from '../lib/accounts.mjs';
import { atomicJSON, quote } from '../lib/core.mjs';
import { extensionMigrationFile } from '../lib/legacy-control.mjs';

test('remove requires the on-screen confirmation, closes the login, and deletes only its profile, record, tools and generated skill',async t=>{
  const {dir,file,a}=config(t),other=account(dir,'other'),data=load(file);data.accounts.other=other;
  data.rulings['project.work']={value:'owned-project',at:new Date().toISOString()};atomicJSON(file,data);
  const root=path.join(dir,'browser'),home=path.join(dir,'home'),tools=path.join(root,'tools/work'),skill=path.join(home,'.codex/skills/portal');
  for(const folder of [a.bridge.profileDir,other.bridge.profileDir,tools,skill]){fs.mkdirSync(folder,{recursive:true});fs.writeFileSync(path.join(folder,'keep'),'private');}
  const migration=extensionMigrationFile(root,a.bridge.profileDir),otherMigration=extensionMigrationFile(root,other.bridge.profileDir);
  atomicJSON(migration,{code:'EXTENSION_MIGRATION_PENDING'});atomicJSON(otherMigration,{code:'EXTENSION_MIGRATION_PENDING'});
  fs.writeFileSync(path.join(skill,'SKILL.md'),`Use sign-in login \`work\`\nnode runtime --accounts ${quote(file)}`);
  let stopped=0,running=true,answer='no';
  const deps={remove:{root,home,execute:async()=>({stdout:JSON.stringify({profiles:[]})}),approve:async()=>answer,stop:async()=>{stopped++;running=false;},pid:async()=>running?42:null,sleep:async()=>{}}};
  for(answer of ['no','no-answer']){
    await assert.rejects(main(['--accounts',file,'remove','work'],deps),{code:'REMOVE_NOT_CONFIRMED'});
    assert.ok(load(file).accounts.work);assert.ok(fs.existsSync(a.bridge.profileDir));assert.equal(stopped,0);
    assert.ok(fs.existsSync(migration));
  }
  answer='allow';assert.equal((await main(['--accounts',file,'remove','work'],deps)).removed,true);
  assert.equal(stopped,1);assert.equal(load(file).accounts.work,undefined);assert.deepEqual(load(file).accounts.other,other);
  assert.deepEqual(load(file).rulings['project.work'],data.rulings['project.work']);
  for(const folder of [a.bridge.profileDir,tools,skill])assert.equal(fs.existsSync(folder),false);
  assert.equal(fs.existsSync(migration),false);assert.ok(fs.existsSync(otherMigration));
  assert.equal(fs.readFileSync(path.join(other.bridge.profileDir,'keep'),'utf8'),'private');
});
