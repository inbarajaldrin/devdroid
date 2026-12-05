"""Independent client storage shares one authenticated server read cursor."""
import environment
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time
import urllib.request

import serve
from runtime import read_json
from test_form_reader import reader
from test_workflow import system, api


@contextmanager
def child_tab(reader, package):
    endpoint = reader.env['CAREER_FIXTURE_CDP']
    request = urllib.request.Request(endpoint + '/json/new?about:blank', method='PUT')
    with urllib.request.urlopen(request) as response:
        target = json.load(response)['id']
    helper = Path(__file__).with_name('testing') / 'opencli_local.mjs'
    def command(verb, *args):
        result = subprocess.run(['node', str(helper), package, '--profile', 'fixture-context',
            'browser', '--session', 'chat-other-client', verb, *args, '--tab', target],
            env=dict(reader.env, CAREER_FIXTURE_TARGET=target), text=True, capture_output=True, check=True)
        envelope = json.loads(result.stdout)
        assert envelope['ok'] is True
        return envelope['data']
    try:
        yield target, command
    finally:
        command('tab', 'close', target)


def wait(command, expression):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        result = command('eval', expression)
        if result:
            return result
        time.sleep(.05)
    raise AssertionError([expression, command('eval', '({text:document.body.innerText,visibility:document.visibilityState})')])


def activate(reader, target, command):
    with urllib.request.urlopen(reader.env['CAREER_FIXTURE_CDP'] + '/json/activate/' + target) as response:
        assert response.status == 200
    wait(command, "document.visibilityState==='visible'")
    command('eval', "document.dispatchEvent(new Event('visibilitychange'));true")


def test_reading_on_one_client_clears_another_and_fresh_storage_keeps_server_state(reader, system, api, browser_dependencies):
    first = system.dispatch('chat', text='First shared agent reply', reply=True)
    servers = [ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler) for _ in range(2)]
    threads = [threading.Thread(target=server.serve_forever, daemon=True) for server in servers]
    for thread in threads:
        thread.start()
    try:
        with child_tab(reader, browser_dependencies['opencli']) as (other_target, other):
            own_target = reader.env['CAREER_FIXTURE_TARGET']
            for server, command, legacy in ((servers[0], reader.command, False), (servers[1], other, True)):
                command('open', f'http://127.0.0.1:{server.server_port}/web/')
                command('eval', "localStorage.clear();localStorage.setItem('careerapp.token','synthetic-api-token');" +
                        ("localStorage.setItem('careerapp.chat.seen:ic-api-token','9999');" if legacy else '') +
                        'location.reload();true')
                wait(command, "document.querySelector('#chat-badge')?.textContent==='1' && !document.querySelector('#chat-badge').hidden")
            assert not (system.root / '.private/chat-read.json').exists()
            activate(reader, own_target, reader.command)
            reader.command('eval', "document.querySelector('#chat-fab').click();true")
            wait(reader.command, "document.querySelector('#chat-body').textContent.includes('First shared agent reply')")
            wait(reader.command, "fetch('/web/api/chat/page',{headers:{Authorization:'Bearer synthetic-api-token'}}).then(r=>r.json()).then(r=>r.read_through===1)")
            assert api('GET', '/chat/page')[1]['read_through'] == first['n']
            reader.command('eval', "document.querySelector('#chat-close').click();true")
            activate(reader, other_target, other)
            wait(other, "document.querySelector('#chat-badge').hidden")
            assert other('eval', "document.querySelector('#chat-panel').hidden")

            second = system.dispatch('chat', text='New shared reply stays unread', reply=True)
            notifications = read_json(system.root / 'data/notifications.json')
            activate(reader, own_target, reader.command)
            wait(reader.command, "document.querySelector('#chat-badge').textContent==='1' && !document.querySelector('#chat-badge').hidden")
            activate(reader, other_target, other)
            wait(other, "document.querySelector('#chat-badge').textContent==='1' && !document.querySelector('#chat-badge').hidden")
            other('eval', "document.querySelector('#chat-fab').click();true")
            wait(other, "document.querySelector('#chat-body').textContent.includes('New shared reply stays unread')")
            wait(other, "fetch('/web/api/chat/page',{headers:{Authorization:'Bearer synthetic-api-token'}}).then(r=>r.json()).then(r=>r.read_through===2)")
            assert api('GET', '/chat/page')[1]['read_through'] == second['n']

            activate(reader, own_target, reader.command)
            wait(reader.command, "document.querySelector('#chat-badge').hidden")
            reader.command('eval', "localStorage.clear();localStorage.setItem('careerapp.token','synthetic-api-token');location.reload();true")
            wait(reader.command, "!document.querySelector('#chat-fab').hidden && document.querySelector('#chat-badge').hidden")
            assert reader.command('eval', "Object.keys(localStorage).filter(key=>key.startsWith('careerapp.chat.seen')).length") == 0
            assert read_json(system.root / 'data/notifications.json') == notifications
            assert not system.browser.opened and not system.browser.writes and not system.browser.clicks
            assert not (system.root / '.private/current-requests').exists()
    finally:
        reader.command('open', 'about:blank')
        for server in servers:
            server.shutdown(); server.server_close()
        for thread in threads:
            thread.join()


def test_pending_diagnostics_cannot_acknowledge_a_reply_before_it_renders(reader, system, api):
    first = system.dispatch('chat', text='Rendered first reply', reply=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        reader.command('open', f'http://127.0.0.1:{server.server_port}/web/')
        reader.command('eval', "localStorage.setItem('careerapp.token','synthetic-api-token');location.reload();true")
        wait(reader.command, "document.querySelector('#chat-badge')?.textContent==='1'")
        reader.command('eval', """(() => {
          const original=window.fetch.bind(window);window.readAttempts=[];
          window.fetch=async(url,options)=>{
            const path=String(url);
            if(path.endsWith('/chat/read')) {
              const target=JSON.parse(options.body);window.readAttempts.push(target.through);
              const response=await original(url,options);
              if(window.readAttempts.length===1) {
                window.ackWaiting=true;await new Promise(resolve=>window.releaseAck=resolve);
              }
              return response;
            }
            const response=await original(url,options);
            if(path.endsWith('/notifications') && window.delayDiagnostics) {
              window.diagnosticsWaiting=true;await new Promise(resolve=>window.releaseDiagnostics=resolve);
            }
            return response;
          };
          document.querySelector('#chat-fab').click();return true;
        })()""")
        wait(reader.command, 'window.ackWaiting===true')
        second = system.dispatch('chat', text='Reply awaiting actual rendering', reply=True)
        reader.command('eval', "window.delayDiagnostics=true;document.dispatchEvent(new Event('visibilitychange'));true")
        wait(reader.command, 'window.diagnosticsWaiting===true')
        assert not reader.command('eval', "document.querySelector('#chat-body').textContent.includes('Reply awaiting actual rendering')")
        reader.command('eval', 'window.releaseAck();new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))')
        assert reader.command('eval', 'window.readAttempts') == [first['n']]
        assert api('GET', '/chat/page')[1]['read_through'] == first['n']
        reader.command('eval', 'window.delayDiagnostics=false;window.releaseDiagnostics();true')
        wait(reader.command, "document.querySelector('#chat-body').textContent.includes('Reply awaiting actual rendering')")
        wait(reader.command, 'window.readAttempts.length===2')
        assert reader.command('eval', 'window.readAttempts') == [first['n'], second['n']]
        assert not system.browser.writes and not system.browser.clicks
    finally:
        reader.command('open', 'about:blank')
        server.shutdown(); server.server_close(); thread.join()
