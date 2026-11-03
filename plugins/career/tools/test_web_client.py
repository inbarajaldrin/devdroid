"""Exercise the complete website in the isolated loopback browser fixture."""
import json
import time

from runtime import CODE
from test_form_reader import reader
from test_workflow import api, system, ready, seed


def test_job_inbox_detail_and_questions_render_without_feature_dependencies(reader):
    web = CODE / 'skills/jobs/examples/web'
    posting = {'id':'synthetic-role', 'company':'Example Company', 'title':'Test engineer',
               'status':'new', 'url':'https://careers.example.org/role'}
    boot = """
    window.__errors = [];
    window.addEventListener('error', e => window.__errors.push(e.message));
    window.addEventListener('unhandledrejection', e => window.__errors.push(String(e.reason)));
    location.hash='#/inbox';
    localStorage.setItem('careerapp.token', 'synthetic-token');
    window.fetch = async path => new Response(JSON.stringify(
      path.endsWith('/postings') ? [POSTING] : []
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
    wait("!!document.querySelector('button.company')")
    reader.command('eval', "document.querySelector('button.company').click(); true")
    wait("!!document.querySelector('[data-id=synthetic-role]')")
    reader.command('eval', "location.hash='#/posting/synthetic-role'; true")
    wait("document.querySelector('.pane-detail')?.textContent.includes('Approve') || false")
    reader.command('eval', "location.hash='#/questions'; true")
    wait("document.body.textContent.includes('Saved answers')")
    assert reader.command('eval', 'window.__errors') == []


def test_live_client_preview_edit_comment_and_applied_use_the_real_server(reader, system, api):
    """The only network is an ephemeral loopback server; workflow dependencies remain fake."""
    import threading
    from http.server import ThreadingHTTPServer
    import serve
    ready(system)
    rec=system.record('job-one');system.invalidate(rec);system.save(rec)
    server=ThreadingHTTPServer(('127.0.0.1',0),serve.Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def evaluate(script):
        return reader.command('eval',script)
    def wait(script):
        end=time.monotonic()+12
        while time.monotonic()<end:
            value=evaluate(script)
            if value:return value
            time.sleep(.05)
        raise AssertionError([script,evaluate('({text:document.body.innerText,errors:window.__errors || []})')])
    def click(text,root='document'):
        return evaluate(f"[...{root}.querySelectorAll('button,a,summary')].find(x=>x.textContent.trim()=={json.dumps(text)}).click();true")
    try:
        url=f'http://127.0.0.1:{server.server_port}/web/'
        reader.command('open',url)
        evaluate("window.__errors=[];window.addEventListener('error',e=>window.__errors.push(e.message));window.addEventListener('unhandledrejection',e=>window.__errors.push(String(e.reason)));true")
        from runtime import write_json
        code='synthetic-client-pairing-code'
        write_json(system.root/'.private/phone_pair_code.json',{'code':code,'expires':time.time()+60})
        evaluate("localStorage.removeItem('careerapp.token');location.hash='#/pair';location.reload();true")
        wait("!!document.querySelector('textarea[aria-label=\"Pairing link or token\"]')")
        evaluate("window.__errors=[];window.addEventListener('error',e=>window.__errors.push(e.message));window.addEventListener('unhandledrejection',e=>window.__errors.push(String(e.reason)));true")
        evaluate("const input=document.querySelector('textarea[aria-label=\"Pairing link or token\"]');input.value='careerapp://pair?host=phone.example.org&code=synthetic-client-pairing-code';input.dispatchEvent(new Event('input',{bubbles:true}));true")
        click('Pair')
        wait("localStorage.getItem('careerapp.token')==='synthetic-api-token'")
        evaluate("location.hash='#/questions';true")
        wait("!![...document.querySelectorAll('a.row')].find(a=>a.href.includes('/application/job-one'))")
        assert evaluate("document.querySelector('.pane-list').innerText.includes('Ready to submit')")
        evaluate("document.querySelector('a[href=\"#/application/job-one\"]').click();true")
        wait("!!document.querySelector('.application-preview .preview-field')")
        assert evaluate("document.querySelector('.tabs [data-tab=questions]').getAttribute('aria-current')")=='page'
        assert evaluate("document.querySelectorAll('.preview-field button[aria-label^=\"Comment on\"]').length") == len(system.fill('job-one')['rows'])
        box="[...document.querySelectorAll('.preview-field')].find(s=>s.querySelector('h3').textContent.includes('Why this role?'))"
        click('Edit',box)
        evaluate(box+".querySelector('.field-editor textarea').value='My exact client edit.';"+box+".querySelector('.field-editor textarea').dispatchEvent(new Event('input',{bubbles:true}));true")
        click('Use my text',box)
        wait("document.querySelector('.application-preview').innerText.includes('On hold')")
        assert next(b for b in system.review('job-one')['boxes'] if b['name']=='Why this role?')['value']=='My exact client edit.'
        system.dispatch('apply-edits','job-one')
        wait("document.querySelector('.application-preview').innerText.includes('My exact client edit.') && !document.querySelector('.application-preview').innerText.includes('On hold')")
        click('Comment',box)
        evaluate(box+".querySelector('details textarea').value='Please check this field.';"+box+".querySelector('details textarea').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));true")
        wait("document.querySelector('.application-preview').innerText.includes('Your comment: being fixed')")
        message=system.messages()[-1]
        assert message['field_name']=='Why this role?' and message['text']=='Please check this field.'
        system.dispatch('chat',text='Checked the field.',reply=True,resolve=message['n'],posting_id='job-one')
        wait("!![...document.querySelectorAll('.application-preview button')].find(b=>b.textContent==='Approve submit'&&!b.disabled)")
        click('Approve submit',"document.querySelector('.application-preview')")
        wait("document.querySelector('#dialog').open")
        click('Approve submit',"document.querySelector('#dialog')")
        wait("document.querySelector('.application-preview').innerText.includes('Your agent is submitting')")
        evaluate("document.querySelector('.tabs a[data-tab=applied]').click();true")
        wait("document.querySelector('.pane-list').innerText.includes('Submitting')")
        system.dispatch('submit','job-one')
        wait("document.querySelector('.pane-list').innerText.includes('Submitted')")
    finally:
        reader.command('open','about:blank')
        server.shutdown();server.server_close();thread.join()


def test_today_batch_clears_and_action_rows_approve_through_the_real_workflow(reader, system, api):
    import threading
    from http.server import ThreadingHTTPServer
    import serve
    seed(system,'job-two')
    seed(system,'job-three')
    system.dispatch('batch',operation='set',note='A small review batch.',items=[
        {'id':'job-two','why':'A close match.'},{'id':'job-three','why':'Another relevant team.'}])
    system.dispatch('pick','job-one',decision='approved')
    system.dispatch('fill','job-one')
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
    def click(text,root='document'):
        evaluate(f"[...{root}.querySelectorAll('button,a')].find(x=>x.textContent.trim()=={json.dumps(text)}).click();true")
    try:
        reader.command('open',f'http://127.0.0.1:{server.server_port}/web/')
        evaluate("localStorage.setItem('careerapp.token','synthetic-api-token');location.hash='';location.reload();true")
        wait("document.querySelector('.today-progress')?.textContent.includes('0 of 2 cleared')")
        assert evaluate("document.querySelector('.tabs a').dataset.tab")=='today'
        assert evaluate("document.querySelector('#tbadge').textContent")=='2'
        assert evaluate("document.querySelector('.pane-list').innerText.includes('Needs your answer')")
        assert evaluate("document.querySelector('.pane-list').innerText.includes('A close match.')")
        evaluate("document.querySelector('a[href=\"#/today/job-two\"]').click();true")
        wait("!!document.querySelector('.pane-detail button[data-key=a]')")
        evaluate("document.querySelector('.pane-detail button[data-key=a]').click();true")
        wait("document.querySelector('#dialog').open")
        click('Approve',"document.querySelector('#dialog')")
        wait("location.hash==='#/today/job-three'")
        wait("document.querySelector('.today-progress').innerText.includes('1 of 2 cleared')")
        assert evaluate("document.querySelector('#tbadge').textContent")=='1'
        assert not evaluate("!!document.querySelector('.pane-list a[href=\"#/today/job-two\"]')")
        evaluate("document.querySelector('.cleared-toggle').click();true")
        assert evaluate("!!document.querySelector('.pane-list a.cleared[href=\"#/today/job-two\"]')")
        system.dispatch('box','job-one',name='Why this role?',decision='approve')
        wait("document.querySelector('.pane-list').innerText.includes('Ready to submit')")
        message=system.dispatch('chat',text='Please verify the wording.',posting_id='job-one')
        wait("document.querySelector('.pane-list').innerText.includes('On hold')")
        click('Listings')
        wait("document.querySelector('.pane-list').innerText.includes('On hold')")
        system.dispatch('chat',text='Verified.',reply=True,resolve=message['n'],posting_id='job-one')
        wait("!![...document.querySelectorAll('.review-actions button')].find(b=>b.textContent==='Approve submit')")
        assert evaluate("!!document.querySelector('.review-actions button[aria-label=\"Copy job reference\"]')")
        click('Approve submit',"document.querySelector('.review-actions')")
        wait("document.querySelector('#dialog').open && !!document.querySelector('.application-preview .preview-field')")
        assert not system.record('job-one')['ruling'].get('submit_approved_at')
        click('Approve submit',"document.querySelector('#dialog')")
        wait("document.querySelector('.application-preview').innerText.includes('Your agent is submitting')")
        assert system.record('job-one')['ruling']['submit_digest']==system.review('job-one')['fill_digest']
        assert system.browser.clicks==[]
    finally:
        reader.command('open','about:blank')
        server.shutdown();server.server_close();thread.join()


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
        assert not (CODE/'skills/jobs/examples/web/chat.html').exists()
        assert not (CODE/'skills/jobs/examples/web/chat.js').exists()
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
        wait("!!document.querySelector('a[href=\"#/questions/"+q['id']+"\"]')")
        assert evaluate("document.querySelector('#qbadge').textContent")=='1'
        evaluate("document.querySelector('a[href=\"#/questions/"+q['id']+"\"]').click();true")
        wait("document.querySelectorAll('.answer-panel input[type=checkbox]').length===2")
        assert 'JSON' not in evaluate("document.querySelector('.pane-detail').innerText")
        evaluate("[...document.querySelectorAll('.pane-detail button')].find(b=>b.textContent==='Dismiss question').click();true")
        wait("document.querySelector('#dialog').open")
        evaluate("[...document.querySelectorAll('#dialog button')].find(b=>b.textContent==='Dismiss').click();true")
        wait("!![...document.querySelectorAll('.pane-detail button')].find(b=>b.textContent==='Answer anyway')")
        evaluate("[...document.querySelectorAll('.pane-detail button')].find(b=>b.textContent==='Answer anyway').click();true")
        assert evaluate("document.querySelectorAll('.answer-panel input[type=checkbox]').length") == 2
        assert evaluate("document.querySelectorAll('.answer-panel input:checked').length") == 0
        evaluate("document.querySelectorAll('.answer-panel input[type=checkbox]').forEach(i=>i.click());[...document.querySelectorAll('.answer-panel button')].find(b=>b.textContent==='Save choices').click();true")
        wait("document.body.innerText.includes('Change the answer')")
        evaluate("[...document.querySelectorAll('.pane-detail button')].find(b=>b.textContent==='Change the answer').click();true")
        assert evaluate("document.querySelectorAll('.answer-panel input:checked').length")==2
        saved=api('GET','/questions/'+q['id'])[1]
        assert saved['answer']=='Northport, ZZ; Eastfield, ZZ' and saved['applied']
        system.dispatch('fill','job-one')
        assert not system.record('job-one')['ruling'].get('submit_approved_at')
    finally:
        reader.command('open','about:blank')
        server.shutdown();server.server_close();thread.join()
