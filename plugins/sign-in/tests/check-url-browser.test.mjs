import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import https from 'node:https';
import {spawn,execFileSync} from 'node:child_process';
import {config} from './support.mjs';
import {discoverChrome} from './browser-dependencies.mjs';
import {devtoolsPipe} from '../browser/opencli-bridge.mjs';
import {atomicJSON,read} from '../lib/core.mjs';
import {agentLook,check,drive,enroll,finish,signedInEvidence} from '../lib/sign-in.mjs';

async function fixture(t){
  testProcesses(t);
  const f=config(t),binary=discoverChrome(process.env.SIGN_IN_TEST_CHROME);assert.ok(binary.chrome,binary.reason);
  const key=path.join(f.dir,'key.pem'),cert=path.join(f.dir,'cert.pem');
  execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-keyout',key,'-out',cert,'-days','1','-subj','/CN=localhost'],{stdio:'ignore'});
  let mode='signed-in';const requests=[];
  const server=https.createServer({key:fs.readFileSync(key),cert:fs.readFileSync(cert)},(req,res)=>{
    requests.push({method:req.method,path:req.url});
    if(req.url==='/timeout')return;
    if(mode==='network-error'){req.socket.destroy();return;}
    if(req.url!=='/login'&&(mode==='redirect'||mode==='other-origin')){
      res.writeHead(302,{Location:mode==='redirect'?'/login':origin.replace('127.0.0.1','localhost')+'/login'});res.end();return;
    }
    res.writeHead(mode==='error'?503:200,{'Content-Type':'text/html'});
    res.end('<title>Account home</title><header><button aria-label="Account '+(mode==='mismatch'?'Morgan':'Avery')+'">Account</button><a href="/signup">Sign up to deliver</a></header>'+
      (req.url==='/login'||mode==='password'?'<input type="password">':mode==='code'?'<input autocomplete="one-time-code">':'<h1>Sign in for more offers</h1>'));
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(()=>new Promise(resolve=>{server.closeAllConnections();server.close(resolve);}));
  const origin=`https://127.0.0.1:${server.address().port}`;
  f.a.sites.portal={signInUrl:origin+'/login',identity:{kind:'generic',url:origin+'/account',expected:{}}};atomicJSON(f.file,{version:1,accounts:{work:f.a}});
  const pipe=devtoolsPipe(),child=spawn(binary.chrome,['--headless=new','--ignore-certificate-errors','--use-mock-keychain','--password-store=basic','--no-first-run',`--user-data-dir=${f.a.bridge.profileDir}`,'--remote-debugging-pipe','about:blank'],{detached:true,stdio:['ignore','ignore','ignore',...pipe.stdio]});
  t.after(async()=>{if(child.exitCode===null&&child.signalCode===null)await pipe.send('Browser.close',{}, {timeout:1000,exited:()=>child.exitCode!==null||child.signalCode!==null}).catch(()=>{});pipe.close();});
  const tabs=new Map(),calls=[],proof=async()=>({contextId:'check-url-fixture'});
  const execute=async(a,args)=>{
    calls.push(args);const task=args[2],op=args[3]==='--window'?args[5]:args[3];
    if(op==='close'){const tab=tabs.get(task);if(tab)await pipe.send('Target.closeTarget',{targetId:tab.targetId});tabs.delete(task);return {};}
    if(!tabs.has(task)){
      const {targetId}=await pipe.send('Target.createTarget',{url:'about:blank',background:true});
      const {sessionId}=await pipe.send('Target.attachToTarget',{targetId,flatten:true});tabs.set(task,{targetId,sessionId});
    }
    const {sessionId}=tabs.get(task);
    const evaluate=async expression=>{const r=await pipe.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true},{sessionId});assert.equal(r.exceptionDetails,undefined);return r.result.value;};
    if(op==='open'){
      const nav=await pipe.send('Page.navigate',{url:args.at(-1)},{sessionId,timeout:2000});
      if(nav.errorText)throw Error(nav.errorText);
      const deadline=Date.now()+5000;
      while(!await evaluate('document.readyState===\'complete\'&&location.href!==\'about:blank\'')){
        assert.ok(Date.now()<deadline,'Local navigation did not finish');await new Promise(r=>setTimeout(r,25));
      }
      return {};
    }
    if(op==='get')return evaluate('location.href');
    if(op==='eval')return evaluate(args.at(-1));
    if(op==='extract')return evaluate('document.body.innerText');
    assert.fail(op);
  };
  const deps={guard:async()=>{},verify:proof,whoami:async()=>null,execute};
  const account=()=>read(f.file).accounts.work;
  const review=(...args)=>drive(f.file,'work',account(),'portal',['browser','--session','signin-review',...args],{check:proof,execute,care:async()=>null});
  let reviewed=false;
  const confirm=async(url=origin+'/account')=>{
    if(!reviewed){await agentLook(f.file,'work',account(),'portal');reviewed=true;}
    await review('open',url);await review('extract');
    const result=await enroll(f.file,'work','portal',{session:'signin-review',verify:proof,execute});await review('close');return result;
  };
  return {...f,origin,mode:value=>{mode=value;},requests,calls,tabs,child,account,review,confirm,deps,check:extra=>check(f.file,'work',account(),'portal',{...deps,...extra})};
}

test('signed in: agent-confirmed URL proves an already signed-in profile without learned cookies',{timeout:30000},async t=>{
  const f=await fixture(t);
  await enroll(f.file,'work','portal',{check:(file,name,a,key)=>check(file,name,a,key,{...f.deps,observe:true})});
  assert.equal(f.account().sites.portal.identity.checkUrl,undefined,'ordinary enrollment does not confirm a URL');
  assert.equal((await f.confirm()).cookieLearning.count,0);
  assert.equal(f.account().sites.portal.identity.signInCookies,undefined);
  const result=await f.check();assert.equal(result.status,'signed-in');assert.equal(result.evidence,'confirmed check URL');
  await f.confirm(f.origin+'/orders?tracking=discard');assert.equal(f.account().sites.portal.identity.checkUrl,f.origin+'/orders');
  assert.equal((await f.check()).status,'signed-in');
  await f.confirm(f.origin+'/auth/profile');assert.equal((await f.check()).status,'signed-in','a confirmed protected path is not a sign-in redirect');
  assert.equal(await signedInEvidence(f.account(),f.account().sites.portal.identity,'check-url-fixture',f.deps.execute,{whoami:async()=>null}),true);
  assert.ok(f.requests.every(r=>r.method==='GET'));assert.equal(f.tabs.size,0);
});

test('redirected: site sign-in redirects, another origin and credential fields mean signed out',{timeout:30000},async t=>{
  const f=await fixture(t);await f.confirm();
  for(const mode of ['redirect','other-origin','password','code']){
    f.mode(mode);await assert.rejects(f.check(),e=>e.code==='SIGNED_OUT'&&e.detail.evidence==='confirmed check URL',mode);
    assert.equal(f.tabs.size,0);
  }
  f.mode('redirect');
  await assert.rejects(f.check({whoami:async()=>({loggedIn:false})}),e=>e.code==='SIGNED_OUT'&&e.detail.evidence==='site account check');
  const before=f.calls.length;
  const a=f.account();a.sites.portal.identity.signInCookies=[{host:'127.0.0.1',name:'session'}];atomicJSON(f.file,{version:1,accounts:{work:a}});
  await assert.rejects(f.check({cookies:async()=>'missing',whoami:async()=>assert.fail('cookies decide first')}),e=>e.code==='SIGNED_OUT'&&e.detail.evidence==='sign-in cookies');
  assert.equal(f.calls.length,before);assert.ok(f.requests.every(r=>r.method==='GET'));
});

test('unclear: server errors, timeouts and a different account request agent review',{timeout:30000},async t=>{
  const f=await fixture(t);await f.confirm();
  for(const mode of ['error','mismatch','network-error','timeout']){
    f.mode(mode);
    if(mode==='timeout'){const a=f.account();a.sites.portal.identity.checkUrl=f.origin+'/timeout';atomicJSON(f.file,{version:1,accounts:{work:a}});}
    const result=await finish(f.file,'work',f.account(),'portal',{check:()=>f.check()});
    assert.equal(result.status,'needs-agent-review',mode);assert.equal(result.code,'CHECK_URL_UNCLEAR');assert.equal(f.tabs.size,0);
  }
  assert.ok(f.requests.every(r=>r.method==='GET'));
});
