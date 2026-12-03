import './environment.mjs';
import { pins } from '../browser/settings.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';import os from 'node:os';import vm from 'node:vm';
import { compatible,privateHolder,sharedUsers } from '../lib/daemon.mjs';
import { recoverChromeLock,launchArgs,up,show,wake,verifyBridge } from '../browser/ext-bridge.mjs';
import { expression,kinds } from '../browser/identity.mjs';
import { check,judge,navigate,keepSignIn,expireTunnel,cleanIdentity,handoffOwner } from '../lib/sign-in.mjs';
import { read,atomicJSON } from '../lib/core.mjs';import {config,temp,observed} from './support.mjs';

test('bridge daemon starts when absent, shares matching version, never replaces a conflict',async()=>{
  let current=null,starts=0;const deps={execute:async()=>({stdout:pins.opencli.version}),status:async()=>current,launch:async()=>{starts++;current={daemonVersion:pins.opencli.version};}};
  await compatible({...deps,start:true});assert.equal(starts,1);await compatible({...deps,start:true});assert.equal(starts,1);
  current={daemonVersion:'1.8.7'};await assert.rejects(compatible({...deps,start:true}),{code:'DAEMON_CONFLICT'});assert.equal(starts,1);
  current=null;await assert.rejects(compatible(deps),{code:'DAEMON_STOPPED'});assert.equal(starts,1);
  await assert.rejects(compatible({...deps,execute:async()=>({stdout:'1.8.7'})}),{code:'CLI_CONFLICT'});
});
test('private-holder guard refuses a shared machine despite a private flag',async()=>{await assert.rejects(privateHolder({exclusive:true},async()=>['another-user']),{code:'SHARED_HOST'});await assert.rejects(privateHolder({exclusive:false},async()=>[]),{code:'PRIVATE_HOLDER_REQUIRED'});await privateHolder({exclusive:true},async()=>[]);});
test('host inspection distinguishes Mac service accounts from another person',async()=>{
  const execute=async(bin,args)=>({stdout:args.includes('-list')?'owner 501\nmacports 502\npostgres 503\nfriend 504':args.includes('/Users/macports')?'UserShell: /usr/bin/false\nNFSHomeDirectory: /opt/local/var/macports/home':args.includes('/Users/postgres')?'UserShell: /bin/bash\nNFSHomeDirectory: /Library/PostgreSQL/18':'UserShell: /bin/zsh\nNFSHomeDirectory: /Users/friend'});
  assert.deepEqual(await sharedUsers(execute,{platform:'darwin',uid:501}),['friend']);
});
test('crash singleton symlinks recover only same-host dead owners; live/foreign/unknown locks stay',async t=>{
  const dir=temp(t),lock=path.join(dir,'SingletonLock');fs.symlinkSync(os.hostname()+'-99999999',lock);fs.symlinkSync('/tmp/not-owned-target',path.join(dir,'SingletonSocket'));
  assert.equal(await recoverChromeLock(dir,{alive:()=>false}),true);assert.equal(fs.existsSync(lock),false);
  fs.symlinkSync(os.hostname()+'-1',lock);await assert.rejects(recoverChromeLock(dir,{alive:()=>true}),{code:'PROFILE_LOCKED'});assert.ok(fs.lstatSync(lock));fs.unlinkSync(lock);
  fs.symlinkSync('another-host-99999999',lock);await assert.rejects(recoverChromeLock(dir,{alive:()=>false}),{code:'PROFILE_LOCKED'});assert.ok(fs.lstatSync(lock));
});
test('windows are never moved: show only restores, launch never places them off-screen; headless args are supported without a display',async()=>{
  const bounds=[];const cdp=async(port,work)=>work(async(method,p)=>method==='Target.getTargets'?{targetInfos:[{type:'page',targetId:'tab'}]}:method==='Browser.getWindowForTarget'?{windowId:1}:(bounds.push(p.bounds),{}));
  await show(1,cdp);assert.deepEqual(bounds,[{windowState:'normal'}]);
  const legacy=launchArgs({profileDir:'/tmp/demo',port:19340,offscreen:true});assert.ok(!legacy.some(v=>v.startsWith('--window-position')||v.startsWith('--window-size')),'an old offscreen record opens on screen');
  const args=launchArgs({profileDir:'/tmp/demo',port:19340,headless:true},'/extension');assert.ok(args.includes('--headless=new'));assert.ok(args.includes('--remote-debugging-address=127.0.0.1'));
  assert.ok(!args.some(v=>v.startsWith('--load-extension')),'Chrome 137+ ignores --load-extension');assert.ok(args.includes('--remote-debugging-pipe')&&args.includes('--enable-unsafe-extension-debugging'));
});
test('wake opens only a blank background window when empty, never taking focus',async()=>{
  const created=[];const cdp=pages=>async(port,work)=>work(async(method,p)=>{if(method==='Target.getTargets')return {targetInfos:pages};if(method==='Target.createTarget'){created.push(p);return {targetId:'t'};}assert.fail(method);});
  assert.equal((await wake(1,cdp([]))).openedBlankTab,true);assert.deepEqual(created,[{url:'about:blank',newWindow:true,background:true}]);
  assert.equal((await wake(1,cdp([{type:'page'}]))).openedBlankTab,false);assert.equal(created.length,1);
});
test('a visible login browser starts with no window of its own, so launching takes no focus',()=>{
  const args=launchArgs({profileDir:'/tmp/demo',port:19340,headless:false});assert.ok(args.includes('--no-startup-window'));assert.ok(!args.includes('about:blank'));
});
test('up starts daemon, preserves running PID and leaves an old offscreen bridge where it is, without alias overwrite',async t=>{
  const dir=temp(t),ext=fs.realpathSync(dir);fs.writeFileSync(path.join(ext,'manifest.json'),JSON.stringify({version:pins.extension.version}));
  const commands=[],methods=[];let started=false;
  const cdp=async(port,work)=>work(async(method)=>{
    methods.push(method);if(method==='Extensions.getExtensions')return {extensions:[{id:'official',path:ext,enabled:true,version:pins.extension.version}]};
    if(method==='Target.getTargets')return {targetInfos:[{type:'service_worker',targetId:'worker',url:'chrome-extension://official/dist/background.js'}]};
    if(method==='Target.attachToTarget')return {sessionId:'sw'};if(method==='Runtime.evaluate')return {result:{value:{opencli_context_id_v1:'ctx'}}};return {};
  });
  const execute=async(bin,args)=>{commands.push(args);return {stdout:JSON.stringify({profiles:[{alias:'work',contextId:'ctx',connected:true,extensionVersion:pins.extension.version}]})};};
  const result=await up('work',{profileDir:'/profile',port:19340,offscreen:true,contextIds:['ctx']},{root:dir,pid:async()=>1234,compatible:async()=>{started=true;},launch:()=>assert.fail('must not relaunch'),layer:{extension:ext},probe:async()=>true,ready:f=>f(),wake:async()=>({openedBlankTab:false}),cdp,execute});
  assert.equal(result.pid,1234);assert.equal(started,true);assert.ok(!methods.includes('Browser.setWindowBounds'));assert.ok(!commands.some(a=>a.includes('rename')));assert.ok(!methods.includes('Extensions.loadUnpacked'));
  await assert.rejects(verifyBridge({name:'different',profileDir:'/profile',port:19340},{pid:async()=>1234,layer:{extension:ext},cdp,execute}),{code:'BRIDGE_ALIAS_MISMATCH'});
});
test('alias collision refuses before a new browser launch',async()=>{
  await assert.rejects(up('reserved',{profileDir:'/unused',port:19340,contextIds:[]},{pid:async()=>null,compatible:async()=>{},launch:()=>assert.fail('no spawn'),execute:async()=>({stdout:JSON.stringify({profiles:[{alias:'reserved',contextId:'foreign'}]})})}),{code:'ALIAS_COLLISION'});
});
test('only generic and Google Workspace checks exist, parse and reject login URLs without returning token/cookie fields',async()=>{
  assert.deepEqual([...kinds],['generic','google']);
  for(const kind of kinds){const js=expression({kind,url:'https://example.invalid/'});new Function('return '+js);
    const result=await vm.runInNewContext(js,{location:{href:'https://example.invalid/login?token=secret',origin:'https://example.invalid',hostname:'example.invalid',pathname:'/login'},document:{title:'Sign in',readyState:'complete',querySelectorAll:()=>[],body:{innerText:''},cookie:'secret cookie',querySelector:()=>null}});
    assert.equal(result.state,'signed-out');assert.equal(JSON.stringify(result).includes('secret'),false);
  }
});
test('identity output strips queries and arbitrary secret fields; mismatches never dump the observation',t=>{
  const {a}=config(t),i=a.sites.portal.identity;
  const output=cleanIdentity({profile:'https://portal.example.invalid/profiles/test-user?token=secret',cookie:'secret',ID_TOKEN:'secret'});assert.deepEqual(output,{profile:'https://portal.example.invalid/profiles/test-user'});
  assert.equal(judge(i,{state:'ready',identity:{...observed.identity,token:'secret'}}).identity.token,undefined);
  assert.throws(()=>judge(i,{state:'signed-out',identity:{token:'secret'}}),e=>e.code==='SIGNED_OUT'&&!JSON.stringify(e).includes('secret'));
});
test('first-navigation race retries once, auth errors never retry',async()=>{
  let calls=0;await navigate({},[],'https://example.invalid/','ctx',async()=>{if(++calls===1)throw Error('No active page; not attached');});assert.equal(calls,2);
  calls=0;await assert.rejects(navigate({},[],'https://example.invalid/','ctx',async()=>{calls++;throw Error('Sign-in required');}),/Sign-in required/);assert.equal(calls,1);
});
test('check settles twice in a unique disposable session, always closes only what it opens',async t=>{
  const {a,file}=config(t),calls=[];let clock=0,reads=0;
  const deps={guard:async()=>{},verify:async()=>({contextId:'ctx'}),now:()=>clock,delay:async ms=>{clock+=ms;},execute:async(a,args)=>{calls.push(args);if(args.includes('eval'))return ++reads===1?{state:'loading',identity:{}}:observed;return {};}};
  assert.equal((await check(file,'work',a,'portal',deps)).status,'signed-in');assert.equal(reads,3);assert.ok(calls.every(c=>c[c.indexOf('--session')+1].startsWith('check-')));assert.equal(calls.at(-1).at(-1),'close');assert.ok(!calls.some(c=>c.join(' ').includes('login-')));
  calls.length=0;await assert.rejects(check(file,'work',a,'portal',{...deps,execute:async(a,args)=>{calls.push(args);return args.includes('eval')?{state:'signed-out',identity:{}}:{};}}),{code:'SIGNED_OUT'});assert.equal(calls.at(-1).at(-1),'close');
});
test('driveBlocked prevents any identity navigation',async t=>{const {a,file}=config(t);a.bridge.driveBlocked=true;await assert.rejects(check(file,'work',a),{code:'DRIVE_BLOCKED'});});
test('keeper keeps its human lease alive past ten minutes and never navigates',async t=>{
  const {a,file,dir}=config(t),stateFile=path.join(dir,'sign-in.json');atomicJSON(stateFile,{owner:handoffOwner(file,'work',a,'portal'),generation:'test-generation',account:'work',site:'portal',file,session:'login-human',contextId:'ctx',status:'waiting-for-user'});
  let reads=0,time=0;
  await keepSignIn(stateFile,{execute:async(a,args)=>{assert.ok(args.includes('eval'));assert.equal(args[args.indexOf('--session')+1],'login-human');reads++;return {state:'signed-out',identity:{}};},delay:async ms=>{time+=ms;if(time>600000)atomicJSON(stateFile,{...read(stateFile),status:'cancelled'});}});
  assert.ok(reads>200);assert.ok(time>600000);
});
test('keeper completes only after two identity observations and leaves the human tab open',async t=>{
  const {file,dir,a}=config(t),stateFile=path.join(dir,'sign-in.json');atomicJSON(stateFile,{owner:handoffOwner(file,'work',a,'portal'),generation:'test-generation',account:'work',site:'portal',file,session:'login-human',contextId:'ctx',status:'waiting-for-user'});let reads=0;
  await keepSignIn(stateFile,{execute:async(a,args)=>{assert.ok(!args.includes('close'));reads++;return observed;},delay:async()=>{}});assert.equal(reads,2);assert.equal(read(stateFile).status,'completed');
});
test('tunnel watchdog expires only its unique SSH master',async t=>{
  const dir=temp(t),file=path.join(dir,'tunnel.json'),close=['ssh','-S','/private/unique.sock','-O','exit','--','holder'];atomicJSON(file,{close,expiresAt:100,status:'opening'});let now=0,stopped=0;
  await expireTunnel(file,{now:()=>now,delay:async ms=>{now+=ms;},start:async state=>{assert.deepEqual(state.close,close);return {stop:async()=>{stopped++;}};}});assert.equal(stopped,1);assert.equal(read(file).status,'expired');
});
