// Local extension management only; never attaches to or changes a website tab.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';
import {StringDecoder} from 'node:string_decoder';
import { execFileSync } from 'node:child_process';
import { Refusal } from '../lib/core.mjs';
import { readsVersion } from './extension-reads.mjs';
import {transportVersion} from './private-opencli.mjs';
import {socketPath} from './private-cdp.mjs';

// Google Chrome 137+ ignores --load-extension; it loads an unpacked extension only through
// Extensions.loadUnpacked on a DevTools pipe (--remote-debugging-pipe --enable-unsafe-extension-debugging).
// Chrome reads commands on fd 3 and writes replies on fd 4, and quits when either pipe closes. The browser
// outlives its launcher, so both are named pipes that Chrome itself holds open for reading and writing:
// they never reach end-of-file. A private control process keeps reading them for the browser's lifetime.
export function devtoolsPipe({ dir = os.tmpdir() } = {}) {
  const tmp = fs.mkdtempSync(path.join(dir, 'sign-in-pipe-')), handles = [];
  try {
    const into = path.join(tmp, 'in'), out = path.join(tmp, 'out');
    execFileSync('mkfifo', ['-m', '600', into, out]);
    handles.push(fs.openSync(into, 'r+'), fs.openSync(out, 'r+'), fs.openSync(out, fs.constants.O_RDONLY | fs.constants.O_NONBLOCK));
  } catch (e) { for (const fd of handles) fs.closeSync(fd); fs.rmSync(tmp, { recursive: true, force: true }); throw e; }
  const [chromeIn, chromeOut, reader] = handles;
  let id = 0, pending = '', closed = false;
  return {
    paths: [path.join(tmp, 'in'), path.join(tmp, 'out')],
    stdio: [chromeIn, chromeOut],
    async send(method, params = {}, { timeout = 30000, exited = () => false, sessionId } = {}) {
      const requestId = ++id;
      fs.writeSync(chromeIn, JSON.stringify({ id: requestId, method, params, ...(sessionId?{sessionId}:{}) }) + '\0');
      const end = Date.now() + timeout, chunk = Buffer.alloc(65536);
      while (true) {
        let n = 0;
        try { n = fs.readSync(reader, chunk, 0, chunk.length, null); } catch (e) { if (e.code !== 'EAGAIN') throw e; }
        pending += chunk.subarray(0, n).toString('utf8');
        let at;
        while ((at = pending.indexOf('\0')) >= 0) {
          const message = JSON.parse(pending.slice(0, at)); pending = pending.slice(at + 1);
          if (message.id !== requestId) continue;
          if (message.error) throw new Error(message.error.message || 'DevTools refused ' + method);
          return message.result;
        }
        if (n) continue;
        if (exited()) throw new Error('Chrome exited');
        if (Date.now() >= end) throw new Error(`${method} got no answer`);
        await new Promise(r => setTimeout(r, 50));
      }
    },
    close() { if (closed) return; closed = true; for (const fd of handles) fs.closeSync(fd); fs.rmSync(tmp, { recursive: true, force: true }); },
  };
}
// Chrome updates itself, so a changed extension rule shows up here first; the message says so.
export function extensionRefusal(browser, why) {
  return new Refusal('EXTENSION_LOAD_FAILED', `${browser || 'Google Chrome'} did not load the OpenCLI extension (${String(why).slice(0, 200)}). Chrome updates itself; a newer Chrome may have changed how unpacked extensions load. No site was opened. Check for a sign-in update`);
}

// work(send, on, {closed}): send(method, params, sessionId) answers one command; on(method, listener) hears events,
// each with its params and the session it came from.
export async function browserCDP(port, work, { timeout = 5000, deadline = Infinity } = {}) {
  const socket = net.connect(typeof port==='string'?port:socketPath(port));
  const pending = new Map(), listeners = new Map();
  let id = 0, markClosed;
  const closed=new Promise(resolve=>{markClosed=resolve;});
  socket.on('close',()=>{for(const request of pending.values()){clearTimeout(request.timer);request.reject(new Error('CDP connection closed'));}pending.clear();markClosed();});
  try {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('CDP connection timed out')), 5000);
      socket.once('connect', () => { clearTimeout(timer); resolve(); });
      socket.on('error', () => { clearTimeout(timer); reject(new Error('Private CDP connection failed; restart this login browser through sign-in')); });
    });
    let input='';const decoder=new StringDecoder('utf8');
    const receive = message => {
      if (message.method) { for (const listener of listeners.get(message.method) || []) listener(message.params, message.sessionId); return; }
      const request = pending.get(message.id);
      if (!request) return;
      pending.delete(message.id);
      clearTimeout(request.timer);
      if (message.error) request.reject(Object.assign(new Error(message.error.message),{code:message.error.code||'CDP_REFUSED'}));
      else request.resolve(message.result);
    };
    socket.on('data',chunk=>{input+=decoder.write(chunk);let at;while((at=input.indexOf('\n'))>=0){const line=input.slice(0,at);input=input.slice(at+1);receive(JSON.parse(line));}});
    return await work((method, params = {}, sessionId) => new Promise((resolve, reject) => {
      if(Date.now()>=deadline){reject(new Error('CDP maintenance deadline exceeded'));return;}
      const requestId = ++id;
      const timer = setTimeout(() => {
        pending.delete(requestId);
        reject(new Error(`CDP ${method} timed out`));
      }, Math.min(timeout,deadline-Date.now()));
      pending.set(requestId, { resolve, reject, timer });
      socket.write(JSON.stringify({ id: requestId, method, params, ...(sessionId ? { sessionId } : {}) })+'\n');
    }), (method, listener) => { listeners.set(method, [...(listeners.get(method) || []), listener]); }, {closed});
  } finally {
    for (const request of pending.values()) {
      clearTimeout(request.timer);
      request.reject(new Error('CDP connection closed'));
    }
    socket.destroy();
  }
}

export async function ensureExtension(send, extensionPath, browser) {
  const manifest = JSON.parse(fs.readFileSync(`${extensionPath}/manifest.json`, 'utf8'));
  let extensions;
  try { ({ extensions } = await send('Extensions.getExtensions')); } catch (e) { throw extensionRefusal(browser, e.message); }
  // A version sign-in used before (a sibling folder of this one) is retired, so only the pinned extension runs.
  for (const old of extensions.filter(e => e.path !== extensionPath && path.dirname(e.path) === path.dirname(extensionPath))) {
    try { await send('Extensions.uninstall', { id: old.id }); } catch { /* a browser that cannot uninstall keeps it disabled at worst */ }
  }
  const current = extensions.find(e => e.path === extensionPath && e.enabled && e.version === manifest.version);
  // Chrome keeps running an unpacked extension's cached worker when its files change under the same version.
  // Loading the folder again is Chrome's own reload: the worker comes back with the files on disk.
  const wanted = readsVersion(extensionPath);
  const transport=transportVersion(extensionPath);
  if (current && (wanted === null || await inWorker(send, extensionPath, 'String(globalThis.devdroidReadsVersion || 0)', 'Cannot read the extension version').catch(() => null) === String(wanted))
    &&(!transport||await inWorker(send,extensionPath,'String(globalThis.devdroidTransportVersion || 0)','Cannot read the extension transport version').catch(()=>null)===String(transport))) return current.id;
  try { return (await send('Extensions.loadUnpacked', { path: extensionPath })).id; } catch (e) { throw extensionRefusal(browser, e.message); }
}

// Runs one expression in the extension's background worker; null when the extension or its worker is absent.
async function inWorker(send, extensionPath, expression, failure) {
  const { extensions } = await send('Extensions.getExtensions');
  const current = extensions.find(e => e.path === extensionPath && e.enabled);
  if (!current) return null;
  const { targetInfos } = await send('Target.getTargets');
  const worker = targetInfos.find(t => t.type === 'service_worker'
    && t.url === `chrome-extension://${current.id}/dist/background.js`);
  if (!worker) return null;
  const { sessionId } = await send('Target.attachToTarget', { targetId: worker.targetId, flatten: true });
  try {
    const { result, exceptionDetails } = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId);
    if (exceptionDetails) throw new Error(failure);
    return result.value ?? {};
  } finally { await send('Target.detachFromTarget', { sessionId }); }
}
export async function extensionContext(send, extensionPath) {
  const data = await inWorker(send, extensionPath, "chrome.storage.local.get(['opencli_context_id_v1','context_id','contextId'])", 'Cannot read OpenCLI context storage');
  if (!data) return null;
  return data.opencli_context_id_v1 || data.context_id || data.contextId || null;
}
// The person's tab gets a window of its own and comes forward: agents keep working in OpenCLI's window,
// whose new tabs then never switch the person's tab away. OpenCLI records each session's tab in its lease
// registry; that window keeps at least one tab, so OpenCLI keeps its window and every other lease.
const PERSON_WINDOW = session => `(async () => {
  const key = 'opencli_target_lease_registry_v2', registry = (await chrome.storage.session.get(key))[key] || {};
  const lease = Object.values(registry.leases || {}).find(l => l && l.session === ${JSON.stringify(session)} && typeof l.preferredTabId === 'number');
  if (!lease) return { found: false };
  const tab = await chrome.tabs.get(lease.preferredTabId), owned = Object.values(registry.ownedContainers || {}).map(c => c && c.windowId);
  const siblings = (await chrome.tabs.query({ windowId: tab.windowId })).length;
  let windowId = tab.windowId, moved = false;
  if (siblings > 1 || owned.includes(tab.windowId)) {
    if (siblings === 1) await chrome.tabs.create({ windowId: tab.windowId, url: 'about:blank', active: false });
    windowId = (await chrome.windows.create({ tabId: tab.id, focused: true })).id; moved = true;
  } else {
    const current = await chrome.windows.get(windowId);
    await chrome.windows.update(windowId, current.state === 'minimized' ? { state: 'normal', focused: true } : { focused: true });
  }
  await chrome.tabs.update(tab.id, { active: true });
  const placed = await chrome.windows.get(windowId);
  return { found: true, windowId, ownWindow: true, moved, title: tab.title || '', bounds: { left: placed.left, top: placed.top, width: placed.width, height: placed.height } };
})()`;
// The DevTools target of a task's tab, so a download can attach to exactly that tab.
const SESSION_TARGET = session => `(async () => {
  const key = 'opencli_target_lease_registry_v2', registry = (await chrome.storage.session.get(key))[key] || {};
  const lease = Object.values(registry.leases || {}).find(l => l && l.session === ${JSON.stringify(session)} && typeof l.preferredTabId === 'number');
  if (!lease) return { found: false };
  const target = (await chrome.debugger.getTargets()).find(t => t.tabId === lease.preferredTabId && t.type === 'page');
  return target ? { found: true, targetId: target.id } : { found: false };
})()`;
export async function sessionTarget(send, extensionPath, session) {
  return (await inWorker(send, extensionPath, SESSION_TARGET(session), 'Cannot find the task tab')) || { found: false };
}
// Move the adapter lease itself to browser surface. The tab and its DOM selection survive; no second tab
// or login is substituted. The extension's mutation queue serializes this with its own lease operations.
export async function handoffAdapter(send,extensionPath,{from,to,contextId,origin}){
  const script=`globalThis.devdroidHandoffAdapter(${JSON.stringify({from,to,contextId,origin})})`;
  return await inWorker(send,extensionPath,script,'Cannot hand off the adapter tab');
}
export async function personWindow(send, extensionPath, session) {
  const result = await inWorker(send, extensionPath, PERSON_WINDOW(session), 'Cannot give the sign-in tab its own window');
  return result || { found: false };
}
// On Linux, Chrome activates and raises a window when a new active tab opens in it, and OpenCLI opens each new
// session's tab that way. With a spare blank tab waiting in the agents' window, OpenCLI reuses it instead, and
// a tab added in the background takes no focus. Before OpenCLI's first window exists there is nothing to do:
// it opens that window unfocused.
const SPARE_TAB = `(async () => {
  const key = 'opencli_target_lease_registry_v2', registry = (await chrome.storage.session.get(key))[key] || {};
  const windowId = registry.ownedContainers && registry.ownedContainers.interactive && registry.ownedContainers.interactive.windowId;
  if (typeof windowId !== 'number') return { spare: false };
  try { await chrome.windows.get(windowId); } catch { return { spare: false }; }
  const leased = new Set(Object.values(registry.leases || {}).map(l => l && l.preferredTabId));
  const tabs = await chrome.tabs.query({ windowId });
  if (tabs.some(t => !leased.has(t.id) && (!t.url || t.url === 'about:blank') && (!t.pendingUrl || t.pendingUrl === 'about:blank'))) return { spare: true, created: false };
  await chrome.tabs.create({ windowId, url: 'about:blank', active: false });
  return { spare: true, created: true };
})()`;
// After a task closes, blank tabs no task holds are surplus: the tool opens its own tab even when a spare waits.
// One spare stays in the agents' window; the others close, and so does a window left with nothing else. A tab a task
// or the person's sign-in holds is never touched, nor any tab showing a page.
const PRUNE_BLANK = `(async () => {
  const key = 'opencli_target_lease_registry_v2', registry = (await chrome.storage.session.get(key))[key] || {};
  const leased = new Set(Object.values(registry.leases || {}).map(l => l && l.preferredTabId).filter(n => typeof n === 'number'));
  const home = registry.ownedContainers && registry.ownedContainers.interactive && registry.ownedContainers.interactive.windowId;
  const blank = t => (!t.url || t.url === 'about:blank') && (!t.pendingUrl || t.pendingUrl === 'about:blank');
  const tabs = (await chrome.tabs.query({})).filter(t => blank(t) && !leased.has(t.id));
  const keep = tabs.find(t => t.windowId === home) || tabs[0];
  const surplus = tabs.filter(t => t !== keep);
  if (surplus.length) await chrome.tabs.remove(surplus.map(t => t.id));
  return { closed: surplus.length };
})()`;
export async function pruneBlank(send, extensionPath) {
  return (await inWorker(send, extensionPath, PRUNE_BLANK, 'Cannot tidy blank tabs')) || { closed: 0 };
}
export async function spareTab(send, extensionPath) {
  return (await inWorker(send, extensionPath, SPARE_TAB, 'Cannot prepare a background tab')) || { spare: false };
}
// Pointer input needs the session's page to be the visible tab of its window. Selecting a tab in a window
// that is not focused leaves the window where it is and takes no focus.
const SELECT_TAB = session => `(async () => {
  const key = 'opencli_target_lease_registry_v2', registry = (await chrome.storage.session.get(key))[key] || {};
  const lease = Object.values(registry.leases || {}).find(l => l && l.session === ${JSON.stringify(session)} && typeof l.preferredTabId === 'number');
  if (!lease) return { selected: false };
  const tab = await chrome.tabs.get(lease.preferredTabId);
  if (!tab.active) await chrome.tabs.update(tab.id, { active: true });
  return { selected: true };
})()`;
export async function selectTab(send, extensionPath, session) {
  return (await inWorker(send, extensionPath, SELECT_TAB(session), 'Cannot select the task tab')) || { selected: false };
}
// An open alert, confirm or prompt holds every script in its page, and DevTools offers it only to a client whose
// Page domain was on when it opened. OpenCLI's debugger session on a task tab turns Page on here, so the dialog
// is seen and answered through that session from the extension's worker; nothing evaluates in the page. OpenCLI
// itself must not touch a held page: its attach check would time out and re-attach, and the dialog would be lost.
const LEASED_TAB = session => `const key = 'opencli_target_lease_registry_v2', registry = (await chrome.storage.session.get(key))[key] || {};
  const lease = Object.values(registry.leases || {}).find(l => l && l.session === ${JSON.stringify(session)} && typeof l.preferredTabId === 'number');
  const tab = lease && await chrome.tabs.get(lease.preferredTabId).catch(() => null);
  const target = tab && { tabId: tab.id };
  const within = (work, ms) => Promise.race([work.then(() => 'done', e => 'failed: ' + e.message), new Promise(r => setTimeout(() => r('timeout'), ms))]);
  const g = globalThis;
  if (!g.__signInDialogs) {
    g.__signInDialogs = new Map();
    chrome.debugger.onEvent.addListener((source, method, params) => {
      if (method === 'Page.javascriptDialogOpening') g.__signInDialogs.set(source.tabId, { type: params.type, message: params.message, defaultPrompt: params.defaultPrompt || '' });
      else if (method === 'Page.javascriptDialogClosed' || method === 'Page.frameNavigated' && !params.frame.parentId) g.__signInDialogs.delete(source.tabId);
    });
    chrome.debugger.onDetach.addListener(source => g.__signInDialogs.delete(source.tabId));
  }`;
const DIALOG_WATCH = session => `(async () => {
  ${LEASED_TAB(session)}
  if (!target) return { watching: false };
  return { watching: await within(chrome.debugger.sendCommand(target, 'Page.enable'), 2000) === 'done' };
})()`;
// Whether the task's page is held by a dialog: one seen opening, or a page that does not answer at all.
const DIALOG_STATE = session => `(async () => {
  ${LEASED_TAB(session)}
  if (!target) return { open: false };
  const seen = g.__signInDialogs.get(tab.id);
  if (seen) return { open: true, seen: true, url: tab.url, ...seen };
  const probe = () => within(chrome.debugger.sendCommand(target, 'Runtime.evaluate', { expression: '1', returnByValue: true }), 1500);
  let answer = await probe(), attached = false;
  if (/not attached/i.test(answer)) { attached = true; await chrome.debugger.attach(target, '1.3'); answer = await probe(); }
  if (attached) await chrome.debugger.detach(target).catch(() => {});
  return { open: answer === 'timeout', seen: false, url: tab.url };
})()`;
const DIALOG_ANSWER = (session, accept, text) => `(async () => {
  ${LEASED_TAB(session)}
  if (!target) return { answered: false, why: 'no task tab' };
  try { await chrome.debugger.sendCommand(target, 'Page.handleJavaScriptDialog', ${JSON.stringify({ accept, ...(text === undefined ? {} : { promptText: text }) })}); }
  catch (e) { return { answered: false, why: e.message }; }
  g.__signInDialogs.delete(tab.id);
  return { answered: true };
})()`;
export async function watchDialogs(send, extensionPath, session) {
  return (await inWorker(send, extensionPath, DIALOG_WATCH(session), 'Cannot watch the task tab for dialogs')) || { watching: false };
}
export async function dialogState(send, extensionPath, session) {
  return (await inWorker(send, extensionPath, DIALOG_STATE(session), 'Cannot check the task tab for a dialog')) || { open: false };
}
export async function answerDialog(send, extensionPath, session, accept, text) {
  return (await inWorker(send, extensionPath, DIALOG_ANSWER(session, accept, text), 'Cannot answer the dialog')) || { answered: false, why: 'no extension' };
}
