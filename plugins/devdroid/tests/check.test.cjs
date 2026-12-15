require('./support/environment.cjs');
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');const os=require('node:os');
const repo='example/market';
const release=(version,extra={})=>({tag_name:'v'+version,body:'Notes for '+version,draft:false,prerelease:version.split('+')[0].includes('-'),...extra});
function fixture(t){const root=fs.mkdtempSync(path.join(os.tmpdir(),'devdroid-check-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));return root;}
test('version check: newer, same and older versions; cache suppresses repeat requests',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs');
  for(const latest of ['1.1.0','1.0.0','0.9.0','1.1.0+build-one','1.0.0+build-one']){const cache=fixture(t);let calls=0;const options={installed:'1.0.0',repo,cache,now:1000,settings:{channel:'stable'},fetcher:async(url,options)=>{calls++;assert.equal(url,'https://api.github.com/repos/example/market/releases/latest');assert.ok(options.signal);assert.equal(options.headers.Authorization,undefined);return {ok:true,json:async()=>release(latest)};}};
    const result=await checkUpdate(options);assert.equal(result.update_available,latest.startsWith('1.1.0'));assert.equal(result.latest,latest);await checkUpdate(options);assert.equal(calls,1);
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
test('source override uses a private repository and token in a header only, never cache',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs'),{settings}=await import('../scripts/common.mjs');const cache=fixture(t),token='secret-fixture-token';
  const env={...process.env,GH_TOKEN:token,DEVDROID_UPDATE_SOURCE:'example/private-trial',DEVDROID_UPDATE_CHANNEL:'prerelease'};
  assert.equal(settings(env).source,'example/private-trial');assert.equal(settings(env).channel,'prerelease');
  const result=await checkUpdate({installed:'1.0.0',repo,cache,env,settings:settings(env),fetcher:async(url,options)=>{assert.match(url,/repos\/example\/private-trial\/releases/);assert.equal(options.headers.Authorization,'Bearer '+token);assert.ok(!url.includes(token));return {ok:true,json:async()=>[release('1.0.1-test.1')]};}});
  assert.equal(result.latest,'1.0.1-test.1');assert.ok(!JSON.stringify(result).includes(token));assert.ok(!fs.readFileSync(path.join(cache,'update.json'),'utf8').includes(token));
});
test('private repository uses gh login when available; missing authentication is silent',async t=>{
  const {checkUpdate}=await import('../scripts/check.mjs');
  for(const authenticated of [true,false]){
    const root=fixture(t),bin=path.join(root,'bin');fs.mkdirSync(bin);const calls=path.join(root,'argv.json');
    fs.writeFileSync(path.join(bin,'gh'),`#!${process.execPath}\nconst fs=require('node:fs');fs.writeFileSync(${JSON.stringify(calls)},JSON.stringify(process.argv.slice(2)));${authenticated?`console.log(JSON.stringify([${JSON.stringify(release('1.0.1-test.1'))}]))`:'console.error("not logged in");process.exit(1)'};\n`,{mode:0o700});
    const env={...process.env,PATH:bin};delete env.GH_TOKEN;delete env.GITHUB_TOKEN;
    const result=await checkUpdate({installed:'1.0.0',cache:path.join(root,'cache'),env,settings:{source:'example/private-trial',channel:'prerelease'},fetcher:async()=>({ok:false,status:404})});
    assert.equal(result?.latest||null,authenticated?'1.0.1-test.1':null);assert.ok(JSON.parse(fs.readFileSync(calls)).includes('repos/example/private-trial/releases?per_page=100'));
  }
});

test('a Codex-only install finds its marketplace source without Python',async t=>{
  const {marketplaceSource}=await import('../scripts/common.mjs');
  const root=fixture(t),bin=path.join(root,'bin'),codex=path.join(root,'.codex');fs.mkdirSync(bin);fs.mkdirSync(codex);
  // macOS's own python3 is 3.9, which has no TOML parser.
  fs.writeFileSync(path.join(bin,'python3'),'#!/bin/sh\necho "ModuleNotFoundError: No module named \'tomllib\'" >&2\nexit 1\n',{mode:0o700});
  fs.writeFileSync(path.join(codex,'config.toml'),'[plugins."devdroid@devdroid"]\nenabled = true\n\n[marketplaces.devdroid]\nsource_type = "git"\nsource = "https://github.com/example/market.git" # registered\nref = \'v1.0.0\'\n');
  assert.deepEqual(marketplaceSource({PATH:bin,HOME:root,CLAUDE_CONFIG_DIR:path.join(root,'.claude'),CODEX_HOME:codex}),{repo,ref:'v1.0.0'});
});

test('session start shows the saved notice only for this installed version and source',async t=>{
  const {savedNotice}=await import('../scripts/session-start.mjs');
  const cache=fixture(t),env={},config={source:repo,channel:'prerelease'};
  const save=(installed,update_available)=>fs.writeFileSync(path.join(cache,'update.json'),JSON.stringify({key:JSON.stringify([repo,'prerelease','',installed]),checkedAt:1,result:{installed,latest:'1.0.0',update_available}}));
  save('0.0.0-test.0',true);
  assert.equal(savedNotice({env,installed:'0.0.0-test.0',config,cache}),'devdroid v1.0.0 is available (you have v0.0.0-test.0). Run /devdroid:update');
  assert.equal(savedNotice({env:{CODEX_THREAD_ID:'fixture'},installed:'0.0.0-test.0',config,cache}),'devdroid v1.0.0 is available (you have v0.0.0-test.0). Run $devdroid:update');
  assert.equal(savedNotice({env,installed:'1.0.0',config,cache}),null);
  save('0.0.0-test.0',false);assert.equal(savedNotice({env,installed:'0.0.0-test.0',config,cache}),null);
  save('0.0.0-test.0',true);assert.equal(savedNotice({env:{DEVDROID_NO_UPDATE_CHECK:'1'},installed:'0.0.0-test.0',config,cache}),null);
});
