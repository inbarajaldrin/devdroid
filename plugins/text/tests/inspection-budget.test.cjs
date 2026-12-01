const test=require('node:test'),assert=require('node:assert/strict');
const {Ask}=require('../engine/lib/ask.cjs');

test('inspection bounds the complete process handshake and returns unknown',async()=>{
  const ask=new Ask({directory:'/unused-fixture',script:'/fixture/ask.py',execute:async()=>{
    await new Promise(resolve=>setTimeout(resolve,900));return {stdout:'{"compactedAt":0}'};
  }});
  const start=performance.now(),info=await ask.inspect({kind:'live',agent:'claude',id:'11111111-1111-4111-8111-111111111111'});
  assert.equal(info.compactedAt,null);assert.ok(performance.now()-start<850);
});
