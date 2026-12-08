import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {connect} from './web_driver.mjs';
const [endpoint, origin, rawIDs, proof] = process.argv.slice(2), ids = JSON.parse(rawIDs);
const ui = await connect(endpoint), {command, evaluate: read, wait} = ui;
const row = `[data-question-item="${ids.draft}"]`, proposed = 'A useful agent-written draft.';
const send = () => read(`document.querySelector(${JSON.stringify(row)}).closest('.company-card').querySelector('.company-send').click();true`);
try {
  await command('Page.addScriptToEvaluateOnNewDocument', {source: `localStorage.setItem('careerapp.token','synthetic-web-token');
    window.posts=[];const original=window.fetch;window.fetch=(url,opts={})=>{if(opts.method==='POST')window.posts.push({url,body:JSON.parse(opts.body)});return original(url,opts)};`});
  await command('Page.navigate', {url: origin + '/web/#/questions'});
  await wait(`!!document.querySelector(${JSON.stringify(row+' .question-value')})`);
  await send();
  await wait(`document.querySelector(${JSON.stringify(row)})?.innerText.includes('could not be applied')`);
  await command('Page.reload');
  await wait(`document.querySelector(${JSON.stringify(row)})?.innerText.includes('could not be applied')`);
  const shown = await read(`document.querySelector(${JSON.stringify(row+' .question-value')}).textContent`);
  await writeFile(proof+'/confirm-reopened.json', JSON.stringify({shown, proposed},null,2));
  assert.equal(shown, proposed, 'A stored confirmation marker must not replace the agent-written text');
  await read(`document.querySelector(${JSON.stringify(row+' .question-label button')}).click();true`);
  assert.equal(await read(`document.querySelector(${JSON.stringify(row+' textarea')}).value`), proposed);
  await read(`Array.from(document.querySelectorAll(${JSON.stringify(row+' button')})).find(node=>node.textContent==='Undo').click();true`);
  await send();
  await wait(`window.posts.some(p=>p.url.endsWith('/questions/${ids.draft}/answer'))&&!document.querySelector(${JSON.stringify(row)})`);
  const answer = await read(`window.posts.find(p=>p.url.endsWith('/questions/${ids.draft}/answer')).body.answer`);
  assert.equal(answer,'Confirmed');
  await writeFile(proof+'/confirm-retried.json',JSON.stringify({answer,exceptions:ui.exceptions},null,2));
  assert.deepEqual(ui.exceptions,[]);
} finally { ui.close(); }
