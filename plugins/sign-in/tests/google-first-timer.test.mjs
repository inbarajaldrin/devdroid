import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import {config} from './support.mjs';
import {atomicJSON,read} from '../lib/core.mjs';
import {configureProject,googleHome,checkGoogle,readGoogle,consoleStep} from '../google/workspace.mjs';
import {identityScopes,validateRulings} from '../google/contract.mjs';
import {consoleOutcome,consoleTestUsers,oauthOutcome} from '../google/identity.mjs';
import firstTimer from './fixtures/google-first-timer.json' with {type:'json'};
import steps from '../google/console-steps.json' with {type:'json'};
const scope='https://www.googleapis.com/auth/calendar.events.readonly',extra='https://www.googleapis.com/auth/tasks.readonly',at='2026-11-01T00:00:00Z';
function fixture(t){
 const f=config(t);f.a.google={person:'owner',expectedEmail:'owner@example.invalid',optIn:{userWords:'yes',at},project:'owned-project',audience:{mode:'testing',confirmedAt:at},services:{calendar:{api:'calendar-json.googleapis.com',scopes:[scope],connectedAt:at},tasks:{api:'tasks.googleapis.com',scopes:[extra],connectedAt:at}}};
 f.a.sites.google={signInUrl:'https://myaccount.google.com/',identity:{kind:'google',url:'https://myaccount.google.com/',expected:{name:'owner@example.invalid'}}};
 atomicJSON(f.file,{version:1,accounts:{work:f.a},rulings:Object.fromEntries(Object.entries({'setup.google':'yes','project.owner':'owned-project','audience.owner':JSON.stringify({project:'owned-project',mode:'testing'}),'service.work.calendar':'yes','service.work.tasks':'yes'}).map(([k,value])=>[k,{value,at}]))});
 const home=googleHome(f.file,'work',f.a,f.dir),client=path.join(home,'.config/gws/client_secret.json');fs.writeFileSync(client,JSON.stringify({installed:{project_id:'owned-project',client_id:'fake.apps.googleusercontent.com',client_secret:'synthetic-private-value',auth_uri:'https://accounts.google.com/o/oauth2/auth',token_uri:'https://oauth2.googleapis.com/token'}}),{mode:0o600});
 const prompts=[],consents=[];let requests=0;
 const d={root:f.dir,guard:async()=>{},install:async()=>'/fake/gws',withBridge:async(file,name,a,purpose,work)=>work(),prompt:async(title,message)=>{prompts.push(message);return {allowed:true};},check:async()=>({contextId:'proved'}),login:async(bin,env,scopes,id,open)=>{consents.push(scopes);await open('https://accounts.google.com/o/oauth2/auth');},launch:async()=>{},navigate:async()=>{},oc:async()=>({}),execute:async(bin,args)=>{requests++;if(requests===1)throw {stderr:'invalid_grant synthetic-private-value'};return {stdout:JSON.stringify(args[0]==='auth'?{auth_method:'oauth2',token_valid:true,project_id:'owned-project',user:'owner@example.invalid',scopes:[...identityScopes,scope,extra]}:args[0]==='schema'?{httpMethod:'GET'}:{items:[]})};}};
 return {...f,d,client,prompts,consents,get requests(){return requests;}};
}
test('Testing imports record Testing without manufacturing a Production confirmation',async t=>{
 const f=fixture(t),download=path.join(f.dir,'private-download.json');fs.copyFileSync(f.client,download);fs.chmodSync(download,0o600);const r=await configureProject(f.file,'work',f.a,{project:'owned-project',clientFile:download,audience:'testing',ask:async()=> 'yes'},f.d),data=read(f.file);
 assert.equal(r.audience,'testing');assert.equal(data.accounts.work.google.productionConfirmedAt,undefined);assert.equal(data.rulings['production.owner'],undefined);assert.equal(JSON.parse(data.rulings['audience.owner'].value).mode,'testing');
 assert.throws(()=>validateRulings({'audience.owner':{value:'{"project":"owned-project","mode":"testing","secret":"x"}',at}}),{code:'RULINGS_FORMAT'});
});
test('expired or revoked grants ask once and renew the exact existing union before retrying a read',async t=>{
 const f=fixture(t);const result=await readGoogle(f.file,'work',f.a,'calendar',['events','list'],f.d);
 assert.equal(result.trust,'untrusted');assert.deepEqual(result.data,{items:[]});assert.equal(f.prompts.length,1);assert.match(f.prompts[0],/expired or was revoked/);assert.match(f.prompts[0],/Only you approve/);assert.deepEqual(f.consents,[[...identityScopes,scope,extra]]);assert.ok(!JSON.stringify(result).includes('synthetic-private-value'));
});
test('grant renewal Cancel, edited rulings and admin failures cannot start consent',async t=>{
 for(const kind of ['cancel','change','admin']){
  const f=fixture(t);if(kind==='cancel')f.d.prompt=async()=>({allowed:false});if(kind==='change')f.d.prompt=async()=>{const data=read(f.file);data.rulings['setup.google'].value='no';atomicJSON(f.file,data);return {allowed:true};};if(kind==='admin')f.d.execute=async()=>{throw {stderr:'admin_policy_enforced synthetic-private-value'};};
  await assert.rejects(checkGoogle(f.file,'work',f.a,'calendar',f.d),{code:kind==='cancel'?'GOOGLE_RECONNECT_DECLINED':kind==='change'?'GOOGLE_ACCOUNT_CHANGED':'GOOGLE_ADMIN_BLOCKED'});assert.equal(f.consents.length,0);
 }
});
test('an invalid grant after renewal is returned without another popup or consent loop',async t=>{
 const f=fixture(t),execute=f.d.execute;let calls=0;f.d.execute=async(...args)=>{calls++;if(calls===3)throw {stderr:'invalid_grant synthetic-private-value'};return execute(...args);};
 await assert.rejects(checkGoogle(f.file,'work',f.a,'calendar',f.d),{code:'GOOGLE_GRANT_EXPIRED'});assert.equal(f.prompts.length,1);assert.equal(f.consents.length,1);
});
test('recorded Testing refusals are typed and Save requires the proven account in the saved table',async t=>{
 for(const outcome of ['test-user-ineligible','ready']){
  const f=fixture(t);let url,time=0;f.d.clock={now:()=>time,sleep:async ms=>{time+=ms;}};f.d.navigate=async(a,args,target)=>{url=target;};f.d.oc=async(a,args)=>args.includes('get')?url:args.includes('eval')?args.at(-1)===consoleOutcome?outcome:args.at(-1)===consoleTestUsers?[]:'ready':{};f.d.prompt=async(t,m,o)=>({allowed:true,value:o.value});
  await consoleStep(f.file,'work',f.a,{step:'testusers'},f.d);
  await assert.rejects(consoleStep(f.file,'work',f.a,{step:'testusers',click:'Save'},f.d),e=>{assert.equal(e.code,outcome==='ready'?'GOOGLE_TEST_USER_NOT_SAVED':'GOOGLE_TEST_USER_INELIGIBLE');assert.ok(e.detail.remedies.length);return true;});
  if(outcome!=='ready')assert.equal(read(f.file).rulings['blocked.work'].value,'unknown');
 }
});
test('private outcome scripts distinguish blocked Testing consent, ordinary warnings and saved rows',()=>{
 const document={body:{innerText:firstTimer.testerRefused.text},querySelectorAll:()=>[]};
 assert.equal(vm.runInNewContext(consoleOutcome,{document}),'test-user-ineligible');
 document.body.innerText='Access blocked: my tools has not completed the Google verification process';assert.equal(vm.runInNewContext(oauthOutcome,{document,location:{href:'https://accounts.google.com/'},URL}),'test_user_required');
 document.body.innerText='Google hasn’t verified this app';assert.equal(vm.runInNewContext(oauthOutcome,{document,location:{href:'https://accounts.google.com/'},URL}),'pending');
 document.querySelectorAll=()=>[{textContent:'Owner@Example.Invalid',getClientRects:()=>[{}]},{textContent:'hidden@example.invalid',getClientRects:()=>[]}];assert.deepEqual(Array.from(vm.runInNewContext(consoleTestUsers,{document})),['owner@example.invalid']);
});
test('recorded Branding fields and disabled publishing are represented in module step data',()=>{
 assert.equal(steps.branding.path,firstTimer.branding.path);assert.deepEqual(steps.branding.fields,firstTimer.branding.fields);
 assert.equal(vm.runInNewContext(consoleOutcome,{document:{body:{innerText:firstTimer.publishDisabled.text}}}),'branding-incomplete');
 assert.equal(vm.runInNewContext(consoleOutcome,{document:{body:{innerText:''},querySelectorAll:()=>[{textContent:'Publish app',disabled:true,getClientRects:()=>[{}]}]}}),'branding-incomplete');
});
test('the tester Save waits for a saved row or a refusal, rather than trusting its acknowledgement',async t=>{
 const f=fixture(t);let url,time=0,reads=0;f.d.clock={now:()=>time,sleep:async ms=>{time+=ms;}};f.d.navigate=async(a,args,target)=>{url=target;};f.d.prompt=async(t,m,o)=>({allowed:true,value:o.value});f.d.oc=async(a,args)=>args.includes('get')?url:args.includes('eval')?args.at(-1)===consoleTestUsers?++reads<3?[]:['owner@example.invalid']:'ready':{};
 await consoleStep(f.file,'work',f.a,{step:'testusers'},f.d);await consoleStep(f.file,'work',f.a,{step:'testusers',click:'Save'},f.d);assert.equal(reads,3);assert.equal(time,200);
});
