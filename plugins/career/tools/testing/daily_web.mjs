// Drive the shipped web app against the fixture HTTP server; no browser automation dependency.
import assert from 'node:assert/strict';
import {once} from 'node:events';
const [endpoint, origin, mode] = process.argv.slice(2);
const tabs = await (await fetch(endpoint + '/json/list')).json();
const page = tabs.find(tab => tab.type === 'page');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await once(ws, 'open');
let sequence = 0;
const pending = new Map();
ws.addEventListener('message', ({data}) => {
  const reply = JSON.parse(data);
  if (!pending.has(reply.id)) return;
  const {resolve, reject} = pending.get(reply.id);
  pending.delete(reply.id);
  if (reply.error) reject(Error(JSON.stringify(reply.error))); else resolve(reply.result);
});
function command(method, params = {}) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {pending.set(id, {resolve, reject}); ws.send(JSON.stringify({id, method, params}));});
}
async function evaluate(expression) {
  const result = await command('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (result.exceptionDetails) throw Error(JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
async function wait(expression) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (await evaluate(expression)) return;
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  throw Error('Fixture UI condition failed: ' + expression + '\n' + await evaluate('document.body.innerText'));
}
try {
  await command('Page.enable');
  await command('Page.addScriptToEvaluateOnNewDocument', {source: "localStorage.setItem('careerapp.token', 'synthetic-web-token');"});
  await command('Page.navigate', {url: origin + '/web/#/today'});
  await wait("!!document.querySelector('.daily-review button')");
  await evaluate("document.querySelector('.daily-review button').click(); true");
  await wait("document.querySelectorAll('.daily-application').length === 2");
  const text = await evaluate("document.querySelector('.daily-review').innerText");
  assert.match(text, /Fill digest: [a-f0-9]{64}/);
  assert.match(text, /Why this role/);
  assert.match(text, /I accept the terms/);
  assert.match(text, /Personal action completed in the application form/);
  assert.match(text, /Fixture terms accepted personally in the form/);
  assert.match(text, /person@example.org/);
  assert.match(text, /Attachment SHA-256: [a-f0-9]{64}/);
  assert.match(text, /Approve 2 applications as previewed/);
  if (mode === 'stale') {
    const response = await fetch(origin + '/web/api/postings/job-two/review', {
      method: 'POST', headers: {'Authorization': 'Bearer synthetic-web-token', 'Content-Type': 'application/json'},
      body: JSON.stringify({name: 'Why this role?', decision: 'edit', value: 'A fixture correction after preview.', by: 'web'})
    });
    assert.equal(response.status, 200);
  }
  await evaluate("document.querySelector('.daily-review button.primary').click(); true");
  await wait(mode === 'stale' ? "!!document.querySelector('.daily-review [role=alert]')" :
    "document.querySelector('.daily-review').innerText.includes('Approved 2 applications as previewed.')");
  const result = await evaluate("document.querySelector('.daily-review').innerText");
  if (mode === 'stale') assert.match(result, /changed|Reload|review every application/i);
  console.log(JSON.stringify({ok: true, mode}));
} finally {
  ws.close();
}
