require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');

const {deliveryFixture}=require('./helpers/engine-fixtures.cjs');

test('failure-notices never republishes a notice already acknowledged',async t=>{
  const f=deliveryFixture(t);f.ask.deliver=async()=>{throw Object.assign(new Error('fixture stopped'),{notDelivered:true});};await assert.rejects(f.engine.receive(f.message()));assert.equal(f.sends.length,1);
  await f.engine.request({cmd:'failure-notices'});await f.engine.request({cmd:'failure-notices'});assert.equal(f.sends.length,1);
});

test('a permanent refusal of the private failure notice is not retried silently',async t=>{
  const f=deliveryFixture(t);let calls=0;f.ask.deliver=async()=>{throw new Error('fixture unavailable');};f.wa.send=async()=>{calls++;throw Object.assign(new Error('fixture account restriction'),{code:'WA_SERVER_REJECTED',notDelivered:true});};
  await assert.rejects(f.engine.receive(f.message()));const held=Object.values(f.engine.state.failures)[0];assert.equal(held.notice,'blocked');assert.equal(held.noticeError.code,'WA_SERVER_REJECTED');
  await f.engine.retry();await f.engine.retry();assert.equal(calls,1);
});
