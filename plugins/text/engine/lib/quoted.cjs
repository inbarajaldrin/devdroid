// Strip only a transport frame verified against the sent record's agent and exact return id.
function stripFrame(text, target) {
  const body=String(text || '');
  return verifiedFrame(body,{target}) ?? body;
}

const KIND = { imageMessage: 'image', videoMessage: 'video', documentMessage: 'file', stickerMessage: 'sticker',
  audioMessage: 'voice note', conversation: 'message', extendedTextMessage: 'message' };

// A minimal message object Baileys accepts as `quoted`: the original key plus its text, enough for
// WhatsApp to draw the reply bubble. Media is shown by its caption (or a kind label) as text.
function quotedStub(key, text, kind) {
  if (!key || !key.id || !key.remoteJid) return null;
  const k = { remoteJid: key.remoteJid, id: key.id, fromMe: !!key.fromMe };
  if (key.participant) k.participant = key.participant;
  const body = String(text || '').trim() || (kind ? `[${kind}]` : '');
  return { key: k, message: { conversation: body } };
}

// Omit the entire quote only when the receiving agent's current history proves it is visible.
// Otherwise include the complete body; unknown history has the same safe full-text fallback.
function verifiedFrame(text, hit) {
  const id=hit?.target?.id, agent=hit?.target?.agent;
  if(!id || !['claude','codex'].includes(agent))return null;
  const kind=agent==='claude'?'Claude':'Codex';
  const head=new RegExp('^(?:\\[[^\\n]+\\]\\n)?`'+kind+'(?: · [^`\\n]+)?`\\n\\n').exec(text);
  const tail='\n\n_'+id+'_';
  return head && text.endsWith(tail) ? text.slice(head[0].length,-tail.length) : null;
}
function quoteBody({ hit, quotedText }) {
  if(hit?.bodyComplete===true && typeof hit.body==='string')return {text:hit.body,complete:true};
  const original=hit?.sourceText ?? hit?.text, quoted=String(quotedText || '');
  if(typeof original!=='string')return {text:quoted,complete:false};
  const saved=verifiedFrame(original,hit) ?? original;
  if(original.length!==20000)return {text:saved,complete:true};
  // A capped record proves no complete body. Only a matching, closed transport frame can recover it.
  const recovered=verifiedFrame(quoted,hit);
  if(recovered!==null && quoted.startsWith(original))return {text:recovered,complete:true};
  return {text:quoted.length>original.length?quoted:original,complete:false};
}
function quoteText(options) {
  return quoteBody(options).text;
}
function quotedBlock({ hit, quotedType, quotedText, fromAgent, inContext }) {
  const body=quoteBody({hit,quotedText});
  if (!hit && !quotedType && !quotedText || inContext === true && body.complete) return '';
  const full = body.text;
  const kind = hit ? String(hit.kind || 'message').toLowerCase().replace('text', 'message') : (KIND[quotedType] || 'message');
  const when = hit?.ts ? ` sent ${require('./timing.cjs').time(hit.ts)}` : '';
  const file = hit?.file ? ` (file: ${hit.file})` : '';
  const head = `[Replying to ${hit || fromAgent ? 'your' : 'a'} ${kind}${when}${file}${full ? ':' : ''}]`;
  const incomplete=hit && !body.complete?'\n[The complete quoted message is unavailable; ask for its full text before relying on this quote.]':'';
  return full ? `${head}\n${full}\n[end of quoted message]${incomplete}` : head;
}

module.exports = { stripFrame, quoteText, quoteBody, quotedBlock, quotedStub };
