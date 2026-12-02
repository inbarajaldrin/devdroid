require('../../../test-support/home.cjs');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const {execFileSync} = require('node:child_process');
const {machines} = require('../engine/lib/machines.cjs');
const {write} = require('../engine/lib/store.cjs');
const registry = path.resolve(__dirname, '../../session-tools/skills/ask/scripts');
function fixture(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'machines-fixture-'));
  t.after(() => fs.rmSync(home, {recursive:true, force:true}));
  return {home, root:path.join(home, '.devdroid')};
}
test('text imports all machine sources once and Python preserves its additions', t => {
  const {home, root} = fixture(t);
  write(path.join(root, 'machines.json'), {version:1, hosts:['existing']});
  write(path.join(root, 'text/config.json'), {host:'origin', machines:['origin', 'relay']});
  write(path.join(root, 'text/accounts/us/config.json'), {machines:['second']});
  write(path.join(root, 'move-session/session/record.json'), {host:'worker'});
  assert.deepEqual(machines({home, add:['new']}).hosts, ['existing', 'new', 'origin', 'relay', 'second', 'worker']);
  const code = 'import sys,json;sys.path.insert(0,sys.argv[1]);from session_registry import machines;print(json.dumps(machines(add=["python"])))';
  const saved = JSON.parse(execFileSync('python3', ['-c', code, registry], {encoding:'utf8', env:{...process.env, HOME:home}}));
  write(path.join(root, 'text/config.json'), {machines:['changed']});
  assert.deepEqual(machines({home}).hosts, [...saved.hosts]);
  assert.ok(saved.hosts.includes('python'));
  assert.ok(!saved.hosts.includes('changed'));
});
test('Python first migration is consumed by text without replacing aliases', t => {
  const {home, root} = fixture(t);
  write(path.join(root, 'text/config.json'), {host:'origin', machines:['origin', 'relay']});
  execFileSync('python3', ['-c', 'import sys;sys.path.insert(0,sys.argv[1]);from session_registry import machines;machines(add=["worker"])', registry], {env:{...process.env, HOME:home}});
  assert.deepEqual(machines({home, add:['new']}).hosts, ['new', 'origin', 'relay', 'worker']);
});
test('invalid neutral registries fail without dropping existing content', t => {
  const {home, root} = fixture(t), file = path.join(root, 'machines.json');
  write(file, {version:99, hosts:['keep']});
  const before = fs.readFileSync(file, 'utf8');
  assert.throws(() => machines({home, add:['new']}), {code:'INVALID_MACHINES'});
  assert.equal(fs.readFileSync(file, 'utf8'), before);
});
test('a readable-by-others registry is refused instead of enrolled or repaired', t => {
  const {home,root} = fixture(t), file = path.join(root,'machines.json');
  write(file,{version:1,hosts:['origin'],legacyImported:true});fs.chmodSync(file,0o644);
  assert.throws(()=>machines({home,add:['worker']}),{code:'OWNER_ONLY'});
  assert.equal(fs.statSync(file).mode & 0o777,0o644);
});
test('setup imports the old move writer files after a verified permission migration', t=>{
  const {home,root}=fixture(t),file=path.join(root,'move-session/session/record.json');
  write(file,{host:'old-worker'});fs.chmodSync(path.dirname(file),0o700);fs.chmodSync(file,0o644);
  const before=fs.readFileSync(file,'utf8');
  assert.deepEqual(machines({home,add:['new-worker']}).hosts,['new-worker','old-worker']);
  assert.equal(fs.statSync(file).mode & 0o777,0o600);
  assert.equal(fs.readFileSync(file,'utf8'),before);
});
for(const mode of [0o664,0o646])test(`legacy inventory rejects writable mode ${mode.toString(8)} without repair`,t=>{
  const {home,root}=fixture(t),file=path.join(root,'move-session/session/record.json');
  write(file,{host:'worker'});fs.chmodSync(file,mode);
  assert.throws(()=>machines({home,add:['new']}),{code:'OWNER_ONLY'});
  assert.equal(fs.statSync(file).mode & 0o777,mode);
});
test('legacy permission migration refuses symlinks and files owned by another user',t=>{
  const {home,root}=fixture(t),file=path.join(root,'move-session/session/record.json');
  write(file,{host:'worker'});fs.chmodSync(file,0o644);
  const uid=process.getuid();t.mock.method(process,'getuid',()=>uid+1);
  assert.throws(()=>machines({home}),{code:'OWNER_ONLY'});
  t.mock.restoreAll();
  assert.equal(fs.statSync(file).mode & 0o777,0o644);
  const backing=file+'.kept';fs.renameSync(file,backing);fs.symlinkSync(backing,file);
  assert.throws(()=>machines({home}),{code:'OWNER_ONLY'});
  assert.equal(fs.statSync(backing).mode & 0o777,0o644);
});
