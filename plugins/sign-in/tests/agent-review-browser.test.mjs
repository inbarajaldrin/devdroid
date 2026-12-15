import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import https from 'node:https';
import {spawn,execFileSync} from 'node:child_process';
import {config,plainKeeper} from './support.mjs';
import {discoverChrome} from './browser-dependencies.mjs';
import {devtoolsPipe} from '../browser/opencli-bridge.mjs';
import {atomicJSON,read} from '../lib/core.mjs';
import {main} from '../scripts/sign-in.mjs';
import {agentLook,check,drive,enroll} from '../lib/sign-in.mjs';
import {fileCookies,verdict} from '../lib/cookies.mjs';

const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(condition){
  const deadline=Date.now()+10000;
  while(!await condition()){assert.ok(Date.now()<deadline,'Browser condition timed out');await sleep(50);}
}
test('an already signed-in plain profile closes promptly, is reviewed, and learns names for automatic checks',{timeout:60000},async t=>{
  testProcesses(t);
  const f=config(t),binary=discoverChrome(process.env.SIGN_IN_TEST_CHROME);assert.ok(binary.chrome,binary.reason);
  const key=path.join(f.dir,'key.pem'),cert=path.join(f.dir,'cert.pem');
  execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-keyout',key,'-out',cert,'-days','1','-subj','/CN=localhost'],{stdio:'ignore'});
  let requests=0;
  const server=https.createServer({key:fs.readFileSync(key),cert:fs.readFileSync(cert)},(req,res)=>{
    // The fixture authors the session; no request cookie header or cookie value is ever read.
    requests++;res.writeHead(200,{'Content-Type':'text/html','Set-Cookie':'auth=synthetic-fixture; Secure; HttpOnly; Path=/; Max-Age=2592000'});
    res.end('<title>Account home</title><header><button aria-label="Account">Account</button><a href="/courier">Sign up to deliver</a></header><h1>Signed-in fixture</h1><button id="write" onclick="document.querySelector(\'#state\').textContent=\'changed\'">Write</button><span id="state">unchanged</span>');
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(()=>new Promise(resolve=>{server.closeAllConnections();server.close(resolve);}));
  const origin=`https://127.0.0.1:${server.address().port}`;
  f.a.sites.portal={signInUrl:origin+'/',identity:{kind:'generic',url:origin+'/',expected:{}}};atomicJSON(f.file,{version:1,accounts:{work:f.a}});
  const chromeArgs=['--headless=new','--ignore-certificate-errors','--use-mock-keychain','--password-store=basic','--no-first-run'];
  const launch=()=>{
    const pipe=devtoolsPipe(),child=spawn(binary.chrome,[...chromeArgs,`--user-data-dir=${f.a.bridge.profileDir}`,'--remote-debugging-pipe','about:blank'],{detached:true,stdio:['ignore','ignore','ignore',...pipe.stdio]});
    t.after(()=>pipe.close());return {pipe,child};
  };
  const close=async browser=>{
    await browser.pipe.send('Browser.close').catch(()=>{});await until(()=>browser.child.exitCode!==null||browser.child.signalCode!==null);browser.pipe.close();
  };
  const seed=launch(),{targetInfos}=await seed.pipe.send('Target.getTargets');
  const {sessionId}=await seed.pipe.send('Target.attachToTarget',{targetId:targetInfos.find(p=>p.type==='page').targetId,flatten:true});
  await seed.pipe.send('Page.navigate',{url:origin+'/'},{sessionId});
  await until(async()=>{const r=await seed.pipe.send('Runtime.evaluate',{expression:'document.readyState===\'complete\'&&!!document.querySelector("header")',returnByValue:true},{sessionId});return r.result.value;});
  await close(seed);
  const before=fileCookies(f.a.bridge.profileDir,origin);assert.ok(before.some(c=>c.name==='auth'));
  let browser,plain,doneAt;
  const proof=async()=>({contextId:'real-fixture'}),tabs=new Map();
  const execute=async(a,args)=>{
    const task=args[2],op=args[3]==='--window'?args[5]:args[3];
    if(op==='close'){const tab=tabs.get(task);if(tab)await browser.pipe.send('Target.closeTarget',{targetId:tab.targetId});tabs.delete(task);return {};}
    if(!tabs.has(task)){
      const {targetId}=await browser.pipe.send('Target.createTarget',{url:'about:blank',background:true});
      const {sessionId}=await browser.pipe.send('Target.attachToTarget',{targetId,flatten:true});tabs.set(task,{targetId,sessionId});
    }
    const {sessionId}=tabs.get(task);
    const evaluate=async expression=>{const r=await browser.pipe.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true},{sessionId});assert.equal(r.exceptionDetails,undefined);return r.result.value;};
    if(op==='open'){
      await browser.pipe.send('Page.navigate',{url:args.at(-1)},{sessionId});
      await until(()=>evaluate('document.readyState===\'complete\'&&!!document.querySelector("header")'));return {};
    }
    if(op==='get')return evaluate('location.href');
    if(op==='eval')return evaluate(args.at(-1));
    if(op==='extract')return evaluate('document.body.innerText');
    assert.fail(op);
  };
  const keeper=plainKeeper({preflight:async()=>{},pid:async()=>null,binary:async()=>binary.chrome,raise:async()=>{},
    launch:async(bin,args)=>{assert.ok(!args.some(a=>a.includes('remote-debugging')));plain=spawn(bin,[...chromeArgs,...args],{detached:true,stdio:'ignore'});return plain.pid;},
    window:async()=>{const start=requests;await until(()=>requests>start);return null;},ask:async()=>{doneAt=Date.now();return 'done';},
    check:async()=>{assert.ok(Date.now()-doneAt<5000,'Plain Chrome must close in seconds after Done');browser=launch();return check(f.file,'work',f.a,'portal',{guard:async()=>{},verify:proof,execute,whoami:async()=>null});}});
  await main(['--accounts',f.file,'open','work'],{plain:keeper.deps});const result=await keeper.finished;
  assert.equal(result.status,'needs-agent-review');assert.ok(result.close.elapsedMs<5000);
  assert.deepEqual(fileCookies(f.a.bridge.profileDir,origin).map(c=>c.name),before.map(c=>c.name),'no cookie names appeared during this attempt');
  const review=(...args)=>drive(f.file,'work',read(f.file).accounts.work,'portal',['browser','--session','signin-review',...args],{check:proof,execute,care:async()=>null});
  await review('open',origin+'/account');assert.match((await review('extract')).data,/Sign up to deliver/);
  await assert.rejects(review('eval','document.querySelector("#write").click()'),{code:'SIGNIN_REVIEW_READ_ONLY'});
  const first=await enroll(f.file,'work','portal',{session:'signin-review',verify:proof,execute});
  assert.equal(first.status,'signed-in');assert.equal(first.cookieLearning.count,0);assert.match(first.cookieLearning.note,/none recorded/);
  await review('close');
  await agentLook(f.file,'work',read(f.file).accounts.work,'portal');await review('open',origin+'/account');
  // This fixture independently establishes the authentication name by authoring its server.
  const learned=await enroll(f.file,'work','portal',{session:'signin-review',cookieNames:[{host:'127.0.0.1',name:'auth'}],verify:proof,execute});
  assert.equal(learned.cookieLearning.count,1);await review('close');
  const a=read(f.file).accounts.work;
  const automatic=await check(f.file,'work',a,'portal',{guard:async()=>{},verify:proof,execute,cookies:async()=>verdict(a.sites.portal.identity.signInCookies,fileCookies(a.bridge.profileDir,origin)),delay:async()=>{}});
  assert.equal(automatic.status,'signed-in');assert.equal(automatic.evidence,'sign-in cookies');
  await close(browser);
});
