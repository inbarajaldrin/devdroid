require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),{execFileSync}=require('node:child_process');
const {Ask}=require('../engine/lib/ask.cjs');
const {write}=require('../engine/lib/store.cjs');
const {answerFixture}=require('./helpers/engine-fixtures.cjs');

test('native bounded-tail inspection suppresses repeated briefing and a visible video quote across restart',async t=>{
  const f=answerFixture(t),now=Date.now(),body='A complete video caption.\n'+'Detailed explanation. '.repeat(48);
  write(f.rulesFile,{version:1,permissions:{[f.rule.chat]:{send:'allow'}},rules:[f.rule]});
  const sent=await f.e.request({cmd:'send',chat:f.rule.chat,target:f.target,style:'plain',message:body,media:{kind:'video',name:'demo.mp4',data:'YWJj'}});
  const file=path.join(f.directory,`.claude/projects/fixture/${f.target.id}.jsonl`);fs.mkdirSync(path.dirname(file),{recursive:true});
  fs.writeFileSync(file,'');fs.truncateSync(file,343*1024*1024);
  const row=(type,uuid,parentUuid,content,ts)=>({type,uuid,parentUuid,timestamp:new Date(ts).toISOString(),...(content===undefined?{}:{message:{content}})});
  fs.appendFileSync(file,'\n'+JSON.stringify({...row('system','boundary',null,undefined,now-60000),subtype:'compact_boundary'})+'\n');
  let parent='boundary';
  for(const [i,size] of [3,3,3,2].entries()){
    const id='large'+i;fs.appendFileSync(file,JSON.stringify(row('assistant',id,parent,'x'.repeat(size*1024*1024),now-4000+i*1000))+'\n');parent=id;
  }
  const command="MSG=$(cat <<'EOF'\n"+body+'\nEOF\n)\ntimeout 120 node ~/.devdroid/text/runtime/scripts/text.cjs send chat "$MSG" --video /tmp/demo.mp4; echo rc=$?';
  fs.appendFileSync(file,JSON.stringify(row('assistant','call',parent,[{type:'tool_use',id:'tool',input:{command}}],now-500))+'\n'+
    JSON.stringify(row('user','result','call',[{type:'tool_result',tool_use_id:'tool',content:JSON.stringify({ok:true,id:sent.id})+'\nrc=0'}],now-400))+'\n');
  const script=path.join(f.directory,'fixture_inspection.py'),real=path.resolve(__dirname,'../../session-tools/skills/ask/scripts/ask.py');
  fs.writeFileSync(script,`import importlib.util,socket\nfrom unittest.mock import patch\nspec=importlib.util.spec_from_file_location('fixture_ask',${JSON.stringify(real)});ask=importlib.util.module_from_spec(spec);spec.loader.exec_module(ask)\nwith patch.object(ask,'native_roster',return_value=[{'sessionId':${JSON.stringify(f.target.id)},'name':'fixture'}]),patch.object(ask,'session_continuation',return_value=None),patch.object(ask,'moved_away',return_value=None),patch.object(ask,'direct_socket_send',side_effect=AssertionError('delivery forbidden')),patch.object(socket.socket,'connect',side_effect=AssertionError('socket forbidden')):\n ask.main()\n`);
  const adapter=new Ask({directory:f.directory,script,execute:async(cmd,args,options)=>({stdout:execFileSync(cmd,args,{...options,env:{...options.env,HOME:f.directory},encoding:'utf8'})})}),observations=[];
  f.ask.inspect=async(...args)=>{const info=await adapter.inspect(...args);observations.push({args,info});return info;};
  await f.e.receive(f.message({text:'first'}));assert.match(f.asks.at(-1)[1],/respond --stdin/);
  const seen=Object.values(f.e.state.briefed)[0],anchor={id:seen.id,marker:seen.marker};
  fs.appendFileSync(file,JSON.stringify(row('user','after-brief','result',f.asks.at(-1)[1],now-5.5*3600000))+'\n');
  for(const restart of [false,true]){
    if(restart)f.restart();
    await f.e.receive(f.message({senders:['owner@lid'],quotedId:sent.id,quotedOwn:true,quotedText:f.e.state.sent[sent.id].text,text:'what next?'}));
    const {args,info}=observations.at(-1);assert.deepEqual(args[2],anchor);assert.equal(args[1].text,body);
    assert.equal(info.compactedAt,null);assert.equal(info.compactedSince,false);assert.equal(info.quoteInContext,true);
    assert.doesNotMatch(f.asks.at(-1)[1],/respond --stdin|Replying to|Detailed explanation\./);
  }
});
