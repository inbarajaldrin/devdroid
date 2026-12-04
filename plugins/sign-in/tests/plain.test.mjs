import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';
import { openPlain, plainArgs, waitForPlainWindow } from '../lib/plain.mjs';
import { machineId } from '../lib/core.mjs';
import { main } from '../scripts/sign-in.mjs';
import { config } from './support.mjs';
const login=()=>({machine:{id:machineId(),exclusive:true,ssh:null},bridge:{profileDir:'/tmp/profile-x',port:19399},primary:'tube',sites:{tube:{signInUrl:'https://www.example.test/signin',identity:{kind:'generic',url:'https://www.example.test/',expected:{}}}}});
const fakes=(answer,signedIn=true)=>{const calls=[];let running=true;return {calls,deps:{preflight:async()=>{},readCookies:()=>[],recordCookies:async()=>{},sleep:async()=>{},binary:async()=>'/fake/chrome',pid:async()=>running?42:null,stop:async()=>{calls.push('stop');running=false;},
  launch:(bin,args)=>{calls.push(['launch',bin,args]);return 999999;},window:async()=>null,raise:async()=>{},ask:async()=>{calls.push('ask');return answer;},
  check:async()=>{calls.push('check');return {status:signedIn?'signed-in':'signed-out'};},enroll:async()=>{calls.push('enroll');return {expected:{marker:'Avery Example'}};}}};};

test('plain Chrome gets the profile and the sign-in page, and none of the control flags',()=>{
  const args=plainArgs('/p','https://x.test/');
  assert.deepEqual(args.filter(a=>/remote-debugging|extension-debugging|remote-allow-origins|no-startup-window/.test(a)),[]);
  assert.equal(args[0],'--user-data-dir=/p');assert.equal(args.at(-1),'https://x.test/');
  assert.ok(args.includes('--disable-extensions'));
});
test('Done uses side placement only after the launched Chrome window shows, with a bounded fallback',async()=>{
  for (const visible of [true,false]) {
    const f=fakes('cancel'),bounds={x:1200,y:24,width:1000,height:800};let time=0,probes=0,shown=false;
    f.deps.window=pid=>waitForPlainWindow(pid,{platform:'darwin',now:()=>time,sleep:async ms=>{time+=ms;},execute:async(bin,args)=>{
      assert.equal(bin,'osascript');assert.equal(args.at(-1),'999999');probes++;
      shown=visible&&probes>=3;return {stdout:JSON.stringify(shown?bounds:null)};
    }});
    f.deps.ask=async(title,message,options)=>{assert.equal(shown,visible);assert.equal(options.placement,'side');assert.deepEqual(options.bounds,visible?bounds:null);assert.match(message,/Then click Done here when you are back/);return 'cancel';};
    await openPlain('accounts.json','tube-login',login(),undefined,f.deps);
    assert.equal(time,visible?500:15000);
  }
});
test('the first sign-in hand-off opens plain Chrome by default without starting a controlled bridge',async t=>{
  const {file,a}=config(t),f=fakes('done');
  const result=await main(['--accounts',file,'open','work'],{plain:f.deps,withBridge:()=>assert.fail('plain sign-in must not hold a controlled bridge')});
  assert.equal(result.status,'completed');
  assert.deepEqual(f.calls.find(c=>Array.isArray(c))[2],plainArgs(a.bridge.profileDir,a.sites.portal.signInUrl));
  const blocked=fakes('done');blocked.deps.preflight=async()=>{throw Object.assign(Error('No screen'),{code:'APPROVAL_WINDOW_UNAVAILABLE'});};
  await assert.rejects(main(['--accounts',file,'open','work'],{plain:blocked.deps}),{code:'APPROVAL_WINDOW_UNAVAILABLE'});assert.deepEqual(blocked.calls,[]);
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
test('after Done, plain Chrome stays open until the new sign-in is written to the profile, then closes',async()=>{
  const f=fakes('done');let reads=0,slept=0;f.deps.sleep=async ms=>{slept+=ms;};
  f.deps.readCookies=()=>++reads<6?[]:[{host:'.example.test',name:'auth',expires:Date.now()+9e9,httpOnly:true}];
  let launched;f.deps.launch=(b,a)=>{launched=process.pid;return process.pid;};
  const kill=process.kill;let killedAt=null;process.kill=(pid,sig)=>{if(pid===process.pid){if(sig===0)return true;killedAt=reads;return true;}return kill(pid,sig);};
  try{await openPlain('accounts.json','tube-login',login(),undefined,f.deps);}finally{process.kill=kill;}
  assert.ok(killedAt>=6,'closed only after the new cookies appeared');assert.ok(slept>=5000);
});
