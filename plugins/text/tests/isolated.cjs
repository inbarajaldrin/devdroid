// Opt-in preload: NODE_OPTIONS="--require=/absolute/path/tests/isolated.cjs".
// Socket integration cases are skipped when the caller forbids opening sockets.
const net = require('node:net');
const forbidden = () => { throw new Error('Real sockets are forbidden in this test run'); };
net.Server.prototype.listen = forbidden;
net.Socket.prototype.connect = forbidden;
const test = require('node:test');
const original = test.test;
function isolated(name, options, callback) {
  if (typeof options === 'function') { callback = options; options = {}; }
  options ||= {};
  const source = String(callback), stack = new Error().stack;
  const usesSocket = /\b(?:createServer|claudeServer|server)\s*\(/.test(source) || /notice-accounts\.test\.cjs/.test(stack) || name === 'the adapter retains an existing observed stream for mid-turn input after restart';
  return original(name, usesSocket ? {...options, skip:'Sockets forbidden by this run'} : options, callback);
}
test.test = isolated;

const cp = require('node:child_process'), path = require('node:path'), os = require('node:os'), fs = require('node:fs');
for (const name of ['spawn', 'spawnSync', 'execFile', 'execFileSync']) {
  const call = cp[name];
  function guarded(command, ...args) {
    const program = path.basename(command);
    if (['ssh','claude','codex','tailscale','launchctl','systemctl'].includes(program)) {
      const options = args.findLast(arg => arg && typeof arg === 'object' && !Array.isArray(arg) && !Buffer.isBuffer(arg)) || {};
      const env = options.env || process.env;
      const candidates = command.includes(path.sep) ? [path.resolve(command)] : (env.PATH || '').split(path.delimiter).map(dir => path.join(dir, command));
      const executable = candidates.find(file => { try { fs.accessSync(file, fs.constants.X_OK); return true; } catch { return false; } });
      const relative = executable && path.relative(fs.realpathSync(os.tmpdir()), fs.realpathSync(executable));
      if (!executable || relative.startsWith('..') || path.isAbsolute(relative)) throw new Error(`Real ${program} is forbidden; supply a fixture CLI`);
    }
    return call(command, ...args);
  }
  Object.assign(guarded, call);
  for (const symbol of Object.getOwnPropertySymbols(call)) guarded[symbol] = call[symbol];
  cp[name] = guarded;
}
