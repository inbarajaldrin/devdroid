#!/usr/bin/env node
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { request, remote } = require('../engine/lib/client.cjs');
const { read } = require('../engine/lib/store.cjs');
const { insist } = require('../engine/lib/errors.cjs');
const { accountDirectory, runtimeDirectory } = require('../engine/lib/account.cjs');
const { identity } = require('../engine/lib/identity.cjs');
function parse(argv, env = process.env) {
  const cmd = argv[0];
  const flags = {}, positional = [];
  const booleans = new Set(['--plain', '--confirmed', '--relay', '--ptt','--stdin','--all','--help']);
  const values = new Set(['--account', '--via', '--reply-to', '--as', '--uuid', '--agent', '--target-host', '--image', '--video', '--gif', '--sticker', '--file', '--audio', '--delivery-id', '--header', '--header-text']);
  for (let i = 1; i < argv.length; i++) {
    const value = argv[i];
    if (booleans.has(value)) { insist(!flags[value], 'DUPLICATE_OPTION', value); flags[value] = true; }
    else if (values.has(value)) {
      insist(argv[i + 1] && !argv[i + 1].startsWith('--') && !flags[value], 'OPTION_VALUE', `${value} requires one value`); flags[value] = argv[++i];
    } else { insist(cmd === 'agents' || !value.startsWith('--'), 'UNKNOWN_OPTION', value); positional.push(value); }
  }
  const mediaOptions = ['--image', '--video', '--gif', '--sticker', '--file', '--audio'];
  const options = {
    send: ['--via', '--plain', '--confirmed', '--reply-to', '--as', '--uuid', '--agent', '--target-host', '--ptt', '--header', '--header-text', ...mediaOptions],
    respond: ['--delivery-id', '--stdin', '--ptt', ...mediaOptions], request: ['--via', '--relay'],
    find: ['--via'], members: ['--via'], resolve: ['--via'], ping: ['--via'], status: ['--via'], index: ['--via'], roster: ['--via'], agents: ['--all','--help'], unsend: ['--via', '--confirmed'], 'rules-get': [],
  };
  insist(options[cmd], 'CLI_COMMAND', 'Use send, unsend, respond, find, resolve, members, ping, agents, rules-get or request');
  for (const flag of Object.keys(flags)) insist(flag === '--account' || options[cmd].includes(flag), 'OPTION_NOT_APPLICABLE', `${flag} does not apply to ${cmd}`);
  insist(!(flags['--relay'] && flags['--via']), 'RELAY_LOOP', 'A relayed request must use the local engine');
  const mediaFlags = ['image', 'video', 'gif', 'sticker', 'file', 'audio'].filter(k => flags[`--${k}`]);
  insist(mediaFlags.length <= 1, 'MEDIA_CONFLICT', 'Choose one attachment');
  let media;
  if (mediaFlags.length) {
    const kind = mediaFlags[0], file = flags[`--${kind}`];
    const size = fs.statSync(file).size; insist(size > 0 && size <= 2 * 1024 * 1024 * 1024, 'MEDIA_SIZE', 'Attachment must be 1 byte–2 GB, WhatsApp’s limit');
    // A large file stays on disk and the engine on this machine streams it; only small ones travel inline.
    const inline = size <= 24 * 1024 * 1024;
    insist(inline || !flags['--via'], 'MEDIA_SIZE', 'Send files over 24 MB from the machine the engine runs on');
    media = { kind, name: path.basename(file), source: path.resolve(file), size, ...(inline ? { data: fs.readFileSync(file).toString('base64') } : {}), ...(flags['--ptt'] ? { ptt: true } : {}) };
  }
  insist(!flags['--ptt'] || media?.kind === 'audio', 'MEDIA_CONFLICT', '--ptt requires --audio');
  // The header chosen for this message at setup: the chat's label, the user’s own text, or none.
  insist(!(flags['--header'] && flags['--header-text']) && [undefined, 'label', 'none'].includes(flags['--header']), 'OPTION_VALUE', '--header takes label or none; custom text uses --header-text');
  const header = flags['--header-text'] !== undefined ? { text: flags['--header-text'] } : flags['--header'];
  const id = flags['--uuid'] || env.CODEX_THREAD_ID || env.CODEX_SESSION_ID || env.CLAUDE_CODE_SESSION_ID;
  const agent = flags['--agent'] || (env.CODEX_THREAD_ID || env.CODEX_SESSION_ID ? 'codex' : 'claude');
  const callerReceipt=env.CODEX_THREAD_ID || env.CODEX_SESSION_ID ? {threadId:env.CODEX_THREAD_ID || env.CODEX_SESSION_ID}
    : env.CLAUDE_CODE_SESSION_ID ? {sessionId:env.CLAUDE_CODE_SESSION_ID} : undefined;
  let inherited;
  if (env.TEXT_TARGET) { try { inherited = JSON.parse(env.TEXT_TARGET); } catch { insist(false, 'INVALID_TARGET', 'TEXT_TARGET must contain JSON'); } }
  const target = inherited || (id ? { kind: 'live', agent, host: flags['--target-host'] || env.TEXT_HOST || os.hostname(), id } : undefined);
  const payload = cmd === 'send' ? { cmd, chat: positional[0], message: positional[1] || '', style: flags['--plain'] ? 'plain' : undefined, confirmed: !!flags['--confirmed'], replyTo: flags['--reply-to'], target, name: flags['--as'], media, ...(header ? { header } : {}) }
    : cmd === 'respond' ? { cmd, deliveryId: flags['--delivery-id'], message: positional[0] || '', media, ...(callerReceipt ? {receipt:callerReceipt} : {}) }
    : cmd === 'unsend' ? { cmd, chat: positional[0], id: positional[1], confirmed: !!flags['--confirmed'] }
    : cmd === 'agents' ? {cmd, filter: [...positional,...(flags['--all']?['--all']:[]),...(flags['--help']?['--help']:[])].join(' ')}
    : cmd === 'find' ? { cmd, query: positional[0] || '' }
    : cmd === 'members' || cmd === 'resolve' ? { cmd, chat: positional[0] }
    : { cmd };
  insist(cmd === 'agents' || positional.length <= (['send', 'unsend'].includes(cmd) ? 2 : ['find', 'members', 'resolve', 'respond'].includes(cmd) ? 1 : 0), 'EXTRA_ARGUMENT', 'Too many positional arguments');
  const account = flags['--account'] || env.TEXT_ACCOUNT || 'main'; accountDirectory('/unused', account);
  insist(!flags['--stdin'] || positional.length===0,'EXTRA_ARGUMENT','--stdin reads the entire response from standard input');
  // A caller known only by its id carries no name: the engine looks up its current one, so a bare "claude" never stands in for it.
  return { payload, via: flags['--via'], relay: flags['--relay'], account,stdin:!!flags['--stdin'], callerReceipt, caller: target && { target, name: target.name || target.cwd ? identity(target, env) : undefined } };
}
async function main(argv = process.argv.slice(2)) {
  if (argv.length === 1 && argv[0] === '--help') { console.log('text send <chat> <message> | respond --stdin --delivery-id ID < answer.txt | find <name> | resolve <name> | members <chat> | ping | status | index | roster | rules-get | request < JSON\nPlace options after the command: --account NAME --via HOST --plain --confirmed --reply-to ID --as NAME --uuid ID --agent claude|codex --target-host HOST --header label|none --header-text TEXT\nMedia: --image PATH --video PATH --gif PATH --sticker PATH --file PATH --audio PATH [--ptt]\nrequest reads {"cmd":"operation",...}; operation-specific options are documented in references/operations.md.'); return; }
  const base = process.env.TEXT_HOME;
  const installedDirectory = path.resolve(__dirname, '../..');
  const installed = read(path.join(installedDirectory, 'config.json'), {});
  const argAccount = argv.includes('--account') ? argv[argv.indexOf('--account') + 1] : process.env.TEXT_ACCOUNT || installed.account || 'main';
  let directory = runtimeDirectory(base, argAccount, installedDirectory);
  const config = read(path.join(directory, 'config.json'), {});
  const parsed = parse(argv, { ...process.env, TEXT_HOST: process.env.TEXT_HOST || config.host, TEXT_ACCOUNT: argAccount });
  if(parsed.stdin){const chunks=[];for await(const chunk of process.stdin)chunks.push(chunk);responseFromStdin(parsed.payload,Buffer.concat(chunks).toString('utf8'));}
  if (argv[0] === 'request') {
    const chunks = []; for await (const chunk of process.stdin) chunks.push(chunk);
    parsed.payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    insist(parsed.payload && typeof parsed.payload.cmd==='string' && parsed.payload.cmd.trim(),'INVALID_REQUEST','JSON request needs a nonempty string cmd naming the operation');
    // An agent's own send keeps its name whichever command it used; only a job with no agent behind it posts plainly.
    if (parsed.payload.cmd === 'send' && !parsed.payload.target && parsed.caller && !argv.includes('--relay')) Object.assign(parsed.payload, { target: parsed.caller.target, name: parsed.payload.name || parsed.caller.name });
    // A group an agent creates listens to that agent unless the request says listen:false.
    if (parsed.payload.cmd === 'group-create' && !parsed.payload.target && parsed.caller && !argv.includes('--relay')) parsed.payload.target = parsed.caller.target;
    if (parsed.payload.account!==undefined) {
      accountDirectory('/unused',parsed.payload.account);
      insist(!argv.includes('--account') || parsed.payload.account===parsed.account,'ACCOUNT_CONFLICT','JSON account and --account must match');
      parsed.account=parsed.payload.account;directory = runtimeDirectory(base, parsed.account, installedDirectory);
    }
  }
  // A reply's caller comes from the harness, independently of JSON text or inherited target metadata.
  // Signed relay-event envelopes preserve their originating caller inside the verified payload.
  if(['respond','respond-none'].includes(parsed.payload.cmd) && parsed.callerReceipt){
    const {sessionId,threadId,...receipt}=parsed.payload.receipt || {};
    parsed.payload.receipt={...receipt,...parsed.callerReceipt};
  }
  if (!argv.includes('--account') && !process.env.TEXT_ACCOUNT && argv[0] !== 'request') twoNumbers(parsed.payload, config, directory, base, installedDirectory);
  if (parsed.account !== 'main') parsed.payload.account = parsed.account;
  // Keep the writer's time through SSH and socket queues, before the sending engine sees the request.
  if(['send','respond'].includes(parsed.payload.cmd))parsed.payload.writtenAt ??= Date.now();
  const via = parsed.via;
  // Responses and local rule edits always enter the engine that owns the agent.
  const result = via ? await remote(via, parsed.payload) : await request(path.join(directory, 'engine.sock'), parsed.payload);
  // Removing a group's members needs its admin; when that is the user’s other number, use it.
  if (!result.ok && result.code === 'NOT_GROUP_ADMIN' && !via && !argv.includes('--account') && !process.env.TEXT_ACCOUNT) {
    for (const other of ['main', config.othersAccount].filter(a => a && a !== parsed.account)) {
      const otherDirectory = runtimeDirectory(base, other, installedDirectory);
      if (!fs.existsSync(path.join(otherDirectory, 'engine.sock'))) continue;
      const retry = await request(path.join(otherDirectory, 'engine.sock'), { ...parsed.payload, ...(other === 'main' ? { account: undefined } : { account: other }) });
      if (retry.ok || retry.code !== 'NOT_GROUP_ADMIN') { Object.keys(result).forEach(k => delete result[k]); Object.assign(result, retry, retry.ok ? { account: other } : {}); break; }
    }
  }
  // The agent list is read by a person, as a chat command's answer.
  if (parsed.payload.cmd === 'agents' && result.ok) console.log(result.text); else console.log(JSON.stringify(result));
  if (!result.ok) process.exitCode = 1;
}
// With two numbers, the engine asks the user the first time an agent messages a person which number
// speaks to them, and saves the answer. A name only the other number knows is resolved here to its chat.
function twoNumbers(payload, config, directory, base, installedDirectory) {
  const other = config.othersAccount;
  if (payload.cmd !== 'send' || !other || other === (config.account || 'main') || payload.replyTo) return;
  payload.chooseNumber = true;
  const chat = String(payload.chat || '');
  if (!chat || chat === 'me' || chat.includes('@')) return;
  const named = (contacts) => Object.keys(contacts).filter(id => String(contacts[id]).toLowerCase() === chat.toLowerCase());
  if (named(read(path.join(directory, 'contacts.json'), {})).length) return;
  const theirs = named(read(path.join(runtimeDirectory(base, other, installedDirectory), 'contacts.json'), {}));
  if (theirs.length === 1) payload.chat = theirs[0];
}
if (require.main === module) main().catch(e => { console.error(JSON.stringify({ ok: false, code: e.code || 'CLIENT_FAILED', error: e.message })); process.exitCode = 1; });
function responseFromStdin(payload,text){
  if(payload.deliveryId){payload.message=text;return payload;}
  const data=JSON.parse(text);
  insist(data && Object.keys(data).every(k=>['deliveryId','message'].includes(k)) && typeof data.deliveryId==='string' && typeof data.message==='string','INVALID_RESPONSE','stdin without --delivery-id needs only deliveryId and message as JSON');
  Object.assign(payload,data);return payload;
}
module.exports = { parse, main, responseFromStdin };
