import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {run,insist,local,processStart,locked,Refusal} from './core.mjs';
import {load} from './accounts.mjs';
import {TRANSPORT_MARK} from '../browser/private-opencli.mjs';

export const daemonFile=root=>path.join(root,'opencli/node_modules/@jackwener/opencli/dist/src/daemon.js');
async function processes(execute){
  const {stdout}=await execute('ps',['-ww','-axo','pid=,uid=,command=']);
  return stdout.split('\n').flatMap(line=>{const m=line.trim().match(/^(\d+)\s+(\d+)\s+(.+)$/);return m?[{pid:Number(m[1]),uid:Number(m[2]),command:m[3]}]:[];});
}
export async function installationDaemons(root,execute=run){
  const file=daemonFile(root);
  return (await processes(execute)).filter(p=>p.uid===process.getuid()&&p.command.endsWith(' '+file));
}
export async function assertPrivateMigration(file,root,execute=run){
  const rows=await processes(execute),accounts=fs.existsSync(file)?load(file).accounts:{};
  const source=fs.existsSync(daemonFile(root))?fs.readFileSync(daemonFile(root),'utf8'):'';
  const upgrading=!source.startsWith(TRANSPORT_MARK);
  for(const [name,a]of Object.entries(accounts)){
    if(!local(a.machine))continue;
    const browser=rows.find(p=>!p.command.includes('--type=')&&p.command.match(/(?:^| )--user-data-dir=(.*?)(?= --[a-z-]+(?:=| |$)| about:blank(?: |$)|$)/)?.[1]===a.bridge.profileDir);
    insist(!browser||!upgrading&&!/(?:^| )--remote-debugging-port(?:=| |$)/.test(browser.command),'LEGACY_CONTROL_RUNNING',`Close the ${name} login before upgrading: bridge-down ${name}. An unowned browser must be closed on its screen; its running transport cannot be migrated safely`);
  }
  if(upgrading){
    const daemons=await installationDaemons(root,execute);
    insist(!daemons.length,'LEGACY_DAEMON_RUNNING','This installation still has an older control daemon running. Run runtime-stop before setup; no transport was changed');
  }
  return 'No legacy browser or daemon control remains active';
}
export async function retireLegacyExtensions(file,root,chrome,{launch}={}){
  if(!fs.existsSync(file))return;
  const {withBrowser,loginOrigins,firstOpenDecision}=await import('./carry.mjs'),{browserCDP}=await import('../browser/opencli-bridge.mjs');
  const {profilePid}=await import('../browser/ext-bridge.mjs'),{keepSessions}=await import('./cookies.mjs'),guard=await import('./cookie-guard.mjs');
  const {bridgeWork}=await import('./bridge-lifecycle.mjs');
  for(const [name,a]of Object.entries(load(file).accounts)){
    if(!local(a.machine)||!fs.existsSync(path.join(a.bridge.profileDir,'Default')))continue;
    await locked(path.join(root,'locks',a.bridge.name),async()=>{
      insist(!await profilePid(a.bridge.profileDir),'LEGACY_CONTROL_RUNNING',`Close ${name} before migrating its extension`);
      insist(!bridgeWork(a).reasons.length,'BRIDGE_LEASED',`Finish active work for ${name} before migrating its extension`);
      insist(!['carry','sign-in-again'].includes(firstOpenDecision(a.bridge.profileDir).action),'CARRY_REQUIRED',`Carry the Chrome for Testing login ${name} before migrating its extension; its saved sign-ins must remain readable`);
      // Chrome writes preferences, extension state and session data even if a
      // later CDP command fails. Work on a private clone, then publish only after
      // the browser has stopped and the saved sign-ins have been checked.
      let step='copying the closed profile',moved=false,published=false,stage,profile,backup,failure;
      const original=a.bridge.profileDir;
      // Hold the rejecting proxy's port for the whole browser lifetime, so another
      // account cannot replace it with a proxy that forwards legacy control traffic.
      const sink=net.createServer(socket=>socket.destroy());
      try{
        stage=fs.mkdtempSync(path.join(path.dirname(original),'.private-control-'));
        profile=path.join(stage,'profile');backup=path.join(stage,'original');
        fs.cpSync(original,profile,{recursive:true,preserveTimestamps:true,mode:fs.constants.COPYFILE_FICLONE,filter:source=>{
          if(path.dirname(source)===original&&['SingletonLock','SingletonCookie','SingletonSocket','RunningChromeVersion','DevToolsActivePort'].includes(path.basename(source)))return false;
          insist(!fs.lstatSync(source).isSymbolicLink(),'PROFILE_SYMLINK',`Cannot migrate unexpected profile symbolic link ${path.relative(original,source)}`);
          return true;
        }});
        const snap=guard.snapshot(profile);
        await new Promise((resolve,reject)=>{sink.once('error',reject);sink.listen(0,'127.0.0.1',resolve);});
        step='opening the profile copy';
        await withBrowser(chrome,profile,endpoint=>browserCDP(endpoint,async transport=>{
          const send=async(method,params,sessionId)=>{step=method;return transport(method,params,sessionId);};
          // Let Chrome retire its persisted worker while all network access,
          // including implicit loopback bypass, is routed to an unusable proxy.
          const {pins}=await import('../browser/settings.mjs');
          const {targetId}=await send('Target.createTarget',{url:'about:blank',background:true}),{sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});
          const {id}=await send('Extensions.loadUnpacked',{path:fs.realpathSync(path.join(root,'opencli-extension',pins.extension.version))});
          await send('Extensions.uninstall',{id});
          await send('Storage.clearDataForOrigin',{origin:`chrome-extension://${id}`,storageTypes:'service_workers,cache_storage'},sessionId);
          const {extensions}=await send('Extensions.getExtensions');
          for(const e of extensions){
            // Only sign-in's own pinned extension folders, never a website or another extension.
            if(path.dirname(path.resolve(e.path))===fs.realpathSync(path.join(root,'opencli-extension'))){
              await send('Extensions.uninstall',{id:e.id});
              await send('Storage.clearDataForOrigin',{origin:`chrome-extension://${e.id}`,storageTypes:'service_workers,cache_storage'},sessionId);
            }
          }
          step='preserving saved sessions';await keepSessions(endpoint,loginOrigins(a),browserCDP);
          await send('Target.closeTarget',{targetId});
        }),{launch:async(binary,args,options)=>{
          const start=launch||(await import('../browser/launch.mjs')).launchChrome;
          return start(binary,[...args.filter(a=>a!=='--disable-extensions'),'--enable-unsafe-extension-debugging',`--proxy-server=http://127.0.0.1:${sink.address().port}`,'--proxy-bypass-list=<-loopback>'],options);
        }});
        step='checking saved sign-ins';
        insist(!guard.lost(profile,snap),'SIGN_INS_PROTECTED','Chrome could not preserve the saved sign-ins');
        guard.discard(snap);
        step='publishing the migrated profile';
        insist(!await profilePid(original),'LEGACY_CONTROL_RUNNING',`Close ${name} before publishing its migrated extension`);
        fs.renameSync(original,backup);moved=true;
        fs.renameSync(profile,original);published=true;
      }catch(e){
        if(moved&&!published){
          try{fs.renameSync(backup,original);moved=false;}
          catch(restore){throw new Refusal('EXTENSION_MIGRATION_RECOVERY',`Migration of ${name} failed at ${step}; its original profile is preserved at ${backup}: ${restore.message}`);}
        }
        failure=new Refusal('EXTENSION_MIGRATION_FAILED',`Migration of ${name} failed at ${step}: ${e.message}. Its original profile was left unchanged`,{login:name,step});
        throw failure;
      }finally{
        if(sink.listening)await new Promise(resolve=>sink.close(resolve));
        // If publication succeeded but cleanup is blocked, retain the private
        // backup. Never turn successful publication into a reported rollback.
        if(stage&&(!moved||published))try{fs.rmSync(stage,{recursive:true,force:true});}catch{if(failure)failure.message+=`; migration scratch could not be removed: ${stage}`;}
      }
    });
  }
}
export async function stopInstallationDaemon(root,proof,execute=run){
  const start=processStart(proof.pid);
  insist(start&&(await installationDaemons(root,execute)).some(p=>p.pid===proof.pid&&p.command===proof.command),'DAEMON_NOT_OWNED','Cannot identify this installation daemon; nothing was stopped');
  insist(processStart(proof.pid)===start,'DAEMON_NOT_OWNED','Daemon ownership changed; nothing was stopped');
  await execute('kill',['-TERM',String(proof.pid)]);
  const end=Date.now()+10000;
  while(processStart(proof.pid)===start){insist(Date.now()<end,'DAEMON_RUNNING','The owned daemon has not stopped');await new Promise(resolve=>setTimeout(resolve,100));}
}
