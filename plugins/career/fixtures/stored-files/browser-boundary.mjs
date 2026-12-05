// Test-only external process: stock pinned OpenCLI, disposable Chrome, loopback HTML.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import {once} from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import readline from 'node:readline';
import {pathToFileURL} from 'node:url';

const [packageRoot,chromePath,scratch,layer,html]=process.argv.slice(2);
const module=name=>import(pathToFileURL(path.join(packageRoot,'dist/src',name+'.js')).href);
const profile=path.join(scratch,'chrome-profile');fs.mkdirSync(profile,{recursive:true});
const server=http.createServer((req,res)=>{res.writeHead(200,{'Content-Type':'text/html'});res.end(fs.readFileSync(html));});
server.listen(0,'127.0.0.1');await once(server,'listening');
const origin=`http://127.0.0.1:${server.address().port}`;
const args=['--headless=new','--use-mock-keychain','--password-store=basic','--no-first-run',
  '--no-default-browser-check','--disable-background-networking','--disable-component-update',
  '--disable-default-apps','--disable-extensions','--disable-sync',
  '--remote-debugging-port=0',`--user-data-dir=${profile}`,origin+'/jobs/application-settings/'];
// Chrome needs real OS HOME; only its disposable user-data-dir is used.
const chrome=spawn(chromePath,args,{env:{...process.env,HOME:os.userInfo().homedir},stdio:'ignore'});
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(condition){
  const deadline=Date.now()+10000;
  while(!await condition()){
    assert.equal(chrome.exitCode,null,'Chrome exited before readiness');
    assert.ok(Date.now()<deadline,'Chrome condition timed out');await sleep(25);
  }
}
let bridge;
async function close(){
  if(bridge)await bridge.close().catch(()=>{});
  chrome.kill('SIGTERM');
  if(chrome.exitCode===null&&chrome.signalCode===null)await Promise.race([once(chrome,'exit'),sleep(3000)]);
  if(chrome.exitCode===null&&chrome.signalCode===null)chrome.kill('SIGKILL');
  server.closeAllConnections();server.close();
}
try{
  const active=path.join(profile,'DevToolsActivePort');await until(()=>fs.existsSync(active));
  const port=fs.readFileSync(active,'utf8').split('\n')[0];
  process.env.OPENCLI_CDP_ENDPOINT=`http://127.0.0.1:${port}`;
  delete process.env.OPENCLI_PROFILE;delete process.env.OPENCLI_SITE_SLOTS;
  const {CDPBridge}=await module('browser/cdp');bridge=new CDPBridge();
  const page=await bridge.connect({cdpEndpoint:process.env.OPENCLI_CDP_ENDPOINT});
  await until(()=>page.evaluate('document.readyState==="complete"&&!!document.querySelector("#resume-upload-button")'));
  const {getRegistry}=await module('registry');
  await import(pathToFileURL(path.join(layer,'stored-file-state.js')).href);
  await import(pathToFileURL(path.join(layer,'stored-file-action.js')).href);
  const {executeCommand}=await module('execution');
  const commands=getRegistry();
  const run=(name,input)=>executeCommand(commands.get('linkedin/'+name),input,false,{trace:'off',siteSession:'ephemeral'});
  const context={site:'linkedin',account:'local-fixture-only',proof:'disposable-chrome:'+chrome.pid+':'+randomUUID()};
  let scope='account';
  console.log(JSON.stringify({ready:true,context,chrome_args:args,chrome_home:os.userInfo().homedir,opencli:JSON.parse(fs.readFileSync(path.join(packageRoot,'package.json'))).version}));
  for await(const line of readline.createInterface({input:process.stdin,crlfDelay:Infinity})){
    const input=JSON.parse(line);
    try{
      let data;
      if(input.op==='context')data=context;
      else if(input.op==='scope'){scope=input.scope;data=true;}
      else if(input.op==='observe')data=await run('stored-file-state',{scope});
      else if(input.op==='upload')data=await run('stored-file-action',{scope,action:'upload',path:input.path});
      else if(input.op==='select')data=await run('stored-file-action',{scope,action:'select',card:JSON.stringify(input.card)});
      // Fixture controls author adversarial DOM, never product code or real websites.
      else if(input.op==='fixture')data=await page.evaluate(input.script);
      else if(input.op==='close'){console.log(JSON.stringify({ok:true,data:true}));break;}
      else throw Error('Unknown fixture boundary operation');
      console.log(JSON.stringify({ok:true,data}));
    }catch(error){console.log(JSON.stringify({ok:false,code:error.code||'BOUNDARY_ERROR',error:error.message}));}
  }
}finally{process.stdin.destroy();await close();}
