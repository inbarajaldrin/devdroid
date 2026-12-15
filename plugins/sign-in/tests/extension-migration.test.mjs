import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {spawn} from 'node:child_process';
import {HOME,atomicJSON,run,privateDir,read} from '../lib/core.mjs';
import {checksum,download,fileHashes,setup,doctor} from '../lib/setup.mjs';
import {retireLegacyExtensions,daemonFile,pendingExtensionMigrations} from '../lib/legacy-control.mjs';
import {up,verifyBridge} from '../browser/ext-bridge.mjs';
import {TRANSPORT_MARK} from '../browser/private-opencli.mjs';
import {withBrowser,readState,writeState,mark,cftBinary,loginOrigins} from '../lib/carry.mjs';
import {browserCDP} from '../browser/opencli-bridge.mjs';
import {platform,pins} from '../browser/settings.mjs';
import {discoverChrome} from './browser-dependencies.mjs';
import {account,layer,temp} from './support.mjs';

async function launch(binary,args,{stdio}){
  const child=spawn(binary,[...args,'--use-mock-keychain','--password-store=basic'],{stdio,detached:true});
  await new Promise((resolve,reject)=>{child.once('spawn',resolve);child.once('error',reject);});return {pid:child.pid,child};
}

// Chrome is real. Intercept only successful uninstall replies on its pipe to
// reproduce delayed cleanup or a transient refusal without replacing transport.
async function interceptUninstall(binary,args,{pipe,stdio},{delay=0,replyUninstall=value=>value}={}){
  const result=await launch(binary,args,{stdio:[...stdio.slice(0,3),'pipe','pipe']});
  const input=fs.openSync(pipe.paths[0],fs.constants.O_RDONLY|fs.constants.O_NONBLOCK),output=fs.openSync(pipe.paths[1],'r+'),uninstalls=new Set(),timers=new Set();
  let requests='',replies='';
  const poll=setInterval(()=>{
    const chunk=Buffer.alloc(65536);let n;
    try{n=fs.readSync(input,chunk);}catch(e){if(e.code==='EAGAIN')return;throw e;}
    if(!n)return;
    requests+=chunk.subarray(0,n).toString();let at;
    while((at=requests.indexOf('\0'))>=0){const frame=requests.slice(0,at);requests=requests.slice(at+1);const request=JSON.parse(frame);if(request.method==='Extensions.uninstall')uninstalls.add(request.id);result.child.stdio[3].write(frame+'\0');}
  },10);
  result.child.stdio[4].on('data',chunk=>{
    replies+=chunk.toString();let at;
    while((at=replies.indexOf('\0'))>=0){
      const frame=replies.slice(0,at);replies=replies.slice(at+1);const reply=JSON.parse(frame);
      const deliver=()=>fs.writeSync(output,frame+'\0');
      if(uninstalls.delete(reply.id)&&!reply.error){const timer=setTimeout(()=>{timers.delete(timer);fs.writeSync(output,JSON.stringify(replyUninstall(reply))+'\0');},delay);timers.add(timer);}else deliver();
    }
  });
  result.child.once('exit',()=>{clearInterval(poll);for(const timer of timers)clearTimeout(timer);});
  result.child.once('close',()=>{fs.closeSync(input);fs.closeSync(output);});
  return result;
}
const slowUninstall=(binary,args,options)=>interceptUninstall(binary,args,options,{delay:5500});

function syntheticExtension(dir){
  privateDir(dir);
  atomicJSON(path.join(dir,'manifest.json'),{name:'Synthetic migration extension',version:pins.extension.version,manifest_version:3,background:{service_worker:'background.js'}});
  fs.writeFileSync(path.join(dir,'background.js'),'globalThis.fixture = true;');
}

test('migration waits for cold uninstall cleanup and preserves a synthetic saved session',{timeout:60000},async t=>{
  testProcesses(t);
  const root=temp(t),a=account(root,'cold'),file=path.join(root,'accounts.json'),chrome=discoverChrome().chrome;
  assert.ok(chrome);syntheticExtension(path.join(root,'opencli-extension',pins.extension.version));
  atomicJSON(file,{version:1,accounts:{cold:a}});
  await withBrowser(chrome,a.bridge.profileDir,endpoint=>writeState(endpoint,{cookies:[{name:'invented',value:'synthetic',domain:'portal.example.invalid',path:'/',expires:Date.now()/1000+86400}],storage:[]},loginOrigins(a)),{launch});
  assert.deepEqual(await retireLegacyExtensions(file,root,chrome,{launch:slowUninstall}),[]);
  await withBrowser(chrome,a.bridge.profileDir,async endpoint=>{
    const state=await readState(endpoint,loginOrigins(a));assert.ok(state.cookies.some(c=>c.name==='invented'&&c.value==='synthetic'));
  },{launch});
});

test('one setup run retries a pending login after transport upgrade and ends healthy',{timeout:60000},async t=>{
  testProcesses(t);
  for(const failures of [1,2]){
    const f=layer(t),chrome=discoverChrome().chrome;assert.ok(chrome);
    const deps={...f.deps,chrome,focusRule:async()=>({desktop:'other'})};
    await setup(f.file,f.source,deps);
    const profile=read(f.file).accounts.work.bridge.profileDir;
    privateDir(path.join(profile,'Default'));
    atomicJSON(path.join(profile,'Default/Preferences'),{profile:{name:'Synthetic migration profile'}});
    const before=fileHashes(profile);
    // A valid extension works on retry; refuse uninstall replies on the first
    // launches, as transient cleanup failures would be, on the real Chrome pipe.
    syntheticExtension(path.join(f.root,'opencli-extension',pins.extension.version));
    privateDir(path.dirname(daemonFile(f.root)));fs.writeFileSync(daemonFile(f.root),'legacy daemon');
    const receiptFile=path.join(f.root,'install.json'),receipt=read(receiptFile);
    receipt.files.opencli=fileHashes(path.join(f.root,'opencli'));
    receipt.files['opencli-extension/'+pins.extension.version]=fileHashes(path.join(f.root,'opencli-extension',pins.extension.version));atomicJSON(receiptFile,receipt);
    deps.privateTransport=()=>fs.writeFileSync(daemonFile(f.root),TRANSPORT_MARK);
    let attempts=0;
    deps.maintenanceLaunch=async(binary,args,options)=>{
      attempts++;
      assert.deepEqual(fileHashes(profile),before);
      assert.ok(!args.includes('--user-data-dir='+profile));
      if(attempts>1){
        assert.ok(fs.readFileSync(daemonFile(f.root),'utf8').startsWith(TRANSPORT_MARK));
        assert.equal(pendingExtensionMigrations(f.file,f.root)[0].code,'EXTENSION_MIGRATION_PENDING');
      }
      if(attempts>failures)return launch(binary,args,options);
      return interceptUninstall(binary,args,options,{replyUninstall:reply=>({id:reply.id,error:{code:-32000,message:'Failed to uninstall extension'}})});
    };
    const result=await setup(f.file,null,deps);
    assert.equal(result.healthy,true);assert.equal(result.extensionMigrations,undefined);
    assert.deepEqual(pendingExtensionMigrations(f.file,f.root),[]);
    assert.equal((await doctor(f.file,deps)).healthy,true);
    assert.equal(attempts,failures+1);
  }
});

test('setup bounds failed migration retries, keeps every profile byte and the login blocked, and recovers on a later run',{timeout:60000},async t=>{
  testProcesses(t);
  const f=layer(t),chrome=discoverChrome().chrome;assert.ok(chrome);
  let attempts=0;
  const deps={...f.deps,chrome,maintenanceLaunch:(...args)=>{attempts++;return launch(...args);},focusRule:async()=>({desktop:'other'})};
  await setup(f.file,f.source,deps);
  const a=read(f.file).accounts.work,profile=a.bridge.profileDir;
  await withBrowser(chrome,profile,endpoint=>writeState(endpoint,{cookies:[{name:'invented',value:'synthetic',domain:'portal.example.invalid',path:'/',expires:Date.now()/1000+86400}],storage:[]},loginOrigins(a)),{launch});
  // The fixture's extension has no valid Chrome manifest; uninstall cannot start.
  privateDir(path.dirname(daemonFile(f.root)));fs.writeFileSync(daemonFile(f.root),'legacy daemon');
  const receiptFile=path.join(f.root,'install.json'),receipt=read(receiptFile);receipt.files.opencli=fileHashes(path.join(f.root,'opencli'));atomicJSON(receiptFile,receipt);
  deps.privateTransport=()=>fs.writeFileSync(daemonFile(f.root),TRANSPORT_MARK+'\n');
  const before=fileHashes(profile),prefs=fs.statSync(path.join(profile,'Default/Preferences')).mtimeMs;
  const result=await setup(f.file,null,deps);
  assert.equal(result.healthy,true);assert.equal(result.extensionMigrations.length,1);
  assert.equal(attempts,3);
  assert.equal(result.extensionMigrations[0].code,'EXTENSION_MIGRATION_PENDING');assert.equal(result.extensionMigrations[0].step,'Extensions.loadUnpacked');
  assert.deepEqual(result.extensionMigrations[0].retry,['setup']);
  assert.deepEqual(fileHashes(profile),before);assert.equal(fs.statSync(path.join(profile,'Default/Preferences')).mtimeMs,prefs);
  assert.deepEqual((await doctor(f.file,deps)).extensionMigrations,result.extensionMigrations);
  const blocked={root:f.root,pid:async()=>assert.fail('pending login must not be inspected or opened'),compatible:async()=>assert.fail('pending login must not start a daemon')};
  await assert.rejects(up('work',a.bridge,blocked),{code:'EXTENSION_MIGRATION_PENDING'});
  await assert.rejects(verifyBridge(a.bridge,blocked),{code:'EXTENSION_MIGRATION_PENDING'});
  // A setup whose completion reserve has been reached must not start retries.
  const bounded=await setup(f.file,null,{...deps,setupDeadline:Date.now()+60000});
  assert.equal(attempts,4);assert.equal(bounded.extensionMigrations[0].code,'EXTENSION_MIGRATION_PENDING');
  assert.deepEqual(fileHashes(profile),before);
  syntheticExtension(path.join(f.root,'opencli-extension',pins.extension.version));
  const patched=read(receiptFile);patched.files['opencli-extension/'+pins.extension.version]=fileHashes(path.join(f.root,'opencli-extension',pins.extension.version));atomicJSON(receiptFile,patched);
  const retry=await setup(f.file,null,deps);assert.equal(retry.healthy,true);assert.equal(retry.extensionMigrations,undefined);
  await withBrowser(chrome,profile,async endpoint=>{assert.ok((await readState(endpoint,loginOrigins(a))).cookies.some(c=>c.name==='invented'&&c.value==='synthetic'));},{launch});
});

test('a carried Chrome for Testing login survives worker uninstall races and migration failure leaves its whole profile unchanged',{timeout:240000},async t=>{
  testProcesses(t);
  const target=platform(),version='149.0.7827.22',chrome=discoverChrome(process.env.SIGN_IN_TEST_CHROME);assert.ok(chrome.chrome,chrome.reason);
  const md5={'mac-arm64':'tocRI3YSND+YCcVw+n7osw==','mac-x64':'uUPv1+5HVyg6Wo4L+lQwbQ==',linux64:'NYGmdsZaEt52DDSQnZckRg=='};
  const archive=path.join(HOME,'testing.zip');privateDir(HOME);
  const response=await fetch(`https://storage.googleapis.com/chrome-for-testing-public/${version}/${target}/chrome-${target}.zip`);assert.equal(response.ok,true);
  const bytes=Buffer.from(await response.arrayBuffer());checksum(bytes,md5[target],'md5','base64');fs.writeFileSync(archive,bytes);
  const destination=path.join(HOME,'chrome',version);privateDir(destination);await run('unzip',['-q',archive,'-d',destination]);
  const sink=net.createServer(socket=>socket.destroy());await new Promise(resolve=>sink.listen(0,'127.0.0.1',resolve));t.after(()=>new Promise(resolve=>sink.close(resolve)));
  for(const [v,release,sha]of [['1.0.26','2.0.2','2b2eff46fe4a21a0b02516e743005066e6317b48f15455c1c7b07f69ad7af211'],['1.0.27','2.0.3','8636d42a0fe44d7ba3b0603dbcd9581e8269ccbca950136d0dfc0ffc39a8a213']]){
    const zip=path.join(HOME,v+'.zip'),dir=path.join(HOME,'opencli-extension',v);privateDir(dir);
    await download(`https://github.com/jackwener/OpenCLI/releases/download/v${release}/opencli-extension-v${v}.zip`,zip,sha);await run('unzip',['-q',zip,'-d',dir]);
    // No throwaway extension may discover the person's ordinary OpenCLI daemon.
    const background=path.join(dir,'dist/background.js'),source=fs.readFileSync(background,'utf8');assert.ok(source.includes('DAEMON_PORT = 19825'));
    fs.writeFileSync(background,source.replace('DAEMON_PORT = 19825','DAEMON_PORT = '+sink.address().port));
  }
  const a=account(HOME,'history'),profile=a.bridge.profileDir,origins=loginOrigins(a),old=path.join(HOME,'opencli-extension/1.0.26'),current=path.join(HOME,'opencli-extension/1.0.27');
  const enabledLaunch=(bin,args,options)=>launch(bin,[...args.filter(arg=>arg!=='--disable-extensions'),'--enable-unsafe-extension-debugging'],options);
  let state;
  await withBrowser(cftBinary(HOME,version,target),profile,async endpoint=>{
    await writeState(endpoint,{cookies:[{name:'invented',value:'synthetic',domain:'portal.example.invalid',path:'/',expires:Date.now()/1000+86400}],storage:[{origin:origins[0],localStorage:{fixture:'kept'},indexedDB:[]}]},origins);
    await browserCDP(endpoint,send=>send('Extensions.loadUnpacked',{path:old}));
    state=await readState(endpoint,origins);
  },{launch:enabledLaunch});
  await withBrowser(chrome.chrome,profile,endpoint=>writeState(endpoint,state,origins),{launch});
  mark(profile,{carried:{from:'chrome-for-testing',version}});
  const file=path.join(HOME,'accounts.json');atomicJSON(file,{version:1,accounts:{history:a}});
  const before=fileHashes(profile),prefs=fs.statSync(path.join(profile,'Default/Preferences')).mtimeMs;
  const manifest=path.join(current,'manifest.json'),manifestBytes=fs.readFileSync(manifest);
  fs.writeFileSync(manifest,'{}');
  try{
    const pending=await retireLegacyExtensions(file,HOME,chrome.chrome,{launch:async(bin,args,options)=>{
      const copy=args.find(arg=>arg.startsWith('--user-data-dir=')).slice('--user-data-dir='.length);assert.notEqual(copy,profile);
      return launch(bin,args,options);
    }});
    assert.equal(pending[0].code,'EXTENSION_MIGRATION_PENDING');assert.equal(pending[0].step,'Extensions.loadUnpacked');
  }finally{fs.writeFileSync(manifest,manifestBytes);}
  assert.deepEqual(fileHashes(profile),before);assert.equal(fs.statSync(path.join(profile,'Default/Preferences')).mtimeMs,prefs);
  // A worker may disappear between the controller's attachment and resume reply.
  // Exercise the real transport, including more than its internal command deadline.
  await withBrowser(chrome.chrome,profile,endpoint=>browserCDP(endpoint,async send=>{
    for(let i=0;i<80;i++){
      const {id}=await send('Extensions.loadUnpacked',{path:current});
      await new Promise(resolve=>setTimeout(resolve,(i%20)*3));
      await send('Extensions.uninstall',{id});
    }
    const end=Date.now()+10500;
    while(Date.now()<end){assert.ok((await send('Browser.getVersion')).product);await new Promise(resolve=>setTimeout(resolve,100));}
  }),{launch:enabledLaunch});
  await retireLegacyExtensions(file,HOME,chrome.chrome,{launch});
  await withBrowser(chrome.chrome,profile,async endpoint=>{
    const after=await readState(endpoint,origins);
    assert.ok(after.cookies.some(cookie=>cookie.name==='invented'&&cookie.value==='synthetic'));
    assert.equal(after.storage[0].localStorage.fixture,'kept');
    const secure=JSON.parse(fs.readFileSync(path.join(profile,'Default/Secure Preferences')));
    assert.ok(!Object.values(secure.extensions?.settings||{}).some(e=>e.path?.includes('opencli-extension')));
  },{launch});
});
