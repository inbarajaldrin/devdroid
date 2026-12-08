// A disposable page in the local UI fixture's Chrome. No accounts or browser writers.
import {once} from 'node:events';
import {writeFile} from 'node:fs/promises';

export async function connect(endpoint, targetId = null) {
  const tabs = await (await fetch(endpoint + '/json/list')).json();
  const ws = new WebSocket(tabs.find(tab => tab.type === 'page' && (!targetId || tab.id === targetId)).webSocketDebuggerUrl);
  await once(ws, 'open');
  let sequence = 0;
  const pending = new Map(), exceptions = [];
  ws.addEventListener('message', ({data}) => {
    const reply = JSON.parse(data);
    if (reply.method === 'Runtime.exceptionThrown') exceptions.push(reply.params.exceptionDetails);
    if (!pending.has(reply.id)) return;
    const {resolve, reject} = pending.get(reply.id); pending.delete(reply.id);
    if (reply.error) reject(Error(JSON.stringify(reply.error))); else resolve(reply.result);
  });
  const command = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++sequence; pending.set(id, {resolve, reject}); ws.send(JSON.stringify({id, method, params}));
  });
  async function evaluate(expression) {
    const result = await command('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (result.exceptionDetails) throw Error(expression + '\n' + JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }
  async function wait(expression) {
    const deadline = Date.now() + 15000;
    while (Date.now() < deadline) {
      if (await evaluate(expression)) return;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    throw Error('UI condition failed: ' + expression + '\n' + await evaluate('document.body.innerText'));
  }
  await command('Page.enable'); await command('Runtime.enable');
  return {command, evaluate, wait, exceptions, close: () => ws.close(),
    click: selector => evaluate(`document.querySelector(${JSON.stringify(selector)}).click();true`),
    route: async path => { await evaluate(`location.hash=${JSON.stringify(path)};true`); await wait(`location.hash===${JSON.stringify(path)}`); },
    screenshot: async path => { const result = await command('Page.captureScreenshot', {captureBeyondViewport: true}); await writeFile(path, Buffer.from(result.data, 'base64')); }};
}
