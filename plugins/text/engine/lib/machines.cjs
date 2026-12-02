// Adapter for ~/.devdroid/machines.json; the file contract is owned by /ask.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {hostOK} = require('./rules.cjs');
const {insist} = require('./errors.cjs');

function read(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch (e) { if (e.code === 'ENOENT') return fallback; throw e; }
}
function legacy(file) {
  try { const value = read(file, {}); return value && typeof value === 'object' && !Array.isArray(value) ? value : {}; }
  catch (e) { if (e instanceof SyntaxError || e.code) return {}; throw e; }
}
function children(folder) {
  try { return fs.readdirSync(folder); }
  catch (e) { if (e.code === 'ENOENT') return []; throw e; }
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
    const saved = read(file, {version: 1, hosts: []});
    insist(saved && saved.version === 1 && Array.isArray(saved.hosts) && saved.hosts.every(hostOK), 'INVALID_MACHINES', 'Expected version 1 and SSH aliases in hosts');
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
    if (JSON.stringify(read(file, null)) !== JSON.stringify(saved)) {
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
  return {...config, machines: machines({localHost: config.host, legacyConfig: config}).hosts};
}
module.exports = {machines, withMachines};
