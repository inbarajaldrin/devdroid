import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {config} from './support.mjs';
import {atomicJSON,read,sessionState} from '../lib/core.mjs';
import {website,pages} from '../google/website.mjs';
import {validateRulings,identityScopes} from '../google/contract.mjs';
import {consoleStep} from '../google/workspace.mjs';
import {feed} from '../lib/download.mjs';
const at='2026-11-01T00:00:00Z',scope='https://www.googleapis.com/auth/calendar.events.readonly';
function fixture(t){
 const f=config(t),prompts=[],requests=[];f.a.google={person:'owner',expectedEmail:'owner@example.invalid',optIn:{userWords:'yes',at},project:'owned-project',services:{calendar:{api:'calendar-json.googleapis.com',scopes:[scope]}}};f.a.sites.google={signInUrl:'https://myaccount.google.com/',identity:{kind:'google',url:'https://myaccount.google.com/',expected:{name:f.a.google.expectedEmail}}};
 atomicJSON(f.file,{version:1,accounts:{work:f.a},rulings:{'setup.google':{value:'yes',at},'project.owner':{value:'owned-project',at}}});
 const to=path.join(f.dir,'public'),o={url:'https://owner.example.invalid/',to,'app-name':'My account tools',contact:'owner@example.invalid'},plan={project:'owned-project',url:o.url,privacyUrl:o.url+'privacy/',termsUrl:o.url+'terms/',appName:o['app-name'],contact:o.contact,scopes:[...identityScopes,scope],domain:'owner.example.invalid',to,status:'ready'};
 const d={root:f.dir,guard:async()=>{},prompt:async(title,message,o)=>{prompts.push({message,...o});return {allowed:true,value:o.value};},fetcher:async url=>({ok:true,text:async()=>pages(plan)[new URL(url).pathname==='/'?'index.html':new URL(url).pathname.slice(1)+'index.html']||''}),execute:async(bin,args)=>{
  assert.equal(bin,'gh');const method=args[args.indexOf('--method')+1],route=args[args.indexOf('-H')+2],body=args.includes('--input')?JSON.parse(fs.readFileSync(args.at(-1),'utf8')):undefined;requests.push({method,route,body});let result;
  if(route==='user')result={login:'owner'};
  else if(route==='repos/owner/owner.github.io')result={private:false,owner:{login:'owner'},default_branch:'main'};
  else if(route.includes('/git/ref/'))result={object:{sha:'base'}};
  else if(route.includes('/git/commits/base'))result={tree:{sha:'base-tree'}};
  else if(route.endsWith('/git/trees'))result={sha:'new-tree'};
  else if(route.endsWith('/git/commits'))result={sha:'new-commit'};
  else if(route.includes('/git/refs/'))result={};
  else if(route.endsWith('/pages')&&method==='POST')result={};
  else throw {stderr:'HTTP 404'};
  return {stdout:JSON.stringify(result)};
 }};
 const save=()=>{const data=read(f.file);data.rulings['website.owner']={value:JSON.stringify(plan),at};atomicJSON(f.file,data);};
 return {...f,o,plan,d,to,prompts,requests,save,run:options=>website(f.file,'work',{...o,...options},d)};
}
test('own website publication is approved, contains exact scopes and contact, and saves no credentials',async t=>{
 const f=fixture(t),r=await f.run();assert.equal(r.status,'ready');assert.equal(r.public,true);assert.equal(f.prompts.length,2);assert.match(f.prompts[1].message,/public/);assert.match(f.prompts[1].message,/owner@example.invalid/);assert.match(fs.readFileSync(path.join(f.to,'privacy/index.html'),'utf8'),/calendar.events.readonly/);assert.equal(fs.statSync(path.join(f.to,'index.html')).mode&0o777,0o644);assert.equal(fs.statSync(path.join(r.preview,'index.html')).mode&0o777,0o600);assert.equal(JSON.parse(read(f.file).rulings['website.owner'].value).project,'owned-project');
});
test('declined public publication and a concurrent ruling change write no public files',async t=>{
 for(const kind of ['cancel','change']){const f=fixture(t);let calls=0;f.d.prompt=async(t,m,o)=>{calls++;if(calls===1)return {allowed:true,value:o.value};if(kind==='change'){const data=read(f.file);data.rulings['setup.google'].value='no';atomicJSON(f.file,data);}return {allowed:kind!=='cancel'};};await assert.rejects(f.run(),{code:kind==='cancel'?'GOOGLE_WEBSITE_DECLINED':'GOOGLE_ACCOUNT_CHANGED'});assert.equal(fs.existsSync(f.to),false);assert.equal(read(f.file).rulings['website.owner'],undefined);}
});
test('existing website edits are preserved, including after a prior successful publication',async t=>{
 const f=fixture(t);await f.run();fs.writeFileSync(path.join(f.to,'index.html'),'owner edited this');await assert.rejects(f.run(),{code:'GOOGLE_WEBSITE_CONTENT_CHANGED'});assert.equal(fs.readFileSync(path.join(f.to,'index.html'),'utf8'),'owner edited this');
});
test('SSH publication sends only the generated public files and preserves edited remote content',async t=>{
 const f=fixture(t),remoteRoot=path.join(f.dir,"remote owner's public"),calls=[];f.d.feed=async(bin,args,o)=>{assert.equal(bin,'ssh');assert.equal(args[0],'owned-host');calls.push(o.input);return feed('sh',['-c',args[1]],o);};
 await f.run({to:`owned-host:${remoteRoot}`});assert.match(fs.readFileSync(path.join(remoteRoot,'index.html'),'utf8'),/My account tools/);assert.equal(fs.statSync(path.join(remoteRoot,'index.html')).mode&0o777,0o644);assert.ok(!calls[0].includes('client_secret'));fs.writeFileSync(path.join(remoteRoot,'index.html'),'keep my edit');await assert.rejects(f.run({to:`owned-host:${remoteRoot}`}));assert.equal(fs.readFileSync(path.join(remoteRoot,'index.html'),'utf8'),'keep my edit');
});
test('public readiness requires our actual pages; a generic successful response never enables Branding',async t=>{
 const f=fixture(t);f.d.fetcher=async()=>({ok:true,text:async()=>'<h1>Privacy policy</h1>'});assert.equal((await f.run()).status,'pending');let consoles=0;f.d.console=async()=>{consoles++;};assert.equal((await website(f.file,'work',{phase:'apply'},f.d)).status,'pending');assert.equal(consoles,0);
});
test('GitHub Pages updates one public branch without overwriting its home page, and requires permission to enable Pages',async t=>{
 const f=fixture(t);f.d.fetcher=async()=>({ok:false});const r=await website(f.file,'work',{github:'owner/owner.github.io','app-name':'My account tools'},f.d);assert.equal(r.status,'pending');const tree=f.requests.find(r=>r.route.endsWith('/git/trees')).body;assert.ok(tree.tree.every(x=>x.path.startsWith('signin-owned-project/')));assert.ok(f.requests.filter(r=>r.route.includes('/contents/')).every(r=>r.route.endsWith('?ref=base')));assert.equal(f.requests.find(r=>r.method==='PATCH').body.force,false);assert.equal(f.requests.find(r=>r.method==='POST'&&r.route.endsWith('/pages')).body.source.path,'/');assert.equal(f.prompts.filter(p=>p.accept==='Publish').length,1);assert.equal(f.prompts.filter(p=>p.accept==='Enable').length,1);
});
test('new public repositories require their own Create approval; foreign accounts and failed login never mutate GitHub',async t=>{
 const f=fixture(t),execute=f.d.execute;f.d.execute=async(bin,args)=>{if(args.includes('repos/owner/owner.github.io'))throw {stderr:'HTTP 404'};return execute(bin,args);};f.d.prompt=async(t,m,o)=>{if(o.accept==='Create')return {allowed:false};return {allowed:true,value:o.value};};await assert.rejects(website(f.file,'work',{github:'owner/owner.github.io'},f.d),{code:'GOOGLE_WEBSITE_DECLINED'});assert.ok(f.requests.every(r=>r.method==='GET'));
 for(const kind of ['foreign','auth']){const g=fixture(t);g.d.execute=async()=>{if(kind==='auth')throw {stderr:'HTTP 401 secret-output'};return {stdout:'{"login":"another-owner"}'};};await assert.rejects(website(g.file,'work',{github:'owner/owner.github.io'},g.d),e=>{assert.equal(e.code,kind==='auth'?'GOOGLE_WEBSITE_GITHUB_SIGN_IN':'GOOGLE_WEBSITE_OWNER');assert.ok(!JSON.stringify(e).includes('secret-output'));return true;});}
});
test('domain verification publishes only the unchanged privately downloaded HTML challenge at the host root',async t=>{
 const f=fixture(t);await f.run();const file=path.join(f.dir,'googleabcdef.html'),body='google-site-verification: googleabcdef.html\n';fs.writeFileSync(file,body,{mode:0o600});const r=await website(f.file,'work',{'verification-file':file},f.d);assert.equal(r.verificationURL,'https://owner.example.invalid/googleabcdef.html');assert.equal(fs.readFileSync(path.join(f.to,'googleabcdef.html'),'utf8'),body);
 fs.writeFileSync(file,'client_secret=synthetic');await assert.rejects(website(f.file,'work',{'verification-file':file},f.d),{code:'GOOGLE_VERIFICATION_FILE'});assert.equal(fs.readFileSync(path.join(f.to,'googleabcdef.html'),'utf8'),body);
});
test('ready pages apply contact, URLs and domain through the committing Console entrance',async t=>{
 const f=fixture(t);f.save();const calls=[];f.d.withBridge=async(file,name,a,purpose,work)=>work();f.d.console=async(file,name,a,o)=>{calls.push(o);return {content:{data:'Authorized domain 1'}};};await website(f.file,'work',{phase:'apply'},f.d);assert.ok(calls.some(o=>o.field==='Email addresses'&&o.value===f.plan.contact));assert.ok(calls.some(o=>o.field==='Application privacy policy link'&&o.value===f.plan.privacyUrl));assert.deepEqual(calls.filter(o=>o.click).map(o=>o.click),['Save','Publish app','Confirm']);
});
test('saved public website plans reject unknown credentials and unsafe URLs; generated labels are escaped',()=>{
 const bad={project:'owned-project',url:'https://site.example.invalid',status:'ready',scopes:[scope],client_secret:'never-save'};assert.throws(()=>validateRulings({'website.owner':{value:JSON.stringify(bad),at}}),{code:'RULINGS_FORMAT'});
 const html=pages({project:'owned-project',appName:'<script>bad</script>',contact:'owner@example.invalid',scopes:[scope],url:'https://site.example.invalid/',privacyUrl:'https://site.example.invalid/privacy/',termsUrl:'https://site.example.invalid/terms/'})['index.html'];assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));
});
test('GitHub authorization is a browser handoff after approval, with device codes withheld',async t=>{
 const f=fixture(t),calls=[];f.d.execute=async(bin,args,o)=>{calls.push(args);if(args[0]==='auth')return {stdout:'one-time-code-SYNTHETIC',stderr:'private OAuth output'};return {stdout:'{"login":"owner"}'};};
 const result=await website(f.file,'work',{phase:'authorize'},f.d);assert.equal(result.websiteOwner,'owner');assert.equal(result.public,false);assert.ok(!JSON.stringify(result).includes('SYNTHETIC'));assert.ok(calls[0].includes('--web')&&calls[0].includes('--clipboard'));assert.match(f.prompts[0].message,/you paste it/);
 const g=fixture(t);g.d.prompt=async()=>({allowed:false});g.d.execute=async()=>{throw Error('must not run');};await assert.rejects(website(g.file,'work',{phase:'authorize'},g.d),{code:'GOOGLE_WEBSITE_DECLINED'});
});
test('domain verification is bound to the saved public property and rejects account/location drift',async t=>{
 const f=fixture(t);f.save();let url;const d={...f.d,check:async()=>({contextId:'proved'}),navigate:async(a,args,target)=>{url=target;},oc:async(a,args)=>args.includes('get')?url:args.includes('eval')?'ready':{},download:async(file,name,a,o,deps)=>{assert.ok(o.to.endsWith('googleabcdef.html'));await deps.drive();}};
 await consoleStep(f.file,'work',f.a,{step:'domain'},d);assert.equal(new URL(url).searchParams.get('resource_id'),'https://owner.example.invalid/');assert.equal(new URL(url).searchParams.get('authuser'),'owner@example.invalid');const r=await consoleStep(f.file,'work',f.a,{step:'domain',click:'googleabcdef.html'},d);assert.ok(r.verificationFile.endsWith('googleabcdef.html'));assert.equal(sessionState(f.a,'google-console-work',f.dir).pendingAction,null);
 d.prompt=async()=>{url=url.replace('owner.example.invalid','other.example.invalid');return {allowed:true};};await assert.rejects(consoleStep(f.file,'work',f.a,{step:'domain',click:'Verify'},d),{code:'GOOGLE_CONSOLE_LOCATION'});
});
