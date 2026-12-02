import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import { snapshot, lost, restore, discard, cookieCount } from '../lib/cookie-guard.mjs';
import { temp } from './support.mjs';
const store=(dir,n)=>{fs.mkdirSync(path.join(dir,'Default'),{recursive:true});const f=path.join(dir,'Default','Cookies');fs.rmSync(f,{force:true});const {DatabaseSync}=process.getBuiltinModule('node:sqlite');const db=new DatabaseSync(f);db.exec('create table cookies(name text)');for(let i=0;i<n;i++)db.exec(`insert into cookies values('c${i}')`);db.close();};
test('a start that comes up with an empty cookie store is undone: the saved sign-ins are put back',t=>{
  const dir=temp(t);store(dir,5);const snap=snapshot(dir);assert.equal(snap.count,5);
  store(dir,0);assert.match(lost(dir,snap),/none of the saved cookies/);
  restore(dir,snap);assert.equal(cookieCount(dir),5);assert.equal(fs.existsSync(snap.dir),false);
});
test('Chrome reporting that the Keychain withheld its key counts as lost, even before the store changes',t=>{
  const dir=temp(t);store(dir,3);const snap=snapshot(dir);
  assert.match(lost(dir,snap,'ERROR:keychain_password_mac.mm] Keychain lookup failed: errSecInteractionNotAllowed'),/Keychain/);
  assert.equal(lost(dir,snap,'ordinary start'),null,'an ordinary start with its cookies keeps them');discard(snap);
});
test('a profile that had no cookies has nothing to lose',t=>{const dir=temp(t);const snap=snapshot(dir);assert.equal(snap.count,0);assert.equal(lost(dir,snap),null);discard(snap);});
