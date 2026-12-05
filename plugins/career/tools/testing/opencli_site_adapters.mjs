// Pinned OpenCLI discovery and execution against a single disposable fixture tab.
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const [root,clis,site,command,raw='{}']=process.argv.slice(2);
const load=name=>import(pathToFileURL(path.join(root,'dist/src',name+'.js')).href);
const {ensureUserCliCompatShims,discoverClis}=await load('discovery');
const {getRegistry}=await load('registry');
const {executeCommand}=await load('execution');
const {BrowserBridge}=await load('browser/bridge');
const {CDPBridge}=await load('browser/cdp');
await ensureUserCliCompatShims(path.dirname(clis));
await discoverClis(clis);
const cmd=getRegistry().get(site+'/'+command);
if(!cmd)throw Error('Generated adapter did not load');
const bridge=new CDPBridge();
BrowserBridge.prototype.connect=async function(opts){
  if(opts.contextId!=='fixture-context')throw Error('Wrong fixture context');
  const endpoint=process.env.CAREER_FIXTURE_CDP,target=process.env.CAREER_FIXTURE_TARGET;
  if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(endpoint||''))throw Error('Only fixture loopback is permitted');
  const tabs=await(await fetch(endpoint+'/json/list')).json();
  const tab=tabs.find(tab=>tab.id===target&&tab.type==='page');
  if(!tab)throw Error('Owned fixture target is gone');
  return bridge.connect({cdpEndpoint:tab.webSocketDebuggerUrl});
};
BrowserBridge.prototype.close=async()=>bridge.close();
try{
  const result=await executeCommand(cmd,JSON.parse(raw),false,{profile:'fixture-context',siteSession:'ephemeral',trace:'off'});
  process.stdout.write(JSON.stringify({command:site+'/'+command,result}));
}finally{await bridge.close();}
