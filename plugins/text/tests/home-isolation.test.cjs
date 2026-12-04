require('../../../test-support/home.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {spawnSync} = require('node:child_process');

test('plain suite entry points load home isolation before application code', () => {
  const root = path.resolve(__dirname, '../../..');
  for (const [dir, suffix, entrance] of [
    ['plugins/text/tests', '.cjs', "require('../../../test-support/home.cjs');"],
    ['plugins/sign-in/tests', '.test.mjs', "import './environment.mjs';"],
    ['plugins/career/tools', '.test.mjs', "import '../../../test-support/home.cjs';"],
  ]) for (const name of fs.readdirSync(path.join(root, dir)).filter(name => name.endsWith(suffix))) {
    const first = fs.readFileSync(path.join(root, dir, name), 'utf8').split('\n').find(line => line.trim() && !line.startsWith('//'));
    // A named import from the same isolation module loads it first just the same.
    assert.ok(first === entrance || entrance.startsWith("import '") && new RegExp('^import \\{[^}]+\\} from ' + entrance.slice(7).replace(/[.*+?^${}()|[\]\\/]/g, '\\$&') + '$').test(first), name + ': ' + first);
  }
  for (const key of ['HOME','CODEX_HOME','CLAUDE_CONFIG_DIR','TEXT_HOME','SIGN_IN_HOME','CAREER_HOME','CAPTURE_WINDOW_HOME','CAPTURE_WINDOW_SETTINGS','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME']) {
    assert.ok(process.env[key].startsWith(process.env.DEVDROID_TEST_ROOT), key);
  }
  assert.notEqual(os.homedir(), os.userInfo().homedir);
});

test('Node and Python children refuse real-home reads and writes even when the refusal is caught', () => {
  const forbidden = path.join(os.userInfo().homedir, '.devdroid', '__forbidden_test_probe__');
  for (const flags of ['r', 'w']) {
    const node = spawnSync(process.execPath, ['-e', `try { require('node:fs').openSync(${JSON.stringify(forbidden)}, ${JSON.stringify(flags)}) } catch {}`], {encoding:'utf8'});
    assert.equal(node.status, 1, node.stderr);
    assert.match(node.stderr, /Test attempted to access real user state/);
    const python = spawnSync('python3', ['-c', `try:\n open(${JSON.stringify(forbidden)}, ${JSON.stringify(flags)})\nexcept AssertionError:\n pass`], {encoding:'utf8'});
    assert.equal(python.status, 1, python.stderr);
    assert.match(python.stderr, /Test attempted to access real user state/);
  }
});

test('inherited user-state overrides are replaced before Node or Python application imports', () => {
  const env = {...process.env};
  delete env.DEVDROID_TEST_ROOT;
  const keys = ['HOME','CODEX_HOME','CLAUDE_CONFIG_DIR','TEXT_HOME','SIGN_IN_HOME','CAREER_HOME','CAPTURE_WINDOW_HOME','CAPTURE_WINDOW_SETTINGS'];
  for (const key of keys) env[key] = os.userInfo().homedir;
  const support = path.resolve(__dirname, '../../../test-support');
  env.PYTHONPATH = path.join(os.tmpdir(), 'ambient-untrusted-pythonpath') + path.delimiter + support;
  for (const [program, args] of [
    [process.execPath, ['-e', `console.log(JSON.stringify({homes:${JSON.stringify(keys)}.map(key=>process.env[key]),pythonpath:process.env.PYTHONPATH}))`]],
    ['python3', ['-c', `import isolated_home, os, json; print(json.dumps(dict(homes=[os.environ[key] for key in ${JSON.stringify(keys)}],pythonpath=os.environ['PYTHONPATH'])))`]],
  ]) {
    const child = spawnSync(program, args, {env, encoding:'utf8'});
    assert.equal(child.status, 0, child.stderr);
    const {homes, pythonpath} = JSON.parse(child.stdout);
    assert.ok(homes.every(home => home.startsWith(homes[0])), child.stdout);
    assert.notEqual(homes[0], os.userInfo().homedir);
    assert.equal(pythonpath, support);
  }
});

test('cached tree proofs detect a byte change even when file size and mtime are restored', () => {
  const child = spawnSync('python3', ['-c', `
import os, tempfile
from pathlib import Path
from snapshot import snapshot
with tempfile.TemporaryDirectory() as directory:
 root = Path(directory)
 file = root / 'fixture'
 file.write_bytes(b'before')
 before = snapshot(root)
 stamp = file.stat()
 file.write_bytes(b'after!')
 os.utime(file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
 after = snapshot(root, before)
 assert before['fixture']['sha256'] != after['fixture']['sha256']
 assert before['fixture']['mtime_ns'] == after['fixture']['mtime_ns']
`], {encoding:'utf8'});
  assert.equal(child.status, 0, child.stderr);
});

test('relative symlinks in disposable dependency installs resolve from the link directory', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'test-relative-link-'));
  try {
    fs.mkdirSync(path.join(root, 'bin'));fs.mkdirSync(path.join(root, 'fixture'));
    fs.writeFileSync(path.join(root, 'fixture', 'input'), 'fixture');
    fs.symlinkSync('../fixture/input', path.join(root, 'bin', 'node'));
    const child = spawnSync('python3', ['-c', `import os;os.symlink('../fixture/input', ${JSON.stringify(path.join(root, 'bin', 'python'))})`], {encoding:'utf8'});
    assert.equal(child.status, 0, child.stderr);
    for (const name of ['node','python']) assert.equal(fs.readFileSync(path.join(root, 'bin', name), 'utf8'), 'fixture');
  } finally { fs.rmSync(root, {recursive:true, force:true}); }
});
