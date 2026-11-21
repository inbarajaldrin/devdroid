const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
function identity(target, env = process.env) {
  if (target.kind === 'standing') return target.name || target.id;
  // A Claude session's current name on this machine wins over a name saved earlier, so a rename shows at once.
  if (target.agent === 'claude') {
    const dir = path.join(env.HOME || os.homedir(), '.claude/sessions');
    try {
      const rows = fs.readdirSync(dir).filter(n => n.endsWith('.json')).map(file => { try { return JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8')); } catch { return {}; } });
      const own = rows.find(d => d.sessionId === target.id);
      if (own) return own.name || target.name || 'claude';
      if (target.name) return target.name;
      // A caller that knows only its own inbox socket is named by it.
      const caller = env.CLAUDE_CODE_MESSAGING_SOCKET && rows.find(d => d.messagingSocketPath === env.CLAUDE_CODE_MESSAGING_SOCKET);
      if (caller) return caller.name || 'claude';
    } catch { /* No registered readable name; exact return address remains intact. */ }
    if (target.name) return target.name;
  } else if (target.name) {
    return target.name;
  } else if (target.id) {
    // Read the managed thread title without modifying its database.
    const db = env.TEXT_CODEX_STATE_DB || path.join(env.HOME || os.homedir(), '.codex/state_5.sqlite');
    if (fs.existsSync(db)) try {
      const script = 'import sqlite3,sys\ndb=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True)\nr=db.execute("SELECT COALESCE(name,title) FROM threads WHERE id=?",(sys.argv[2],)).fetchone()\nprint(r[0] if r else "")';
      const title = execFileSync('python3', ['-c', script, db, target.id], { encoding: 'utf8', timeout: 2000 }).replace(/\s+/g, ' ').trim().slice(0, 64);
      if (title) return 'codex · ' + title;
    } catch { /* Exact UUID remains usable without the local title database. */ }
  }
  return target.agent;
}
module.exports = { identity };
