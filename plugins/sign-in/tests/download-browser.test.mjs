import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import {spawn} from 'node:child_process';
import {chromeDependency} from './chrome-dependency.mjs';
import {browserCDP,devtoolsPipe} from '../browser/opencli-bridge.mjs';
import {startCDP} from '../browser/private-cdp.mjs';
import {privateDownload} from '../lib/download.mjs';
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(work){const end=Date.now()+15000;while(Date.now()<end){const value=await work().catch(()=>false);if(value)return value;await sleep(50);}throw Error('Synthetic browser fixture did not become ready');}

test('real Chrome captures iframe/blob downloads and refuses foreign or late downloads without normal-directory fallout',async t=>{
  const chrome=chromeDependency(t);if(!chrome)return;
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'private-download-browser-')),profile=path.join(root,'profile'),normal=path.join(root,'normal-downloads');fs.mkdirSync(path.join(profile,'Default'),{recursive:true});fs.mkdirSync(normal);
  fs.writeFileSync(path.join(profile,'Default','Preferences'),JSON.stringify({download:{default_directory:normal,prompt_for_download:false}}));
  const pipe=devtoolsPipe();
  const child=spawn(chrome,['--headless=new',`--user-data-dir=${profile}`,'--remote-debugging-pipe','--no-first-run','--no-default-browser-check','--use-mock-keychain','--password-store=basic','about:blank'],{stdio:['ignore','ignore','ignore',...pipe.stdio],detached:true});
  let guardPid;
  t.after(async()=>{const stopped=new Promise(r=>child.exitCode!==null?r():child.once('exit',r));try{process.kill(-child.pid);}catch{}await stopped;if(guardPid)await until(async()=>{try{process.kill(guardPid,0);return false;}catch{return true;}});fs.rmSync(root,{recursive:true,force:true,maxRetries:20,retryDelay:100});});
  const port=19345;await startCDP(port,pipe,child.pid);pipe.close();
  const a={bridge:{port}};
  await browserCDP(port,async(send,on)=>{
    const create=async()=>{
      const {targetId}=await send('Target.createTarget',{url:'about:blank'}),{sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});
      await send('Page.enable',{},sessionId);
      const code=`document.body.innerHTML='<iframe></iframe>';const f=document.querySelector('iframe');f.contentDocument.body.innerHTML='<button>Export fixture</button>';f.contentWindow.offer=()=>{const a=f.contentDocument.createElement('a');a.href=f.contentWindow.URL.createObjectURL(new f.contentWindow.Blob(['synthetic fixture only'],{type:'application/octet-stream'}));a.download='fixture.bin';f.contentDocument.body.append(a);a.click();};true;`;
      await send('Runtime.evaluate',{expression:code,returnByValue:true},sessionId);return {targetId,sessionId};
    };
    const selected=await create(),other=await create();
    const offer=tab=>send('Runtime.evaluate',{expression:`document.querySelector('iframe').contentWindow.offer()`,userGesture:true,returnByValue:true},tab.sessionId);
    const deps={root,timeout:10000,care:async()=>({found:true,targetId:selected.targetId}),drive:()=>offer(selected)};
    const out=path.join(root,'owned.bin');await privateDownload('fixture','work',a,{session:'synthetic',click:'Export fixture',to:out},deps);assert.equal(fs.statSync(out).mode&0o777,0o600);
    const guardFile=path.join(root,'download-guards',`${port}.json`);guardPid=JSON.parse(fs.readFileSync(guardFile)).pid;
    await assert.rejects(privateDownload('fixture','work',a,{session:'synthetic',click:'Export fixture',to:path.join(root,'foreign.bin')},{...deps,drive:()=>offer(other)}),{code:'DOWNLOAD_UNRELATED'});
    guardPid=JSON.parse(fs.readFileSync(guardFile)).pid;
    const takes=fs.readdirSync(path.join(root,'private-downloads'));assert.equal(takes.length,1);const take=path.join(root,'private-downloads',takes[0]);assert.ok(fs.readdirSync(take).some(name=>fs.statSync(path.join(take,name)).size>0));
    let late;
    const canceled=new Promise(resolve=>on('Page.downloadProgress',(p,source)=>{if(source===other.sessionId&&p.state==='canceled'){late=p;resolve();}}));
    await offer(other);await Promise.race([canceled,sleep(5000).then(()=>{throw Error('Persistent guard did not deny the late fixture download');})]);assert.equal(late.state,'canceled');assert.deepEqual(fs.readdirSync(normal),[]);
  },{timeout:15000});
});
