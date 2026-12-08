import { realpathSync } from 'node:fs';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {read,write,locations,settings as loadSettings,installedVersion,marketplaceSource,latestRelease,compare} from './common.mjs';

export async function checkUpdate({installed=installedVersion(),repo,cache=locations().cache,settings:config=loadSettings(),env=process.env,fetcher=fetch,now=Date.now(),force=false}={}) {
  if(config.checkUpdates===false||/^(1|true|yes)$/i.test(env.DEVDROID_NO_UPDATE_CHECK||''))return null;
  let lock,owned=false;
  try {
    repo=config.source||repo||marketplaceSource(env).repo;
    const key=JSON.stringify([repo,config.channel||'stable',config.ref||'',installed]);
    const file=path.join(cache,'update.json'),previous=read(file,{});
    if(!force&&previous.key===key&&now>=previous.checkedAt&&now-previous.checkedAt<86400000)return previous.result||null;
    fs.mkdirSync(cache,{recursive:true,mode:0o700});
    lock=path.join(cache,'check.lock');
    try{fs.mkdirSync(lock);owned=true;}catch(e){if(e.code==='EEXIST'){if(Date.now()-fs.statSync(lock).mtimeMs>60000)fs.rmSync(lock,{recursive:true,force:true});return null;}throw e;}
    // Record attempts too: an offline machine must not retry on every session start.
    write(file,{key,checkedAt:now,result:null});
    const release=await latestRelease({repo,settings:{channel:'stable',...config},fetcher,env});
    if(!release)return null;
    const result={installed,latest:release.latest,update_available:compare(release.latest,installed)>0};
    write(file,{key,checkedAt:now,result});return result;
  } catch {return null;}
  finally {if(owned)try{fs.rmdirSync(lock);}catch{/* cache cleanup must stay silent */}}
}
if(process.argv[1]&&realpathSync(fileURLToPath(import.meta.url))===realpathSync(path.resolve(process.argv[1]))){
  const result=await checkUpdate();
  if(process.argv.includes('--notice')&&result?.update_available){
    const command=process.env.PLUGIN_ROOT||process.env.CODEX_THREAD_ID?'$devdroid:update':'/devdroid:update';
    console.log(JSON.stringify({systemMessage:`devdroid v${result.latest} is available (you have v${result.installed}). Run ${command}`}));
  }
}
