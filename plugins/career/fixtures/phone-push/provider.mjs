// Test-only loopback APNs: production validation/signing/HTTP2 request code is imported unchanged.
import fs from 'node:fs';
import http2 from 'node:http2';
import {createPublicKey,createHash,verify} from 'node:crypto';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const [provider,certFile,keyFile,mode='accepted']=process.argv.slice(2);
const {deliver}=await import(pathToFileURL(provider).href);
let input='';for await(const part of process.stdin)input+=part;
const command=JSON.parse(input),requests=[];
const server=http2.createSecureServer({key:fs.readFileSync(keyFile),cert:fs.readFileSync(certFile),allowHTTP1:false});
server.on('stream',(stream,headers)=>{
  let body='';stream.on('error',()=>{});stream.on('data',part=>body+=part);
  stream.on('end',()=>{
    const jwt=headers.authorization.replace(/^bearer /,''),parts=jwt.split('.');
    const head=JSON.parse(Buffer.from(parts[0],'base64url')),claims=JSON.parse(Buffer.from(parts[1],'base64url'));
    assert.equal(head.alg,'ES256');assert.equal(head.kid,command.key_id);assert.equal(claims.iss,command.team_id);
    assert.ok(Math.abs(claims.iat-Math.floor(Date.now()/1000))<3600);
    assert.ok(verify('sha256',Buffer.from(parts.slice(0,2).join('.')),
      {key:createPublicKey(fs.readFileSync(command.key_path)),dsaEncoding:'ieee-p1363'},Buffer.from(parts[2],'base64url')));
    assert.equal(headers[':method'],'POST');assert.equal(headers['apns-topic'],command.topic);
    assert.equal(headers['apns-push-type'],'alert');assert.equal(stream.session.alpnProtocol,'h2');
    requests.push({path:headers[':path'],authority:headers[':authority'],payload:JSON.parse(body),
      protocol:stream.session.alpnProtocol,signature_verified:true,
      authorization_sha256:createHash('sha256').update(jwt).digest('hex')});
    if(mode==='drop'){stream.close(http2.constants.NGHTTP2_CANCEL);return;}
    stream.respond({':status':mode==='unregistered'?410:mode==='rejected'?400:200,
      'apns-id':mode==='wrong-id'?'00000000-0000-0000-0000-000000000000':headers['apns-id']});
    stream.end(mode==='unregistered'?JSON.stringify({reason:'Unregistered'}):mode==='rejected'?JSON.stringify({reason:'BadDeviceToken'}):'');
  });
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const port=server.address().port;
try {
  const result=await deliver(command,{connect:(origin,options)=>{
    assert.ok(['https://api.sandbox.push.apple.com','https://api.push.apple.com'].includes(origin));
    assert.equal(options.rejectUnauthorized,true);
    return http2.connect('https://127.0.0.1:'+port,{...options,ca:fs.readFileSync(certFile),servername:'localhost'});
  }});
  process.stdout.write(JSON.stringify({...result,fixture:{requests}})+'\n');
} finally {await new Promise(resolve=>server.close(resolve));}
