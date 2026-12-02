require('../../../test-support/home.cjs');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { install, doctor, pairRemote,installRemote,discover } = require('../scripts/setup.cjs');
const { write } = require('../engine/lib/store.cjs');
const config = { host: 'test', homeHost: 'test', ownerChat: 'owner@lid', owners: ['owner@lid'], aiPrefix: 'AI: ' };

for(const missing of ['--inspect','--exact','--context-file','--compaction-only','--since','--briefing-marker'])test(`doctor reports the resolved ask missing ${missing}`,async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-doctor-inspect-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const dependency=path.join(directory,'old ask.py');
  fs.writeFileSync(dependency,'# Dependency flags can live in imported modules; probe the actual entrance.');
  write(path.join(directory,'config.json'),{...config,askScript:dependency});write(path.join(directory,'rules.json'),{version:1,rules:[]});
  let probed=false;
  const execute=async(bin,args,options)=>{
    if(bin==='python3') {assert.deepEqual(args,[dependency,'--help']);assert.ok(options.timeout<=5000);probed=true;return {stdout:['--inspect','--exact','--context-file','--compaction-only','--since','--briefing-marker'].filter(f=>f!==missing).join(' ')};}
    return {stdout:''};
  };
  const report=await doctor({directory,execute,env:{...process.env,HOME:directory,ASK_SCRIPT:dependency},call:async()=>({ok:true})});
  assert.ok(probed);const issue=report.issues.find(i=>i.code==='ASK_OUTDATED');assert.ok(issue);assert.match(issue.error,new RegExp(missing));assert.equal(issue.fix,'deploy the plugins to this machine');
});

for(const account of ['main','second'])test(`${account} install preserves main config choices changed while staging`,async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'text-install-reread-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const dependency=path.join(root,'ask.py');fs.writeFileSync(dependency,'# fixture');
  const initial={...config,linger:true};write(path.join(root,'config.json'),initial);
  if(account==='main')write(path.join(root,'accounts/second/config.json'),{...config,account:'second'});
  await install({directory:account==='main'?root:path.join(root,'accounts/second'),config:{...initial,account},upgrade:account==='main',bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async bin=>{
    if(bin==='npm')write(path.join(root,'config.json'),{...config,othersAccount:'third',linger:false});
    return {};
  }});
  const main=JSON.parse(fs.readFileSync(path.join(root,'config.json')));
  assert.equal(main.othersAccount,'third');assert.equal(main.linger,false);
});

test('install publishes under the root lock and leaves a competing lock and runtime intact',async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'text-install-locked-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const dependency=path.join(root,'ask.py');fs.writeFileSync(dependency,'# fixture');
  write(path.join(root,'config.json'),config);const before=fs.readFileSync(path.join(root,'config.json'),'utf8');
  const lock=path.join(root,'.install.lock');
  await assert.rejects(install({directory:path.join(root,'accounts/second'),config:{...config,account:'second'},bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async bin=>{
    if(bin==='npm')fs.mkdirSync(lock);
    return {};
  }}),{code:'INSTALL_BUSY'});
  assert.equal(fs.readFileSync(path.join(root,'config.json'),'utf8'),before);
  assert.equal(fs.existsSync(path.join(root,'accounts/second/runtime')),false);
  assert.equal(fs.existsSync(lock),true);
});

test('install rechecks account ambiguity at publication and releases its lock on refusal',async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'text-install-new-account-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const dependency=path.join(root,'ask.py');fs.writeFileSync(dependency,'# fixture');
  write(path.join(root,'config.json'),config);
  await assert.rejects(install({directory:path.join(root,'accounts/second'),config:{...config,account:'second'},bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async bin=>{
    if(bin==='npm')write(path.join(root,'accounts/third/config.json'),{...config,account:'third'});
    return {};
  }}),{code:'OTHERS_ACCOUNT_AMBIGUOUS'});
  assert.equal(fs.existsSync(path.join(root,'accounts/second/runtime')),false);
  assert.equal(fs.existsSync(path.join(root,'.install.lock')),false);
  assert.equal(JSON.parse(fs.readFileSync(path.join(root,'config.json'))).othersAccount,undefined);
});

test('linked doctor bounds stalled account checks and still performs local diagnostics',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-doctor-deadline-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  for(const account of ['main','second','third','fourth','fifth','sixth']){
    const folder=account==='main'?directory:path.join(directory,'accounts',account);
    write(path.join(folder,'config.json'),{...config,host:'linked.invalid',homeHost:'home.invalid',linkedVia:'home.invalid',account});
    write(path.join(folder,'rules.json'),{version:1,rules:[]});
  }
  const calls=[];let active=0,peak=0,local=false,finish;
  // A wedged adapter deliberately ignores its transport deadline; doctor owns the outer budget.
  const stalled=new Promise(resolve=>{finish=resolve;});
  t.mock.timers.enable({apis:['setTimeout','Date'],now:1000});
  const inspection=doctor({directory,rulesTimeoutMs:40,rulesBudgetMs:55,env:{HOME:directory},execute:async()=>({stdout:''}),call:async()=>{local=true;return {ok:true};},forward:async(host,req,_execute,options)=>{
    calls.push({host,account:req.account,timeoutMs:options?.timeoutMs});active++;peak=Math.max(peak,active);
    try{return await stalled;}finally{active--;}
  }});
  try{
    assert.equal(calls.length,2,'independent accounts start together');
    t.mock.timers.tick(40);await new Promise(setImmediate);
    assert.equal(calls.length,4);
    t.mock.timers.tick(15);
    const report=await inspection;
    assert.equal(report.issues.filter(i=>i.code==='RULES_CHECK_FAILED').length,6);
    assert.equal(report.checks.rules,false);assert.equal(local,true);
    assert.ok(calls.every(c=>c.timeoutMs>0 && c.timeoutMs<=40));
    assert.equal(calls.length,4,'checks past the shared budget do not start');
    assert.ok(peak>=2,'independent accounts are checked concurrently');
    assert.equal(Date.now(),1055);
  }finally{finish({ok:true,bundle:{version:1,rules:[]}});await inspection;}
});

for(const order of [['main','second'],['second','main']])test(`install records the second account route with ${order[0]} installed first`,async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'text-account-install-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const dependency=path.join(root,'ask.py');fs.writeFileSync(dependency,'# fixture');
  const options={bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async()=>({})};
  for(const account of order)await install({...options,directory:account==='main'?root:path.join(root,'accounts',account),config:{...config,account}});
  const main=JSON.parse(fs.readFileSync(path.join(root,'config.json')));
  assert.equal(main.othersAccount,'second');
  assert.equal(main.ownerChat,config.ownerChat);
  await install({...options,directory:root,config,upgrade:true});
  assert.equal(JSON.parse(fs.readFileSync(path.join(root,'config.json'))).othersAccount,'second','upgrades keep the route');
});

test('account install preserves an explicit route and never guesses between multiple accounts',async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'text-account-choice-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const dependency=path.join(root,'ask.py');fs.writeFileSync(dependency,'# fixture');
  const options={directory:root,config,bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async()=>({})};
  for(const account of ['second','third'])write(path.join(root,'accounts',account,'config.json'),{...config,account});
  await assert.rejects(install(options),{code:'OTHERS_ACCOUNT_AMBIGUOUS'});
  assert.equal(fs.existsSync(path.join(root,'runtime')),false);
  await install({...options,config:{...config,othersAccount:'third'}});
  await install({...options,directory:path.join(root,'accounts/second'),config:{...config,account:'second'},upgrade:true});
  assert.equal(JSON.parse(fs.readFileSync(path.join(root,'config.json'))).othersAccount,'third');
});

test('a failed secondary installation leaves the main config intact',async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'text-account-failed-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const dependency=path.join(root,'ask.py');fs.writeFileSync(dependency,'# fixture');
  write(path.join(root,'config.json'),config);const before=fs.readFileSync(path.join(root,'config.json'),'utf8');
  await assert.rejects(install({directory:path.join(root,'accounts/second'),config:{...config,account:'second'},bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async()=>{throw new Error('fixture npm failure');}}),/fixture npm failure/);
  assert.equal(fs.readFileSync(path.join(root,'config.json'),'utf8'),before);
});

test('linked doctor compares every local account with the same account at home without writing',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-rules-doctor-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const second=path.join(directory,'accounts/second');
  const local={...config,host:'linked.invalid',homeHost:'home.invalid',linkedVia:'transport.invalid'};
  write(path.join(directory,'config.json'),local);write(path.join(second,'config.json'),{...local,account:'second'});
  const empty={version:1,rules:[]},home={...empty,permissions:{'person@lid':{send:'ask'}}};
  write(path.join(directory,'rules.json'),empty);write(path.join(second,'rules.json'),empty);
  const before=fs.readFileSync(path.join(second,'rules.json'),'utf8'),calls=[];
  let mode='mismatch';
  const forward=async(host,req)=>{
    calls.push([host,req]);assert.equal(host,'home.invalid');assert.equal(req.cmd,'rules-get');
    if(mode==='offline')throw new Error('fixture home offline');
    return {ok:true,bundle:mode==='mismatch'&&req.account==='second'?home:empty};
  };
  const options={directory,forward,call:async()=>({ok:true,ready:true,linked:true}),execute:async()=>({stdout:''}),env:{HOME:directory}};
  const report=await doctor(options);
  const mismatch=report.issues.find(i=>i.code==='RULES_MISMATCH');assert.ok(mismatch);
  assert.equal(mismatch.account,'second');assert.equal(mismatch.file,path.join(second,'rules.json'));
  assert.match(mismatch.error,/home.invalid/);assert.match(mismatch.error,/back.?up|back up/i);assert.match(mismatch.error,/reconcile/i);
  assert.equal(report.checks.rules,false);
  assert.deepEqual(calls.map(c=>c[1].account),['main','second']);
  assert.equal(fs.readFileSync(path.join(second,'rules.json'),'utf8'),before);
  mode='matching';assert.ok(!(await doctor(options)).issues.some(i=>i.code==='RULES_MISMATCH'||i.code==='RULES_CHECK_FAILED'));
  mode='offline';const offline=await doctor(options);
  assert.equal(offline.issues.filter(i=>i.code==='RULES_CHECK_FAILED').length,2);
  assert.ok(!offline.issues.some(i=>i.code==='RULES_MISMATCH'));
  calls.length=0;mode='matching';await doctor({...options,directory:second});
  assert.deepEqual(calls.map(c=>c[1].account),['second']);
});
test('remote installation stages the plugin over stdin without needing a remote text entrance',async t=>{
  const staging=fs.mkdtempSync(path.join(os.tmpdir(),'text-remote-stage-'));t.after(()=>fs.rmSync(staging,{recursive:true,force:true}));
  assert.equal(typeof installRemote,'function');let got,bytes=0;const {EventEmitter}=require('node:events'),{PassThrough}=require('node:stream');
  const result=await installRemote({host:'peer.invalid',env:{TMPDIR:staging},config:{...config,host:'peer.invalid'},bundle:{version:1,rules:[]},execute:(cmd,args)=>{
    assert.ok(fs.readdirSync(staging).some(n=>n.startsWith('text-remote-install-')));
    got={cmd,args};const child=new EventEmitter();child.stdout=new PassThrough();child.stderr=new PassThrough();child.stdin=new PassThrough();child.stdin.on('data',data=>bytes+=data.length);child.stdin.on('finish',()=>{child.stdout.end('{"ok":true}');child.emit('close',0);});return child;
  }});assert.equal(result.ok,true);assert.equal(got.cmd,'ssh');assert.ok(!got.args.at(-1).includes('/bin/text-setup'));assert.ok(bytes>1000);
});
test('inventory opens no SSH until a host is chosen, then reports both dependencies',async t=>{
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'text-discover-'));t.after(()=>fs.rmSync(home,{recursive:true,force:true}));const calls=[];
  const execute=async(cmd,args)=>{calls.push([cmd,args]);return {stdout:cmd==='tailscale'?JSON.stringify({Peer:{fixture:{HostName:'peer.invalid'}}}):JSON.stringify({textInstalled:false,askInstalled:true})};};
  await discover(execute,{env:{HOME:home}});assert.equal(calls.filter(c=>c[0]==='ssh').length,0);
  const result=await discover(execute,{env:{HOME:home},selected:['peer.invalid']});assert.equal(result.hosts[0].textInstalled,false);assert.equal(result.hosts[0].askInstalled,true);
});
test('remote dependency probe reads the published location without launching SSH',async t=>{
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'text-probe-'));t.after(()=>fs.rmSync(home,{recursive:true,force:true}));
  const provider=path.join(home,'fixture ask.py');fs.writeFileSync(provider,'# fake provider');
  const record=path.join(home,'.devdroid/ask/location.json');fs.mkdirSync(path.dirname(record),{recursive:true});
  fs.writeFileSync(record,JSON.stringify({version:1,script:provider}),{mode:0o600});
  const execute=async(cmd,args)=>{
    if(cmd==='tailscale')return {stdout:'{}'};
    assert.equal(cmd,'ssh');
    // Decode the generated command, then run only its Python probe in the fake home.
    const decode="import shlex,sys;exec(shlex.split(shlex.split(sys.argv[1])[2])[2])";
    return {stdout:require('node:child_process').execFileSync('python3',['-c',decode,args.at(-1)],{env:{HOME:home,CODEX_HOME:path.join(home,'.codex')},encoding:'utf8'})};
  };
  const result=await discover(execute,{env:{HOME:home},selected:['fixture.invalid']});
  assert.equal(result.hosts[0].askInstalled,true);
});
test('upgrade applies an explicit replacement configuration',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-upgrade-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));const dependency=path.join(directory,'ask.py');fs.writeFileSync(dependency,'# fixture');
  const options={directory,config,bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async()=>({})};await install(options);await install({...options,upgrade:true,config:{...config,aiPrefix:'Assistant: '}});
  assert.equal(JSON.parse(fs.readFileSync(path.join(directory,'config.json'))).aiPrefix,'Assistant: ');
});
test('missing runtime cannot make install overwrite state; customized source blocks an upgrade',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-preserve-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));const dependency=path.join(directory,'ask.py');fs.writeFileSync(dependency,'# fixture');
  const options={directory,config,bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute:async()=>({})};await install(options);
  const custom=path.join(directory,'runtime/engine/custom.cjs');fs.writeFileSync(custom,'module.exports="user change";');
  await assert.rejects(install({...options,upgrade:true}),{code:'CUSTOMIZED_RUNTIME'});assert.equal(fs.readFileSync(custom,'utf8'),'module.exports="user change";');
  fs.rmSync(path.join(directory,'runtime'),{recursive:true});const before=fs.readFileSync(path.join(directory,'config.json'),'utf8');
  await assert.rejects(install(options),{code:'ALREADY_INSTALLED'});assert.equal(fs.readFileSync(path.join(directory,'config.json'),'utf8'),before);
});
test('install isolated source runtime; npm only at destination; no service activation', async t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'text-install-')); t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const dependency = path.join(directory, 'external/ask.py'); fs.mkdirSync(path.dirname(dependency)); fs.writeFileSync(dependency, '# independent ask dependency\n');
  const calls = [];
  const result = await install({ directory, config, bundle: { version: 1, rules: [] }, env: { ASK_SCRIPT: dependency }, execute: async (...args) => { calls.push(args); return {}; } });
  assert.equal(result.serviceInstalled, false); assert.equal(result.linked, false);
  assert.equal(calls.length, 2); assert.equal(calls[0][0], 'npm'); assert.ok(calls[0][2].cwd.startsWith(directory));assert.ok(calls[1][1].includes('--verify'));
  assert.equal(fs.existsSync(path.join(directory, 'runtime/skills/ask')), false);
  assert.ok(fs.existsSync(path.join(directory, 'runtime/engine/baileys/package-lock.json')));
  const installedAsk = require(path.join(directory, 'runtime/engine/lib/ask.cjs'));
  assert.equal(installedAsk.locateAsk({ ASK_SCRIPT: dependency }), dependency);
  assert.match(fs.readFileSync(path.join(directory, 'runtime/bin/text-relay'), 'utf8'), new RegExp(process.execPath.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  assert.match(fs.readFileSync(path.join(directory, 'service/com.devdroid.text.plist'), 'utf8'), /TEXT_HOME/);
  assert.match(fs.readFileSync(path.join(directory, 'service/devdroid-text.service'), 'utf8'), /ExecStart=/);
  assert.equal(JSON.parse(fs.readFileSync(path.join(directory, 'config.json'))).askScript, dependency);
  assert.match(fs.readFileSync(path.join(directory, 'service/com.devdroid.text.plist'), 'utf8'), /ThrottleInterval/);
  assert.ok(!fs.readFileSync(path.join(directory, 'service/devdroid-text.service'), 'utf8').includes('ASK_SCRIPT='));
  await assert.rejects(install({ directory, config, bundle: { version: 1, rules: [] } }), { code: 'ALREADY_INSTALLED' });
});
test('doctor flags a second account on the machine that config.json does not name', async t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'text-doctor-others-')); t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const dependency=path.join(directory,'ask.py');fs.writeFileSync(dependency,['--name','--start','--outcome','--exact','--mid-turn','--worker-receipt','--worker-stream','--worker-input'].map(flag=>'p.add_argument('+JSON.stringify(flag)+')').join('\n'));
  const execute=async(cmd)=>{if(cmd==='launchctl')return {stdout:'state = running'};if(cmd==='systemctl')return {stdout:'ActiveState=active\nSubState=running\n'};return {};};
  await install({directory,config,bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute});
  write(path.join(directory,'accounts/second/config.json'),{...config,account:'second'});
  const call = async () => ({ ok: true, ready: true });
  const missing = await doctor({ directory, call, execute, env:{HOME:directory} });
  assert.ok(missing.issues.some(i=>i.code==='OTHERS_ACCOUNT_MISSING' && /second/.test(i.error)));
  write(path.join(directory,'config.json'),{...JSON.parse(fs.readFileSync(path.join(directory,'config.json'),'utf8')),othersAccount:'second'});
  const named = await doctor({ directory, call, execute, env:{HOME:directory} });
  assert.ok(!named.issues.some(i=>i.code==='OTHERS_ACCOUNT_MISSING'));
});
test('install refuses a missing ask dependency before installing or writing runtime state', async t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'text-dependency-')); t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  await assert.rejects(install({ directory: path.join(directory, 'runtime-root'), config, bundle: { version: 1, rules: [] }, env: { ASK_SCRIPT: path.join(directory, 'missing.py') }, execute: async () => assert.fail('npm must not run') }), { code: 'ASK_MISSING' });
  assert.equal(fs.existsSync(path.join(directory, 'runtime-root')), false);
});
test('doctor never sends; reports absent round trip instead of claiming success', async t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'text-doctor-')); t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const dependency=path.join(directory,'ask.py');fs.writeFileSync(dependency,['--name','--start','--outcome','--exact','--mid-turn','--worker-receipt','--worker-stream','--worker-input'].map(flag=>'p.add_argument('+JSON.stringify(flag)+')').join('\n'));
  const execute=async(cmd,args)=>{if(cmd==='python3' && args.at(-1)==='--help')return {stdout:'--inspect --exact --context-file --compaction-only --since --briefing-marker'};if(cmd==='launchctl')return {stdout:'state = running'};if(cmd==='systemctl')return {stdout:'ActiveState=active\nSubState=running\n'};return {};};
  await install({directory,config,bundle:{version:1,rules:[]},env:{ASK_SCRIPT:dependency},execute});
  for(const name of ['baileys','pino','qrcode-terminal','sharp','link-preview-js']){const folder=path.join(directory,'runtime/engine/baileys/node_modules',name);fs.mkdirSync(folder,{recursive:true});fs.writeFileSync(path.join(folder,'index.js'),'module.exports={};');}
  require('./receiver-fixture.cjs').seedReceiver(path.join(directory,'runtime/engine/baileys/node_modules/baileys'));
  write(path.join(directory, 'auth/creds.json'), { me: { id: 'bot' }, account: { details: 'signed' } });
  const call = async (_socket, req) => { assert.deepEqual(req, { cmd: 'ping' }); return { ok: true, ready: true }; };
  const absent = await doctor({ directory, call, execute,env:{HOME:directory} }); assert.equal(absent.ok, false); assert.equal(absent.checks.roundTrip, 'not-verified');
  write(path.join(directory, 'state.json'), { deliveries: { d: { replyTo: 'phone-reply', receipt: { status: 'delivered' }, responseReceipt: { ok: true, id: 'answer' } } }, sent: { answer: { status: 'sent' } } });
  assert.equal((await doctor({ directory, call, execute,env:{HOME:directory}, roundTripId: 'phone-reply' })).ok, true);
  write(path.join(directory,'state.json'),{deliveries:{d:{replyTo:'phone-reply',receipt:{status:'accepted'},responseReceipt:{ok:true,id:'answer',verifiedBy:'inspection'}}},sent:{answer:{status:'sent'}}});
  assert.equal((await doctor({directory,call,execute,env:{HOME:directory},roundTripId:'phone-reply'})).checks.roundTrip,false);
});
test('remote pairing starts only the named runtime link mode and streams code; never run here', () => {
  let got;
  pairRemote('box', '0'.repeat(11), (...args) => { got = args; return {stdin:{end(){}}}; });
  assert.equal(got[0], 'ssh'); assert.equal(got[1].at(-2), 'box'); assert.match(got[1].at(-1), /text-setup.*link --phone-stdin/);
  assert.deepEqual(got[2].stdio, ['pipe','inherit','inherit']);
  assert.throws(() => pairRemote('box;bad', '0'.repeat(11)), { code: 'PAIR_ARGUMENT' });
});
test('pairing phone digits travel over stdin and never appear in SSH argv',()=>{
  let args,input;const phone='0'.repeat(11);pairRemote('peer.invalid',phone,(_cmd,argv,options)=>{args=argv;assert.deepEqual(options.stdio,['pipe','inherit','inherit']);return {stdin:{end:value=>input=value}};},'us');
  assert.ok(!args.join(' ').includes(phone));assert.match(args.at(-1),/--phone-stdin --account us/);assert.equal(input,phone+'\n');
});

test('link accepts --window and refuses it with --phone-stdin', () => {
  const run=args=>require('node:child_process').spawnSync(process.execPath,[path.join(__dirname,'../scripts/setup.cjs'),'link',...args],{input:'',encoding:'utf8',env:{...process.env,TEXT_HOME:fs.mkdtempSync(path.join(os.tmpdir(),'text-link-'))}});
  assert.doesNotMatch(run(['--window']).stderr,/OPTION_NOT_APPLICABLE/);
  assert.match(run(['--window','--phone-stdin']).stderr,/PAIR_ARGUMENT/);
});

test('a config without a label gets the platform label',()=>{
  const {configOK}=require('../scripts/setup.cjs');
  const c=configOK({host:'local',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid']});assert.equal(c.aiPrefix,'devdroid — ');
  assert.equal(configOK({host:'local',homeHost:'local',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'Mine: '}).aiPrefix,'Mine: ');
});
test('a /ask path inside an installed plugin copy is not saved, since every plugin update moves it', () => {
  const src = require('node:fs').readFileSync(require('node:path').join(__dirname, '../scripts/setup.cjs'), 'utf8');
  const pinnable = eval(src.match(/const pinnable = (file => [^;]+);/)[1]);
  assert.equal(pinnable('/srv/person/.claude/plugins/cache/devdroid/session-tools/abc123/skills/ask/scripts/ask.py'), undefined);
  assert.equal(pinnable('/home/x/.codex/plugins/cache/devdroid/session-tools/local/skills/ask/scripts/ask.py'), undefined);
  assert.equal(pinnable('/opt/ask/ask.py'), '/opt/ask/ask.py');
});

test('initial rule installation resolves generated names before writing any saved route',async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'text-pin-install-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const dependency=path.join(directory,'ask.py');fs.writeFileSync(dependency,'# fixture');
  const ids=['11111111-1111-4111-8111-00000001beef','22222222-2222-4222-8222-00000002beef'];
  const bundle={version:1,rules:[{chat:'project@g.us',private:true,target:{kind:'standing',agent:'codex',host:'test',id:'helper-1beef'}}]};
  await install({directory,config,bundle,env:{HOME:directory,ASK_SCRIPT:dependency},execute:async bin=>({stdout:JSON.stringify(bin==='python3'?ids.map(id=>({id,name:'helper',status:'idle'})):[])})});
  assert.equal(JSON.parse(fs.readFileSync(path.join(directory,'rules.json'))).rules[0].target.id,ids[0]);
  assert.equal(bundle.rules[0].target.id,'helper-1beef');
});
