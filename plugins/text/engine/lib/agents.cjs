// The reachable agents on each of the owner's machines, and the short @name each answers to.
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const run = promisify(execFile);

// "example-worker-87" and "example-worker-b6" share the base name @example-worker.
const base = name => String(name || '').toLowerCase().replace(/\s*\(\d+\)$/, '').replace(/[^a-z0-9/_-]+/g, '-').replace(/^[-/]+|-+$/g, '');
const handleOf = name => base(name).replace(/-[0-9a-f]{2}$/, '');

function running(row) {
  return !!row.pid || ['idle', 'busy'].includes(row.status) || row.state === 'working';
}

const activity = value => { const n = Number(value); return Number.isFinite(n) ? (n < 1e12 ? n * 1000 : n) : Date.parse(value) || 0; };
// Unloaded threads stay reachable when named or recently active. Unnamed threads go by their folder.
async function codexThreads(host, here, execute, askScript, { codexAsleepHours = 24, now = Date.now() }) {
  if (!askScript) return [];
  const out = await execute('python3', [askScript, '--codex', '--list', '--json', ...(host === here ? [] : ['--host', host])], { maxBuffer: 8 * 1024 * 1024, timeout: 30000 });
  const threads = JSON.parse(out.stdout);
  return threads.filter(t => t.id && t.status && (t.status !== 'notLoaded' || t.name ||
    activity(t.updatedAt) > 0 && now - activity(t.updatedAt) <= codexAsleepHours * 3600000)).map(t => ({
    handle: t.name ? handleOf(t.name) : base(String(t.cwd || '').split('/').pop() || 'thread') + '-codex',
    name: t.name || String(t.cwd || '').split('/').pop() || t.id, unnamed: !t.name, host, sessionId: t.id, status: t.status === 'notLoaded' ? 'asleep' : t.status, updatedAt: t.updatedAt, agent: 'codex' }));
}

async function roster(hosts, here, execute = run, askScript, options = {}) {
  const lists = await Promise.all(hosts.map(async host => {
    let rows = [], codex = [], claudeError, codexError;
    try {
      const out = host === here
        ? await execute('claude', ['agents', '--json'], { maxBuffer: 4 * 1024 * 1024, timeout: 10000 })
        : await execute('ssh', ['-o', 'ConnectTimeout=5', '-o', 'BatchMode=yes', host, 'bash -lc "claude agents --json"'], { maxBuffer: 4 * 1024 * 1024, timeout: 15000 });
      const parsed = JSON.parse(out.stdout);
      rows = (Array.isArray(parsed) ? parsed : parsed.agents || []).filter(r => r.sessionId && r.name && running(r));
    } catch (e) { claudeError = e.code || e.message; }
    try { codex = await codexThreads(host, here, execute, askScript, options); } catch (e) { codexError = e.code || e.message; }
    return { host, rows, codex, error: claudeError && (!askScript || codexError) ? claudeError : null };
  }));
  const agents = [];
  for (const { host, rows = [], codex = [] } of lists) {
    for (const r of rows) agents.push({ handle: handleOf(r.name), name: r.name, host, sessionId: r.sessionId, status: r.status || r.state || '', updatedAt: r.updatedAt || r.lastActiveAt || r.lastActivity || r.startedAt, agent: 'claude' });
    agents.push(...codex);
  }
  // Unnamed Codex threads in one folder are told apart by the end of their id, so each stays reachable.
  const folders = {};
  for (const a of agents) if (a.agent === 'codex') folders[a.handle] = (folders[a.handle] || 0) + 1;
  for (const a of agents) if (a.agent === 'codex' && folders[a.handle] > 1) a.handle += '-' + a.sessionId.slice(-4).toLowerCase();
  // An unnamed Codex thread is shown under the name it answers to, so its replies carry what the owner types.
  for (const a of agents) if (a.agent === 'codex' && a.unnamed) a.name = a.handle;
  // A short name two sessions share would be a guess, so each keeps its full name.
  const count = {};
  for (const a of agents) count[a.handle] = (count[a.handle] || 0) + 1;
  for (const a of agents) if (count[a.handle] > 1) a.handle = base(a.name);
  const seen = {};
  for (const a of agents) seen[a.handle] = (seen[a.handle] || 0) + 1;
  for (const a of agents) a.unique = seen[a.handle] === 1;
  return { agents, unreachable: lists.filter(l => l.error).map(l => l.host) };
}

const listHelp = '/list [machine | claude | codex | state] [--all]\nMachine names match /text machines. Combine filters to narrow the list.\n--all shows sub-agents; --help shows this help. Use the full @name to message an agent.';
function listText({ agents, unreachable = [] }, hosts, query = '') {
  const filters = String(query).trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (filters.includes('--help')) return listHelp;
  const all = filters.includes('--all'), selected = filters.filter(f => f !== '--all');
  if (selected.some(f => f.startsWith('--'))) return listHelp;
  const machine = selected.find(f => hosts.some(h => h.toLowerCase() === f));
  const matching = agents.filter(a => selected.every(f => hosts.some(h => h.toLowerCase() === f) ? a.host.toLowerCase() === f : ['claude','codex'].includes(f) ? a.agent === f : a.status.toLowerCase() === f));
  const busy = a => ['busy','active','working'].includes(a.status.toLowerCase());
  const order = (a,b) => Number(busy(b)) - Number(busy(a)) || activity(b.updatedAt) - activity(a.updatedAt) || a.name.localeCompare(b.name) || a.host.localeCompare(b.host);
  const rows = [];
  if (all) rows.push(...matching);
  else {
    const groups = new Map();
    for (const a of matching) {
      const family = agents.filter(b=>b.host===a.host && b.agent===a.agent);
      const ancestor = family.filter(b=>a.name.startsWith(b.name+'/')).sort((x,y)=>x.name.length-y.name.length)[0];
      const parent = ancestor?.name || (family.some(b=>b.name.startsWith(a.name+'/')) ? a.name : a.name.split('/')[0]);
      const key = JSON.stringify([a.host,a.agent,parent]);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(a);
    }
    for (const [key,group] of groups) {
      const [host,harness,name]=JSON.parse(key),first = [...group].sort(order)[0], parent = agents.find(a=>a.host===host && a.agent===harness && a.name===name);
      if (!parent && group.length === 1) { rows.push(first); continue; }
      const children = group.filter(a => a.name!==parent?.name).length;
      rows.push({...first, handle: parent?.handle || handleOf(name), name, children, synthetic:!parent, unique:parent?.unique ?? first.unique});
    }
  }
  const clean = value => String(value).replace(/[`\r\n\t]/g, ' ');
  const shorten = (name, size) => Array.from(name).length > size ? Array.from(name).slice(0,size-1).join('') + '…' : name;
  const multi = hosts.length > 1;
  const table = [[...(multi ? ['MACHINE'] : []), 'AGENT', 'HARNESS', 'STATE'], ...rows.sort(order).map(a => {
    const suffix = a.children ? ' (+' + a.children + ')' : '';
    return [...(multi ? [clean(a.host)] : []), shorten((a.synthetic?'':'@') + clean(a.handle), 30 - suffix.length) + suffix, a.agent === 'codex' ? 'Codex' : 'Claude', clean(a.status)];
  })];
  const widths = table[0].map((_, i) => Math.max(...table.map(row => Array.from(row[i]).length)));
  const lines = ['```', ...table.map(row => row.map((s,i) => s + ' '.repeat(widths[i] - Array.from(s).length)).join('  ').trimEnd()), '```'];
  for(const a of rows){
    if(a.synthetic)continue;
    const suffix=a.children?' (+'+a.children+')':'', name='@'+clean(a.handle);
    if(Array.from(name).length>30-suffix.length || a.unique===false)lines.push(name+' — '+clean(a.host)+' · '+(a.agent==='codex'?'Codex':'Claude')+(a.unique===false?'; same name twice, swipe-reply to reach it':''));
  }
  if (!rows.length) lines.push('No matching agents are reachable.');
  const offline = unreachable.filter(h => !machine || h.toLowerCase() === machine);
  if (offline.length) lines.push('Could not reach: ' + offline.join(', '));
  lines.push('', 'Type the full @name in any group to message one. /list --all shows sub-agents.');
  return lines.join('\n');
}

module.exports = { roster, listText, listHelp, handleOf };
