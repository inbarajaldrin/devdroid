// The reachable agents on each of the owner's machines, and the short @name each answers to.
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const run = promisify(execFile);

// Names keep their endings. Spaces and punctuation become tag-safe separators for either harness.
const handleOf = name => String(name || '').toLowerCase().replace(/[^a-z0-9/_-]+/g, '-').replace(/^[-/]+|-+$/g, '');
const isUUID = value => /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value || '');
const tagOK = value => typeof value === 'string' && /^[a-zA-Z0-9_][\w/-]*$/.test(value);
const tags = text => [...String(text || '').matchAll(/(?:^|\s)@([a-zA-Z0-9_][\w/-]*)(?=$|\s|[,.:;!?])/g)].map(m=>m[1].toLowerCase());
const activity = value => { if (value == null || value === '') return 0; const n = Number(value); return Number.isFinite(n) ? (n < 1e12 ? n * 1000 : n) : Date.parse(value) || 0; };
const folderOf = cwd => String(cwd || '').replace(/\/+$/, '').split('/').pop();
const agentKey = a => JSON.stringify([a.host, a.agent, a.sessionId]);

function running(row) {
  return !!row.pid || ['idle', 'busy', 'active', 'working'].includes(row.status) || row.state === 'working';
}

async function roster(hosts, here, execute = run, askScript, options = {}) {
  const { now = Date.now(), recent = {} } = options;
  const hours = options.agentAsleepHours ?? options.codexAsleepHours ?? 24;
  const lists = await Promise.all(hosts.map(async host => {
    let rows = [], threads = [], claudeError, codexError;
    try {
      const out = host === here
        ? await execute('claude', ['agents', '--json'], { maxBuffer: 4 * 1024 * 1024, timeout: 10000 })
        : await execute('ssh', ['-o', 'ConnectTimeout=5', '-o', 'BatchMode=yes', host, 'bash -lc "claude agents --json"'], { maxBuffer: 4 * 1024 * 1024, timeout: 15000 });
      const parsed = JSON.parse(out.stdout);
      rows = Array.isArray(parsed) ? parsed : parsed.agents || [];
    } catch (e) { claudeError = e.code || e.message; }
    if (askScript) try {
      const out = await execute('python3', [askScript, '--codex', '--list', '--json', ...(host === here ? [] : ['--host', host])], { maxBuffer: 8 * 1024 * 1024, timeout: 30000 });
      threads = JSON.parse(out.stdout);
    } catch (e) { codexError = e.code || e.message; }
    return { host, rows, threads, error: claudeError && (!askScript || codexError) ? claudeError : null };
  }));
  const agents = [];
  for (const { host, rows, threads } of lists) {
    const candidates = [
      ...rows.filter(r => r.sessionId).map(r => ({ ...r, agent: 'claude', running: running(r), updatedAt: r.updatedAt || r.lastActiveAt || r.lastActivity || r.startedAt })),
      ...threads.filter(t => t.id && t.status).map(t => ({ ...t, agent: 'codex', sessionId: t.id, running: t.status !== 'notLoaded' })),
    ];
    // One conversation may have more than one process record; its newest record represents it.
    const latest = new Map();
    for (const row of candidates) {
      const key = agentKey({ ...row, host });
      const kept = latest.get(key);
      if (!kept || activity(row.startedAt || row.updatedAt) >= activity(kept.startedAt || kept.updatedAt)) latest.set(key, row);
    }
    for (const row of latest.values()) {
      const updatedAt = Math.max(activity(row.updatedAt), recent[agentKey({ ...row, host })] || 0);
      // Named agents remain callable indefinitely; unnamed agents remain while running or recently used.
      if (!row.running && !row.name && !(updatedAt > 0 && now - updatedAt <= hours * 3600000)) continue;
      const name = handleOf(row.name) || handleOf(folderOf(row.cwd)) || handleOf(row.sessionId) || 'agent';
      agents.push({ handle: name, name, nativeName: row.name || null, host, sessionId: row.sessionId, status: row.running ? row.status || row.state || 'idle' : 'asleep', updatedAt, agent: row.agent, unnamed: !row.name,
        // Saved Codex folder handles are aliases only; they never determine the displayed name.
        aliases: row.agent === 'codex' && !row.name ? [handleOf(folderOf(row.cwd) || 'thread') + '-codex'] : [] });
    }
  }
  const count = new Map();
  for (const a of agents) count.set(a.name, (count.get(a.name) || 0) + 1);
  // Every member of a name collision gets enough of its id's ending to be addressable.
  for (const a of agents) if (count.get(a.name) > 1) {
    let length = 4;
    while (length < a.sessionId.length && agents.some(b => b !== a && b.name === a.name && b.sessionId.slice(-length).toLowerCase() === a.sessionId.slice(-length).toLowerCase())) length++;
    a.handle = a.name + '-' + a.sessionId.slice(-length).toLowerCase();
  }
  // An explicit name can itself look like another agent's generated name. Extend the id until unique.
  for (let length = 5; length <= 36 && agents.some(a => agents.some(b => b !== a && b.handle === a.handle)); length++) {
    const duplicates = new Set(agents.filter(a => agents.some(b => b !== a && b.handle === a.handle)).map(a => a.handle));
    for (const a of agents) if (duplicates.has(a.handle)) a.handle = a.name + '-' + a.sessionId.slice(-length).toLowerCase();
  }
  const legacyCounts = new Map();
  for (const a of agents) for (const alias of a.aliases) legacyCounts.set(alias, (legacyCounts.get(alias) || 0) + 1);
  for (const a of agents) {
    a.legacyAliases = a.aliases.flatMap(alias=>[alias,alias+'-'+a.sessionId.slice(-4).toLowerCase()]);
    a.aliases = a.aliases.flatMap(alias => [...(legacyCounts.get(alias) === 1 ? [alias] : []), alias + '-' + a.sessionId.slice(-4).toLowerCase()]);
    a.name = a.handle;
    a.unique = !agents.some(b => b !== a && b.handle === a.handle);
  }
  return { agents, unreachable: lists.filter(l => l.error).map(l => l.host) };
}

// Names and historical aliases identify a recipient only when the match is unambiguous.
function resolve(agents, name) {
  const exact = agents.filter(a => a.handle === String(name).toLowerCase());
  const hits = exact.length ? exact : agents.filter(a => (a.aliases || []).includes(String(name).toLowerCase()));
  return hits.length === 1 ? hits[0] : null;
}
function resolveStanding(agents, name) {
  const native = agents.filter(a => a.nativeName && a.nativeName.toLowerCase() === String(name).toLowerCase());
  return native.length ? (native.length === 1 ? native[0] : null) : resolve(agents, handleOf(name));
}
const aliasKey = (target, name) => JSON.stringify([target.host, target.agent, name]);
const legacyAlias = name => typeof name === 'string' && /-codex(?:-[a-f0-9]{4})?$/.test(name);
function aliasTarget(bindings, target) {
  if (target.kind !== 'standing' || isUUID(target.id)) return null;
  const id = bindings[aliasKey(target, handleOf(target.id))];
  return isUUID(id) ? {...target, kind:'live', id} : null;
}
// Historical aliases are permanent UUID bindings. Conflicting first evidence reserves an unusable alias.
function bindAliases(agents, bindings, savedTargets = []) {
  function remember(rows) {
    const candidates = new Map();
    for (const [target, name] of rows) {
      const key = aliasKey(target, name);
      if (!candidates.has(key)) candidates.set(key, new Set());
      candidates.get(key).add(target.sessionId || target.id);
    }
    for (const [key, ids] of candidates) if (!Object.hasOwn(bindings,key)) bindings[key] = ids.size === 1 ? [...ids][0] : null;
  }
  // UUID-bearing saved routes are stronger evidence than a folder's current occupant.
  remember(savedTargets.filter(t=>t?.agent==='codex' && isUUID(t.id) && legacyAlias(handleOf(t.name))).map(t=>[t,handleOf(t.name)]));
  for(const t of savedTargets)if(t?.kind==='standing' && t.agent==='codex' && legacyAlias(handleOf(t.id))){
    const key=aliasKey(t,handleOf(t.id));if(!Object.hasOwn(bindings,key))bindings[key]=null;
  }
  remember(agents.flatMap(a=>(a.legacyAliases || a.aliases || []).map(name=>[a,name])));
  const entries=Object.entries(bindings).map(([key,id])=>({key:JSON.parse(key),id}));
  for (const a of agents) {
    a.aliases=entries.filter(({key:[host,harness],id})=>host===a.host && harness===a.agent && id===a.sessionId).map(({key})=>key[2]);
    // A new native name cannot take over an address retained for another conversation.
    if(entries.some(({key:[host,harness,name],id})=>name===a.handle && (host!==a.host || harness!==a.agent || id!==a.sessionId))){
      a.handle+='-'+a.sessionId.slice(-4).toLowerCase();a.name=a.handle;
    }
  }
  for(const a of agents)a.unique=!agents.some(b=>b!==a && b.handle===a.handle);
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

module.exports = { roster, listText, listHelp, handleOf, resolve, agentKey, isUUID, tagOK, tags, resolveStanding, aliasTarget, bindAliases, aliasKey };
