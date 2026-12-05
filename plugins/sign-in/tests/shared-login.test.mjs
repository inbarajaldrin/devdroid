import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {config,account,temp} from './support.mjs';
import {load,addSite} from '../lib/accounts.mjs';
import {main,parse} from '../scripts/sign-in.mjs';
import {migrate} from '../lib/migrate.mjs';
import {writeNew,read} from '../lib/core.mjs';
import {loginOrigins,carryHere,carryFromTesting,firstOpen,readMarker} from '../lib/carry.mjs';
import {socketPath} from '../browser/private-cdp.mjs';

test('explicit shared site preserves the existing profile, evidence and grants; duplicates refuse',async t=>{
  const {file,a}=config(t),before=structuredClone(a);
  await assert.rejects(addSite(file,'work','employer','https://employer.example.invalid'),{code:'ACCOUNT_EXISTS'});
  const result=await main(['--accounts',file,'add-site','work','--site','employer','--origin','https://employer.example.invalid','--shared']);
  assert.equal(result.shared,true);
  const after=load(file).accounts.work;
  assert.deepEqual(after.bridge,before.bridge);assert.deepEqual(after.permissions,before.permissions);
  assert.deepEqual(after.sites.portal,before.sites.portal);
  assert.deepEqual(after.sites.employer.identity.expected,{});
  assert.deepEqual(loginOrigins(after),['https://portal.example.invalid','https://employer.example.invalid']);
  const saved=fs.readFileSync(file,'utf8');
  await assert.rejects(addSite(file,'work','employer','https://elsewhere.invalid',{shared:true}),{code:'SITE_EXISTS'});
  assert.equal(fs.readFileSync(file,'utf8'),saved);
});

test('a disposable login leaves another accounts file control socket untouched',async t=>{
  const dir=temp(t),occupied=socketPath(19340),existed=fs.existsSync(occupied);
  if(!existed){fs.writeFileSync(occupied,'synthetic occupied control');t.after(()=>fs.rmSync(occupied,{force:true}));}
  const file=path.join(dir,'accounts.json');
  await addSite(file,'probe-next','visitor','https://employer.example.invalid',{disposable:true});
  const a=load(file).accounts['probe-next'];
  assert.ok(a.bridge.port>19340);assert.equal(a.bridge.disposable,true);assert.ok(fs.existsSync(occupied));
});

test('targeted migration imports jobs alongside other logins without touching any profile',async t=>{
  const {dir,file,a}=config(t),registry=path.join(dir,'ext/registry.json'),sites=path.join(dir,'sites.json');
  const profile=path.join(dir,'ext/profiles/jobs');fs.mkdirSync(profile,{recursive:true});
  fs.writeFileSync(path.join(profile,'sentinel'),'synthetic profile');
  writeNew(registry,{bridges:{jobs:{profileDir:'profiles/jobs',remoteDebuggingPort:19226},unselected:{profileDir:'bad'}}});
  writeNew(sites,{jobs:{primary:'employer',sites:{employer:{signInUrl:'https://employer.example.invalid/',identityUrl:'https://employer.example.invalid/account'},sso:{signInUrl:'https://sso.example.invalid/'}}}});
  const result=await main(['--accounts',file,'migrate','--registry',registry,'--sites-from',sites,'--login','jobs']);
  const data=load(file);assert.deepEqual(result.accounts,['jobs']);assert.deepEqual(data.accounts.work,a);
  assert.equal(data.accounts.jobs.bridge.profileDir,profile);assert.equal(data.accounts.jobs.bridge.migrated,true);
  assert.deepEqual(loginOrigins(data.accounts.jobs),['https://employer.example.invalid','https://sso.example.invalid']);
  assert.equal(data.accounts.jobs.sites.employer.identity.recordedAt,undefined);
  assert.equal(fs.readFileSync(path.join(profile,'sentinel'),'utf8'),'synthetic profile');
  const saved=fs.readFileSync(file,'utf8');
  await assert.rejects(migrate(file,registry,{sitesFile:sites,login:'jobs'}),{code:'ACCOUNT_EXISTS'});
  assert.equal(fs.readFileSync(file,'utf8'),saved);
  await assert.rejects(migrate(file,registry),{code:'ACCOUNTS_EXISTS'});
});

test('targeted migration validates collisions before changing accounts',async t=>{
  const {dir,file,a}=config(t),registry=path.join(dir,'registry.json');
  writeNew(registry,{bridges:{jobs:{profileDir:a.bridge.profileDir,remoteDebuggingPort:19226}}});
  const saved=fs.readFileSync(file,'utf8');
  await assert.rejects(migrate(file,registry,{login:'jobs'}),{code:'ACCOUNTS_CONFLICT'});
  assert.equal(fs.readFileSync(file,'utf8'),saved);
});

test('explicit source carries every recorded origin through a private copy, offline without checks',async t=>{
  const dir=temp(t),a=account(dir,'jobs'),source=path.join(dir,'Chrome for Testing');
  a.sites.second={signInUrl:'https://second.example.invalid/',identity:null};
  fs.writeFileSync(source,'fixture binary',{mode:0o700});
  fs.mkdirSync(path.join(a.bridge.profileDir,'Default'),{recursive:true});
  fs.writeFileSync(path.join(a.bridge.profileDir,'Last Version'),'150.0.1.2');
  fs.writeFileSync(path.join(a.bridge.profileDir,'Default/Cookies'),'synthetic cookie DB');
  a.bridge.migrated=true;
  await assert.rejects(firstOpen('jobs',a),{code:'CARRY_REQUIRED'});
  assert.equal(readMarker(a.bridge.profileDir),null);
  const calls=[],origins=loginOrigins(a);
  const result=await carryHere(path.join(dir,'accounts.json'),'jobs',a,{sourceBrowser:source,offline:true,pid:async()=>null,
    check:async()=>assert.fail('Offline carry must not check any website'),chrome:()=>'/fixture/Google Chrome',
    launch:async(bin,profile,work)=>{calls.push([bin,profile]);return work(42);},
    read:async(port,actual)=>{assert.deepEqual(actual,origins);return {cookies:[{name:'fixture'}],storage:origins.map(origin=>({origin,localStorage:{fixture:'invented'},indexedDB:[],skipped:[]}))};},
    write:async(port,state,actual)=>{assert.deepEqual(actual,origins);return {cookies:{carried:1,of:1},origins:state.storage.map(s=>({origin:s.origin,localStorage:{carried:1,of:1},indexedDB:{carried:0,of:0,skipped:[]}}))};}});
  assert.equal(result.status,'carried');assert.deepEqual(result.check,{passed:false,unverified:true});
  assert.equal(result.origins.length,2);assert.equal(calls[0][0],source);
  assert.equal(result.sourceBackup,calls[0][1]);assert.ok(fs.existsSync(result.sourceBackup));
  assert.notEqual(calls[0][1],a.bridge.profileDir);assert.equal(calls[1][1],a.bridge.profileDir);
  assert.equal(fs.readFileSync(path.join(a.bridge.profileDir,'Default/Cookies'),'utf8'),'synthetic cookie DB');
  await assert.rejects(carryHere('unused','jobs',a,{sourceBrowser:'relative'}),{code:'CARRY_SOURCE_BROWSER'});
  assert.equal(parse(['carry','jobs','--offline']).options.offline,true);
});

test('a partial storage transfer retains its source copy and never reports carried',async t=>{
  const dir=temp(t),a=account(dir,'jobs');
  fs.mkdirSync(path.join(a.bridge.profileDir,'Default'),{recursive:true});
  fs.writeFileSync(path.join(a.bridge.profileDir,'Default/Cookies'),'synthetic source');
  const result=await carryFromTesting('jobs',a,{version:'150.0.1.2',binary:'/fixture/cft'},
    {chrome:()=>'/fixture/chrome',launch:async(b,p,work)=>work(42),read:async()=>({cookies:[],storage:[]}),
     write:async()=>({cookies:{carried:0,of:0},origins:[{origin:'https://portal.example.invalid',localStorage:{carried:1,of:1},indexedDB:{carried:0,of:1,skipped:['non-extractable key']}}]})});
  assert.equal(result.status,'sign-in-again');assert.equal(result.code,'CARRY_INCOMPLETE');
  const backup=path.join(dir,'profiles/.carry-jobs/Default/Cookies');assert.equal(fs.readFileSync(backup,'utf8'),'synthetic source');
  assert.ok(readMarker(a.bridge.profileDir).pending);
});
