// Local extension management only; never attaches to or changes a website tab.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { Refusal } from '../lib/core.mjs';

// Google Chrome 137+ ignores --load-extension; it loads an unpacked extension only through
// Extensions.loadUnpacked on a DevTools pipe (--remote-debugging-pipe --enable-unsafe-extension-debugging).
// Chrome reads commands on fd 3 and writes replies on fd 4, and quits when either pipe closes. The browser
// outlives its launcher, so both are named pipes that Chrome itself holds open for reading and writing:
// they never reach end-of-file. The launcher keeps its own handles only long enough to load the extension.
export function devtoolsPipe({ dir = os.tmpdir() } = {}) {
  const tmp = fs.mkdtempSync(path.join(dir, 'sign-in-pipe-')), handles = [];
  try {
    const into = path.join(tmp, 'in'), out = path.join(tmp, 'out');
    execFileSync('mkfifo', ['-m', '600', into, out]);
    handles.push(fs.openSync(into, 'r+'), fs.openSync(out, 'r+'), fs.openSync(out, fs.constants.O_RDONLY | fs.constants.O_NONBLOCK));
  } catch (e) { for (const fd of handles) fs.closeSync(fd); throw e; }
  finally { fs.rmSync(tmp, { recursive: true, force: true }); }
  const [chromeIn, chromeOut, reader] = handles;
  let id = 0, pending = '', closed = false;
  return {
    stdio: [chromeIn, chromeOut],
    async send(method, params = {}, { timeout = 30000, exited = () => false } = {}) {
      const requestId = ++id;
      fs.writeSync(chromeIn, JSON.stringify({ id: requestId, method, params }) + '\0');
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
    close() { if (closed) return; closed = true; for (const fd of handles) fs.closeSync(fd); },
  };
}
// Chrome updates itself, so a changed extension rule shows up here first; the message says so.
export function extensionRefusal(browser, why) {
  return new Refusal('EXTENSION_LOAD_FAILED', `${browser || 'Google Chrome'} did not load the OpenCLI extension (${String(why).slice(0, 200)}). Chrome updates itself; a newer Chrome may have changed how unpacked extensions load. No site was opened. Check for a sign-in update`);
}

export async function browserCDP(port, work) {
  const info = await (await fetch(`http://127.0.0.1:${port}/json/version`, {
    signal: AbortSignal.timeout(5000),
  })).json();
  const ws = new WebSocket(info.webSocketDebuggerUrl);
  const pending = new Map();
  let id = 0;
  try {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('CDP connection timed out')), 5000);
      ws.onopen = () => { clearTimeout(timer); resolve(); };
      ws.onerror = () => { clearTimeout(timer); reject(new Error('CDP connection failed')); };
    });
    ws.onmessage = event => {
      const message = JSON.parse(event.data);
      const request = pending.get(message.id);
      if (!request) return;
      pending.delete(message.id);
      clearTimeout(request.timer);
      if (message.error) request.reject(new Error(message.error.message));
      else request.resolve(message.result);
    };
    return await work((method, params = {}, sessionId) => new Promise((resolve, reject) => {
      const requestId = ++id;
      const timer = setTimeout(() => {
        pending.delete(requestId);
        reject(new Error(`CDP ${method} timed out`));
      }, 5000);
      pending.set(requestId, { resolve, reject, timer });
      ws.send(JSON.stringify({ id: requestId, method, params, ...(sessionId ? { sessionId } : {}) }));
    }));
  } finally {
    for (const request of pending.values()) {
      clearTimeout(request.timer);
      request.reject(new Error('CDP connection closed'));
    }
    ws.close();
  }
}

export async function ensureExtension(send, extensionPath, browser) {
  const manifest = JSON.parse(fs.readFileSync(`${extensionPath}/manifest.json`, 'utf8'));
  let extensions;
  try { ({ extensions } = await send('Extensions.getExtensions')); } catch (e) { throw extensionRefusal(browser, e.message); }
  const current = extensions.find(e => e.path === extensionPath && e.enabled && e.version === manifest.version);
  if (current) return current.id;
  try { return (await send('Extensions.loadUnpacked', { path: extensionPath })).id; } catch (e) { throw extensionRefusal(browser, e.message); }
}

export async function extensionContext(send, extensionPath) {
  const { extensions } = await send('Extensions.getExtensions');
  const current = extensions.find(e => e.path === extensionPath && e.enabled);
  if (!current) return null;
  const { targetInfos } = await send('Target.getTargets');
  const worker = targetInfos.find(t => t.type === 'service_worker'
    && t.url === `chrome-extension://${current.id}/dist/background.js`);
  if (!worker) return null;
  const { sessionId } = await send('Target.attachToTarget', { targetId: worker.targetId, flatten: true });
  try {
    const { result, exceptionDetails } = await send('Runtime.evaluate', {
      expression: "chrome.storage.local.get(['opencli_context_id_v1','context_id','contextId'])",
      awaitPromise: true, returnByValue: true,
    }, sessionId);
    if (exceptionDetails) throw new Error('Cannot read OpenCLI context storage');
    const data = result.value || {};
    return data.opencli_context_id_v1 || data.context_id || data.contextId || null;
  } finally { await send('Target.detachFromTarget', { sessionId }); }
}
