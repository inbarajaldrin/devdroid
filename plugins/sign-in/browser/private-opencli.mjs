// A pinned, shape-checked transport change. OpenCLI's command routing and the extension's
// execution stay upstream; HTTP/WebSocket bytes travel only through owner-only sockets and CDP.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {Refusal} from '../lib/core.mjs';
export const TRANSPORT_MARK='// devdroid: private transport v2\n';
function replace(source,before,after){
  if(source.split(before).length!==2)throw new Refusal('OPENCLI_TRANSPORT_PATCH','The pinned OpenCLI transport changed shape');
  return source.replace(before,after);
}
export function patchOpenCLI(dir,root,{runtime=path.join(root,'runtime')}={}){
  const base=path.join(dir,'node_modules/@jackwener/opencli/dist/src');
  const header=TRANSPORT_MARK+`import {socketPath as devdroidSocketPath,unixFetch as devdroidFetch,listenPrivate as devdroidListen} from ${JSON.stringify(pathToFileURL(path.join(runtime,'browser/private-cdp.mjs')).href)};\nconst devdroidSocket=devdroidSocketPath('opencli',${JSON.stringify(root)});\n`;
  const changes=[];
  for(const name of ['daemon.js','browser/daemon-transport.js']){
    const file=path.join(base,name);let source=fs.readFileSync(file,'utf8');if(source.startsWith(TRANSPORT_MARK))continue;
    const prior=source.startsWith('// devdroid: private transport v1\n');
    if(prior)source=source.split('\n').slice(3).join('\n');
    if(name==='daemon.js'){
      if(prior)source=replace(source,'httpServer.listen(devdroidSocket,()=>{ devdroidChmod(devdroidSocket,0o600); });','await devdroidListen(httpServer,devdroidSocket);');
      else {
      const begin=source.indexOf('const ipv6LoopbackServer = createNetServer('),end=source.indexOf("httpServer.on('error',",begin);
      if(begin<0||end<0)throw new Refusal('OPENCLI_TRANSPORT_PATCH','The pinned OpenCLI listener changed shape');
      source=source.slice(0,begin)+`const ipv6LoopbackServer = {listening:false};\nawait devdroidListen(httpServer,devdroidSocket);\n`+source.slice(end);
      }
    }else if(!prior)source=replace(source,'fetch(`${DAEMON_URL}${pathname}`, {','devdroidFetch(devdroidSocket, pathname, {');
    changes.push([file,header+source]);
  }
  for(const [file,source]of changes)fs.writeFileSync(file,source);
}

export const EXTENSION_TRANSPORT=`
// devdroid: extension transport v2
globalThis.devdroidTransportVersion = 2;
const devdroidSockets = new Map(); let devdroidNextSocket = 0;
const devdroidRequests = new Map();
function devdroidFetch(path, options={}) {
  return new Promise((resolve,reject)=>{
    const id=++devdroidNextSocket;
    const abort=()=>{devdroidRequests.delete(id);reject(new Error('Private daemon request stopped'));};
    if(options.signal?.aborted)return abort();
    devdroidRequests.set(id,{resolve,reject,signal:options.signal,abort});options.signal?.addEventListener('abort',abort,{once:true});
    if(typeof globalThis.devdroidTransport!=='function'){abort();return;}
    globalThis.devdroidTransport(JSON.stringify({id,action:'request',path}));
  });
}
class DevdroidSocket {
  static CONNECTING=0; static OPEN=1; static CLOSING=2; static CLOSED=3;
  constructor() { this.id=++devdroidNextSocket; this.readyState=0; devdroidSockets.set(this.id,this); globalThis.devdroidTransport(JSON.stringify({id:this.id,action:'open'})); }
  send(payload) { globalThis.devdroidTransport(JSON.stringify({id:this.id,action:'send',payload})); }
  close() { this.readyState=2; globalThis.devdroidTransport(JSON.stringify({id:this.id,action:'close'})); }
}
globalThis.devdroidTransportEvent=(id,event,payload)=>{
  const request=devdroidRequests.get(id);
  if(request){devdroidRequests.delete(id);request.signal?.removeEventListener('abort',request.abort);if(event==='reply')request.resolve({ok:payload.ok,status:payload.status,json:async()=>payload.body});else request.reject(new Error('Private daemon unavailable'));return;}
  const socket=devdroidSockets.get(id); if(!socket)return;
  if(event==='open')socket.readyState=1;
  if(event==='close'){socket.readyState=3;devdroidSockets.delete(id);}
  socket['on'+event]?.({data:payload});
};
`;
export function patchExtensionTransport(dir){
  const file=path.join(dir,'dist/background.js');let source=fs.readFileSync(file,'utf8');
  if(source.includes('// devdroid: extension transport v2'))return false;
  if(source.includes('// devdroid: extension transport v1')){
    source=source.slice(0,source.indexOf('// devdroid: extension transport v1'));
    fs.writeFileSync(file,source+EXTENSION_TRANSPORT);return true;
  }
  source=replace(source,'new WebSocket(DAEMON_WS_URL)','new DevdroidSocket()');
  source=source.replaceAll('WebSocket.OPEN','DevdroidSocket.OPEN').replaceAll('WebSocket.CONNECTING','DevdroidSocket.CONNECTING');
  source=replace(source,'fetch(DAEMON_PING_URL, {',"devdroidFetch('/ping', {");
  source=replace(source,'fetch(`http://${DAEMON_HOST}:${DAEMON_PORT}/status`, {',"devdroidFetch('/status', {");
  fs.writeFileSync(file,source+EXTENSION_TRANSPORT);return true;
}
export function transportVersion(dir){
  try{return Number(fs.readFileSync(path.join(dir,'dist/background.js'),'utf8').match(/globalThis\.devdroidTransportVersion = (\d+);/)?.[1]||0);}catch{return 0;}
}
