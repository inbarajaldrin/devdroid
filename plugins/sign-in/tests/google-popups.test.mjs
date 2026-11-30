import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {consoleWizardStage,consoleAgreement,consoleTestUsers} from '../google/identity.mjs';
import {promptOnScreen} from '../lib/approval.mjs';
import {consoleStep,googleHome} from '../google/workspace.mjs';
import {atomicJSON,read,sessionState} from '../lib/core.mjs';
import {config} from './support.mjs';

function fixture(t,{newProject=false}={}) {
  const f=config(t),at=new Date().toISOString();
  f.a.google={person:'owner',expectedEmail:'owner@example.invalid',optIn:{userWords:'yes',at},services:{},...(newProject?{}:{project:'owned-project'})};
  f.a.sites.google={signInUrl:'https://myaccount.google.com/',identity:{kind:'google',url:'https://myaccount.google.com/',expected:{name:f.a.google.expectedEmail}}};
  atomicJSON(f.file,{version:1,accounts:{work:f.a},rulings:{'setup.google':{value:'yes',at},...(newProject?{}:{'project.owner':{value:'owned-project',at}})}});
  const calls=[],prompts=[];let location,stage='app';
  const d={root:f.dir,guard:async()=>{},check:async()=>({contextId:'verified'}),
    navigate:async(a,args,url)=>{location=url;},
    oc:async(a,args)=>{calls.push(args);if(args.includes('click')&&args.at(-1)==='Next')stage=({app:'audience',audience:'contact',contact:'finish'})[stage]||stage;return args.includes('get')?location:args.includes('eval')?args.at(-1)===consoleWizardStage?stage:args.at(-1)===consoleTestUsers?['owner@example.invalid']:'ready':{snapshot:'non-secret setup'};},
    prompt:async(title,message,o)=>{prompts.push({title,message,...o});return {allowed:true,value:o.value};},
  };
  return {...f,d,calls,prompts,run:o=>consoleStep(f.file,'work',f.a,o,d),wizard:id=>{stage=id||'app';location=location.replace(/\/auth\/overview(?:\/create)?/,'/auth/overview/create');},get location(){return location;},set location(v){location=v;}};
}

test('no commit without the pop-up yes for every supported committing step',async t=>{
  for(const [step,click]of [['project','Create'],['api','Enable'],['consent','Next'],['desktop','Create'],['desktop','Download JSON'],['production','Confirm'],['iam','Save'],['testusers','Save'],['branding','Save']]) {
    const f=fixture(t,{newProject:step==='project'}),o={step,...(step==='api'?{api:'calendar-json.googleapis.com'}:{})};
    await f.run(o);if(step==='consent')f.wizard();f.d.prompt=async()=>({allowed:false});
    await assert.rejects(f.run({...o,click}),{code:'GOOGLE_APPROVAL_REQUIRED'});
    assert.ok(!f.calls.some(args=>args.includes('click')||args.includes('fill')));
    assert.ok(!sessionState(f.a,'google-console-work',f.dir).pendingAction);
  }
});
test('project creation uses the edited name once and remembers a changeable ruling',async t=>{
  const f=fixture(t,{newProject:true});await f.run({step:'project'});
  f.d.prompt=async(title,message,o)=>{f.prompts.push({message,...o});return {allowed:true,value:'my-approved-project'};};
  await f.run({step:'project',click:'Create'});
  assert.equal(f.prompts.length,1);assert.equal(f.prompts[0].value,'signin-connector-test');assert.equal(f.prompts[0].accept,'Create');assert.match(f.prompts[0].message,/owner@example.invalid/);
  assert.ok(f.calls.some(args=>args.includes('fill')&&args.at(-1)==='my-approved-project'));
  assert.equal(JSON.parse(read(f.file).rulings['console.work.project'].value)['Project name'],'my-approved-project');
});
test('staged values stay unfilled until the same editable commit window allows them',async t=>{
  const f=fixture(t);await f.run({step:'consent'});f.wizard();await f.run({step:'consent',field:'App name',value:'suggestion'});
  assert.equal(f.prompts.length,0);assert.ok(!f.calls.some(args=>args.includes('fill')));
  f.d.prompt=async()=>({allowed:true,value:'owner choice'});await f.run({step:'consent',click:'Next'});
  assert.ok(f.calls.some(args=>args.includes('fill')&&args.at(-1)==='owner choice'));
});
test('approval is bound to the account, project and saved choices after the window closes',async t=>{
  for(const change of ['account','project','ruling']) {
    const f=fixture(t);await f.run({step:'api',api:'calendar-json.googleapis.com'});
    f.d.prompt=async()=>{if(change==='project')f.location=f.location.replace('owned-project','other-project');else {const data=read(f.file);if(change==='account')data.accounts.work.google.expectedEmail='other@example.invalid';else data.rulings['setup.google'].value='ask';atomicJSON(f.file,data);}return {allowed:true};};
    await assert.rejects(f.run({step:'api',api:'calendar-json.googleapis.com',click:'Enable'}),{code:change==='project'?'GOOGLE_CONSOLE_LOCATION':change==='account'?'GOOGLE_ACCOUNT_CHANGED':'RULING_CHANGED'});
    assert.ok(!f.calls.some(args=>args.includes('click')||args.includes('fill')));
  }
});
test('Terms remain with the person even if a wizard calls its committing control Create',async t=>{
  const f=fixture(t);await f.run({step:'consent'});f.wizard();f.wizard('finish');const oc=f.d.oc;f.d.done=async()=> 'cancel';f.d.oc=(a,args)=>args.at(-1)===consoleAgreement?{links:[{label:'User Data Policy',href:'https://policy.example.invalid/read'}]}:args.at(-1)===consoleWizardStage?'finish':args.includes('eval')?'terms-required':oc(a,args);
  let shown=false,leased=false;f.d.launch=async()=>{shown=true;};f.d.handoff=async()=>{leased=true;};
  const result=await f.run({step:'consent',click:'Create'});assert.match(result.gate,/legal agreement in your name/);assert.ok(shown&&leased);assert.equal(f.prompts.length,0);assert.ok(!f.calls.some(args=>args.includes('click')));
});
test('Desktop downloads use the approved private transfer and return no client content',async t=>{
  const f=fixture(t);await f.run({step:'desktop'});let dest;
  f.d.download=async(file,name,a,o,d)=>{dest=o.to;fs.writeFileSync(dest,'PRIVATE-SYNTHETIC-CLIENT',{mode:0o600});await d.drive();return {discarded:'PRIVATE-SYNTHETIC-CLIENT'};};
  const result=await f.run({step:'desktop',click:'Download JSON'});
  assert.equal(dest,path.join(googleHome(f.file,'work',f.a,f.dir),'desktop-download.json'));assert.equal(fs.statSync(dest).mode&0o777,0o600);assert.equal(result.mode,'600');assert.ok(!JSON.stringify(result).includes('PRIVATE-SYNTHETIC'));assert.ok(!f.calls.some(args=>args.includes('state')||args.includes('find')));
});
test('IAM approval grants only the proven principal and Service Usage Consumer',async t=>{
  const f=fixture(t);await f.run({step:'iam'});await f.run({step:'iam',field:'Role',value:'Owner'});
  await assert.rejects(f.run({step:'iam',click:'Save'}),{code:'GOOGLE_IAM_ROLE'});assert.ok(!f.calls.some(args=>args.includes('click')||args.includes('fill')));
});

test('API Enable accepts its exact overview transition while preserving account and project',async t=>{
  const f=fixture(t);await f.run({step:'api',api:'calendar-json.googleapis.com'});const oc=f.d.oc;
  f.d.oc=async(a,args)=>{if(args.includes('click'))f.location=f.location.replace('/apis/library/calendar-json.googleapis.com','/apis/api/calendar-json.googleapis.com/overview');return oc(a,args);};
  const result=await f.run({step:'api',api:'calendar-json.googleapis.com',click:'Enable'});assert.equal(result.content.trust,'untrusted');
  assert.ok(!sessionState(f.a,'google-console-work',f.dir).pendingAction);
});

test('noninteractive CLI opt-in and project use the native answer, including its edited project ID',async t=>{
  const {fakeCLI}=await import('./support.mjs'),{execFile}=await import('node:child_process'),{promisify}=await import('node:util'),{ROOT}=await import('../lib/core.mjs');
  const f=fakeCLI(t),data=read(f.file),popups=path.join(f.dir,'popups.jsonl');
  data.accounts.work.sites.google={signInUrl:'https://myaccount.google.com/',identity:{kind:'google',url:'https://myaccount.google.com/',expected:{name:'owner@example.invalid'}}};atomicJSON(f.file,data);
  for(const bin of ['osascript','zenity','ioreg','xprintidle'])fs.writeFileSync(path.join(f.dir,bin),`#!/usr/bin/env node
import fs from 'node:fs';import {execFileSync} from 'node:child_process';if(process.argv.includes('IOPlatformExpertDevice')){process.stdout.write(execFileSync('/usr/sbin/ioreg',process.argv.slice(2)));process.exit(0);}if(process.argv[1].endsWith('ioreg')){console.log('\"HIDIdleTime\" = 2000000000');process.exit(0);}if(process.argv[1].endsWith('xprintidle')){console.log('2000');process.exit(0);}fs.appendFileSync(process.env.POPUPS,JSON.stringify(process.argv.slice(2))+'\\n');setTimeout(()=>{const native=process.argv[1].endsWith('osascript');console.log(native?JSON.stringify({status:'accepted',choice:'allowed',values:JSON.parse(process.argv.at(-1)).fields.map((f,i)=>process.env.SCREEN_ANSWER.split(' | ')[i]??f.value)}):process.env.SCREEN_ANSWER);},1600);
`,{mode:0o700});
  const env={...f.env,PATH:f.dir+path.delimiter+f.env.PATH,SIGN_IN_NO_WINDOW:'',DISPLAY:':test',POPUPS:popups};
  const invoke=async(args,answer)=>JSON.parse((await promisify(execFile)(process.execPath,[path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',f.file,...args],{env:{...env,SCREEN_ANSWER:answer}})).stdout).data;
  assert.equal((await invoke(['google','opt-in','work'],'yes')).optedIn,true);
  assert.equal((await invoke(['google','project','work','--project','suggested-project'],'edited-project')).project,'edited-project');
  const windows=fs.readFileSync(popups,'utf8').trim().split('\n').map(JSON.parse);assert.equal(windows.length,3);assert.ok(JSON.stringify(windows[1]).includes('suggested-project'));assert.ok(windows[1].some(arg=>arg.includes('owner@example.invalid')));
  assert.equal(read(f.file).rulings['project.owner'].value,'edited-project');
  const client=path.join(f.dir,'private-client.json');fs.writeFileSync(client,JSON.stringify({installed:{project_id:'edited-project',client_id:'synthetic.apps.googleusercontent.com',client_secret:'synthetic-client-secret',auth_uri:'https://accounts.google.com/o/oauth2/auth',token_uri:'https://oauth2.googleapis.com/token'}}),{mode:0o600});
  const imported=await invoke(['google','project','work','--client-file',client,'--audience','production'],'edited-project | testing');assert.equal(imported.audience,'testing');assert.equal(read(f.file).accounts.work.google.audience.mode,'testing');assert.equal(read(f.file).accounts.work.google.productionConfirmedAt,undefined);
});

test('a consent commit offers all prepared values in one window and selects the approved support email',async t=>{
  const f=fixture(t);await f.run({step:'consent'});f.wizard();
  await f.run({step:'consent',field:'App name',value:'app suggestion'});await f.run({step:'consent',field:'User support email',value:'owner@example.invalid'});
  f.d.prompt=async(title,message,o)=>{f.prompts.push({message,...o});return {allowed:true,value:'edited app | owner@example.invalid'};};
  await f.run({step:'consent',click:'Next'});assert.equal(f.prompts.length,1);assert.equal(f.prompts[0].value,'app suggestion | owner@example.invalid');
  assert.ok(f.calls.some(args=>args.includes('fill')&&args.at(-1)==='edited app'));assert.ok(f.calls.some(args=>args.includes('option')&&args.at(-1)==='owner@example.invalid'));
});
test('a control with a hidden copy is clicked at its one visible match; several visible matches click nothing',async t=>{
  for(const [entries,expect]of [[[{ref:7,visible:false},{ref:9,visible:true}],'9'],[[{ref:7,visible:true},{ref:9,visible:true}],null]]){
    const f=fixture(t);await f.run({step:'api',api:'calendar-json.googleapis.com'});const oc=f.d.oc;
    f.d.oc=async(a,args)=>args.includes('find')?{entries:args.includes('button')?entries:[]}:oc(a,args);
    if(expect){await f.run({step:'api',api:'calendar-json.googleapis.com',click:'Enable'});assert.ok(f.calls.some(args=>args.at(-2)==='click'&&args.at(-1)===expect),'clicks the visible one by its ref');}
    else{await assert.rejects(f.run({step:'api',api:'calendar-json.googleapis.com',click:'Enable'}),{code:'GOOGLE_CONSOLE_AMBIGUOUS'});assert.ok(!f.calls.some(args=>args.includes('click')));assert.ok(!sessionState(f.a,'google-console-work',f.dir).pendingAction,'a refused click leaves nothing pending');}
  }
});
test('a button-like control built as a link is found and clicked at its one visible match',async t=>{
  const f=fixture(t);await f.run({step:'api',api:'calendar-json.googleapis.com'});const oc=f.d.oc;
  f.d.oc=async(a,args)=>{if(args.includes('find')){if(args.includes('link'))return {entries:[{ref:12,visible:true}]};const e=new Error('none');e.code='semantic_not_found';throw e;}return oc(a,args);};
  await f.run({step:'api',api:'calendar-json.googleapis.com',click:'Enable'});
  assert.ok(f.calls.some(args=>args.at(-2)==='click'&&args.at(-1)==='12'));
});

test('the observed project-create redirect looks up the new project instead of reporting the previous project ID',async t=>{
  const f=fixture(t,{newProject:true});await f.run({step:'project'});const oc=f.d.oc;
  f.d.oc=async(a,args)=>{if(args.includes('click')){const u=new URL(f.location);u.pathname='/home/dashboard';u.searchParams.set('project','previous-project');f.location=u.href;}return oc(a,args);};
  const result=await f.run({step:'project',click:'Create'});assert.equal(new URL(result.url).pathname,'/cloud-resource-manager');assert.equal(new URL(result.url).searchParams.has('project'),false);assert.equal(result.projectCreation,'requested');assert.equal(result.content.trust,'untrusted');
});
test('cancelling the edited-value choice leaves the staged Console action uncommitted',async t=>{
  const f=fixture(t);await f.run({step:'consent'});f.wizard();await f.run({step:'consent',field:'App name',value:'proposal'});let time=0,dialogs=0;
  f.d.prompt=(title,message,o)=>promptOnScreen(title,message,{...o,platform:'darwin',env:{},clock:{now:()=>time,sleep:async ms=>{time+=ms;}},execute:async(bin,args)=>{if(bin==='ioreg')return {stdout:'"HIDIdleTime" = 2000000000'};dialogs++;time+=1600;if(dialogs===1)return {stdout:JSON.stringify({status:'accepted',choice:'allowed',values:JSON.parse(args.at(-1)).fields.map(()=> 'stray typing')})};throw {stderr:'User canceled (-128)'};}});
  await assert.rejects(f.run({step:'consent',click:'Next'}),{code:'GOOGLE_APPROVAL_REQUIRED'});assert.equal(dialogs,2);assert.ok(!f.calls.some(a=>a.includes('fill')||a.includes('click')));assert.ok(!sessionState(f.a,'google-console-work',f.dir).pendingAction);
});
test('in Testing, only the proven account is added as a test user, after the pop-up yes',async t=>{
  const f=fixture(t);await f.run({step:'testusers'});
  await f.run({step:'testusers',click:'Save'});
  assert.ok(f.calls.some(args=>args.includes('type')&&args.at(-1)==='owner@example.invalid')&&f.calls.some(args=>args.at(-1)==='Enter'),'the proven email is typed and committed');
  const g=fixture(t);await g.run({step:'testusers'});g.d.prompt=async(title,message,o)=>({allowed:true,value:'someone@else.invalid'});
  await assert.rejects(g.run({step:'testusers',click:'Save'}),{code:'GOOGLE_TEST_USER'});
});
test('setup on a machine with no screen uses the saved choices and asks nothing',async t=>{
  const {setup}=await import('../google/cli.mjs');const f=config(t),at=new Date().toISOString();const d=read(f.file);d.rulings={'setup.sites':{value:[],at},'setup.google':{value:'no',at}};atomicJSON(f.file,d);
  let asked=0;const human=async()=>{asked++;throw Object.assign(new Error('no screen'),{code:'APPROVAL_WINDOW_UNAVAILABLE'});};
  const r=await setup(f.file,{},human).catch(e=>e);
  assert.equal(asked,0,'no pop-up is needed when every choice is saved');assert.notEqual(r?.code,'APPROVAL_WINDOW_UNAVAILABLE');
});

test('a Console approval timeout stays unanswered and leaves no pending action or ruling',async t=>{
 const f=fixture(t);f.d.prompt=async()=>({allowed:false,timeout:true});await f.run({step:'api',api:'calendar-json.googleapis.com'});await assert.rejects(f.run({step:'api',api:'calendar-json.googleapis.com',click:'Enable'}),{code:'GOOGLE_APPROVAL_UNANSWERED'});assert.ok(!sessionState(f.a,'google-console-work',f.dir).pendingAction);assert.equal(read(f.file).rulings['console.work.api'],undefined);
});
