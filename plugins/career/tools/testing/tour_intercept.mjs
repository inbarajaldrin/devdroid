// Test-only public-origin responses on the reader fixture's existing owned tab.
// The stock CDP bridge supplies transport; this helper never launches Chrome.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [packageRoot,configuration]=process.argv.slice(2);
const fixture=JSON.parse(fs.readFileSync(configuration,'utf8'));
const endpoint=process.env.CAREER_FIXTURE_CDP,target=process.env.CAREER_FIXTURE_TARGET;
if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(endpoint||''))throw Error('Only the owned loopback CDP endpoint is permitted');
const urls=[fixture.source_url,fixture.application_url,fixture.confirmation_url];
if(urls.some(value=>typeof value!=='string'||new URL(value).protocol!=='https:'))throw Error('Declare exact synthetic HTTPS URLs');
const tabs=await(await fetch(endpoint+'/json/list')).json();
const owned=tabs.find(tab=>tab.id===target&&tab.type==='page');
if(!owned)throw Error('The owned fixture target is missing');
const {CDPBridge}=await import(pathToFileURL(path.join(packageRoot,'dist/src/browser/cdp.js')).href);
const bridge=new CDPBridge(),page=await bridge.connect({cdpEndpoint:owned.webSocketDebuggerUrl});
const requests=[];
let stop;
const stopped=new Promise(resolve=>{stop=resolve;});
const origins=new Set(urls.map(value=>new URL(value).origin));
bridge.on('Fetch.requestPaused',paused=>{
  (async()=>{
    const {url,method,postData}=paused.request;
    const row={url,method,postData:postData||''};requests.push(row);
    let body,code=200;
    if(url===fixture.source_url&&method==='GET')body=fixture.source_html;
    else if(url===fixture.application_url&&method==='GET')body=fixture.application_html;
    else if(url===fixture.confirmation_url&&method==='POST')body='<h1>Application received.</h1>';
    else if(origins.has(new URL(url).origin)&&new URL(url).pathname==='/favicon.ico'){body='';code=204;}
    else row.blocked=true;
    fs.writeFileSync(fixture.log,JSON.stringify(requests));
    if(row.blocked)return page.cdp('Fetch.failRequest',{requestId:paused.requestId,errorReason:'BlockedByClient'});
    await page.cdp('Fetch.fulfillRequest',{requestId:paused.requestId,responseCode:code,
      responseHeaders:[{name:'Content-Type',value:'text/html; charset=utf-8'}],body:Buffer.from(body).toString('base64')});
  })().catch(error=>{process.stderr.write(String(error)+'\n');process.exitCode=1;stop();});
});
try{
  await page.cdp('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});
  process.stdout.write(JSON.stringify({ready:true,target})+'\n');
  process.stdin.once('data',stop);process.stdin.once('end',stop);
  await stopped;
  await page.cdp('Fetch.disable').catch(()=>{});
}finally{await bridge.close();}
