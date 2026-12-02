require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {write}=require('../engine/lib/store.cjs');
const {locateAsk}=require('../engine/lib/ask.cjs');
const {promisify}=require('node:util');
const {execFile}=require('node:child_process');
const {answerFixture,draftFixture}=require('./helpers/engine-fixtures.cjs');

test('install and doctor refuse undeclared target hosts before treating the runtime as healthy',async t=>{
 const f=answerFixture(t),setup=require('../scripts/setup.cjs'),bundle={version:1,rules:[{...f.rule,target:{...f.target,host:'undeclared.invalid'}}]};
 await assert.rejects(setup.install({directory:path.join(f.directory,'install'),config:f.config,bundle,execute:async()=>{throw new Error('must validate before npm');}}),{code:'UNKNOWN_RULE_HOST'});
 write(path.join(f.directory,'config.json'),f.config);write(f.rulesFile,bundle);
 const report=await setup.doctor({directory:f.directory,env:{HOME:f.directory},call:async()=>{throw new Error('must validate before service calls');}});assert.ok(report.issues.some(i=>i.code==='UNKNOWN_RULE_HOST'));
});

test('doctor refuses an existing /ask that lacks the typed delivery contract',async t=>{
 const f=answerFixture(t),script=path.join(f.directory,'old-ask.py');fs.writeFileSync(script,'# old dependency\n');write(path.join(f.directory,'config.json'),{...f.config,askScript:script});
 const report=await require('../scripts/setup.cjs').doctor({directory:f.directory,env:{HOME:f.directory},execute:async()=>({stdout:''}),call:async()=>({ok:false})});assert.ok(report.issues.some(i=>i.code==='ASK_CAPABILITY'));
});

test('docs consumer: rules validate through the public CLI without an installed runtime',async t=>{
 const f=answerFixture(t),{promisify}=require('node:util'),{execFile}=require('node:child_process'),configFile=path.join(f.directory,'chosen-config.json'),destination=path.join(f.directory,'absent-runtime');write(configFile,f.config);
 const run=()=>promisify(execFile)(process.execPath,[path.resolve(__dirname,'../scripts/setup.cjs'),'validate','--config',configFile,'--rules',f.rulesFile,'--directory',destination]);
 const good=JSON.parse((await run()).stdout);assert.equal(good.ok,true);assert.deepEqual(good.bundle.rules,[f.rule]);assert.equal(fs.existsSync(destination),false);
 write(f.rulesFile,{version:1,rules:[{...f.rule,target:{...f.target,host:'undeclared.invalid'}}]});await assert.rejects(run(),e=>e.stderr.includes('UNKNOWN_RULE_HOST'));assert.equal(fs.existsSync(destination),false);
});

test('published and installed-plugin dependency resolution work without ASK_SCRIPT',t=>{
  const f=draftFixture(t),skill=path.join(f.dir,'checkout/plugins/text/skills/text'),provider=path.join(f.dir,'checkout/plugins/session-tools/skills/ask/scripts/ask.py');
  fs.mkdirSync(path.dirname(provider),{recursive:true});fs.writeFileSync(provider,'# provider');
  write(path.join(f.dir,'empty-home/.devdroid/ask/location.json'),{version:1,script:provider});
  assert.equal(locateAsk({HOME:path.join(f.dir,'empty-home')},skill),provider);
  const cached=path.join(f.dir,'cached-provider/skills/ask/scripts/ask.py');fs.mkdirSync(path.dirname(cached),{recursive:true});fs.writeFileSync(cached,'# cached');
  write(path.join(f.dir,'home/.claude/plugins/installed_plugins.json'),{plugins:{'session-tools@market':[{installPath:path.join(f.dir,'cached-provider')}]}});
  assert.equal(locateAsk({HOME:path.join(f.dir,'home')},path.join(f.dir,'standalone/skills/text')),cached);
});
