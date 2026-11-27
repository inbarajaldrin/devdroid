import './environment.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import path from 'node:path';
import { setup,doctor,fileHashes,download,digest,verifyRuntime } from '../lib/setup.mjs';
import { pins,chromeCandidates } from '../browser/settings.mjs';import { read,ROOT } from '../lib/core.mjs';import {layer,fakeExtension} from './support.mjs';import {patchExtension,patchSource,readsPatched} from '../browser/extension-reads.mjs';
test('runtime is pinned and every npm dependency has integrity',()=>{const files=verifyRuntime();assert.ok(files['scripts/keeper.mjs']);const lock=read(path.join(ROOT,'browser/package-lock.json'));for(const [key,p]of Object.entries(lock.packages))if(key)assert.ok(p.integrity&&p.resolved.startsWith('https://registry.npmjs.org/'));});
test('setup installs browser layer only in a temporary root, no daemon or website command',async t=>{
  const f=layer(t),r=await setup(f.file,f.source,f.deps);assert.equal(r.installed,true);assert.equal(r.bridgesStarted,false);assert.equal(fs.existsSync(path.join(f.root,'profiles')),false);assert.ok(fs.existsSync(path.join(f.root,'runtime/scripts/keeper.mjs')));assert.deepEqual(read(f.file),read(f.source));
  assert.ok(!f.calls.some(c=>c.args?.some(a=>['doctor','bridge-up','browser'].includes(a))));assert.equal((await doctor(f.file,f.deps)).healthy,true);
});
test('setup reuses a byte-identical pre-existing official extension without replacing its directory',async t=>{
  const f=layer(t),ext=path.join(f.root,'opencli-extension',pins.extension.version);fakeExtension(ext);patchExtension(ext);const inode=fs.statSync(ext).ino;
  await setup(f.file,f.source,f.deps);assert.equal(fs.statSync(ext).ino,inode);assert.equal((await doctor(f.file,f.deps)).healthy,true);
});
test('setup refuses a differing extension and preserves its existing bytes',async t=>{
  const f=layer(t),ext=path.join(f.root,'opencli-extension',pins.extension.version);fs.mkdirSync(ext,{recursive:true});fs.writeFileSync(path.join(ext,'manifest.json'),'do not replace');const before=fileHashes(ext);
  await assert.rejects(setup(f.file,f.source,f.deps),{code:'INSTALL_CHANGED'});assert.deepEqual(fileHashes(ext),before);assert.equal(fs.existsSync(path.join(f.root,'opencli')),false);
});
test('doctor never calls stock doctor and refuses shared hosts',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);f.calls.length=0;
  await doctor(f.file,f.deps);assert.ok(!f.calls.some(c=>c.args?.includes('doctor')));
  await assert.rejects(doctor(f.file,{...f.deps,shared:async()=>['another-human']}),e=>e.code==='DOCTOR_FAILED'&&e.detail.checks.some(c=>c.code==='SHARED_HOST'));
});
test('doctor skips all execution after failed installed integrity',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);fs.appendFileSync(path.join(f.root,'opencli/node_modules/.bin/opencli'),'tampered');let executions=0;
  await assert.rejects(doctor(f.file,{...f.deps,execute:async()=>{executions++;throw Error('must not execute');}}),e=>e.code==='DOCTOR_FAILED'&&e.detail.checks.some(c=>c.skipped));assert.equal(executions,0);
});
test('doctor reports daemon conflicts from status without starting anything',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);await assert.rejects(doctor(f.file,{...f.deps,status:async()=>({daemonVersion:'1.8.7'})}),e=>e.code==='DOCTOR_FAILED'&&e.detail.checks.some(c=>c.code==='DAEMON_CONFLICT'));
});
test('real downloader checks fake response bytes before writing archive',async t=>{
  const f=layer(t),dest=path.join(f.dir,'archive.zip'),bytes=Buffer.from('trusted');
  await assert.rejects(download('https://example.invalid/',dest,pins.extension.sha256,'sha256','hex',async()=>({ok:true,arrayBuffer:async()=>bytes})),{code:'CHECKSUM_MISMATCH'});assert.equal(fs.existsSync(dest),false);
  await download('https://example.invalid/',dest,digest(bytes),'sha256','hex',async()=>({ok:true,arrayBuffer:async()=>bytes}));assert.deepEqual(fs.readFileSync(dest),bytes);
});
test('concurrent account creation during setup is preserved before publication',async t=>{
  const f=layer(t);let raced=false;await assert.rejects(setup(f.file,f.source,{...f.deps,download:async(...args)=>{await f.deps.download(...args);if(!raced){raced=true;fs.writeFileSync(f.file,JSON.stringify({version:1,accounts:{}}));}}}),{code:'ACCOUNTS_EXISTS'});assert.deepEqual(read(f.file),{version:1,accounts:{}});assert.equal(fs.existsSync(path.join(f.root,'opencli')),false);
});
test('a newer plugin upgrades only the installed runtime folder and keeps the old one',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);
  const manifest=path.join(f.root,'runtime/browser/runtime.sha256.json');fs.writeFileSync(manifest,'{"older":"runtime"}');
  const opencli=fileHashes(path.join(f.root,'opencli'));
  const r=await setup(f.file,null,f.deps);
  assert.ok(r.runtimeUpgraded&&r.runtimeUpgraded.backup&&fs.existsSync(r.runtimeUpgraded.backup));
  assert.deepEqual(read(manifest),read(path.join(ROOT,'browser/runtime.sha256.json')));
  assert.deepEqual(fileHashes(path.join(f.root,'opencli')),opencli);
  assert.equal((await setup(f.file,null,f.deps)).runtimeUpgraded,undefined);
});
test('setup uses the installed Google Chrome and explains how to install it when missing',async t=>{
  const f=layer(t);const r=await setup(f.file,f.source,f.deps);assert.equal(r.chrome.path,f.deps.chrome);assert.match(r.chrome.version,/^Google Chrome \d+\./);
  assert.ok(!f.calls.some(c=>c.url?.includes('chrome')),'no browser download');
  assert.equal(fs.existsSync(path.join(f.root,'chrome')),false);
  const g=layer(t),empty=path.join(g.dir,'no-chrome');fs.mkdirSync(empty);
  const before={PATH:process.env.PATH,SIGN_IN_CHROME:process.env.SIGN_IN_CHROME};process.env.PATH=empty;delete process.env.SIGN_IN_CHROME;
  try{await assert.rejects(setup(g.file,g.source,{...g.deps,chrome:null}),e=>e.code==='CHROME_MISSING'&&/Install/.test(e.message));}finally{process.env.PATH=before.PATH;if(before.SIGN_IN_CHROME)process.env.SIGN_IN_CHROME=before.SIGN_IN_CHROME;}
  assert.equal(fs.existsSync(path.join(g.root,'install.json')),false);
});
test('Chrome is found where each system installs it',()=>{
  assert.deepEqual(chromeCandidates({system:'darwin',env:{},home:'/Users/someone'}),['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','/Users/someone/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']);
  assert.deepEqual(chromeCandidates({system:'linux',env:{PATH:'/usr/bin:/opt/bin'}}),['/usr/bin/google-chrome-stable','/usr/bin/google-chrome','/opt/bin/google-chrome-stable','/opt/bin/google-chrome']);
  assert.deepEqual(chromeCandidates({system:'linux',env:{SIGN_IN_CHROME:'/custom/chrome',PATH:'/usr/bin'}}),['/custom/chrome']);
});
test('an install that downloaded Chrome for Testing keeps working: its receipt drops that copy and leaves the folder',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);const receiptFile=path.join(f.root,'install.json'),old=read(receiptFile);
  const cft=path.join(f.root,'chrome/149.0.7827.22');fs.mkdirSync(cft,{recursive:true});fs.writeFileSync(path.join(cft,'chrome'),'old browser');
  fs.writeFileSync(receiptFile,JSON.stringify({...old,pins:{...old.pins,chrome:{version:'149.0.7827.22',md5:{}}},files:{...old.files,'chrome/149.0.7827.22':{chrome:'x'}}}));
  assert.equal((await doctor(f.file,f.deps)).healthy,true);
  await setup(f.file,null,f.deps);assert.deepEqual(read(receiptFile),old);assert.ok(fs.existsSync(path.join(cft,'chrome')));
});
test('the extension runs page scripts with the browser\'s own attribute reads, changed once',async t=>{
  const {fakeBackground}=await import('./support.mjs');
  const once=patchSource(fakeBackground);assert.equal(patchSource(once),once);
  assert.equal(once.split('expression = devdroidReads(devdroidPlain(expression));').length,3);
  const reads=new Function(once+';return devdroidReads;')();
  const code=reads('a.getAttribute("x")+b?.getAttribute("y")+c.getAttributeNames()');
  assert.match(code,/a\[Symbol\.for\("devdroid\.getAttribute"\)\]\("x"\)/);assert.match(code,/b\?\.\[Symbol/);assert.match(code,/c\.getAttributeNames\(\)/);
  // A link whose own getAttribute, attributes and href all throw is still read, through the browser's own functions;
  // location.href and assignments are left as written.
  class Element{getAttribute(n){return 'real '+n;} get attributes(){return ['real'];}} class HTMLAnchorElement extends Element{get href(){return 'https://real/';}}
  const el=new HTMLAnchorElement();for(const k of ['getAttribute','attributes','href'])Object.defineProperty(el,k,{get(){throw new TypeError('object is not a function');}});
  const window={Element,HTMLAnchorElement,Object,frames:{length:0}},run=c=>new Function('window','el','code','return eval(code)')(window,el,reads(c));
  assert.deepEqual([run('el.getAttribute("title")'),run('el.attributes[0]'),run('el.href')],['real title','real','https://real/']);
  assert.match(reads('location.href; el.href = 2;'),/location\.href; el\.href = 2;/);
  // The first version of this change is replaced, never stacked.
  const first='/* devdroid: page scripts read attributes */\nfunction devdroidReads(expression) {\n  return expression;\n}\n'+fakeBackground.split('{\n').join('{\n  expression = devdroidReads(expression);\n');
  assert.equal(patchSource(first),once);
  // The tool's stealth script (known by its once-only guard) is left out; what follows it still runs.
  const plain=new Function(once+';return devdroidPlain;')();
  const stealth="\n    (() => {\n      const _gProto = EventTarget.prototype;\n      const _gKey = '__lsn';\n      Object.defineProperty(HTMLIFrameElement.prototype,'contentWindow',{});\n      return 'applied';\n    })()\n  ";
  assert.equal(plain(stealth+';\nsettle()'),"\n    'skipped'\n  ;\nsettle()");assert.equal(plain('settle()'),'settle()');
  assert.throws(()=>patchSource('async function other() {}'),{code:'EXTENSION_PATCH'});
});
test('an extension installed before the change gets it at upgrade, checked against its receipt first',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);
  const ext=path.join(f.root,'opencli-extension',pins.extension.version),receiptFile=path.join(f.root,'install.json'),receipt=read(receiptFile);
  fakeExtension(ext);receipt.files['opencli-extension/'+pins.extension.version]=fileHashes(ext);fs.writeFileSync(receiptFile,JSON.stringify(receipt));
  assert.equal(readsPatched(ext),false);
  const r=await setup(f.file,null,f.deps);
  assert.equal(readsPatched(ext),true);assert.match(r.runtimeUpgraded.extension,/next starts/);assert.equal((await doctor(f.file,f.deps)).healthy,true);
});
test('new pins move an installation forward: logins close, the own daemon stops, the old OpenCLI is kept as a backup',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);
  const receiptFile=path.join(f.root,'install.json'),receipt=read(receiptFile),oldExt='opencli-extension/0.9.0';
  fs.renameSync(path.join(f.root,'opencli-extension',pins.extension.version),path.join(f.root,oldExt));
  receipt.pins={opencli:{...pins.opencli,version:'1.9.0'},extension:{...pins.extension,version:'0.9.0'}};
  receipt.files[oldExt]=receipt.files['opencli-extension/'+pins.extension.version];delete receipt.files['opencli-extension/'+pins.extension.version];
  fs.writeFileSync(receiptFile,JSON.stringify(receipt));
  const order=[];
  const r=await setup(f.file,null,{...f.deps,closeLogins:async()=>order.push('close'),stopDaemon:async()=>order.push('daemon')});
  assert.deepEqual(order,['close','daemon']);
  assert.deepEqual(r.pinsMoved.to,{opencli:pins.opencli.version,extension:pins.extension.version});
  assert.ok(fs.existsSync(r.pinsMoved.backup));assert.ok(fs.existsSync(path.join(f.root,'opencli-extension',pins.extension.version,'manifest.json')));
  assert.deepEqual(read(receiptFile).pins,pins);assert.equal((await doctor(f.file,f.deps)).healthy,true);
});
test('setup updates another out-of-date OpenCLI on the machine only after the person allows it, and names it otherwise',async t=>{
  const f=layer(t);await setup(f.file,f.source,f.deps);
  const other=path.join(f.root,'..','global','lib','node_modules','@jackwener','opencli');fs.mkdirSync(path.join(other,'bin'),{recursive:true});
  fs.writeFileSync(path.join(other,'package.json'),JSON.stringify({name:pins.opencli.package,version:'1.9.0'}));fs.writeFileSync(path.join(other,'bin','opencli'),'');
  const npmRoot=path.join(f.root,'..','global','lib','node_modules'),calls=[];
  const execute=async(bin,args,o)=>{calls.push([bin,...args]);if(bin==='which')return {stdout:path.join(other,'bin','opencli')+'\n'};if(bin==='npm'&&args[0]==='root')return {stdout:fs.realpathSync(npmRoot)+'\n'};return f.deps.execute(bin,args,o);};
  const receiptFile=path.join(f.root,'install.json'),bump=()=>{const r=read(receiptFile);r.pins={...r.pins,opencli:{...r.pins.opencli,version:'1.9.0'}};fs.writeFileSync(receiptFile,JSON.stringify(r));};
  bump();
  await assert.rejects(setup(f.file,null,{...f.deps,execute,approve:async()=>'no',closeLogins:async()=>{},stopDaemon:async()=>{}}),e=>e.code==='OPENCLI_OTHER_INSTALL'&&e.message.includes('npm install -g'));
  assert.ok(!calls.some(c=>c[0]==='npm'&&c[1]==='install'),'nothing is installed without the person\'s yes');
  const r=await setup(f.file,null,{...f.deps,execute,approve:async()=>'allow',closeLogins:async()=>{},stopDaemon:async()=>{}});
  assert.ok(calls.some(c=>c[0]==='npm'&&c[1]==='install'&&c.includes(`${pins.opencli.package}@${pins.opencli.version}`)));
  assert.equal(r.pinsMoved.alsoUpdated[0].from,'1.9.0');
});
