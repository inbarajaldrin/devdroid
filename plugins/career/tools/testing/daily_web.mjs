// Drive the shipped web app against the fixture HTTP server; no browser automation dependency.
import assert from 'node:assert/strict';
import {connect} from './web_driver.mjs';
const [endpoint, origin, mode] = process.argv.slice(2);
const {command, evaluate, wait, close} = await connect(endpoint);
try {
  await command('Page.enable');
  await command('Page.addScriptToEvaluateOnNewDocument', {source: "localStorage.setItem('careerapp.token', 'synthetic-web-token');" +
    (mode === 'apply-phone' ? "window.__careerClient='phone';" : '')});
  await command('Page.navigate', {url: origin + '/web/' + (mode.startsWith('apply') ? '#/jobs' : '#/questions')});
  if (mode.startsWith('apply')) {
    await wait("!!document.querySelector('[data-job-select=job-one]')");
    await evaluate("document.querySelector('[data-job-select=job-one]').click();true");
    await wait("!!document.querySelector('.today-apply:not(:disabled)')");
    if (mode === 'apply-one-tap') {
      assert.match(await evaluate("document.querySelector('.today-plans').innerText"), /person@example.org/);
      assert.match(await evaluate("document.querySelector('.today-plans').innerText"), /Exact proposed fixture terms/);
      assert.match(await evaluate("document.querySelector('.today-apply').innerText"), /Apply and submit 1 as previewed/);
    }
    await evaluate("document.querySelector('.today-apply').click();true");
    await wait(mode === 'apply-no-preview' ? "/Request [a-f0-9]{32}: needs_preview/.test(document.body.innerText)" :
      "/Request [a-f0-9]{32}: queued/.test(document.body.innerText)");
    console.log(JSON.stringify({ok: true, mode}));
  } else if (mode === 'single') {
    await command('Page.navigate', {url: origin + '/web/#/preview/job-one'});
    await wait("!!document.querySelector('.pv-submit:not(:disabled)')");
    await evaluate("document.querySelector('.pv-submit').click();true");
    await wait("document.querySelector('#dialog').open");
    await evaluate("[...document.querySelectorAll('#dialog button')].find(button=>button.textContent==='Approve submit').click();true");
    await wait("/Request [a-f0-9]{32}: queued/.test(document.body.innerText)");
    console.log(JSON.stringify({ok: true, mode}));
  } else {
  await wait("!!document.querySelector('.ready-section > button')");
  await evaluate("document.querySelector('.ready-section > button').click(); true");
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
    "/Request [a-f0-9]{32}: queued/.test(document.querySelector('.daily-review').innerText)");
  const result = await evaluate("document.querySelector('.daily-review').innerText");
  if (mode === 'stale') assert.match(result, /changed|Reload|review every application/i);
  console.log(JSON.stringify({ok: true, mode}));
  }
} finally {
  close();
}
