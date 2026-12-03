import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import crypto from 'node:crypto';
import {insist,locked,atomicJSON,read,processStart} from '../lib/core.mjs';

export const socketOwnerFile=endpoint=>endpoint+'.owner.json';
const exists=file=>{try{return fs.lstatSync(file);}catch(e){if(e.code==='ENOENT')return null;throw e;}};
const same=(a,b)=>a&&b&&a.ino===b.ino&&a.dev===b.dev&&a.uid===b.uid;
function privateParent(endpoint){
  const stat=fs.lstatSync(path.dirname(endpoint));
  insist(stat.isDirectory()&&!stat.isSymbolicLink()&&stat.uid===process.getuid()&&(stat.mode&0o777)===0o700,'CONTROL_PERMISSIONS','Control directory must belong only to this user');
}
function dead(pid){
  try{process.kill(pid,0);return false;}catch(e){return e.code==='ESRCH';}
}
async function recover(endpoint){
  privateParent(endpoint);
  const stat=exists(endpoint);if(!stat)return false;
  const file=socketOwnerFile(endpoint),metadata=exists(file);
  insist(stat.isSocket()&&stat.uid===process.getuid()&&metadata?.isFile()&&!metadata.isSymbolicLink()&&metadata.uid===process.getuid()&&(metadata.mode&0o077)===0,'CONTROL_OWNERSHIP_UNKNOWN','Control endpoint has no private ownership proof; nothing was removed');
  const owner=read(file);
  insist(owner.version===1&&owner.uid===process.getuid()&&Number.isSafeInteger(owner.pid)&&owner.pid>1&&owner.start&&owner.inode===stat.ino&&owner.device===stat.dev,'CONTROL_OWNERSHIP_UNKNOWN','Control endpoint differs from its ownership proof; nothing was removed');
  insist(dead(owner.pid),'CONTROL_ACTIVE','The control endpoint owner is live or cannot be inspected');
  const refused=await new Promise(resolve=>{
    const socket=net.connect(endpoint);socket.setTimeout(1000,()=>{socket.destroy();resolve(false);});
    socket.once('connect',()=>{socket.destroy();resolve(false);});
    socket.once('error',e=>resolve(e.code==='ECONNREFUSED'));
  });
  insist(refused&&dead(owner.pid)&&same(stat,exists(endpoint))&&same(metadata,exists(file))&&JSON.stringify(read(file))===JSON.stringify(owner),'CONTROL_OWNERSHIP_UNKNOWN','Control endpoint changed or still answers; nothing was removed');
  fs.unlinkSync(endpoint);fs.unlinkSync(file);return true;
}
export const recoverPrivateSocket=endpoint=>locked(endpoint+'.listen',()=>recover(endpoint));

export async function listenPrivate(server,endpoint){
  return locked(endpoint+'.listen',async()=>{
    await recover(endpoint);
    const start=processStart(process.pid);insist(start,'CONTROL_OWNERSHIP_UNKNOWN','Cannot identify the private listener process');
    await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(endpoint,resolve);});
    fs.chmodSync(endpoint,0o600);
    const stat=fs.lstatSync(endpoint),token=crypto.randomUUID(),file=socketOwnerFile(endpoint);
    atomicJSON(file,{version:1,pid:process.pid,start,uid:process.getuid(),inode:stat.ino,device:stat.dev,token});
    server.once('close',()=>{
      // A replacement may already own this name after close unlinks the socket.
      locked(endpoint+'.listen',()=>{if(exists(file)&&read(file).token===token)fs.unlinkSync(file);}).catch(()=>{});
    });
    return endpoint;
  });
}
