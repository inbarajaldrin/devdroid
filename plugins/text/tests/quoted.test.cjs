require('../../../test-support/home.cjs');
const test = require('node:test');
const assert = require('node:assert/strict');
const { stripFrame, quoteText, quoteBody, quotedBlock, quotedStub } = require('../engine/lib/quoted.cjs');

const target={agent:'claude',id:'00000000-aaaa-4bbb-8ccc-dddddddddddd'};
const framed = '`Claude · example-agent`\n\nStatus image, redone: one run end to end.\n\n_'+target.id+'_';
const full = 'Line one of a long agent message.\n'.repeat(800).trim();
const hit = { id: 'sent-fixture', kind: 'text', body:full,bodyComplete:true,text: '`Claude · example-session`\n\n' + full + '\n\n_00000000-aaaa-4bbb-8ccc-eeeeeeeeeeee_', ts: Date.parse('2026-10-24T18:31:00Z') };

test('the routing frame is stripped from a quoted agent message', () => {
  assert.equal(stripFrame(framed,target), 'Status image, redone: one run end to end.');
  assert.equal(stripFrame('*Do not deploy*\n\nUse staging.'), '*Do not deploy*\n\nUse staging.');
  assert.equal(stripFrame(framed,{...target,id:'different'}),framed);
  assert.equal(stripFrame('plain text from a person'), 'plain text from a person');
});

test('a reply can quote a remembered message from its key and text', () => {
  const key = { remoteJid: 'fixture-group@g.us', id: 'ABC123', fromMe: false, participant: 'fixture-sender@lid' };
  assert.deepEqual(quotedStub(key, 'switch photo', 'image'), { key, message: { conversation: 'switch photo' } });
  assert.deepEqual(quotedStub(key, '', 'image').message, { conversation: '[image]' });
  assert.equal(quotedStub({ id: 'x' }, 'no chat'), null);
});

test('a visible quote has no header or body, regardless of age or missing timestamp', () => {
  for(const ts of [undefined, 1, Date.now()])assert.equal(quotedBlock({hit:{...hit,ts},inContext:true}), '');
});

test('missing or unreadable context includes the entire quote, without claiming compaction', () => {
  for(const inContext of [false, null, undefined]){
    const block = quotedBlock({hit,inContext});
    assert.ok(block.includes(full));
    assert.ok(!block.includes('…'));
    assert.ok(!block.includes('00000000-aaaa-4bbb'));
    assert.ok(!block.includes('before your context was compacted'));
    assert.ok(block.endsWith('[end of quoted message]'));
  }
});

test('a person or another agent gets full context, including media file details', () => {
  assert.equal(quotedBlock({quotedType:'conversation',quotedText:full}), '[Replying to a message:]\n'+full+'\n[end of quoted message]');
  const block=quotedBlock({hit:{...hit,kind:'file',file:'/fixture/report.pdf'},inContext:false});
  assert.ok(block.includes('(file: /fixture/report.pdf)'));
  assert.ok(block.includes(full));
  assert.equal(quotedBlock({}), '');
});

test('the complete quoted body can recover a capped saved record', () => {
  assert.equal(quoteText({hit:{text:full.slice(0,20000)},quotedText:full}),full);
  assert.equal(quoteText({hit,quotedText:'short reply bubble'}),full);
});

test('a complete saved body excludes the transport timing frame on a late quote', () => {
  const wire=framed+'\n\n_written Oct 25, 11:00 AM MST, sent Oct 25, 11:03 AM MST_';
  assert.equal(quoteText({hit:{text:wire,sourceText:framed,target},quotedText:wire}),'Status image, redone: one run end to end.');
});

test('another person’s full quote preserves lines that resemble routing frames', () => {
  const body='[Important]\n\n\x60literal first line\x60\nall of the text\n\n';
  assert.ok(quotedBlock({quotedType:'conversation',quotedText:body}).includes('\n'+body+'\n[end of quoted message]'));
});

test('review: an incomplete capped record cannot suppress the quote even if inspect claims visibility',()=>{
  const prefix='body '.repeat(4000),hit={text:prefix};
  assert.equal(quoteBody({hit,quotedText:'short bubble'}).complete,false);
  const block=quotedBlock({hit,quotedText:'short bubble',inContext:true});
  assert.ok(block.includes(prefix));assert.match(block,/complete quoted message is unavailable/);
});

test('review: a verified reply frame recovers a capped body without stripping its content',()=>{
  const body='*Do not deploy*\n\n'+'body '.repeat(5000),wire='`Claude · fixture`\n\n'+body+'\n\n_'+target.id+'_';
  const hit={target,text:wire.slice(0,20000)};
  assert.deepEqual(quoteBody({hit,quotedText:wire}),{text:body,complete:true});
});
