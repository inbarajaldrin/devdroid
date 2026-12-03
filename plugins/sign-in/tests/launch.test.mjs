import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { launchChrome } from '../browser/launch.mjs';
import { launchArgs } from '../browser/ext-bridge.mjs';
import { plainArgs } from '../lib/plain.mjs';
import { temp } from './support.mjs';

test('macOS launches in the desktop session with exact profile, arguments and DevTools pipes, refusing a missing desktop',async t=>{
  const dir=temp(t),binary='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
  let shell=true;
  const calls=[],deps={system:'darwin',uid:501,consoleUid:()=>501,sleep:async()=>{},spawn:()=>assert.fail('no direct Chrome spawn'),execute:async(bin,args)=>{
    calls.push([bin,args]);
    if(bin==='/usr/bin/open'){
      assert.deepEqual(args.slice(0,3),['-n','-g','-a']);
      const script=fs.readFileSync(path.join(args[3],'Contents/MacOS/launch'),'utf8');
      assert.match(script,/exec \/usr\/bin\/arch -(arm64|x86_64) "\$@"/);
      assert.ok(fs.readFileSync(path.join(args[3],'Contents/Info.plist'),'utf8').includes('LSUIElement'));
      if(args.includes('--remote-debugging-pipe'))assert.ok(script.includes("3<>'/tmp/pipe in' 4<>'/tmp/pipe out'"));
    }
    if(bin==='/bin/ps'&&shell){shell=false;return {stdout:'/bin/sh'};}
    return {stdout:bin==='/bin/ps'?binary:''};
  }};
  for(const args of [plainArgs(path.join(dir,'profile space'),"https://example.test/login?q='x'&a=$b"),launchArgs({profileDir:path.join(dir,'profile space'),port:19341})]){
    const result=await launchChrome(binary,args,{pid:async()=>42,pipe:args.includes('--remote-debugging-pipe')?{paths:['/tmp/pipe in','/tmp/pipe out']}:undefined},deps);
    assert.equal(result.pid,42);
    const opened=calls.findLast(c=>c[0]==='/usr/bin/open')[1];
    assert.deepEqual(opened.slice(4),['--args',binary,...args]);
    assert.equal(fs.existsSync(opened[3]),false);
  }
  assert.deepEqual(calls[0],['/bin/launchctl',['print','gui/501']]);
  const count=calls.length;
  await assert.rejects(launchChrome(binary,[],{}, {...deps,consoleUid:()=>0}),{code:'MAC_SIGN_IN_REQUIRED'});
  await assert.rejects(launchChrome(binary,[],{}, {...deps,consoleUid:()=>502}),{code:'MAC_SIGN_IN_REQUIRED'});
  await assert.rejects(launchChrome(binary,[],{}, {...deps,execute:async()=>{throw Error('no GUI');}}),{code:'MAC_SIGN_IN_REQUIRED'});
  assert.equal(calls.length,count);
});
