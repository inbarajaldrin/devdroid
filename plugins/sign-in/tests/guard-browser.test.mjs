// Page protections in headless Chrome with a disposable profile.
import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { arm, report, runScript } from '../browser/guard.mjs';
import {chromeDependency} from './chrome-dependency.mjs';

const PAGE = `<form id=f action="javascript:void(0)" onsubmit="window.sent=(window.sent||0)+1;return false">
<input id=title aria-label=Title><input id=pw type=password aria-label=Password>
<label><input id=agree type=checkbox> I agree to the terms</label><label><input id=news type=checkbox> Email me updates</label>
<button id=next type=submit>Continue</button><button id=final type=submit>Submit</button></form>
<form id=g action="javascript:void(0)" onsubmit="window.sentG=(window.sentG||0)+1;return false"><button type=submit>Submit</button></form>
<a id=del href="#deleted" onclick="window.deleted=1">Delete account</a><button id=more onclick="window.expanded=1">Show more</button>`;

async function browser(t) {
  const binary=chromeDependency(t);if(!binary)return null;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'guard-'));
  const chrome = spawn(binary, ['--headless=new', `--user-data-dir=${dir}`, '--remote-debugging-port=0', '--no-first-run', '--use-mock-keychain', '--password-store=basic', 'about:blank'], { stdio: 'ignore', detached: true });
  // Chrome keeps writing to its profile while it shuts down, so remove the folder only after it exits.
  // Its helper processes share its process group and stop with it.
  t.after(async () => { const exited = new Promise(r => chrome.exitCode !== null ? r() : chrome.once('exit', r)); try { process.kill(-chrome.pid); } catch { chrome.kill(); } await exited; fs.rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }); });
  let page;
  for (let i = 0; i < 150 && !page; i++) {
    try {
      const port = Number(fs.readFileSync(path.join(dir, 'DevToolsActivePort'), 'utf8').split('\n')[0]);
      page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(p => p.type === 'page');
    } catch {}
    if (!page) await new Promise(r => setTimeout(r, 200));
  }
  assert.ok(page, 'Owned Chrome fixture did not expose a page');
  const ws = new WebSocket(page.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
  let id = 0; const waiting = new Map(); ws.onmessage = m => { const d = JSON.parse(m.data); waiting.get(d.id)?.(d); };
  const send = (method, params = {}) => new Promise(r => { const n = ++id; waiting.set(n, r); ws.send(JSON.stringify({ id: n, method, params })); });
  const run = async js => { const r = (await send('Runtime.evaluate', { expression: js, awaitPromise: true, returnByValue: true })).result; if (r.exceptionDetails) throw new Error('page: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text)); return r.result.value; };
  t.after(() => ws.close());
  await send('Page.enable'); await send('Page.navigate', { url: 'data:text/html,' + encodeURIComponent(PAGE) });
  // Wait for the page itself, not a fixed time: a busy machine loads it later.
  for (let i = 0; i < 100 && !(await run(`document.readyState==='complete'&&!!document.getElementById('more')`).catch(() => false)); i++) await new Promise(r => setTimeout(r, 50));
  return { run, send };
}

test('without a grant, a script can read but nothing on the page changes', async t => {
  const b = await browser(t);if(!b)return; await b.run(arm('read'));
  await b.run(`document.getElementById('more').click(); document.getElementById('title').value='x'; document.getElementById('f').submit(); document.getElementById('f').requestSubmit(document.getElementById('next'))`);
  assert.equal(await b.run('window.expanded||0'), 0); assert.equal(await b.run(`document.getElementById('title').value`), ''); assert.equal(await b.run('window.sent||0'), 0);
  assert.ok(JSON.parse(await b.run(report)).length >= 3);
  assert.equal(await b.run('document.title.length>=0 && document.querySelectorAll("input").length'), 4, 'reading still works');
});
test('a declared-read adapter page script cannot click or send fetch, XHR or beacon writes',async t=>{
  const b=await browser(t);if(!b)return;
  const out=JSON.parse(await b.run(runScript(`
    document.getElementById('more').click();
    await fetch('https://example.invalid/write',{method:'POST'}).catch(()=>{});
    const xhr=new XMLHttpRequest();xhr.open('POST','https://example.invalid/write');try{xhr.send('data');}catch{}
    navigator.sendBeacon('https://example.invalid/write','data');
    return window.expanded||0;
  `,'read')));
  assert.equal(out.result,0);assert.ok(out.blocked.some(x=>x.includes('clicking')));
  assert.equal(out.blocked.filter(x=>x.includes('write')).length,3);
});
test('a shipped adapter guard in an isolated world blocks its writes while the page keeps rendering',async t=>{
  const b=await browser(t);if(!b)return;const tree=(await b.send('Page.getFrameTree')).result;
  const world=(await b.send('Page.createIsolatedWorld',{frameId:tree.frameTree.frame.id,worldName:'sign-in-adapter'})).result.executionContextId;
  await b.run(`window.pageTick=setInterval(()=>document.getElementById('title').value='page render',5)`);
  const reply=(await b.send('Runtime.evaluate',{contextId:world,expression:runScript(`document.getElementById('more').click();document.getElementById('title').value='adapter';await new Promise(r=>setTimeout(r,40));return document.getElementById('title').value;`,'read'),awaitPromise:true,returnByValue:true})).result;
  assert.equal(reply.exceptionDetails,undefined);
  const out=JSON.parse(reply.result.value);
  assert.equal(out.result,'page render');assert.equal(out.blocked.length,2);assert.equal(await b.run('window.expanded||0'),0);
  await b.run('clearInterval(window.pageTick)');
});

test('with a grant, the page lets every action through except password and code fields, however they are attempted', async t => {
  const b = await browser(t);if(!b)return; await b.run(arm('fill'));
  await b.run(`document.getElementById('title').value='My paper'; document.getElementById('news').click(); document.getElementById('more').click(); document.getElementById('next').click()`);
  assert.equal(await b.run(`document.getElementById('title').value`), 'My paper');
  assert.equal(await b.run(`document.getElementById('news').checked`), true);
  assert.equal(await b.run('window.expanded'), 1); assert.equal(await b.run('window.sent'), 1, 'Continue submits');
  // Final-looking buttons, links and agreement boxes are the agent's call (it asks the person first), not the page's.
  await b.run(arm('fill'));
  await b.run(`document.getElementById('final').click(); document.getElementById('g').requestSubmit(); document.getElementById('del').click(); document.getElementById('agree').click()`);
  assert.equal(await b.run('window.sent'), 2); assert.equal(await b.run('window.sentG'), 1); assert.equal(await b.run('window.deleted'), 1); assert.equal(await b.run(`document.getElementById('agree').checked`), true);
  assert.equal(JSON.parse(await b.run(report)).length, 0);
  await b.run(arm('fill'));
  await b.run(`document.getElementById('pw').value='secret'`); assert.equal(await b.run(`document.getElementById('pw').value`), '');
  await b.run(`document.getElementById('pw').focus()`); await b.send('Input.insertText', { text: 'typed' });
  assert.equal(await b.run(`document.getElementById('pw').value`), '', 'typing into a password field is cleared');
  await b.run(`const code=document.createElement('input');code.id='verify';code.setAttribute('aria-label','Verification code');document.body.appendChild(code)`);
  await b.run(arm('fill'));
  await b.run(`document.getElementById('verify').value='123456'`);
  assert.equal(await b.run(`document.getElementById('verify').value`),'');
  const blocked = JSON.parse(await b.run(report));
  assert.ok(blocked.length && blocked.every(x => x.includes('password or code')), blocked.join(' | '));
});

test('a setter borrowed from a new frame still cannot leave a password changed', async t => {
  const b = await browser(t);if(!b)return; await b.run(arm('fill'));
  await b.run(`const f=document.body.appendChild(document.createElement('iframe')),p=f.contentWindow.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(p,'value').set.call(document.getElementById('pw'),'x')`);
  const blocked = JSON.parse(await b.run(report));
  assert.equal(await b.run(`document.getElementById('pw').value`), '');
  assert.ok(blocked.some(x => x.includes('password')), blocked.join(' | '));
});

test('an agent script cannot read password fields or cookies, and the guard is idle between commands', async t => {
  const b = await browser(t);if(!b)return;
  await b.run(`document.getElementById('pw').value='owner-typed'`);
  const out = JSON.parse(await b.run(runScript(`return {pw:document.getElementById('pw').value,cookie:document.cookie,title:document.getElementById('title').value}`, 'fill')));
  assert.deepEqual(out.result, { pw: '', cookie: '', title: '' }); assert.deepEqual(out.blocked, []);
  assert.equal(await b.run(`document.getElementById('pw').value`), 'owner-typed', 'the page itself still reads it');
  await b.run(`document.getElementById('pw').value='owner-changed'`); assert.equal(await b.run(`document.getElementById('pw').value`), 'owner-changed', 'the person typing between commands is untouched');
});
