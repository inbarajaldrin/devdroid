require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const net=require('node:net');
const {write}=require('../engine/lib/store.cjs');
const {promisify}=require('node:util');
const {execFile}=require('node:child_process');
const {draftFixture}=require('./helpers/engine-fixtures.cjs');

test('the installed secondary-account CLI uses its own socket even with inherited TEXT_HOME',async t=>{
  const f=draftFixture(t),account=path.join(f.dir,'accounts/us'),runtime=path.join(account,'runtime');
  fs.cpSync(path.resolve(__dirname,'..'),runtime,{recursive:true});write(path.join(account,'config.json'),{account:'us',host:'local',runtimeRoot:f.dir});
  const socket=path.join(account,'engine.sock');let got;
  const server=net.createServer(c=>c.once('data',d=>{got=JSON.parse(d);c.end('{"ok":true}\n');}));await new Promise(resolve=>server.listen(require('../engine/lib/socket.cjs').address(socket),resolve));t.after(()=>server.close());
  const env={...process.env,TEXT_HOME:account};delete env.TEXT_ACCOUNT;
  const result=await promisify(execFile)(process.execPath,[path.join(runtime,'scripts/text.cjs'),'respond','answer','--delivery-id','delivery','--account','us'],{env});
  assert.equal(JSON.parse(result.stdout).ok,true);assert.equal(got.deliveryId,'delivery');assert.equal(got.account,'us');
});

test('secondary-account prompts, pairing and service definitions consistently select that account',async t=>{
  const f=draftFixture(t);f.e.config.account='us';await f.receive();assert.match(f.asks[0].p,/ · via us · reply /);assert.doesNotMatch(f.asks[0].p,/--account us/);
  const {install,pairRemote}=require('../scripts/setup.cjs');let invocation;
  pairRemote('box','0'.repeat(11),(...args)=>{invocation=args;return {stdin:{end(){}}};},'us');assert.match(invocation[1].at(-1),/accounts\/us\/runtime\/bin\/text-setup.*--account us/);
  const dependency=path.join(f.dir,'ask.py');fs.writeFileSync(dependency,'# dependency');const directory=path.join(f.dir,'accounts/us');
  await install({directory,config:{...f.options.config,account:'us'},bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async()=>({})});
  assert.match(fs.readFileSync(path.join(directory,'service/com.devdroid.text.us.plist'),'utf8'),/<string>com.devdroid.text.us<\/string>/);
  assert.ok(fs.existsSync(path.join(directory,'service/devdroid-text-us.service')));
});
