import path from 'node:path';
import {spawn} from 'node:child_process';
import {ROOT,read,locations,settings,installedVersion,compare} from './common.mjs';

// Startup only reads a tiny local cache and launches a detached checker.
try {
  const config=settings();
  if(config.checkUpdates!==false&&!/^(1|true|yes)$/i.test(process.env.DEVDROID_NO_UPDATE_CHECK||'')){
    const cached=read(path.join(locations().cache,'update.json'),{}),result=cached.result;
    const cachedKey=cached.key&&JSON.parse(cached.key);
    if(result&&cachedKey&&cachedKey[1]===config.channel&&cachedKey[2]===(config.ref||'')&&Date.now()-cached.checkedAt<86400000&&result.installed===installedVersion()&&compare(result.latest,result.installed)>0){
      const command=process.env.CODEX_HOME||process.env.PLUGIN_ROOT?'$devdroid:update':'/devdroid:update';
      console.log(JSON.stringify({systemMessage:`devdroid v${result.latest} is available (you have v${result.installed}). Run ${command}`}));
    }
    const child=spawn(process.execPath,[path.join(ROOT,'scripts/check.mjs')],{detached:true,stdio:'ignore',windowsHide:true});
    child.on('error',()=>{});child.unref();
  }
}catch{/* Update hints never prevent a session from opening. */}
