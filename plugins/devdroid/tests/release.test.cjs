require('../../../test-support/home.cjs');
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'devdroid-version-'));
  t.after(() => fs.rmSync(root, {recursive:true, force:true}));
  fs.mkdirSync(path.join(root,'.claude-plugin'));
  fs.writeFileSync(path.join(root,'.claude-plugin/marketplace.json'),JSON.stringify({plugins:[{name:'one',source:'./plugins/one'},{name:'two',source:'./plugins/two'}]}));
  fs.writeFileSync(path.join(root,'VERSION'),'1.0.0\n');
  for (const name of ['one','two']) for (const host of ['claude','codex']) {
    const dir=path.join(root,'plugins',name,`.${host}-plugin`);
    fs.mkdirSync(dir,{recursive:true});fs.writeFileSync(path.join(dir,'plugin.json'),JSON.stringify({name,version:'1.0.0',description:'keep me'}));
  }
  return root;
}
test('bump changes every manifest and preserves other fields, including prereleases',async t=>{
  const {bump,check}=await import('../../../tools/release.mjs');const root=fixture(t);
  bump(root,'1.1.0-test.1');assert.equal(check(root),'1.1.0-test.1');
  for(const name of ['one','two'])for(const host of ['claude','codex'])assert.deepEqual(JSON.parse(fs.readFileSync(path.join(root,'plugins',name,`.${host}-plugin/plugin.json`))),{name,version:'1.1.0-test.1',description:'keep me'});
});
test('invalid semver and missing manifests refuse before changing files',async t=>{
  const {bump}=await import('../../../tools/release.mjs');const root=fixture(t);
  for(const version of ['v1.0.0','01.0.0','1.0','1.0.0-test.01','1.0.0\n'])assert.throws(()=>bump(root,version));
  fs.unlinkSync(path.join(root,'plugins/two/.codex-plugin/plugin.json'));assert.throws(()=>bump(root,'1.1.0'));
  assert.equal(fs.readFileSync(path.join(root,'VERSION'),'utf8'),'1.0.0\n');
  assert.equal(JSON.parse(fs.readFileSync(path.join(root,'plugins/one/.claude-plugin/plugin.json'))).version,'1.0.0');
});
test('check fails on disagreement or a second Claude marketplace version',async t=>{
  const {check}=await import('../../../tools/release.mjs');const root=fixture(t);
  fs.writeFileSync(path.join(root,'plugins/two/.codex-plugin/plugin.json'),JSON.stringify({name:'two',version:'0.9.0'}));assert.throws(()=>check(root),/two/);
  const marketplace=path.join(root,'.claude-plugin/marketplace.json'),data=JSON.parse(fs.readFileSync(marketplace));data.plugins[0].version='1.0.0';fs.writeFileSync(marketplace,JSON.stringify(data));assert.throws(()=>check(root),/marketplace/);
});
test('repository versions agree and every plugin depends on core',async()=>{
  const {check}=await import('../../../tools/release.mjs');const root=path.resolve(__dirname,'../../..');assert.equal(check(root),fs.readFileSync(path.join(root,'VERSION'),'utf8').trim());
  const catalog=JSON.parse(fs.readFileSync(path.join(root,'.claude-plugin/marketplace.json')));
  for(const p of catalog.plugins)if(p.name!=='devdroid')assert.ok(JSON.parse(fs.readFileSync(path.join(root,p.source,'.claude-plugin/plugin.json'))).dependencies.includes('devdroid'));
});
test('release notes extract the requested entry exactly, excluding other releases',async t=>{
  const {releaseNotes}=await import('../../../tools/release.mjs'),root=fixture(t);
  fs.writeFileSync(path.join(root,'CHANGELOG.md'),'# Changelog\n\n## 1.1.0 — 2026-12-03\n\nNew behavior.\n\n## 1.0.0 — 2026-12-02\n\nFirst release.\n');
  assert.equal(releaseNotes(root,'1.1.0'),'New behavior.');assert.equal(releaseNotes(root,'1.0.0'),'First release.');assert.throws(()=>releaseNotes(root,'0.9.0'),/release notes/i);
});
