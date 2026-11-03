"""Exercise the complete website in the isolated loopback browser fixture."""
import json
import time

from runtime import CODE
from test_form_reader import reader


def test_job_inbox_detail_and_questions_render_without_feature_dependencies(reader):
    web = CODE / 'skills/jobs/examples/web'
    posting = {'id':'synthetic-role', 'company':'Example Company', 'title':'Test engineer',
               'status':'new', 'url':'https://careers.example.org/role'}
    boot = """
    window.__errors = [];
    window.addEventListener('error', e => window.__errors.push(e.message));
    window.addEventListener('unhandledrejection', e => window.__errors.push(String(e.reason)));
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
