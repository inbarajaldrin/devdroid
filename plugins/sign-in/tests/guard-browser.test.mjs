// The page protections, in a real headless Chrome for Testing. Skipped when sign-in's browser is not installed.
import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { arm, report } from '../browser/guard.mjs';

const real = process.env.SIGN_IN_TEST_CHROME_DIR || path.join(os.userInfo().homedir, '.devdroid/browser/chrome');
const binary = fs.existsSync(real) ? fs.readdirSync(real).map(v => path.join(real, v)).flatMap(d => fs.readdirSync(d).map(p => path.join(d, p))).map(d => path.join(d, 'Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing')).find(fs.existsSync) : null;
const PAGE = `<form id=f action="javascript:void(0)" onsubmit="window.sent=(window.sent||0)+1;return false">
<input id=title aria-label=Title><input id=pw type=password aria-label=Password>
<label><input id=agree type=checkbox> I agree to the terms</label><label><input id=news type=checkbox> Email me updates</label>
<button id=next type=submit>Continue</button><button id=final type=submit>Submit</button></form>
<form id=g action="javascript:void(0)" onsubmit="window.sentG=(window.sentG||0)+1;return false"><button type=submit>Submit</button></form>
<a id=del href="#deleted" onclick="window.deleted=1">Delete account</a><button id=more onclick="window.expanded=1">Show more</button>`;

async function browser(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'guard-')), port = 9500 + Math.floor(Math.random() * 300);
  const chrome = spawn(binary, ['--headless=new', `--user-data-dir=${dir}`, `--remote-debugging-port=${port}`, '--no-first-run', '--use-mock-keychain', '--password-store=basic', 'about:blank'], { stdio: 'ignore' });
  // Chrome keeps writing to its profile while it shuts down, so remove the folder only after it exits.
  t.after(async () => { const exited = new Promise(r => chrome.once('exit', r)); chrome.kill(); await exited; fs.rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); });
  let page;
  for (let i = 0; i < 50 && !page; i++) { await new Promise(r => setTimeout(r, 200)); try { page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(p => p.type === 'page'); } catch {} }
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

test('without a grant, a script can read but nothing on the page changes', { skip: !binary && 'sign-in browser not installed' }, async t => {
  const b = await browser(t); await b.run(arm('read'));
  await b.run(`document.getElementById('more').click(); document.getElementById('title').value='x'; document.getElementById('f').submit(); document.getElementById('f').requestSubmit(document.getElementById('next'))`);
  assert.equal(await b.run('window.expanded||0'), 0); assert.equal(await b.run(`document.getElementById('title').value`), ''); assert.equal(await b.run('window.sent||0'), 0);
  assert.ok(JSON.parse(await b.run(report)).length >= 3);
  assert.equal(await b.run('document.title.length>=0 && document.querySelectorAll("input").length'), 4, 'reading still works');
});

test('with a grant, ordinary filling works and the person-only stops hold, however they are attempted', { skip: !binary && 'sign-in browser not installed' }, async t => {
  const b = await browser(t); await b.run(arm('fill'));
  await b.run(`document.getElementById('title').value='My paper'; document.getElementById('news').click(); document.getElementById('more').click(); document.getElementById('next').click()`);
  assert.equal(await b.run(`document.getElementById('title').value`), 'My paper');
  assert.equal(await b.run(`document.getElementById('news').checked`), true);
  assert.equal(await b.run('window.expanded'), 1); assert.equal(await b.run('window.sent'), 1, 'Continue submits');
  assert.equal(JSON.parse(await b.run(report)).length, 0);
  await b.run(`document.getElementById('final').click(); document.getElementById('g').submit(); document.getElementById('g').requestSubmit(); document.getElementById('del').click();
    document.getElementById('agree').click(); document.getElementById('agree').checked=true; document.getElementById('pw').value='secret'`);
  assert.equal(await b.run('window.sent'), 1, 'Submit did not submit'); assert.equal(await b.run('window.sentG||0'), 0); assert.equal(await b.run('window.deleted||0'), 0);
  assert.equal(await b.run(`document.getElementById('agree').checked`), false); assert.equal(await b.run(`document.getElementById('pw').value`), '');
  await b.run(`document.getElementById('pw').focus()`); await b.send('Input.insertText', { text: 'typed' });
  assert.equal(await b.run(`document.getElementById('pw').value`), '', 'typing into a password field is cleared');
  await b.run(`document.getElementById('title').focus()`); await b.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 }); await b.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
  const blocked = JSON.parse(await b.run(report));
  for (const what of ['final submit', 'Delete account', 'agreement', 'password']) assert.ok(blocked.some(b => b.includes(what)), what + ' was not stopped: ' + blocked.join(' | '));
});

test('a setter borrowed from a new frame still cannot leave a password or agreement changed', { skip: !binary && 'sign-in browser not installed' }, async t => {
  const b = await browser(t); await b.run(arm('fill'));
  await b.run(`const f=document.body.appendChild(document.createElement('iframe')),p=f.contentWindow.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(p,'value').set.call(document.getElementById('pw'),'x');Object.getOwnPropertyDescriptor(p,'checked').set.call(document.getElementById('agree'),true)`);
  const blocked = JSON.parse(await b.run(report));
  assert.equal(await b.run(`document.getElementById('pw').value`), ''); assert.equal(await b.run(`document.getElementById('agree').checked`), false);
  assert.ok(blocked.some(x => x.includes('password')) && blocked.some(x => x.includes('agreement')), blocked.join(' | '));
});

test('the person can let one named final-looking click through, once', { skip: !binary && 'sign-in browser not installed' }, async t => {
  const b = await browser(t); await b.run(arm('fill', 'Delete account'));
  await b.run(`document.getElementById('del').click()`); assert.equal(await b.run('window.deleted'), 1);
  await b.run(`window.deleted=0;document.getElementById('del').click()`); assert.equal(await b.run('window.deleted'), 0, 'only once');
  await b.run(`document.getElementById('final').click()`); assert.equal(await b.run('window.sent||0'), 0, 'a different control is still stopped');
});
