/** APNs transport: generic alerts that name only the kind of update. Credentials and device tokens never reach argv/logs. */
import fs from 'node:fs';
import path from 'node:path';
import http2 from 'node:http2';
import {createHash, createPrivateKey, createPublicKey, randomUUID, sign, verify} from 'node:crypto';
import {pathToFileURL} from 'node:url';

const authorities = {development:'https://api.sandbox.push.apple.com', production:'https://api.push.apple.com'};
const routes = new Set(['today','questions','applied']);
// What each alert says on the lock screen: the kind of update only, never a company, job, name or answer.
const bodies = {question:'A question is waiting.', 'application-review':'An application is ready to send.',
  submission:'An application was sent.', mail:'A company replied.', 'daily-summary':"Today's summary is ready.",
  chat:'Your agent replied.'};
const alert = kind => ({title:'Job Search', body:Object.hasOwn(bodies,kind)?bodies[kind]:'Job Search has updates.'});
const reasons = new Set(['BadDeviceToken','DeviceTokenNotForTopic','Unregistered','ExpiredProviderToken',
  'InvalidProviderToken','MissingProviderToken','TooManyProviderTokenUpdates','BadTopic','TopicDisallowed',
  'MissingTopic','BadPriority','BadExpirationDate','BadMessageId','PayloadEmpty','PayloadTooLarge',
  'InvalidPushType','TooManyRequests','InternalServerError','ServiceUnavailable','Shutdown','Forbidden']);
const uuid = value => typeof value==='string' && /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(value);
const fail = code => {throw Object.assign(new Error(code),{code});};
function privateFile(file, limit) {
  if(typeof file!=='string'||!path.isAbsolute(file))fail('APNS_PRIVATE_FILE');
  let fd;
  try {
    fd=fs.openSync(file,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW);
    const stat=fs.fstatSync(fd);
    if(!stat.isFile()||stat.uid!==process.getuid()||(stat.mode&0o077)||stat.size>limit)fail('APNS_PRIVATE_FILE');
    return fs.readFileSync(fd);
  } finally {if(fd!==undefined)fs.closeSync(fd);}
}
function atomic(file, value) {
  const temporary=path.join(path.dirname(file),'.apns-'+randomUUID());
  const fd=fs.openSync(temporary,'wx',0o600);
  try {fs.writeFileSync(fd,JSON.stringify(value)+'\n');fs.fsyncSync(fd);} finally {fs.closeSync(fd);}
  try {fs.renameSync(temporary,file);const dir=fs.openSync(path.dirname(file),'r');try{fs.fsyncSync(dir);}finally{fs.closeSync(dir);}}
  finally {fs.rmSync(temporary,{force:true});}
}
function token(command, now) {
  const bytes=privateFile(command.key_path,16384), key=createPrivateKey(bytes);
  if(key.asymmetricKeyType!=='ec'||key.asymmetricKeyDetails?.namedCurve!=='prime256v1')fail('APNS_KEY');
  const fingerprint=createHash('sha256').update(bytes).update(JSON.stringify([
    command.team_id,command.key_id,command.environment,command.topic])).digest('hex');
  let cached;
  try {cached=JSON.parse(privateFile(command.cache_path,8192));}
  catch(error) {if(error.code!=='ENOENT')fail('APNS_TOKEN_CACHE');}
  if(cached?.fingerprint===fingerprint && Number.isInteger(cached.issued_at) &&
      cached.issued_at<=now+30 && now-cached.issued_at<3000) {
    try {
      const parts=cached.token.split('.');
      const header=JSON.parse(Buffer.from(parts[0],'base64url')),body=JSON.parse(Buffer.from(parts[1],'base64url'));
      if(parts.length!==3||header.alg!=='ES256'||header.kid!==command.key_id||body.iss!==command.team_id||
          body.iat!==cached.issued_at||!verify('sha256',Buffer.from(parts.slice(0,2).join('.')),
            {key:createPublicKey(key),dsaEncoding:'ieee-p1363'},Buffer.from(parts[2],'base64url')))fail('APNS_TOKEN_CACHE');
      return cached.token;
    } catch {fail('APNS_TOKEN_CACHE');}
  }
  const encode=value=>Buffer.from(JSON.stringify(value)).toString('base64url');
  const unsigned=encode({alg:'ES256',kid:command.key_id})+'.'+encode({iss:command.team_id,iat:now});
  const jwt=unsigned+'.'+sign('sha256',Buffer.from(unsigned),{key,dsaEncoding:'ieee-p1363'}).toString('base64url');
  atomic(command.cache_path,{version:1,fingerprint,issued_at:now,token:jwt});
  return jwt;
}
function validate(command) {
  if(!command||command.version!==1||!authorities[command.environment]||typeof command.sound!=='boolean'||
      !/^[A-Z0-9]{10}$/.test(command.team_id)||!/^[A-Z0-9]{10}$/.test(command.key_id)||
      typeof command.topic!=='string'||!/^([A-Za-z0-9-]+\.)+[A-Za-z0-9-]+$/.test(command.topic)||
      typeof command.cache_path!=='string'||!path.isAbsolute(command.cache_path)||
      !Array.isArray(command.requests)||!command.requests.length||command.requests.length>16)fail('APNS_COMMAND');
  const ids=new Set();
  for(const row of command.requests) {
    if(!row||!uuid(row.id)||ids.has(row.id)||typeof row.device_token!=='string'||
        !/^(?:[a-f0-9]{2}){1,512}$/.test(row.device_token)||!routes.has(row.route)||
        (row.kind!==undefined&&(typeof row.kind!=='string'||!/^[a-z][a-z0-9-]{0,63}$/.test(row.kind)))||
        typeof row.enrollment_id!=='string'||!/^[a-f0-9]{48}$/.test(row.enrollment_id))fail('APNS_COMMAND');
    ids.add(row.id);
  }
}
export async function deliver(command,{connect=(origin,options)=>http2.connect(origin,options),now=Math.floor(Date.now()/1000)}={}) {
  let jwt;
  try {validate(command);jwt=token(command,now);}
  catch(error) {return {version:1,state:'not-sent',code:['APNS_COMMAND','APNS_PRIVATE_FILE','APNS_KEY','APNS_TOKEN_CACHE'].includes(error.code)?error.code:'APNS_CONFIGURATION'};}
  const origin=authorities[command.environment];
  let client;
  const uncertain=row=>({id:row.id,state:'unconfirmed',code:'APNS_TRANSPORT'});
  try {
    client=connect(origin,{rejectUnauthorized:true,minVersion:'TLSv1.2'});
    client.on('error',()=>{});
    await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error('timeout')),10000);
      client.once('connect',()=>{clearTimeout(timer);resolve();});
      client.once('error',error=>{clearTimeout(timer);reject(error);});
    });
    if(client.socket?.alpnProtocol!=='h2')fail('APNS_HTTP2');
    const results=[];
    // Bound concurrent streams without retrying a timed-out or ambiguous request.
    for(let start=0;start<command.requests.length;start+=4) {
      results.push(...await Promise.all(command.requests.slice(start,start+4).map(row=>new Promise(resolve=>{
        const payload={aps:{alert:alert(row.kind),
          ...(command.sound?{sound:'default'}:{})},career:{version:1,route:row.route,enrollment_id:row.enrollment_id}};
        const headers={':method':'POST',':path':'/3/device/'+row.device_token,':authority':new URL(origin).host,
          authorization:'bearer '+jwt,'apns-topic':command.topic,'apns-push-type':'alert','apns-priority':'5',
          'apns-expiration':String(now+3600),'apns-id':row.id,'content-type':'application/json'};
        let stream, status, returnedID, chunks=[],length=0,done=false;
        const finish=value=>{if(done)return;done=true;clearTimeout(timer);resolve(value);};
        const timer=setTimeout(()=>{stream?.close();finish(uncertain(row));},10000);
        try {
          stream=client.request(headers);
          stream.on('response',reply=>{status=reply[':status'];returnedID=reply['apns-id'];});
          stream.on('data',chunk=>{length+=chunk.length;if(length>4096){stream.close();finish(uncertain(row));}else chunks.push(chunk);});
          stream.on('error',()=>finish(uncertain(row)));
          stream.on('aborted',()=>finish(uncertain(row)));
          stream.on('end',()=>{
            if(returnedID!==row.id||!Number.isInteger(status))return finish(uncertain(row));
            if(status===200)return finish({id:row.id,state:'accepted',status,apns_id:returnedID});
            let reason;try{reason=JSON.parse(Buffer.concat(chunks).toString()).reason;}catch{}
            finish({id:row.id,state:'rejected',status,code:reasons.has(reason)?reason:'APNS_REJECTED'});
          });
          stream.end(JSON.stringify(payload));
        } catch {stream?.close();finish(uncertain(row));}
      }))));
    }
    return {version:1,state:'completed',results};
  } catch {return {version:1,state:'completed',results:command.requests.map(uncertain)};}
  finally {client?.destroy();}
}

if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  let bytes=Buffer.alloc(0);
  try {
    for await(const part of process.stdin) {bytes=Buffer.concat([bytes,part]);if(bytes.length>65536)fail('APNS_COMMAND');}
    process.stdout.write(JSON.stringify(await deliver(JSON.parse(bytes.toString())))+'\n');
  } catch {process.stdout.write(JSON.stringify({version:1,state:'not-sent',code:'APNS_COMMAND'})+'\n');process.exitCode=1;}
}
