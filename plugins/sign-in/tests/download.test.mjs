import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import { shape, place, privateDownload } from '../lib/download.mjs';
import { temp } from './support.mjs';
const client=Buffer.from(JSON.stringify({web:{client_id:'id.apps.example.com',client_secret:'SYNTHETIC-SECRET',redirect_uris:['https://app.example/cb']}}));

test('picked fields and fixed values make the saved JSON; a missing field or non-JSON file is refused',()=>{
  const {content,keys}=shape(client,{pick:'web.client_id=client_id,web.client_secret=client_secret',set:'redirect_uri=https://app.example/cb'});
  assert.deepEqual(JSON.parse(content),{client_id:'id.apps.example.com',client_secret:'SYNTHETIC-SECRET',redirect_uri:'https://app.example/cb'});
  assert.deepEqual(keys,['client_id','client_secret','redirect_uri']);
  assert.equal(shape(client,{}).content,client);
  assert.throws(()=>shape(client,{pick:'web.nope=x'}),{code:'DOWNLOAD_FIELD_MISSING'});
  assert.throws(()=>shape(Buffer.from('not json'),{pick:'a=b'}),{code:'DOWNLOAD_NOT_JSON'});
  assert.throws(()=>shape(client,{pick:'nothing'}),{code:'USAGE'});
});
test('a local destination is written owner-only; HOST:PATH goes over ssh with the content on its input',async t=>{
  const dir=temp(t),file=path.join(dir,'out.json');
  await place(file,Buffer.from('x'));assert.equal(fs.statSync(file).mode&0o777,0o600);assert.equal(fs.readFileSync(file,'utf8'),'x');
  const calls=[];await place('inspiron:~/app/secrets/google.json',Buffer.from('y'),{execute:async(bin,args,o)=>calls.push({bin,args,input:String(o.input)})});
  assert.equal(calls[0].bin,'ssh');assert.equal(calls[0].args[0],'inspiron');assert.equal(calls[0].args[1],`umask 077 && set -C && cat > "$HOME"/'app/secrets/google.json'`);assert.equal(calls[0].input,'y');
});
test('download clicks through drive, saves into a private folder for that click only, and leaves nothing behind',async t=>{
  const root=temp(t),dest=path.join(root,'client.json'),sent=[];let clicked;
  const result=await privateDownload('accounts.json','work',{bridge:{port:1}},{session:'task',click:'56',to:dest,pick:'web.client_id=client_id,web.client_secret=client_secret'},{
    root,sleep:async()=>{},timeout:1000,
    cdp:async(port,work)=>work(async(method,params)=>{sent.push([method,params]);if(params?.downloadPath)fs.writeFileSync(path.join(params.downloadPath,'client_secret_x.json'),client);return {};}),
    drive:async(file,name,a,site,args)=>{clicked=args;},
  });
  assert.deepEqual(clicked,['browser','--session','task','click','56']);
  assert.deepEqual(sent.map(([m,p])=>p.behavior),['allow','default']);
  assert.deepEqual(result.keys,['client_id','client_secret']);assert.equal(JSON.stringify(result).includes('SYNTHETIC-SECRET'),false);
  assert.equal(fs.statSync(dest).mode&0o777,0o600);assert.deepEqual(fs.readdirSync(path.join(root,'private-downloads')),[]);
});
test('exclusive output preserves existing files, symlinks and concurrent winners',async t=>{
  const dir=temp(t),file=path.join(dir,'file'),link=path.join(dir,'link');
  fs.writeFileSync(file,'original');fs.symlinkSync(file,link);
  await assert.rejects(place(file,Buffer.from('new')),{code:'OUTPUT_EXISTS'});
  await assert.rejects(place(link,Buffer.from('new')),{code:'OUTPUT_EXISTS'});
  assert.equal(fs.readFileSync(file,'utf8'),'original');
  const race=path.join(dir,'race'),results=await Promise.allSettled([place(race,Buffer.from('one')),place(race,Buffer.from('two'))]);
  assert.equal(results.filter(r=>r.status==='fulfilled').length,1);assert.ok(['one','two'].includes(fs.readFileSync(race,'utf8')));
});
test('multiple completed downloads are refused instead of taking the first',async t=>{
  const root=temp(t),to=path.join(root,'out');
  await assert.rejects(privateDownload('accounts','work',{bridge:{port:123}},{session:'task',click:'x',to},{root,sleep:async()=>{},timeout:1000,
    cdp:async(port,work)=>work(async(method,p)=>{if(p?.downloadPath)for(const name of ['one','two'])fs.writeFileSync(path.join(p.downloadPath,name),'data');}),drive:async()=>{},
  }),{code:'DOWNLOAD_AMBIGUOUS'});
  assert.equal(fs.existsSync(to),false);
});
test('browser-wide download behavior is serialized and restored after each download',async t=>{
  const root=temp(t),a={bridge:{port:124}},events=[];let active=0,max=0;
  const deps={root,sleep:async()=>{},timeout:1000,drive:async()=>{},cdp:async(port,work)=>work(async(method,p)=>{
    if(p.behavior==='allow'){active++;max=Math.max(max,active);events.push('allow');fs.writeFileSync(path.join(p.downloadPath,'file'),'data');await new Promise(resolve=>setImmediate(resolve));}
    else if(p.behavior==='default'){events.push('default');active--;}
  })};
  await Promise.all(['a','b'].map(n=>privateDownload('accounts','work',a,{session:n,click:'x',to:path.join(root,n)},deps)));
  assert.equal(max,1);assert.deepEqual(events,['allow','default','allow','default']);
});
