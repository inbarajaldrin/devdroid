import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawn,execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {HOME,ROOT,privateDir,run,atomicJSON,json} from '../lib/core.mjs';
import {account} from './support.mjs';
import {load,addSite} from '../lib/accounts.mjs';
import {removeLogin} from '../lib/login-removal.mjs';
import {pins} from '../browser/settings.mjs';
import {discoverChrome,discoverOpencli} from './browser-dependencies.mjs';
import {patchOpenCLI,patchExtensionTransport} from '../browser/private-opencli.mjs';
import {patchExtension} from '../browser/extension-reads.mjs';
import {up,verifyBridge,profilePid,serve} from '../browser/ext-bridge.mjs';
import {browserCDP} from '../browser/opencli-bridge.mjs';
import {socketPath} from '../browser/private-cdp.mjs';
import {daemonStatus} from '../lib/daemon.mjs';
import {download} from '../lib/setup.mjs';
import {liveCookies} from '../lib/cookies.mjs';
import {withBrowser} from '../lib/carry.mjs';
const exec=promisify(execFile);

test('real login works through private sockets and the pipe, with no Chrome or OpenCLI TCP listener', {timeout:120000}, async t=>{
  testProcesses(t);
  const chrome=discoverChrome(process.env.SIGN_IN_TEST_CHROME);assert.ok(chrome.chrome,chrome.reason);
  const dependencies=discoverOpencli(path.join(HOME,'opencli'),process.env.SIGN_IN_TEST_OPENCLI);assert.ok(dependencies.opencli,dependencies.reason);
  // Overrides are read-only dependency inputs. Copy before applying the private transport.
  const cliDir=path.join(HOME,'opencli');
  if(process.env.SIGN_IN_TEST_OPENCLI){
    fs.cpSync(dependencies.opencli,path.join(cliDir,'node_modules/@jackwener/opencli'),{recursive:true});
    const bin=path.join(cliDir,'node_modules/.bin');privateDir(bin);fs.symlinkSync('../@jackwener/opencli/dist/src/main.js',path.join(bin,'opencli'));
  }
  patchOpenCLI(cliDir,HOME,{runtime:ROOT});
  const extension=path.join(HOME,'opencli-extension',pins.extension.version),zip=path.join(HOME,'extension.zip');
  await download(pins.extension.url,zip,pins.extension.sha256);privateDir(extension);await run('unzip',['-q',zip,'-d',extension]);
  patchExtension(extension);patchExtensionTransport(extension);
  const b={name:'private-fixture',profileDir:path.join(HOME,'profiles/private-fixture'),port:19340,headless:true,contextIds:[]};
  const a=account(HOME,b.name);a.bridge=b;atomicJSON(path.join(HOME,'accounts.json'),{version:1,accounts:{[b.name]:a}});
  const cli=path.join(cliDir,'node_modules/.bin/opencli');
  await run(cli,['profile','rename','disposable-orphan',b.name]);
  let child,daemon;
  const launch=async(binary,args,options)=>{
    child=spawn(binary,[...args,'--use-mock-keychain','--password-store=basic'],{detached:true,stdio:options.stdio});
    await new Promise((resolve,reject)=>{child.once('spawn',resolve);child.once('error',reject);});return {pid:child.pid,child};
  };
  const result=await up(b.name,b,{layer:{extension,binary:()=>chrome.chrome},launch});
  assert.deepEqual(load(path.join(HOME,'accounts.json')).accounts[b.name].bridge.contextIds,['disposable-orphan',result.contextId]);
  daemon=await daemonStatus();assert.ok(daemon?.pid);assert.equal(result.launched,true);b.contextIds=[result.contextId];
  assert.equal((await verifyBridge(b)).verified,true);
  for(let i=0;i<3;i++)assert.equal((await verifyBridge(b)).verified,true,'checking the worker must keep its transport connected');
  const browser=(...args)=>run(cli,['--profile',result.contextId,'browser','--session','private-fixture',...args]);
  const site=(await import('node:http')).createServer((req,res)=>res.end('<title>Disposable fixture</title>'));await new Promise(resolve=>site.listen(0,'127.0.0.1',resolve));t.after(()=>new Promise(resolve=>site.close(resolve)));
  await browser('open',`http://127.0.0.1:${site.address().port}/`);
  const evaluated=JSON.parse((await browser('eval','21*2')).stdout);assert.ok(JSON.stringify(evaluated).includes('42'));
  // Concurrent clients keep their reply ids and target sessions separate.
  const versions=await Promise.all(Array.from({length:4},()=>browserCDP(b.port,send=>send('Browser.getVersion'))));assert.ok(versions.every(v=>v.product.startsWith('Chrome/')));
  const unicode='秘密🙂'.repeat(40000);
  await browserCDP(b.port,async send=>{const {targetId}=await send('Target.createTarget',{url:'about:blank'}),{sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});const reply=await send('Runtime.evaluate',{expression:JSON.stringify(unicode),returnByValue:true},sessionId);assert.equal(reply.result.value,unicode);await send('Target.closeTarget',{targetId});});
  await browserCDP(b.port,send=>send('Storage.setCookies',{cookies:[{name:'fixture',value:'invented',url:'https://example.invalid/',expires:Math.floor(Date.now()/1000)+86400}]}));
  assert.ok((await liveCookies(b.port,'https://example.invalid/',browserCDP)).some(c=>c.name==='fixture'));
  assert.equal((await up(b.name,b)).adopted,true);
  for(const endpoint of [socketPath(b.port),socketPath('opencli')]){
    const directory=fs.lstatSync(path.dirname(endpoint)),socket=fs.lstatSync(endpoint);
    assert.equal(directory.uid,process.getuid());assert.equal(directory.mode&0o777,0o700);
    assert.ok(socket.isSocket());assert.equal(socket.uid,process.getuid());assert.equal(socket.mode&0o777,0o600);
    // When running as root, exercise the kernel boundary from a different uid too.
    if(process.getuid()===0)await assert.rejects(exec(process.execPath,['-e',`require('net').connect(${JSON.stringify(endpoint)}).on('error',e=>{console.error(e.code);process.exit(1)})`],{uid:65534,gid:65534}),e=>e.stderr.includes('EACCES'));
  }
  assert.equal(fs.existsSync(path.join(b.profileDir,'DevToolsActivePort')),false);
  const listeners=await exec('lsof',['-nP','-a','-p',`${child.pid},${daemon.pid}`,'-iTCP','-sTCP:LISTEN']).catch(e=>{if(e.code===1)return {stdout:e.stdout};throw e;});assert.equal(listeners.stdout.trim(),'');
  await browser('close');
  const stopped=new Promise(resolve=>child.once('exit',resolve));
  await browserCDP(b.port,send=>send('Browser.close'));await stopped;
  const restarted=await up(b.name,b,{layer:{extension,binary:()=>chrome.chrome},launch});
  assert.equal(restarted.launched,true);assert.equal((await verifyBridge(b)).verified,true);
  await removeLogin(path.join(HOME,'accounts.json'),b.name,{approve:async()=> 'allow'});
  assert.equal(await profilePid(b.profileDir),null);
  assert.ok(!json((await run(cli,['profile','list'])).stdout).profiles.some(p=>p.alias===b.name));
  await addSite(path.join(HOME,'accounts.json'),b.name,'portal','https://portal.example.invalid');
  assert.deepEqual(load(path.join(HOME,'accounts.json')).accounts[b.name].bridge.contextIds,[]);
});

test('unsafe control directories and old TCP browsers refuse, and the action server uses an owner-only socket',async t=>{
  const root=path.join(HOME,'unsafe-fixture'),endpoint=socketPath('fixture',root),directory=path.dirname(endpoint);
  fs.chmodSync(directory,0o755);assert.throws(()=>socketPath('fixture',root),{code:'CONTROL_PERMISSIONS'});fs.chmodSync(directory,0o700);
  await assert.rejects(profilePid('/fixture',async()=>({stdout:'123 Chrome --user-data-dir=/fixture --remote-debugging-port=19340'}),19340),{code:'PROFILE_CONTROL_UNSAFE'});
  const server=serve('/unused',endpoint);t.after(()=>new Promise(resolve=>server.close(resolve)));
  await new Promise(resolve=>server.once('private-ready',resolve));assert.equal(fs.statSync(endpoint).mode&0o777,0o600);
});

test('a real carry browser reads its profile through a private pipe and closes cleanly', {timeout:30000},async t=>{
  testProcesses(t);
  const chrome=discoverChrome(process.env.SIGN_IN_TEST_CHROME);assert.ok(chrome.chrome,chrome.reason);
  const profile=path.join(HOME,'carry-fixture');let child;
  const result=await withBrowser(chrome.chrome,profile,endpoint=>browserCDP(endpoint,send=>send('Browser.getVersion')),{launch:async(binary,args,{stdio})=>{
    assert.ok(!args.some(a=>a.startsWith('--remote-debugging-port')));
    child=spawn(binary,[...args,'--use-mock-keychain','--password-store=basic'],{stdio,detached:true});
    await new Promise((resolve,reject)=>{child.once('spawn',resolve);child.once('error',reject);});return {pid:child.pid};
  }});
  assert.ok(result.product.startsWith('Chrome/'));assert.equal(fs.existsSync(path.join(profile,'DevToolsActivePort')),false);assert.ok(child.exitCode!==null);
});
