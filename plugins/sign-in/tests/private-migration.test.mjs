import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import http from 'node:http';
import {spawn,execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {pathToFileURL} from 'node:url';
import {HOME,ROOT,run,read,atomicJSON,privateDir,processStart} from '../lib/core.mjs';
import {setup,fileHashes,controlRuntime} from '../lib/setup.mjs';
import {up,command,verifyBridge} from '../browser/ext-bridge.mjs';
import {browserCDP,devtoolsPipe,ensureExtension,extensionContext} from '../browser/opencli-bridge.mjs';
import {socketPath,startCDP,recoverPrivateSocket} from '../browser/private-cdp.mjs';
import {socketOwnerFile,listenPrivate} from '../browser/private-socket.mjs';
import {daemonStatus,compatible} from '../lib/daemon.mjs';
import {discoverChrome} from './browser-dependencies.mjs';
import {account} from './support.mjs';
import {pins} from '../browser/settings.mjs';
import {withBrowser,writeState,inOrigin} from '../lib/carry.mjs';
const exec=promisify(execFile);
// The published release users upgrade from: the 2 Dec release on main.
const LAST_RELEASE='f8fe6c5';
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(work){const end=Date.now()+20000;while(Date.now()<end){const result=await work().catch(()=>false);if(result)return result;await pause(50);}throw Error('Disposable transport did not settle');}
const port=()=>new Promise((resolve,reject)=>{const server=net.createServer();server.once('error',reject);server.listen(0,'127.0.0.1',()=>{const value=server.address().port;server.close(()=>resolve(value));});});
const chrome=()=>{const value=discoverChrome(process.env.SIGN_IN_TEST_CHROME);assert.ok(value.chrome,value.reason);return value.chrome;};
async function launch(binary,args,{stdio}){const child=spawn(binary,[...args,'--use-mock-keychain','--password-store=basic'],{stdio,detached:true});await new Promise((resolve,reject)=>{child.once('spawn',resolve);child.once('error',reject);});return {pid:child.pid,child};}

test('real legacy transport refuses migration while exposed, shuts down safely, then migrates to private control', {timeout:180000},async t=>{
  testProcesses(t);
  const source=path.join(HOME,'legacy-source'),archive=path.join(HOME,'legacy.tar');privateDir(source);
  const checkout=path.resolve(ROOT,'../..');
  try{await exec('git',['cat-file','-e',LAST_RELEASE+'^{commit}'],{cwd:checkout});}catch{t.skip('needs a git checkout that has the last release, '+LAST_RELEASE);return;}
  const packed=await exec('git',['archive',LAST_RELEASE,'plugins/sign-in'],{cwd:checkout,encoding:'buffer',maxBuffer:16*1024*1024});fs.writeFileSync(archive,packed.stdout);
  await run('tar',['-xf',archive,'-C',source]);
  const legacy=path.join(source,'plugins/sign-in'),oldSetup=await import(pathToFileURL(path.join(legacy,'lib/setup.mjs'))),oldBridge=await import(pathToFileURL(path.join(legacy,'browser/ext-bridge.mjs')));
  const file=path.join(HOME,'accounts.json'),input=path.join(HOME,'input.json'),a=account(HOME,'work');a.bridge.port=await port();a.bridge.headless=true;a.bridge.profileDir=path.join(HOME,'profiles/work');delete a.sites.portal.identity.expectedConfirmed;atomicJSON(input,{version:1,accounts:{work:a}});
  const deps={root:HOME,chrome:chrome(),maintenanceLaunch:launch,focusRule:async()=>({desktop:'other'}),execute:(bin,args,options)=>{
    // Keep npm staging paths canonical on macOS, where /var aliases /private/var.
    if(bin==='npm'){args=[...args];const at=args.indexOf('--prefix')+1;args[at]=fs.realpathSync(args[at]);return run(bin,args,{...options,cwd:args[at]});}
    return run(bin,args,options);
  }};
  await oldSetup.setup(file,input,deps);
  // Give the real stock daemon/extension an isolated TCP port; never inspect or
  // replace the computer's ordinary OpenCLI daemon on 19825.
  const legacyPort=await port(),pkg=path.join(HOME,'opencli/node_modules/@jackwener/opencli/dist/src'),extension=path.join(HOME,'opencli-extension',pins.extension.version);
  const constants=path.join(pkg,'constants.js'),background=path.join(extension,'dist/background.js');
  fs.writeFileSync(constants,fs.readFileSync(constants,'utf8').replace('DEFAULT_DAEMON_PORT = 19825','DEFAULT_DAEMON_PORT = '+legacyPort));
  fs.writeFileSync(background,fs.readFileSync(background,'utf8').replace('DAEMON_PORT = 19825','DAEMON_PORT = '+legacyPort));
  const receipt=read(path.join(HOME,'install.json'));receipt.files.opencli=fileHashes(path.join(HOME,'opencli'));receipt.files['opencli-extension/'+pins.extension.version]=fileHashes(extension);atomicJSON(path.join(HOME,'install.json'),receipt);
  let daemon=spawn(process.execPath,[path.join(pkg,'daemon.js')],{stdio:'ignore',detached:true}),browser;
  await until(async()=>{const r=await fetch(`http://127.0.0.1:${legacyPort}/status`,{headers:{'X-OpenCLI':'1'}});return (await r.json()).pid===daemon.pid;});
  // The release's bridge spawns Chrome itself; a throwaway home has no keychain, so Chrome gets the mock one.
  browser=await oldBridge.up('work',a.bridge,{compatible:async()=>{},layer:{extension,binary:chrome},launch,spawn:(binary,args,options)=>spawn(binary,[...args,'--use-mock-keychain','--password-store=basic'],options)});
  a.bridge.contextIds=[browser.contextId];atomicJSON(file,{version:1,accounts:{work:a}});
  await assert.rejects(setup(file,null,deps),{code:'LEGACY_CONTROL_RUNNING'});
  assert.equal((await fetch(`http://127.0.0.1:${a.bridge.port}/json/version`)).ok,true);
  // A missing or mismatched process receipt never authorizes shutdown.
  const owned=path.join(HOME,'owned/work.json'),proof=read(owned);atomicJSON(owned,{...proof,start:'not-the-process'});
  await assert.rejects(command(file,'bridge-down','work'),{code:'EXTERNAL_BRIDGE'});atomicJSON(owned,proof);
  assert.equal((await command(file,'bridge-down','work')).closed,true);
  await assert.rejects(fetch(`http://127.0.0.1:${a.bridge.port}/json/version`));
  await assert.rejects(setup(file,null,deps),{code:'LEGACY_DAEMON_RUNNING'});
  await controlRuntime('runtime-stop',file,{root:HOME});await until(async()=>daemon.exitCode!==null||!!daemon.signalCode);
  let legacyRequests=0;
  const retired=http.createServer((req,res)=>{legacyRequests++;res.end('{"ok":true}');});
  retired.on('upgrade',(req,socket)=>{legacyRequests++;socket.destroy();});
  await new Promise((resolve,reject)=>{retired.once('error',reject);retired.listen(legacyPort,'127.0.0.1',resolve);});
  t.after(()=>new Promise(resolve=>{retired.closeAllConnections();retired.close(resolve);}));
  const result=await setup(file,null,deps);assert.equal(result.healthy,true);
  const started=await up('work',a.bridge,{layer:{extension,binary:chrome},launch});
  assert.equal(started.launched,true);assert.equal((await verifyBridge(a.bridge)).verified,true);
  assert.equal(legacyRequests,0,'a cached legacy worker must never connect to the retired TCP daemon port');
  const current=await daemonStatus();const listeners=await exec('lsof',['-nP','-a','-p',`${started.pid},${current.pid}`,'-iTCP','-sTCP:LISTEN']).catch(e=>{if(e.code===1)return {stdout:e.stdout};throw e;});assert.equal(listeners.stdout.trim(),'');
  await command(file,'bridge-down','work');await controlRuntime('runtime-stop',file,{root:HOME});
});

test('SIGKILL recovery reclaims only a proven dead daemon or controller socket', {timeout:60000},async t=>{
  testProcesses(t);
  await compatible({start:true});const first=await daemonStatus(),endpoint=socketPath('opencli');
  process.kill(first.pid,'SIGKILL');await until(async()=>!processStart(first.pid));assert.ok(fs.lstatSync(endpoint).isSocket());
  await compatible({start:true});const next=await daemonStatus();assert.notEqual(next.pid,first.pid);
  await assert.rejects(recoverPrivateSocket(endpoint),{code:'CONTROL_ACTIVE'});
  const pipe=devtoolsPipe(),profile=path.join(HOME,'controller-crash'),key=19442;
  const {pid}=await launch(chrome(),['--headless=new','--remote-debugging-pipe','--user-data-dir='+profile,'about:blank'],{stdio:['ignore','ignore','ignore',...pipe.stdio]});
  t.after(()=>pipe.close());
  await startCDP(key,pipe,pid);const controller=read(socketOwnerFile(socketPath(key)));
  process.kill(controller.pid,'SIGKILL');await until(async()=>!processStart(controller.pid));
  // Paths and Chrome descriptors are still held by this throwaway caller.
  await startCDP(key,pipe,pid);assert.ok((await browserCDP(key,send=>send('Browser.getVersion'))).product);
  await browserCDP(key,send=>send('Browser.close'));
  const stale=socketPath('mismatched'),server=net.createServer();await listenPrivate(server,stale);const stat=fs.lstatSync(stale),record=read(socketOwnerFile(stale));
  atomicJSON(socketOwnerFile(stale),{...record,inode:record.inode+1});await assert.rejects(recoverPrivateSocket(stale),{code:'CONTROL_OWNERSHIP_UNKNOWN'});assert.equal(fs.lstatSync(stale).ino,stat.ino);
  atomicJSON(socketOwnerFile(stale),record);await new Promise(resolve=>server.close(resolve));
});

test('an already-running configured worker gets the controller binding without client attachments replacing it', {timeout:60000},async t=>{
  testProcesses(t);
  await compatible({start:true});const extension=fs.realpathSync(path.join(HOME,'opencli-extension',pins.extension.version)),pipe=devtoolsPipe(),key=19443;
  const {pid}=await launch(chrome(),['--headless=new','--remote-debugging-pipe','--enable-unsafe-extension-debugging','--user-data-dir='+path.join(HOME,'running-worker'),'about:blank'],{stdio:['ignore','ignore','ignore',...pipe.stdio]});
  t.after(()=>pipe.close());
  await pipe.send('Extensions.loadUnpacked',{path:extension});
  await until(async()=>(await pipe.send('Target.getTargets')).targetInfos.some(t=>t.type==='service_worker'&&t.url.endsWith('/dist/background.js')));
  await startCDP(key,pipe,pid,{extension});pipe.close();
  await browserCDP(key,send=>ensureExtension(send,extension));
  await until(async()=>!!await browserCDP(key,send=>extensionContext(send,extension)));
  for(let i=0;i<3;i++)assert.ok(await browserCDP(key,send=>extensionContext(send,extension)));
  await until(async()=>(await daemonStatus()).profiles.some(p=>p.extensionConnected&&p.contextId));
  await browserCDP(key,send=>send('Browser.close'));
});

test('real IndexedDB carry restores 1 KiB and 17 MiB values through bounded requests', {timeout:60000},async t=>{
  testProcesses(t);
  await withBrowser(chrome(),path.join(HOME,'large-carry'),async endpoint=>{
    for(const size of [1024,17*1024*1024]){
      const origin='https://carry.invalid',snapshot={cookies:[],storage:[{origin,localStorage:{},indexedDB:[{name:'large',version:1,stores:[{name:'data',keyPath:null,autoIncrement:false,indexes:[],records:[['key','x'.repeat(size)]]}]}]}]};
      const result=await writeState(endpoint,snapshot,[origin]);assert.equal(result.origins[0].indexedDB.carried,1);
      const length=await browserCDP(endpoint,(send,on)=>inOrigin(send,on,origin,"new Promise((resolve,reject)=>{const r=indexedDB.open('large');r.onsuccess=()=>{const db=r.result,g=db.transaction('data').objectStore('data').get('key');g.onsuccess=()=>{db.close();resolve(g.result.length)};g.onerror=()=>reject(g.error)};r.onerror=()=>reject(r.error)})"));assert.equal(length,size);
    }
    await browserCDP(endpoint,async send=>{await assert.rejects(send('Runtime.evaluate',{expression:' '.repeat(17*1024*1024)}),{code:'CDP_MESSAGE_SIZE'});assert.ok((await send('Browser.getVersion')).product);});
  },{launch});
});

test('an oversized CDP request with id last gets its size error and keeps the connection usable', {timeout:30000},async t=>{
  testProcesses(t);
  await withBrowser(chrome(),path.join(HOME,'id-last'),async endpoint=>{
    const client=net.createConnection(endpoint);t.after(()=>client.destroy());
    await new Promise((resolve,reject)=>{client.once('connect',resolve);client.once('error',reject);});
    const replies=new Map();let input='';
    const answered=new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('Oversized request was silently dropped')),5000);
      client.once('error',error=>{clearTimeout(timer);reject(error);});
      client.on('data',chunk=>{input+=chunk;let at;while((at=input.indexOf('\n'))>=0){const reply=JSON.parse(input.slice(0,at));input=input.slice(at+1);replies.set(reply.id,reply);if(replies.has(947)&&replies.has(948)){clearTimeout(timer);resolve();}}});
    });
    // Nested ids and id-like string contents must not replace the top-level id.
    client.write(JSON.stringify({method:'Runtime.evaluate',params:{id:123,expression:'"id":456 '+ ' '.repeat(17*1024*1024)},id:947})+'\n');
    client.write(JSON.stringify({id:948,method:'Browser.getVersion'})+'\n');
    await answered;assert.equal(replies.get(947).error.code,'CDP_MESSAGE_SIZE');assert.ok(replies.get(948).result.product);
    client.destroy();
  },{launch});
});
