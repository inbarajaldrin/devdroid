import './environment.mjs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import {once} from 'node:events';
import vm from 'node:vm';
import {HANDOFF} from '../browser/extension-reads.mjs';
import { ensureExtension, extensionContext, devtoolsPipe, extensionRefusal, personWindow, spareTab, selectTab } from '../browser/opencli-bridge.mjs';

test('adapter handoff transfers the same tab under the worker lease queue, refusing wrong profile, origin and collisions',async()=>{
  const key=(name,surface)=>surface+'\0'+encodeURIComponent(name),source={owned:true,session:'site:sample',surface:'adapter',preferredTabId:42,windowId:7};
  const leases=new Map([[key(source.session,'adapter'),source]]),events=[];
  const context={URL,currentContextId:'profile',automationSessions:leases,sessionOverrides:new Map(),IDLE_TIMEOUT_NONE:-1,getLeaseKey:key,
    withLeaseMutation:async work=>{events.push('lock');return work();},makeSession:(k,s)=>s,
    chrome:{tabs:{get:async id=>({id,url:'https://sample.invalid/model'})}},
    scheduleIdleAlarm:(k,v)=>events.push(['alarm',k,v]),resetWindowIdleTimer:k=>events.push(['reset',k]),persistRuntimeState:async()=>events.push('saved'),
  };
  vm.runInNewContext(HANDOFF,context);
  const transfer=context.devdroidHandoffAdapter,request={from:source.session,to:'download',contextId:'profile',origin:'https://sample.invalid'};
  assert.equal((await transfer({...request,contextId:'wrong'})).transferred,false);
  assert.equal((await transfer({...request,origin:'https://wrong.invalid'})).transferred,false);
  assert.equal(leases.get(key(source.session,'adapter')).preferredTabId,42);
  assert.equal((await transfer(request)).transferred,true);
  assert.equal(leases.has(key(source.session,'adapter')),false);
  assert.equal(leases.get(key('download','browser')).preferredTabId,42);
  assert.equal(events.at(-1),'saved');assert.ok(events.some(e=>Array.isArray(e)&&e[0]==='reset'));
  leases.set(key(source.session,'adapter'),source);
  assert.equal((await transfer(request)).transferred,false);
});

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

// The extension's worker, with OpenCLI's lease registry and just enough of chrome.tabs/windows to watch moves.
function worker({ tabs, leases, container }) {
  const log = [];
  let nextWindow = 100, nextTab = 900;
  const chrome = {
    storage: { session: { get: async key => ({ [key]: { leases, ownedContainers: { interactive: { windowId: container }, automation: { windowId: null } } } }) } },
    tabs: {
      get: async id => ({ ...tabs.find(t => t.id === id) }),
      query: async ({ windowId }) => tabs.filter(t => t.windowId === windowId),
      create: async p => { const t = { id: nextTab++, windowId: p.windowId, url: p.url }; tabs.push(t); log.push(['tab', { ...p }]); return t; },
      update: async (id, p) => { log.push(['activate', id, { ...p }]); return {}; },
    },
    windows: {
      create: async p => { const id = nextWindow++; tabs.find(t => t.id === p.tabId).windowId = id; log.push(['window', { ...p }]); return { id }; },
      get: async id => ({ id, state: 'normal', left: 10, top: 20, width: 800, height: 600 }),
      update: async (id, p) => { log.push(['focus', id, { ...p }]); return {}; },
    },
  };
  const send = async (method, params) => {
    if (method === 'Extensions.getExtensions') return { extensions: [{ id: 'official', path: '/official', enabled: true }] };
    if (method === 'Target.getTargets') return { targetInfos: [{ type: 'service_worker', targetId: 'w', url: 'chrome-extension://official/dist/background.js' }] };
    if (method === 'Target.attachToTarget') return { sessionId: 's' };
    if (method === 'Target.detachFromTarget') return {};
    if (method === 'Runtime.evaluate') return { result: { value: JSON.parse(JSON.stringify(await vm.runInNewContext(params.expression, { chrome }))) } };
    throw new Error(method);
  };
  return { send, log, tabs };
}
test('the person\'s sign-in tab gets its own window and comes forward; agents keep their window and leases', async () => {
  // Alone in OpenCLI's window: a blank tab stays behind so OpenCLI keeps that window and its other leases.
  let w = worker({ container: 1, tabs: [{ id: 10, windowId: 1 }], leases: { 'browser:login-work-1': { session: 'login-work-1', preferredTabId: 10 } } });
  assert.deepEqual(await personWindow(w.send, '/official', 'login-work-1'), { found: true, windowId: 100, ownWindow: true, moved: true, title: '', bounds: { left: 10, top: 20, width: 800, height: 600 } });
  assert.deepEqual(w.log.slice(0, 2), [['tab', { windowId: 1, url: 'about:blank', active: false }], ['window', { tabId: 10, focused: true }]]);
  assert.equal(w.tabs.filter(t => t.windowId === 1).length, 1);
  // Sharing a window with agent tabs: only the person's tab moves.
  w = worker({ container: 1, tabs: [{ id: 10, windowId: 1 }, { id: 11, windowId: 1 }], leases: { a: { session: 'task', preferredTabId: 11 }, b: { session: 'login-work-2', preferredTabId: 10 } } });
  assert.equal((await personWindow(w.send, '/official', 'login-work-2')).moved, true);
  assert.equal(w.tabs.find(t => t.id === 11).windowId, 1); assert.ok(!w.log.some(e => e[0] === 'tab'));
  // Already in a window of its own: brought forward where the person left it, never moved.
  w = worker({ container: 1, tabs: [{ id: 10, windowId: 7 }, { id: 11, windowId: 1 }], leases: { b: { session: 'login-work-3', preferredTabId: 10 } } });
  assert.deepEqual(await personWindow(w.send, '/official', 'login-work-3'), { found: true, windowId: 7, ownWindow: true, moved: false, title: '', bounds: { left: 10, top: 20, width: 800, height: 600 } });
  assert.deepEqual(w.log[0], ['focus', 7, { focused: true }]);
  assert.deepEqual(await personWindow(w.send, '/official', 'unknown-session'), { found: false });
});
test('a new agent session finds a background tab waiting, so no new active tab takes focus', async () => {
  let w = worker({ container: null, tabs: [], leases: {} });
  assert.deepEqual(await spareTab(w.send, '/official'), { spare: false }, 'OpenCLI opens its first window unfocused itself');
  w = worker({ container: 1, tabs: [{ id: 10, windowId: 1, url: 'https://site.invalid/' }], leases: { a: { session: 'task', preferredTabId: 10 } } });
  assert.deepEqual(await spareTab(w.send, '/official'), { spare: true, created: true });
  assert.deepEqual(w.log, [['tab', { windowId: 1, url: 'about:blank', active: false }]]);
  assert.deepEqual(await spareTab(w.send, '/official'), { spare: true, created: false }, 'one waiting tab is enough');
  // A blank tab that belongs to a session is not spare.
  w = worker({ container: 1, tabs: [{ id: 10, windowId: 1, url: 'about:blank' }], leases: { a: { session: 'task', preferredTabId: 10 } } });
  assert.equal((await spareTab(w.send, '/official')).created, true);
});
test('a task tab is made the visible tab of its window without focusing the window', async () => {
  const w = worker({ container: 1, tabs: [{ id: 10, windowId: 1 }], leases: { a: { session: 'task', preferredTabId: 10 } } });
  assert.deepEqual(await selectTab(w.send, '/official', 'task'), { selected: true });
  assert.deepEqual(w.log, [['activate', 10, { active: true }]]);
  assert.ok(!w.log.some(e => e[0] === 'focus' || e[0] === 'window'));
  assert.deepEqual(await selectTab(w.send, '/official', 'other'), { selected: false });
});

// A stand-in browser that answers on fd 4 and exits the moment fd 3 reaches end-of-file, as Chrome does.
const FAKE_BROWSER = `const fs=require('fs');let buf='';const s=fs.createReadStream(null,{fd:3});
s.on('data',d=>{buf+=d;let i;while((i=buf.indexOf('\\0'))>=0){const m=JSON.parse(buf.slice(0,i));buf=buf.slice(i+1);
fs.writeSync(4,JSON.stringify(m.method==='Extensions.loadUnpacked'?{id:m.id,result:{id:'loaded:'+m.params.path}}:{id:m.id,error:{message:'Method not available'}})+'\\0');}});
s.on('end',()=>process.exit(3));process.on('message',m=>process.send(m));setInterval(()=>{},1000);`;
test('the DevTools pipe loads the extension and outlives the launcher that opened it', async t => {
  const pipe = devtoolsPipe(), child = spawn(process.execPath, ['-e', FAKE_BROWSER], { stdio: ['ignore', 'ignore', 'inherit', ...pipe.stdio, 'ipc'] });
  let exited = false; child.once('exit', () => { exited = true; }); t.after(() => { if (!exited) child.kill(); });
  assert.deepEqual(await pipe.send('Extensions.loadUnpacked', { path: '/ext' }, { exited: () => exited }), { id: 'loaded:/ext' });
  await assert.rejects(pipe.send('Extensions.uninstall', {}, { exited: () => exited }), /Method not available/);
  pipe.close();
  const responsive=once(child,'message');child.send({probe:'after pipe close'});
  const [reply]=await responsive;assert.deepEqual(reply,{probe:'after pipe close'});
  assert.equal(exited, false, 'the browser keeps both pipe ends open after the launcher lets go');
});
test('a load that is never answered refuses and names the Chrome version', async () => {
  const pipe = devtoolsPipe();
  try { await assert.rejects(pipe.send('Extensions.loadUnpacked', { path: '/ext' }, { timeout: 200 }), /got no answer/); } finally { pipe.close(); }
  const e = extensionRefusal('Chrome/158.0.8127.88', 'Method not available');
  assert.equal(e.code, 'EXTENSION_LOAD_FAILED'); assert.match(e.message, /Chrome\/158\.0\.8127\.88.*updates itself/);
});
test('a running extension whose worker has an older version of the page-script change is reloaded from its folder', async t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'opencli-test-'));t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify({ version: '1.0.26' }));fs.mkdirSync(path.join(dir, 'dist'));
  fs.writeFileSync(path.join(dir, 'dist/background.js'), 'globalThis.devdroidReadsVersion = 2;\n');
  for (const [running, reloads] of [['1', true], ['2', false]]) {
    const calls = [];
    const send = async (method, params) => {
      calls.push(method);
      if (method === 'Extensions.getExtensions') return { extensions: [{ id: 'official', path: dir, enabled: true, version: '1.0.26' }] };
      if (method === 'Target.getTargets') return { targetInfos: [{ type: 'service_worker', targetId: 'w', url: 'chrome-extension://official/dist/background.js' }] };
      if (method === 'Target.attachToTarget') return { sessionId: 's' };
      if (method === 'Runtime.evaluate') return { result: { value: running } };
      if (method === 'Extensions.loadUnpacked') return { id: 'official' };
      return {};
    };
    assert.equal(await ensureExtension(send, dir), 'official');
    assert.equal(calls.includes('Extensions.loadUnpacked'), reloads, `worker at version ${running}`);
  }
});
test('a previous extension version from sign-in\'s own folder is retired when the pinned one loads', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'opencli-test-'));t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const now = path.join(root, '1.0.27');fs.mkdirSync(now);fs.writeFileSync(path.join(now, 'manifest.json'), JSON.stringify({ version: '1.0.27' }));
  const calls = [];
  const send = async (method, params) => { calls.push([method, params]);
    if (method === 'Extensions.getExtensions') return { extensions: [{ id: 'old', path: path.join(root, '1.0.26'), enabled: true, version: '1.0.26' }, { id: 'other', path: '/elsewhere/ext', enabled: true, version: '9' }] };
    if (method === 'Extensions.loadUnpacked') return { id: 'new' }; return {}; };
  assert.equal(await ensureExtension(send, now), 'new');
  assert.deepEqual(calls.filter(([m]) => m === 'Extensions.uninstall').map(([, p]) => p.id), ['old'], 'only sign-in\'s own older version, never another extension');
});
test('after a task closes, surplus blank tabs close: one spare stays, held tabs and pages are never touched', async () => {
  let expression;
  const send = async (method, params) => {
    if (method === 'Extensions.getExtensions') return { extensions: [{ id: 'x', path: '/e', enabled: true }] };
    if (method === 'Target.getTargets') return { targetInfos: [{ type: 'service_worker', targetId: 'w', url: 'chrome-extension://x/dist/background.js' }] };
    if (method === 'Target.attachToTarget') return { sessionId: 's' };
    if (method === 'Runtime.evaluate') { expression = params.expression; return { result: { value: { closed: 0 } } }; }
    return {};
  };
  await (await import('../browser/opencli-bridge.mjs')).pruneBlank(send, '/e');
  const tabs = [{ id: 1, windowId: 10, url: 'about:blank' }, { id: 2, windowId: 20, url: 'about:blank' }, { id: 3, windowId: 20, url: 'about:blank' }, { id: 4, windowId: 20, url: 'about:blank' }, { id: 5, windowId: 20, url: 'https://example.test/' }];
  let removed = [];
  const chrome = { storage: { session: { get: async () => ({ opencli_target_lease_registry_v2: { ownedContainers: { interactive: { windowId: 20 } }, leases: { a: { preferredTabId: 4 } } } }) } },
    tabs: { query: async () => tabs, remove: async ids => { removed = ids; } } };
  const result = await vm.runInNewContext(expression, { chrome });
  assert.deepEqual(removed.sort(), [1, 3]); assert.equal(result.closed, 2);
});
