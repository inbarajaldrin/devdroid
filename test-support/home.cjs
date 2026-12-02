// Load before application imports. Plain test commands get a disposable user identity.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {fileURLToPath} = require('node:url');
const {syncBuiltinESMExports} = require('node:module');
const net = require('node:net');

const realHome = fs.realpathSync(os.userInfo().homedir);
const workspace = fs.realpathSync(path.resolve(__dirname, '..'));
const ownsHome = !process.env.DEVDROID_TEST_ROOT;
const scratch = process.env.DEVDROID_TEST_ROOT || fs.mkdtempSync(path.join(os.tmpdir(), 'devdroid-tests-'));
const homes = {
  HOME: scratch, USERPROFILE: scratch,
  CODEX_HOME: path.join(scratch, '.codex'), CLAUDE_CONFIG_DIR: path.join(scratch, '.claude'),
  XDG_CONFIG_HOME: path.join(scratch, '.config'), XDG_CACHE_HOME: path.join(scratch, '.cache'),
  XDG_DATA_HOME: path.join(scratch, '.local/share'), XDG_STATE_HOME: path.join(scratch, '.local/state'),
  TEXT_HOME: path.join(scratch, '.devdroid/text'), SIGN_IN_HOME: path.join(scratch, '.devdroid/browser'),
  CAREER_HOME: path.join(scratch, '.devdroid/career'), CAPTURE_WINDOW_HOME: path.join(scratch, '.devdroid/capture-window'),
};
if (ownsHome) {
  for (const dir of Object.values(homes)) fs.mkdirSync(dir, {recursive: true, mode: 0o700});
  Object.assign(process.env, homes, {CAPTURE_WINDOW_SETTINGS: path.join(homes.CAPTURE_WINDOW_HOME, 'settings.json'), DEVDROID_TEST_ROOT: scratch});
  for (const key of ['ASK_SCRIPT', 'SIGN_IN_SCRIPT', 'TEXT_SCRIPT', 'CLAUDE_PLUGIN_ROOT', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'GH_TOKEN', 'GITHUB_TOKEN', 'GH_CONFIG_DIR', 'DEVDROID_UPDATE_SOURCE', 'DEVDROID_UPDATE_CHANNEL', 'DEVDROID_UPDATE_REF', 'DEVDROID_NO_UPDATE_CHECK']) delete process.env[key];
}
const preload = '--require=' + JSON.stringify(__filename);
if (!(process.env.NODE_OPTIONS || '').includes(preload)) process.env.NODE_OPTIONS = [process.env.NODE_OPTIONS, preload].filter(Boolean).join(' ');
process.env.PYTHONPATH = ownsHome ? __dirname : [__dirname, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter);

// A missed adapter reaches a refusing fixture, never an installed agent, service or
// package manager. Tests put their own executable fixtures ahead of these defaults.
if (!process.env.DEVDROID_TEST_BIN) {
  const bin = path.join(scratch, 'fixture-bin');
  fs.mkdirSync(bin, {recursive: true, mode: 0o700});
  for (const name of ['claude', 'codex', 'gh', 'systemctl', 'launchctl', 'ssh', 'npm', 'curl', 'wget', 'osascript', 'open', 'xdg-open']) {
    fs.writeFileSync(path.join(bin, name), '#!/bin/sh\necho "No fixture for ' + name + '" >&2\nexit 99\n', {mode: 0o700});
  }
  fs.writeFileSync(path.join(bin, 'node'), '#!/bin/sh\nexec ' + "'" + process.execPath.replaceAll("'", "'\\''") + "'" + ' "$@"\n', {mode: 0o700});
  process.env.DEVDROID_TEST_BIN = bin;
  process.env.PATH = bin + path.delimiter + (process.env.PATH || '');
}
const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function(...args) {
  const normalized = Array.isArray(args[0]) ? args[0] : args;
  const options = normalized[0];
  const host = typeof options === 'object' ? options.host || options.hostname : typeof normalized[1] === 'string' ? normalized[1] : undefined;
  if (host && !['localhost', '127.0.0.1', '::1', '[::1]'].includes(host)) {
    process.exitCode = 1;
    throw new Error('External network is forbidden in tests: ' + host);
  }
  return Reflect.apply(connect, this, args);
};

const realpath = fs.realpathSync.native || fs.realpathSync;
function canonical(file) {
  let parent = path.resolve(file), tail = [];
  while (true) {
    try { return path.join(realpath(parent), ...tail); }
    catch (error) {
      if (!['ENOENT', 'ENOTDIR'].includes(error.code)) throw error;
      tail.unshift(path.basename(parent));
      const next = path.dirname(parent);
      if (next === parent) return path.resolve(file);
      parent = next;
    }
  }
}
const inside = (file, root) => file === root || file.startsWith(root + path.sep);
// The pinned Baileys package and its sibling dependencies are explicit read-only test inputs.
const baileys = process.env.TEXT_BAILEYS_PACKAGE;
const dependencyRoot = baileys && canonical(path.dirname(baileys));
function check(file, write = false) {
  if (typeof file === 'number' || file == null) return;
  if (file instanceof URL) file = fileURLToPath(file);
  if (Buffer.isBuffer(file)) file = file.toString();
  if (typeof file !== 'string') return;
  const resolved = canonical(file);
  if (inside(resolved, realHome) && !inside(resolved, workspace) && !inside(resolved, scratch) && !(!write && dependencyRoot && inside(resolved, dependencyRoot))) {
    const error = new Error('Test attempted to access real user state: ' + resolved);
    error.code = 'TEST_REAL_HOME';
    // A caught refusal must still fail the run.
    process.exitCode = 1;
    process.stderr.write(error.message + '\n');
    throw error;
  }
}
const writing = flags => typeof flags === 'number' ? !!(flags & (fs.constants.O_WRONLY | fs.constants.O_RDWR | fs.constants.O_CREAT | fs.constants.O_TRUNC | fs.constants.O_APPEND)) : /[wa+]/.test(flags || 'r');
for (const target of [fs, fs.promises]) {
  for (const name of ['readFile', 'readdir', 'stat', 'lstat', 'access', 'readlink', 'realpath', 'opendir', 'exists', 'createReadStream', 'writeFile', 'appendFile', 'mkdir', 'mkdtemp', 'rm', 'rmdir', 'unlink', 'chmod', 'chown', 'utimes', 'truncate', 'createWriteStream', 'open', 'copyFile', 'cp', 'rename', 'link', 'symlink']) {
    for (const method of [name, name + 'Sync']) {
      const original = target[method];
      if (typeof original !== 'function') continue;
      target[method] = Object.assign(function(...args) {
        const write = ['writeFile', 'appendFile', 'mkdir', 'mkdtemp', 'rm', 'rmdir', 'unlink', 'chmod', 'chown', 'utimes', 'truncate', 'createWriteStream', 'rename', 'link', 'symlink'].includes(name) || name === 'open' && writing(args[1]);
        // Relative symlink targets are relative to the link's directory, not cwd.
        check(name === 'symlink' ? path.resolve(path.dirname(args[1].toString()), args[0].toString()) : args[0], name === 'symlink' ? false : write);
        if (['copyFile', 'cp', 'rename', 'link', 'symlink'].includes(name)) check(args[1], true);
        return Reflect.apply(original, this, args);
      }, original);
    }
  }
}
syncBuiltinESMExports();
if (ownsHome) process.once('exit', () => fs.rmSync(scratch, {recursive: true, force: true}));
