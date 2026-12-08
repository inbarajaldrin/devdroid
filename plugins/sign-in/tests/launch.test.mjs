import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {EventEmitter} from 'node:events';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import { launchChrome } from '../browser/launch.mjs';
import { launchArgs } from '../browser/ext-bridge.mjs';
import { plainArgs } from '../lib/plain.mjs';
import {carryArgs} from '../lib/carry.mjs';
import {browserCDP} from '../browser/opencli-bridge.mjs';
import {discoverChrome} from './browser-dependencies.mjs';
import { temp } from './support.mjs';

const binary='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
function desktop(calls,manager='Aqua') {
  return {system:'darwin',uid:501,consoleUid:()=>501,start:()=> 'fixture-start',kill:()=>assert.fail('no process may be killed'),sleep:async()=>{},execute:async(bin,args)=>{
    calls.push([bin,args]);assert.equal(bin,'/bin/launchctl');
    return {stdout:args[0]==='managername'?manager:''};
  }};
}
test('desktop launches execute Chrome directly with exact arguments and pipe descriptors, never LaunchServices',async t=>{
  const dir=temp(t),calls=[],stdio=['ignore',17,17,18,19];
  const deps={...desktop(calls),spawn:(bin,args,options)=>{
    calls.push([bin,args,options]);const child=new EventEmitter();child.pid=42;child.unref=()=>{};
    queueMicrotask(()=>child.emit('spawn'));return child;
  }};
  for(const args of [plainArgs(path.join(dir,'profile space'),"https://example.test/login?q='x'&a=$b"),launchArgs({profileDir:dir,port:19341}),carryArgs(dir)]){
    assert.equal((await launchChrome(binary,args,{stdio},deps)).pid,42);
    const [actualBinary,actualArgs,options]=calls.at(-1);
    assert.equal(actualBinary,binary);assert.deepEqual(options,{detached:true,stdio});
    for(const arg of args.filter(a=>!a.startsWith('--headless')))assert.ok(actualArgs.includes(arg));
    for(const flag of ['--disable-backgrounding-occluded-windows','--disable-renderer-backgrounding','--disable-background-timer-throttling','--disable-features=CalculateNativeWinOcclusion'])assert.ok(actualArgs.includes(flag));
    assert.ok(!actualArgs.some(a=>a.startsWith('--headless')));
  }
  assert.deepEqual(calls[0],['/bin/launchctl',['print','gui/501']]);
  const count=calls.length;
  for(const override of [{consoleUid:()=>0},{consoleUid:()=>502},{execute:async()=>{throw Error('no GUI');}}])
    await assert.rejects(launchChrome(binary,[],{}, {...deps,...override}),{code:'MAC_SIGN_IN_REQUIRED'});
  assert.equal(calls.length,count,'no launch when the console belongs to another user or has no GUI');
});

test('SSH launches use a disposable GUI LaunchAgent with exact arguments and reopened FIFOs',async t=>{
  const dir=temp(t),calls=[],args=launchArgs({profileDir:path.join(dir,"profile ' & space"),port:19341});
  let plist;
  const deps={...desktop(calls,'Background'),spawn:()=>assert.fail('SSH must use the GUI security session'),execute:async(bin,argv)=>{
    calls.push([bin,argv]);assert.equal(bin,'/bin/launchctl');
    if(argv[0]==='managername')return {stdout:'Background'};
    if(argv[0]==='bootstrap'){
      assert.equal(argv[1],'gui/501');plist=argv[2];
      const text=fs.readFileSync(plist,'utf8');
      assert.match(text,/<key>AbandonProcessGroup<\/key><true\/>/);
      assert.ok(text.includes('<string>'+binary+'</string>'));
      assert.ok(text.includes('3&lt;&gt;'));
      assert.ok(text.includes('4&lt;&gt;'));
      assert.ok(text.includes('profile &apos; &amp; space'));
      assert.ok(!text.includes('/usr/bin/open')&&!text.includes('/usr/bin/arch'));
      assert.equal(fs.statSync(plist).mode&0o777,0o600);
      fs.writeFileSync(path.join(path.dirname(plist),'pid'),'42\n');
    }
    if(bin==='/bin/launchctl'&&argv[0]==='bootout')assert.match(argv[1],/^gui\/501\/dev\.devdroid\.signin\./);
    return {stdout:''};
  }};
  const execute=deps.execute;
  deps.execute=async(bin,argv)=>bin==='/bin/ps'?{stdout:binary}:execute(bin,argv);
  assert.equal((await launchChrome(binary,args,{pipe:{paths:[path.join(dir,'in'),path.join(dir,'out')]}},deps)).pid,42);
  assert.equal(fs.existsSync(path.dirname(plist)),false);
  assert.equal(calls.at(-1)[1][0],'bootout');
  await assert.rejects(launchChrome(binary,args,{},deps),{code:'DEVTOOLS_PIPE_REQUIRED'});
  for(const reused of [false,true]){
    let reads=0;const killed=[];
    await assert.rejects(launchChrome(binary,args,{pipe:{paths:[path.join(dir,'in'),path.join(dir,'out')]}},{...deps,
      execute:async(bin,argv)=>bin==='/bin/ps'?{stdout:'/bin/sh'}:execute(bin,argv),
      start:()=>++reads===1||!reused?'original-child':'another-process',kill:(...args)=>killed.push(args),
    }),{code:'CHROME_START_FAILED'});
    assert.deepEqual(killed,reused?[]:[[42,'SIGTERM']],'failure cleanup may stop only the original child');
    assert.equal(fs.existsSync(path.dirname(plist)),false);
  }
});

test('the launcher command returns while Chrome and its private pipe controller stay connected',{timeout:45000},async t=>{
  testProcesses(t);
  const dir=temp(t),chrome=discoverChrome(process.env.SIGN_IN_TEST_CHROME);assert.ok(chrome.chrome,chrome.reason);
  const source=`
    import {launchChrome} from ${JSON.stringify(new URL('../browser/launch.mjs',import.meta.url).href)};
    import {devtoolsPipe} from ${JSON.stringify(new URL('../browser/opencli-bridge.mjs',import.meta.url).href)};
    import {startCDP} from ${JSON.stringify(new URL('../browser/private-cdp.mjs',import.meta.url).href)};
    const pipe=devtoolsPipe();
    try {
      const {pid}=await launchChrome(${JSON.stringify(chrome.chrome)},${JSON.stringify([...carryArgs(path.join(dir,'profile')),'--use-mock-keychain','--password-store=basic'])},{pipe,stdio:['ignore','ignore','ignore',...pipe.stdio]});
      const endpoint=await startCDP('launcher-return',pipe,pid);
      console.log(JSON.stringify({pid,endpoint}));
    }finally{pipe.close();}
  `;
  const result=JSON.parse((await promisify(execFile)(process.execPath,['--input-type=module','-e',source],{timeout:15000})).stdout);
  const {pid,endpoint}=result;
  try {
    process.kill(pid,0);
    assert.equal(fs.statSync(endpoint).mode&0o777,0o600);
    assert.equal(fs.statSync(endpoint+'.log').mode&0o777,0o600);
    assert.equal(fs.statSync(path.dirname(endpoint)).mode&0o777,0o700);
    assert.ok((await browserCDP(endpoint,send=>send('Browser.getVersion'))).product.startsWith('Chrome/'));
  }finally{await browserCDP(endpoint,send=>send('Browser.close'));}
});
