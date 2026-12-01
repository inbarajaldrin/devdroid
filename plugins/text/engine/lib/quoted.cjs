// Drop the routing frame an agent message carries: the `name` header, an optional _title_ line,
// and the trailing _uuid_ line.
function stripFrame(text) {
  const lines = String(text || '').split('\n');
  if (lines[0] && /^\[[^\]\n]{1,40}\]$/.test(lines[0].trim())) lines.shift();
  if (lines[0] && /^[`*][^`*\n]{1,80}[`*]\s*$/.test(lines[0].trim())) {
    lines.shift();
    if (lines[0] && /^_[^_\n]{1,80}_\s*$/.test(lines[0].trim())) lines.shift();
  }
  while (lines.length && (!lines[lines.length - 1].trim()
    || /^[_`]?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}[_`]?\s*$/i.test(lines[lines.length - 1].trim()))) lines.pop();
  return lines.join('\n').trim();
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
function quoteText({ hit, quotedText, fromAgent }) {
  if (!hit && !fromAgent) return String(quotedText || '');
  const original = hit?.sourceText || hit?.text;
  const saved = stripFrame(original);
  const quoted = stripFrame(quotedText);
  // A complete saved body excludes transport timing frames. A capped record can be recovered from the reply bubble.
  return original && original.length !== 20000 ? saved : quoted.length > saved.length ? quoted : saved;
}
function quotedBlock({ hit, quotedType, quotedText, fromAgent, inContext }) {
  if (!hit && !quotedType && !quotedText || inContext === true) return '';
  const full = quoteText({ hit, quotedText, fromAgent });
  const kind = hit ? String(hit.kind || 'message').toLowerCase().replace('text', 'message') : (KIND[quotedType] || 'message');
  const when = hit?.ts ? ` sent ${require('./timing.cjs').time(hit.ts)}` : '';
  const file = hit?.file ? ` (file: ${hit.file})` : '';
  const head = `[Replying to ${hit || fromAgent ? 'your' : 'a'} ${kind}${when}${file}${full ? ':' : ''}]`;
  return full ? `${head}\n${full}\n[end of quoted message]` : head;
}

module.exports = { stripFrame, quoteText, quotedBlock, quotedStub };
