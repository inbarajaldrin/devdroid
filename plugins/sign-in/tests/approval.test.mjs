import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {promptOnScreen} from '../lib/approval.mjs';

function screen(platform,answers=[],idle=[2000]){
  let time=0;const calls=[],sleeps=[];
  return {calls,sleeps,platform,env:{DISPLAY:':test'},clock:{now:()=>time,sleep:async ms=>{time+=ms;sleeps.push(ms);}},execute:async(bin,args,options)=>{
    calls.push({bin,args,options});
    if(['ioreg','xprintidle'].includes(bin)){
      const v=idle.length>1?idle.shift():idle[0];if(v instanceof Error)throw v;
      return {stdout:platform==='darwin'?`"HIDIdleTime" = ${v*1e6}`:String(v)};
    }
    const a=answers.shift()||{value:'proposal'};time+=a.ms??1600;
    if(a.proposed&&platform==='linux')throw {code:1,stdout:'Use proposed\n'};if(a.error)throw a.error;if(a.cancel&&platform==='linux')throw {code:1};
    return {stdout:a.tooFast?'too-fast\n':a.cancel?'timeout\n':a.proposed?(platform==='darwin'?'proposed\n':'Use proposed\n'):platform==='darwin'?`allowed${a.value===undefined?'':'\n'+a.value}\n`:a.value===undefined?'':a.value+'\n'};
  }};
}
const windows=s=>s.calls.filter(c=>['osascript','zenity'].includes(c.bin));
test('editable native windows use arguments and require a deliberate choice for changed text',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{value:'my-project'},{}]);
    assert.deepEqual(await promptOnScreen('Setup','Project name',{...s,value:'proposal',accept:'Create'}),{allowed:true,value:'my-project'});
    const [entry,choice]=windows(s);assert.ok(entry.args.includes('proposal'));assert.ok(entry.args.includes('Create'));
    if(platform==='darwin'){assert.match(entry.args[1],/default answer/);assert.doesNotMatch(entry.args[1],/default button/);assert.doesNotMatch(choice.args[1],/default answer/);}
    else {assert.ok(entry.args.includes('--entry-text'));assert.ok(choice.args.includes('--question'));assert.ok(choice.args.includes('--extra-button'));}
    assert.ok(choice.args.some(a=>a.includes('proposal')&&a.includes('my-project')));assert.ok(choice.args.includes('Use typed'));
  }
});
test('native Cancel, timeout and missing display never authorize an action',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{cancel:true,ms:1}]);assert.equal((await promptOnScreen('t','m',{...s,value:'proposal'})).allowed,false);assert.equal(windows(s).length,1);
  }
  for(const code of [1,5]){const s=screen('linux',[{error:{code}}]);assert.equal((await promptOnScreen('t','m',s)).allowed,false);}
  await assert.rejects(promptOnScreen('t','m',{platform:'darwin',env:{SIGN_IN_NO_WINDOW:'1'},execute:()=>assert.fail()}),{code:'APPROVAL_WINDOW_UNAVAILABLE'});
});
test('editable windows wait for two idle seconds and continuous typing is bounded without opening a window',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{value:'proposal'}],[0,1000,2000]);await promptOnScreen('t','m',{...s,value:'proposal'});
    assert.equal(s.calls[0].bin,platform==='darwin'?'ioreg':'xprintidle');assert.deepEqual(s.sleeps,[250,250]);assert.equal(windows(s).length,1);
    const busy=screen(platform,[],[0]);await assert.rejects(promptOnScreen('t','m',{...busy,value:'proposal'}),{code:'APPROVAL_KEYBOARD_BUSY'});assert.equal(busy.clock.now(),15000);assert.equal(windows(busy).length,0);
  }
});
test('Linux without xprintidle shows the window, and field-less questions never query idle time',async()=>{
  const missing=screen('linux',[{value:'proposal'}],[Object.assign(new Error('missing'),{code:'ENOENT'})]);await promptOnScreen('t','m',{...missing,value:'proposal'});assert.equal(missing.sleeps.length,0);assert.equal(windows(missing).length,1);
  for(const platform of ['darwin','linux']){const s=screen(platform,[{}]);await promptOnScreen('t','m',s);assert.equal(s.calls.length,1);}
  const bad=screen('darwin',[],[NaN]);await assert.rejects(promptOnScreen('t','m',{...bad,value:'proposal'}),{code:'APPROVAL_IDLE_UNAVAILABLE'});assert.equal(windows(bad).length,0);
});
test('a fast answer restores the proposal and re-asks, without accepting the stray text',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{value:'stray typing',ms:25},{value:'proposal'}]);assert.deepEqual(await promptOnScreen('t','m',{...s,value:'proposal'}),{allowed:true,value:'proposal'});
    const w=windows(s);assert.equal(w.length,2);assert.ok(w[1].args.includes('proposal'));assert.ok(w[1].args.some(a=>a.includes('too quick')));assert.ok(!w[1].args.includes('stray typing'));
    if(platform==='darwin'){const startup=screen(platform,[{tooFast:true,ms:5000},{value:'proposal'}]);assert.deepEqual(await promptOnScreen('t','m',{...startup,value:'proposal'}),{allowed:true,value:'proposal'});assert.equal(windows(startup).length,2);}
    const repeated=screen(platform,[{ms:10},{ms:10},{ms:10}]);await assert.rejects(promptOnScreen('t','m',repeated),{code:'APPROVAL_TOO_FAST'});assert.equal(windows(repeated).length,3);
  }
});
test('choosing the proposed value restores it, and cancelling the field-less choice approves nothing',async()=>{
  for(const platform of ['darwin','linux']){
    const restore=screen(platform,[{value:'accidental overwrite'},{proposed:true}]);assert.deepEqual(await promptOnScreen('t','m',{...restore,value:'proposal'}),{allowed:true,value:'proposal'});
    const cancel=screen(platform,[{value:'accidental overwrite'},{cancel:true}]);assert.equal((await promptOnScreen('t','m',{...cancel,value:'proposal'})).allowed,false);
    const fastChoice=screen(platform,[{value:'edited'},{ms:10},{proposed:true}]);assert.deepEqual(await promptOnScreen('t','m',{...fastChoice,value:'proposal'}),{allowed:true,value:'proposal'});assert.equal(windows(fastChoice).length,3);
  }
});
