// A delivered message's agent session, read from its own history file on this machine: whether the agent has taken
// the message into a turn (it then gets read ticks), and whether the session is stuck on a question box nobody has
// answered (the owner is then told, with the question). Nothing here guesses from wording: a user turn carrying the
// delivery's id, and a question tool call with no result after it, are records the session itself wrote.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const located = new Map();
function historyFile(sessionId, home = os.homedir()) {
  if (!/^[0-9a-f-]{36}$/i.test(sessionId || '')) return null;
  const known = located.get(sessionId);
  if (known && fs.existsSync(known)) return known;
  const root = path.join(home, '.claude', 'projects');
  let dirs = []; try { dirs = fs.readdirSync(root); } catch { return null; }
  for (const dir of dirs) { const file = path.join(root, dir, sessionId + '.jsonl'); if (fs.existsSync(file)) { located.set(sessionId, file); return file; } }
  return null;
}
// The last part of the history (questions and recent turns are near the end), as parsed entries.
function recent(file, bytes = 600000) {
  let fd; try { fd = fs.openSync(file, 'r'); } catch { return null; }
  try {
    const size = fs.fstatSync(fd).size, start = Math.max(0, size - bytes), buf = Buffer.alloc(size - start);
    fs.readSync(fd, buf, 0, buf.length, start);
    const lines = buf.toString('utf8').split('\n'); if (start > 0) lines.shift();
    const out = []; for (const l of lines) { if (!l.trim()) continue; try { out.push(JSON.parse(l)); } catch { /* a line still being written */ } }
    return out;
  } finally { fs.closeSync(fd); }
}
const text = content => typeof content === 'string' ? content : Array.isArray(content) ? content.map(c => c?.type === 'text' ? c.text : '').join('\n') : '';
// Taken in: a user turn or a mid-turn queued_command carrying the delivery's id;
// queue-operation records and tool results do not count.
// A message reaches the session as a user turn when it is idle, or, mid-turn, as a queued
// command attached to the running turn; either way the agent has taken it.
function takenIn(entries, deliveryId) {
  return entries.some(e => e.type === 'user' && !e.toolUseResult && text(e.message?.content).includes(deliveryId)
    || e.type === 'attachment' && e.attachment?.type === 'queued_command' && text(e.attachment.prompt).includes(deliveryId));
}
// The question box the session is waiting on: its last question call with no result after it.
function pendingQuestion(entries) {
  for (let i = entries.length - 1; i >= 0; i--) {
    const e = entries[i];
    if (e.type !== 'assistant' || !Array.isArray(e.message?.content)) continue;
    const ask = e.message.content.find(c => c?.type === 'tool_use' && c.name === 'AskUserQuestion');
    if (!ask) continue;
    const answered = entries.slice(i + 1).some(x => Array.isArray(x.message?.content) && x.message.content.some(c => c?.type === 'tool_result' && c.tool_use_id === ask.id));
    if (answered) return null;
    const questions = (ask.input?.questions || []).map(q => ({ question: String(q.question || '').slice(0, 300), options: (q.options || []).map(o => String(o.label || '').slice(0, 80)) }));
    return { id: ask.id, since: e.timestamp || null, questions };
  }
  return null;
}
function sessionState(sessionId, home) {
  const file = historyFile(sessionId, home); if (!file) return null;
  const entries = recent(file); return entries ? { entries } : null;
}
// The owner's notice: who is waiting, on what, and how to answer it.
function questionNotice(name, host, sessionId, q) {
  const lines = [`@${name || 'agent'} is waiting on a question in its terminal${host ? ' on ' + host : ''}, so your message is queued behind it:`];
  q.questions.forEach((x, n) => lines.push(`${q.questions.length > 1 ? n + 1 + '. ' : ''}${x.question}${x.options.length ? '\n   ' + x.options.join(' / ') : ''}`));
  lines.push(`Answer it there${host ? ` (ssh ${host}, then claude attach ${sessionId.slice(0, 8)})` : ` (claude attach ${sessionId.slice(0, 8)})`}; your message goes through right after.`);
  return lines.join('\n');
}
module.exports = { historyFile, recent, takenIn, pendingQuestion, sessionState, questionNotice };
