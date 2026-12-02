require('../../../test-support/home.cjs');
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const {execFileSync} = require('node:child_process');
const {Ask} = require('../engine/lib/ask.cjs');
const {quotedBlock} = require('../engine/lib/quoted.cjs');

for(const agent of ['claude','codex'])test(`${agent}: inspect reads fixture history and quote visibility through the process adapter`,async t=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'quote-context-'));t.after(()=>fs.rmSync(directory,{recursive:true,force:true}));
  const id='44444444-4444-4444-8444-444444444444',body='An entire synthetic answer.\n'.repeat(900)+'last line';
  const file=path.join(directory,agent==='claude'?`.claude/projects/fixture/${id}.jsonl`:`.codex/sessions/2026/10/25/rollout-2026-10-25T12-00-00-${id}.jsonl`);
  fs.mkdirSync(path.dirname(file),{recursive:true});
  const record=agent==='claude'?{type:'assistant',uuid:'answer',parentUuid:null,message:{content:[{type:'text',text:body}]}}:
    {type:'response_item',payload:{type:'message',role:'assistant',content:[{type:'output_text',text:body}]}};
  fs.writeFileSync(file,JSON.stringify(record)+'\n');
  const script=path.join(directory,'fixture_inspect.py'),real=path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py');
  // Run the real inspect CLI and history reader; forbid every delivery/daemon entrance.
  fs.writeFileSync(script,`import importlib.util,socket,sys\nfrom unittest.mock import patch\nspec=importlib.util.spec_from_file_location('fixture_ask',${JSON.stringify(real)})\nask=importlib.util.module_from_spec(spec);spec.loader.exec_module(ask)\nwith patch.object(ask,'native_roster',return_value=[{'sessionId':${JSON.stringify(id)},'name':'fixture'}]),patch.object(ask,'session_continuation',return_value=None),patch.object(ask,'moved_away',return_value=None),patch.object(ask,'ensure_codex_daemon',side_effect=AssertionError('daemon forbidden')),patch.object(ask,'direct_socket_send',side_effect=AssertionError('delivery forbidden')),patch.object(socket.socket,'connect',side_effect=AssertionError('socket forbidden')):\n ask.main()\n`);
  const ask=new Ask({directory,script,execute:async(cmd,args,options)=>({stdout:execFileSync(cmd,args,{...options,env:{...process.env,HOME:directory,CODEX_HOME:path.join(directory,'.codex')},encoding:'utf8'})})});
  const target={agent,kind:'live',id},hit={id:'WA-FIXTURE',text:body,kind:'text'};
  const probe={messageId:hit.id,text:body};
  let info=await ask.inspect(target,probe);
  assert.equal(info.quoteInContext,true);assert.equal(info.compactedAt,0);
  const light=await ask.inspect(target);assert.equal(light.compactedAt,0);assert.ok(!Object.hasOwn(light,'quoteInContext'));
  assert.equal(quotedBlock({hit,inContext:info.quoteInContext}),'');
  const boundary=agent==='claude'?{type:'system',subtype:'compact_boundary',uuid:'boundary',parentUuid:'answer',timestamp:'2026-10-25T12:00:00Z'}:
    {type:'compacted',payload:{message:'Only a summary',replacement_history:[]},timestamp:'2026-10-25T12:00:00Z'};
  fs.appendFileSync(file,JSON.stringify(boundary)+'\n');
  assert.ok((await ask.inspect(target)).compactedAt>0);
  info=await ask.inspect(target,probe);
  assert.equal(info.quoteInContext,false);assert.ok(info.compactedAt>0);
  assert.ok(quotedBlock({hit,inContext:info.quoteInContext}).includes(body));
  fs.unlinkSync(file);info=await ask.inspect(target,probe);
  assert.equal(info.quoteInContext,null);assert.ok(quotedBlock({hit,inContext:info.quoteInContext}).includes(body));
  assert.ok(!fs.readdirSync(directory).some(name=>name.startsWith('context-')));
});
