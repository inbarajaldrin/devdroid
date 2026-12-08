import assert from 'node:assert/strict';
import {connect} from './web_driver.mjs';
import {writeFile} from 'node:fs/promises';
const [endpoint, origin, rawIDs, proof] = process.argv.slice(2), ids = JSON.parse(rawIDs);
const ui = await connect(endpoint), {command, evaluate: read, wait, click, route} = ui;
const saved = `document.querySelector('[data-settings-section=applying] .set-status')?.textContent==='Saved'`;
const setNumber = (selector, value) => read(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('change',{bubbles:true}));return true})()`);
const set = (selector, value) => read(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('input',{bubbles:true}));return true})()`);
try {
  await command('Page.addScriptToEvaluateOnNewDocument', {source: `
    localStorage.setItem('careerapp.token','synthetic-web-token');
    window.posts=[]; const original=window.fetch;
    window.fetch=async(url,opts={})=>{
      if(opts.method==='POST')window.posts.push({url,body:JSON.parse(opts.body)});
      const reply=await original(url,opts);
      if(window.holdContext && url.endsWith('/app-state') && opts.method==='GET'){
        window.holdContext=false; window.heldContext=await reply.clone().json();
        await new Promise(resolve=>window.releaseContext=resolve);
      }
      if(window.holdAnswer && url.endsWith('/questions/${ids.unmarked}/answer')){
        window.holdAnswer=false;window.heldAnswer=await reply.clone().json();
        await new Promise(resolve=>window.releaseAnswer=resolve);
      }
      return reply;
    };`});
  await command('Page.navigate', {url: origin + '/web/#/settings'});
  await wait(`!!document.querySelector('input[aria-label="Daily target"]') && !document.querySelector('#btn-refresh').classList.contains('spin')`);
  await read('window.holdContext=true; true');
  await click('#btn-refresh');
  await wait('!!window.heldContext');
  await setNumber('input[aria-label="Daily target"]', '17');
  await wait(`window.posts.some(p=>p.url.endsWith("/app-state")) && ${saved}`);
  await read('window.releaseContext(); true');
  await wait('!document.querySelector("#btn-refresh").classList.contains("spin")');
  assert.equal(await read(`document.querySelector('input[aria-label="Daily target"]').value`), '17', 'An older read reply must not replace a saved preference');
  await route('#/questions');
  const row = `[data-question-item="${ids.unmarked}"]`;
  await wait(`!!document.querySelector(${JSON.stringify(row)})`);
  await click(`${row} .opt`);
  await click(`${row} .note-toggle`);
  await set(`${row} .question-note`, 'Please keep this answer if applying fails.');
  await read('window.holdAnswer=true;true');
  await read(`document.querySelector(${JSON.stringify(row)}).closest('.company-card').querySelector('.company-send').click(); true`);
  await wait('!!window.heldAnswer');
  await route('#/settings');await wait(`!!document.querySelector('input[aria-label="Daily target"]')`);
  await click('button[aria-label="More Daily target"]');
  await read('window.releaseAnswer();true');
  await wait(`document.querySelector('#toasts').innerText.includes('could not be applied')`);
  assert.equal(await read(`document.querySelector('input[aria-label="Daily target"]').value`),'18','An unrelated completed Send must not discard a setting being saved');
  await wait(`window.posts.some(p=>p.url.endsWith('/app-state') && p.body.values.daily_target===18) && !document.querySelector('[data-settings-section=applying][data-dirty]') && ${saved}`);
  await route('#/questions');
  await wait(`document.querySelector(${JSON.stringify(row)})?.innerText.includes('could not be applied')`);
  assert.equal(await read(`document.querySelector(${JSON.stringify(row+' .question-note')}).value`), 'Please keep this answer if applying fails.');
  assert.equal(await read(`document.querySelector(${JSON.stringify(row+' .opt[aria-pressed=true]')})?.textContent`), 'Yes');
  await command('Page.reload');
  await wait(`document.querySelector(${JSON.stringify(row)})?.innerText.includes('could not be applied')`);
  assert.equal(await read(`document.querySelector(${JSON.stringify(row+' .question-note')}).value`), 'Please keep this answer if applying fails.', 'A failed saved answer and note also survive reopening the app');
  assert.equal(await read(`document.querySelector(${JSON.stringify(row+' .opt[aria-pressed=true]')})?.textContent`), 'Yes');
  await read(`document.querySelector(${JSON.stringify(row)}).closest('.company-card').querySelector('.company-send').click(); true`);
  await wait(`window.posts.filter(p=>p.url.endsWith('/questions/${ids.unmarked}/answer')).length===1 && !document.querySelector(${JSON.stringify(row)})`);
  await route('#/home'); await wait('document.querySelectorAll(".home-card").length===4');
  const home = await read('document.querySelector("#main").innerText');
  assert.match(home, /0 replies/); assert.match(home, /Application viewed/);
  await writeFile(proof + '/regressions.json', JSON.stringify({home, posts: await read('window.posts'), exceptions: ui.exceptions}, null, 2));
  assert.deepEqual(ui.exceptions, []);
} finally { ui.close(); }
