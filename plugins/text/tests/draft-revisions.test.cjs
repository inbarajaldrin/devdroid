require('../../../test-support/home.cjs');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs');
const net=require('node:net');
const {draftFixture}=require('./helpers/engine-fixtures.cjs');

test('outgoing phone/LID aliases enforce the same draft, including before an inbound alias was learned',async t=>{
  const f=draftFixture(t,{chat:'friend@lid'});f.options.wa.aliases=async jid=>[jid,'friend@lid'];
  assert.equal((await f.e.request({cmd:'send',chat:'fixture-contact@s.whatsapp.net',message:'protected',confirmed:true,target:f.target})).held,true);
  assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
  f.options.wa.aliases=async()=>[];
  assert.equal((await f.e.request({cmd:'send',chat:'fixture-contact@s.whatsapp.net',message:'still protected',confirmed:true,target:f.target})).held,true);
  await assert.rejects(f.e.request({cmd:'send',chat:'unknown@s.whatsapp.net',message:'unresolved',confirmed:true,target:f.target}),{code:'ALIASES_UNRESOLVED'});
});

test('owner WhatsApp edits reach the drafting agent and its answer creates a revised held draft',async t=>{
  const f=draftFixture(t);const incoming=await f.receive();const draft=await f.e.request({cmd:'respond',deliveryId:incoming.deliveryId,message:'first'});
  const preview=f.sends.at(-1);
  const edit=await f.receive({chat:'owner@lid',senders:['owner@lid'],text:'make it friendlier',quotedId:preview.opts.id,quotedOwn:true});
  assert.match(f.asks.at(-1).p,new RegExp(draft.draftId));
  const revised=await f.e.request({cmd:'respond',deliveryId:edit.deliveryId,message:'friendlier'});
  assert.ok(revised.held);assert.equal(f.e.state.drafts[draft.draftId].status,'discarded');
  assert.ok(f.sends.every(s=>s.chat==='owner@lid'));
});

test('failed or invalid draft revision retains the original; text-only revision preserves its attachment',async t=>{
  const f=draftFixture(t);const d=await f.e.request({cmd:'send',chat:f.r.chat,message:'photo',target:f.target,confirmed:true,media:{kind:'image',name:'pic.png',data:'YWJj'}});
  // A blank revision of a text-only draft is invalid; an attachment may go on its own.
  const textOnly=await f.e.request({cmd:'send',chat:f.r.chat,message:'words',target:f.target,confirmed:true});
  await assert.rejects(f.e.request({cmd:'draft-revise',draftId:textOnly.draftId,message:' '}),{code:'MESSAGE_REQUIRED'});assert.equal(f.e.state.drafts[textOnly.draftId].status,'held');
  const oldFile=f.e.state.drafts[d.draftId].mediaRef;
  const revised=await f.e.request({cmd:'draft-revise',draftId:d.draftId,message:'new caption'});
  assert.equal(fs.existsSync(oldFile),false);await f.owner('send '+revised.draftId);assert.equal(f.sends.at(-1).opts.media.data,'YWJj');
});
