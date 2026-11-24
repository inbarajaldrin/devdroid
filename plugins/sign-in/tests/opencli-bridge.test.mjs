import './environment.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { ensureExtension, extensionContext, devtoolsPipe, extensionRefusal } from '../browser/opencli-bridge.mjs';

test('adopt the registered version without reloading a live extension', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'opencli-test-'));
  try {
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify({ version: '1.0.26' }));
    const calls = [];
    const send = async (method, params) => {
      calls.push([method, params]);
      return { extensions: [{ id: 'official', path: dir, enabled: true, version: '1.0.26' }] };
    };
    assert.equal(await ensureExtension(send, dir), 'official');
    assert.equal(calls.length, 1);
    const load = async (method, params) => method === 'Extensions.getExtensions'
      ? { extensions: [{ id: 'old', path: '/old-checkout', enabled: true, version: '1.0.22' }] }
      : (assert.deepEqual(params, { path: dir }), { id: 'official' });
    assert.equal(await ensureExtension(load, dir), 'official');
  } finally { fs.rmSync(dir, { recursive: true }); }
});

test('read context only from the configured extension, even with an old worker', async () => {
  const send = async (method, params, sessionId) => {
    if (method === 'Extensions.getExtensions') return { extensions: [
      { id: 'old', path: '/old-checkout', enabled: true },
      { id: 'official', path: '/official', enabled: true },
    ] };
    if (method === 'Target.getTargets') return { targetInfos: [
      { type: 'service_worker', url: 'chrome-extension://old/dist/background.js', targetId: 'old-worker' },
      { type: 'service_worker', url: 'chrome-extension://official/dist/background.js', targetId: 'new-worker' },
    ] };
    if (method === 'Target.attachToTarget') {
      assert.equal(params.targetId, 'new-worker');
      return { sessionId: 'worker-session' };
    }
    if (method === 'Target.detachFromTarget') return {};
    assert.equal(sessionId, 'worker-session');
    return { result: { value: { opencli_context_id_v1: 'new-context' } } };
  };
  assert.equal(await extensionContext(send, '/official'), 'new-context');
  assert.equal(await extensionContext(send, '/missing'), null);
});

// A stand-in browser that answers on fd 4 and exits the moment fd 3 reaches end-of-file, as Chrome does.
const FAKE_BROWSER = `const fs=require('fs');let buf='';const s=fs.createReadStream(null,{fd:3});
s.on('data',d=>{buf+=d;let i;while((i=buf.indexOf('\\0'))>=0){const m=JSON.parse(buf.slice(0,i));buf=buf.slice(i+1);
fs.writeSync(4,JSON.stringify(m.method==='Extensions.loadUnpacked'?{id:m.id,result:{id:'loaded:'+m.params.path}}:{id:m.id,error:{message:'Method not available'}})+'\\0');}});
s.on('end',()=>process.exit(3));setInterval(()=>{},1000);`;
test('the DevTools pipe loads the extension and outlives the launcher that opened it', async t => {
  const pipe = devtoolsPipe(), child = spawn(process.execPath, ['-e', FAKE_BROWSER], { stdio: ['ignore', 'ignore', 'inherit', ...pipe.stdio] });
  let exited = false; child.once('exit', () => { exited = true; }); t.after(() => { if (!exited) child.kill(); });
  assert.deepEqual(await pipe.send('Extensions.loadUnpacked', { path: '/ext' }, { exited: () => exited }), { id: 'loaded:/ext' });
  await assert.rejects(pipe.send('Extensions.uninstall', {}, { exited: () => exited }), /Method not available/);
  pipe.close();
  await new Promise(r => setTimeout(r, 400));
  assert.equal(exited, false, 'the browser keeps both pipe ends open after the launcher lets go');
});
test('a load that is never answered refuses and names the Chrome version', async () => {
  const pipe = devtoolsPipe();
  try { await assert.rejects(pipe.send('Extensions.loadUnpacked', { path: '/ext' }, { timeout: 200 }), /got no answer/); } finally { pipe.close(); }
  const e = extensionRefusal('Chrome/158.0.8127.88', 'Method not available');
  assert.equal(e.code, 'EXTENSION_LOAD_FAILED'); assert.match(e.message, /Chrome\/158\.0\.8127\.88.*updates itself/);
});
