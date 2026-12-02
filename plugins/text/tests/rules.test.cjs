require('../../../test-support/home.cjs');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { validate, match, stamp, help } = require('../engine/lib/rules.cjs');
const { convert } = require('../engine/lib/convert.cjs');
const target = { kind: 'live', agent: 'claude', id: '11111111-1111-4111-8111-111111111111', host: 'local' };
const rule = { chat: 'jobs@g.us', target, answerMode: 'draft', allow: ['friend@lid'], triggers: { keywords: ['@ai'], mention: true }, named: { codex: { ...target, agent: 'codex', host: 'box' } } };
const config = { host: 'local', owners: ['owner@lid'], linkedJids: ['bot@lid'] };
const msg = { chat: rule.chat, sender: 'owner:2@lid', text: '@ai hello' };
const run = (m = {}, r = rule) => match({ version: 1, rules: r ? [r] : [] }, { ...msg, ...m }, config);
test('all wake triggers and strict keyword boundaries', () => {
  assert.equal(run().trigger, 'keyword');
  assert.equal(run({ text: '@aileen hi' }).kind, 'none');
  assert.equal(run({ text: 'hi', mentions: ['bot:3@lid'] }).trigger, 'mention');
  assert.equal(run({ text: '@codex hi' }).host, 'box');
  assert.equal(run({ text: 'chatter' }, { ...rule, triggers: { every: true } }).trigger, 'every');
  assert.equal(run({ text: 'chatter' }).reason, 'no-match');
});
test('swipe always targets exact original agent, including home/standing; no rule guesses', () => {
  for (const t of [target, { ...target, host: 'box', kind: 'standing', id: 'example/worker' }, { kind: 'home', agent: 'codex', homeKey:'fixture-choice', rolePrompt:'Instructions chosen in the fixture setup conversation.', permissions:{sandbox:'read-only',approvalPolicy:'on-request'}, host: 'box', cwd: '/project' }]) {
    const r = run({ text: '@codex hi', quotedOwn: true, quotedTarget: t, quotedText: stamp(t, 'example/worker', 'hello') }, null);
    assert.deepEqual(r.target, t);
  }
  assert.equal(run({ text: '@ai hello' }, null).kind, 'none');
  assert.equal(run({ quotedText: stamp(target, 'x', 'hi'), quotedOwn: false, text: 'hi' }).kind, 'none');
});
test('permissions, expiry, malformed rules refuse', () => {
  assert.equal(run({ sender: 'stranger@lid' }).reason, 'not-allowed');
  assert.equal(run({ sender: 'friend@lid' }).mode, 'draft');
  assert.equal(run({ sender: 'friend@lid' }, { ...rule, expiresAt: '2000-01-01T00:00:00Z' }).reason, 'expired');
  assert.equal(run({}, { ...rule, expiresAt: '2000-01-01T00:00:00Z' }).kind, 'deliver');
  assert.throws(() => run({}, { ...rule, expiresAt: 'tomorrow' }), { code: 'INVALID_EXPIRY' });
  assert.throws(() => validate({ version: 1, rules: [rule, rule] }), { code: 'INVALID_RULE' });
});
test('external chats require a chosen mode; owner and private defaults stay intact', () => {
  assert.equal(run().mode, 'draft');
  assert.equal(run({}, { ...rule, private: true, allow: [], answerMode: undefined }).mode, 'answer');
  assert.throws(() => run({}, { ...rule, private: true, answerMode: undefined }), { code: 'MODE_REQUIRED' });
  assert.throws(() => run({}, { ...rule, answerMode: undefined }), { code: 'MODE_REQUIRED' });
  assert.equal(run({ sender: 'friend@lid' }, { ...rule, private: true, answerMode: 'listen' }).mode, 'listen');
  for (const mode of ['answer', 'draft', 'listen', 'tell-me']) assert.equal(run({ sender: 'friend@lid' }, { ...rule, answerMode: mode }).mode, mode);
});
test('commands have separate access; instruction host and argv checked; help uses rule', () => {
  const r = { ...rule, commands: { '/usage': { type: 'script', host: 'box', argv: ['/usr/bin/uptime'], allow: ['friend@lid'] }, '/review': { type: 'instruction', host: 'local', text: 'Review this project' } } };
  assert.equal(run({ text: '/usage now', sender: 'friend@lid' }, r).host, 'box');
  assert.equal(run({ text: '/review', sender: 'friend@lid' }, r).reason, 'command-not-allowed');
  assert.equal(run({ text: '/review' }, r).command.text, 'Review this project');
  assert.match(help(r), /\/usage/);
  assert.doesNotMatch(help(r, { shared: true }), /friend@lid|11111111|box|local/);
  assert.equal(run({ text: '/help' }, null).kind, 'help');
  assert.throws(() => run({}, { ...rule, commands: { '/bad': { type: 'instruction', host: 'box', text: 'do' } } }), { code: 'INVALID_COMMAND' });
});
test('conversion preserves contacts, triggers, identities, expiry and maps legacy replies', () => {
  const old = { groupRoutes: [{ group: rule.chat, participants: ['friend@lid'], sessionId: target.id, trigger: { keyword: '@ai', mentionOwn: true }, expiresAt: '2099-01-01T00:00:00Z' }], routes: [{ jid: 'friend@lid', threadId: '22222222-2222-4222-8222-222222222222', expiresAt: '2099-01-01T00:00:00Z' }] };
  const converted = convert(old, 'local');
  assert.equal(converted.bundle.rules.length, 2);
  assert.equal(converted.bundle.rules[0].answerMode, 'answer');
  assert.equal(converted.bundle.rules.find(r => r.chat === 'friend@lid').target.agent, 'codex');
  assert.equal(converted.bundle.rules.find(r => r.chat === 'friend@lid').style, 'plain');
  assert.equal(converted.bundle.rules.find(r => r.chat === rule.chat).style, 'stamped');
  assert.throws(() => convert({ groupRoutes: [old.groupRoutes[0], old.groupRoutes[0]] }, 'local'), { code: 'CONVERSION_CONFLICT' });
  assert.throws(() => convert({ routes: [{ jid: 'friend@lid', threadId: target.id }] }, 'local'), { code: 'CONVERSION_EXPIRY' });
});
test('only the owner renames, and only the session they addressed', () => {
  const swipe = { quotedOwn: true, quotedTarget: target, quotedText: stamp(target, 'example/worker', 'hi') };
  const renamed = run({ ...swipe, text: '/rename  new name ' });
  assert.equal(renamed.kind, 'rename'); assert.deepEqual(renamed.target, target); assert.equal(renamed.name, 'new name'); assert.equal(renamed.host, 'local');
  const named = run({ text: '@codex /rename other' });
  assert.equal(named.kind, 'rename'); assert.equal(named.target.agent, 'codex'); assert.equal(named.host, 'box'); assert.equal(named.name, 'other');
  for (const m of [{ ...swipe, text: '/rename mine' }, { text: '@codex /rename mine' }]) assert.equal(run({ ...m, sender: 'friend@lid' }).reason, 'rename-not-allowed');
  assert.equal(run({ ...swipe, text: '/rename x\nand more' }).kind, 'deliver');
  assert.equal(run({ ...swipe, text: '/renamed it' }).kind, 'deliver');
  // Unaddressed, the owner is asked which session, but only where nobody else reads devdroid.
  assert.equal(run({ text: '/rename x' }).reason, 'no-match');
  const own = match({ version: 1, rules: [] }, { ...msg, chat: 'owner@lid', text: '/rename x' }, { ...config, ownerChat: 'owner@lid' });
  assert.equal(own.kind, 'rename'); assert.equal(own.target, null);
  const mine = { ...rule, chat: 'mine@g.us', private: true, allow: [], answerMode: undefined, triggers: { ownerEvery: true } };
  // A chat that goes to one agent and only the owner reads: a bare /rename renames that agent.
  const bare = run({ chat: mine.chat, text: '/rename x' }, mine); assert.equal(bare.kind, 'rename'); assert.deepEqual(bare.target, mine.target); assert.equal(bare.name, 'x');
  assert.equal(run({ chat: mine.chat, text: 'hello' }, mine).kind, 'deliver');
});
test('owner help is generated from the chat rule; shared help still hides private details', () => {
  const r = { ...rule, private: true, allow: [], label: 'Desk', commands: { '/usage': { type: 'script', host: 'box', argv: ['/usr/bin/uptime'] } } };
  const owner = help(r, { owner: true, approvals: true, names: { [target.id]: 'example/worker' } });
  for (const part of [/^Only you are in this chat/, /example\/worker \(Claude on local\)/, /@ai/, /@codex reaches/, /Swipe-reply/, /\/rename new name/, /\/help, \/usage/, /Approvals:/]) assert.match(owner, part);
  assert.ok(owner.split('\n').length <= 8);
  assert.doesNotMatch(help(r, { owner: true }), /Approvals/);
  assert.match(help(undefined, { owner: true, approvals: true }), /^Only you are in this chat[^\n]*\nSwipe-reply/);
  assert.doesNotMatch(help(r, { owner: true, shared: true }), /\/rename|Approvals|11111111|box|local/);
});
test('an expired rule no longer sends the owner\'s ordinary messages toward its old host',()=>{
  const {match}=require('../engine/lib/rules.cjs');
  const rule={chat:'friend@s.whatsapp.net',allow:['friend@s.whatsapp.net'],target:{kind:'live',agent:'claude',host:'local',id:'00000000-0000-4000-8000-000000000001',name:'f'},answerMode:'answer',triggers:{every:true},expiresAt:'2020-01-01T00:00:00Z'};
  const config={host:'peer',homeHost:'peer',owners:['owner@lid'],ownerChat:'owner@lid'};
  const m={chat:'friend@s.whatsapp.net',senders:['owner@lid'],fromMe:true,text:'just reached my place',mentions:[]};
  const d=match({version:1,rules:[rule]},m,config,Date.now());assert.equal(d.kind,'none');assert.equal(d.host,'peer','stays with the engine that received it');
  const live=match({version:1,rules:[{...rule,expiresAt:undefined}]},m,config,Date.now());assert.equal(live.host,'local','a live rule still steers to its host');
});

test('owner rename help describes either harness as an agent',()=>{
  for(const agent of ['claude','codex']){
    const text=help({...rule,target:{...target,agent}},{owner:true});
    assert.match(text,/renames that agent\./);assert.doesNotMatch(text,/renames that Claude session/);
  }
});
