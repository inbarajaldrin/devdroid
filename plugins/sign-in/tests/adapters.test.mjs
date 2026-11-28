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
test('setup verifies shipped hashes and preserves a user edit without an approval gate',t=>{
  const user=path.join(temp(t),'clis');
  const installed=installAdapters({user});assert.equal(installed[0].opencli,'2.0.3');
  const module=path.join(user,installed[0].directory,installed[0].entry);
  fs.appendFileSync(module,'\n// user code\n');
  assert.equal(installAdapters({user})[0].preservedUserCode,true);
  assert.ok(fs.readFileSync(module,'utf8').endsWith('// user code\n'));
  const root=temp(t);fs.cpSync(path.join(ROOT,'adapters'),path.join(root,'adapters'),{recursive:true});
  fs.appendFileSync(path.join(root,'adapters',installed[0].directory,installed[0].entry),'\nchanged');
  assert.throws(()=>installAdapters({root,user:path.join(root,'clis')}),{code:'ADAPTER_HASH'});
});

const realPackage=path.join(os.userInfo().homedir,'.devdroid/browser/opencli/node_modules/@jackwener/opencli');
test('OpenCLI discovery really applies user overrides then plugin overrides', {skip:!fs.existsSync(realPackage)&&'Install the pinned OpenCLI dependency to exercise discovery'},async t=>{
  fs.mkdirSync(path.dirname(packageRoot()),{recursive:true});
  if(!fs.existsSync(packageRoot()))fs.symlinkSync(realPackage,packageRoot());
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

// Load the real adapter with an isolated registry, preserving its actual browser functions and validator.
let adapterFixture;
async function fixture(){
  if(adapterFixture)return adapterFixture;
  const site=fs.readFileSync(path.join(ROOT,'adapters/grabcad/site.js'),'utf8');
  const registry=`export const Strategy={COOKIE:'cookie'};export const commands=[];export const cli=opts=>{commands.push(opts);return opts;};`;
  const uri=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');
  const registryURI=uri(registry),r=await import(registryURI);
  r.commands.length=0;
  const source=fs.readFileSync(path.join(ROOT,'adapters/grabcad/index.js'),'utf8').replace("'@jackwener/opencli/registry'",JSON.stringify(registryURI)).replace("'./site.js'",JSON.stringify(uri(site))).replace('fileURLToPath(import.meta.url)',JSON.stringify('/adapter/index.js'));
  const module=await import(uri(source));return adapterFixture={...module,commands:r.commands};
}
test('GrabCAD accepts only library model routes and observed folder queries; validates STEP and hashes provenance',async()=>{
  const adapter=await fixture();
  assert.equal(adapter.modelURL('sample-part-1'),'https://grabcad.com/library/sample-part-1');
  assert.equal(adapter.modelURL('https://grabcad.com/library/part/details?folder_id=123'),'https://grabcad.com/library/part/details?folder_id=123');
  for(const value of ['https://other.invalid/library/part','https://grabcad.com/library/new','https://grabcad.com/library/part?token=secret','https://grabcad.com/library/part#x','https://x@grabcad.com/library/part'])assert.throws(()=>adapter.modelURL(value),{code:'INVALID_MODEL_URL'});
  const selection={filename:'part.step',source_url:'https://grabcad.com/library/part',author:'Contributor',community_upload:true};
  for(const bytes of ['', '<!DOCTYPE html><p>login', '<html>not cad'])assert.throws(()=>adapter.validateDownload(Buffer.from(bytes),selection),{code:'INVALID_DOWNLOAD'});
  for(const bytes of ['wrong','ISO-10303-21;\ntruncated'])assert.throws(()=>adapter.validateDownload(Buffer.from(bytes),selection),{code:'INVALID_STEP'});
  const result=adapter.validateDownload(Buffer.from('ISO-10303-21;\nEND-ISO-10303-21;'),selection);
  assert.equal(result.author,'Contributor');assert.equal(result.bytes,31);assert.match(result.sha256,/^[a-f0-9]{64}$/);assert.ok(result.captured_at);
});
test('GrabCAD files descends exact nested folder names and only prepares an exact unambiguous file',async()=>{
  const adapter=await fixture(),cmd=adapter.commands.find(c=>c.name==='files');let depth=0;const waits=[];
  const levels=[{folders:[{index:0,name:'Parent'}],files:[]},{folders:[{index:0,name:'Child'}],files:[]},{folders:[],files:[{index:0,name:'part.step'},{index:1,name:'part.step.bak'}]}];
  const page={goto:async()=>{depth=0;},wait:async v=>waits.push(v),evaluate:async(code,arg)=>{
    if(typeof code==='string')return {authenticated:true,url:'https://grabcad.com/library/part',model_title:'Part',author:'Contributor',...levels[depth]};
    if(code.toString().includes('data-grabcad-folder')){depth++;return;}
    if(code.toString().includes('data-grabcad-file'))return;
    if(code.toString().includes('folder_path'))waits.push(arg);
    return true;
  }};
  const result=await cmd.func(page,{model:'part',folder:'["Parent","Child"]',file:'part.step'});
  assert.equal(depth,2);assert.equal(waits.length,2);assert.equal(result.download.filename,'part.step');assert.equal(result.download.author,'Contributor');
  await assert.rejects(cmd.func(page,{model:'part',folder:'parent'}),{code:'FOLDER_NOT_FOUND'});
  await assert.rejects(cmd.func(page,{model:'part',folder:'["Parent","Child"]',file:'part'}),{code:'FILE_NOT_FOUND'});
  levels[2].files.push({index:2,name:'part.step'});
  await assert.rejects(cmd.func(page,{model:'part',folder:'["Parent","Child"]',file:'part.step'}),{code:'FILE_NOT_FOUND'});
});
test('GrabCAD recognizes only the observed POST search payload for the current query and page',async()=>{
  const adapter=await fixture(),args={query:'relay',page:1},body={sort:'recent',time:'all_time',query:'relay',page:'1',per_page:'24'};
  const request={method:'POST',url:'https://grabcad.com/community/api/v1/models',postData:new URLSearchParams(body).toString()};
  assert.equal(adapter.readRequest('search',args,request),true);
  assert.equal(adapter.readRequest('search',args,{...request,postData:JSON.stringify({...body,per_page:null})}),true);
  assert.equal(adapter.readRequest('files',args,request),false);
  for(const delta of [{query:'other'},{page:'2'},{per_page:'0'},{per_page:'101'},{title:'create model'}])assert.equal(adapter.readRequest('search',args,{...request,postData:JSON.stringify({...body,...delta})}),false);
  assert.equal(adapter.readRequest('search',args,{...request,url:'https://other.invalid/community/api/v1/models'}),false);
  assert.equal(requestAllowed({resourceType:'XHR',request},'https://grabcad.com',true,'main',r=>adapter.readRequest('search',args,r)),true);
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
