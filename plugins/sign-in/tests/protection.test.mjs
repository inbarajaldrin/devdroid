import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {EventEmitter} from 'node:events';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {launchChrome} from '../browser/launch.mjs';
import {machineId,atomicJSON,Refusal,processStart} from '../lib/core.mjs';
import {setupProtection,protectionFile,PROTECTION_QUESTION,SERVER_NOTICE,cookieProtection,machineFacts,markProtection} from '../browser/protection.mjs';
import {desktopSession,keyringReady,virtualDisplay,displayClient} from '../browser/linux-session.mjs';
import {carryProtection,receive} from '../lib/carry.mjs';
import {displayDiagnostic} from '../lib/display.mjs';
import {temp,account} from './support.mjs';
const {DatabaseSync}=process.getBuiltinModule('node:sqlite');
function cookieFile(profile,tag){
  fs.mkdirSync(path.join(profile,'Default'),{recursive:true});const db=new DatabaseSync(path.join(profile,'Default/Cookies'));
  db.exec('CREATE TABLE IF NOT EXISTS cookies(encrypted_value BLOB)');
  if(tag)db.prepare('INSERT INTO cookies VALUES (?)').run(Buffer.from(tag+'synthetic-test-only'));
  db.close();
}
function chromeFixture(profile,calls){
  return (binary,args,{env})=>{
    calls.push({args,env});
    const file=path.join(profile,'Default/Cookies'),existed=fs.existsSync(file);
    const store=args.find(a=>a.startsWith('--password-store='))?.split('=')[1] || (env.DBUS_SESSION_BUS_ADDRESS?'gnome-libsecret':'basic');
    const tag=store==='basic'?'v10':'v11';
    cookieFile(profile,existed?null:tag);
    const db=new DatabaseSync(file);db.prepare('DELETE FROM cookies WHERE substr(encrypted_value,1,3) <> ?').run(Buffer.from(tag));db.close();
    const child=new EventEmitter();child.pid=process.pid;child.unref=()=>{};child.kill=()=>{};queueMicrotask(()=>child.emit('spawn'));return child;
  };
}
function machine(t,store){
  const root=temp(t),profile=path.join(root,'profile');
  atomicJSON(protectionFile(root),{version:1,machine:machineId(),store});
  const calls=[],env={DISPLAY:':7',DBUS_SESSION_BUS_ADDRESS:'unix:path=/desktop/bus'};
  return {root,profile,calls,env,d:{system:'linux',root,spawn:chromeFixture(profile,calls),realDisplay:async()=>true,
    desktopSession:async()=>env,keyringReady:async()=>store}};
}
for(const store of ['basic','gnome-libsecret'])test(`a desktop then ssh launch of one profile keeps its saved sign-ins (${store})`,async t=>{
  const f=machine(t,store),args=[`--user-data-dir=${f.profile}`,'about:blank'];
  await launchChrome('/synthetic/chrome',args,{env:f.env},f.d);
  const before=cookieProtection(f.profile);assert.equal(before.total,1);
  await launchChrome('/synthetic/chrome',args,{env:{}},f.d);
  assert.deepEqual(cookieProtection(f.profile),before);
  assert.equal(f.calls.length,2);
});
test('a login under the other key is blocked before Chrome can wipe it',async t=>{
  const f=machine(t,'basic');cookieFile(f.profile,'v11');const file=path.join(f.profile,'Default/Cookies'),before=fs.readFileSync(file);
  await assert.rejects(launchChrome('/synthetic/chrome',[`--user-data-dir=${f.profile}`],{env:{}},f.d),{code:'SIGN_INS_PROTECTED'});
  assert.equal(f.calls.length,0);assert.deepEqual(fs.readFileSync(file),before);
});
test('keyring choice refuses an ssh login when nobody has logged in at the screen',async t=>{
  const f=machine(t,'gnome-libsecret');f.d.desktopSession=async()=>{throw new Refusal('LINUX_SIGN_IN_REQUIRED','fixture');};
  await assert.rejects(launchChrome('/synthetic/chrome',[`--user-data-dir=${f.profile}`],{env:{}},f.d),{code:'LINUX_SIGN_IN_REQUIRED'});assert.equal(f.calls.length,0);
});
test('setup asks the exact laptop question once and saves the exact keyring backend',async t=>{
  const root=temp(t),questions=[];
  const d={root,system:'linux',facts:async()=>({laptop:true,disk:'unencrypted',loginScreen:true}),ask:async q=>{questions.push(q);return 'A';},session:async()=>({}),ready:async()=> 'kwallet5'};
  assert.equal((await setupProtection(d)).store,'kwallet5');
  assert.equal((await setupProtection({...d,ask:()=>assert.fail('do not ask again')})).store,'kwallet5');assert.deepEqual(questions,[PROTECTION_QUESTION]);
  const server=temp(t),first=await setupProtection({...d,root:server,facts:async()=>({laptop:false,disk:'unencrypted',loginScreen:false}),ask:()=>assert.fail('server has no question')});
  assert.equal(first.notice,SERVER_NOTICE);assert.equal(first.store,'basic');assert.equal((await setupProtection({...d,root:server})).notice,undefined);
  await assert.rejects(setupProtection({...d,root:temp(t),facts:async()=>({laptop:true,disk:'unknown',loginScreen:true})}),{code:'PROTECTION_FACTS_UNKNOWN'});
});
test('Linux detection reports physical chassis/battery, mounted block ancestry and directory encryption',async()=>{
  const responses={findmnt:JSON.stringify({filesystems:[{source:'/dev/sda2',fstype:'ext4',options:'rw,relatime'}]}),lsblk:JSON.stringify({blockdevices:[{name:'sda2',type:'part',children:[{name:'sda',type:'disk'}]}]}),lsattr:'--------------e------- /home/test\n--------------e------- /',systemctl:'LoadState=loaded\nFragmentPath=/usr/lib/systemd/system/sddm.service\nActiveState=active\nUnitFileState=enabled\n'};
  const d={home:'/home/test',readText:p=>p.endsWith('chassis_type')?'10':'Battery',list:()=>['BAT0'],execute:async b=>({stdout:responses[b]})};
  const facts=await machineFacts(d);assert.equal(facts.laptop,true);assert.equal(facts.disk,'unencrypted');assert.equal(facts.loginScreen,true);assert.ok(facts.devices);
  responses.lsblk=JSON.stringify({blockdevices:[{type:'crypt',children:[{type:'disk'}]}]});assert.equal((await machineFacts(d)).disk,'encrypted');
});
test('ssh joins only this user’s local graphical session and checks the unlocked store without reading secrets',async()=>{
  const calls=[],execute=async(bin,args,opts)=>{
    calls.push({bin,args,env:opts?.env});
    if(args[0]==='list-sessions')return {stdout:'4 1000 person seat0 tty2 active no -\n5 1000 person - - active no -'};
    if(args[0]==='show-session')return {stdout:'User=1000\nRemote=no\nType=x11\nClass=user\nState=active\nDisplay=:0\nLeader=50'};
    if(bin==='systemctl')return {stdout:'DISPLAY=:0\nXAUTHORITY=/tmp/desktop-auth\nXDG_CURRENT_DESKTOP=GNOME\nTOKEN=must-not-copy'};
    if(args.includes('--list'))return {stdout:'org.freedesktop.secrets 22 keyring'};
    if(args.includes('ReadAlias'))return {stdout:'o "/org/freedesktop/secrets/collection/login"'};
    if(args.includes('Locked'))return {stdout:'b false'};
    assert.fail('unexpected bus call');
  };
  const env=await desktopSession({uid:1000,env:{DISPLAY:':forwarded',DBUS_SESSION_BUS_ADDRESS:'wrong'},execute,readText:()=>''});
  assert.equal(env.DISPLAY,':0');assert.equal(env.DBUS_SESSION_BUS_ADDRESS,'unix:path=/run/user/1000/bus');assert.equal(env.TOKEN,undefined);
  assert.equal(await keyringReady(env,{execute,store:'gnome-libsecret'}),'gnome-libsecret');assert.ok(!calls.some(c=>c.args.includes('GetSecret')));
  await assert.rejects(desktopSession({uid:1000,env:{},readText:()=>'',execute:async(b,args)=>({stdout:args[0]==='list-sessions'?'5 1000 person - - active no -':'User=1000\nRemote=yes\nType=tty\nClass=user\nState=active'})}),{code:'LINUX_SIGN_IN_REQUIRED'});
});
test('a display receipt binds the running holder PID and context and notices a stopped server',async t=>{
  const dir=temp(t),a=account(dir),profile=a.bridge.profileDir;fs.mkdirSync(profile,{recursive:true});
  const state={mode:'real-display',pid:123,start:'birth',machine:machineId(),display:':12',env:{DISPLAY:':12'}};
  atomicJSON(path.join(profile,'sign-in-display.json'),state);
  const d={verify:async()=>({name:a.bridge.name,port:a.bridge.port,pid:123,contextId:'ctx-synthetic',verified:true}),start:()=> 'birth',usable:async()=>true};
  const good=await displayDiagnostic('/unused','work',a,'portal',d);assert.equal(good.contextId,'ctx-synthetic');assert.equal(good.display.mode,'real-display');
  assert.equal((await displayDiagnostic('/unused','work',a,'portal',{...d,start:()=> 'reused'})).display.mode,'no-display');
});

test('the public display command never starts a browser and reports a typed no-display receipt',async t=>{
  const dir=temp(t),a=account(dir),file=path.join(dir,'accounts.json');atomicJSON(file,{version:1,accounts:{work:a}});
  const {main}=await import('../scripts/sign-in.mjs');
  const result=await main(['--accounts',file,'display','work','--site','portal'],{withBridge:()=>assert.fail('diagnostics must not start Chrome'),display:{verify:async()=>{throw new Refusal('BRIDGE_NOT_RUNNING','fixture');}}});
  assert.equal(result.account,'work');assert.equal(result.site,'portal');assert.equal(result.contextId,null);assert.equal(result.display.code,'CHROME_NO_DISPLAY');
});

test('expired cookie rows do not prevent carrying active saved sign-ins',t=>{
  const profile=temp(t);fs.mkdirSync(path.join(profile,'Default'));const db=new DatabaseSync(path.join(profile,'Default/Cookies'));
  db.exec('CREATE TABLE cookies(encrypted_value BLOB,expires_utc INTEGER)');
  db.prepare('INSERT INTO cookies VALUES (?,?)').run(Buffer.from('v10synthetic-expired'),1n);
  db.prepare('INSERT INTO cookies VALUES (?,?)').run(Buffer.from('v11synthetic-session'),0n);db.close();
  assert.equal(cookieProtection(profile).total,1);assert.equal(cookieProtection(profile).keyring,1);
});

test('no usable or owned virtual display refuses before Chrome opens a profile',async t=>{
  const f=machine(t,'basic');f.d.realDisplay=async()=>false;f.d.virtualDisplay=async()=>{throw new Refusal('CHROME_NO_DISPLAY','fixture');};
  await assert.rejects(launchChrome('/synthetic/chrome',[`--user-data-dir=${f.profile}`],{env:{}},f.d),e=>e.code==='CHROME_NO_DISPLAY'&&e.detail.display.mode==='no-display');
  assert.equal(f.calls.length,0);assert.equal(fs.existsSync(f.profile),false);
});

test('carry cannot restamp another machine’s keyring profile as locally readable',async t=>{
  const f=machine(t,'gnome-libsecret');cookieFile(f.profile,'v11');markProtection(f.profile,'gnome-libsecret','f'.repeat(64));
  const marker=path.join(f.profile,'sign-in-protection.json'),before=fs.readFileSync(marker),db=path.join(f.profile,'Default/Cookies'),bytes=fs.readFileSync(db);
  await assert.rejects(carryProtection('synthetic',{bridge:{profileDir:f.profile}},{root:f.root,launch:()=>assert.fail('never open the foreign profile')}),{code:'SIGN_INS_PROTECTED'});
  assert.deepEqual(fs.readFileSync(marker),before);assert.deepEqual(fs.readFileSync(db),bytes);
});
test('an inactive static display manager uses the configured boot target instead of blocking setup',async t=>{
  let target='multi-user.target';
  const detected=()=>machineFacts({home:'/home/test',readText:p=>p.endsWith('chassis_type')?'3':'Mains',list:()=>[],execute:async(bin,args)=>({stdout:bin==='systemctl'?(args[0]==='get-default'?target:'LoadState=loaded\nFragmentPath=/usr/lib/systemd/system/gdm.service\nActiveState=inactive\nUnitFileState=static'):'{}'})});
  const facts=await detected();assert.equal(facts.loginScreen,false);
  const result=await setupProtection({root:temp(t),system:'linux',facts:async()=>facts,ask:()=>assert.fail('no question on a text-only desktop')});assert.equal(result.store,'basic');assert.equal(result.notice,SERVER_NOTICE);
  target='graphical.target';assert.equal((await detected()).loginScreen,true);
});

test('the real keeper leaves a reused display alive until its next Chrome registers',async t=>{
  const root=temp(t),dir=path.join(root,'display');fs.mkdirSync(dir,{mode:0o700});const receipt=path.join(dir,'server.json');
  const server=spawn('sleep',['10'],{stdio:'ignore'});t.after(()=>server.kill());await new Promise((resolve,reject)=>{server.once('spawn',resolve);server.once('error',reject);});
  atomicJSON(receipt,{pid:server.pid,start:processStart(server.pid),display:':99',clients:[],created:Date.now()-60000});
  await virtualDisplay({root,env:{},execute:async()=>({stdout:''})});
  const keeper=spawn(process.execPath,[fileURLToPath(new URL('../scripts/display-keeper.mjs',import.meta.url)),receipt],{stdio:'ignore'});t.after(()=>keeper.kill());
  // Observe one keeper tick before registering the next Chrome. A reused server must survive that gap.
  await Promise.race([new Promise(r=>server.once('exit',r)),new Promise(r=>setTimeout(r,1300))]);
  assert.equal(keeper.exitCode,null);await displayClient(receipt,process.pid);assert.equal(server.exitCode,null);
});

test('an incoming carry replaces a blocked foreign-key profile only through a verified copy and keeps its original',async t=>{
  const f=machine(t,'basic'),a=account(f.root),profile=a.bridge.profileDir,file=path.join(f.root,'accounts.json');cookieFile(profile,'v11');markProtection(profile,'gnome-libsecret','f'.repeat(64));
  atomicJSON(file,{version:1,accounts:{work:a}});const bytes=fs.readFileSync(path.join(profile,'Default/Cookies'));
  const cookie={name:'synthetic-session',domain:'portal.example.invalid',path:'/',value:'invented'},origins=['https://portal.example.invalid'];
  const payload={version:1,login:'work',from:'f'.repeat(64),record:{primary:a.primary,sites:a.sites},snapshot:{cookies:[cookie],storage:[]}};
  let target;
  const result=await receive(file,'work',payload,{root:f.root,system:'linux',pid:async()=>null,chrome:()=>'/synthetic/chrome',
    launch:async(bin,p,work)=>{assert.notEqual(p,profile);target=p;return work(123);},
    write:async()=>{cookieFile(target,'v10');return {cookies:{carried:1,of:1},origins:origins.map(origin=>({origin,localStorage:{carried:0,of:0},indexedDB:{carried:0,of:0,skipped:[]}}))};},
    read:async()=>({cookies:[cookie],storage:[]}),check:async()=>({status:'signed-in'})});
  assert.deepEqual(result.check,{passed:true});assert.equal(cookieProtection(profile).basic,1);assert.deepEqual(fs.readFileSync(path.join(result.sourceBackup,'Default/Cookies')),bytes);
});
