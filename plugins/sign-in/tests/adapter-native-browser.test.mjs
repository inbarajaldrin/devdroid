// Actual stock native methods under sign-in protection; no account or external page.
import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {temp} from './support.mjs';
import {chromeDependency} from './chrome-dependency.mjs';
import {opencliDependency} from './opencli-dependency.mjs';
import {opencliModule} from '../lib/adapters.mjs';
import {withBrowser} from '../lib/carry.mjs';
import {browserCDP} from '../browser/opencli-bridge.mjs';
import {protectedPage} from '../browser/adapter-runner.mjs';

test('stock checked and file methods enforce grants before native Chrome writes',async t=>{
  testProcesses(t);const chrome=chromeDependency(t);if(!chrome||!opencliDependency(t))return;
  const root=temp(t),file=path.join(root,'fixture.txt');fs.writeFileSync(file,'owned fixture bytes');
  const {BasePage}=await opencliModule('browser/base-page'),{buildEvaluateExpression}=await opencliModule('browser/utils');
  await withBrowser(chrome,path.join(root,'chrome-profile'),endpoint=>browserCDP(endpoint,async(send,on)=>{
    const origin='https://native.example.invalid';
    const {targetId}=await send('Target.createTarget',{url:'about:blank'});
    const {sessionId:sid}=await send('Target.attachToTarget',{targetId,flatten:true});
    on('Fetch.requestPaused',(p,source)=>{
      if(source!==sid)return;
      if(p.resourceType==='Document'&&p.request.url===origin+'/form'){
        const html='<title>Fixture</title><label><input id="resume" type="checkbox">Use this file</label><input id="file" type="file">';
        send('Fetch.fulfillRequest',{requestId:p.requestId,responseCode:200,responseHeaders:[{name:'Content-Type',value:'text/html'}],body:Buffer.from(html).toString('base64')},sid).catch(()=>{});
      }else send('Fetch.failRequest',{requestId:p.requestId,errorReason:'BlockedByClient'},sid).catch(()=>{});
    });
    await send('Page.enable',{},sid);await send('Fetch.enable',{patterns:[{urlPattern:'*'}]},sid);
    const writes=[];
    class Native extends BasePage{
      async evaluate(code,...args){
        const r=await send('Runtime.evaluate',{expression:buildEvaluateExpression(code,args),awaitPromise:true,returnByValue:true},sid);
        if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;
      }
      async goto(url){await send('Page.navigate',{url},sid);}
      async cdp(command,args){if(['DOM.setFileInputFiles','Input.dispatchMouseEvent'].includes(command))writes.push(command);return send(command,args,sid);}
    }
    const raw=new Native();await raw.goto(origin+'/form');
    const deadline=Date.now()+10000;
    while(!await raw.evaluate('document.readyState==="complete"&&!!document.querySelector("#file")')){
      assert.ok(Date.now()<deadline);await new Promise(resolve=>setTimeout(resolve,25));
    }
    let fill=false,upload=false;
    const page=protectedPage(raw,{origin,userCode:true,mode:async()=>fill?'fill':'read',observe:async()=>{},
      build:buildEvaluateExpression,permission:async action=>action==='upload'&&upload});
    await assert.rejects(page.setChecked('#resume',true),{code:'GRANT_REQUIRED'});
    await assert.rejects(page.uploadFiles('#file',[file]),{code:'GRANT_REQUIRED'});
    assert.deepEqual(writes,[]);assert.equal(await raw.evaluate('document.querySelector("#resume").checked'),false);
    assert.equal(await raw.evaluate('document.querySelector("#file").files.length'),0);
    fill=true;assert.equal((await page.setChecked('#resume',true)).checked,true);
    upload=true;const result=await page.uploadFiles('#file',[file]);
    assert.equal(result.uploaded,true);assert.equal(result.files,1);
    assert.equal(await raw.evaluate('document.querySelector("#file").files[0].name'),'fixture.txt');
    assert.equal(writes.filter(value=>value==='DOM.setFileInputFiles').length,1);
    await send('Target.closeTarget',{targetId});
  }),{launch:async(binary,args,{stdio})=>{
    const child=spawn(binary,[...args,'--use-mock-keychain','--password-store=basic','--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND'],
      {stdio,detached:true,env:{...process.env,HOME:os.userInfo().homedir}});
    await new Promise((resolve,reject)=>{child.once('spawn',resolve);child.once('error',reject);});return {pid:child.pid};
  }});
});
