import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {run,insist,local,processStart,locked} from './core.mjs';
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
      const snap=guard.snapshot(a.bridge.profileDir);
      // Hold the rejecting proxy's port for the whole browser lifetime, so another
      // account cannot replace it with a proxy that forwards legacy control traffic.
      const sink=net.createServer(socket=>socket.destroy());
      await new Promise((resolve,reject)=>{sink.once('error',reject);sink.listen(0,'127.0.0.1',resolve);});
      try{
        await withBrowser(chrome,a.bridge.profileDir,endpoint=>browserCDP(endpoint,async transport=>{
          const send=async(method,params,sessionId)=>{try{return await transport(method,params,sessionId);}catch(e){e.message=method+': '+e.message;throw e;}};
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
          await keepSessions(endpoint,loginOrigins(a),browserCDP);
          await send('Target.closeTarget',{targetId});
        }),{launch:async(binary,args,options)=>{
          const start=launch||(await import('../browser/launch.mjs')).launchChrome;
          return start(binary,[...args.filter(a=>a!=='--disable-extensions'),'--enable-unsafe-extension-debugging',`--proxy-server=http://127.0.0.1:${sink.address().port}`,'--proxy-bypass-list=<-loopback>'],options);
        }});
        const why=guard.lost(a.bridge.profileDir,snap);
        if(why){guard.restore(a.bridge.profileDir,snap);throw Object.assign(new Error('Saved sign-ins were protected during extension migration'),{code:'SIGN_INS_PROTECTED'});}
        guard.discard(snap);
      }catch(e){if(guard.lost(a.bridge.profileDir,snap))guard.restore(a.bridge.profileDir,snap);else guard.discard(snap);throw e;}
      finally{await new Promise(resolve=>sink.close(resolve));}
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
