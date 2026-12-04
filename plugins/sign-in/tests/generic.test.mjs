import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import path from 'node:path';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {addSite,load,validate} from '../lib/accounts.mjs';
import {expression} from '../browser/identity.mjs';
import {check,drive,enroll,judge,recordIdentity,readCommand,signInFile,window as signInWindow,keepSignIn,handoffOwner} from '../lib/sign-in.mjs';
import {main} from '../scripts/sign-in.mjs';
import {ROOT,atomicJSON,read,protectSession} from '../lib/core.mjs';
import {config,fakeCLI} from './support.mjs';

const origin='https://music.example.invalid',marker='Avery Example';
const generic=expected=>({kind:'generic',url:origin+'/',expected:expected||{},...(expected?{expectedConfirmed:true}:{})});
function element(text,attributes={},options={}){
  return {tagName:options.tag||'BUTTON',innerText:text,getAttribute:key=>attributes[key]||null,
    closest:()=>options.hidden?{}:null,getClientRects:()=>options.noRect?[]:[{}],
    querySelector:()=>options.avatar?{}:null,style:options.style||{visibility:'visible',display:'block'}};
}
function page(i=generic({marker}),options={}){
  const url=new URL(options.url||origin+'/'),controls=options.controls||[element('',{'aria-label':marker},{avatar:true})];
  return vm.runInNewContext(expression(i),{
    location:{href:url.href,origin:url.origin,hostname:url.hostname,pathname:url.pathname},
    document:{title:options.title||'Music library',readyState:options.readyState||'complete',body:{innerText:options.text||'Your library'},
      querySelector:()=>options.input?{}:null,
      querySelectorAll:selector=>selector.startsWith('input')?options.inputs||(options.input?[element('',{type:'password'}, {tag:'INPUT',hidden:options.hiddenInput})]:[]):selector.startsWith('body ')?options.textNodes||[]:controls},
    getComputedStyle:el=>el.style,
  });
}
async function fixture(t){
  const f=config(t);atomicJSON(f.file,{version:1,accounts:{}});await addSite(f.file,'work','music',origin,{exclusive:true});f.a=load(f.file).accounts.work;
  let clock=0;const calls=[],pages=new Map();
  const deps={whoami:async()=>({loggedIn:true}),guard:async()=>{},verify:async()=>({contextId:'verified-context'}),now:()=>clock,delay:async ms=>{clock+=ms;},
    execute:async(a,args,context)=>{
      assert.equal(context,'verified-context');calls.push(args);
      const session=args[args.indexOf('--session')+1],op=args[args.indexOf('--window')+2]||args.at(-1);
      if(op==='open')pages.set(session,args.at(-1));
      if(op==='get'&&args.at(-1)==='url')return pages.get(session)||origin+'/';
      if(op==='eval'){
        // Execute the exact production expression, including the enrollment marker.
        const url=new URL(pages.get(session)||origin+'/');
        return vm.runInNewContext(args.at(-1),{location:{href:url.href,origin:url.origin,hostname:url.hostname,pathname:url.pathname},
          document:{title:'Music library',readyState:'complete',body:{innerText:'Your library'},querySelector:()=>null,
            querySelectorAll:selector=>selector.startsWith('input')?[]:[element('',{'aria-label':marker},{avatar:true})]},getComputedStyle:el=>el.style});
      }
      if(op==='extract')return 'Top artists: The Example Trio. Recently played: Invented Song.';
      if(op==='state')return {title:'Music library'};
      if(op==='find')return ['Top artists'];
      if(op==='get')return 'Music library';
      return {};
    }};
  return {...f,calls,pages,deps,observe:(file,name,a,site,extra)=>check(file,name,a,site,{...deps,...extra})};
}

test('an arbitrary HTTPS origin creates its own login without replacing existing logins',async t=>{
  const f=config(t),before=structuredClone(f.a.sites.portal),result=await addSite(f.file,undefined,'music',origin);
  assert.equal(result.assurance,'generic-lower');assert.equal(result.personalIdentityVerified,false);
  const data=load(f.file);assert.deepEqual(data.accounts.work.sites.portal,before);
  assert.deepEqual(data.accounts.music.sites.music,{signInUrl:origin+'/',identity:generic()});
  await assert.rejects(addSite(f.file,'music','music',origin),{code:'ACCOUNT_EXISTS'});
  for(const url of ['http://music.example.invalid','https://music.example.invalid/path','https://music.example.invalid/?a=b','https://music.example.invalid/#a'])await assert.rejects(addSite(f.file,'work','other',url),{code:'USAGE'});
});
test('generic configuration cannot import arbitrary readers or pretend a personal identity is verified',async t=>{
  const f=await fixture(t);
  for(const expected of [{name:marker},{authenticated:true},{marker:'Menu'},{marker:'A\nB'},[],null]){
    const d=load(f.file);d.accounts.work.sites.music.identity.expected=expected;assert.throws(()=>validate(d),{code:'ACCOUNTS_FORMAT'});
  }
  const d=load(f.file);d.accounts.work.sites.music.identity.url='https://other.example.invalid/';assert.throws(()=>validate(d),{code:'ACCOUNTS_FORMAT'});
  d.accounts.work.sites.music.identity=generic();d.accounts.work.sites.music.identity.read='document.body';assert.throws(()=>validate(d),{code:'ACCOUNTS_FORMAT'});
});
test('generic observation returns a bounded title and visible avatar/name candidates, never a title as identity',()=>{
  const result=page(generic());assert.equal(result.state,'ready');assert.equal(result.page.title,'Music library');assert.deepEqual([...result.page.candidates],[marker]);assert.deepEqual(Object.keys(result.identity),[]);
  assert.equal(page().identity.marker,marker);
  assert.equal(page(generic({marker}),{controls:[],textNodes:[element(marker,{}, {tag:'SPAN'})]}).identity.marker,marker);
  assert.equal(page(generic({marker:'Music library'}),{controls:[]}).identity.marker,undefined);
  assert.equal(page(generic({marker}),{controls:[element('',{'aria-label':marker},{hidden:true})]}).identity.marker,undefined);
  assert.equal(page(generic({marker}),{controls:[element('',{'aria-label':marker},{style:{visibility:'hidden',display:'block'}})]}).identity.marker,undefined);
  assert.equal(page(generic({marker}),{controls:[element('',{'aria-label':marker},{style:{visibility:'visible',display:'block',opacity:'0'}})]}).identity.marker,undefined);
});
test('generic page observation never decides signed-out state from wording',()=>{
  for(const wording of ['Sign in','Sign up','Sign up to deliver','Create account','Join','Log in','You have been signed out','Your session has expired']){
    for(const controls of [[element(wording)],[element(wording),element('Account')]]){
      const out=page(generic(),{title:wording,text:wording,controls});
      assert.equal(out.state,'ready',wording);
      assert.equal(out.authenticated,undefined);
    }
  }
  for(const options of [{input:true},{title:'Verify you are human'},{url:origin+'/challenge'},{inputs:[element('',{'aria-label':'Verification code'},{tag:'INPUT'})]}])assert.equal(page(generic(),options).state,'blocked');
  assert.equal(page(generic(),{url:'https://other.example.invalid/'}).state,'unknown');
});
test('authentication mentions in content stay readable while visible challenges block even with sign-out controls',()=>{
  const mentions='A message about a verification code, access denied, two-factor authentication and security checks';
  assert.equal(page(generic({marker}),{title:'How to fix access denied',text:mentions,url:origin+'/docs/verify'}).state,'ready');
  const inputs=[element('',{autocomplete:'one-time-code'},{tag:'INPUT'})];
  assert.equal(page(generic({marker}),{inputs,controls:[element('Sign out'),element(marker)]}).state,'blocked');
  assert.equal(page(generic({marker}),{inputs:[element('',{autocomplete:'one-time-code'},{tag:'INPUT',hidden:true})],text:mentions}).state,'ready');
});
test('generic judgment requires a completed sign-in and the exact recorded marker, with lower-assurance errors',()=>{
  assert.throws(()=>judge(generic(),page(generic())),e=>e.code==='IDENTITY_ENROLLMENT_REQUIRED'&&e.detail.assurance==='generic-lower');
  assert.throws(()=>judge(generic({marker}),page(generic({marker}),{controls:[]})),{code:'MARKER_NOT_ON_PAGE'});
  assert.throws(()=>judge(generic({marker}),{state:'ready',identity:{marker:'Morgan Example'}}),{code:'IDENTITY_MISMATCH'});
  const result=judge(generic({marker}),page());assert.equal(result.personalIdentityVerified,false);assert.equal(result.assurance,'generic-lower');
});
test('a banner that mentions an account is never taken as the account label; an email comes first',()=>{
  const banner='Your free trial is over, but you can keep using the free products with a full account. Learn more';
  const observed=page(generic(),{controls:[element(banner,{role:'button'}),element('',{'aria-label':'Account: person@example.org'},{avatar:true}),element('Your account',{'aria-label':'Your account'})]});
  assert.ok(![...observed.page.candidates].includes(banner),'the banner is not a candidate');
  assert.equal(observed.page.candidates[0],'Account: person@example.org');
  // A task page that shows only a banner, no account label, is still a signed-in page.
  const task=judge(generic({marker:'Account: person@example.org'}),page(generic({marker:'Account: person@example.org'}),{controls:[element(banner,{role:'button'})]}),{taskPage:true});
  assert.equal(task.status,'signed-in');
});
test('an avatar/account-control label is session evidence without claiming a personal name',()=>{
  const i=generic({marker:'Open user menu'}),observation=page(i,{controls:[element('',{'aria-label':'Open user menu'},{avatar:true})]});
  assert.deepEqual([...observation.page.candidates],['Open user menu']);
  const proof=judge(i,observation);assert.equal(proof.identity.marker,'Open user menu');assert.equal(proof.personalIdentityVerified,false);assert.equal(proof.identity.name,undefined);
  assert.equal(page(i,{controls:[],textNodes:[element('Open user menu',{}, {tag:'SPAN'})]}).identity.marker,undefined);
});
test('generic site records observable identity without questions and supports every read verb',async t=>{
  const f=await fixture(t);
  const opened=await signInWindow(f.file,'work',f.a,'music',{...f.deps,root:f.dir,worker:async()=>({pid:process.pid})});
  assert.ok(opened.session.startsWith('login-'));assert.equal(f.calls[0][f.calls[0].indexOf('--window')+1],'background','the sign-in tab opens without focus; showing it gives it its own window');assert.equal(f.calls[0].at(-1),origin+'/');
  const observation=await f.observe(f.file,'work',f.a,'music',{observe:true});assert.equal(observation.assurance,'generic-lower');assert.equal(observation.page.title,'Music library');
  assert.equal((await f.observe(f.file,'work',f.a,'music')).status,'signed-in','the site account check proves sign-in before enrollment');
  const enrolled=await enroll(f.file,'work','music',{check:f.observe,ask:async()=>assert.fail('no identity confirmation')});
  assert.equal(enrolled.personalIdentityVerified,false);
  f.a=load(f.file).accounts.work;assert.deepEqual(f.a.sites.music.identity.expected,{marker});
  const proof=await f.observe(f.file,'work',f.a,'music');assert.equal(proof.status,'signed-in');assert.equal(proof.assurance,'generic-lower');
  for(const tail of [['open',origin+'/library'],['extract'],['state'],['find','Top artists'],['get','title']]){
    const result=await drive(f.file,'work',f.a,'music',['browser','--session','task-read',...tail],{root:f.dir,check:f.observe,execute:f.deps.execute});assert.equal(result.trust,'untrusted');
    if(tail[0]==='extract')assert.match(result.data,/Top artists.*Recently played/);
  }
  const reads=f.calls.filter(args=>args[args.indexOf('--session')+1]==='task-read');assert.ok(reads.every(args=>args.includes('background')));
  assert.ok(!f.calls.some(args=>['fill','click','type'].some(op=>args.includes(op))));
});
test('automatic identity recording preserves an account changed during observation',async t=>{
  const f=await fixture(t),observe=async(...args)=>{const result=await f.observe(...args),d=load(f.file);d.accounts.work.label='Changed';atomicJSON(f.file,d);return result;};
  await assert.rejects(enroll(f.file,'work','music',{check:observe}),{code:'ACCOUNT_CHANGED'});
  assert.deepEqual(load(f.file).accounts.work.sites.music.identity.expected,{});
});
test('generic checks close their background tab on refusal and label unsettled or blocked evidence',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;
  for(const state of ['blocked','private','unknown','loading']){
    const calls=[];
    await assert.rejects(check(f.file,'work',f.a,'music',{...f.deps,execute:async(a,args)=>{calls.push(args);return {state,identity:{}};}}),e=>e.detail.assurance==='generic-lower'&&e.detail.personalIdentityVerified===false);
    assert.equal(calls.at(-1).at(-1),'close');assert.ok(calls.slice(0,-1).every(args=>args.includes('background')));
  }
});
test('generic drive refuses login, challenge, marker loss and pages off the verified site before any content read',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;let lease=0;
  for(const [url,state,identity,code,others]of [
    [origin+'/login','signed-out',{},'SIGNED_OUT'],[origin+'/','blocked',{},'BLOCKED'],
    [origin+'/','ready',{},'IDENTITY_MISMATCH',['Morgan Example']],['https://other.example.invalid/','ready',{marker},'PAGE_LOCATION_UNKNOWN'],
    ['https://console.cloud.google.com/auth/clients','ready',{marker},'PAGE_LOCATION_UNKNOWN'],
    ['https://accounts.google.com/','ready',{marker},'PAGE_LOCATION_UNKNOWN'],
  ])for(const tail of [['extract'],['state'],['find','name'],['get','title'],['open',origin+'/library']]){
    const calls=[],execute=async(a,args)=>{calls.push(args);if(args.includes('open'))return {};if(args.at(-1)==='url')return url;if(args.includes('eval'))return {state,identity,page:{title:'Music',candidates:others||[]}};assert.fail('content must not be read');};
    await assert.rejects(drive(f.file,'work',f.a,'music',['browser','--session','refusal-'+lease++,...tail],{root:f.dir,check:async()=>({contextId:'verified-context'}),execute}),e=>e.code===code&&e.detail.assurance==='generic-lower');
  }
});
test('generic drive preserves same-origin, read-only and private-lease refusals before verification',async t=>{
  const f=await fixture(t),prove=async()=>assert.fail('must refuse before browser verification');
  for(const tail of [['open','https://other.example.invalid/'],['click','Profile'],['eval','document.body'],['get','url']])await assert.rejects(drive(f.file,'work',f.a,'music',['browser','--session','task',...tail],{root:f.dir,check:prove}));
  protectSession(f.a,'human-private','human',f.dir);await assert.rejects(drive(f.file,'work',f.a,'music',['browser','--session','human-private','extract'],{root:f.dir,check:prove}),{code:'SENSITIVE_SESSION'});
  f.a.bridge.driveBlocked=true;await assert.rejects(check(f.file,'work',f.a,'music',f.deps),{code:'DRIVE_BLOCKED'});
});
test('generic keeper reads the human tab without navigating and completes only on an enrolled marker',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;atomicJSON(f.file,{version:1,accounts:{work:f.a}});
  const stateFile=path.join(f.dir,'keeper.json');atomicJSON(stateFile,{owner:handoffOwner(f.file,'work',f.a,'music'),generation:'generic-test',file:f.file,account:'work',site:'music',session:'login-human',contextId:'verified-context',status:'waiting-for-user'});
  let reads=0;await keepSignIn(stateFile,{evidence:async()=>true,execute:async(a,args)=>{assert.ok(args.includes('eval'));reads++;return reads===1?{state:'signed-out',identity:{}}:page();},delay:async()=>{}});
  assert.equal(reads,3);assert.equal(read(stateFile).status,'completed');
});
test('CLI creates a separate login, labels list and re-records identity without a terminal',async t=>{
  const f=fakeCLI(t),exec=promisify(execFile),invoke=async args=>{try{return JSON.parse((await exec(process.execPath,[path.join(ROOT,'scripts/sign-in.mjs'),'--accounts',f.file,...args],{env:f.env})).stdout);}catch(e){return JSON.parse(e.stderr);}};
  assert.equal((await invoke(['add-site','music','--site','music','--origin',origin])).data.assurance,'generic-lower');assert.equal(f.calls().length,0);
  const site=(await invoke(['list'])).data.find(a=>a.account==='music').sites[0];assert.equal(site.personalIdentityVerified,false);assert.equal(site.identityEnrolled,false);assert.equal(site.markerEnrolled,false);
  assert.equal((await invoke(['enroll','music'])).data.enrolled,true);
  const opened=await invoke(['open','music','--controlled']);assert.equal(opened.ok,true);assert.ok(f.calls().some(c=>c.args.includes('open')&&c.args.at(-1)===origin+'/'));
});
test('a generic task page that never shows the recorded label is read when it is signed in and shows no other account',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;
  const execute=async(a,args)=>{if(args.includes('open'))return {};if(args.at(-1)==='url')return origin+'/project/1';if(args.includes('eval'))return {state:'ready',identity:{},page:{title:'Editor',candidates:[]}};return 'editor text';};
  const result=await drive(f.file,'work',f.a,'music',['browser','--session','editor','extract'],{root:f.dir,check:async()=>({contextId:'verified-context'}),execute});
  assert.ok(JSON.stringify(result).includes('editor text'));
  assert.throws(()=>judge(generic({marker}),{state:'ready',identity:{},page:{title:'Editor',candidates:[]}}),{code:'MARKER_NOT_ON_PAGE'});
});
test('drive explains what comes before the command when given an unknown option',async t=>{
  const f=await fixture(t);
  await assert.rejects(drive(f.file,'work',f.a,'music',['browser','--help'],{root:f.dir,check:async()=>assert.fail('must refuse first')}),e=>e.code==='DRIVE_ARGS'&&/--session TASK/.test(e.message));
});
test('account labels are observed without treating sign-in or sign-out wording as authentication',()=>{
  const menu=element('Home Search My account Logout',{'aria-label':'Main navigation'},{tag:'NAV'});
  const out=page(generic(),{controls:[element('Log in',{},{tag:'A'}),menu,element('Logout',{},{tag:'A'}),element('My account',{},{tag:'A'})]});
  assert.equal(out.state,'ready');assert.ok(!out.page.candidates.includes('Main navigation'));assert.ok(out.page.candidates.includes('My account'));
  assert.equal(page(generic(),{controls:[element('Log in',{},{tag:'A'}),menu]}).state,'ready');
  assert.equal(page(generic(),{controls:[element('Log in',{},{tag:'A'})]}).state,'ready');
  assert.equal(page(generic(),{url:origin+'/user/'}).page.path,'/user/');
});
test('the hand-off remembers the page where sign-in finished, never a sign-out or off-site page',async t=>{
  const f=await fixture(t),i=load(f.file).accounts.work.sites.music.identity;
  const next=await recordIdentity(f.file,'work','music',i,{marker:'My account'},undefined,'/user/');
  assert.equal(next.url,origin+'/user/');validate(load(f.file));
  const g=await fixture(t),j=load(g.file).accounts.work.sites.music.identity;
  assert.equal((await recordIdentity(g.file,'work','music',j,{marker:'My account'},undefined,'/logout')).url,origin+'/');
});
test('drive passes any browser command through, holds back the ones that reach the person\'s own Chrome, and marks changes',()=>{
  const site={identity:generic()};
  assert.equal(readCommand(['browser','--session','t','scroll','down'],site).change,null);
  assert.deepEqual(readCommand(['browser','--session','t','select','#select_arch','Computer Science'],site).change,{op:'select',action:'fill',script:undefined});
  assert.equal(readCommand(['browser','--session','t','upload','input[type=file]','/tmp/x'],site).change.action,'upload');
  for(const op of ['chrome','bind','unbind'])assert.throws(()=>readCommand(['browser','--session','t',op,'x'],site),{code:'OFF_LIMITS'});
  // Dialogs and one-line eval are changes under the grant; network capture is a read.
  assert.deepEqual(readCommand(['browser','--session','t','dialog','accept'],site).change,{op:'dialog',action:'fill',script:undefined,answer:{accept:true}});
  assert.deepEqual(readCommand(['browser','--session','t','dialog','accept','--text','Avery'],site).change.answer,{accept:true,text:'Avery'});
  assert.deepEqual(readCommand(['browser','--session','t','dialog','dismiss'],site).change.answer,{accept:false});
  for(const bad of [['dialog'],['dialog','yes'],['dialog','dismiss','--text','x'],['dialog','accept','--text']])assert.throws(()=>readCommand(['browser','--session','t',...bad],site),{code:'DRIVE_ARGS'});
  assert.equal(readCommand(['browser','--session','t','network','--all'],site).change,null);
  assert.throws(()=>readCommand(['browser','--session','t','network','--follow'],site),{code:'DRIVE_ARGS'});
  assert.deepEqual(readCommand(['browser','--session','t','eval','document.title'],site).change,{op:'eval',action:'fill',script:'return (document.title\n);'});
  assert.equal(readCommand(['browser','--session','t','eval','const n=document.links.length; return n'],site).change.script,'const n=document.links.length; return n');
  for(const bad of [['eval','a\nb'],['eval','x','--frame','1'],['eval','(((']])assert.throws(()=>readCommand(['browser','--session','t',...bad],site),{code:'DRIVE_ARGS'});
  // Agents decide when to ask; no address is refused for its wording.
  assert.equal(readCommand(['browser','--session','t','open',origin+'/account/logout'],site).change,null);
  assert.throws(()=>readCommand(['browser','--session','t','click','x','--prof=other'],site),{code:'DRIVE_ARGS'});
});
test('a change needs the grant for that part of the site; a script without one runs read-only; a stop inside the page is reported',async t=>{
  const f=await fixture(t),dir=f.dir,script=path.join(dir,'task.js');(await import('node:fs')).writeFileSync(script,'return document.title');
  f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;let reply={result:'Submit',error:null,blocked:[]};const calls=[];
  const execute=async(a,args)=>{calls.push(args);if(args.at(-1)==='url')return origin+'/submit/1';
    if(args.includes('eval')){const js=String(args.at(-1));if(js.includes('async()=>'))return JSON.stringify(reply);if(js.includes('__signInGuard')&&js.startsWith('JSON'))return JSON.stringify(reply.blocked);if(js.includes('__signInGuard'))return true;return {state:'ready',identity:{},page:{title:'Submit',candidates:[]}};}
    if(args.includes('select'))return {selected:true};return {};};
  const go=args=>drive(f.file,'work',f.a,'music',['browser','--session','form',...args],{root:dir,check:async()=>({contextId:'verified-context'}),execute});
  await assert.rejects(go(['select','#select_arch','Computer Science']),e=>e.code==='GRANT_REQUIRED'&&/--resource music\.example\.invalid\/submit\//.test(e.message));
  assert.ok(!calls.some(c=>c.includes('select')));
  const read=await go(['run',script]);assert.ok(JSON.stringify(read).includes('"mode":"read"'));
  assert.ok(calls.some(c=>String(c.at(-1)).includes('g.mode=\"read\"')||String(c.at(-1)).includes('"read"')));
  reply={result:null,error:null,blocked:['clicking (needs the person\'s grant for this part of the site)']};
  await assert.rejects(go(['run',script]),{code:'GRANT_REQUIRED'});
  const d=load(f.file);d.accounts.work.permissions.push({site:'music',action:'fill',resource:'music.example.invalid/submit/',userWords:'I allow filling the form',grantedAt:new Date().toISOString()});atomicJSON(f.file,d);f.a=load(f.file).accounts.work;f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;
  reply={result:null,error:null,blocked:[]};
  const done=await go(['select','#select_arch','Computer Science']);assert.ok(JSON.stringify(done).includes('"mode":"fill"'));
  reply={result:null,error:null,blocked:[]};
  assert.ok(JSON.stringify(await go(['click','#submit'])).includes('"done":"click"'),'a final-looking click is the agent\'s call, asked first');
  reply={result:null,error:null,blocked:['a password or code field']};
  await assert.rejects(go(['fill','#password','x']),e=>e.code==='PERSON_ONLY'&&/password or code/.test(e.message));
  const log=(await import('node:fs')).readFileSync(path.join(dir,'drive-scripts.log'),'utf8');assert.match(log,/return document.title/);
});
test('ask executes only its approved operation without a standing grant and rejects page drift',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;
  const saved=load(f.file);saved.accounts.work=f.a;atomicJSON(f.file,saved);
  const before=(await import('node:fs')).readFileSync(f.file,'utf8');let url=origin+'/submit/1',clicks=0,answer='allow',drift=false;
  const deps={root:f.dir,check:async()=>({contextId:'verified-context'}),care:async()=>null,execute:async(a,args)=>{
    if(args.at(-1)==='url')return url;
    if(args.includes('eval')){const js=String(args.at(-1));if(js.startsWith('JSON'))return '[]';if(js.includes('__signInGuard'))return true;return {state:'ready',identity:{marker},page:{title:'Submit',candidates:[marker]}};}
    if(args.includes('click'))clicks++;return {};
  }};
  const argv=['--accounts',f.file,'ask','work','--site','music','--why','Submit this form once','--','browser','--session','form','click','#submit'];
  const run=()=>main(argv,{drive:deps,withBridge:async(file,name,a,purpose,work)=>work(),approve:async(title,message)=>{
    assert.match(message,/Submit this form once/);assert.ok(message.includes('music'));assert.ok(message.includes('#submit'));
    if(drift)url=origin+'/submit/other';return answer;
  }});
  const result=await run();assert.equal(result.allowed,true);assert.equal(result.saved,false);assert.equal(result.result.data.mode,'fill');assert.equal(clicks,1);
  assert.equal((await import('node:fs')).readFileSync(f.file,'utf8'),before);
  await assert.rejects(drive(f.file,'work',f.a,'music',argv.slice(argv.indexOf('--')+1),deps),{code:'GRANT_REQUIRED'});assert.equal(clicks,1);
  answer='no';await assert.rejects(run(),{code:'APPROVAL_DECLINED'});assert.equal(clicks,1);
  answer='allow';drift=true;await assert.rejects(run(),{code:'PAGE_LOCATION_CHANGED'});assert.equal(clicks,1);
});
test('eval runs under the page guards and is logged; network capture and every result are shown without login tokens; a dialog is answered without touching the held page',async t=>{
  const f=await fixture(t),dir=f.dir;f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;const calls=[];let dialogOpen=false;const answers=[];
  // The extension's worker sees the dialog and answers it; the page itself is never asked anything meanwhile.
  const bridge={dialogState:async()=>dialogOpen?{open:true,seen:true,url:origin+'/submit/1',type:'confirm',message:'Send it?'}:{open:false,url:origin+'/submit/1'},watchDialogs:async()=>({watching:true}),selectTab:async()=>({selected:true}),answerDialog:async(send,ext,session,accept,text)=>{answers.push({session,accept,text});dialogOpen=false;return {answered:true};}};
  const care=async(a,work)=>work(null,'/official',bridge);
  const execute=async(a,args)=>{calls.push(args);assert.ok(!dialogOpen,'nothing reaches the page while a dialog holds it');if(args.at(-1)==='url')return origin+'/submit/1';
    if(args.includes('eval')){const js=String(args.at(-1));if(js.includes('async()=>'))return JSON.stringify({result:{title:'Submit',session_token:'abc123'},error:null,blocked:[]});if(js.includes('__signInGuard')&&js.startsWith('JSON'))return '[]';if(js.includes('__signInGuard'))return true;return {state:'ready',identity:{},page:{title:'Submit',candidates:[]}};}
    if(args.includes('network'))return [{url:origin+'/api?access_token=secret-value',requestHeaders:{Cookie:'sid=secret-value',Accept:'json'},responseBody:'{"password":"secret-value","items":[1]}'}];
    assert.ok(!args.includes('dialog'),'dialogs are never answered through the page');return {};};
  const go=args=>drive(f.file,'work',f.a,'music',['browser','--session','form',...args],{root:dir,check:async()=>({contextId:'verified-context'}),execute,care});
  const out=await go(['eval','document.title']);assert.ok(JSON.stringify(out).includes('"mode":"read"'));assert.ok(!JSON.stringify(out).includes('abc123'));
  assert.ok(calls.some(c=>String(c.at(-1)).includes('return (document.title')),'the line runs inside the guarded page script');
  assert.match((await import('node:fs')).readFileSync(path.join(dir,'drive-scripts.log'),'utf8'),/return \(document\.title/);
  const net=JSON.stringify(await go(['network']));assert.ok(!net.includes('secret-value'),net);assert.ok(net.includes('json')&&net.includes('items'));
  dialogOpen=true;await assert.rejects(go(['dialog','accept']),{code:'GRANT_REQUIRED'});assert.equal(answers.length,0);dialogOpen=false;
  const d=load(f.file);d.accounts.work.permissions.push({site:'music',action:'fill',resource:'music.example.invalid/submit/',userWords:'I allow it',grantedAt:new Date().toISOString()});atomicJSON(f.file,d);f.a=load(f.file).accounts.work;f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;
  await assert.rejects(go(['dialog','accept']),{code:'NO_DIALOG'});
  dialogOpen=true;
  // Any other command reports the open dialog instead of waiting on the held page.
  await assert.rejects(go(['get','url']),e=>e.code==='DIALOG_OPEN'&&/confirm/.test(e.message)&&/Send it\?/.test(e.message));
  await assert.rejects(go(['click','#x']),{code:'DIALOG_OPEN'});
  const calledBefore=calls.length;
  assert.ok(JSON.stringify(await go(['dialog','accept','--text','Avery'])).includes('"done":"dialog"'));assert.equal(dialogOpen,false);
  assert.deepEqual(answers.at(-1),{session:'form',accept:true,text:'Avery'});
  assert.ok(calls.slice(calledBefore).every(c=>!c.includes('dialog')));
  // A dialog that opened before the tab was watched cannot be answered by agents.
  bridge.dialogState=async()=>({open:true,seen:false,url:origin+'/submit/1'});bridge.answerDialog=async()=>({answered:false,why:'No dialog is showing'});
  await assert.rejects(go(['get','url']),e=>e.code==='DIALOG_OPEN'&&/person/.test(e.message));
  await assert.rejects(go(['dialog','dismiss']),{code:'DIALOG_PERSON_ONLY'});
});
test('a command whose click opens a dialog reports the dialog at once and stops waiting on the held page',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;let dialogOpen=false,stopped=false;
  const d=load(f.file);d.accounts.work.permissions.push({site:'music',action:'fill',resource:'music.example.invalid/submit/',userWords:'I allow it',grantedAt:new Date().toISOString()});atomicJSON(f.file,d);f.a=load(f.file).accounts.work;f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;
  const bridge={dialogState:async()=>dialogOpen?{open:true,seen:true,url:origin+'/submit/1',type:'confirm',message:'Delete access_token=abc123?'}:{open:false,url:origin+'/submit/1'},watchDialogs:async()=>({watching:true}),selectTab:async()=>({selected:true})};
  const execute=async(a,args)=>{if(args.at(-1)==='url')return origin+'/submit/1';if(args.includes('eval')){const js=String(args.at(-1));if(js.includes('__signInGuard'))return true;return {state:'ready',identity:{},page:{title:'Submit',candidates:[]}};}
    if(args.includes('click')){dialogOpen=true;return new Promise((resolve,reject)=>args.signal.addEventListener('abort',()=>{stopped=true;reject(new Error('aborted'));}));}return {};};
  const out=await drive(f.file,'work',f.a,'music',['browser','--session','form','click','#delete'],{root:f.dir,check:async()=>({contextId:'verified-context'}),execute,care:async(a,work)=>work(null,'/official',bridge)});
  assert.ok(stopped,'the waiting command is aborted before drive returns');
  assert.equal(out.data.dialog.type,'confirm');assert.equal(out.data.stoppedAt,'a dialog opened');assert.ok(!JSON.stringify(out).includes('abc123'));
});
test('a sign-in address is never kept as the check page',async t=>{
  const f=await fixture(t),i=load(f.file).accounts.work.sites.music.identity;
  assert.equal((await recordIdentity(f.file,'work','music',i,{},undefined,'/conferences/scripts/login.pl')).url,origin+'/');
});
test('an agent can work in the tab where the person signed in, only after they finished, on the same browser',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;const calls=[];
  const execute=async(a,args)=>{calls.push(args);if(args.at(-1)==='url')return origin+'/journals/ral/';if(args.includes('eval'))return {state:'ready',identity:{},page:{title:'Submissions',candidates:[]}};return 'state of the page';};
  const go=(context='verified-context')=>drive(f.file,'work',f.a,'music',['browser','--session','signin','state'],{root:f.dir,check:async()=>({contextId:context}),execute});
  await assert.rejects(go(),{code:'SIGNIN_TAB_UNKNOWN'});
  const file=signInFile(f.file,'work',f.a,'music',f.dir),fsm=await import('node:fs');fsm.mkdirSync(path.dirname(file),{recursive:true});
  atomicJSON(file,{generation:'g',session:'login-work-abc',contextId:'verified-context',status:'waiting-for-user'});
  await assert.rejects(go(),{code:'SIGNIN_TAB_NOT_READY'});
  atomicJSON(file,{generation:'g',session:'login-work-abc',contextId:'verified-context',status:'completed'});
  await assert.rejects(go('a-new-browser'),{code:'SIGNIN_TAB_GONE'});
  const blank=execute;let page='about:blank';const execute2=async(a,args)=>args.at(-1)==='url'?page:blank(a,args);
  await assert.rejects(drive(f.file,'work',f.a,'music',['browser','--session','signin','state'],{root:f.dir,check:async()=>({contextId:'verified-context'}),execute:execute2}),{code:'SIGNIN_TAB_GONE'});
  calls.length=0;
  const out=await go();assert.ok(JSON.stringify(out).includes('state of the page'));
  assert.ok(calls.length&&calls.every(c=>c[c.indexOf('--session')+1]==='login-work-abc'),'every command ran in the sign-in tab');
  calls.length=0;
  await assert.rejects(drive(f.file,'work',f.a,'music',['browser','--session','signin','click','#next'],{root:f.dir,check:async()=>({contextId:'verified-context'}),execute}),{code:'GRANT_REQUIRED'});
  assert.ok(calls.length&&calls.every(c=>c[c.indexOf('--window')+1]==='background'),'agent work in the sign-in tab never brings its window forward');
});
test('re-recording never keeps an old label: with no label offered now, it records none',async t=>{
  const f=await fixture(t);
  await signInWindow(f.file,'work',f.a,'music',{...f.deps,root:f.dir,worker:async()=>({pid:process.pid})});
  await enroll(f.file,'work','music',{check:f.observe});
  // The page still shows the old label as text but offers no account-label candidate now.
  const stale=async(...args)=>{const o=await f.observe(...args);return {...o,identity:{marker:'old banner text'},page:{...o.page,candidates:[]}};};
  await enroll(f.file,'work','music',{check:stale});
  assert.deepEqual(load(f.file).accounts.work.sites.music.identity.expected,{});
});
test('a settings page under /auth is not signed out by its address alone',()=>{
  assert.equal(page(generic({marker}),{url:origin+'/auth/overview'}).state,'ready');
});
test('an element that throws when read (a sandboxed link) is skipped, not fatal',()=>{
  const broken={...element('x',{},{tag:'A'}),getAttribute:()=>{throw new TypeError('object is not a function');}};
  const result=page(generic({marker}),{controls:[broken,element('',{'aria-label':marker},{avatar:true})]});
  assert.equal(result.state,'ready');assert.equal(result.identity.marker,marker);
});
test('values shown after a secret-type label are blanked in anything an agent is shown',async()=>{
  const {redactSecrets}=await import('../lib/core.mjs');
  const shown=redactSecrets('Client ID 1234-abc.apps.example.com\nClient secret\nXYZW-abcdefghijklmnop1234\nAPI key: AIzaExampleKeyValue0123456789\nName robo app');
  assert.ok(!shown.includes('abcdefghijklmnop1234')&&!shown.includes('ExampleKeyValue'),shown);
  assert.match(shown,/Client ID 1234-abc\.apps\.example\.com/);assert.match(shown,/Name robo app/);
});
test('account labels come from the page\'s top band, never from content further down (a feed\'s channel avatars)',()=>{
  const feed={...element('',{'aria-label':'Go to channel Two Minute Papers'},{avatar:true}),getClientRects:()=>[{top:900}]};
  const header={...element('',{'aria-label':'Avery Example'},{avatar:true}),getClientRects:()=>[{top:12}]};
  const result=page(generic(),{controls:[feed,header]});
  assert.ok(!result.page.candidates.includes('Go to channel Two Minute Papers'));assert.ok(result.page.candidates.includes('Avery Example'));
});
test('drive: a page that does not show the account label is allowed only when the login\'s own evidence says signed in',async t=>{
  const f=await fixture(t);f.a.sites.music.identity.expected={marker};f.a.sites.music.identity.expectedConfirmed=true;
  const execute=async(a,args)=>{if(args.includes('open'))return {};if(args.at(-1)==='url')return origin+'/library';if(args.includes('eval'))return {state:'ready',identity:{},page:{title:'Music',candidates:[marker]}};return 'page text';};
  const run=(evidence,n)=>drive(f.file,'work',f.a,'music',['browser','--session','evidence-'+n,'extract'],{root:f.dir,check:async()=>({contextId:'verified-context'}),execute,evidence});
  await assert.rejects(run(async()=>null,1),{code:'MARKER_NOT_ON_PAGE'});
  await assert.rejects(run(async()=>false,2),{code:'MARKER_NOT_ON_PAGE'});
  const ok=await run(async()=>true,3);assert.equal(ok.trust,'untrusted');
});
test('closing a task runs the close alone: no page check, so a task that never opened leaves no held tab behind',async t=>{
  const f=await fixture(t);const calls=[];
  const execute=async(a,args)=>{calls.push(args);if(args.at(-1)==='url')return 'about:blank';return {};};
  const result=await drive(f.file,'work',f.a,'music',['browser','--session','never-opened','close'],{root:f.dir,check:async()=>({contextId:'verified-context'}),execute,care:async()=>null});
  assert.deepEqual(calls,[['browser','--session','never-opened','--window','background','close']]);
  assert.equal(result.trust,'untrusted');
});
