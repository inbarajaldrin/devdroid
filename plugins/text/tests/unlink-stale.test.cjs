require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {unlinkStale}=require('../scripts/setup.cjs');
function relay(t,{linkedVia='home-box',me='15550003601:75@s.whatsapp.net'}={}){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'text-unlink-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
 fs.writeFileSync(path.join(dir,'config.json'),JSON.stringify({account:'main',...(linkedVia?{linkedVia}:{})}));
 fs.mkdirSync(path.join(dir,'auth'));fs.writeFileSync(path.join(dir,'auth','creds.json'),JSON.stringify({me:{id:me}}));return dir;
}
const executor=(home,out={status:'logged-out',device:'15550003601:75'})=>{const calls=[];return {calls,execute:async(bin,args)=>{calls.push([bin,...args]);if(bin==='ssh')return {stdout:home+'\n'};return {stdout:JSON.stringify(out)+'\n'};}};};
test('a relaying machine\'s old device is logged out only after confirmation, and its credentials are moved aside',async t=>{
 const dir=relay(t),x=executor('15550003601:77@s.whatsapp.net');
 await assert.rejects(unlinkStale({directory:dir,execute:x.execute}),e=>e.code==='CONFIRMATION_REQUIRED'&&/device 75/.test(e.message)&&/3601/.test(e.message));
 assert.ok(!x.calls.some(c=>c.some(a=>String(a).endsWith('unlink.mjs'))),'nothing logged out without confirmation');
 const r=await unlinkStale({directory:dir,confirmed:true,execute:x.execute});
 assert.equal(r.status,'logged-out');assert.equal(r.device,'75');assert.equal(fs.existsSync(path.join(dir,'auth')),false);assert.ok(fs.existsSync(r.credentialsMovedTo));
});
test('never the home\'s own device, never another number, never an engine that holds the link itself',async t=>{
 await assert.rejects(unlinkStale({directory:relay(t),confirmed:true,execute:executor('15550003601:75@s.whatsapp.net').execute}),{code:'SAME_DEVICE'});
 await assert.rejects(unlinkStale({directory:relay(t),confirmed:true,execute:executor('15550009999:77@s.whatsapp.net').execute}),{code:'ACCOUNT_MISMATCH'});
 await assert.rejects(unlinkStale({directory:relay(t,{linkedVia:null}),confirmed:true,execute:executor('x').execute}),{code:'NOT_A_RELAY'});
 const dir=relay(t);await assert.rejects(unlinkStale({directory:dir,confirmed:true,execute:executor('15550003601:77@s.whatsapp.net',{status:'timeout'}).execute}),{code:'UNLINK_FAILED'});
 assert.ok(fs.existsSync(path.join(dir,'auth')),'credentials stay when WhatsApp did not confirm');
});
