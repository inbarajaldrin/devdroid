require('../../../test-support/home.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {spawnSync} = require('node:child_process');

function pythonEntrances(root) {
  return spawnSync('python3', ['-c', `
import ast
import os
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
ignored = {'.git', '.claude', '.scratchpad', '.venv', 'venv', 'node_modules', '__pycache__', 'build', 'dist'}
count = 0
for directory, dirs, names in os.walk(root):
    dirs[:] = [name for name in dirs if name not in ignored]
    for name in sorted(names):
        if not name.endswith('.py') or not (name.startswith(('test', 'smoke_')) or name.endswith('_test.py') or name == 'conftest.py'):
            continue
        file = Path(directory) / name
        body = ast.parse(file.read_text(), filename=str(file)).body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body = body[1:]
        while body and isinstance(body[0], ast.ImportFrom) and body[0].module == '__future__':
            body = body[1:]
        entrances = [ast.parse(source).body[0] for source in (
            'import environment',
            'if __package__:\\n    from . import environment\\nelse:\\n    import environment',
        )]
        assert body and any(ast.dump(body[0]) == ast.dump(entrance) for entrance in entrances), str(file.relative_to(root)) + ': first import must load environment'
        bootstrap = file.parent / 'environment.py'
        depth = len(file.parent.relative_to(root).parts)
        expected = ast.parse("from pathlib import Path\\nimport sys\\nsys.path.insert(0, str(Path(__file__).resolve().parents[%d] / 'test-support'))\\nimport isolated_home" % depth)
        actual = ast.parse(bootstrap.read_text(), filename=str(bootstrap))
        if actual.body and isinstance(actual.body[0], ast.Expr) and isinstance(actual.body[0].value, ast.Constant) and isinstance(actual.body[0].value.value, str):
            actual.body = actual.body[1:]
        assert ast.dump(actual) == ast.dump(expected), str(bootstrap.relative_to(root)) + ': must load isolated_home from this checkout before other code'
        count += 1
assert count, 'no Python test modules found'
print(count)
`, root], {encoding:'utf8'});
}

test('every Python test entry point loads the shared home guard first', () => {
  const result = pythonEntrances(path.resolve(__dirname, '../../..'));
  assert.equal(result.status, 0, result.stderr);
  assert.ok(Number(result.stdout.trim()) > 0);
});

test('Python entrance check rejects missing, late and misleading imports and broken bootstraps', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'python-entrances-'));
  try {
    const tests = path.join(root, 'suite', 'tests');
    fs.mkdirSync(tests, {recursive:true});
    const bootstrap = "from pathlib import Path\nimport sys\nsys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'test-support'))\nimport isolated_home\n";
    fs.writeFileSync(path.join(tests, 'environment.py'), bootstrap);
    for (const [source, valid] of [
      ['"""A test module."""\nfrom __future__ import annotations\nimport environment\nimport os\n', true],
      ['if __package__:\n    from . import environment\nelse:\n    import environment\nimport os\n', true],
      ['import os\n', false],
      ['import os\nimport environment\n', false],
      ['"import environment"\nimport os\n', false],
      ['print("too late")\nimport environment\n', false],
    ]) {
      fs.writeFileSync(path.join(tests, 'test_new.py'), source);
      const result = pythonEntrances(root);
      assert.equal(result.status, valid ? 0 : 1, result.stderr);
    }
    fs.writeFileSync(path.join(tests, 'test_new.py'), 'import environment\n');
    fs.writeFileSync(path.join(tests, 'environment.py'), bootstrap.replace('parents[2]', 'parents[0]'));
    assert.equal(pythonEntrances(root).status, 1);
    fs.unlinkSync(path.join(tests, 'environment.py'));
    assert.equal(pythonEntrances(root).status, 1);
  } finally { fs.rmSync(root, {recursive:true, force:true}); }
});

test('all Python suite bootstraps share one canonical home in fresh and inherited processes', () => {
  const root = path.resolve(__dirname, '../../..');
  const script = `
import importlib
import os
from pathlib import Path
import runpy
import subprocess
import sys

root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'test-support'))
import isolated_home
home = Path.home()
owner = isolated_home._scratch
assert home == home.resolve(), (home, home.resolve())
assert home == isolated_home.HOME == Path(os.environ['HOME'])
assert Path(os.environ['DEVDROID_TEST_ROOT']) == Path(os.environ['DEVDROID_TEST_ROOT']).resolve()
bootstraps = sorted(root.glob('plugins/**/environment.py'))
assert bootstraps
for bootstrap in bootstraps:
    runpy.run_path(str(bootstrap))
    assert importlib.import_module('isolated_home') is isolated_home
    assert isolated_home._scratch is owner
    assert Path.home() == home == isolated_home.HOME == Path(os.environ['HOME'])
child = subprocess.run([sys.executable, '-c', 'import isolated_home, os; from pathlib import Path; assert isolated_home.HOME == Path.home() == Path(os.environ["HOME"]); print(Path.home())'], capture_output=True, text=True)
assert child.returncode == 0, child.stderr
assert child.stdout.strip() == str(home), child.stdout
`;
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'python-canonical-home-'));
  const alias = path.join(directory, 'alias');
  fs.symlinkSync(fs.realpathSync(directory), alias, 'dir');
  try {
    const nodeScript = "const result = require('node:child_process').spawnSync('python3', ['-c', process.argv[1], process.argv[2]], {stdio:'inherit'}); process.exitCode = result.status ?? 1;";
    for (const [program, args, inherited] of [
      ['python3', ['-c', script, root], false],
      [process.execPath, ['-e', nodeScript, script, root], false],
      ['python3', ['-c', script, root], true],
    ]) {
      const env = {...process.env, TMPDIR:alias};
      if (!inherited) delete env.DEVDROID_TEST_ROOT;
      const result = spawnSync(program, args, {env, encoding:'utf8'});
      assert.equal(result.status, 0, result.stderr);
    }
  } finally { fs.rmSync(directory, {recursive:true, force:true}); }
});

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
