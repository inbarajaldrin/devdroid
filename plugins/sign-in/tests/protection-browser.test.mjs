import {testProcesses} from './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {launchChrome} from '../browser/launch.mjs';
import {virtualDisplay} from '../browser/linux-session.mjs';
import {cookieProtection,protectionFile,markProtection} from '../browser/protection.mjs';
import {atomicJSON,machineId,read} from '../lib/core.mjs';
import {withBrowser,writeState,readState,carryProtection,receive} from '../lib/carry.mjs';
import {browserCDP} from '../browser/opencli-bridge.mjs';
import {discoverChrome} from './browser-dependencies.mjs';
import {temp,account} from './support.mjs';
// Set only inside a throwaway dbus-run-session with a throwaway unlocked gnome-keyring.
const enabled=process.platform==='linux'&&process.env.SIGN_IN_TEST_PRIVATE_BUS;
for(const store of ['basic','gnome-libsecret'])test(`real Chrome preserves a synthetic sign-in across desktop and ssh launches (${store})`,{skip:!enabled,timeout:90000},async t=>{
  testProcesses(t);
  const root=temp(t),profile=path.join(root,'profile'),chrome=discoverChrome().chrome;assert.ok(chrome);
  atomicJSON(protectionFile(root),{version:1,machine:machineId(),store});
  const base={...process.env,DBUS_SESSION_BUS_ADDRESS:process.env.SIGN_IN_TEST_PRIVATE_BUS};delete base.DISPLAY;delete base.WAYLAND_DISPLAY;
  const display=await virtualDisplay({root,env:base}),desktop={...display.env};
  const launch=env=>(bin,args,opts)=>launchChrome(bin,args,{...opts,env},{system:'linux',root,desktopSession:async()=>({...env})});
  await withBrowser(chrome,profile,async endpoint=>{
    await writeState(endpoint,{cookies:[{name:'synthetic-session',value:'invented-for-this-test',domain:'session.example.invalid',path:'/',secure:true,httpOnly:true,expires:Date.now()/1000+3600}],storage:[]},[]);
  },{launch:launch(desktop)});
  const before=cookieProtection(profile);assert.equal(before.total,1);assert.equal(before[store==='basic'?'basic':'keyring'],1);
  await withBrowser(chrome,profile,endpoint=>browserCDP(endpoint,async send=>{
    // Only names and counts leave the browser; no credential values enter a test report.
    const result=await send('Storage.getCookies');assert.equal(result.cookies.filter(c=>c.name==='synthetic-session').length,1);
  }),{launch:launch(base)});
  assert.deepEqual(cookieProtection(profile),before);
  assert.equal(read(path.join(profile,'sign-in-display.json')).mode,'owned-virtual-display');
  const next=store==='basic'?'gnome-libsecret':'basic';atomicJSON(protectionFile(root),{version:1,machine:machineId(),store:next});
  const file=path.join(profile,'Default/Cookies'),network=path.join(profile,'Default/Network/Cookies'),db=fs.existsSync(file)?file:network,bytes=fs.readFileSync(db);
  await assert.rejects(withBrowser(chrome,profile,()=>assert.fail('a mismatched key must not run'),{launch:launch(base)}),{code:'SIGN_INS_PROTECTED'});
  assert.deepEqual(fs.readFileSync(db),bytes);
  const a={bridge:{profileDir:profile}},unknown=path.join(profile,'Default','unregistered-state');fs.writeFileSync(unknown,'synthetic-page-storage');
  const converted=await carryProtection('synthetic',a,{root,chrome:()=>chrome,launch:(bin,profile,work,opts)=>withBrowser(bin,profile,work,{...opts,launch:launch(base)}),session:async()=>base,pid:async()=>null});
  assert.equal(converted.status,'carried');assert.equal(converted.cookies,1);
  assert.equal(cookieProtection(profile)[next==='basic'?'basic':'keyring'],1);
  assert.deepEqual(fs.readFileSync(path.join(converted.sourceBackup,path.relative(profile,db))),bytes);
  assert.equal(fs.readFileSync(unknown,'utf8'),'synthetic-page-storage');
  await withBrowser(chrome,profile,endpoint=>browserCDP(endpoint,async send=>assert.equal((await send('Storage.getCookies')).cookies.length,1)),{launch:launch(base)});
  const receiving=account(root);receiving.bridge.profileDir=profile;const receivingFile=path.join(root,'accounts.json');atomicJSON(receivingFile,{version:1,accounts:{work:receiving}});
  const snapshot=await withBrowser(chrome,profile,endpoint=>readState(endpoint,['https://portal.example.invalid']),{launch:launch(base)});
  const beforeReceive=fs.readFileSync(db);markProtection(profile,next,'f'.repeat(64));
  const result=await receive(receivingFile,'work',{version:1,login:'work',from:'f'.repeat(64),record:{primary:receiving.primary,sites:receiving.sites},snapshot},{root,system:'linux',chrome:()=>chrome,pid:async()=>null,
    launch:(bin,p,work,opts)=>withBrowser(bin,p,work,{...opts,launch:launch(base)}),check:async()=>({status:'signed-in'})});
  assert.equal(result.cookies.carried,1);assert.equal(cookieProtection(profile).total,1);
  assert.deepEqual(fs.readFileSync(path.join(result.sourceBackup,path.relative(profile,db))),beforeReceive);
});
