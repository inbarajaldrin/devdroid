import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import { shape, place, privateDownload as take,downloadEvents } from '../lib/download.mjs';
import { temp,config } from './support.mjs';
import {atomicJSON} from '../lib/core.mjs';
import {adapterState} from '../lib/adapters.mjs';
const client=Buffer.from(JSON.stringify({web:{client_id:'id.apps.example.com',client_secret:'SYNTHETIC-SECRET',redirect_uris:['https://app.example/cb']}}));
// The CDP fixture emits native GUID/filename/completion events for the staged files it creates.
function privateDownload(file,name,a,o,d){
  const cdp=async(port,work,options)=>d.cdp(port,send=>{
    const listeners=new Map();
    return work(async(method,p)=>{
      const result=await send(method,p);
      if(p?.downloadPath){let n=0;for(const filename of fs.readdirSync(p.downloadPath)){
        const guid='guid-'+(++n);fs.renameSync(path.join(p.downloadPath,filename),path.join(p.downloadPath,guid));
        listeners.get('Browser.downloadWillBegin')?.({guid,suggestedFilename:filename,frameId:'frame'});
        listeners.get('Browser.downloadProgress')?.({guid,state:'completed'});
      }}
      return result;
    },(method,listener)=>listeners.set(method,listener));
  },options);
  return take(file,name,a,o,{guard:async()=>{},...d,frameId:'frame',cdp});
}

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
  const calls=[];await place('archive-host:~/app/secrets/google.json',Buffer.from('y'),{execute:async(bin,args,o)=>calls.push({bin,args,input:String(o.input)})});
  assert.equal(calls[0].bin,'ssh');assert.equal(calls[0].args[0],'archive-host');assert.equal(calls[0].args[1],`umask 077 && set -C && cat > "$HOME"/'app/secrets/google.json'`);assert.equal(calls[0].input,'y');
});
test('download clicks through drive, saves into a private folder for that click only, and leaves nothing behind',async t=>{
  const root=temp(t),dest=path.join(root,'client.json'),sent=[];let clicked;
  const result=await privateDownload('accounts.json','work',{bridge:{port:1}},{session:'task',click:'56',to:dest,pick:'web.client_id=client_id,web.client_secret=client_secret'},{
    root,sleep:async()=>{},timeout:1000,
    cdp:async(port,work)=>work(async(method,params)=>{sent.push([method,params]);if(params?.downloadPath)fs.writeFileSync(path.join(params.downloadPath,'client_secret_x.json'),client);return {};}),
    drive:async(file,name,a,site,args)=>{clicked=args;},
  });
  assert.deepEqual(clicked,['browser','--session','task','click','56']);
  assert.deepEqual(sent.map(([m,p])=>p.behavior),['allowAndName','deny']);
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
    if(p.behavior==='allowAndName'){active++;max=Math.max(max,active);events.push('allow');fs.writeFileSync(path.join(p.downloadPath,'file'),'data');await new Promise(resolve=>setImmediate(resolve));}
    else if(p.behavior==='deny'){events.push('deny');active--;}
  })};
  await Promise.all(['a','b'].map(n=>privateDownload('accounts','work',a,{session:n,click:'x',to:path.join(root,n)},deps)));
  assert.equal(max,1);assert.deepEqual(events,['allow','deny','allow','deny']);
});
test('an unconfirmed download-setting restoration refuses without placing a destination',async t=>{
  const root=temp(t),to=path.join(root,'out');
  await assert.rejects(privateDownload('accounts','work',{bridge:{port:125}},{session:'task',click:'x',to},{root,timeout:1000,drive:async()=>{},
    cdp:async(port,work)=>work(async(method,p)=>{if(p.behavior==='allowAndName')fs.writeFileSync(path.join(p.downloadPath,'file'),'data');else throw Error('connection lost');}),
  }),{code:'DOWNLOAD_GUARD_FAILED'});
  assert.equal(fs.existsSync(to),false);
});
test('user adapters hand their tab to ordinary drive with no shipped-code gate; filenames are checked before placement',async t=>{
  const f=config(t),state=adapterState(f.a,'custom',f.dir),to=path.join(f.dir,'part.step'),clicks=[];
  const record={contextId:'profile',session:'site:custom',site:'portal',origin:'https://portal.example.invalid',source:null,result:{download:{filename:'part.step',click:'#download'}}};
  const deps={root:f.dir,check:async()=>({contextId:'profile'}),care:async()=>({transferred:true}),drive:async(...args)=>clicks.push(args.at(-1)),
    cdp:async(port,work)=>work(async(method,p)=>{if(p.behavior==='allowAndName')fs.writeFileSync(path.join(p.downloadPath,'part.step'),'CAD bytes');}),
  };
  atomicJSON(state,record);
  const result=await privateDownload(f.file,'work',f.a,{adapter:'custom',to},deps);
  assert.equal(result.bytes,9);assert.equal(clicks[0].at(-1),'#download');assert.equal(clicks[1].at(-1),'close');assert.equal(fs.existsSync(state),false);
  atomicJSON(state,record);fs.unlinkSync(to);
  const wrong={...deps,cdp:async(port,work)=>work(async(method,p)=>{if(p.behavior==='allowAndName')fs.writeFileSync(path.join(p.downloadPath,'different.step'),'bytes');})};
  await assert.rejects(privateDownload(f.file,'work',f.a,{adapter:'custom',to},wrong),{code:'DOWNLOAD_FILENAME'});
  assert.equal(fs.existsSync(to),false);
});
test('adapter download refuses wrong profile and origin before transferring a lease',async t=>{
  const f=config(t),state=adapterState(f.a,'custom',f.dir);let transferred=false;
  const record={contextId:'profile',session:'site:custom',site:'portal',origin:'https://portal.example.invalid',result:{download:{filename:'part',click:'#download'}}};
  const deps={root:f.dir,check:async()=>({contextId:'wrong'}),care:async()=>{transferred=true;}};
  atomicJSON(state,record);
  await assert.rejects(privateDownload(f.file,'work',f.a,{adapter:'custom',to:path.join(f.dir,'out')},deps),{code:'ADAPTER_PROFILE'});
  atomicJSON(state,{...record,origin:'https://other.invalid'});
  await assert.rejects(privateDownload(f.file,'work',f.a,{adapter:'custom',to:path.join(f.dir,'out')},{...deps,check:async()=>({contextId:'profile'})}),{code:'ADAPTER_ORIGIN'});
  assert.equal(transferred,false);
});
test('native download events reject a foreign frame and preserve uncertain capture files',async()=>{
  const listeners=new Map();let retained=false;
  const events=downloadEvents((name,listener)=>listeners.set(name,listener),'/private/stage',{frameId:'chosen',retain:()=>{retained=true;},timeout:1000});
  listeners.get('Browser.downloadWillBegin')({frameId:'other',guid:'guid',suggestedFilename:'part.step'});
  listeners.get('Browser.downloadProgress')({guid:'guid',state:'completed'});
  await assert.rejects(events.completed,{code:'DOWNLOAD_UNRELATED'});assert.equal(retained,true);events.close();
});
test('native download events wait for the selected GUID and report Chrome cancellation',async()=>{
  const listeners=new Map(),events=downloadEvents((name,listener)=>listeners.set(name,listener),'/private/stage',{frameId:'chosen',timeout:1000});
  listeners.get('Browser.downloadWillBegin')({frameId:'chosen',guid:'selected-guid',suggestedFilename:'part.step'});
  listeners.get('Browser.downloadProgress')({guid:'another-guid',state:'completed'});
  listeners.get('Browser.downloadProgress')({guid:'selected-guid',state:'canceled'});
  await assert.rejects(events.completed,{code:'DOWNLOAD_CANCELED'});events.close();
});

// The transport models Chromium's override handles: closing the last setter restores default, not an older value.
function captureFixture(t,{frames=[],scoped=false,foreign=false,unfinished=false,guardFails=false}={}){
  const root=temp(t),a={bridge:{port:21000+Math.floor(Math.random()*1000)}},to=path.join(root,'out'),listeners=new Map(),calls=[];
  let dir,policy='default',version=0,ownerVersion,closed=false;
  const emit=(event,p,source)=>{for(const fn of listeners.get(event)||[])fn(p,source);};
  const deps={root,timeout:unfinished?10:1000,care:async()=>({found:true,targetId:'task-tab'}),
    guard:async()=>{calls.push('keeper:deny');if(guardFails)throw Error('keeper failed');policy='deny';version++;},
    cdp:async(port,work)=>{try{return await work(async(method,p,source)=>{
      calls.push(method);
      if(method==='Target.attachToTarget')return {sessionId:'task-session'};
      if(method==='Page.getFrameTree')return {frameTree:{frame:{id:'main'},childFrames:frames.map(id=>({frame:{id}}))}};
      if(method==='Browser.setDownloadBehavior'){policy=p.behavior;ownerVersion=++version;if(p.downloadPath)dir=p.downloadPath;}
      if(method==='Browser.close')closed=true;
      return {};
    },(event,fn)=>listeners.set(event,[...(listeners.get(event)||[]),fn]));}finally{calls.push('connection:closed');if(ownerVersion===version)policy='default';}},
    drive:async()=>{
      const frameId=foreign?'other-tab':scoped?'ephemeral-blob-frame':frames[0]||'main',p={frameId,guid:'native-guid',suggestedFilename:'offered.json',url:'blob:https://example.invalid/synthetic'};
      emit('Browser.downloadWillBegin',p);
      if(scoped)emit('Page.downloadWillBegin',p,'task-session');
      fs.writeFileSync(path.join(dir,p.guid),client,{mode:0o644});
      if(!unfinished)emit('Browser.downloadProgress',{guid:p.guid,state:'completed'});
    }};
  return {root,a,to,deps,calls,run:()=>take('fixture','work',a,{session:'task',click:'Download',to},deps),get dir(){return dir;},get policy(){return policy;},get closed(){return closed;}};
}
test('a child frame and a scoped native blob GUID belong to the task, without using filename or URL as proof',async t=>{
  for(const options of [{frames:['dialog-frame']},{scoped:true}]){
    const f=captureFixture(t,options);await f.run();assert.equal(fs.statSync(f.to).mode&0o777,0o600);assert.equal(f.policy,'deny');assert.ok(f.calls.indexOf('keeper:deny')<f.calls.indexOf('connection:closed'));
  }
});
test('unrelated and unresolved downloads remain private and cannot restore normal Downloads after refusal',async t=>{
  for(const options of [{foreign:true},{foreign:true,unfinished:true}]){
    const f=captureFixture(t,options);await assert.rejects(f.run(),{code:options.unfinished?'DOWNLOAD_TIMEOUT':'DOWNLOAD_UNRELATED'});
    assert.equal(f.policy,'deny');assert.equal(fs.existsSync(f.to),false);assert.equal(fs.statSync(f.dir).mode&0o777,0o700);assert.equal(fs.statSync(path.join(f.dir,'native-guid')).mode&0o777,0o600);
  }
});
test('if a persistent guard cannot acknowledge denial the browser closes before the capture connection is released',async t=>{
  const f=captureFixture(t,{guardFails:true});await assert.rejects(f.run(),{code:'DOWNLOAD_GUARD_FAILED'});assert.equal(f.closed,true);assert.ok(f.calls.indexOf('Browser.close')<f.calls.indexOf('connection:closed'));assert.equal(fs.existsSync(f.dir),true);
});
test('only the selected task session can supply a blob GUID ownership proof',async()=>{
  const listeners=new Map(),e=downloadEvents((event,fn)=>listeners.set(event,fn),'/private/take',{frameId:'main',sessionId:'task',timeout:1000});
  const p={frameId:'unknown',guid:'native-guid',suggestedFilename:'file'};listeners.get('Browser.downloadWillBegin')(p);listeners.get('Page.downloadWillBegin')(p,'other-session');listeners.get('Browser.downloadProgress')({guid:p.guid,state:'completed'});
  await assert.rejects(e.completed,{code:'DOWNLOAD_UNRELATED'});e.close();
});
