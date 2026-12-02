// Adapter for ~/.devdroid/machines.json; the file contract is owned by /ask.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {hostOK} = require('./rules.cjs');
const {insist} = require('./errors.cjs');

function read(file, fallback, migrateLegacy = false) {
  let fd;
  try {
    try { fd = fs.openSync(file,fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK); }
    catch(e) { if(e.code==='ENOENT')return fallback;insist(false,'OWNER_ONLY','Cannot securely read '+file); }
    const info = fs.fstatSync(fd);
    insist(info.isFile() && info.uid===process.getuid() && !(info.mode & 0o022),'OWNER_ONLY','Expected a regular file owned by this user without group/world write access: '+file);
    // Legacy inventory sources used umask 022; repair the verified open file, never a path target.
    if(migrateLegacy && (info.mode & 0o077)){
      try { fs.fchmodSync(fd,(info.mode & 0o777) & ~0o077); }
      catch { insist(false,'OWNER_ONLY','Cannot migrate legacy permissions: '+file); }
    }
    else insist(!(info.mode & 0o077),'OWNER_ONLY','Expected owner-only mode 0600: '+file);
    return JSON.parse(fs.readFileSync(fd, 'utf8'));
  } finally { if(fd!==undefined)fs.closeSync(fd); }
}
function legacy(file) {
  try { const value = read(file, {}, true); return value && typeof value === 'object' && !Array.isArray(value) ? value : {}; }
  catch (e) { if(e.code==='OWNER_ONLY')throw e;if (e instanceof SyntaxError || e.code) return {}; throw e; }
}
function children(folder) {
  try { return fs.readdirSync(folder); }
  catch (e) { if (e.code === 'ENOENT') return []; throw e; }
}
function readMachines({home = process.env.HOME || os.homedir()} = {}) {
  const saved = read(path.join(home,'.devdroid/machines.json'),{version:1,hosts:[]});
  insist(saved && saved.version===1 && Array.isArray(saved.hosts) && saved.hosts.every(hostOK),'INVALID_MACHINES','Expected version 1 and SSH aliases in hosts');
  return saved;
}
function machines({add = [], localHost, home = process.env.HOME || os.homedir(), legacyConfig} = {}) {
  const root = path.join(home, '.devdroid'), file = path.join(root, 'machines.json'), lock = path.join(root, 'machines.lock');
  fs.mkdirSync(root, {recursive: true, mode: 0o700});
  const deadline = Date.now() + 5000;
  // Python and Node serialize the complete read/merge/replace with the same lock.
  while (true) {
    try { fs.mkdirSync(lock, {mode: 0o700}); break; }
    catch (e) {
      if (e.code !== 'EEXIST') throw e;
      insist(Date.now() < deadline, 'MACHINES_LOCKED', 'Registry writer did not finish; inspect machines.lock');
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 10);
    }
  }
  let temporary;
  try {
    const saved = readMachines({home}), before = JSON.stringify(saved);
    const hosts = new Set(saved.hosts), remember = values => { for (const h of values) if (hostOK(h)) hosts.add(h); };
    if (!saved.legacyImported) {
      const text = path.join(root, 'text');
      const configs = [legacy(path.join(text, 'config.json')), ...children(path.join(text, 'accounts')).map(a => legacy(path.join(text, 'accounts', a, 'config.json'))), legacyConfig || {}];
      for (const c of configs) {
        remember(Array.isArray(c.machines) ? c.machines : []);
        remember([c.host, c.homeHost]);
      }
      if (hostOK(configs[0].host) && !saved.localHost) saved.localHost = configs[0].host;
      for (const sid of children(path.join(root, 'move-session'))) remember([legacy(path.join(root, 'move-session', sid, 'record.json')).host]);
      saved.legacyImported = true;
    }
    insist(add.every(hostOK) && (localHost === undefined || hostOK(localHost)), 'INVALID_HOST', 'Expected SSH aliases');
    remember(add);
    if (localHost) { saved.localHost = localHost; hosts.add(localHost); }
    saved.hosts = [...hosts].sort();
    if (before !== JSON.stringify(saved)) {
      temporary = path.join(root, `.machines-${require('node:crypto').randomUUID()}.tmp`);
      fs.writeFileSync(temporary, JSON.stringify(saved) + '\n', {mode: 0o600, flag: 'wx'});
      fs.renameSync(temporary, file);
    }
    return saved;
  } finally {
    if (temporary && fs.existsSync(temporary)) fs.unlinkSync(temporary);
    fs.rmdirSync(lock);
  }
}
function withMachines(config) {
  // Discovery inventory never enrolls an engine for rule replication or relay trust.
  return {...config, agentMachines: [...new Set([config.host,...(config.machines || []),...readMachines().hosts])].filter(Boolean)};
}
module.exports = {machines, readMachines, withMachines};
