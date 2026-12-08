// Chrome's pipe has one reader. This process shares it through an owner-only Unix socket,
// keeping request ids, attached sessions and replies separate for concurrent agent operations.
import { realpathSync } from 'node:fs';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import crypto from 'node:crypto';
import {spawn} from 'node:child_process';
import http from 'node:http';
import {createRequire} from 'node:module';
import {StringDecoder} from 'node:string_decoder';
import {fileURLToPath} from 'node:url';
import {HOME, insist, processStart} from '../lib/core.mjs';
import {listenPrivate} from './private-socket.mjs';
export {listenPrivate,recoverPrivateSocket} from './private-socket.mjs';

export function unixFetch(endpoint,pathname,init={}) {
  return new Promise((resolve,reject)=>{
    const request=http.request({socketPath:endpoint,path:pathname,method:init.method||'GET',headers:init.headers,signal:init.signal},res=>{
      const chunks=[];res.on('data',chunk=>chunks.push(chunk));res.on('error',reject);
      res.on('end',()=>resolve(new Response(Buffer.concat(chunks),{status:res.statusCode,headers:res.headers})));
    });
    request.on('error',reject);request.end(init.body);
  });
}

export function socketPath(key, root=HOME) {
  const hash=crypto.createHash('sha256').update(root).digest('hex').slice(0,16);
  // Unix socket names must fit macOS's 104-byte limit, including in deeply nested test homes.
  const dir=path.join('/tmp',`signin-${process.getuid()}-${hash}`);
  try { fs.mkdirSync(dir,{mode:0o700}); } catch(e) { if(e.code!=='EEXIST')throw e; }
  const stat=fs.lstatSync(dir);
  insist(stat.isDirectory()&&!stat.isSymbolicLink()&&stat.uid===process.getuid()&&(stat.mode&0o777)===0o700,'CONTROL_PERMISSIONS','Browser control directory must belong only to this user');
  return path.join(dir,crypto.createHash('sha256').update(String(key)).digest('hex').slice(0,16)+'.sock');
}

export async function startCDP(key, pipe, pid, {extension=''}={}) {
  const endpoint=socketPath(key),start=processStart(pid);
  insist(start,'BRIDGE_OWNERSHIP_UNKNOWN','Cannot identify the browser for its private control socket');
  // A detached controller must not hold the invoking command's captured stderr open.
  const log=fs.openSync(endpoint+'.log','a',0o600);
  let child;
  try {
    child=spawn(process.execPath,[fileURLToPath(import.meta.url),'serve',endpoint,String(pid),start,pipe.paths[1],extension],{
      detached:true,stdio:['ignore','ignore',log,...pipe.stdio,'ipc'],
    });
  } finally { fs.closeSync(log); }
  await new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{child.kill();reject(new Error('Private browser control did not start'));},10000);
    child.once('error',e=>{clearTimeout(timer);reject(e);});
    child.once('exit',()=>{clearTimeout(timer);reject(new Error('Private browser control exited'));});
    child.once('message',()=>{clearTimeout(timer);resolve();});
  });
  child.disconnect();child.unref();
  return endpoint;
}

// Scan only the top-level id when discarding a large frame. Keep bounded state,
// skip string contents and nested values, and accept the id in any field order.
function requestIdScanner(){
  let depth=0,string=false,escape=false,key='',keyText='',capture=false,expectKey=false,number='',readingID=false,id;
  const finish=()=>{if(readingID&&number){try{const value=JSON.parse(number);if(Number.isInteger(value))id=value;}catch{}}readingID=false;number='';};
  return {get id(){return id;},write(text){for(const c of text){
    if(string){
      if(capture&&keyText.length<128)keyText+=c;
      if(escape){escape=false;continue;}
      if(c==='\\'){escape=true;continue;}
      if(c==='"'){string=false;if(capture){try{key=JSON.parse(keyText);}catch{key='';}expectKey=false;}capture=false;}
      continue;
    }
    if(readingID&&!number&&/\s/.test(c))continue;
    if(readingID&&/[0-9eE+.-]/.test(c)){if(number.length<64)number+=c;continue;}
    if(readingID)finish();
    if(c==='"'){string=true;capture=depth===1&&expectKey;keyText=capture?'"':'';}
    else if(c==='{'||c==='['){depth++;if(depth===1)expectKey=true;}
    else if(c==='}'||c===']')depth--;
    else if(depth===1&&c===','){expectKey=true;key='';}
    else if(depth===1&&c===':')readingID=key==='id';
  }}};
}

export async function serveCDP(endpoint,pid,start,out,extension) {
  // Never replace a socket: a live or unrecognized control process must be inspected.
  const reader=fs.openSync(out,fs.constants.O_RDONLY|fs.constants.O_NONBLOCK);
  const clients=new Set(),pending=new Map(),workers=new Map(),controllerTargets=new Map(),decoder=new StringDecoder('utf8');let next=crypto.randomInt(2**29),buffer='',controllerSession;
  const write=message=>fs.writeSync(3,JSON.stringify(message)+'\0');
  const send=(client,message)=>{const id=++next;pending.set(id,{client,id:message.id,method:message.method});write({...message,id});};
  const command=(method,params={},sessionId)=>new Promise((resolve,reject)=>{
    const id=++next,timer=setTimeout(()=>{pending.delete(id);reject(new Error(method+' timed out'));},10000);
    pending.set(id,{resolve,reject,timer});write({id,method,params,...(sessionId?{sessionId}:{})});
  });
  // Only the configured extension's worker receives this binding. Its transport has no network API.
  const relay=async message=>{
    const sessionId=message.params.sessionId;
    if(message.method==='Target.attachedToTarget'){
      // Auto-attachments belong to a separate browser session. Temporary client
      // attachments cannot replace the relay, even when the worker is already running.
      if(message.sessionId!==controllerSession)return;
      const target=message.params.targetInfo;
      if(controllerTargets.has(target.targetId)){
        await command('Runtime.runIfWaitingForDebugger',{},sessionId);return;
      }
      controllerTargets.set(target.targetId,sessionId);
      if(extension&&target.type==='service_worker'&&/^chrome-extension:\/\/[^/]+\/dist\/background\.js$/.test(target.url)){
        const {extensions}=await command('Extensions.getExtensions');
        if(extensions.some(e=>e.enabled&&e.path===extension&&target.url===`chrome-extension://${e.id}/dist/background.js`)){
          workers.set(sessionId,new Map());
          await command('Runtime.addBinding',{name:'devdroidTransport'},sessionId);
        }
      }
      await command('Runtime.runIfWaitingForDebugger',{},sessionId);
    }else if(message.method==='Target.detachedFromTarget'){
      for(const ws of workers.get(sessionId)?.values()||[])ws.close();workers.delete(sessionId);
      for(const [target,id]of controllerTargets)if(id===sessionId)controllerTargets.delete(target);
    }else if(message.method==='Runtime.bindingCalled'&&message.params.name==='devdroidTransport'&&workers.has(message.sessionId)){
      const sid=message.sessionId,sockets=workers.get(sid),data=JSON.parse(message.params.payload);
      const deliver=(event,payload)=>command('Runtime.evaluate',{expression:`globalThis.devdroidTransportEvent(${JSON.stringify(data.id)},${JSON.stringify(event)},${JSON.stringify(payload)})`},sid).catch(()=>{});
      if(data.action==='request'){
        if(!['/ping','/status'].includes(data.path))return deliver('failure',null);
        try {const response=await unixFetch(socketPath('opencli'),data.path,{headers:{'X-OpenCLI':'1'},signal:AbortSignal.timeout(2000)});await deliver('reply',{ok:response.ok,status:response.status,body:await response.json()});}catch{await deliver('failure',null);}
      }else if(data.action==='open'){
        const require=createRequire(path.join(HOME,'opencli/node_modules/@jackwener/opencli/package.json'));
        const WebSocket=require('ws');
        const ws=new WebSocket(`ws+unix:${socketPath('opencli')}:/ext`);sockets.set(data.id,ws);
        ws.on('open',()=>deliver('open',null));ws.on('message',bytes=>deliver('message',bytes.toString()));
        ws.on('close',()=>{sockets.delete(data.id);deliver('close',null);});ws.on('error',()=>ws.close());
      }else if(data.action==='send')sockets.get(data.id)?.send(data.payload);
      else if(data.action==='close')sockets.get(data.id)?.close();
    }
  };
  const server=net.createServer(client=>{
    clients.add(client);client.sessions=new Set();let input='',bytes=0,oversized;const decoder=new StringDecoder('utf8');
    const tooLarge=id=>{
      if(Number.isInteger(id))client.write(JSON.stringify({id,error:{code:'CDP_MESSAGE_SIZE',message:'Private CDP requests must fit within 16 MiB; split the data into smaller requests'}})+'\n');
    };
    client.on('data',chunk=>{
      const text=decoder.write(chunk);let from=0,at;
      do{
        at=text.indexOf('\n',from);const part=text.slice(from,at<0?undefined:at);bytes+=Buffer.byteLength(part);
        if(!oversized&&bytes>16*1024*1024){oversized=requestIdScanner();oversized.write(input);input='';}
        if(oversized)oversized.write(part);else input+=part;
        if(at>=0){
          if(oversized)tooLarge(oversized.id);
          else try {const message=JSON.parse(input);if(!Number.isInteger(message.id)||typeof message.method!=='string')throw Error();send(client,message);}catch{client.destroy();return;}
          input='';bytes=0;oversized=undefined;from=at+1;
        }
      }while(at>=0&&from<text.length);
    });
    client.on('error',()=>{});
    client.on('close',()=>{
      clients.delete(client);
      for(const sessionId of client.sessions)write({id:++next,method:'Target.detachFromTarget',params:{sessionId}});
    });
  });
  await listenPrivate(server,endpoint);
  let stopped=false;
  const stop=()=>{if(stopped)return;stopped=true;clearInterval(poll);clearInterval(owner);fs.closeSync(reader);for(const client of clients)client.destroy();for(const sockets of workers.values())for(const ws of sockets.values())ws.terminate();server.close();};
  const poll=setInterval(()=>{
    try {
      const chunk=Buffer.alloc(65536);let n;
      do {
        try {n=fs.readSync(reader,chunk,0,chunk.length,null);}catch(e){if(e.code==='EAGAIN')break;throw e;}
        buffer+=decoder.write(chunk.subarray(0,n));let at;
        while((at=buffer.indexOf('\0'))>=0){
          const message=JSON.parse(buffer.slice(0,at));buffer=buffer.slice(at+1);
          if(message.id){
            const request=pending.get(message.id);if(!request)continue;pending.delete(message.id);
            if(request.resolve){clearTimeout(request.timer);if(message.error)request.reject(new Error(message.error.message));else request.resolve(message.result);continue;}
            if(request.method==='Target.attachToTarget'&&message.result?.sessionId){
              if(request.client.destroyed)write({id:++next,method:'Target.detachFromTarget',params:{sessionId:message.result.sessionId}});
              else request.client.sessions.add(message.result.sessionId);
            }
            const closing=request.method==='Browser.close'&&!message.error;
            if(!request.client.destroyed)request.client.write(JSON.stringify({...message,id:request.id})+'\n',()=>{if(closing)stop();});
            else if(closing)stop();
          }else {relay(message).catch(()=>stop());for(const client of clients)client.write(JSON.stringify(message)+'\n');}
        }
      }while(n);
    }catch{stop();}
  },10);
  const owner=setInterval(()=>{if(processStart(pid)!==start)stop();},1000);
  ({sessionId:controllerSession}=await command('Target.attachToBrowserTarget'));
  // Only a configured extension needs its worker paused for the private binding.
  // Maintenance uninstalls workers; attaching to them can lose the resume reply
  // and close the controller even though Chrome itself is still running.
  if(extension){
    await command('Target.setAutoAttach',{autoAttach:true,waitForDebuggerOnStart:true,flatten:true,filter:[{type:'service_worker',exclude:false},{exclude:true}]},controllerSession);
    // Existing service workers may be related to a page rather than the browser
    // session. Attach them explicitly through the controller's own session.
    const {targetInfos}=await command('Target.getTargets',{},controllerSession);
    for(const target of targetInfos)if(extension&&target.type==='service_worker'&&/^chrome-extension:\/\/[^/]+\/dist\/background\.js$/.test(target.url)&&!controllerTargets.has(target.targetId)){
      await command('Target.attachToTarget',{targetId:target.targetId,flatten:true},controllerSession);
    }
  }
  process.once('SIGTERM',stop);process.once('SIGINT',stop);
  process.send?.({ready:true});
}
if(process.argv[2]==='serve'&&realpathSync(path.resolve(process.argv[1]))===realpathSync(fileURLToPath(import.meta.url))) {
  serveCDP(process.argv[3],Number(process.argv[4]),process.argv[5],process.argv[6],process.argv[7]).catch(e=>{console.error(e.message);process.exitCode=1;});
}
