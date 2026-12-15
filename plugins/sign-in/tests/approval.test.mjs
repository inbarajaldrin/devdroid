import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {alertContent} from '../lib/mac-alert.mjs';
import {promptOnScreen,approveOnScreen,doneOnScreen,askMessage,grantMessage} from '../lib/approval.mjs';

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
    if(platform==='darwin'){const spec=JSON.parse(args.at(-1));return {stdout:JSON.stringify({status:a.timeout?'timeout':a.tooFast||(a.ms??1600)<1500?'too-fast':a.cancel?'cancel':'accepted',choice:a.proposed?'proposed':'allowed',values:spec.fields.map((f,i)=>a.values?.[i]??a.value??f.value)})};}
    return {stdout:a.tooFast?'too-fast\n':a.cancel?'timeout\n':a.proposed?(platform==='darwin'?'proposed\n':'Use proposed\n'):platform==='darwin'?`allowed${a.value===undefined?'':'\n'+a.value}\n`:a.value===undefined?'':a.value+'\n'};
  }};
}
const windows=s=>s.calls.filter(c=>['osascript','zenity'].includes(c.bin));
test('editable native windows use arguments and require a deliberate choice for changed text',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{value:'my-project'},{}]);
    assert.deepEqual(await promptOnScreen('Setup','Project name',{...s,value:'proposal',accept:'Create'}),{allowed:true,value:'my-project'});
    const [entry,choice]=windows(s);assert.ok(JSON.stringify(entry.args).includes('proposal'));assert.ok(JSON.stringify(entry.args).includes('Create'));
    if(platform==='darwin'){assert.equal(JSON.parse(entry.args.at(-1)).fields.length,1);assert.equal(JSON.parse(choice.args.at(-1)).fields.length,0);assert.match(entry.args[1],/NSAlert/);}
    else {assert.ok(entry.args.includes('--entry-text'));assert.ok(choice.args.includes('--question'));assert.ok(choice.args.includes('--extra-button'));}
    assert.ok(choice.args.some(a=>a.includes('proposal')&&a.includes('my-project')));assert.ok(JSON.stringify(choice.args).includes('Use typed'));
  }
});
test('native Cancel, timeout and missing display never authorize an action',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{cancel:true}]);assert.equal((await promptOnScreen('t','m',{...s,value:'proposal'})).allowed,false);assert.equal(windows(s).length,1);
  }
  for(const code of [1,5]){const s=screen('linux',[{error:{code}}]);assert.equal((await promptOnScreen('t','m',s)).allowed,false);}
  await assert.rejects(promptOnScreen('t','m',{platform:'darwin',env:{SIGN_IN_NO_WINDOW:'1'},execute:()=>assert.fail()}),{code:'APPROVAL_WINDOW_UNAVAILABLE'});
});
test('editable windows wait for two idle seconds and continuous typing is bounded without opening a window',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{value:'proposal'}],[0,1000,2000]);await promptOnScreen('t','m',{...s,value:'proposal'});
    assert.equal(s.calls[0].bin,platform==='darwin'?'ioreg':'xprintidle');assert.deepEqual(s.sleeps,[250,250]);assert.equal(windows(s).length,1);
    const busy=screen(platform,[],[0]);await assert.rejects(promptOnScreen('t','m',{...busy,value:'proposal'}),{code:'APPROVAL_KEYBOARD_BUSY'});assert.equal(busy.clock.now(),600000);assert.equal(windows(busy).length,0);
  }
});
test('continued typing waits, then opens using the remaining approval budget',async()=>{
  for(const platform of ['darwin','linux']){
    const s=screen(platform,[{value:'proposal'}],[...Array(80).fill(0),2000]);
    assert.equal((await promptOnScreen('t','m',{...s,value:'proposal'})).allowed,true);
    const w=windows(s);assert.equal(w.length,1);
    assert.equal(platform==='darwin'?JSON.parse(w[0].args.at(-1)).seconds:Number(w[0].args[w[0].args.indexOf('--timeout')+1]),580);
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
    const w=windows(s);assert.equal(w.length,2);assert.ok(JSON.stringify(w[1].args).includes('proposal'));assert.ok(w[1].args.some(a=>a.includes('too quick')));assert.ok(!w[1].args.includes('stray typing'));
    if(platform==='darwin'){const startup=screen(platform,[{tooFast:true,ms:5000},{value:'proposal'}]);assert.deepEqual(await promptOnScreen('t','m',{...startup,value:'proposal'}),{allowed:true,value:'proposal'});assert.equal(windows(startup).length,2);}
    const repeated=screen(platform,[{ms:10},{ms:10},{ms:10}]);await assert.rejects(promptOnScreen('t','m',repeated),{code:'APPROVAL_TOO_FAST'});assert.equal(windows(repeated).length,3);
    // A quick no is as likely to be stray input as a quick yes: the window opens again instead of recording a decline.
    const quickNo=screen(platform,[{cancel:true,ms:10},{}]);assert.equal(await approveOnScreen('t','m',quickNo),'allow');assert.equal(windows(quickNo).length,2);
  }
});
test('choosing the proposed value restores it, and cancelling the field-less choice approves nothing',async()=>{
  for(const platform of ['darwin','linux']){
    const restore=screen(platform,[{value:'accidental overwrite'},{proposed:true}]);assert.deepEqual(await promptOnScreen('t','m',{...restore,value:'proposal'}),{allowed:true,value:'proposal'});
    const cancel=screen(platform,[{value:'accidental overwrite'},{cancel:true}]);assert.equal((await promptOnScreen('t','m',{...cancel,value:'proposal'})).allowed,false);
    const fastChoice=screen(platform,[{value:'edited'},{ms:10},{proposed:true}]);assert.deepEqual(await promptOnScreen('t','m',{...fastChoice,value:'proposal'}),{allowed:true,value:'proposal'});assert.equal(windows(fastChoice).length,3);
  }
});

test('macOS uses one labelled native field per value and restores every proposal in the field-less chooser',async()=>{
 const fields=[{label:'Application type',value:'Desktop app'},{label:'Name',value:'my app'}],s=screen('darwin',[{values:['stray type','stray name']},{proposed:true}]);
 assert.deepEqual(await promptOnScreen('Setup','Review each field',{...s,fields,accept:'Create'}),{allowed:true,value:'Desktop app | my app',fields:{'Application type':'Desktop app',Name:'my app'}});
 const [entry,choice]=windows(s).map(c=>JSON.parse(c.args.at(-1)));assert.deepEqual(entry.fields,fields);assert.deepEqual(choice.fields,[]);assert.deepEqual(choice.buttons.map(b=>b.label),['Use typed','Use proposed','Cancel']);
 const typed=screen('darwin',[{values:['Desktop app','custom | name']},{}]);const result=await promptOnScreen('Setup','Fields',{...typed,fields});assert.equal(result.fields.Name,'custom | name');
 const fast=screen('darwin',[{values:['stray','stray'],ms:1},{}]);await promptOnScreen('Setup','Fields',{...fast,fields});assert.deepEqual(JSON.parse(windows(fast)[1].args.at(-1)).fields,fields);
});
test('macOS distinguishes timeout from Cancel, including the edited-value chooser',async()=>{
 for(const stage of ['entry','choice']){const s=screen('darwin',stage==='entry'?[{timeout:true}]:[{value:'edited'},{timeout:true}]);assert.deepEqual(await promptOnScreen('t','m',{...s,value:'proposal'}),{allowed:false,timeout:true});}
 assert.deepEqual(await promptOnScreen('t','m',screen('darwin',[{cancel:true}])) ,{allowed:false});
});
test('ask, grant, Done and watch-only macOS alerts keep their button semantics and distinct timeouts',async()=>{
 for(const message of [askMessage({name:'example',why:'Save the draft'}),grantMessage({name:'example',site:'example',action:'fill',resource:'https://example.invalid/terms'})]){
  const s=screen('darwin',[{}]);assert.equal(await approveOnScreen('Review',message,s),'allow');assert.deepEqual(JSON.parse(windows(s)[0].args.at(-1)).buttons.map(b=>b.label),['Allow',"Don't allow"]);
 }
 assert.equal(await approveOnScreen('t','m',screen('darwin',[{timeout:true}])),'no-answer');assert.equal(await approveOnScreen('t','m',screen('darwin',[{cancel:true}])),'no');
 assert.equal(await doneOnScreen('t','m',screen('darwin',[{}])),'done');assert.equal(await doneOnScreen('t','m',screen('darwin',[{timeout:true}])),'no-answer');assert.equal(await doneOnScreen('t','m',screen('darwin',[{cancel:true}])),'cancel');
 const watch=screen('darwin',[{cancel:true}]);assert.equal(await doneOnScreen('t','m',{...watch,watching:true}),'cancel');assert.deepEqual(JSON.parse(windows(watch)[0].args.at(-1)).buttons,[{id:'cancel',label:'Cancel'}]);
 assert.equal(await doneOnScreen('t','m',{...screen('darwin',[{timeout:true}]),watching:true}),'no-answer');
 const signal=AbortSignal.abort();assert.equal(await doneOnScreen('t','m',{...screen('darwin',[{error:Error('aborted')}]),signal,watching:true}),'finished');
});
test('native windows open centered, or Done at the side, as panels that never take keyboard focus',{skip:process.platform!=='darwin'},async()=>{
 const {MAC_ALERT}=await import('../lib/mac-alert.mjs'),{execFileSync}=await import('node:child_process');
 const regular=screen('darwin',[{}]);await promptOnScreen('Review','Question',regular);
 assert.equal(JSON.parse(windows(regular)[0].args.at(-1)).placement,'center');
 const done=screen('darwin',[{}]);await doneOnScreen('Sign in','Sign in in Chrome, then click Done here',{...done,placement:'side',bounds:{x:10,y:25,width:800,height:600}});
 const spec=JSON.parse(windows(done)[0].args.at(-1));assert.equal(spec.placement,'side');assert.equal(spec.seconds,1200);
 const prefix=MAC_ALERT.slice(0,MAC_ALERT.indexOf('  -- Present the window only after construction.'));
 for(const placement of [undefined,'center','side']){
  const source=prefix+`  set {{wx, wy}, {ww, wh}} to displayWindow's frame()
  set {{sx, sy}, {sw, sh}} to displayWindow's screen()'s visibleFrame()
  return {((displayWindow's styleMask()) div (current application's NSWindowStyleMaskNonactivatingPanel as integer)) mod 2 = 1, displayWindow's isVisible(), displayWindow's isKeyWindow(), wx, wy, ww, wh, sx, sy, sw, sh} as list
end run`;
  const result=execFileSync('/usr/bin/osascript',['-e',source,'Sign in','Message',JSON.stringify({...spec,placement,bounds:placement==='side'?spec.bounds:undefined})],{encoding:'utf8',timeout:10000}).trim().split(', ').map(v=>v==='true'?true:v==='false'?false:Number(v));
  assert.equal(result[0],true);assert.equal(result[1],false);assert.equal(result[2],false);
  const [,,,x,y,w,h,sx,sy,sw,sh]=result;
  if(placement==='side'){assert.equal(x,sx+16);assert.equal(y,sy+sh-h-16);}else assert.ok(Math.abs(x+w/2-(sx+sw/2))<=1);
 }
 const panelPath=MAC_ALERT.slice(MAC_ALERT.indexOf('on runPanel('),MAC_ALERT.indexOf('end runPanel'));
 assert.doesNotMatch(panelPath,/activateIgnoringOtherApps|makeKey|runModal/);
});
test('every macOS form compiles as AppleScript without showing a window',{skip:process.platform!=='darwin'},async t=>{
 const {execFileSync}=await import('node:child_process'),fs=await import('node:fs'),path=await import('node:path'),{temp}=await import('./support.mjs'),dir=temp(t),scripts=[];
 for(const form of ['ask','grant','done','watch','fieldless','entry','fields','chooser']){
  const s=screen('darwin',form==='chooser'?[{value:'edited'},{proposed:true}]:form==='watch'?[{cancel:true}]:[{}]);
  if(['ask','grant'].includes(form))await approveOnScreen('Test','Links: https://example.invalid/terms',s);
  else if(['done','watch'].includes(form))await doneOnScreen('Test','Message',{...s,watching:form==='watch'});
  else await promptOnScreen('Test','Message',{...s,...(['entry','chooser'].includes(form)?{value:'proposal'}:form==='fields'?{fields:[{label:'One',value:'first'},{label:'Two',value:'second'}]}:{})});
  scripts.push(...windows(s).map(c=>c.args[1]));
 }
 for(const [i,script]of scripts.entries()){const source=path.join(dir,i+'.applescript');fs.writeFileSync(source,script);execFileSync('/usr/bin/osacompile',['-o',path.join(dir,i+'.scpt'),source]);assert.match(script,/NSLinkAttributeName/);assert.match(script,/NSFloatingWindowLevel/);assert.match(script,/doc.text/);assert.doesNotMatch(script,/display dialog/);}
});

test('native failures and malformed replies refuse instead of becoming Cancel',async()=>{
 for(const execute of [async()=>{throw {code:1,stderr:'native runtime failed'};},async()=>({stdout:'not JSON'}),async()=>({stdout:JSON.stringify({status:'accepted',choice:'forged',values:[]})})])await assert.rejects(promptOnScreen('t','m',{platform:'darwin',env:{},execute}),{code:'APPROVAL_WINDOW_FAILED'});
});

test('the native accessory constructs with links and fields without displaying a window',{skip:process.platform!=='darwin'},async()=>{
 const {MAC_ALERT}=await import('../lib/mac-alert.mjs'),{execFileSync}=await import('node:child_process');
 const end=MAC_ALERT.indexOf("  -- Present the window only after construction.");assert.ok(end>0);
 const source=MAC_ALERT.slice(0,end)+"  return alert's |window|()'s isVisible() as boolean\nend run";
 assert.doesNotMatch(source,/activateIgnoringOtherApps|runModal\(\)/);
 const spec={fields:[{label:'Application type',value:'Desktop app'},{label:'Name',value:'my app'}],buttons:[{id:'allowed',label:'Create'},{id:'cancel',label:'Cancel'}],seconds:600,deliberate:true};
 assert.equal(execFileSync('/usr/bin/osascript',['-e',source,'Test','Reading link\nhttps://example.invalid/policy',JSON.stringify({...spec,...alertContent('Reading link\nhttps://example.invalid/policy')})],{encoding:'utf8',timeout:10000}).trim(),'false');
});

test('native reply encoding preserves values and distinguishes every outcome without displaying a window',{skip:process.platform!=='darwin'},async()=>{
 const {MAC_ALERT}=await import('../lib/mac-alert.mjs'),{execFileSync}=await import('node:child_process');
 const prefix=MAC_ALERT.slice(0,MAC_ALERT.indexOf("  -- Present the window only after construction."));
 const spec={fields:[{label:'Name',value:'quoted "value" | text'}],buttons:[{id:'allowed',label:'Allow'},{id:'proposed',label:'Use proposed'},{id:'cancel',label:'Cancel'}],seconds:600,deliberate:true};
 for(const [answer,age,expired,status,choice]of [[1000,2,false,'accepted','allowed'],[1001,2,false,'accepted','proposed'],[1002,2,false,'cancel'],[1000,0,false,'too-fast'],[1002,0,false,'too-fast'],[-1001,2,true,'timeout']]){
  const source=prefix+`  return my replyFor(${answer}, buttons, fields, (current application's NSDate's timeIntervalSinceReferenceDate()) - ${age}, spec, ${expired})\nend run`;
  assert.doesNotMatch(source,/activateIgnoringOtherApps|runModal\(\)/);
  const reply=JSON.parse(execFileSync('/usr/bin/osascript',['-e',source,'Test','Text',JSON.stringify({...spec,...alertContent('Reading link\nhttps://example.invalid/policy')})],{encoding:'utf8',timeout:10000}));assert.equal(reply.status,status);if(choice){assert.equal(reply.choice,choice);assert.deepEqual(reply.values,[spec.fields[0].value]);}else assert.deepEqual(reply.values,[]);
 }
});

test('native content keeps the question separate and replaces URL pairs with friendly labels using UTF-16 ranges',()=>{
 const message='Create this client?\r\n\r\nAccount: owner@example.invalid\r\n\r\n📄 Read the policy\r\nhttps://example.invalid/policy\r\n\r\nhttps://example.invalid/unlabelled';
 const content=alertContent(message);assert.equal(content.question,'Create this client?');assert.equal(content.body,'Account: owner@example.invalid\n\n📄 Read the policy\n\nhttps://example.invalid/unlabelled');assert.deepEqual(content.links,[{url:'https://example.invalid/policy',start:content.body.indexOf('📄'),length:'📄 Read the policy'.length}]);
 assert.deepEqual(alertContent('Confirm?'),{question:'Confirm?',body:'',links:[]});
});
test('the native alert uses native question text, friendly and email links, small body type and a default blue action without showing a window',{skip:process.platform!=='darwin'},async()=>{
 const {MAC_ALERT}=await import('../lib/mac-alert.mjs'),{execFileSync}=await import('node:child_process');
 const message='Create a Desktop client?\n\nAccount: owner@example.invalid\n\nRead the policy\nhttps://example.invalid/policy',content=alertContent(message);
 const prefix=MAC_ALERT.slice(0,MAC_ALERT.indexOf("  -- Present the window only after construction."));
 const source=prefix+`  set checks to current application's NSMutableDictionary's dictionary()
  checks's setObject:(alert's informativeText()) forKey:"question"
  checks's setObject:(attributed's |string|()) forKey:"body"
  set emailURL to attributed's attribute:(current application's NSLinkAttributeName) atIndex:${content.body.indexOf('owner@')} effectiveRange:(missing value)
  checks's setObject:(emailURL's absoluteString()) forKey:"email"
  set policyURL to attributed's attribute:(current application's NSLinkAttributeName) atIndex:${content.links[0].start} effectiveRange:(missing value)
  checks's setObject:(policyURL's absoluteString()) forKey:"policy"
  set firstButton to alert's buttons()'s objectAtIndex:0
  checks's setObject:(firstButton's keyEquivalent()) forKey:"defaultKey"
  checks's setObject:(bodyFont's pointSize()) forKey:"fontSize"
  checks's setObject:(textView's textContainer()'s lineFragmentPadding()) forKey:"padding"
  checks's setObject:(alert's |window|()'s isVisible()) forKey:"visible"
  set jsonBytes to current application's NSJSONSerialization's dataWithJSONObject:checks options:0 |error|:(missing value)
  return (current application's NSString's alloc()'s initWithData:jsonBytes encoding:(current application's NSUTF8StringEncoding)) as text
end run`;
 assert.doesNotMatch(source,/activateIgnoringOtherApps|runModal\(\)/);
 const spec={...content,fields:[],buttons:[{id:'allowed',label:'Done'},{id:'cancel',label:'Cancel'}],seconds:600,deliberate:true};
 const rendered=JSON.parse(execFileSync('/usr/bin/osascript',['-e',source,'Sign-in',message,JSON.stringify(spec)],{encoding:'utf8',timeout:10000}));
 assert.equal(rendered.question,content.question);assert.equal(rendered.body,content.body);assert.equal(rendered.email,'mailto:owner@example.invalid');assert.equal(rendered.policy,'https://example.invalid/policy');assert.equal(rendered.defaultKey,'\r');assert.equal(rendered.padding,0);assert.equal(rendered.visible,false);assert.ok(rendered.fontSize<13);
});
