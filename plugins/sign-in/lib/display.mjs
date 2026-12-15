// Diagnostic evidence is not a site grant or a signed-in claim. This entrance never opens Chrome.
import path from 'node:path';
import {insist,local,remote,read,processStart,machineId} from './core.mjs';
import {siteAt} from './accounts.mjs';
export async function displayDiagnostic(file,name,a,site,{verify,start=processStart,usable}={}) {
  const [key]=siteAt(a,site);
  if(!local(a.machine))return remote(a,['display',name,'--site',key]);
  const base={account:name,site:key,holdingMachine:machineId(),status:'display-diagnostic'};
  const absent=(contextId,reason)=>({...base,contextId,display:{mode:'no-display',code:'CHROME_NO_DISPLAY',reason}});
  let proof;
  try{proof=await (verify||(async()=> (await import('../browser/ext-bridge.mjs')).verifyBridge(a.bridge)))();}
  catch(e){if(e.code!=='BRIDGE_NOT_RUNNING')throw e;return absent(null,'browser-not-running');}
  insist(proof.verified===true&&proof.name===a.bridge.name&&proof.port===a.bridge.port&&proof.contextId,'BRIDGE_UNVERIFIED','Display diagnostics need the configured browser context');
  let state;try{state=read(path.join(a.bridge.profileDir,'sign-in-display.json'));}catch(e){if(e.code!=='ENOENT')throw e;}
  const binding=state&&state.machine===base.holdingMachine&&state.pid===proof.pid&&state.start&&start(state.pid)===state.start;
  if(!binding)return absent(proof.contextId,'launch-receipt-unavailable');
  if(state.mode==='owned-virtual-display'){
    let server;try{server=read(state.server);}catch(e){if(e.code!=='ENOENT')throw e;}
    if(!server)return absent(proof.contextId,'owned-display-stopped');
    if(!server.start||start(server.pid)!==server.start)return absent(proof.contextId,'owned-display-stopped');
  }
  if(process.platform==='linux'&&state.mode!=='headless-fallback'){
    const env=state.env;
    if(!env||!await (usable||(async env=>(await import('../browser/linux-session.mjs')).realDisplay(env)))(env))return absent(proof.contextId,'display-unavailable');
  }
  return {...base,contextId:proof.contextId,display:{mode:state.mode,...(state.mode==='headless-fallback'?{code:'CHROME_HEADLESS_FALLBACK'}:{}),pid:state.pid,...(state.display?{name:state.display}:{})}};
}
