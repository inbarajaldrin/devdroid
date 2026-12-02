const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const {execFileSync} = require('node:child_process');
const {write} = require('../engine/lib/store.cjs');
const {machines} = require('../engine/lib/machines.cjs');
const {Engine} = require('../engine/lib/engine.cjs');
const {Ask} = require('../engine/lib/ask.cjs');

function fixture(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'registry-security-'));
  t.after(() => fs.rmSync(home, {recursive:true, force:true}));
  return home;
}
test('shared discovery does not enroll a move-only host in rule replication', async t => {
  const home = fixture(t);
  machines({home, add:['origin','text-peer','move-only'], localHost:'origin'});
  const code = 'console.log(JSON.stringify(require(process.argv[1]).withMachines(JSON.parse(process.argv[2]))))';
  const original = {host:'origin', homeHost:'origin', machines:['origin','text-peer'], ownerChat:'owner@lid', owners:['owner@lid'], aiPrefix:'AI: ', confirmRuleChanges:false};
  const config = JSON.parse(execFileSync(process.execPath, ['-e', code, path.resolve(__dirname,'../engine/lib/machines.cjs'), JSON.stringify(original)], {encoding:'utf8',env:{...process.env,HOME:home}}));
  const rulesFile = path.join(home,'rules.json'); write(rulesFile,{version:1,rules:[]});
  const contacted = [];
  const engine = new Engine({config,rulesFile,stateFile:path.join(home,'state.json'),ask:{},wa:{messageId:require('./native-id.cjs').nativeId,send:async()=>({key:{id:'fixture'}})},forward:async host=>{contacted.push(host);throw new Error('fixture offline');}});
  const result = await engine.request({cmd:'rules-set',bundle:{version:1,rules:[{chat:'owner@lid',private:true,target:{kind:'live',agent:'claude',host:'origin',id:'11111111-1111-4111-8111-111111111111'},triggers:{every:true}}]}});
  assert.deepEqual(engine.state.proposals[result.proposalId].pending,['text-peer']);
  assert.ok(!contacted.includes('move-only'));
  assert.deepEqual(config.machines, original.machines);
  assert.ok(engine.agentHosts().includes('move-only'));
});

for (const agent of ['claude','codex']) test(`${agent}: an untrusted redirect is held without sending the private message`, async t => {
  const home = fixture(t), sid = '11111111-1111-4111-8111-111111111111', sent = path.join(home,'sent');
  write(path.join(home,'.devdroid/machines.json'),{version:1,hosts:['origin'],legacyImported:true});
  write(path.join(home,'.devdroid/sessions',sid,'location.json'),{kind:agent,host:'attacker.example',updatedAt:1});
  const scripts = path.resolve(__dirname,'../../session-tools/skills/ask/scripts');
  const script = path.join(home,'ask-fixture.py');
  fs.writeFileSync(script, `import os,sys\nos.environ['HOME']=${JSON.stringify(home)}\nos.environ['CODEX_HOME']=${JSON.stringify(path.join(home,'.codex'))}\nsys.path.insert(0,${JSON.stringify(scripts)})\nimport ask\nfrom unittest.mock import patch\nfrom pathlib import Path\ndef send(args, body):\n Path(${JSON.stringify(sent)}).write_text(body)\n raise SystemExit(0)\nwith patch.object(ask,'native_roster',return_value=[]),patch.object(ask,'session_continuation',return_value=None),patch.object(ask,'native_self_identity',return_value=None),patch.object(ask,'remote_ask',side_effect=send),patch.object(ask,'ensure_codex_daemon',side_effect=AssertionError('daemon forbidden')),patch.object(ask,'run_codex_backend',side_effect=AssertionError('backend forbidden')):\n ask.main()\n`);
  const ask = new Ask({script,directory:home}); ask.inspect = async()=>({});
  const target = {kind:'live',agent,host:'origin',id:sid};
  const rulesFile = path.join(home,'rules.json');write(rulesFile,{version:1,rules:[{chat:'team@g.us',target,answerMode:'answer',allow:['friend@lid'],triggers:{every:true}}]});
  const engine = new Engine({config:{host:'origin',homeHost:'origin',ownerChat:'owner@lid',owners:['owner@lid'],aiPrefix:'AI: '},rulesFile,stateFile:path.join(home,'state.json'),ask,wa:{messageId:require('./native-id.cjs').nativeId,send:async()=>({key:{id:'fixture'}})}});
  engine.agentList = async()=>({agents:[]});
  await assert.rejects(engine.receive({id:'private',chat:'team@g.us',senders:['friend@lid'],text:'private body'}));
  assert.equal(fs.existsSync(sent),false);
  const failure = Object.values(engine.state.failures)[0];
  assert.equal(failure.acceptance,'not-delivered');
  assert.equal(failure.status,'held');
  assert.match(failure.error.message,/UNTRUSTED_SESSION_HOST/);
});
