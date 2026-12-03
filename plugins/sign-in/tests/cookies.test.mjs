import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';
import { siteDomain, learn, verdict, validCookies } from '../lib/cookies.mjs';
import { openPlain } from '../lib/plain.mjs';
import { check } from '../lib/sign-in.mjs';
import { atomicJSON, read, machineId } from '../lib/core.mjs';
import { config } from './support.mjs';
const DAY=86400000,now=Date.UTC(2026,10,27);

test('a site\'s cookies are those of its own domain',()=>{
  assert.equal(siteDomain('https://www.youtube.com/'),'youtube.com');assert.equal(siteDomain('https://shop.example.co.uk/x'),'example.co.uk');assert.equal(siteDomain('https://arxiv.org/'),'arxiv.org');
});
test('sign-in cookies are the long-lived names that appeared while signing in; names and hosts only',()=>{
  const before=[{host:'.youtube.com',name:'PREF',expires:now+400*DAY}];
  const after=[...before,{host:'.youtube.com',name:'LOGIN_INFO',expires:now+400*DAY,httpOnly:true},{host:'.youtube.com',name:'GPS',expires:now+DAY/2,httpOnly:true},{host:'www.youtube.com',name:'SESSION',expires:0,httpOnly:true}];
  assert.deepEqual(learn(before,after,now),[{host:'youtube.com',name:'LOGIN_INFO'}]);
  assert.equal(validCookies([{host:'youtube.com',name:'LOGIN_INFO'}]),true);assert.equal(validCookies([{host:'x',name:'y',value:'secret'}]),false);
});
test('learned cookies all present and unexpired is signed in; any gone or expired is signed out',()=>{
  const learned=[{host:'youtube.com',name:'LOGIN_INFO'}];
  assert.equal(verdict(learned,[{host:'.youtube.com',name:'LOGIN_INFO',expires:now+DAY}],now),'present');
  assert.equal(verdict(learned,[{host:'.youtube.com',name:'LOGIN_INFO',expires:now-1}],now),'missing');
  assert.equal(verdict(learned,[],now),'missing');assert.equal(verdict([],[],now),null);
});
const origin='https://www.example.test';
const login=learned=>({machine:{id:machineId(),exclusive:true,ssh:null},bridge:{profileDir:'/tmp/p',port:19399},primary:'tube',sites:{tube:{signInUrl:origin+'/',identity:{kind:'generic',url:origin+'/',expected:{},...(learned?{signInCookies:learned}:{})}}}});
const deps=extra=>({preflight:async()=>{},sleep:async()=>{},binary:async()=>'/fake/chrome',pid:async()=>null,stop:async()=>{},launch:()=>999999,raise:async()=>{},check:async()=>({status:'signed-in'}),enroll:async()=>({}),...extra});
test('the first plain sign-in learns the cookies that appeared; later ones finish by themselves when those arrive',async()=>{
  let reads=0,recorded;
  const first=await openPlain('accounts.json','t',login(),undefined,deps({ask:async()=>'done',readCookies:()=>reads++?[{host:'.example.test',name:'auth',expires:Date.now()+30*DAY,httpOnly:true}]:[],recordCookies:async list=>{recorded=list;}}));
  assert.equal(first.status,'completed');assert.deepEqual(recorded,[{host:'example.test',name:'auth'}]);
  let n=0;const later=await openPlain('accounts.json','t',login([{host:'example.test',name:'auth'}]),undefined,deps({ask:(t,m,{signal})=>new Promise(r=>signal.addEventListener('abort',()=>r('finished'))),readCookies:()=>n++<2?[]:[{host:'.example.test',name:'auth',expires:Date.now()+30*DAY}]}));
  assert.equal(later.status,'completed','finished without Done once the learned cookies arrived');
});
test('check: learned cookies gone is signed out with no page read; present outweighs a page that only looks signed out',async t=>{
  const f=config(t),d=read(f.file);d.accounts.work.sites.portal.identity={kind:'generic',url:d.accounts.work.sites.portal.signInUrl,expected:{},recordedAt:'2026-11-27T00:00:00.000Z',signInCookies:[{host:'example.invalid',name:'auth'}]};atomicJSON(f.file,d);const a=d.accounts.work;
  let pageReads=0;const base={guard:async()=>{},verify:async()=>({contextId:'ctx'}),delay:async()=>{},execute:async(x,args)=>{if(args.includes('eval')){pageReads++;return {state:'signed-out',identity:{},reason:'sign-in control "Sign in"'};}return {};}};
  await assert.rejects(check(f.file,'work',a,'portal',{...base,cookies:async()=>'missing'}),e=>e.code==='SIGNED_OUT'&&/cookies/.test(e.message));assert.equal(pageReads,0);
  const r=await check(f.file,'work',a,'portal',{...base,cookies:async()=>'present'});assert.equal(r.status,'signed-in');assert.equal(r.evidence,'sign-in cookies');
});
test('without learned cookies, OpenCLI\'s own account check for the site decides when it has one',async t=>{
  const f=config(t),d=read(f.file);d.accounts.work.sites.portal.identity={kind:'generic',url:d.accounts.work.sites.portal.signInUrl,expected:{},recordedAt:'2026-11-27T00:00:00.000Z'};atomicJSON(f.file,d);const a=d.accounts.work;
  const base={guard:async()=>{},verify:async()=>({contextId:'ctx'}),delay:async()=>{},execute:async(x,args)=>args.includes('eval')?{state:'signed-out',identity:{},reason:'sign-in control'}:{}};
  await assert.rejects(check(f.file,'work',a,'portal',{...base,whoami:async()=>({loggedIn:false})}),e=>e.code==='SIGNED_OUT'&&/reports no signed-in account/.test(e.message));
  const r=await check(f.file,'work',a,'portal',{...base,whoami:async()=>({loggedIn:true})});assert.equal(r.status,'signed-in');assert.match(r.evidence,/account check/);
});
test('whoami adapters are matched by domain from OpenCLI\'s effective registry',async t=>{
  const {adapterFor,reading}=await import('../lib/whoami.mjs'),fs=await import('node:fs'),path=await import('node:path'),{temp}=await import('./support.mjs');
  const file=path.join(temp(t),'m.json');fs.writeFileSync(file,JSON.stringify([{site:'tube',name:'whoami',access:'read',browser:true,domain:'www.tube.test'},{site:'tube',name:'search',access:'read',browser:true,domain:'www.tube.test'}]));
  const registry=new Map(JSON.parse(fs.readFileSync(file,'utf8')).map(c=>[c.site+'/'+c.name,c]));
  assert.equal(await adapterFor('https://m.tube.test/watch',registry),'tube');assert.equal(await adapterFor('https://other.test/',registry),null);
  assert.deepEqual(reading([{logged_in:true,name:'A'}]),{loggedIn:true});assert.deepEqual(reading({ok:true,data:{logged_in:true,site:'tube'}}),{loggedIn:true});assert.equal(reading({}),null);
});
test('only HttpOnly cookies are learned: whatever the page\'s scripts write (analytics, advertising, flags) never is, whatever its name',()=>{
  const after=[['__gads',false],['_ga_X1',false],['any_new_tracker',false],['gc_has_previously_signed_in',false],['gc_signed_in',true]].map(([name,httpOnly])=>({host:'.example.test',name,expires:now+400*DAY,httpOnly}));
  assert.deepEqual(learn([],after,now).map(c=>c.name),['gc_signed_in']);
});
test('before a login\'s browser closes, its own sites\' session cookies get an expiry; other sites\' are left alone',async()=>{
  const {keepSessions}=await import('../lib/cookies.mjs');let set;
  const cdp=async(port,work)=>work(async(method,params)=>{if(method==='Storage.getCookies')return {cookies:[{name:'sid',value:'v',domain:'.example.test',path:'/',session:true,expires:-1,size:5},{name:'keep',value:'v',domain:'.example.test',path:'/',session:false,expires:2e9},{name:'other',value:'v',domain:'.elsewhere.test',path:'/',session:true,expires:-1}]};set=params;return {};});
  assert.equal(await keepSessions(1,['https://www.example.test'],cdp,{now:Date.UTC(2026,10,27)}),1);
  assert.deepEqual(set.cookies.map(c=>c.name),['sid']);assert.equal(set.cookies[0].expires,Math.floor(Date.UTC(2026,10,27)/1000)+30*86400);assert.equal('session' in set.cookies[0],false);
});
test('a watched plain sign-in gives its pop-up the stop signal, with nothing to confirm: it closes by itself',async()=>{
  let got,n=0;
  const later=await openPlain('accounts.json','t',login([{host:'example.test',name:'auth'}]),undefined,deps({ask:(t,m,options)=>{got=options;return new Promise(r=>options.signal.addEventListener('abort',()=>r('finished')));},readCookies:()=>n++<2?[]:[{host:'.example.test',name:'auth',expires:Date.now()+30*DAY,httpOnly:true}]}));
  assert.ok(got?.signal,'the pop-up is given the stop signal');assert.equal(got.watching,true,'it is the watch-only pop-up');assert.equal(later.status,'completed');
});
