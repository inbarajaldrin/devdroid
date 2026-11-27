import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';
import { openPlain, plainArgs } from '../lib/plain.mjs';
import { machineId } from '../lib/core.mjs';
const login=()=>({machine:{id:machineId(),exclusive:true,ssh:null},bridge:{profileDir:'/tmp/profile-x',port:19399},primary:'tube',sites:{tube:{signInUrl:'https://www.example.test/signin',identity:{kind:'generic',url:'https://www.example.test/',expected:{}}}}});
const fakes=(answer,signedIn=true)=>{const calls=[];let running=true;return {calls,deps:{readCookies:()=>[],recordCookies:async()=>{},sleep:async()=>{},binary:async()=>'/fake/chrome',pid:async()=>running?42:null,stop:async()=>{calls.push('stop');running=false;},
  launch:(bin,args)=>{calls.push(['launch',bin,args]);return 999999;},raise:async()=>{},ask:async()=>{calls.push('ask');return answer;},
  check:async()=>{calls.push('check');return {status:signedIn?'signed-in':'signed-out'};},enroll:async()=>{calls.push('enroll');return {expected:{marker:'Avery Example'}};}}};};

test('plain Chrome gets the profile and the sign-in page, and none of the control flags',()=>{
  const args=plainArgs('/p','https://x.test/');
  assert.deepEqual(args.filter(a=>/remote-debugging|extension-debugging|remote-allow-origins|no-startup-window/.test(a)),[]);
  assert.equal(args[0],'--user-data-dir=/p');assert.equal(args.at(-1),'https://x.test/');
});
test('open --plain closes the login browser, waits for Done, then checks and records the sign-in',async()=>{
  const {calls,deps}=fakes('done');
  const r=await openPlain('accounts.json','tube-login',login(),undefined,deps);
  assert.equal(r.status,'completed');assert.equal(r.method,'plain-chrome');assert.deepEqual(r.recorded,{marker:'Avery Example'});
  assert.deepEqual(calls.map(c=>Array.isArray(c)?c[0]:c),['stop','launch','ask','check','enroll']);
  assert.equal(calls[1][2].at(-1),'https://www.example.test/signin');
});
test('a cancelled or unfinished plain sign-in records nothing',async()=>{
  const c=fakes('cancel');assert.equal((await openPlain('accounts.json','tube-login',login(),undefined,c.deps)).status,'cancelled');assert.ok(!c.calls.includes('check'));
  const n=fakes('done',false);assert.equal((await openPlain('accounts.json','tube-login',login(),undefined,n.deps)).status,'not-signed-in');assert.ok(!n.calls.includes('enroll'));
});
test('a login held on another machine is refused: plain Chrome opens where the profile is',async()=>{
  const a=login();a.machine={id:'f'.repeat(64),exclusive:true,ssh:'holder'};
  await assert.rejects(openPlain('accounts.json','tube-login',a,undefined,fakes('done').deps),{code:'WRONG_MACHINE'});
});
test('open --plain waits for the login browser to finish exiting before opening plain Chrome',async()=>{
  const f=fakes('done');let left=3;f.deps.pid=async()=>left-->0?42:null;f.deps.stop=async()=>{f.calls.push('stop');};
  assert.equal((await openPlain('accounts.json','tube-login',login(),undefined,f.deps)).status,'completed');
});
