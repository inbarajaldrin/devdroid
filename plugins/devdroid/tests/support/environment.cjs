require('../../../../test-support/home.cjs');
const fs = require('node:fs');
const path = require('node:path');
const net = require('node:net');

// Release/update tests use only their own CLI fixtures and injected GitHub responses.
// Other plugins retain their native tools and disposable browser integrations.
if (!process.env.DEVDROID_CORE_TESTS) {
  process.env.DEVDROID_CORE_TESTS = '1';
  for (const key of ['GH_TOKEN', 'GITHUB_TOKEN', 'GH_CONFIG_DIR', 'DEVDROID_UPDATE_SOURCE', 'DEVDROID_UPDATE_CHANNEL', 'DEVDROID_UPDATE_REF', 'DEVDROID_NO_UPDATE_CHECK']) delete process.env[key];
  const bin = path.join(process.env.DEVDROID_TEST_ROOT, 'core-fixture-bin');
  fs.mkdirSync(bin, {recursive:true, mode:0o700});
  for (const name of ['claude', 'codex', 'gh', 'systemctl', 'launchctl', 'ssh', 'npm', 'curl', 'wget', 'osascript', 'open', 'xdg-open']) {
    fs.writeFileSync(path.join(bin, name), '#!/bin/sh\necho "No core fixture for ' + name + '" >&2\nexit 99\n', {mode:0o700});
  }
  const quote = value => "'" + value.replaceAll("'", "'\\''") + "'";
  fs.writeFileSync(path.join(bin, 'node'), '#!/bin/sh\nexec ' + quote(process.execPath) + ' "$@"\n', {mode:0o700});
  process.env.PATH = bin + path.delimiter + (process.env.PATH || '');
}
const preload = '--require=' + JSON.stringify(__filename);
if (!(process.env.NODE_OPTIONS || '').includes(preload)) process.env.NODE_OPTIONS = [process.env.NODE_OPTIONS, preload].filter(Boolean).join(' ');
globalThis.fetch = async () => {
  process.exitCode = 1;
  throw new Error('Core tests must inject a GitHub response');
};
const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function(...args) {
  const normalized = Array.isArray(args[0]) ? args[0] : args;
  const options = normalized[0];
  const host = typeof options === 'object' ? options.host || options.hostname : typeof normalized[1] === 'string' ? normalized[1] : undefined;
  if (host && !['localhost', '127.0.0.1', '::1', '[::1]'].includes(host)) {
    process.exitCode = 1;
    throw new Error('External network is forbidden in core tests: ' + host);
  }
  return Reflect.apply(connect, this, args);
};
