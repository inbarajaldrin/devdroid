// The reachable agents on each of the owner's machines, and the short @name each answers to.
const { execFile } = require('node:child_process');
const { Refusal } = require('./errors.cjs');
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
  // Terminal lifecycle state wins over a retained PID; blocked agents are still waiting in a live session.
  if ([row.status,row.state].some(state=>['done','stopped','failed'].includes(state))) return false;
  return !!row.pid || [row.status,row.state].some(state=>['idle','busy','active','working','blocked'].includes(state));
}

async function roster(hosts, here, execute = run, askScript, options = {}) {
  const { now = Date.now(), recent = {} } = options;
  const hours = options.agentAsleepHours ?? 24;
  const lists = await Promise.all(hosts.map(async host => {
    let rows = [], threads = [], claudeError, codexError;
    try {
      const out = host === here
        ? await execute('claude', ['agents', '--json', '--all'], { maxBuffer: 4 * 1024 * 1024, timeout: 10000 })
        : await execute('ssh', ['-o', 'ConnectTimeout=5', '-o', 'BatchMode=yes', host, 'bash -lc "claude agents --json --all"'], { maxBuffer: 4 * 1024 * 1024, timeout: 15000 });
      const parsed = JSON.parse(out.stdout);
      rows = Array.isArray(parsed) ? parsed : parsed.agents || [];
    } catch (e) { claudeError = e.code || e.message; }
    if (askScript) try {
      const out = await execute('python3', [askScript, '--codex', '--list', '--json', ...(host === here ? [] : ['--host', host])], { maxBuffer: 8 * 1024 * 1024, timeout: 30000 });
      threads = JSON.parse(out.stdout);
    } catch (e) { codexError = e.code || e.message; }
    return { host, rows, threads, error: claudeError && (!askScript || codexError) ? claudeError : null };
  }));
  const sessions = new Map();
  for (const { host, rows, threads } of lists) {
    const candidates = [
      ...rows.filter(r => r.sessionId).map(r => ({ ...r, agent: 'claude', running: running(r), updatedAt: r.updatedAt || r.lastActiveAt || r.lastActivity || r.startedAt })),
      ...threads.filter(t => t.id && t.status).map(t => ({ ...t, agent: 'codex', sessionId: t.id, running: t.status !== 'notLoaded' })),
    ];
    // Identity spans the entire roster; duplicate process or host records cannot take extra names.
    for (const row of candidates) {
      const key = agentKey({ ...row, host });
      const kept = sessions.get(key);
      if (!kept || activity(row.updatedAt || row.startedAt) >= activity(kept.updatedAt || kept.startedAt)) sessions.set(key, { ...row, host });
    }
  }
  const agents = [];
  for (const row of sessions.values()) {
    const {host} = row;
    const updatedAt = Math.max(activity(row.updatedAt), recent[agentKey(row)] || 0);
    // Any agent, Claude or Codex, named or not, stays listed and callable while running or used within the window.
    if (!row.running && !(updatedAt > 0 && now - updatedAt <= hours * 3600000)) continue;
    const name = handleOf(row.name) || handleOf(folderOf(row.cwd)) || handleOf(row.sessionId) || 'agent';
    agents.push({ handle: name, name, baseName: name, nativeName: row.name || null, host, sessionId: row.sessionId, status: row.running ? row.status || row.state || 'idle' : 'asleep', updatedAt, agent: row.agent, unnamed: !row.name });
  }
  const groups=new Map();
  for(const a of agents){if(!groups.has(a.baseName))groups.set(a.baseName,[]);groups.get(a.baseName).push(a);}
  const canonical=new Set(groups.keys()),collisions=[];
  // A whole same-name group shares the shortest distinguishing UUID-ending length.
  function choose(group, start=1){
    const ids=group.members.map(a=>a.sessionId.toLowerCase()),maximum=Math.max(...ids.map(id=>id.length));
    for(let length=start;length<=maximum;length++){
      const endings=ids.map(id=>id.slice(-length)),names=endings.map(end=>group.base+'-'+end);
      if(new Set(endings).size===ids.length && names.every(name=>!canonical.has(name))){group.length=length;group.names=names;return;}
    }
    group.names=null;
  }
  // An agent's own name outranks a name taken from its folder: when exactly one member chose the shared name,
  // it keeps it bare, and only the folder-named members take UUID endings.
  for(const [base,members] of groups)if(members.length>1){
    const own=new Set(members.filter(a=>a.nativeName && handleOf(a.nativeName)===base).map(agentKey)),rest=own.size===1?members.filter(a=>!own.has(agentKey(a))):members;
    const group={base,members:rest};choose(group);collisions.push(group);
  }
  // Extending either conflicting generated group must extend every member of that group.
  while(true){
    const owners=new Map(),extend=new Set();
    for(const group of collisions)for(const name of group.names || []){
      if(owners.has(name)){extend.add(group);extend.add(owners.get(name));}else owners.set(name,group);
    }
    if(!extend.size)break;
    for(const group of extend)choose(group,group.length+1);
  }
  for(const a of agents)a.unique=true;
  for(const group of collisions)for(const [index,a] of group.members.entries()){
    if(group.names){a.name=a.handle=group.names[index];a.generatedSuffix=a.sessionId.toLowerCase().slice(-group.length);}
    else {a.unique=false;a.nameIssue='No UUID ending can distinguish every agent named '+group.base+' while avoiding canonical names; use an exact UUID and machine/harness.';}
  }
  return { agents, unreachable: lists.filter(l => l.error).map(l => l.host) };
}

// Generated addresses select only a unique owner of that UUID ending, even when group membership changes.
function resolution(agents, name) {
  const query=String(name).toLowerCase();
  const canonical=agents.filter(a=>a.handle===query && !a.generatedSuffix);
  if(canonical.length)return canonical.length===1 && canonical[0].unique!==false?{agent:canonical[0]}:{agent:null,reason:canonical[0].nameIssue || 'This name is ambiguous; use its exact UUID and machine/harness.'};
  function endingOwner(base,ending){
    const owners=agents.filter(a=>(a.baseName || a.handle)===base && a.sessionId?.toLowerCase().endsWith(ending));
    return owners.length===1?{agent:owners[0]}:{agent:null,reason:'UUID ending '+ending+' is '+(owners.length?'ambiguous':'absent')+' among agents named '+base+'.'};
  }
  const current=agents.filter(a=>a.handle===query && a.generatedSuffix);
  if(current.length){
    if(current.length!==1)return {agent:null,reason:'This generated name is ambiguous; use an exact UUID.'};
    const a=current[0],ending=query.startsWith(a.baseName+'-')?query.slice(a.baseName.length+1):'';
    if(!ending || ending!==a.generatedSuffix || !a.sessionId.toLowerCase().endsWith(ending))return {agent:null,reason:'The generated ending does not match its UUID owner.'};
    const found=endingOwner(a.baseName,ending);
    return found.agent===a?found:{agent:null,reason:found.reason || 'The generated ending does not match its UUID owner.'};
  }
  const bases=[...new Set(agents.map(a=>a.baseName || a.handle))];
  const prefixes=bases.filter(base=>query.startsWith(base+'-') && /^[0-9a-f-]+$/.test(query.slice(base.length+1)));
  if(prefixes.length>1)return {agent:null,reason:'The UUID ending has ambiguous name prefixes; use a current name from /list.'};
  if(prefixes.length)return endingOwner(prefixes[0],query.slice(prefixes[0].length+1));
  return {agent:null};
}
function resolve(agents,name){return resolution(agents,name).agent;}
function resolveReason(agents,name){return resolution(agents,handleOf(name)).reason || '';}
function resolveStanding(agents, name, scope={}) {
  const scoped=agents.filter(a=>(!scope.agent || a.agent===scope.agent) && (!scope.host || a.host===scope.host));
  const native=scoped.filter(a=>a.nativeName && a.nativeName.toLowerCase()===String(name).toLowerCase());
  if(native.length)return native.length===1?native[0]:null;
  const found=resolve(agents,handleOf(name));
  return found && scoped.includes(found)?found:null;
}

// New saved generated references hold an exact agent; native names retain their named-route semantics.
async function pinSavedTarget(target,getRoster) {
  if(target?.kind!=='standing' || isUUID(target.id) || !/-[0-9a-f]+$/i.test(handleOf(target.id)))return target;
  const {agents}=await getRoster(),query=handleOf(target.id);
  const scoped=agents.filter(a=>a.host===target.host && a.agent===target.agent);
  const native=scoped.filter(a=>a.nativeName && a.nativeName.toLowerCase()===String(target.id).toLowerCase());
  const canonical=scoped.filter(a=>a.nativeName && !a.generatedSuffix && a.unique!==false && a.handle===query);
  if(native.length===1 || !native.length && canonical.length===1)return target;
  const found=!native.length?resolveStanding(agents,target.id,target):null;
  if(!found || !isUUID(found.sessionId))throw Object.assign(new Refusal('INVALID_SAVED_TARGET','Cannot save '+target.id+': '+(resolveReason(agents,target.id) || 'its UUID ending does not resolve uniquely on the requested machine and harness.')),{notDelivered:true});
  return {...target,kind:'live',id:found.sessionId,name:found.name};
}
async function pinSavedRules(bundle,before,getRoster) {
  let current;
  const roster=()=>current ||= getRoster();
  // Unrelated rule edits preserve existing routes; only new or changed references are bound.
  const same=(a,b)=>a && b && a.kind===b.kind && a.agent===b.agent && a.host===b.host && a.id===b.id && a.cwd===b.cwd;
  const target=(value,previous)=>same(value,previous)?value:pinSavedTarget(value,roster);
  const rules=await Promise.all(bundle.rules.map(async rule=>{
    const previous=before?.rules.find(r=>r.chat===rule.chat);
    const saved={...rule,target:await target(rule.target,previous?.target)};
    if(rule.named)saved.named=Object.fromEntries(await Promise.all(Object.entries(rule.named).map(async([key,value])=>[key,await target(value,previous?.named?.[key])])));
    return saved;
  }));
  return {...bundle,rules};
}

const listHelp = '/list [machine | claude | codex | state] [--all]\nMachine names match this engine and its WhatsApp links. Combine filters to narrow the list.\n--all shows sub-agents; --help shows this help. Use the full @name to message an agent.';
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
    if(Array.from(name).length>30-suffix.length || a.unique===false)lines.push(name+' — '+clean(a.host)+' · '+(a.agent==='codex'?'Codex':'Claude')+(a.unique===false?'; '+(a.nameIssue || 'same name twice, swipe-reply to reach it'):''));
  }
  if (!rows.length) lines.push('No matching agents are reachable.');
  const offline = unreachable.filter(h => !machine || h.toLowerCase() === machine);
  if (offline.length) lines.push('Could not reach: ' + offline.join(', '));
  lines.push('', 'Type the full @name in any group to message one. /list --all shows sub-agents.');
  return lines.join('\n');
}

module.exports = { roster, listText, listHelp, handleOf, resolve, agentKey, isUUID, tagOK, tags, resolveStanding, resolveReason, pinSavedTarget, pinSavedRules };
