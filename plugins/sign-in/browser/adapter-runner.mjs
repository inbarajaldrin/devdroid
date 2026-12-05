// The browser boundary is independent of adapter declarations and page-specific selectors.
import {createRequire} from 'node:module';
import path from 'node:path';
import {insist,Refusal,redactSecrets} from '../lib/core.mjs';
import {packageRoot,opencliModule} from '../lib/adapters.mjs';
import {load} from '../lib/accounts.mjs';
import {expression} from './identity.mjs';
import {runScript,arm,report} from './guard.mjs';
import {browserCDP} from './opencli-bridge.mjs';
import {createRequestGateway} from './adapter-request.mjs';

export async function parseAdapter(cmd,args){
  const require=createRequire(path.join(packageRoot(),'package.json'));
  const {Command}=require('commander'),p=new Command().exitOverride().allowExcessArguments(false);
  p.configureOutput({writeErr:()=>{},writeOut:()=>{}});
  for(const arg of cmd.args){
    if(arg.positional)p.argument(arg.required?'<'+arg.name+'>':'['+arg.name+']');
    else p.option('--'+arg.name+(arg.type==='boolean'?' [value]':' <value>'));
  }
  try{p.parse(args,{from:'user'});}catch{throw new Refusal('ADAPTER_ARGS','Arguments do not match the effective adapter command');}
  const values=p.opts(),kwargs={};let i=0;
  for(const arg of cmd.args){const v=arg.positional?p.args[i++]:values[arg.name.replace(/-([a-z])/g,(_,c)=>c.toUpperCase())];if(v!==undefined)kwargs[arg.name]=v;}
  return (await opencliModule('execution')).prepareCommandArgs(cmd,kwargs);
}
export function onOrigin(value,origin){
  let u;try{u=new URL(value);}catch{}
  insist(u?.protocol==='https:'&&!u.username&&!u.password&&u.origin===origin,'ADAPTER_ORIGIN','Adapter navigation left the verified origin');
  return u;
}
export function grantedAt(permissions,key,url,action='fill'){
  const u=new URL(url),place=u.host+u.pathname;
  return permissions.some(p=>!p.via&&p.site===key&&p.action===action&&typeof p.resource==='string'&&p.resource.replace(/^https:\/\//,'').length>u.host.length&&place.startsWith(p.resource.replace(/^https:\/\//,'')));
}
export function requestAllowed(p,origin,readOnly,mainFrameId,readRequest=()=>false){
  if(p.resourceType==='Document'&&(!mainFrameId||p.frameId===mainFrameId)){try{if(new URL(p.request.url).origin!==origin)return false;}catch{return false;}}
  return !readOnly||['GET','HEAD','OPTIONS'].includes(p.request.method.toUpperCase())||new URL(p.request.url).origin===origin&&readRequest(p.request)===true;
}
export function protectedPage(raw,{origin,mode,observe,build,blocked=[],evaluate=raw.evaluate.bind(raw),userCode=false,permission=async()=>false,request,sanitize=redactSecrets}){
  const goto=raw.goto.bind(raw);
  const location=async()=>onOrigin(await evaluate('location.href'),origin);
  const evalGuard=async(input,...args)=>{
    await location();await observe(evaluate);
    const result=JSON.parse(await evaluate(runScript('return await ('+build(input,args)+');',await mode())));
    await location();await observe(evaluate);
    insist(!result.blocked.length,'ADAPTER_BOUNDARY','Adapter attempted a page action outside the login grants: '+[...new Set(result.blocked)].slice(0,3).join('; '));
    insist(!blocked.length,'ADAPTER_BOUNDARY','Adapter attempted a forbidden browser request');
    insist(!result.error,'ADAPTER_EVALUATION','Adapter page evaluation failed: '+redactSecrets(result.error));
    return result.result;
  };
  const uploadNative=async work=>{
    await location();await observe(evaluate);
    const here=await location();
    insist(await permission('upload',here.href),'GRANT_REQUIRED','Upload needs the person’s standing grant for this part of the site');
    try{return await work();}finally{await location();await observe(evaluate);}
  };
  let page;
  const nativeView=new Proxy(raw,{get(target,key){
    if(key==='evaluate'||key==='evaluateOnce')return evalGuard;
    if(key==='evaluateWithArgs')return (code,args)=>{
      const declarations=Object.entries(args).map(([name,value])=>{
        insist(/^[a-zA-Z_$][a-zA-Z0-9_$]*$/.test(name),'ADAPTER_ARGS','Native helper argument names must be identifiers');
        return 'const '+name+'='+JSON.stringify(value)+';';
      }).join('\n');
      return evalGuard('(async()=>{'+declarations+'\nreturn await ('+code+');})()');
    };
    if(key==='click')return page.click;
    if(key==='setFileInput'&&typeof target[key]==='function')return (...args)=>uploadNative(()=>target[key](...args));
    if(key==='cdp'&&typeof target[key]==='function')return (command,...args)=>command==='DOM.setFileInputFiles'?
      uploadNative(()=>target[key](command,...args)):target[key](command,...args);
    return Reflect.get(target,key);
  }});
  page=new Proxy(raw,{get(target,k){
    if(k==='evaluate'||k==='evaluateOnce')return evalGuard;
    if(k==='request')return async(input,options)=>{
      await location();await observe(evaluate);
      insist(typeof request==='function','ADAPTER_REQUEST_UNAVAILABLE','This browser does not provide protected read requests');
      const result=await request(input,options);await location();await observe(evaluate);return result;
    };
    if(['readNetworkCapture','networkRequests','getNetworkRequests'].includes(k)&&typeof target[k]==='function')return async(...args)=>sanitize(await target[k](...args));
    if(k==='goto')return async(url,options)=>{onOrigin(url,origin);await goto(url,options);await location();await observe(evaluate);insist(!blocked.length,'ADAPTER_BOUNDARY','Adapter attempted a forbidden browser request');};
    if(userCode&&k==='newTab')return async(url=origin)=>{onOrigin(url,origin);const id=await raw.newTab(url);raw.setActivePage(id);await location();await observe(evaluate);return id;};
    if(userCode&&(k==='selectTab'||k==='setActivePage'))return async id=>{await raw.selectTab(id);await location();await observe(evaluate);};
    if(userCode&&k==='closeTab')return raw.closeTab.bind(raw);
    if(userCode&&k==='setFileInput')return (...args)=>uploadNative(()=>raw.setFileInput(...args));
    if(userCode&&k==='evaluateInFrame')return async(code,index)=>{
      const frames=await raw.frames(),frame=frames.find(f=>f.index===index);
      onOrigin(frame?.url,origin);
      const read=js=>raw.evaluateInFrame(js,index);await observe(read);
      const result=JSON.parse(await read(runScript('return await ('+build(code,[])+');',await mode(frame.url))));
      onOrigin(await read('location.href'),origin);await observe(read);
      insist(!result.blocked.length,'ADAPTER_BOUNDARY','Frame script attempted an action outside its grants');
      insist(!result.error,'ADAPTER_EVALUATION','Adapter frame evaluation failed');return result.result;
    };
    if(['getCookies','cdp','evaluateInFrame','newTab','setActivePage','selectTab','closeTab','setFileInput'].includes(k))return ()=>{throw new Refusal('ADAPTER_BOUNDARY','Use drive for browser control outside the adapter page');};
    const value=Reflect.get(target,k);
    if(typeof value!=='function')return value;
    if(['uploadFiles','setFileInputBySelector'].includes(k))return (...args)=>uploadNative(()=>value.apply(nativeView,args));
    // Inherited semantic actions use this.evaluate, so they pass the same guard as page scripts.
    if(['click','clickWithQuads','insertText','pressKey','typeText','fillText','check','uncheck','setChecked','selectOption','drag'].includes(k))return async(...args)=>{
      await location();await observe(evaluate);const m=await mode();insist(m==='fill','GRANT_REQUIRED','This page action needs the person’s standing grant');
      await evaluate(arm(m));try{return await value.apply(k==='setChecked'?nativeView:target,args);}finally{await location();await observe(evaluate);const b=JSON.parse(await evaluate(report));insist(!b.length,'PERSON_ONLY','Password and code fields belong to the person');}
    };
    return value.bind(new Proxy(target,{get(t,key){if(key==='evaluate'||key==='evaluateOnce')return evalGuard;return Reflect.get(t,key);}}));
  }});
  return page;
}
export async function withAdapterBrowser({a,s,key,file,name,cmd,proof,trusted,judge,readRequest},work,{module:moduleLoader=opencliModule,cdp=browserCDP}={}){
  const {BrowserBridge}=await moduleLoader('browser/bridge'),{buildEvaluateExpression}=await moduleLoader('browser/utils');
  const original=BrowserBridge.prototype.connect,origin=new URL(s.identity.url).origin;
  const sessions=[],blocked=[];
  const routingKeys=['OPENCLI_CDP_ENDPOINT','OPENCLI_SITE_SLOTS'],routing=Object.fromEntries(routingKeys.map(k=>[k,process.env[k]]));
  for(const k of routingKeys)delete process.env[k];
  return cdp(a.bridge.port,async(send,on)=>{
    on('Fetch.requestPaused',(p,sid)=>{
      const state=sessions.find(v=>v.sid===sid);if(!state)return;
      const permissions=load(file).accounts[name]?.permissions||[];
      // The site's own renderer shares this network target. Its requests retain the person's grants;
      // the adapter's declared-read script is separately guarded in its isolated JavaScript world.
      const readOnly=!grantedAt(permissions,key,state.url);
      let allowed=false;try{allowed=requestAllowed(p,origin,readOnly,state.mainFrameId,readRequest);}catch{}
      if(!allowed&&p.resourceType==='Document'&&p.frameId===state.mainFrameId)blocked.push('navigation');
      send(allowed?'Fetch.continueRequest':'Fetch.failRequest',allowed?{requestId:p.requestId}:{requestId:p.requestId,errorReason:'BlockedByClient'},sid).catch(()=>{});
    });
    BrowserBridge.prototype.connect=async function(opts){
      insist(opts.contextId===proof.contextId,'ADAPTER_PROFILE','Adapter selected a different browser profile');
      const raw=await original.call(this,opts);
      // A fixed expression acquires a blank adapter lease; OpenCLI navigation only accepts HTTP(S).
      await raw.evaluate('true');
      const targets=await raw.tabs();
      insist(targets.length===1&&targets[0].page,'ADAPTER_TAB_UNKNOWN','Cannot identify the adapter lease tab');
      raw.setActivePage(targets[0].page);
      const mode=async url=>{
        const here=url||await raw.evaluate('location.href');
        return cmd.access==='read'&&trusted?'read':grantedAt(load(file).accounts[name]?.permissions||[],key,here)?'fill':'read';
      };
      let evaluate;
      if(trusted){
        const targetId=raw.getActivePage(),{sessionId:sid}=await send('Target.attachToTarget',{targetId,flatten:true});
        const frame=(await send('Page.getFrameTree',{},sid)).frameTree.frame;
        const state={sid,url:s.identity.url,mainFrameId:frame.id};sessions.push(state);
        on('Page.frameNavigated',(p,eventSid)=>{if(eventSid===sid&&!p.frame.parentId)state.url=p.frame.url;});
        await send('Page.enable',{},sid);
        await send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]},sid);
        // A separate JavaScript world shares the DOM but not the site's prototypes or globals. The page's
        // own rendering and timers keep working while only adapter scripts run under the page guard.
        evaluate=async(input,...args)=>{
          const {executionContextId}=await send('Page.createIsolatedWorld',{frameId:state.mainFrameId,worldName:'sign-in-adapter'},sid);
          const result=await send('Runtime.evaluate',{expression:buildEvaluateExpression(input,args),contextId:executionContextId,awaitPromise:true,returnByValue:true},sid);
          insist(!result.exceptionDetails,'ADAPTER_EVALUATION','Adapter evaluation failed in its page world');
          return result.result.value;
        };
      }
      const observe=async evaluate=>{
        const page=await evaluate(expression({kind:'generic',url:s.identity.url,expected:s.identity.kind==='generic'?s.identity.expected:{}}));
        if(s.identity.kind==='generic'&&proof.status!=='browser-context')judge(s.identity,page,{taskPage:true});
        else (await import('../lib/sign-in.mjs')).genericObservation(page,s.identity);
      };
      let requestSession;
      const requestTarget=async()=>{
        if(!requestSession){
          const targetId=raw.getActivePage();
          const {sessionId:sid}=await send('Target.attachToTarget',{targetId,flatten:true});
          requestSession=sid;sessions.push({sid,url:s.identity.url});
        }
        const {frameTree}=await send('Page.getFrameTree',{},requestSession);
        onOrigin(frameTree.frame.url,origin);
        return {sid:requestSession,frameId:frameTree.frame.id};
      };
      const gateway=createRequestGateway({origin,
        assertPage:async()=>onOrigin(await raw.evaluate('location.href'),origin),
        readCookies:async url=>{const {sid}=await requestTarget();return (await send('Network.getCookies',{urls:[url]},sid)).cookies||[];},
        perform:async options=>{
          const {sid,frameId}=await requestTarget();
          const {executionContextId}=await send('Page.createIsolatedWorld',{frameId,worldName:'sign-in-read-request'},sid);
          const expression='(async()=>{const response=await fetch('+JSON.stringify(options.url)+','+JSON.stringify(options)+');return {status:response.status,url:response.url,redirected:response.redirected,text:await response.text()};})()';
          const result=await send('Runtime.evaluate',{expression,contextId:executionContextId,awaitPromise:true,returnByValue:true},sid);
          insist(!result.exceptionDetails,'ADAPTER_REQUEST_FAILED','The protected read request failed');return result.result.value;
        }});
      const page=protectedPage(raw,{origin,mode,observe,build:buildEvaluateExpression,blocked,userCode:!trusted,
        request:gateway.request,sanitize:gateway.sanitize,
        permission:async(action,url)=>grantedAt(load(file).accounts[name]?.permissions||[],key,url,action),...(evaluate?{evaluate}:{})});
      await page.goto(s.identity.url);
      return page;
    };
    try{const result=await work();insist(!blocked.length,'ADAPTER_BOUNDARY','Adapter attempted a forbidden browser request');return result;}
    finally{BrowserBridge.prototype.connect=original;for(const {sid}of sessions){await send('Fetch.disable',{},sid).catch(()=>{});await send('Target.detachFromTarget',{sessionId:sid}).catch(()=>{});}}
  },{timeout:120000}).finally(()=>{for(const k of routingKeys){if(routing[k]===undefined)delete process.env[k];else process.env[k]=routing[k];}});
}
