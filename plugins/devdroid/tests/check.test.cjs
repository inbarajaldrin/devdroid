require('../../../test-support/home.cjs');
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const os=require('node:os');
const repo='example/market';
const release=(version,extra={})=>({tag_name:'v'+version,body:'Notes for '+version,draft:false,prerelease:version.includes('-'),...extra});
function fixture(t){const root=fs.mkdtempSync(path.join(os.tmpdir(),'devdroid-check-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));return root;}
test('version check: newer, same and older versions; cache suppresses repeat requests',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs');
  for(const latest of ['1.1.0','1.0.0','0.9.0']){const cache=fixture(t);let calls=0;const options={installed:'1.0.0',repo,cache,now:1000,settings:{channel:'stable'},fetcher:async(url,options)=>{calls++;assert.equal(url,'https://api.github.com/repos/example/market/releases/latest');assert.ok(options.signal);assert.equal(options.headers.Authorization,undefined);return {ok:true,json:async()=>release(latest)};}};
    const result=await checkUpdate(options);assert.equal(result.update_available,latest==='1.1.0');assert.equal(result.latest,latest);await checkUpdate(options);assert.equal(calls,1);
  }
});
test('version check: error and offline are silent, cached, and never reuse an old notice',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs');
  for(const fetcher of [async()=>{throw Error('offline');},async()=>({ok:false,status:500})]){
    const cache=fixture(t);const base={installed:'1.0.0',repo,cache,settings:{channel:'stable'}};
    await checkUpdate({...base,now:1,fetcher:async()=>({ok:true,json:async()=>release('1.1.0')})});
    const result=await checkUpdate({...base,now:86400002,fetcher});assert.equal(result,null);
    let calls=0;assert.equal(await checkUpdate({...base,now:86400003,fetcher:async()=>{calls++;throw Error();}}),null);assert.equal(calls,0);
  }
});
test('version check: disabled by setting or environment makes no request and creates no cache',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs');
  for(const options of [{settings:{checkUpdates:false}},{env:{DEVDROID_NO_UPDATE_CHECK:'1'}}]){const root=fixture(t),cache=path.join(root,'cache');assert.equal(await checkUpdate({installed:'1.0.0',repo,cache,fetcher:()=>{throw Error('must not call');},...options}),null);assert.equal(fs.existsSync(cache),false);}
});
test('stable ignores pre-releases; opt-in selects highest semver, not API ordering',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs');const releases=[release('1.0.1-test.2'),release('1.0.1-test.10'),release('9.0.0',{draft:true}),release('1.0.0')];
  const stable=await checkUpdate({installed:'1.0.0',repo,cache:fixture(t),settings:{channel:'stable'},fetcher:async()=>({ok:true,json:async()=>release('1.0.1-test.10')})});assert.equal(stable,null);
  const preview=await checkUpdate({installed:'1.0.0',repo,cache:fixture(t),settings:{channel:'prerelease'},fetcher:async url=>{assert.match(url,/releases\?per_page=100$/);return {ok:true,json:async()=>releases};}});assert.equal(preview.latest,'1.0.1-test.10');assert.equal(preview.update_available,true);
});
test('branch/tag channel reads manifest and changelog at the selected ref and isolates its cache',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs');const cache=fixture(t);let urls=[];
  const result=await checkUpdate({installed:'1.0.0',repo,cache,settings:{channel:'prerelease',ref:'release/test'},fetcher:async url=>{urls.push(url);return {ok:true,json:async()=>({content:Buffer.from(url.includes('CHANGELOG')?'# Changelog\n\n## 1.1.0-test.1\n\nTry it.':'{"version":"1.1.0-test.1"}').toString('base64')})};}});
  assert.equal(result.latest,'1.1.0-test.1');assert.match(urls[0],/ref=release%2Ftest/);assert.equal(urls.length,2);
  let called=0;await checkUpdate({installed:'1.0.0',repo,cache,settings:{channel:'stable'},fetcher:async()=>{called++;return {ok:true,json:async()=>release('1.0.0')};}});assert.equal(called,1);
});
test('semver precedence handles prerelease ordering, stable versions and build metadata',async()=>{const {compare}=await import('../scripts/common.mjs');assert.equal(compare('1.0.0+one','1.0.0+two'),0);assert.ok(compare('1.0.0','1.0.0-test.10')>0);assert.ok(compare('1.0.0-test.10','1.0.0-test.2')>0);assert.throws(()=>compare('broken','1.0.0'));});
