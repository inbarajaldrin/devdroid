import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import {firstOpenDecision,legacyBrowsers,cftBinary,cookieParam,CODEC,readState,writeState,carryFromTesting,firstOpen,carryHere,carryTo,receive,readPayload,sendOverSSH,destination,readMarker,loginOrigins,carryArgs,MARKER} from '../lib/carry.mjs';
import {up} from '../browser/ext-bridge.mjs';
import {machineId,writeNew,read,ROOT} from '../lib/core.mjs';
import {temp,account} from './support.mjs';

// Invented state only: no real site, cookie or token.
const SENTINEL='synthetic-value-7d1f';
const OTHER='e'.repeat(64);
const fakeCookies=[{name:'sid',value:SENTINEL,domain:'portal.example.invalid',path:'/',expires:1900000000,size:30,httpOnly:true,secure:true,session:false,sameSite:'Lax',priority:'Medium',sameParty:false,sourceScheme:'Secure',sourcePort:443},
  {name:'pref',value:'x',domain:'.example.invalid',path:'/',expires:-1,size:5,httpOnly:false,secure:false,session:true,priority:'Medium',sourceScheme:'NonSecure',sourcePort:80}];
const snapshot=()=>({cookies:fakeCookies.map(cookieParam),storage:[{origin:'https://portal.example.invalid',localStorage:{token:SENTINEL},indexedDB:[{name:'db',version:2,stores:[]}],skipped:[]}]});
const legacyProfile=(dir,version='149.0.7827.22')=>{fs.mkdirSync(path.join(dir,'Default/IndexedDB/site'),{recursive:true});fs.writeFileSync(path.join(dir,'Last Version'),version);fs.writeFileSync(path.join(dir,'Default/Cookies'),'encrypted '+SENTINEL);fs.writeFileSync(path.join(dir,'Default/IndexedDB/site/data'),'stored');return dir;};
const scan=(dir,needle)=>{const hits=[];const walk=d=>{for(const e of fs.readdirSync(d,{withFileTypes:true})){const f=path.join(d,e.name);if(e.isDirectory())walk(f);else if(fs.readFileSync(f).includes(needle))hits.push(f);}};walk(dir);return hits;};

test('the first Chrome open of a profile: Chrome for Testing profiles carry when that browser is installed, otherwise sign in again once',t=>{
  const dir=temp(t),bin=path.join(dir,'cft');fs.writeFileSync(bin,'',{mode:0o700});
  const legacy=[{version:'149.0.7827.22',binary:bin}];
  assert.equal(firstOpenDecision(path.join(dir,'absent'),{legacy}).action,'mark');
  const old=legacyProfile(path.join(dir,'old'));
  assert.deepEqual(firstOpenDecision(old,{legacy}),{action:'carry',version:'149.0.7827.22',binary:bin});
  assert.deepEqual(firstOpenDecision(old,{legacy:[{version:'149.0.7827.22',binary:path.join(dir,'gone')}]}),{action:'sign-in-again',version:'149.0.7827.22'});
  const chromeMade=legacyProfile(path.join(dir,'chrome'),'158.0.8127.88');
  assert.equal(firstOpenDecision(chromeMade,{legacy}).action,'mark');
  fs.writeFileSync(path.join(old,MARKER),JSON.stringify({browser:'google-chrome'}));assert.equal(firstOpenDecision(old,{legacy}).action,'none');
});
test('Chrome for Testing is found from the old install record or its folder, where setup put it',t=>{
  const root=temp(t);fs.mkdirSync(path.join(root,'chrome/150.0.1.2'),{recursive:true});writeNew(path.join(root,'install.json'),{version:1,pins:{chrome:{version:'151.0.0.1'}}});
  const found=legacyBrowsers(root,'linux64');
  assert.deepEqual(found.map(l=>l.version).sort(),['149.0.7827.22','150.0.1.2','151.0.0.1']);
  assert.equal(found.find(l=>l.version==='150.0.1.2').binary,path.join(root,'chrome/150.0.1.2/chrome-linux64/chrome'));
  assert.match(cftBinary(root,'1.2.3.4','mac-arm64'),/Google Chrome for Testing\.app\/Contents\/MacOS\/Google Chrome for Testing$/);
});
test('carry browsers start headless with every host unresolvable, so no site is contacted',()=>{
  const args=carryArgs('/p',9);assert.ok(args.includes('--headless=new'));assert.ok(args.includes('--host-resolver-rules=MAP * ~NOTFOUND'));assert.ok(!args.some(a=>a.includes('password-store')));
});
test('cookies convert to Storage.setCookies form: host-only stays host-only, session stays session, extra fields drop',()=>{
  const [a,b]=fakeCookies.map(cookieParam);
  assert.deepEqual(a,{name:'sid',value:SENTINEL,domain:'portal.example.invalid',path:'/',secure:true,httpOnly:true,sameSite:'Lax',priority:'Medium',sourceScheme:'Secure',sourcePort:443,expires:1900000000});
  assert.equal(b.expires,undefined);assert.equal(b.domain,'.example.invalid');assert.equal(b.size,undefined);assert.equal(b.sameParty,undefined);
});
test('page values survive the JSON codec, including what IndexedDB stores beyond JSON',async()=>{
  const {enc,dec}=new Function(CODEC+';return {enc,dec};')();
  const value={when:new Date(5),bytes:new Uint8Array([1,2,3]),wide:new Float64Array([1.5]),buf:new Uint8Array([9]).buffer,map:new Map([[1,'a']]),set:new Set(['b']),nan:NaN,neg:-0,inf:-Infinity,big:12n,none:undefined,list:[1,{deep:'x'}],blob:new Blob(['hi'],{type:'text/plain'}),re:/a+/g,dollar:{$:'u'}};
  const back=dec(JSON.parse(JSON.stringify(await enc(value))));
  assert.equal(back.when.getTime(),5);assert.deepEqual([...back.bytes],[1,2,3]);assert.equal(back.wide[0],1.5);assert.deepEqual([...new Uint8Array(back.buf)],[9]);
  assert.equal(back.map.get(1),'a');assert.ok(back.set.has('b'));assert.ok(Number.isNaN(back.nan));assert.ok(Object.is(back.neg,-0));assert.equal(back.inf,-Infinity);assert.equal(back.big,12n);
  assert.ok(Object.hasOwn(back,'none')&&back.none===undefined);assert.deepEqual(back.list,[1,{deep:'x'}]);assert.equal(await back.blob.text(),'hi');assert.equal(back.re.flags,'g');assert.deepEqual(back.dollar,{$:'u'});
  class Key{}await assert.rejects(enc({k:new Key()}),/unsupported Key/);
});
// A DevTools stand-in: one page target whose document request the browser answers itself.
function fakeBrowser({cookies=fakeCookies,page={localStorage:{token:SENTINEL},indexedDB:[],skipped:[]},failBatch=false,keep=c=>true}={}){
  const log={fulfilled:[],failed:[],set:[],evaluated:[]};let listeners={},stored=[];
  const cdp=async(port,work)=>work(async(method,params={},sid)=>{
    if(method==='Storage.getCookies')return {cookies:stored.length?stored:cookies};
    if(method==='Storage.setCookies'){if(failBatch&&params.cookies.length>1)throw Error('Invalid cookie fields');log.set.push(...params.cookies);stored.push(...params.cookies.filter(keep).map(c=>({...c,session:c.expires===undefined})));return {};}
    if(method==='Target.createTarget')return {targetId:'t1'};
    if(method==='Target.attachToTarget')return {sessionId:'s1'};
    if(method==='Page.navigate'){for(const l of listeners['Fetch.requestPaused']||[]){l({requestId:'r1',resourceType:'Document',request:{url:params.url}},'s1');l({requestId:'r2',resourceType:'Script',request:{url:'https://elsewhere.invalid/x.js'}},'s1');l({requestId:'r3',resourceType:'Document',request:{url:'https://other.invalid/'}},'other-session');}return {};}
    if(method==='Fetch.fulfillRequest'){log.fulfilled.push(params.requestId);return {};}
    if(method==='Fetch.failRequest'){log.failed.push(params.requestId);return {};}
    if(method==='Runtime.evaluate'){if(params.expression.startsWith('location.origin'))return {result:{value:true}};log.evaluated.push(params.expression);
      if(params.expression.includes('localStorage.setItem'))return {result:{value:{localStorage:{carried:1,of:1},indexedDB:{carried:1,of:1,skipped:[]}}}};return {result:{value:page}};}
    return {};
  },(method,l)=>{(listeners[method]??=[]).push(l);});
  return {cdp,log};
}
test('reading takes every cookie and the login origins\' page storage in a page the browser serves itself',async()=>{
  const {cdp,log}=fakeBrowser(),state=await readState(1,['https://portal.example.invalid'],{cdp});
  assert.equal(state.cookies.length,2);assert.equal(state.storage[0].origin,'https://portal.example.invalid');assert.equal(state.storage[0].localStorage.token,SENTINEL);
  assert.deepEqual(log.fulfilled,['r1']);assert.deepEqual(log.failed,['r2']);
});
test('writing sets cookies, refills page storage only for the login\'s own origins, and counts what did not carry',async()=>{
  const {cdp,log}=fakeBrowser({keep:c=>c.name!=='pref'}),s=snapshot();s.storage.push({origin:'https://stranger.invalid',localStorage:{a:'b'},indexedDB:[],skipped:[]});
  const r=await writeState(1,s,['https://portal.example.invalid'],{cdp});
  assert.deepEqual(r.cookies,{carried:1,of:2});assert.equal(r.origins.length,1);assert.equal(r.origins[0].origin,'https://portal.example.invalid');
  assert.equal(log.evaluated.filter(e=>e.includes('localStorage.setItem')).length,1);assert.ok(!log.evaluated.some(e=>e.includes('stranger')));
  const batch=fakeBrowser({failBatch:true});assert.deepEqual((await writeState(1,snapshot(),[],{cdp:batch.cdp})).cookies,{carried:2,of:2});assert.equal(batch.log.set.length,2);
});
function fakeLaunch(calls,{fail}={}){return async(bin,profileDir,work)=>{calls.push({bin,profileDir});if(fail===bin)throw Object.assign(Error('could not start'),{code:'CARRY_BROWSER'});fs.mkdirSync(profileDir,{recursive:true});return work(4242);};}
test('the one-time carry reads a private copy in Chrome for Testing, writes into Chrome, and deletes the copy',async t=>{
  const dir=temp(t),a=account(dir,'demo');legacyProfile(a.bridge.profileDir);const copy=path.join(dir,'profiles/.carry-demo');const calls=[];let copied;
  const r=await carryFromTesting('demo',a,{version:'149.0.7827.22',binary:'/old/cft'},{chrome:()=>'/usr/bin/google-chrome',launch:fakeLaunch(calls),
    read:async(port,origins)=>{copied={mode:fs.statSync(copy).mode&0o777,cookies:fs.existsSync(path.join(copy,'Default/Cookies')),idb:fs.existsSync(path.join(copy,'Default/IndexedDB/site/data'))};assert.deepEqual(origins,['https://portal.example.invalid']);return snapshot();},
    write:async(port,s,origins)=>({cookies:{carried:s.cookies.length,of:s.cookies.length},origins:[{origin:origins[0],localStorage:{carried:1,of:1},indexedDB:{carried:1,of:1,skipped:[]}}]})});
  assert.deepEqual(calls.map(c=>[c.bin,c.profileDir]),[['/old/cft',copy],['/usr/bin/google-chrome',a.bridge.profileDir]]);
  assert.deepEqual(copied,{mode:0o700,cookies:true,idb:true});
  assert.equal(r.status,'carried');assert.deepEqual(r.cookies,{carried:2,of:2});assert.equal(fs.existsSync(copy),false);
  assert.equal(readMarker(a.bridge.profileDir).carried.cookies,2);assert.equal(fs.statSync(path.join(a.bridge.profileDir,MARKER)).mode&0o777,0o600);
  assert.ok(!JSON.stringify(r).includes(SENTINEL));assert.ok(!fs.readFileSync(path.join(a.bridge.profileDir,MARKER),'utf8').includes(SENTINEL));
});
test('a failed carry says sign in again once, keeps the private copy, and carry LOGIN tries again from it',async t=>{
  const dir=temp(t),a=account(dir,'demo');legacyProfile(a.bridge.profileDir);const copy=path.join(dir,'profiles/.carry-demo'),bin=path.join(dir,'cft');fs.writeFileSync(bin,'',{mode:0o700});
  const legacy=[{version:'149.0.7827.22',binary:bin}],calls=[];
  const first=await firstOpen('demo',a,{legacy,chrome:()=>'/chrome',launch:fakeLaunch(calls,{fail:bin})});
  assert.equal(first.status,'sign-in-again');assert.match(first.message,/sign in again once/);assert.ok(fs.existsSync(copy));assert.ok(readMarker(a.bridge.profileDir).signInAgain);
  assert.equal(await firstOpen('demo',a,{legacy,launch:()=>assert.fail('only once')}),null);
  // Chrome then opened the profile and dropped what it could not read; the copy still holds it.
  fs.writeFileSync(path.join(a.bridge.profileDir,'Default/Cookies'),'chrome rewrote this');
  const file=path.join(dir,'accounts.json');writeNew(file,{version:1,accounts:{demo:a}});
  const r=await carryHere(file,'demo',a,{legacy,pid:async()=>null,chrome:()=>'/chrome',launch:fakeLaunch(calls),read:async()=>{assert.ok(fs.readFileSync(path.join(copy,'Default/Cookies'),'utf8').includes('encrypted'));return snapshot();},
    write:async(p,s)=>({cookies:{carried:2,of:2},origins:[{origin:'https://portal.example.invalid',localStorage:{carried:1,of:1},indexedDB:{carried:1,of:1,skipped:[]}}]}),check:async()=>({status:'signed-in'})});
  assert.equal(r.status,'carried');assert.deepEqual(r.check,{passed:true});assert.equal(fs.existsSync(copy),false);
  assert.equal((await carryHere(file,'demo',a,{legacy,pid:async()=>null})).status,'already-carried');
});
test('without Chrome for Testing on disk the login is marked to sign in again once; new profiles are just marked',async t=>{
  const dir=temp(t),a=account(dir,'demo');legacyProfile(a.bridge.profileDir);
  const r=await firstOpen('demo',a,{legacy:[{version:'149.0.7827.22',binary:path.join(dir,'missing')}]});
  assert.equal(r.status,'sign-in-again');assert.ok(readMarker(a.bridge.profileDir).signInAgain);
  const b=account(dir,'fresh');assert.equal(await firstOpen('fresh',b,{legacy:[]}),null);assert.equal(readMarker(b.bridge.profileDir).browser,'google-chrome');
  // A profile that cannot be marked never stops the launch.
  const blocker=path.join(dir,'a-file');fs.writeFileSync(blocker,'');
  assert.equal((await firstOpen('broken',{bridge:{profileDir:path.join(blocker,'profile')}},{legacy:[]})).status,'sign-in-again');
});
test('Google Chrome runs the one-time carry before it first starts a profile and reports it',async t=>{
  const dir=temp(t),ext=fs.realpathSync(dir),profile=path.join(dir,'profile');fs.writeFileSync(path.join(ext,'manifest.json'),JSON.stringify({version:'1.0.26'}));const order=[];
  const file=path.join(dir,'accounts.json'),a=account(dir);a.bridge.profileDir=profile;writeNew(file,{version:1,accounts:{work:a}});
  const cdp=async(port,work)=>work(async method=>{if(method==='Extensions.getExtensions')return {extensions:[{id:'official',path:ext,enabled:true,version:'1.0.26'}]};
    if(method==='Target.getTargets')return {targetInfos:[{type:'service_worker',targetId:'w',url:'chrome-extension://official/dist/background.js'}]};if(method==='Target.attachToTarget')return {sessionId:'sw'};if(method==='Runtime.evaluate')return {result:{value:{opencli_context_id_v1:'ctx'}}};return {};});
  const launch=async()=>{order.push('spawn');return {pid:99};};
  const r=await up('work',{profileDir:profile,port:19341,contextIds:['ctx']},{accountsFile:file,root:dir,pid:async()=>null,compatible:async()=>{},portFree:async()=>{},recover:async()=>{},layer:{extension:ext,binary:()=>'/chrome'},
    carry:async()=>{order.push('carry');return {status:'carried'};},pipe:()=>({stdio:[],send:async()=>{},close(){}}),launch,ownership:async()=>'start',startCDP:async()=>{},probe:async()=>'Chrome/158',ready:f=>f(),cdp,
    execute:async()=>({stdout:JSON.stringify({profiles:order.includes('spawn')?[{alias:'work',contextId:'ctx',connected:true,extensionVersion:'1.0.26'}]:[]})})});
  assert.deepEqual(order,['carry','spawn']);assert.deepEqual(r.carried,{status:'carried'});
});
// ---- Between machines ----
function setup(t){
  const dir=temp(t),file=path.join(dir,'accounts.json'),demo=account(dir,'demo'),remote=account(dir,'remote-work');
  remote.machine={id:OTHER,exclusive:true,ssh:'laptop-two',cli:'/opt/sign-in/scripts/sign-in.mjs',accounts:'/home/owner/.devdroid/browser/accounts.json'};
  writeNew(file,{version:1,accounts:{demo,'remote-work':remote}});return {dir,file,demo};
}
test('an agent carries a login only to a machine sign-in already reaches, after the owner allows it in the approval window',async t=>{
  const {dir,file,demo}=setup(t);const sent=[],asked=[],calls=[];
  const deps={owner:false,legacy:[],pid:async()=>null,chrome:()=>'/chrome',launch:fakeLaunch(calls),read:async()=>snapshot(),
    approve:async(title,message)=>{asked.push(message);return 'allow';},send:async(host,args,payload)=>{sent.push({host,args,payload});return {holdingMachine:OTHER,created:true,cookies:{carried:2,of:2},origins:[],check:{passed:true}};}};
  await assert.rejects(carryTo(file,'demo',demo,'unknown-host',deps),{code:'CARRY_HOST_UNKNOWN'});
  const r=await carryTo(file,'demo',demo,'laptop-two',deps);
  assert.equal(r.approvedBy,'approval-window');assert.deepEqual(r.check,{passed:true});assert.equal(asked.length,1);assert.match(asked[0],/"demo" sign-in to the machine laptop-two/);assert.ok(!asked[0].includes(SENTINEL));
  assert.deepEqual(sent[0].args,['/opt/sign-in/scripts/sign-in.mjs','--accounts','/home/owner/.devdroid/browser/accounts.json','carry-in','demo']);
  assert.ok(!sent[0].args.join(' ').includes(SENTINEL));const p=JSON.parse(sent[0].payload);assert.equal(p.from,machineId());assert.equal(p.snapshot.cookies[0].value,SENTINEL);assert.deepEqual(Object.keys(p.record.sites),['portal']);
  assert.ok(!JSON.stringify(r).includes(SENTINEL));assert.deepEqual(scan(dir,SENTINEL),[],'the carried state never lands on disk');
  assert.equal(calls[0].bin,'/chrome');assert.equal(calls[0].profileDir,demo.bridge.profileDir);
});
test('a declined or unanswered approval carries nothing; the owner in a terminal is not asked and may name any ssh alias',async t=>{
  const {file,demo}=setup(t);let sent=0;const base={legacy:[],pid:async()=>null,chrome:()=>'/chrome',launch:fakeLaunch([]),read:async()=>snapshot(),send:async()=>{sent++;return {holdingMachine:OTHER};}};
  await assert.rejects(carryTo(file,'demo',demo,'laptop-two',{...base,owner:false,approve:async()=>'no'}),{code:'CARRY_DECLINED'});
  await assert.rejects(carryTo(file,'demo',demo,'laptop-two',{...base,owner:false,approve:async()=>'no-answer'}),{code:'CARRY_UNANSWERED'});assert.equal(sent,0);
  const r=await carryTo(file,'demo',demo,'new-box',{...base,owner:true,approve:()=>assert.fail('owner is not asked'),send:async(host,args)=>{assert.deepEqual(args,['.devdroid/browser/runtime/scripts/sign-in.mjs','carry-in','demo']);return {holdingMachine:OTHER};}});
  assert.equal(r.approvedBy,'owner-terminal');
  await assert.rejects(carryTo(file,'demo',demo,'laptop-two',{...base,owner:true,send:async()=>({holdingMachine:machineId()})}),{code:'CARRY_SAME_MACHINE'});
  await assert.rejects(carryTo(file,'demo',demo,'-oProxyCommand=x',{...base,owner:true}),{code:'CARRY_HOST'});
  assert.deepEqual(destination(read(file),'laptop-two').known,true);
});
test('the state travels on ssh stdin only, never in its arguments, and remote refusals come back by code',async t=>{
  const dir=temp(t),seen=path.join(dir,'seen'),ssh=path.join(dir,'ssh.mjs');fs.mkdirSync(seen,{mode:0o700});
  fs.writeFileSync(ssh,`#!/usr/bin/env node
import fs from 'node:fs';const out=${JSON.stringify(seen)};fs.writeFileSync(out+'/argv.json',JSON.stringify(process.argv.slice(2)),{mode:0o600});
const chunks=[];for await(const c of process.stdin)chunks.push(c);const body=Buffer.concat(chunks).toString();fs.writeFileSync(out+'/stdin',body,{mode:0o600});
if(process.argv.at(-1).includes('refuse')){console.error(JSON.stringify({ok:false,code:'CONTROL_PERMISSIONS',error:'Unsafe control directory'}));process.exit(1);}
console.log(JSON.stringify({ok:true,data:{holdingMachine:'${OTHER}',received:body.length}}));`,{mode:0o700});
  const payload=JSON.stringify({snapshot:{cookies:[{value:SENTINEL}]}});
  const r=await sendOverSSH('laptop-two',['/opt/cli.mjs','carry-in','demo'],payload,{ssh});
  assert.equal(r.received,payload.length);const argv=read(path.join(seen,'argv.json'));
  assert.deepEqual(argv.slice(0,5),['-T','-o','BatchMode=yes','--','laptop-two']);assert.equal(argv[5],"'node' '/opt/cli.mjs' 'carry-in' 'demo'");assert.ok(!argv.join(' ').includes(SENTINEL));
  assert.equal(fs.readFileSync(path.join(seen,'stdin'),'utf8'),payload);
  await assert.rejects(sendOverSSH('laptop-two',['/opt/cli.mjs','carry-in','refuse'],payload,{ssh}),e=>e.code==='CONTROL_PERMISSIONS'&&!e.message.includes(SENTINEL));
  await assert.rejects(sendOverSSH('-evil',[],payload,{ssh}),{code:'CARRY_HOST'});
});
test('through the real command on the other end, the carried login arrives on stdin and is refused on the machine it came from',async t=>{
  const {dir,file,demo}=setup(t),ssh=path.join(dir,'ssh.sh');
  fs.writeFileSync(ssh,'#!/bin/sh\nshift 4\nshift\nexec sh -c "$1"\n',{mode:0o700});
  const payload=JSON.stringify({version:1,login:'demo',from:machineId(),record:{sites:demo.sites},snapshot:snapshot()});
  await assert.rejects(sendOverSSH('laptop-two',[path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',file,'carry-in','demo'],payload,{ssh}),e=>e.code==='CARRY_SAME_MACHINE'&&!e.message.includes(SENTINEL));
  await assert.rejects(sendOverSSH('laptop-two',[path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',file,'carry-in','demo'],'{"not json '+SENTINEL,{ssh}),e=>e.code==='CARRY_INPUT'&&!e.message.includes(SENTINEL));
});
test('the receiving machine makes the login with the same sites, writes the state into Chrome, marks it and checks it',async t=>{
  const dir=temp(t),file=path.join(dir,'accounts.json'),holder=account(dir,'work'),source=account(dir,'demo');writeNew(file,{version:1,accounts:{work:holder}});
  const written=[];const payload={version:1,login:'demo',from:OTHER,record:{label:'Demo',primary:'portal',sites:source.sites},snapshot:snapshot()};
  const r=await receive(file,'demo',payload,{pid:async()=>null,chrome:()=>'/chrome',launch:fakeLaunch([]),write:async(port,s,origins)=>{written.push({cookies:s.cookies.length,origins});return {cookies:{carried:2,of:2},origins:[{origin:origins[0],localStorage:{carried:1,of:1},indexedDB:{carried:1,of:1,skipped:[]}}]};},check:async(f,n)=>{assert.equal(n,'demo');return {status:'signed-in'};}});
  assert.equal(r.created,true);assert.deepEqual(r.check,{passed:true});assert.equal(r.holdingMachine,machineId());assert.deepEqual(written,[{cookies:2,origins:['https://portal.example.invalid']}]);
  const made=read(file).accounts.demo;assert.equal(made.machine.id,machineId());assert.deepEqual(made.permissions,[]);assert.deepEqual(made.sites,source.sites);assert.notEqual(made.bridge.port,holder.bridge.port);
  assert.equal(readMarker(made.bridge.profileDir).carried.from,OTHER);assert.equal(payload.snapshot,null);
  assert.ok(!JSON.stringify(r).includes(SENTINEL));assert.deepEqual(scan(dir,SENTINEL),[]);
  const failed=await receive(file,'demo',{...payload,snapshot:snapshot()},{pid:async()=>null,chrome:()=>'/chrome',launch:fakeLaunch([]),write:async()=>({cookies:{carried:2,of:2},origins:[]}),check:async()=>{throw Object.assign(Error('signed out'),{code:'SIGNED_OUT'});}});
  assert.deepEqual(failed.check,{passed:false,code:'SIGNED_OUT'});assert.equal(failed.created,false);
});
test('the receiving machine refuses its own state, other sites under the same name, and malformed payloads',async t=>{
  const dir=temp(t),file=path.join(dir,'accounts.json'),holder=account(dir,'work');writeNew(file,{version:1,accounts:{work:holder}});
  const other={...holder.sites.portal,signInUrl:'https://other.example.invalid/',identity:{kind:'generic',url:'https://other.example.invalid/',expected:{}}};
  const p=(over={})=>({version:1,login:'work',from:OTHER,record:{primary:'portal',sites:{portal:other}},snapshot:snapshot(),...over});
  await assert.rejects(receive(file,'work',p({from:machineId()})),{code:'CARRY_SAME_MACHINE'});
  await assert.rejects(receive(file,'work',p()),{code:'CARRY_SITE_MISMATCH'});
  await assert.rejects(receive(file,'work',p({login:'other'})),{code:'CARRY_INPUT'});
  const lone=temp(t),f2=path.join(lone,'accounts.json'),shared={...account(lone,'shared'),machine:{...account(lone).machine,exclusive:false}};writeNew(f2,{version:1,accounts:{shared}});
  const carried=await receive(f2,'demo',p({login:'demo'}),{pid:async()=>null,chrome:()=>'/chrome',launch:fakeLaunch([]),write:async()=>({cookies:{carried:0,of:0},origins:[]}),check:async()=>({status:'signed-in'})});assert.equal(carried.created,true);
  await assert.rejects(readPayload({isTTY:true}),{code:'CARRY_INPUT'});
  await assert.rejects(readPayload((async function*(){yield Buffer.from('{"broken '+SENTINEL);})()),e=>e.code==='CARRY_INPUT'&&!e.message.includes(SENTINEL));
});
test('a login\'s origins come from its record',t=>{
  const a=account(temp(t));assert.deepEqual(loginOrigins(a),['https://portal.example.invalid']);
});
