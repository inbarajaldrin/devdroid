"""Real shared client UI with a synthetic coordinator transport boundary."""
if __package__:
    from . import environment
else:
    import environment

import json
import time
import pytest
from runtime import CODE
from test_form_reader import reader


@pytest.mark.parametrize('client,outcome', [('web', 'accepted'), ('phone', 'accepted'), ('web', 'stale')])
def test_mods_selection_preview_questions_and_current_tap_contract(reader, client, outcome):
    records = [dict(id='job-one', title='Engineer', company='Example', location='Northport', status='ready',
                    review_summary=dict(action='submit')),
               dict(id='job-two', title='Researcher', company='Example', location='Northport', status='new'),
               dict(id='job-three', title='Designer', company='Other', location='Northport', status='new')]
    preview = dict(company='Example', title='Engineer', status='ready', action='submit', seen='displayed-preview',
        can_submit=True, fill_digest='displayed-fill', boxes=[dict(name='Email', value='fixture@example.org')],
        sections=[dict(title='Application', groups=[dict(title='Answers', fields=[dict(label='Email', control='text', value='fixture@example.org')])])])
    daily = dict(items=[dict(id='job-one', seen='displayed-item', record=records[0], preview=preview,
                            fill_digest='displayed-fill', holds=[], fill={}, review={}, gate=[])], batch_digest='displayed-batch')
    mod = json.loads((CODE / 'tools/fixtures/mod-v1.json').read_text())
    mod['panels'][0]['text'] = '<script>unsafe text</script>'
    mod['grouping']['field'] = 'location'
    manifest = dict(protocol=1, mods=dict(enabled=[mod], disabled=[dict(file='old.json', reason='Incompatible mod API')]))
    questions = [dict(id='q-one', posting_id='job-one', topic='application', status='open', title='Office?', question='Which office?', kind='text'),
                 dict(id='q-two', posting_id='job-one', topic='application', status='open', title='Date?', question='Which date?', kind='text')]
    boot = '''
    window.__errors=[]; window.__calls=[];
    window.addEventListener('error', event => window.__errors.push(event.message));
    window.addEventListener('unhandledrejection', event => window.__errors.push(String(event.reason)));
    window.__careerClient=CLIENT; localStorage.setItem('careerapp.token','synthetic-token');
    location.hash='#/today';
    const records=RECORDS, preview=PREVIEW, daily=DAILY, screens=SCREENS, questions=QUESTIONS;
    window.fetch=async (path, options={}) => {
      const body=options.body ? JSON.parse(options.body) : null;
      window.__calls.push({path, body});
      let data={}, status=200;
      if (path.endsWith('/postings')) data=records;
      else if (path.endsWith('/questions')) data=questions;
      else if (path.endsWith('/batch')) data={items:records.map(record=>({record,why:'A fixture match'}))};
      else if (path.includes('/screens?')) data=screens;
      else if (path.includes('/daily?')) data=daily;
      else if (path.endsWith('/preview')) data=preview;
      else if (path.endsWith('/daily/submit') || path.endsWith('/today/apply') || path.endsWith('/approve-submit')) {
        status=202; data={request_id:'request-fixture', applications:[{id:'job-one',state:'queued'}], state:'queued'};
        if (OUTCOME==='stale' && path.endsWith('/daily/submit')) { status=409; data={error:'The daily list changed. Reload and review every application again.'}; }
      }
      return new Response(JSON.stringify(data), {status,headers:{'Content-Type':'application/json'}});
    };
    '''
    for key, value in dict(CLIENT=client, RECORDS=records, PREVIEW=preview, DAILY=daily, SCREENS=manifest,
                           QUESTIONS=questions, OUTCOME=outcome).items():
        boot = boot.replace(key, json.dumps(value).replace('<', '\\u003c'))
    web = CODE / 'base/web'
    html = (web / 'index.html').read_text().replace('<script src="app.js" defer></script>', '')
    reader(html.replace('</body>', '<script>' + boot + (web / 'app.js').read_text() + '</script></body>'))
    evaluate = lambda script: reader.command('eval', script)
    def wait(script):
        until = time.monotonic() + 12
        while time.monotonic() < until:
            if evaluate(script): return
            time.sleep(.025)
        raise AssertionError([script, evaluate('({text:document.body.innerText.slice(0,3000),errors:window.__errors})')])
    wait("!!document.querySelector('.home-card') && !!document.querySelector('.mod-panel')")
    assert evaluate('window.__calls.filter(call=>call.body).length') == 0
    assert evaluate("document.querySelector('.mod-panel').textContent.includes('<script>unsafe text</script>')")
    assert not evaluate("!!document.querySelector('.mod-panel script')")
    assert evaluate("document.querySelector('.mod-disabled').textContent.includes('old.json')")
    evaluate("location.hash='#/jobs';true")
    wait("!!document.querySelector('button.company')")
    evaluate("document.querySelectorAll('button.company').forEach(button=>button.click());true")
    assert evaluate("document.querySelector('[data-id=job-two] .mod-columns').textContent.includes('Northport')")
    evaluate("document.querySelector('[data-job-select=job-two]').click();true")
    wait("!!document.querySelector('.today-apply:not(:disabled)')")
    evaluate("document.querySelector('.today-apply').click();true")
    wait("window.__calls.some(call=>call.path.endsWith('/today/apply'))")
    assert evaluate("window.__calls.find(call=>call.path.endsWith('/today/apply')).body") == dict(ids=['job-two'], by=client)
    wait("!!document.querySelector('.request-status')")
    evaluate("location.hash='#/questions';true")
    wait("!!document.querySelector('.ready-section > button')")
    evaluate("document.querySelector('.ready-section > button').click();true")
    wait("!!document.querySelector('.daily-review button.primary')")
    assert evaluate("document.querySelector('.daily-review').textContent.includes('fixture@example.org')")
    evaluate("document.querySelector('.daily-review button.primary').click();true")
    wait("window.__calls.some(call=>call.path.endsWith('/daily/submit'))")
    assert evaluate("window.__calls.find(call=>call.path.endsWith('/daily/submit')).body") == dict(
        items=[dict(id='job-one', seen='displayed-item')], batch_digest='displayed-batch', by=client)
    if outcome == 'stale': wait("!!document.querySelector('.daily-review [role=alert]')")
    else: wait("!!document.querySelector('.daily-review .request-status')")
    assert evaluate("window.__calls.filter(call=>call.path.endsWith('/daily/submit')).length") == 1
    evaluate("location.hash='#/today/job-one';true")
    wait("!!document.querySelector('.pane-detail .preview-page .pv-section')")
    assert evaluate("!!document.querySelector('.pane-list .home-card')")
    assert evaluate("!!document.querySelector('.pane-detail a[href=\"#/preview/job-one\"]')")
    evaluate("document.querySelector('.pv-submit').click();true")
    wait("document.querySelector('#dialog').open")
    evaluate("[...document.querySelectorAll('#dialog button')].find(button=>button.textContent==='Approve submit').click();true")
    wait("window.__calls.some(call=>call.path.endsWith('/approve-submit'))")
    assert evaluate("window.__calls.find(call=>call.path.endsWith('/approve-submit')).body") == dict(
        by=client, **{'from': 'preview'}, fill_digest='displayed-fill', seen='displayed-preview')
    evaluate("location.hash='#/questions';true")
    wait("document.querySelectorAll('.company-card').length===1")
    assert evaluate("document.querySelectorAll('.company-card .question-item').length") == 2
    evaluate("document.querySelector('[data-mod-tab]').click();true")
    wait("document.querySelector('#main').textContent.includes('My job search notes')")
    evaluate("location.hash='#/inbox';true")
    wait("!!document.querySelector('button.company')")
    assert evaluate("document.querySelector('button.company').textContent.includes('Northport')")
    assert evaluate('window.__errors') == []
