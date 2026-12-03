import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {spawn} from 'node:child_process';
import {HOME,atomicJSON,run,privateDir} from '../lib/core.mjs';
import {checksum,download,fileHashes} from '../lib/setup.mjs';
import {retireLegacyExtensions} from '../lib/legacy-control.mjs';
import {withBrowser,readState,writeState,mark,cftBinary,loginOrigins} from '../lib/carry.mjs';
import {browserCDP} from '../browser/opencli-bridge.mjs';
import {platform} from '../browser/settings.mjs';
import {discoverChrome} from './browser-dependencies.mjs';
import {account} from './support.mjs';

async function launch(binary,args,{stdio}){
  const child=spawn(binary,[...args,'--use-mock-keychain','--password-store=basic'],{stdio,detached:true});
  await new Promise((resolve,reject)=>{child.once('spawn',resolve);child.once('error',reject);});return {pid:child.pid,child};
}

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
    await assert.rejects(retireLegacyExtensions(file,HOME,chrome.chrome,{launch:async(bin,args,options)=>{
      const copy=args.find(arg=>arg.startsWith('--user-data-dir=')).slice('--user-data-dir='.length);assert.notEqual(copy,profile);
      return launch(bin,args,options);
    }}),error=>error.code==='EXTENSION_MIGRATION_FAILED'&&/history.*Extensions.loadUnpacked/.test(error.message));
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
