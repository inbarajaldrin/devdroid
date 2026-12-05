import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {temp,config} from './support.mjs';
import {ROOT,HOME} from '../lib/core.mjs';
import {adapterArgs,commandFor,installAdapters,discover,packageRoot,shipped} from '../lib/adapters.mjs';
import {adapterFor} from '../lib/whoami.mjs';
import {protectedPage,onOrigin,requestAllowed,grantedAt,withAdapterBrowser} from '../browser/adapter-runner.mjs';
import {opencliDependency} from './opencli-dependency.mjs';

const command={site:'sample',name:'search',access:'read',domain:'portal.example.invalid',browser:true,args:[]};
test('the effective command decides origin, availability and browser requirements',()=>{
  const registry=new Map([['sample/search',command]]),args=['sample','search'];
  assert.equal(commandFor(registry,args,'https://portal.example.invalid/settings'),command);
  assert.throws(()=>commandFor(registry,['absent','search'],'https://portal.example.invalid'),{code:'ADAPTER_MISSING'});
  registry.set('sample/search',{...command,domain:'other.invalid'});
  assert.throws(()=>commandFor(registry,args,'https://portal.example.invalid'),{code:'ADAPTER_ORIGIN'});
  registry.set('sample/search',{...command,browser:false});
  assert.throws(()=>commandFor(registry,args,'https://portal.example.invalid'),{code:'ADAPTER_BROWSER_REQUIRED'});
  for(const option of ['--profile','--pro=other','--window','--site-session','--keep-tab','--trace','--format'])assert.throws(()=>adapterArgs([...args,option,'other']),{code:'ADAPTER_ARGS'});
});
test('whoami uses effective overrides, including a changed access or domain',async()=>{
  const registry=new Map([['sample/whoami',{...command,name:'whoami'}]]);
  assert.equal(await adapterFor('https://portal.example.invalid/',registry),'sample');
  registry.set('sample/whoami',{...command,name:'whoami',access:'write'});
  assert.equal(await adapterFor('https://portal.example.invalid/',registry),null);
  registry.set('sample/whoami',{...command,name:'whoami',domain:'other.invalid'});
  assert.equal(await adapterFor('https://portal.example.invalid/',registry),null);
});
// A made-up shipped adapter: the plugin itself ships none, and the mechanism is tested on this example.
function exampleRoot(t){
  const root=temp(t),dir=path.join(root,'adapters','example');fs.mkdirSync(dir,{recursive:true});
  const body="export const example=true;\n";fs.writeFileSync(path.join(dir,'index.js'),body);
  return {root,body};
}
test('setup verifies shipped hashes and preserves a user edit without an approval gate',async t=>{
  const {root,body}=exampleRoot(t),crypto=await import('node:crypto');
  fs.writeFileSync(path.join(root,'adapters','manifest.json'),JSON.stringify({adapters:[{directory:'example',entry:'index.js',opencli:'2.0.3',files:{'index.js':crypto.createHash('sha256').update(body).digest('hex')}}]}));
  const user=path.join(temp(t),'clis');
  const installed=installAdapters({root,user});assert.equal(installed[0].opencli,'2.0.3');
  const module=path.join(user,installed[0].directory,installed[0].entry);
  fs.appendFileSync(module,'\n// user code\n');
  assert.equal(installAdapters({root,user})[0].preservedUserCode,true);
  assert.ok(fs.readFileSync(module,'utf8').endsWith('// user code\n'));
  fs.appendFileSync(path.join(root,'adapters',installed[0].directory,installed[0].entry),'\nchanged');
  assert.throws(()=>installAdapters({root,user:path.join(root,'clis2')}),{code:'ADAPTER_HASH'});
});

test('OpenCLI discovery really applies user overrides then plugin overrides',async t=>{
  if(!opencliDependency(t))return;
  const base=temp(t),builtin=path.join(base,'built-in/clis'),user=path.join(os.homedir(),'.opencli/clis'),plugins=path.join(base,'plugins');
  fs.mkdirSync(builtin,{recursive:true});fs.mkdirSync(path.join(user,'override-test'),{recursive:true});fs.mkdirSync(path.join(plugins,'override-test'),{recursive:true});
  t.after(()=>fs.rmSync(path.join(user,'override-test'),{recursive:true,force:true}));
  fs.writeFileSync(path.join(base,'built-in/cli-manifest.json'),JSON.stringify([{...command,site:'override-test',modulePath:'unused.js'}]));
  const source=domain=>`import {cli} from '@jackwener/opencli/registry';cli(${JSON.stringify({...command,site:'override-test',domain})});`;
  fs.writeFileSync(path.join(user,'override-test/index.js'),source('user.invalid'));
  const registry=await discover({builtin,user,plugins:path.join(base,'absent')});
  assert.equal(registry.get('override-test/search').domain,'user.invalid');
  fs.writeFileSync(path.join(plugins,'override-test/index.js'),source('plugin.invalid'));
  const next=await discover({builtin,user,plugins});
  assert.equal(next.get('override-test/search').domain,'plugin.invalid');
});

test('read adapters cannot use native clicks, raw CDP, cookies or off-site goto',async()=>{
  let clicked=0,navigated=0;
  const raw={evaluate:async code=>code==='location.href'?'https://portal.example.invalid/':true,goto:async()=>navigated++,click:async()=>clicked++,cdp:()=>{},getCookies:()=>{}};
  const page=protectedPage(raw,{origin:'https://portal.example.invalid',mode:async()=>'read',observe:async()=>{},build:input=>input});
  await assert.rejects(page.click('button'),{code:'GRANT_REQUIRED'});
  await assert.rejects(page.goto('https://other.invalid/'),{code:'ADAPTER_ORIGIN'});
  assert.throws(()=>page.cdp('Page.navigate'),{code:'ADAPTER_BOUNDARY'});
  assert.throws(()=>page.getCookies(),{code:'ADAPTER_BOUNDARY'});
  assert.equal(clicked,0);assert.equal(navigated,0);
});
test('origin is checked after script evaluation and before returning its content',async()=>{
  let url='https://portal.example.invalid/';
  const raw={goto:async()=>{},evaluate:async code=>{if(code==='location.href')return url;url='https://wrong.invalid/';return JSON.stringify({result:'withheld',blocked:[]});}};
  const page=protectedPage(raw,{origin:'https://portal.example.invalid',mode:async()=>'read',observe:async()=>{},build:x=>x});
  await assert.rejects(page.evaluate('location.href="https://wrong.invalid/"'),{code:'ADAPTER_ORIGIN'});
});
test('a wrong profile is refused before any page is acquired',async()=>{
  let connected=false;
  class BrowserBridge {async connect(){connected=true;}}
  const module=async name=>name==='browser/bridge'?{BrowserBridge}:{buildEvaluateExpression:x=>x};
  const d={module,cdp:async(port,work)=>work(async()=>{},()=>{})};
  await assert.rejects(withAdapterBrowser({a:{bridge:{port:1}},s:{identity:{url:'https://portal.example.invalid'}},proof:{contextId:'right'},cmd:command},()=>new BrowserBridge().connect({contextId:'wrong'}),d),{code:'ADAPTER_PROFILE'});
  assert.equal(connected,false);
});
test('browser request policy blocks document redirects and write methods while allowing external read assets',()=>{
  const req=(url,method='GET',resourceType='Fetch')=>({request:{url,method},resourceType});
  assert.equal(requestAllowed(req('https://other.invalid/','GET','Document'),'https://portal.example.invalid',true),false);
  assert.equal(requestAllowed(req('https://portal.example.invalid/','POST'),'https://portal.example.invalid',true),false);
  assert.equal(requestAllowed(req('https://cdn.invalid/image'),'https://portal.example.invalid',true),true);
  assert.equal(requestAllowed({...req('https://embedded.invalid/','GET','Document'),frameId:'child'},'https://portal.example.invalid',true,'main'),true);
  assert.equal(requestAllowed({...req('https://other.invalid/','GET','Document'),frameId:'main'},'https://portal.example.invalid',true,'main'),false);
  assert.equal(requestAllowed(req('https://portal.example.invalid/','POST'),'https://portal.example.invalid',false),true);
  const p=[{site:'sample',action:'fill',resource:'portal.example.invalid/library/'}];
  assert.equal(grantedAt(p,'sample','https://portal.example.invalid/library/model'),true);
  assert.equal(grantedAt(p,'sample','https://portal.example.invalid/account/'),false);
  assert.equal(grantedAt(p,'different','https://portal.example.invalid/library/'),false);
  assert.throws(()=>onOrigin('https://portal.example.invalid@evil.invalid/','https://portal.example.invalid'),{code:'ADAPTER_ORIGIN'});
});

test('user adapter tab controls follow drive origin and upload grants without a shipped-code gate',async()=>{
  let url='https://portal.example.invalid/',created=0,uploaded=0;
  const raw={evaluate:async code=>code==='location.href'?url:true,goto:async()=>{},newTab:async next=>{url=next;created++;return 'tab';},setActivePage:()=>{},selectTab:async()=>{},setFileInput:async()=>uploaded++};
  const options={origin:'https://portal.example.invalid',mode:async()=>'read',observe:async()=>{},build:x=>x,userCode:true};
  const page=protectedPage(raw,options);
  assert.equal(await page.newTab('https://portal.example.invalid/other'),'tab');assert.equal(created,1);
  await assert.rejects(page.newTab('https://other.invalid/'),{code:'ADAPTER_ORIGIN'});
  await assert.rejects(page.setFileInput(['part.step']),{code:'GRANT_REQUIRED'});
  await protectedPage(raw,{...options,permission:async action=>action==='upload'}).setFileInput(['part.step']);
  assert.equal(uploaded,1);
});

test('stock check and upload entry methods refuse before native writes and recheck nested actions',async()=>{
  let current='read',upload=false,clicked=0,uploaded=0,started=0;
  const raw={goto:async()=>{},evaluate:async code=>code==='location.href'?'https://portal.example.invalid/form':
      code.startsWith('JSON.stringify')?'[]':'true',
    click:async()=>clicked++,setFileInput:async()=>uploaded++,
    setChecked:async function(selector){started++;current='read';return this.click(selector);},
    setFileInputBySelector:async function(files,selector){return this.setFileInput(files,selector);},
    uploadFiles:async function(selector,files){started++;upload=false;return this.setFileInputBySelector(files,selector);}};
  const page=protectedPage(raw,{origin:'https://portal.example.invalid',mode:async()=>current,
    observe:async()=>{},build:x=>x,userCode:true,permission:async action=>action==='upload'&&upload});
  await assert.rejects(page.setChecked('#resume',true),{code:'GRANT_REQUIRED'});
  await assert.rejects(page.uploadFiles('#file',['fixture.pdf']),{code:'GRANT_REQUIRED'});
  assert.equal(started,0);assert.equal(clicked,0);assert.equal(uploaded,0);
  current='fill';await assert.rejects(page.setChecked('#resume',true),{code:'GRANT_REQUIRED'});
  upload=true;await assert.rejects(page.uploadFiles('#file',['fixture.pdf']),{code:'GRANT_REQUIRED'});
  assert.equal(started,2);assert.equal(clicked,0);assert.equal(uploaded,0);
  upload=true;await page.setFileInputBySelector(['fixture.pdf'],'#file');assert.equal(uploaded,1);
});

test('authentication observation refuses stock native actions before they start',async()=>{
  let writes=0;
  const raw={goto:async()=>{},evaluate:async()=> 'https://portal.example.invalid/form',
    setChecked:async()=>writes++,uploadFiles:async()=>writes++};
  const page=protectedPage(raw,{origin:'https://portal.example.invalid',mode:async()=>'fill',
    observe:async()=>{throw Object.assign(Error('person needed'),{code:'PERSON_ONLY'});},
    build:x=>x,userCode:true,permission:async()=>true});
  await assert.rejects(page.setChecked('#code',true),{code:'PERSON_ONLY'});
  await assert.rejects(page.uploadFiles('#file',['fixture.pdf']),{code:'PERSON_ONLY'});
  assert.equal(writes,0);
});
