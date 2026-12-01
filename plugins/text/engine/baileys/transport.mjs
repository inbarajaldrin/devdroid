import fs from 'node:fs';
import path from 'node:path';
import {createHash,randomUUID} from 'node:crypto';
import { Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import store from '../lib/store.cjs';
import rules from '../lib/rules.cjs';
import errors from '../lib/errors.cjs';
import inbound from '../lib/inbound-guard.cjs';
import authFiles from '../lib/auth.cjs';
import intakeFiles from '../lib/intake.cjs';
import normalization from '../lib/normalize.cjs';
import { toWebpSticker, gifToMp4, MIME } from './media.mjs';
const { insist } = errors;
export async function transport({ directory, config, login = false, phone, onMessage, onBatch, onCode, onQr, onReady, onError, onExit = () => {}, dependencies }) {
  const deps = dependencies || { ...(await import('baileys')), pino: (await import('pino')).default, qrcode: (await import('qrcode-terminal')).default };
  const { default: makeWASocket, useMultiFileAuthState, DisconnectReason, Browsers, fetchLatestBaileysVersion, fetchLatestWaWebVersion, downloadMediaMessage, pino, qrcode } = deps;
  // Every account under one runtime root shares this list of sent message ids.
  const root = path.basename(path.dirname(directory)) === 'accounts' ? path.dirname(path.dirname(directory)) : directory;
  const guard = inbound.createInboundGuard(new Set(config.ownerNumbers || []), path.join(root, 'engine-sends.log'));
  let sock, ready = false, closed = false, retry = 1000, retryTimer;
  let intake = Promise.resolve(), queued = 0, catchingUp = true, flushScheduled = false;
  const pendingIntake = [];
  const decoding = new Set();
  const linkFile = path.join(directory, 'connection.json'), link = store.read(linkFile, { outages: [] });
  const acknowledgements=new Map();
  async function acknowledgedSend(chat,content,options){
    let timer,resolve,reject;
    const ack=new Promise((yes,no)=>{resolve=yes;reject=no;});
    // The handler is installed before writing: an ack can race sendMessage's return.
    acknowledgements.set(options.messageId,{resolve,reject});
    timer=setTimeout(()=>reject(new errors.Refusal('WA_ACK_UNKNOWN','WhatsApp server acknowledgement did not arrive; inspect before resending')),config.serverAckMs || 60000);timer.unref();
    try{
      const [sent]=await Promise.all([sock.sendMessage(chat,content,options),ack]);return sent;
    }finally{clearTimeout(timer);acknowledgements.delete(options.messageId);}
  }
  async function sendOne(chat, text, { id, quoted, media }) {
      requireReady();
      let content = { text };
      if (media) {
        insist(['image', 'video', 'gif', 'sticker', 'file', 'audio'].includes(media.kind), 'INVALID_MEDIA', 'Unknown media kind');
        // A file left on disk is streamed by path, up to WhatsApp's 2 GB; inline data stays small.
        const onDisk = !media.data && typeof media.source === 'string';
        if (onDisk) {
          insist(path.isAbsolute(media.source) && fs.existsSync(media.source), 'INVALID_MEDIA', 'The attachment file is missing');
          const size = fs.statSync(media.source).size;
          insist(size > 0 && size <= 2 * 1024 * 1024 * 1024 && (media.size === undefined || media.size === size), 'INVALID_MEDIA', 'The attachment changed or is over 2 GB');
          insist(!['sticker', 'gif'].includes(media.kind) || size <= 25 * 1024 * 1024, 'INVALID_MEDIA', 'Stickers and GIFs must be 25 MB or less');
        }
        const data = onDisk ? (['sticker', 'gif'].includes(media.kind) ? fs.readFileSync(media.source) : { url: media.source }) : Buffer.from(media.data || '', 'base64');
        insist(onDisk || data.length > 0 && data.length <= 25 * 1024 * 1024, 'INVALID_MEDIA', 'Media must contain 1 byte–25 MB');
        if (media.kind === 'sticker' || media.kind === 'gif') {
          const temp = fs.mkdtempSync(path.join(directory, 'media-'));
          try {
            const file = path.join(temp, path.basename(media.name || 'media.webp')); fs.writeFileSync(file, data);
            const out = media.kind === 'sticker' ? await (deps.toWebpSticker || toWebpSticker)(file) : { out: file.toLowerCase().endsWith('.gif') ? (deps.gifToMp4 || gifToMp4)(file) : file };
            content = media.kind === 'sticker' ? { sticker: fs.readFileSync(out.out), isAnimated: out.animated } : { video: fs.readFileSync(out.out), gifPlayback: true, caption: text };
            if (out.out !== file) fs.rmSync(out.out, { force: true });
          } finally { fs.rmSync(temp, { recursive: true, force: true }); }
        } else if (media.kind === 'file') content = { document: data, fileName: path.basename(media.name || 'attachment'), mimetype: media.mimetype || MIME[path.extname(media.name || '').toLowerCase()] || 'application/octet-stream', caption: text };
        else {
          const kind = media.kind === 'image' && /\.(mp4|mov|m4v|webm)$/i.test(media.name || '') ? 'video' : media.kind;
          content = { [kind]: data, caption: text, ...(kind === 'audio' ? { mimetype: media.mimetype || 'audio/ogg', ptt: !!media.ptt } : {}) };
        }
      }
      guard.noteDaemonSend(id);
      const sent = await acknowledgedSend(chat, content, { messageId: id, ...(quoted ? { quoted } : {}) });
      // Stickers and audio carry no caption; publish the stamped/plain text separately.
      if (media && ['sticker', 'audio'].includes(media.kind) && text) { guard.noteDaemonSend(id+'A');try{await acknowledgedSend(chat, { text }, { quoted: sent, messageId: `${id}A` });}catch(e){e.notDelivered=false;throw e;} }
      return sent;
  }
  const contactsFile = path.join(directory, 'contacts.json');
  const contacts = store.read(contactsFile, {}), groups = new Map();
  const INBOUND_MEDIA_LIMIT = 2 * 1024 * 1024 * 1024;
  const GROUP_LIST_TTL = 5 * 60 * 1000; let groupsFetchedAt = 0;
  const linked = [];
  // Recent messages, so an agent can forward one by its key; and the waiters for older history it asked for.
  const recent = new Map(), historyWaiters = [];
  const remember = m => { if (!m?.key?.id) return; recent.set(m.key.remoteJid + ':' + m.key.id, m); if (recent.size > 1000) recent.delete(recent.keys().next().value); };
  function addressed(raw) {
    const key={...raw.key};
    // Match the eventual upsert's addressing without mutating SDK receipt or reaction keys.
    deps.cleanMessage?.({key},sock?.user?.id,sock?.user?.lid);
    return {...raw,key};
  }
  function capture(raw) {
    if (login || /@(broadcast|newsletter)$/.test(raw.key?.remoteJid || '') || guard.consumeDaemonSend(raw.key?.id)) return;
    try {
      raw=addressed(raw);
      const file = path.join(directory, 'intake');
      raw.receivedAt ??= Date.now();
      if (link.outages.some(o => Number(raw.messageTimestamp) * 1000 >= o.from && Number(raw.messageTimestamp) * 1000 <= o.to)) raw.delayReason = 'WhatsApp was down';
      const resent=[];
      const responses=normalization.unwrap(raw.message).protocolMessage?.peerDataOperationRequestResponseMessage?.peerDataOperationResult || [];
      for(const result of responses)if(result.placeholderMessageResendResponse?.webMessageInfoBytes){
        try {
          const decoded=deps.proto.WebMessageInfo.decode(result.placeholderMessageResendResponse.webMessageInfoBytes);
          const originals=Object.values(store.read(path.join(directory,'state.json'),{}).unreadable || {}).filter(v=>v.message.id===decoded.key?.id);
          if(!originals.length && fs.existsSync(file))for(const name of fs.readdirSync(file).filter(n=>n.endsWith('.json'))){
            const pending=store.read(path.join(file,name),null)?.message;
            if(pending?.unreadable && pending.id===decoded.key?.id)originals.push({message:pending});
          }
          const original=originals.length===1?originals[0].message:null;
          const recovered=original?{...decoded,key:{...decoded.key,remoteJid:original.chat,...original.key},messageTimestamp:Number(decoded.messageTimestamp)||original.timestamp,pushName:original.senderLabel,receivedAt:original.receivedAt,delayReason:original.delayReason}:decoded;
          if(!recovered.key?.id || !recovered.key.remoteJid)throw new Error('Resent message has no address');
          resent.push(recovered);
        } catch {raw.unreadable=true;}
      }
      const m = normalization.normalize(raw, linked), retained = intakeFiles.retain(file, m);
      // Envelopes waiting in the SDK are durable, but are not failed decryptions yet.
      if(raw.envelopeOnly){decoding.add(raw.key.remoteJid+':'+raw.key.id);return;}
      raw.receivedAt = store.read(retained.file, {}).message?.receivedAt ?? raw.receivedAt;
      // A placeholder resend is nested in a protocol message; retain its content before acknowledging the wrapper.
      for(const recovered of resent)capture(recovered);
      queued++;
      pendingIntake.push({ raw, file: retained.file, message: m });
      if (!flushScheduled) {
        flushScheduled = true;
        queueMicrotask(() => {
          flushScheduled = false;
          const batch = pendingIntake.splice(0);
          const process = async items => {
            if (closed) return;
            if (onBatch) {
              const results = await onBatch(items.map(m => m.raw), linked);
              for (let i = 0; i < items.length; i++) if (results?.[i]?.status !== 'rejected' && !(results?.[i]?.value?.duplicate && results[i].value.status==='dispatching')) intakeFiles.complete(items[i].file, items[i].message);
            } else await Promise.all(items.map(async ({ raw, file, message }) => {
              try { const result=await onMessage(raw, linked);if(!(result?.duplicate && result.status==='dispatching'))intakeFiles.complete(file, message); } catch (e) { onError(e); }
            }));
          };
          if (onBatch) intake = intake.then(() => process(batch)).catch(onError).finally(() => queued -= batch.length);
          else for (let i = 0; i < batch.length; i += 4) {
            const items = batch.slice(i, i + 4);
            intake = intake.then(() => process(items)).catch(onError).finally(() => queued -= items.length);
          }
        });
      }
    } catch (e) {
      e.code = 'INBOUND_DURABILITY';
      onError(e);
      closed = true; ready = false; sock?.end();
      onExit(1);
      throw e; // The receiver must not acknowledge a failed durable write.
    }
  }
  function finishInbound(node) {
    const chat=addressed({key:{remoteJid:node.attrs.from}}).key.remoteJid;
    decoding.delete(chat+':'+node.attrs.id);
    const key=createHash('sha256').update(JSON.stringify([chat,node.attrs.id])).digest('hex');
    const pending=store.read(path.join(directory,'intake',key+'.json'),null)?.message;
    // Some SDK branches acknowledge an unreadable envelope without ever emitting an upsert.
    if(pending?.unreadable && pending.raw?.envelopeOnly && !closed)capture({...pending.raw,envelopeOnly:false});
  }
  function requireReady() {
    if (ready) return;
    const error = new errors.Refusal(closed ? 'LOGIN_EXPIRED' : 'WA_RECONNECTING', closed ? 'WhatsApp login expired; link again with the user present' : 'WhatsApp is reconnecting; nothing was submitted');
    error.notDelivered = true; throw error;
  }
  async function connect() {
    const authDirectory=path.join(directory,'auth');authFiles.secure(authDirectory);
    const { state: auth, saveCreds: save } = await useMultiFileAuthState(authDirectory);
    if(auth.keys?.set){const set=auth.keys.set.bind(auth.keys);auth.keys.set=async(...args)=>{try{return await set(...args);}finally{authFiles.secure(authDirectory);}};}
    const saveCreds=async()=>{await save();authFiles.secure(authDirectory);};
    // Baileys uses me.id for reconnect; QR links need not set registered.
    if (!login && !auth.creds.me?.id) { const e = new Error('Link this runtime with setup link'); e.code = 'NOT_LINKED'; e.exitCode = 0; throw e; }
    let version;
    // WhatsApp refuses an outdated web version (405); its own web client says the current one first.
    for (const latest of [fetchLatestWaWebVersion, fetchLatestBaileysVersion]) {
      if (version || typeof latest !== 'function') continue;
      try { const found = await latest({}); if (!found?.error && Array.isArray(found?.version)) version = found.version; } catch { /* Baileys ships a default version. */ }
    }
    sock = makeWASocket({ auth, version, browser: Browsers.macOS('Safari'), logger: pino({ level: 'silent' }),
      markOnlineOnConnect: false, emitOwnEvents: false, syncFullHistory: false, cachedGroupMetadata: async jid => groups.get(jid), retainInbound: capture, finishInbound });
    insist(dependencies || sock.textDurableIntake, 'BAILEYS_INTAKE_HOOK', 'Reinstall dependencies: durable receiver hook is required');
    sock.ev.on('creds.update', async () => { try { await saveCreds(); } catch (e) { onError(e); } });
    function receipts(items){
      for(const {key,update} of items){const receipt=acknowledgements.get(key?.id);if(!receipt)continue;
        if(update?.status===0){const error=new errors.Refusal('WA_SERVER_REJECTED','WhatsApp refused the message (server code '+(update.messageStubParameters?.join(', ') || 'unknown')+')');error.serverCode=update.messageStubParameters?.[0];error.notDelivered=true;receipt.reject(error);}
        else if(update?.status>=2)receipt.resolve();
      }
    }
    sock.ev.on('messages.update',receipts);
    // The server's positive stanza ack is a socket event; group delivery receipts
    // use message-receipt.update instead of messages.update in this SDK.
    insist(sock.ws?.on,'WA_ACK_UNAVAILABLE','The socket must expose server acknowledgement events');
    sock.ws.on('CB:ack,class:message',({attrs})=>{
      if(attrs?.id)receipts([{key:{id:attrs.id},update:attrs.error?{status:0,messageStubParameters:[attrs.error]}:{status:2}}]);
    });
    let requested = false;
    sock.ev.on('connection.update', async u => {
      try {
        if (u.receivedPendingNotifications !== undefined) catchingUp = !u.receivedPendingNotifications;
        if (u.connection === 'connecting') catchingUp = true;
        if (u.qr && login) {
          if (!phone) await (onQr ? onQr(u.qr) : qrcode.generate(u.qr, { small: true }));
          else if (!requested) { requested = true; await onCode(await sock.requestPairingCode(phone)); }
        }
        if (u.connection === 'open') {
          ready = true; retry = 1000;
          if (link.offlineSince) { link.outages.push({ from: link.offlineSince, to: Date.now() }); delete link.offlineSince; link.outages = link.outages.slice(-100); store.write(linkFile, link); }
          linked.splice(0, linked.length, ...[sock.user?.id, sock.user?.lid].filter(Boolean).map(rules.bare));
          config.linkedJids = linked;
          await saveCreds();
          await onReady?.(linked);
        }
        if (u.connection === 'close' && !closed) {
          ready = false; catchingUp = true; decoding.clear();
          link.offlineSince ||= Date.now(); store.write(linkFile, link);
          const code = u.lastDisconnect?.error?.output?.statusCode;
          console.error(JSON.stringify({ whatsapp: 'closed', code: code ?? null, reason: u.lastDisconnect?.error?.message || null, version: version?.join('.') || null }));
          if (code === DisconnectReason.loggedOut) { closed = true; onExit(0); return; }
          retryTimer = (deps.setTimeout || setTimeout)(() => connect().catch(e => { onError(e); onExit(1); }), code === DisconnectReason.restartRequired ? 0 : retry);
          retry = Math.min(retry * 2, 60000);
        }
      } catch (e) { onError(e); }
    });
    function note(items) {
      for (const c of items) if (c.id && (c.name || c.notify || c.subject)) contacts[c.id] = c.name || c.notify || c.subject;
      store.write(contactsFile, contacts);
    }
    sock.ev.on('contacts.upsert', note); sock.ev.on('contacts.update', note); sock.ev.on('groups.update', note);
    sock.ev.on('messaging-history.set', ({ contacts: cs = [], chats = [], messages = [], syncType }) => {
      note([...cs, ...chats]);
      for (const m of messages) remember(m);
      // Older messages an agent asked for arrive here (on-demand history); hand them to whoever is waiting.
      if (syncType === deps.proto?.HistorySync?.HistorySyncType?.ON_DEMAND || syncType === 'ON_DEMAND') for (const waiter of historyWaiters.splice(0)) waiter(messages);
    });
    sock.ev.on('group-participants.update', ({ id }) => groups.delete(id));
    sock.ev.on('messages.upsert', ({ messages }) => {
      for (const raw of messages) { remember(raw); capture(raw); }
    });
  }
  const api = {
    async aliases(jid) {
      const mapping = sock.signalRepository?.lidMapping;
      const alternate = jid.endsWith('@lid') ? await mapping?.getPNForLID(jid) : jid.endsWith('@s.whatsapp.net') ? await mapping?.getLIDForPN(jid) : null;
      return [...new Set([jid, alternate].filter(Boolean))];
    },
    messageId: () => deps.generateMessageIDV2(sock.user?.id),
    status: async () => ({ ready, linked: linked.length > 0, catchingUp: catchingUp || queued > 0 || decoding.size > 0, intakePending: queued, decodingPending: decoding.size }),
    async drain() { await new Promise(resolve => queueMicrotask(resolve)); await intake; },
    async find(query) {
      requireReady();
      // WhatsApp rate-limits the full group list, so fetch it at most every few minutes and fall back to the saved names.
      if (Date.now() - groupsFetchedAt > GROUP_LIST_TTL) {
        try {
          const gs = await sock.groupFetchAllParticipating();
          for (const [id, g] of Object.entries(gs)) { contacts[id] = g.subject; groups.set(id, g); }
          store.write(contactsFile, contacts);
          groupsFetchedAt = Date.now();
        } catch (e) { if (!/rate-overlimit/.test(e?.message || '')) throw e; }
      }
      return Object.entries(contacts).filter(([, n]) => n.toLowerCase().includes(query.toLowerCase())).map(([id, name]) => ({ id, name }));
    },
    async resolve(name) {
      requireReady();
      if (name === 'me') return config.userChat || config.ownerChat;
      if (/@(g\.us|s\.whatsapp\.net|lid)$/.test(name || '')) return name;
      const matches = Object.entries(contacts).filter(([, n]) => n.toLowerCase() === String(name).toLowerCase());
      insist(matches.length === 1, 'CHAT_UNRESOLVED', `Resolve one exact chat JID first; ${matches.length} names match`);
      return matches[0][0];
    },
    // Read ticks are the owner's sign that an agent accepted the message.
    async markRead(key) { requireReady(); await sock.readMessages([key]); },
    // WhatsApp's own actions, by their Baileys name; the engine decides which need the owner's word.
    async act(method, args = []) {
      requireReady();
      insist(typeof sock[method] === 'function', 'UNKNOWN_ACTION', 'WhatsApp has no action ' + method);
      if (method === 'fetchMessageHistory') {
        const [count, given = {}, timestamp] = args;
        // A direct chat answers history requests only at its phone-number address, and an empty participant breaks the request.
        const key = { remoteJid: given.remoteJid, id: given.id, fromMe: !!given.fromMe, ...(given.participant ? { participant: given.participant } : {}) };
        if (/@lid$/.test(key.remoteJid || '')) { const pn = given.remoteJidAlt || await sock.signalRepository?.lidMapping?.getPNForLID?.(key.remoteJid).catch?.(() => null); if (pn) key.remoteJid = String(pn).replace(/:\d+@/, '@'); }
        // The phone sends each stretch of history once, so what arrives is kept and later requests continue from it.
        const seconds = n => { const v = Number(n) || 0; return v > 1e12 ? Math.floor(v / 1000) : v; };
        const keptFile = path.join(directory, 'history', createHash('sha256').update(key.remoteJid || '').digest('hex').slice(0, 24) + '.json');
        const kept = store.read(keptFile, { messages: [] }), known = new Map(kept.messages.map(m => [m.id, m]));
        const before = limit => [...known.values()].filter(m => seconds(m.timestamp) < seconds(timestamp)).sort((x, y) => seconds(y.timestamp) - seconds(x.timestamp)).slice(0, limit);
        if (before(count).length >= count) return { messages: before(count), kept: true };
        const oldest = before(Infinity).at(-1), anchor = oldest ? oldest.key : key, anchorTime = oldest ? seconds(oldest.timestamp) : seconds(timestamp);
        const arrived = new Promise((resolve, reject) => { const timer = setTimeout(() => { historyWaiters.splice(historyWaiters.indexOf(done), 1); reject(new errors.Refusal('HISTORY_TIMEOUT', 'The phone did not send older messages in time; it must be online')); }, config.historyTimeoutMs || 30000); const done = messages => { clearTimeout(timer); resolve(messages); }; historyWaiters.push(done); });
        await sock.fetchMessageHistory(count, anchor, anchorTime);
        for (const m of (await arrived).filter(m => m.message)) {
          const n = normalization.normalize(m, linked);
          known.set(n.id, { id: n.id, chat: n.chat, fromMe: n.fromMe, senders: n.senders, senderLabel: n.senderLabel, timestamp: n.timestamp, text: n.text, media: n.media?.kind,
            key: { remoteJid: key.remoteJid, id: n.id, fromMe: !!n.fromMe, ...(m.key?.participant ? { participant: m.key.participant } : {}) } });
        }
        fs.mkdirSync(path.dirname(keptFile), { recursive: true, mode: 0o700 }); store.write(keptFile, { messages: [...known.values()] });
        return { messages: before(count) };
      }
      if (method === 'sendMessage') {
        let [chat, content, options = {}] = args;
        if (content.forward) {
          const original = recent.get(content.forward.remoteJid + ':' + content.forward.id);
          insist(original, 'FORWARD_UNKNOWN', 'That message is not among the recent ones this engine saw');
          content = { ...content, forward: original };
        }
        if (options.messageId) guard.noteDaemonSend(options.messageId);
        const sent = await sock.sendMessage(chat, content, options);
        return { key: sent?.key };
      }
      const result = await sock[method](...args);
      if (method.startsWith('group') && typeof args[0] === 'string') groups.delete(args[0]);
      // Bytes come back as base64, so the answer is plain JSON.
      return result === undefined ? null : JSON.parse(JSON.stringify(result, (k, v) => v && v.type === 'Buffer' && Array.isArray(v.data) ? Buffer.from(v.data).toString('base64') : v));
    },
    async react(key, emoji) { requireReady(); await sock.sendMessage(key.remoteJid, { react: { text: emoji, key } }, {}); },
    // Deletes a message this account sent, for everyone in the chat.
    async unsend(chat, id) { requireReady(); await sock.sendMessage(chat, { delete: { remoteJid: chat, fromMe: true, id } }); },
    async createGroup(subject, participants = []) {
      requireReady();
      const own = String(sock.user?.id || '').split('@')[0].split(':')[0], ownLid = String(sock.user?.lid || '').split('@')[0].split(':')[0];
      const others = participants.filter(p => { const n = String(p).split('@')[0].split(':')[0]; return n && n !== own && n !== ownLid; });
      const g = await sock.groupCreate(subject, others);
      contacts[g.id] = g.subject; groups.set(g.id, g); store.write(contactsFile, contacts);
      return { id: g.id, name: g.subject };
    },
    // Ends this account's part in a group: optionally removes everyone else first (needs admin), then leaves.
    // WhatsApp has no "delete group"; once everyone is removed and the admin leaves, the group is gone.
    async leaveGroup(jid, { removeEveryone = false } = {}) {
      requireReady();
      let removed = 0;
      if (removeEveryone) {
        const meta = await sock.groupMetadata(jid), mine = new Set(linked);
        // Only an admin can remove members; say which member is, so the caller can use that number instead.
        const me = (meta.participants || []).find(p => mine.has(rules.bare(p.id)) || (p.lid && mine.has(rules.bare(p.lid))));
        if (!me?.admin) {
          const admins = (meta.participants || []).filter(p => p.admin).map(p => contacts[p.id] || contacts[p.phoneNumber] || p.phoneNumber || p.id);
          throw new errors.Refusal('NOT_GROUP_ADMIN', 'This number is not an admin of the group, so it cannot remove members' + (admins.length ? '; the admin is ' + admins.join(', ') : ''));
        }
        const others = (meta.participants || []).map(p => p.id).filter(id => !mine.has(rules.bare(id)));
        if (others.length) {
          const results = await sock.groupParticipantsUpdate(jid, others, 'remove');
          removed = results.filter(r => String(r.status) === '200').length;
          insist(removed === others.length, 'GROUP_REMOVE_FAILED', `WhatsApp removed ${removed} of ${others.length} members; this account may not be an admin. Nothing else was changed`);
        }
      }
      await sock.groupLeave(jid);
      groups.delete(jid);
      return { chat: jid, left: true, removed };
    },
    async addToGroup(jid, participant) {
      requireReady();
      const [result] = await sock.groupParticipantsUpdate(jid, [participant], 'add');
      groups.delete(jid);
      insist(String(result?.status) === '200', 'GROUP_ADD_FAILED', `WhatsApp refused to add that member (${result?.status || 'no status'})`);
      return { chat: jid, added: participant };
    },
    async members(jid) { requireReady(); const g = await sock.groupMetadata(jid); return { subject: g.subject, participants: (g.participants || []).map(p => ({ ...p, lid: p.lid || (p.id.endsWith('@lid') ? p.id : null), phoneNumber: p.phoneNumber || (!p.id.endsWith('@lid') ? p.id : null), name: contacts[p.phoneNumber] || contacts[p.id] || null })) }; },
    // Several attachments go out as consecutive messages: the first carries the caption, each has its own id.
    async send(chat, text, { id, quoted, media }) {
      if (!Array.isArray(media)) return sendOne(chat, text, { id, quoted, media });
      insist(media.length > 0, 'INVALID_MEDIA', 'Attach at least one file');
      const first = await sendOne(chat, text, { id, quoted, media: media[0] });
      for (let i = 1; i < media.length; i++) {
        try { await sendOne(chat, '', { id: id + 'B' + i.toString(16).toUpperCase(), media: media[i] }); }
        catch (e) { e.notDelivered = false; throw e; } // the first attachment already went out
      }
      return first;
    },
    async download(message) {
      const dir = path.join(directory, 'media'); fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
      const key=createHash('sha256').update(JSON.stringify([message.chat,message.id])).digest('hex');
      const file = path.join(dir, `${key}.${message.media?.extension || 'bin'}`),part=file+'.'+randomUUID()+'.part';
      if (fs.existsSync(file)) return file;
      let size = 0;
      // Received media streams to disk, so the cap is WhatsApp's own 2 GB document limit.
      const cap = new Transform({ transform(chunk, _enc, done) { size += chunk.length; done(size > INBOUND_MEDIA_LIMIT ? new Error('media exceeds 2 GB') : null, chunk); } });
      try {
        const revive=value=>{if(Array.isArray(value))return value.map(revive);if(!value || typeof value!=='object' || ArrayBuffer.isView(value))return value;return Object.fromEntries(Object.entries(value).map(([k,v])=>[k,typeof v==='string'&&['mediaKey','fileSha256','fileEncSha256','thumbnailSha256','thumbnailEncSha256'].includes(k)?Buffer.from(v,'base64'):revive(v)]));};
        const source = await downloadMediaMessage(revive(message.raw), 'stream', {}, { logger: pino({ level: 'silent' }), reuploadRequest: raw=>sock.updateMediaMessage(raw) });
        await pipeline(source, cap, fs.createWriteStream(part, { mode: 0o600, flags: 'wx' }));fs.renameSync(part,file);return file;
      } catch (e) { fs.rmSync(part, { force: true }); throw e; }
    },
    close() { closed = true; clearTimeout(retryTimer);for(const ack of acknowledgements.values())ack.reject(new errors.Refusal('WA_ACK_UNKNOWN','Connection closed before server acknowledgement'));sock?.end(); },
  };
  await connect(); return api;
}
