"""Exercise the complete website in the isolated loopback browser fixture."""
if __package__:
    from . import environment
else:
    import environment
import json
import time

from runtime import CODE
from test_form_reader import reader
from test_workflow import api, system, ready, seed


def test_pay_uses_normalized_currency_and_workspace_conversion_labels(reader):
    web = CODE / 'base/web'
    postings = []
    cases = [('EUR', 'hour', [40, 55], [40000, 55000], 'EUR 40-55/hr · ≈EUR 40K-55K/yr'),
             ('CAD', 'year', [40, 55], [40000, 55000], '≈CAD 40-55/hr · CAD 40K-55K/yr'),
             ('€', 'week', [40, 40], [40000, 40000], '≈€ 40/hr · ≈€ 40K/yr'),
             ('USD', 'hour', [40, 55], [40000, 55000], '$40-55/hr · ≈$40K-55K/yr'),
             (None, 'hour', [40, 40], [40000, 40000], '$40/hr · ≈$40K/yr')]
    for i, (currency, unit, hourly, yearly, _) in enumerate(cases):
        normalized = {'hourly':hourly, 'yearly':yearly, 'unit':unit}
        if currency is not None:
            normalized['currency'] = currency
        postings.append({'id':f'pay-{i}', 'company':'Example Company', 'title':f'Pay test {i}',
                         'status':'new', 'url':'https://careers.example.org/role',
                         'posting':{'pay':'Posted pay', 'pay_normalized':normalized}})
    boot = """
    localStorage.setItem('careerapp.token', 'synthetic-token');
    location.hash='#/inbox';
    window.fetch = async path => new Response(JSON.stringify(path.endsWith('/postings') ? POSTINGS :
      path.endsWith('/batch') ? {items: POSTINGS.map(record => ({why: 'Fixture pick', record}))} : []),
      {status:200, headers:{'Content-Type':'application/json'}});
    """.replace('POSTINGS', json.dumps(postings))
    html = (web / 'index.html').read_text().replace('<script src="app.js" defer></script>', '')
    reader(html.replace('</body>', '<script>' + boot + (web / 'app.js').read_text() + '</script></body>'))
    def wait(expression):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            result = reader.command('eval', expression)
            if result:
                return result
            time.sleep(.05)
        raise AssertionError(reader.command('eval', 'document.body.innerText'))
    wait("document.querySelectorAll('.job-list-row .pay').length === 5")
    for i, (currency, unit, _, _, expected) in enumerate(cases):
        chip = f"document.querySelector('[data-id=pay-{i}] .pay')"
        assert reader.command('eval', chip + '.textContent') == expected
        label = reader.command('eval', chip + '.getAttribute("aria-label")')
        assert (currency or 'USD') in label and "workspace's pay settings" in label
        assert 'dollars' not in label and '40 h/week' not in label
        assert reader.command('eval', chip + '.querySelector(".approx").title') == "converted using the workspace's pay settings"
    reader.command('eval', "location.hash='#/posting/pay-0'; true")
    wait("!!document.querySelector('.pane-detail .job-facts .num.pay[aria-label]')")
    assert reader.command('eval', "document.querySelector('.pane-detail .job-facts .num.pay[aria-label]').textContent") == cases[0][-1]


def test_job_inbox_detail_and_questions_render_without_feature_dependencies(reader):
    web = CODE / 'base/web'
    posting = {'id':'synthetic-role', 'company':'Example Company', 'title':'Test engineer',
               'status':'new', 'url':'https://careers.example.org/role'}
    boot = """
    window.__errors = [];
    window.addEventListener('error', e => window.__errors.push(e.message));
    window.addEventListener('unhandledrejection', e => window.__errors.push(String(e.reason)));
    location.hash='#/inbox';
    localStorage.setItem('careerapp.token', 'synthetic-token');
    window.fetch = async path => new Response(JSON.stringify(
      path.endsWith('/postings') ? [POSTING] : path.endsWith('/batch') ? {items: [{why: 'Fixture pick', record: POSTING}]} : []
    ), {status:200, headers:{'Content-Type':'application/json'}});
    """.replace('POSTING', json.dumps(posting))
    html = (web / 'index.html').read_text().replace('<script src="app.js" defer></script>', '')
    html = html.replace('</body>', '<script>' + boot + (web / 'app.js').read_text() + '</script></body>')
    reader(html)
    def wait(expression):
        until = time.monotonic() + 10
        while time.monotonic() < until:
            result = reader.command('eval', expression)
            if result:
                return result
            time.sleep(.05)
        raise AssertionError([expression, reader.command('eval', '({errors:window.__errors,text:document.body.innerText,hash:location.hash})')])
    wait("!!document.querySelector('[data-id=synthetic-role]')")
    reader.command('eval', "location.hash='#/posting/synthetic-role'; true")
    wait("document.querySelector('.pane-detail')?.textContent.includes('Apply') || false")
    reader.command('eval', "location.hash='#/questions'; true")
    wait("document.body.textContent.includes('Waiting on you')")
    assert reader.command('eval', 'window.__errors') == []


def test_live_client_preview_edit_comment_and_applied_use_the_real_server(reader, system, api, monkeypatch):
    """Source client controls exercise the real routes, exact digest and live refresh."""
    import threading
    from http.server import ThreadingHTTPServer
    import serve
    monkeypatch.setattr(serve.Handler, 'action_dispatcher', staticmethod(lambda *args, **kwargs: dict(ok=True, state='queued')))
    from runtime import write_json
    ready(system)
    rec=system.record('job-one');system.invalidate(rec);system.save(rec)
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    evaluate=lambda script:reader.command('eval',script)
    def wait(script):
        end=time.monotonic()+18
        while time.monotonic()<end:
            if evaluate(script):return
            time.sleep(.05)
        raise AssertionError([script,evaluate('({text:document.body.innerText,errors:window.__errors || []})')])
    def click(text,root='document'):
        evaluate(f"[...{root}.querySelectorAll('button,a')].find(x=>x.textContent.trim()=={json.dumps(text)}).click();true")
    def refresh():evaluate("window.dispatchEvent(new Event('focus'));true")
    try:
        reader.command('open',f'http://127.0.0.1:{server.server_port}/web/')
        code='synthetic-client-pairing-code'
        write_json(system.root/'.private/phone_pair_code.json',{'code':code,'expires':time.time()+60})
        evaluate("localStorage.removeItem('careerapp.token');location.hash='#/pair';location.reload();true")
        wait("!!document.querySelector('textarea[aria-label=\"Pairing link or token\"]')")
        evaluate("window.__errors=[];window.addEventListener('error',e=>window.__errors.push(e.message));true")
        evaluate("const input=document.querySelector('textarea[aria-label=\"Pairing link or token\"]');input.value='careerapp://pair?host=phone.example.org&code=synthetic-client-pairing-code';input.dispatchEvent(new Event('input',{bubbles:true}));true")
        click('Pair');wait("localStorage.getItem('careerapp.token')==='synthetic-api-token'")
        evaluate("location.hash='#/questions';true")
        wait("!!document.querySelector('a[href=\"#/preview/job-one\"]')")
        assert evaluate("document.querySelector('.pane-list').textContent.includes('Ready to send')")
        evaluate("document.querySelector('a[href=\"#/preview/job-one\"]').click();true")
        wait("!!document.querySelector('.preview-page .ff')")
        assert evaluate("document.querySelectorAll('.ff button[aria-label^=\"Comment on\"]').length")==len(system.fill('job-one')['rows'])
        assert evaluate("document.querySelector('.preview-head .copy-ref').textContent.includes('Copy ref')")
        field="[...document.querySelectorAll('.ff')].find(s=>s.querySelector('.ff-label')?.textContent.includes('Why this role?'))"
        evaluate(field+".querySelector('.ff-edit').click();true")
        wait("!document.querySelector('#dialog').open && !!document.querySelector('.inline-field-editor .ed-text')")
        evaluate("document.querySelector('.inline-field-editor .ed-text').value='My exact client edit.';true")
        click('Done',"document.querySelector('.inline-field-editor')")
        wait("document.querySelector('.preview-page').innerText.includes('On hold')")
        assert next(b for b in system.review('job-one')['boxes'] if b['name']=='Why this role?')['value']=='My exact client edit.'
        system.dispatch('apply-edits','job-one');refresh()
        wait("document.querySelector('.preview-page').innerText.includes('My exact client edit.')")
        evaluate(field+".querySelector('.ff-comment').click();true")
        wait("document.querySelector('#dialog').open && !!document.querySelector('#dialog textarea')")
        evaluate("const t=document.querySelector('#dialog textarea');t.value='Please check this field.';t.dispatchEvent(new Event('input',{bubbles:true}));true")
        click('Send comment',"document.querySelector('#dialog')")
        wait("document.querySelector('.preview-page').innerText.includes('Your comment: being fixed')")
        message=system.messages()[-1]
        assert message['field_name']=='Why this role?'
        system.dispatch('chat',text='Checked the field.',reply=True,resolve=message['n'],posting_id='job-one');refresh()
        wait("!!document.querySelector('.pv-submit:not(:disabled)')")
        click('Approve submit',"document.querySelector('.preview-page')")
        wait("document.querySelector('#dialog').open")
        click('Approve submit',"document.querySelector('#dialog')")
        wait("document.querySelector('.preview-page').innerText.includes('Your agent is submitting')")
        evaluate("document.querySelector('.tabs a[data-tab=applied]').click();true")
        wait("document.querySelector('.pane-list').innerText.includes('Submitting')")
        from current_requests import CurrentRequests
        requests=CurrentRequests(system.root)
        current=next(row for row in (system.root/'.private/current-requests').glob('*.json') if row.name!='latest.json')
        system.dispatch('submit','job-one',current_request_id=requests.read(current.stem)['id']);refresh()
        wait("document.querySelector('.pane-list').innerText.includes('Submitted')")
        assert evaluate('window.__errors')==[]
    finally:
        reader.command('open','about:blank');server.shutdown();server.server_close();thread.join()


def test_home_counts_jobs_selection_and_review_use_the_real_workflow(reader, system, api, monkeypatch):
    import threading
    from http.server import ThreadingHTTPServer
    import serve
    monkeypatch.setattr(serve.Handler, 'action_dispatcher', staticmethod(lambda *args, **kwargs: dict(ok=True, state='queued')))
    seed(system,'job-two');seed(system,'job-three')
    system.dispatch('batch',operation='set',note='A small review batch.',items=[
        {'id':'job-two','why':'A close match.'},{'id':'job-three','why':'Another relevant team.'}])
    system.dispatch('pick','job-one',decision='approved');system.dispatch('fill','job-one')
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    evaluate=lambda script:reader.command('eval',script)
    def wait(script):
        end=time.monotonic()+18
        while time.monotonic()<end:
            if evaluate(script):return
            time.sleep(.05)
        raise AssertionError([script,evaluate('document.body.innerText')])
    def click(text,root='document'):
        evaluate(f"[...{root}.querySelectorAll('button,a')].find(x=>x.textContent.trim()=={json.dumps(text)}).click();true")
    try:
        reader.command('open',f'http://127.0.0.1:{server.server_port}/web/')
        evaluate("localStorage.setItem('careerapp.token','synthetic-api-token');location.hash='';location.reload();true")
        count = "[...document.querySelectorAll('.home-row')].find(row=>row.textContent.includes('new jobs'))?.querySelector('b').textContent"
        wait(count + "==='2'")
        evaluate("location.hash='#/jobs';true")
        wait("!!document.querySelector('[data-job-select=job-two]')")
        evaluate("document.querySelector('[data-job-select=job-two]').click();true")
        wait("!!document.querySelector('.today-apply:not(:disabled)')")
        evaluate("document.querySelector('.today-apply').click();true")
        wait("!!document.querySelector('.request-status')")
        assert system.record('job-two')['status']=='approved'
        evaluate("location.hash='#/home';window.dispatchEvent(new Event('focus'));true")
        wait(count + "==='1'")
        system.dispatch('box','job-one',name='Why this role?',decision='approve')
        evaluate("location.hash='#/questions';window.dispatchEvent(new Event('focus'));true")
        wait("!!document.querySelector('a[href=\"#/preview/job-one\"]')")
        evaluate("document.querySelector('a[href=\"#/preview/job-one\"]').click();true")
        wait("!!document.querySelector('.preview-page .ff')")
        assert not system.record('job-one')['ruling'].get('submit_approved_at')
        click('Approve submit',"document.querySelector('.preview-page')")
        wait("document.querySelector('#dialog').open")
        click('Approve submit',"document.querySelector('#dialog')")
        wait("document.querySelector('.preview-page').innerText.includes('Your agent is submitting')")
        assert system.record('job-one')['ruling']['submit_digest']==system.review('job-one')['fill_digest']
        assert system.browser.clicks==[]
    finally:
        reader.command('open','about:blank');server.shutdown();server.server_close();thread.join()


def test_floating_chat_unread_attachment_keyboard_delivery_and_no_old_page(reader,system,api):
    import threading
    from http.server import ThreadingHTTPServer
    from runtime import Refused
    import serve
    system.dispatch('chat',text='A synthetic agent reply.',reply=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def evaluate(script):return reader.command('eval',script)
    def wait(script):
        until=time.monotonic()+15
        while time.monotonic()<until:
            value=evaluate(script)
            if value:return value
            time.sleep(.05)
        raise AssertionError([script,evaluate('({text:document.body.innerText,errors:window.__errors || []})')])
    try:
        reader.command('open',f'http://127.0.0.1:{server.server_port}/web/')
        evaluate("localStorage.setItem('careerapp.token','synthetic-api-token');location.reload();true")
        wait("document.querySelector('#chat-badge')?.textContent==='1' && !document.querySelector('#chat-badge').hidden")
        assert evaluate("getComputedStyle(document.querySelector('#chat-fab')).position")=='fixed'
        assert evaluate("document.querySelectorAll('.tabs a[href*=chat]').length")==0
        evaluate("document.querySelector('#chat-fab').click();true")
        wait("!document.querySelector('#chat-panel').hidden && document.querySelector('#chat-body').innerText.includes('A synthetic agent reply.')")
        assert evaluate("document.querySelector('#chat-badge').hidden")
        evaluate("document.querySelector('#chat-attach-btn').click();true")
        wait("!!document.querySelector('.chat-attach-row')")
        evaluate("document.querySelector('.chat-attach-row').click();true")
        assert 'job: job-one' in evaluate("document.querySelector('#chat-input').value")
        count=len(system.messages())
        assert evaluate("let e=new KeyboardEvent('keydown',{key:'Enter',shiftKey:true,bubbles:true,cancelable:true});document.querySelector('#chat-input').dispatchEvent(e);!e.defaultPrevented")
        assert len(system.messages())==count
        evaluate("document.querySelector('#chat-input').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));true")
        wait("document.querySelector('#chat-input').value===''")
        assert 'job: job-one' in system.messages()[-1]['text']
        system.agents.message=lambda text:(_ for _ in ()).throw(Refused('DEPENDENCY_MISSING','Synthetic delivery failure.'))
        evaluate("let input=document.querySelector('#chat-input');input.value='<img src=x onerror=alert(1)>';input.dispatchEvent(new Event('input'));document.querySelector('#chat-send').click();true")
        wait("document.querySelector('#chat-body').innerText.includes('Synthetic delivery failure.')")
        assert evaluate("document.querySelector('#chat-body').querySelectorAll('img').length")==0
        evaluate("document.querySelector('#chat-close').click();location.hash='#/inbox';true")
        wait("document.querySelector('.tabs [data-tab=inbox]').getAttribute('aria-current')==='page'")
        assert evaluate("!document.querySelector('#chat-fab').hidden")
        assert not (CODE/'base/web/chat.html').exists()
        assert not (CODE/'base/web/chat.js').exists()
    finally:
        reader.command('open','about:blank')
        server.shutdown();server.server_close();thread.join()


def test_questions_multiselect_shows_each_fact_and_saves_choices_without_json(reader,system,api):
    import threading
    from http.server import ThreadingHTTPServer
    import serve
    import pytest
    from runtime import Refused
    system.browser.fields.append({'name':'Which offices are you willing to work in?','type':'multiselect','required':True,
                                  'options':['Northport, ZZ','Eastfield, ZZ'],'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=api('GET','/questions')[1][0]
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def evaluate(script):return reader.command('eval',script)
    def wait(script):
        end=time.monotonic()+12
        while time.monotonic()<end:
            if evaluate(script):return
            time.sleep(.05)
        raise AssertionError(evaluate('document.body.innerText'))
    try:
        reader.command('open',f'http://127.0.0.1:{server.server_port}/web/')
        evaluate("localStorage.setItem('careerapp.token','synthetic-api-token');location.hash='#/questions';location.reload();true")
        wait("document.querySelectorAll('.company-card .opt').length===2")
        assert evaluate("document.querySelector('#qbadge').textContent")=='1'
        assert 'JSON' not in evaluate("document.querySelector('.company-card').innerText")
        assert evaluate("document.querySelectorAll('.company-card .opt[aria-pressed=true]').length") == 0
        evaluate("document.querySelectorAll('.company-card .opt').forEach(i=>i.click());true")
        assert api('GET','/questions/'+q['id'])[1]['status'] == 'open'
        assert evaluate("document.querySelectorAll('.company-card .opt[aria-pressed=true]').length") == 2
        evaluate("document.querySelector('.company-send').click();true")
        wait("!document.querySelector('.question-item')")
        saved=api('GET','/questions/'+q['id'])[1]
        assert saved['answer']=='Northport, ZZ; Eastfield, ZZ' and saved['applied']
        system.dispatch('fill','job-one')
        assert not system.record('job-one')['ruling'].get('submit_approved_at')
    finally:
        reader.command('open','about:blank')
        server.shutdown();server.server_close();thread.join()


def test_questions_drop_a_pick_whose_option_vanished_when_the_agent_reasks(reader,system,api):
    """A pick made before the agent re-asks with new options must not ride along with a later note: the server
    refuses an answer outside the current options, which used to drop the note with it."""
    import threading
    from http.server import ThreadingHTTPServer
    import serve
    import questions
    paths=serve.Handler.qpaths
    seed(system,'job-one')
    q=questions.add(paths,topic='application',title='Internship end date',question='When should the internship end?',
                    kind='choice',options=['Old combined option'],posting_id='job-one')
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def evaluate(script):return reader.command('eval',script)
    def wait(script):
        end=time.monotonic()+15
        while time.monotonic()<end:
            if evaluate(script):return
            time.sleep(.05)
        raise AssertionError(evaluate('document.body.innerText'))
    try:
        reader.command('open',f'http://127.0.0.1:{server.server_port}/web/')
        evaluate("localStorage.setItem('careerapp.token','synthetic-api-token');location.hash='#/questions';location.reload();true")
        wait("document.querySelectorAll('.company-card .opt').length===1")
        evaluate("document.querySelector('.company-card .opt').click();true")
        assert evaluate("document.querySelectorAll('.company-card .opt[aria-pressed=true]').length")==1
        # The agent re-asks in the same thread with two new options while the page still holds the old pick.
        questions.reply(paths,q['id'],text='Which of these?',kind='choice',options=['First new option','Second new option'])
        # Fresh data arrives on the next poll; a navigation away and back paints it, keeping the in-memory draft.
        evaluate("window.dispatchEvent(new Event('focus'));true")
        end=time.monotonic()+15
        while time.monotonic()<end:
            evaluate("location.hash='#/inbox';true");time.sleep(.3)
            evaluate("location.hash='#/questions';true");time.sleep(.3)
            if evaluate("document.querySelectorAll('.company-card .opt').length===2"):break
        wait("document.querySelectorAll('.company-card .opt').length===2")
        assert evaluate("document.querySelectorAll('.company-card .opt[aria-pressed=true]').length")==0
        evaluate("""(()=>{const t=document.querySelector('.company-card .question-note');t.hidden=false;
          t.value='Neither fits: ideally August, latest December.';t.dispatchEvent(new Event('input'));return true})()""")
        evaluate("document.querySelector('.company-send').click();true")
        wait("!document.querySelector('.company-card .question-item')")
        saved=questions.read_q(paths,q['id'])
        assert saved['answer'] is None and saved['needs_reading']
        assert saved['note']=='Neither fits: ideally August, latest December.'
    finally:
        reader.command('open','about:blank')
        server.shutdown();server.server_close();thread.join()
