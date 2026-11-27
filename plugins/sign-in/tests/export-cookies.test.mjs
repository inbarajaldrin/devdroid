import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import { exportCookies, netscape, cookiesRuling } from '../lib/export-cookies.mjs';
import { read } from '../lib/core.mjs';
import { config, temp } from './support.mjs';
const jar=[{domain:'.example.invalid',path:'/',secure:true,expires:1900000000,name:'auth',value:'SYNTHETIC-SECRET'},{domain:'www.example.invalid',path:'/',secure:false,session:true,expires:-1,name:'pref',value:'v'},{domain:'.elsewhere.invalid',path:'/',expires:1900000000,name:'other',value:'NOT-THIS-SITE'}];
test('a login\'s own site cookies become an owner-only Netscape file after one remembered yes',async t=>{
  const f=config(t),site=Object.keys(f.a.sites)[0],to=path.join(temp(t),'jar.txt');let asked=0;
  const deps={approve:async()=>{asked++;return 'allow';},read:async()=>jar};
  const r=await exportCookies(f.file,'work',f.a,{site,to},deps);
  assert.equal(asked,1);assert.equal(r.cookies,2);assert.equal(JSON.stringify(r).includes('SYNTHETIC-SECRET'),false,'only a count comes back');
  assert.equal(fs.statSync(to).mode&0o777,0o600);const text=fs.readFileSync(to,'utf8');
  assert.match(text,/^# Netscape HTTP Cookie File\n/);assert.match(text,/\.example\.invalid\tTRUE\t\/\tTRUE\t1900000000\tauth\tSYNTHETIC-SECRET/);assert.ok(!text.includes('NOT-THIS-SITE'),'another site\'s cookies are never included');
  assert.equal(read(f.file).rulings[cookiesRuling('work',site,to)].value,'yes');
  await exportCookies(f.file,'work',f.a,{site,to},deps);assert.equal(asked,1,'not asked again for the same login and place');
});
test('a no is remembered: nothing is written and the person is not asked again',async t=>{
  const f=config(t),site=Object.keys(f.a.sites)[0],to=path.join(temp(t),'jar.txt');let asked=0;
  const deps={approve:async()=>{asked++;return 'no';},read:async()=>jar};
  await assert.rejects(exportCookies(f.file,'work',f.a,{site,to},deps),{code:'COOKIES_DECLINED'});
  await assert.rejects(exportCookies(f.file,'work',f.a,{site,to},deps),{code:'COOKIES_DECLINED'});
  assert.equal(asked,1);assert.equal(fs.existsSync(to),false);
});
test('a session cookie is written with expiry 0, as cookie files mark it',()=>{
  assert.match(netscape([jar[1]]),/www\.example\.invalid\tFALSE\t\/\tFALSE\t0\tpref\tv/);
});
