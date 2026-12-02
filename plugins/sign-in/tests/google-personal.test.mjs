import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {config} from './support.mjs';
import {atomicJSON,read,sessionState} from '../lib/core.mjs';
import {consoleStep,configureProject,clientProject} from '../google/workspace.mjs';
import {consolePersonal,consoleAgreement,consoleLegal,consolePersonalLocation,validPersonal,validPersonalLocation,consoleClients,validClients,consoleProjects,consoleAudience} from '../google/identity.mjs';
import vm from 'node:vm';
import recorded from './fixtures/google-personal.json' with {type:'json'};
const at='2026-11-01T00:00:00Z';
function fixture(t){
 const f=config(t);f.a.google={person:'owner',expectedEmail:'owner@example.invalid',optIn:{userWords:'yes',at},project:'unused-project',services:{}};f.a.sites.google={signInUrl:'https://myaccount.google.com/',identity:{kind:'google',url:'https://myaccount.google.com/',expected:{name:'owner@example.invalid'}}};
 atomicJSON(f.file,{version:1,accounts:{work:f.a},rulings:{'setup.google':{value:'yes',at},'project.owner':{value:'unused-project',at}}});
 let location,type='',name='';const actions=[],prompts=[];
 const setup=()=>({onboarding:true,selects:[{name:'Select Project',selected:'Create a new project',options:[]},{name:'Application type',selected:type,options:[]}],name,newProjectName:'personal-mode-app',controls:[]});
 const d={root:f.dir,guard:async()=>{},check:async()=>({contextId:'proved'}),navigate:async(a,args,url)=>{location=url;},prompt:async(title,message,o)=>{prompts.push({message,...o});return {allowed:true,value:o.value};},done:async()=> 'cancel',guardDownloads:async()=>actions.push('deny-downloads'),launch:async()=>actions.push('show'),handoff:async()=>actions.push('handoff'),oc:async(a,args)=>{
  if(args.includes('get'))return location;
  if(args.includes('eval'))return args.at(-1)===consolePersonalLocation?{path:new URL(location).pathname,project:new URL(location).searchParams.get('project'),authuser:new URL(location).searchParams.get('authuser')}:args.at(-1)===consolePersonal?setup():args.at(-1)===consoleAgreement?{links:[{label:'Google API Services: User Data Policy',href:'https://policy.example.invalid/from-page'}]}:args.at(-1)===consoleLegal?'terms-required':'ready';
  if(args.includes('click')){actions.push(args.at(-1));if(args.at(-1)==='Desktop app')type='Desktop app';return {};}
  if(args.includes('fill')){name=args.at(-1);actions.push('fill-name');return {};}
  if(args.includes('state'))throw Error('Personal page must never be returned');
  return {};
 }};
 return {...f,d,actions,prompts,run:o=>consoleStep(f.file,'work',f.a,{step:'personal',...o},d),setLocation:values=>{const u=new URL(location);for(const [k,v]of Object.entries(values))u.searchParams.set(k,v);location=u.href;}};
}
test('Personal configuration offers type and name together and touches no legal control',async t=>{
 const f=fixture(t);await f.run({});f.d.prompt=async(title,message,o)=>{f.prompts.push({message,...o});return {allowed:true,value:'Desktop app | My personal tools'};};const result=await f.run({click:'Configure'});
 assert.equal(f.prompts.length,1);assert.equal(f.prompts[0].value,'Desktop app | personal-mode-app');assert.match(f.prompts[0].message,/Create a new project/);assert.deepEqual(f.actions,['deny-downloads','Application type','Desktop app','fill-name']);assert.equal(result.setup.name,'My personal tools');assert.equal(result.private,true);assert.equal(sessionState(f.a,'google-console-work',f.dir).pendingAction,null);
});
test('Personal: no commit without the pop-up yes or with a non-Desktop answer',async t=>{
 for(const mode of ['cancel','web']){const f=fixture(t);await f.run({});f.d.prompt=async()=>({allowed:mode!=='cancel',value:mode==='cancel'?'Desktop app | unchanged':'Web application | changed'});await assert.rejects(f.run({click:'Configure'}),{code:mode==='cancel'?'GOOGLE_APPROVAL_REQUIRED':'GOOGLE_DESKTOP_CLIENT'});assert.deepEqual(f.actions,[]);assert.equal(read(f.file).rulings['console.work.personal'],undefined);assert.ok(!sessionState(f.a,'google-console-work',f.dir).pendingAction);}
});
test('Personal policy handoff denies stray downloads and shows the agreement’s actual link',async t=>{
 const f=fixture(t);await f.run({});await f.run({click:'Configure'});const before=f.actions.length,result=await f.run({click:'Continue'});assert.deepEqual(f.actions.slice(before),['deny-downloads','show','handoff']);assert.match(result.gate,/tick its checkbox and click Continue yourself/);assert.match(result.gate,/https:\/\/policy.example.invalid\/from-page/);assert.equal(result.handoff,'waiting');assert.ok(sessionState(f.a,'google-console-work',f.dir).humanActive);
});
function download(f){const file=path.join(f.dir,'private-desktop.json');fs.writeFileSync(file,JSON.stringify({installed:{project_id:'actual-personal-project',client_id:'synthetic.apps.googleusercontent.com',client_secret:'PRIVATE-SYNTHETIC-SECRET',auth_uri:'https://accounts.google.com/o/oauth2/auth',token_uri:'https://oauth2.googleapis.com/token'}}),{mode:0o600});return file;}
test('a Personal client proposes only its actual project and replaces an unused initial record after approval',async t=>{
 const f=fixture(t),clientFile=download(f),questions=[];assert.equal(clientProject(clientFile),'actual-personal-project');const result=await configureProject(f.file,'work',f.a,{project:clientProject(clientFile),clientFile,audience:'personal',ask:async q=>{questions.push(q);return 'yes';}},f.d);const data=read(f.file);assert.equal(data.accounts.work.google.project,'actual-personal-project');assert.equal(data.accounts.work.google.audience.mode,'personal');assert.equal(data.rulings['project.owner'].value,'actual-personal-project');assert.match(questions[0],/unused-project/);assert.ok(!JSON.stringify(result).includes('PRIVATE-SYNTHETIC-SECRET'));
});
test('Personal import cannot replace a configured project or substitute a public/web client',async t=>{
 const f=fixture(t),clientFile=download(f);f.a.google.audience={mode:'testing',confirmedAt:at};const data=read(f.file);data.accounts.work=f.a;atomicJSON(f.file,data);await assert.rejects(configureProject(f.file,'work',f.a,{project:'actual-personal-project',clientFile,audience:'personal',ask:async()=> 'yes'},f.d),{code:'GOOGLE_CONFLICT'});assert.equal(read(f.file).rulings['project.owner'].value,'unused-project');fs.chmodSync(clientFile,0o644);assert.throws(()=>clientProject(clientFile),{code:'GOOGLE_PRIVATE_PATH'});
});
test('the owner can confirm a recovered Personal project before its client download, without granting API access',async t=>{
 for(const allowed of [false,true]){const f=fixture(t);const operation=configureProject(f.file,'work',f.a,{project:'actual-personal-project',audience:'personal',ask:async()=>allowed?'yes':'no'},f.d);if(!allowed)await assert.rejects(operation,{code:'GOOGLE_PROJECT_CONFIRMATION'});else await operation;const data=read(f.file);assert.equal(data.accounts.work.google.project,allowed?'actual-personal-project':'unused-project');assert.equal(data.accounts.work.google.audience,undefined);assert.deepEqual(data.accounts.work.google.services,{});}
});
test('Desktop creation confirms type and name together and guards downloads before filling',async t=>{
 const f=fixture(t),oc=f.d.oc;f.d.oc=(a,args)=>args.at(-1)===consoleLegal?'ready':oc(a,args);await consoleStep(f.file,'work',f.a,{step:'desktop'},f.d);await consoleStep(f.file,'work',f.a,{step:'desktop',click:'Create'},f.d);assert.equal(f.prompts.length,1);assert.equal(f.prompts[0].value,'Desktop app | sign-in Desktop');assert.deepEqual(f.actions,['deny-downloads','Application type','Desktop app','fill-name','Create']);
});
test('a changed project is read only after the person’s new-project handoff; another account always refuses',async t=>{
 for(const handed of [false,true]){const f=fixture(t);await f.run({});await f.run({click:'Configure'});if(handed){f.d.done=async()=> 'done';await f.run({click:'Continue'});}f.setLocation({project:'actual-personal-project'});if(!handed)await assert.rejects(f.run({click:'Inspect'}),{code:'GOOGLE_CONSOLE_LOCATION'});else {assert.match((await f.run({click:'Inspect'})).url,/actual-personal-project/);f.setLocation({authuser:'1'});await assert.rejects(f.run({click:'Inspect'}),{code:'GOOGLE_CONSOLE_LOCATION'});}assert.equal(read(f.file).rulings['project.owner'].value,'unused-project');}
});
test('the Angular control probe excludes client secrets and the location probe excludes OAuth query values',()=>{
 const element=(label,text,value)=>({innerText:text,textContent:text,value,tagName:'INPUT',getClientRects:()=>[{}],getAttribute:k=>k==='aria-label'?label:null,closest:()=>({innerText:label,querySelector:()=>({textContent:label})})});
 const type=element('Application type','Desktop app'),project=element('Select Project','Create a new project'),name=element('Name','','my tools'),secret=element('Client secret','','NEVER-SHOW-THIS');
 const document={body:{innerText:'A project named personal-mode-app will be created automatically. NEVER-SHOW-THIS'},querySelectorAll:s=>s.startsWith('select,')?[type,project]:s==='input'?[secret,name]:s==='h1,h2'?[element('','Personal mode onboarding')]:[]};
 const result=vm.runInNewContext(consolePersonal,{document});assert.equal(validPersonal(result),true);assert.equal(result.selects[0].selected,'Desktop app');assert.ok(!JSON.stringify(result).includes('NEVER-SHOW-THIS'));
 for(const value of ['?project=unused-project&authuser=0','?project=unused-project&authuser=0&code=NEVER-SHOW-THIS']){const v=vm.runInNewContext(consolePersonalLocation,{location:{href:'https://console.cloud.google.com/auth/overview/personal'+value},URL});assert.equal(validPersonalLocation(v),true);assert.ok(!JSON.stringify(v).includes('NEVER-SHOW-THIS'));if(value.includes('code='))assert.equal(v.state,'unknown');}
});
test('client and project recovery readers return navigation metadata without reading credentials',()=>{
 class Element{constructor(attrs,text=''){this.attrs=attrs;this.textContent=text;this.innerText=text;this.tagName='A';}getAttribute(k){return this.attrs[k]||null;}getClientRects(){return [{}];}get value(){throw Error('A credential value must never be read');}}
 const link=new Element({href:'/auth/clients/synthetic.apps.googleusercontent.com?secret=NEVER-SHOW'},'personal-mode-app'),download=new Element({'aria-label':'Download JSON'});download.tagName='BUTTON';const copy=new Element({'aria-label':'Copy client secret'},'NEVER-SHOW');copy.tagName='BUTTON';
 const document={querySelectorAll:s=>s==='a[href]'?[link]:[download,copy],getElementById:()=>null},result=vm.runInNewContext(consoleClients,{document,Element,location:{href:'https://console.cloud.google.com/auth/clients',origin:'https://console.cloud.google.com'},URL});assert.equal(validClients(result),true);assert.equal(result.downloads[0].name,'Download JSON');assert.equal(result.clients[0].path,'/auth/clients/synthetic.apps.googleusercontent.com');assert.ok(!JSON.stringify(result).includes('NEVER-SHOW'));
 const rows=recorded.projectRows.map(text=>new Element({},text));const found=vm.runInNewContext(consoleProjects,{document:{querySelectorAll:()=>rows}});assert.deepEqual(Array.from(found),[recorded.projectRows[0]]);
});

test('client recovery opens one exact public name without approval and refuses ambiguous names or account drift',async t=>{
 for(const mode of ['unique','ambiguous','account']){const f=fixture(t),oc=f.d.oc,navigate=f.d.navigate;let navigations=0;f.d.navigate=async(...args)=>{navigations++;await navigate(...args);if(mode==='account'&&navigations>1)f.setLocation({authuser:'1'});};f.d.oc=(a,args)=>args.at(-1)===consoleClients?{clients:[{name:'my tools',path:'/auth/clients/first'},...(mode==='ambiguous'?[{name:'my tools',path:'/auth/clients/second'}]:[])],downloads:[]}:oc(a,args);
 await consoleStep(f.file,'work',f.a,{step:'clients'},f.d);await consoleStep(f.file,'work',f.a,{step:'clients',field:'Client name',value:'my tools'},f.d);
 const operation=consoleStep(f.file,'work',f.a,{step:'clients',click:'Inspect'},f.d);
 if(mode==='unique'){const result=await operation;assert.match(result.url,/\/auth\/clients\/first\?/);assert.equal(result.private,true);assert.equal(sessionState(f.a,'google-console-work',f.dir).prepared,null);}else await assert.rejects(operation,{code:mode==='ambiguous'?'GOOGLE_CONSOLE_AMBIGUOUS':'GOOGLE_CONSOLE_LOCATION'});
 assert.equal(navigations,mode==='ambiguous'?1:2);assert.deepEqual(f.prompts,[]);assert.deepEqual(f.actions,[]);
 }
});
test('the audience reader never reads credential pages and reports the recorded Personal audience',()=>{
 const document={body:{get innerText(){throw Error('Credential page text must not be read');}}};assert.equal(vm.runInNewContext(consoleAudience,{document,location:{origin:'https://console.cloud.google.com',pathname:'/auth/clients/client'}}).section,'unknown');
 const section=recorded.audience;
 assert.equal(vm.runInNewContext(consoleAudience,{document:{body:{innerText:section}},location:{origin:'https://console.cloud.google.com',pathname:'/auth/audience'}}).section,section);
});
