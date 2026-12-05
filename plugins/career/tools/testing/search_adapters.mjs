// Real pinned OpenCLI + sign-in boundary on an intercepted disposable browser.
import '../../../sign-in/tests/environment.mjs';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {pathToFileURL} from 'node:url';
import {withBrowser} from '../../../sign-in/lib/carry.mjs';
import {browserCDP} from '../../../sign-in/browser/opencli-bridge.mjs';
import {withAdapterBrowser} from '../../../sign-in/browser/adapter-runner.mjs';
import {browserContext} from '../../../sign-in/lib/browser-context.mjs';
import {runAdapter} from '../../../sign-in/lib/adapters.mjs';
import {atomicJSON} from '../../../sign-in/lib/core.mjs';
import {account} from '../../../sign-in/tests/support.mjs';
import {opencliDependency} from '../../../sign-in/tests/opencli-dependency.mjs';

const [packageRoot,chrome,clis,configuration]=process.argv.slice(2);
process.env.SIGN_IN_TEST_OPENCLI=packageRoot;
opencliDependency({skip:reason=>{throw Error(reason);}});
const load=name=>import(pathToFileURL(path.join(packageRoot,'dist/src',name+'.js')).href);
const {ensureUserCliCompatShims,discoverClis}=await load('discovery');
const {getRegistry}=await load('registry');
const {executeCommand}=await load('execution');
const {BrowserBridge}=await load('browser/bridge');
const {buildEvaluateExpression}=await load('browser/utils');
await ensureUserCliCompatShims(path.dirname(clis));await discoverClis(clis);
const fixture=JSON.parse(fs.readFileSync(configuration,'utf8'));
const root=path.dirname(configuration),file=path.join(root,'accounts.json'),profile=path.join(root,'profile');
const a=account(root,'jobs'),site=fixture.site,origin=fixture.origin;
a.bridge.profileDir=profile;a.primary=site;a.sites={[site]:{signInUrl:origin+'/',identity:{kind:'generic',url:origin+'/',expected:{}}}};
a.permissions=fixture.grant?[{site,action:'fill',resource:new URL(origin).host+'/',userWords:'I allow this fixture request',grantedAt:new Date().toISOString()}]:[];
atomicJSON(file,{version:1,accounts:{jobs:a}});
const requests=[];let tokenSentCorrectly=false,cookieHidden=false;
const token='fixture-request-secret-ABC123';
let result,error;
await withBrowser(chrome,profile,endpoint=>browserCDP(endpoint,async(send,on)=>{
  const {targetId}=await send('Target.createTarget',{url:'about:blank'});
  const {sessionId:sid}=await send('Target.attachToTarget',{targetId,flatten:true});
  await send('Page.enable',{},sid);
  const html=fixture.html||'<title>Fixture jobs</title><meta name="csrf-token" content="fixture-meta"><h1>Fixture jobs</h1>';
  on('Fetch.requestPaused',(paused,source)=>{
    if(source!==sid)return;
    const url=new URL(paused.request.url);
    requests.push({origin:url.origin,path:url.pathname,method:paused.request.method});
    let status=200,body,headers=[{name:'Content-Type',value:'application/json'}];
    if(url.origin===origin&&paused.resourceType==='Document'){
      body=html;headers=[{name:'Content-Type',value:'text/html'}];
    }else if(url.origin===origin&&fixture.apiPrefix&&url.pathname.startsWith(fixture.apiPrefix)){
      tokenSentCorrectly=paused.request.headers['csrf-token']===token;
      body=JSON.stringify(fixture.response||{}).replaceAll('__REFLECT_TOKEN__',token);
      if(fixture.redirect){status=302;headers.push({name:'Location',value:'https://outside.example.invalid/leak'});body='';}
    }else if(url.origin===origin&&url.pathname==='/favicon.ico'){
      status=204;body='';
    }else{
      send('Fetch.failRequest',{requestId:paused.requestId,errorReason:'BlockedByClient'},sid).catch(()=>{});return;
    }
    send('Fetch.fulfillRequest',{requestId:paused.requestId,responseCode:status,responseHeaders:headers,body:Buffer.from(body).toString('base64')},sid).catch(()=>{});
  });
  await send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]},sid);
  if(site==='linkedin')await send('Network.setCookie',{name:'JSESSIONID',value:'"'+token+'"',url:origin+'/',secure:true,httpOnly:true},sid);
  let loaded;
  on('Page.loadEventFired',(params,source)=>{if(source===sid&&loaded){const done=loaded;loaded=null;done();}});
  const evaluate=async(input,...args)=>{
    const response=await send('Runtime.evaluate',{expression:buildEvaluateExpression(input,args),awaitPromise:true,returnByValue:true},sid);
    if(response.exceptionDetails)throw Error('Fixture page evaluation failed');
    return response.result.value;
  };
  const raw={evaluate,goto:async url=>{
    let timer;
    const ready=new Promise((resolve,reject)=>{loaded=()=>{clearTimeout(timer);resolve();};timer=setTimeout(()=>reject(Error('Fixture navigation did not complete')),10000);});
    try{await send('Page.navigate',{url},sid);await ready;}finally{clearTimeout(timer);loaded=null;}
  },getActivePage:()=>targetId,tabs:async()=>[{page:targetId,url:await evaluate('location.href')}],
    setActivePage:id=>{if(id!==targetId)throw Error('Wrong fixture target');},wait:async()=>{
      if(await evaluate('document.readyState')!=='complete')throw Error('Fixture is not ready');
    }};
  BrowserBridge.prototype.connect=async opts=>{
    if(opts.contextId!=='fixture-context')throw Error('Wrong fixture profile');return raw;
  };
  BrowserBridge.prototype.close=async()=>{};
  const registry=getRegistry(),argv=[site,'search','fixture','--limit','1',...(site==='linkedin'?['--easy-apply','true']:[])];
  try{
    const receipt=await runAdapter(file,'jobs',a,site,argv,{registry,root,
      contextProof:(file,name,a,key)=>browserContext(file,name,a,key,{guard:async()=>{},prove:async()=>({name:'jobs',port:a.bridge.port,verified:true,contextId:'fixture-context'})}),
      withBrowser:(config,work)=>withAdapterBrowser(config,work,{module:load,cdp:async(port,work)=>work(send,on)}),
      execute:(cmd,kwargs,proof)=>executeCommand(cmd,kwargs,false,{profile:proof.contextId,siteSession:'ephemeral',trace:'off'})});
    result=receipt.data;
    cookieHidden=await evaluate('document.cookie')==='';
  }catch(failure){error={code:failure.code||'FIXTURE_ADAPTER_FAILED'};}
  await send('Target.closeTarget',{targetId});
}),{launch:async(binary,args,{stdio})=>{
  const child=spawn(binary,[...args,'--use-mock-keychain','--password-store=basic'],{stdio,detached:true,env:{...process.env,HOME:os.userInfo().homedir}});
  await new Promise((resolve,reject)=>{child.once('spawn',resolve);child.once('error',reject);});return {pid:child.pid};
}});
process.stdout.write(JSON.stringify({result,error,requests,tokenSentCorrectly,cookieHidden}));
