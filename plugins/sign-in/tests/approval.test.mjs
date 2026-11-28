import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {promptOnScreen} from '../lib/approval.mjs';

test('editable native windows use arguments, preserve returned text and never run a shell',async()=>{
  for(const platform of ['darwin','linux']) {
    let command,args;
    const result=await promptOnScreen('Setup','Project name',{platform,env:{DISPLAY:':0'},value:'signin-connector-test',accept:'Create',execute:async(c,a)=>{command=c;args=a;return {stdout:platform==='darwin'?'allowed\nmy-project\n':'my-project\n'};}});
    assert.deepEqual(result,{allowed:true,value:'my-project'});
    assert.equal(command,platform==='darwin'?'osascript':'zenity');
    assert.ok(args.includes('signin-connector-test'));assert.ok(args.includes('Create'));
    if(platform==='darwin'){assert.match(args[1],/default answer/);assert.doesNotMatch(args[1],/default button/);}
    else {assert.ok(args.includes('--entry'));assert.ok(args.includes('--entry-text'));}
  }
});
test('native Cancel, timeout and missing display never authorize an action',async()=>{
  for(const stdout of ['timeout\n','Cancel\n',''])assert.equal((await promptOnScreen('t','m',{platform:'darwin',env:{},execute:async()=>({stdout})})).allowed,false);
  for(const code of [1,5])assert.equal((await promptOnScreen('t','m',{platform:'linux',env:{DISPLAY:':0'},execute:async()=>{throw {code};}})).allowed,false);
  await assert.rejects(promptOnScreen('t','m',{platform:'darwin',env:{SIGN_IN_NO_WINDOW:'1'},execute:()=>assert.fail()}),{code:'APPROVAL_WINDOW_UNAVAILABLE'});
});
