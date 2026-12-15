import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';
import { openPlain, plainArgs, waitForPlainWindow, firstSignIn } from '../lib/plain.mjs';
import { machineId, atomicJSON, processStart } from '../lib/core.mjs';
import { notifyHandoff } from '../lib/notifications.mjs';
import { signInFile, handoffOwner } from '../lib/sign-in.mjs';
import { profilePid } from '../browser/ext-bridge.mjs';
import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import { main } from '../scripts/sign-in.mjs';
import { config, plainKeeper, plainSignedIn } from './support.mjs';
const DAY=86400000;
const login=()=>({machine:{id:machineId(),ssh:null},bridge:{profileDir:'/tmp/profile-x',port:19399},primary:'tube',sites:{tube:{signInUrl:'https://www.example.test/signin',identity:{kind:'generic',url:'https://www.example.test/',expected:{}}}}});
// The window that shows while Done's check runs: Cancel only, closed by the keeper.
const checking=(title,message,{signal})=>new Promise(resolve=>signal.addEventListener('abort',()=>resolve('finished'),{once:true}));
// After its first read the profile holds a new sign-in cookie, so Done's check lets Chrome close.
const fakes=(answer,signedIn=true)=>{const calls=[];let running=true,cookieReads=0;return {calls,deps:{preflight:async()=>{},guard:{snapshot:()=>null,lost:()=>null,discard:()=>{}},readCookies:()=>cookieReads++?[{host:'www.example.test',name:'sid',httpOnly:true,expires:Date.now()+7*86400000,created:Date.now()}]:[],readVisits:()=>[],recordCookies:async()=>{},sleep:()=>new Promise(resolve=>setImmediate(resolve)),binary:async()=>'/fake/chrome',pid:async()=>running?42:null,stop:async()=>{calls.push('stop');running=false;},
  launch:(bin,args)=>{calls.push(['launch',bin,args]);return 999999;},window:async()=>null,raise:async()=>{},ask:async(title,message,options)=>{if(options?.watching)return checking(title,message,options);calls.push('ask');return answer;},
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
    f.deps.ask=async(title,message,options)=>{assert.equal(shown,visible);assert.equal(options.placement,'side');assert.deepEqual(options.bounds,visible?bounds:null);assert.equal(options.watching,false);return 'cancel';};
    await plainSignedIn('accounts.json','tube-login',login(),undefined,f.deps);
    assert.equal(time,visible?500:15000);
  }
});
test('cancel-sign-in closes a plain sign-in and Done, saves Chrome, and restores protected cookies without private control',async t=>{
  const {file}=config(t),f=fakes('cancel'),events=[];let running=false,ready;
  const opened=new Promise(resolve=>{ready=resolve;});
  Object.assign(f.deps,{
    pid:async()=>running?999999:null,alive:()=>running,
    launch:async()=>{running=true;return 999999;},
    kill:(pid,signal)=>{assert.equal(pid,999999);assert.equal(signal,'SIGTERM');events.push('saved-and-closed');running=false;},
    guard:{snapshot:()=>({count:5}),lost:()=>running?null:'saved cookies lost',restore:()=>{assert.equal(running,false);events.push('restored');},discard:()=>assert.fail('protected cookies must be restored')},
    ask:async(title,message,{signal})=>{ready();return new Promise(resolve=>signal.addEventListener('abort',()=>{events.push('done-closed');resolve('finished');},{once:true}));},
    check:()=>assert.fail('a cancelled sign-in must not check or start a controlled browser'),
  });
  const keeper=plainKeeper(f.deps);
  await main(['--accounts',file,'open','work'],{plain:keeper.deps,withBridge:()=>assert.fail('plain open must not start private control')});
  await opened;
  const result=await main(['--accounts',file,'cancel-sign-in','work'],{withBridge:()=>assert.fail('plain cancellation must not start private control')});
  assert.equal(result.status,'cancelled');assert.equal((await keeper.finished).status,'cancelled');
  assert.deepEqual(events,['done-closed','saved-and-closed','restored']);
});
test('the first sign-in hand-off opens plain Chrome by default without starting a controlled bridge',async t=>{
  const {file,a}=config(t),f=fakes('done'),keeper=plainKeeper(f.deps);
  await main(['--accounts',file,'open','work'],{plain:keeper.deps,withBridge:()=>assert.fail('plain sign-in must not hold a controlled bridge')});
  assert.equal((await keeper.finished).status,'signed-in');
  assert.deepEqual(f.calls.find(c=>Array.isArray(c))[2],plainArgs(a.bridge.profileDir,a.sites.portal.signInUrl));
  const blocked=fakes('done');blocked.deps.preflight=async()=>{throw Object.assign(Error('No screen'),{code:'APPROVAL_WINDOW_UNAVAILABLE'});};
  await assert.rejects(main(['--accounts',file,'open','work'],{plain:blocked.deps}),{code:'APPROVAL_WINDOW_UNAVAILABLE'});assert.deepEqual(blocked.calls,[]);
});
test('open closes the login browser, waits for Done, then checks and records the sign-in',async()=>{
  const {calls,deps}=fakes('done');
  const r=await plainSignedIn('accounts.json','tube-login',login(),undefined,deps);
  assert.equal(r.status,'signed-in');assert.equal(r.method,'plain-chrome');assert.deepEqual(r.recorded,{marker:'Avery Example'});
  assert.deepEqual(calls.map(c=>Array.isArray(c)?c[0]:c),['stop','launch','ask','check','enroll']);
  assert.equal(calls[1][2].at(-1),'https://www.example.test/signin');
});
test('a cancelled or unfinished plain sign-in records nothing',async()=>{
  const c=fakes('cancel');assert.equal((await plainSignedIn('accounts.json','tube-login',login(),undefined,c.deps)).status,'cancelled');assert.ok(!c.calls.includes('check'));
  const n=fakes('done',false);assert.equal((await plainSignedIn('accounts.json','tube-login',login(),undefined,n.deps)).status,'needs-agent-review');assert.ok(!n.calls.includes('enroll'));
});
test('a login held on another machine is refused: plain Chrome opens where the profile is',async()=>{
  const a=login();a.machine={id:'f'.repeat(64),ssh:'holder'};
  await assert.rejects(openPlain('accounts.json','tube-login',a,undefined,fakes('done').deps),{code:'WRONG_MACHINE'});
});
test('open waits for the login browser to finish exiting before opening plain Chrome',async()=>{
  const f=fakes('done');let left=3;f.deps.pid=async()=>left-->0?42:null;f.deps.stop=async()=>{f.calls.push('stop');};
  assert.equal((await plainSignedIn('accounts.json','tube-login',login(),undefined,f.deps)).status,'signed-in');
});
test('Done closes Chrome once its check passes, and its graceful shutdown saves the new cookies',async()=>{
  const f=fakes('done');let reads=0,running=true,saved=false;
  f.deps.readCookies=()=>{reads++;assert.equal(saved,false);return reads>1?[{host:'www.example.test',name:'sid',httpOnly:true,expires:Date.now()+7*DAY,created:Date.now()}]:[];};
  f.deps.alive=()=>running;f.deps.kill=(pid,signal)=>{assert.equal(signal,'SIGTERM');assert.equal(reads,2);saved=true;running=false;};
  f.deps.check=async()=>{assert.equal(saved,true);return {status:'signed-in'};};
  const result=await plainSignedIn('accounts.json','tube-login',login(),undefined,f.deps);
  assert.equal(result.status,'signed-in');assert.equal(result.close.waited,false);
});
test('Done reports when Chrome needed time to save and close',async()=>{
  const f=fakes('done');let running=true,closing=false,waits=0;
  f.deps.alive=()=>running;f.deps.kill=()=>{closing=true;};
  f.deps.sleep=async()=>{if(closing&&++waits===2)running=false;};
  const result=await plainSignedIn('accounts.json','tube-login',login(),undefined,f.deps);
  assert.equal(result.close.waited,true);assert.equal(waits,2);
});

// The sign-in window belongs to a keeper, not to the command that opened it.
const told=sent=>(stateFile,generation)=>notifyHandoff(stateFile,generation,{send:async recipient=>{sent.push(recipient);return {status:'delivered',code:'ASK_ACCEPTED'};}});
test('open returns while the user signs in; the keeper then closes the window and tells the agent',{timeout:20000},async t=>{
  const {file}=config(t),f=fakes('done'),sent=[];let answer,asked,running=true;const shown=new Promise(resolve=>{asked=resolve;});
  Object.assign(f.deps,{ask:(title,message,options)=>options.watching?checking(title,message,options):new Promise(resolve=>{answer=resolve;asked();}),alive:()=>running,kill:()=>{running=false;},notify:told(sent)});
  const keeper=plainKeeper(f.deps);
  const opened=await main(['--accounts',file,'open','work','--notify','example-agent'],{plain:keeper.deps});
  assert.equal(opened.status,'waiting-for-user');
  await shown;answer('done');
  assert.equal((await keeper.finished).status,'signed-in');assert.equal(running,false);
  assert.deepEqual(sent,[{kind:'claude',id:'example-agent'}]);
  const status=await main(['--accounts',file,'sign-in-status','work']);
  assert.equal(status.status,'completed');assert.equal(status.notification.status,'delivered');
});
test('a first sign-in closes by itself once Chrome shows the user back on the site with a new sign-in cookie',{timeout:20000},async t=>{
  const {file}=config(t),f=fakes('done'),sent=[],T=Date.now(),site='https://portal.example.invalid';let running=true,polls=0;
  Object.assign(f.deps,{ask:(title,message,{signal})=>new Promise(resolve=>signal.addEventListener('abort',()=>resolve('finished'),{once:true})),alive:()=>running,kill:(pid,signal)=>{assert.equal(signal,'SIGTERM');running=false;},notify:told(sent),
    // The user is on the sign-in page, submits it, and lands on the site's account page.
    readVisits:()=>[{url:new URL(site+'/login'),at:T,form:false},...(++polls>2?[{url:new URL(site+'/account'),at:T+2000,form:true}]:[])],
    readCookies:()=>polls>2?[{host:'portal.example.invalid',name:'sid',httpOnly:true,expires:T+7*DAY,created:T+1990}]:[]});
  const keeper=plainKeeper(f.deps);
  await main(['--accounts',file,'open','work','--notify','example-agent'],{plain:keeper.deps});
  assert.equal((await keeper.finished).status,'signed-in');assert.equal(running,false);assert.equal(sent.length,1);
});
test('a first sign-in stays open while Chrome does not yet show the user signed in',()=>{
  const site='https://www.example.test',T=Date.now(),page=(p,at,form=false)=>({url:new URL(site+p),at,form});
  const cookie=created=>({host:'www.example.test',name:'sid',httpOnly:true,expires:T+7*DAY,created});
  // A cookie the site set on arrival, with no sign-in step taken.
  assert.equal(firstSignIn(site,[page('/',T)],[],()=>[cookie(T+10)]),null);
  // A form was submitted but the page is still asking for a code.
  assert.equal(firstSignIn(site,[page('/login',T),page('/login/verify',T+2000,true)],[],()=>[cookie(T+1990)]),null);
  // Back on the site after the form, but no new cookie since the sign-in page.
  assert.equal(firstSignIn(site,[page('/login',T),page('/home',T+2000,true)],[],()=>[cookie(T-5000)]),null);
  assert.notEqual(firstSignIn(site,[page('/login',T),page('/home',T+2000,true)],[],()=>[cookie(T+1990)]),null);
});
test('the check after Done is tried a second time when the first attempt fails',{timeout:20000},async t=>{
  const {file}=config(t),f=fakes('done');let checks=0;
  f.deps.check=async()=>{if(++checks===1)throw Object.assign(Error('not yet'),{code:'EXTENSION_NOT_RUNNING'});return {status:'signed-in'};};
  const keeper=plainKeeper(f.deps);
  await main(['--accounts',file,'open','work'],{plain:keeper.deps});
  assert.equal((await keeper.finished).status,'signed-in');assert.equal(checks,2);
});
test('a window whose keeper is gone is closed and saved by cancel-sign-in or a new open, never left without a way out',{timeout:60000},async t=>{
  const {file,a}=config(t),stateFile=signInFile(file,'work',a,'portal');
  const leftOpen=()=>{const child=spawn(process.execPath,['-e','setInterval(()=>{},1e9)','--','--user-data-dir='+a.bridge.profileDir],{stdio:'ignore'});t.after(()=>{try{child.kill('SIGKILL');}catch{}});return child;};
  const exited=child=>new Promise(resolve=>child.exitCode!==null||child.signalCode?resolve():child.once('exit',resolve));
  const orphan=async child=>{for(let i=0;i<100&&await profilePid(a.bridge.profileDir)!==child.pid;i++)await new Promise(r=>setTimeout(r,50));
    assert.equal(await profilePid(a.bridge.profileDir),child.pid,'the left-open window holds the login profile');
    atomicJSON(stateFile,{owner:handoffOwner(file,'work',a,'portal'),generation:crypto.randomUUID(),method:'plain-chrome',status:'waiting-for-user',account:'work',origin:'https://portal.example.invalid',notification:{status:'skipped',code:'NO_OPENER'},pid:process.pid,workerStart:'a keeper that has stopped',chrome:{pid:child.pid,start:processStart(child.pid)}});};
  const first=leftOpen();await orphan(first);
  const status=await main(['--accounts',file,'sign-in-status','work']);
  assert.equal(status.code,'KEEPER_STOPPED');assert.equal(typeof status.next,'string');
  assert.equal((await main(['--accounts',file,'cancel-sign-in','work'])).status,'cancelled');await exited(first);assert.equal(first.signalCode,'SIGTERM');
  const second=leftOpen();await orphan(second);
  const f=fakes('cancel');f.deps.pid=()=>profilePid(a.bridge.profileDir);const keeper=plainKeeper(f.deps);
  assert.equal((await main(['--accounts',file,'open','work'],{plain:keeper.deps})).status,'waiting-for-user');await exited(second);assert.equal(second.signalCode,'SIGTERM');
  assert.equal((await keeper.finished).status,'cancelled');
});
test('Done pressed while the user is still signing in keeps Chrome and the window open, records nothing, and the sign-in still completes',{timeout:20000},async t=>{
  for (const end of ['closes by itself','Done again']) {
    const {file}=config(t),f=fakes('done'),site='https://portal.example.invalid',T=Date.now();let running=true,step='provider',pressed=0;const windows=[];
    const trail={provider:[{url:new URL(site+'/login'),at:T,form:false},{url:new URL('https://accounts.provider.example/signin/challenge'),at:T+1000,form:false}]};
    trail.back=[...trail.provider,{url:new URL(site+'/home'),at:T+3000,form:false}];
    let inWindow;const shown=new Promise(resolve=>{inWindow=resolve;});
    Object.assign(f.deps,{alive:()=>running,kill:()=>{running=false;},readVisits:()=>trail[step==='provider'?'provider':'back'],
      // Back on the site: a sign-in cookie the evidence can see, or only a session cookie it cannot.
      readCookies:()=>step==='provider'?[]:[{host:'portal.example.invalid',name:'sid',httpOnly:true,expires:end==='Done again'?0:T+7*DAY,created:T+2900}],
      ask:async(title,message,options)=>{windows.push({message,watching:options.watching});if(options.watching)return checking(title,message,options);
        if(++pressed===1)return 'done';
        inWindow();
        if(end==='Done again'){while(step==='provider')await new Promise(r=>setTimeout(r,5));return 'done';}
        return new Promise(resolve=>options.signal.addEventListener('abort',()=>resolve('finished'),{once:true}));}});
    const keeper=plainKeeper(f.deps);
    await main(['--accounts',file,'open','work'],{plain:keeper.deps});
    await Promise.race([shown,keeper.finished.then(r=>assert.fail(`the sign-in ended (${r.status}) instead of the window staying open`))]);
    // Done was pressed while the user was still at the identity provider: the window is back with Done, Chrome is open, nothing is recorded.
    assert.deepEqual(windows.map(w=>w.watching),[false,true,false]);assert.notEqual(windows[2].message,windows[0].message);
    assert.equal(running,true);assert.ok(!f.calls.includes('check')&&!f.calls.includes('enroll'));
    assert.equal((await main(['--accounts',file,'sign-in-status','work'])).status,'waiting-for-user');
    step='back';
    assert.equal((await keeper.finished).status,'signed-in',end);assert.equal(running,false);assert.equal(windows.length,end==='Done again'?4:3);assert.deepEqual(f.calls.filter(c=>c==='check'||c==='enroll'),['check','enroll']);
  }
});
