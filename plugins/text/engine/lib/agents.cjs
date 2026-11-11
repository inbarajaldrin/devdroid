// The Claude sessions running on each of the owner's machines, and the short @name each answers to.
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const run = promisify(execFile);

// "robo-chain-87" and "robo-chain-b6" are one project across restarts, so both answer to @robo-chain.
const base = name => String(name || '').toLowerCase().replace(/\s*\(\d+\)$/, '').replace(/[^a-z0-9/_-]+/g, '-').replace(/^[-/]+|-+$/g, '');
const handleOf = name => base(name).replace(/-[0-9a-f]{2}$/, '');

function running(row) {
  return !!row.pid || ['idle', 'busy'].includes(row.status) || row.state === 'working';
}

async function roster(hosts, here, execute = run) {
  const lists = await Promise.all(hosts.map(async host => {
    try {
      const out = host === here
        ? await execute('claude', ['agents', '--json'], { maxBuffer: 4 * 1024 * 1024, timeout: 10000 })
        : await execute('ssh', ['-o', 'ConnectTimeout=5', '-o', 'BatchMode=yes', host, 'bash -lc "claude agents --json"'], { maxBuffer: 4 * 1024 * 1024, timeout: 15000 });
      const parsed = JSON.parse(out.stdout);
      return { host, rows: (Array.isArray(parsed) ? parsed : parsed.agents || []).filter(r => r.sessionId && r.name && running(r)) };
    } catch (e) { return { host, error: e.code || e.message }; }
  }));
  const agents = [];
  for (const { host, rows = [] } of lists) for (const r of rows) agents.push({ handle: handleOf(r.name), name: r.name, host, sessionId: r.sessionId, status: r.status || r.state || '' });
  // A short name two sessions share would be a guess, so each keeps its full name.
  const count = {};
  for (const a of agents) count[a.handle] = (count[a.handle] || 0) + 1;
  for (const a of agents) if (count[a.handle] > 1) a.handle = base(a.name);
  const seen = {};
  for (const a of agents) seen[a.handle] = (seen[a.handle] || 0) + 1;
  for (const a of agents) a.unique = seen[a.handle] === 1;
  return { agents, unreachable: lists.filter(l => l.error).map(l => l.host) };
}

function listText({ agents, unreachable }, hosts) {
  if (!agents.length && !unreachable.length) return 'No agents are running.';
  const lines = [];
  for (const host of hosts) {
    const here = agents.filter(a => a.host === host);
    if (!here.length) continue;
    lines.push(host + ':');
    for (const a of here) lines.push('@' + a.handle + (a.status ? '  ' + a.status : '') + (a.unique ? '' : '  (same name twice; swipe-reply to reach it)'));
  }
  if (unreachable.length) lines.push('Could not reach: ' + unreachable.join(', '));
  lines.push('', 'Type @name in any group to message one.');
  return lines.join('\n');
}

module.exports = { roster, listText, handleOf };
