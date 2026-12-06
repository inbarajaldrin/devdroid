"""Actual Swift/Foundation and authenticated local intake; no app build, signing or device."""
import environment
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

import build_app
import screens
import intake
import serve
from runtime import read_json, write_json, Refused
from test_workflow import system
from test_build_app import push_build

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'base/app'
EXAMPLE = ROOT / 'skills/jobs/examples/app'


@pytest.fixture(scope='module')
def inbox_binary(tmp_path_factory):
    binary = tmp_path_factory.mktemp('share-foundation') / 'inbox'
    subprocess.run(['swiftc', '-parse-as-library', '-swift-version', '5', '-strict-concurrency=complete',
        '-warnings-as-errors', *map(str, sorted((APP/'Sources/Shared').glob('*.swift'))),
        str(APP/'Sources/IncomingLinkDelivery.swift'), str(APP/'Sources/IncomingLinkHTTP.swift'),
        str(ROOT/'fixtures/incoming-share/inbox.swift'), '-o', str(binary)],
        check=True, capture_output=True, text=True)
    return binary


@pytest.mark.parametrize('mode', ['provider', 'storage', 'post-failure', 'cleanup-retry', 'success', 'unpaired', 'switch', 'revision', 'lost', 'malformed'])
def test_actual_provider_queue_and_delivery_invariants(inbox_binary, tmp_path, mode):
    result = subprocess.run([str(inbox_binary), mode, str(tmp_path)], capture_output=True, text=True, check=True, timeout=30)
    assert mode + ' passed' in result.stdout
    for path in (tmp_path/'group').rglob('*.json'):
        value = json.loads(path.read_text())
        if value: assert set(value) == {'version', 'id', 'url', 'createdAt'}
        assert 'pairing' not in path.read_text() and 'token' not in path.read_text()


def test_cross_process_posts_preserve_every_item_and_deduplicate_same_url(inbox_binary, tmp_path):
    urls = ['https://jobs.example.org/' + str(i) for i in range(6)] * 2
    children = [subprocess.Popen([str(inbox_binary), 'enqueue', str(tmp_path), url], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True) for url in urls]
    for child in children:
        out, err = child.communicate(timeout=30)
        assert child.returncode == 0, (out, err)
    rows = [json.loads(p.read_text()) for p in (tmp_path/'group/IncomingLinks').glob('*.json')]
    assert len(rows) == 6 and {row['url'] for row in rows} == set(urls)


@pytest.mark.parametrize('url', ['file:///tmp/cv.pdf', 'careerapp://pair?token=secret', 'https://user:pw@jobs.example.org/',
                               'https://jobs.example.org/?API_KEY=private', 'https://localhost/job'])
def test_unsafe_url_is_never_queued(inbox_binary, tmp_path, url):
    result = subprocess.run([str(inbox_binary), 'enqueue', str(tmp_path), url], capture_output=True, text=True)
    assert result.returncode != 0
    assert not list(tmp_path.rglob('*.json'))


@pytest.mark.parametrize('listener', [serve.Handler, serve.LinkPageHandler])
def test_real_http_lost_ack_original_url_retry_duplicate_disabled_and_auth(inbox_binary, tmp_path, system, monkeypatch, listener):
    workflow = system
    root, browser, agents = workflow.root, workflow.browser, workflow.agents
    token = 'share-fixture-token'
    monkeypatch.setattr(serve.Handler, 'token', token, raising=False)
    monkeypatch.setattr(serve.Handler, 'store', serve.Store(root/'data/postings', root/'data/applications'), raising=False)
    serve.Handler.store._workflow = workflow
    monkeypatch.setattr(serve.Handler, 'deliver', False)
    monkeypatch.setattr(serve.Handler, 'log_message', lambda *a: None)
    final = ['https://employer.example.org/first']
    calls = []
    def public_head(url):
        calls.append(url)
        return {"status": 200, "url": final[0]}
    monkeypatch.setattr(intake, 'check_link', public_head) # Only external public network boundary.
    intake.configure(workflow, 'forwarded', enabled=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), listener)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    endpoint = f'http://127.0.0.1:{server.server_port}/web/api/intake'
    url = 'https://jobs.example.org/original?role=42'
    state = tmp_path/'phone'
    def run(mode, secret=token):
        return subprocess.run([str(inbox_binary), mode, str(state), url, endpoint, secret],
                              check=True, capture_output=True, text=True, timeout=30).stdout
    try:
        before = set((root/'data/postings').glob('*.json'))
        assert 'held:' in run('http-lost')
        new = set((root/'data/postings').glob('*.json')) - before
        assert len(new) == 1
        posting = read_json(next(iter(new)))
        assert posting['posting']['apply_url'] == url
        final[0] = 'https://employer.example.org/changed'
        assert 'delivered' in run('http')
        assert set((root/'data/postings').glob('*.json')) - before == new
        assert calls == [url, url]
        events = read_json(root/'data/intake.json', [])
        assert [e['state'] for e in events[-2:]] == ['accepted', 'duplicate']
        assert len({e['posting_id'] for e in events[-2:]}) == 1
        intake.configure(workflow, 'forwarded', enabled=False)
        assert 'held:' in run('http')
        assert list((state/'group/IncomingLinks').glob('*.json'))
        assert 'held:' in run('http', 'wrong')
        assert calls == [url, url]
        assert not browser.opened and not browser.writes and not browser.clicks and not agents.tasks
        assert not list((root/'.private/current-requests').glob('*.json'))
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)


def test_paired_intake_client_never_follows_redirect_or_forwards_credentials(inbox_binary, tmp_path):
    requests = []
    class Redirect(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_POST(self):
            requests.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            self.send_response(307)
            self.send_header('Location', '/unexpected')
            self.send_header('Content-Length', '0')
            self.end_headers()
    server = ThreadingHTTPServer(('127.0.0.1', 0), Redirect)
    thread = threading.Thread(target=server.serve_forever, daemon=True);thread.start()
    url='https://jobs.example.org/original'
    try:
        result=subprocess.run([str(inbox_binary),'http',str(tmp_path),url,
            f'http://127.0.0.1:{server.server_port}/api/intake','fixture-secret'],
            capture_output=True,text=True,check=True,timeout=30)
        assert 'held:' in result.stdout
        assert len(requests)==1 and requests[0][0]=='/api/intake'
        assert requests[0][1]['Authorization']=='Bearer fixture-secret'
        assert requests[0][2]=={'url':url,'channel':'forwarded'}
        assert list((tmp_path/'group/IncomingLinks').glob('*.json'))
        assert all('fixture-secret' not in p.read_text() for p in tmp_path.rglob('*.json'))
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)


def test_shared_artifacts_are_identical_and_extension_contains_no_host_authority():
    paths = ['Sources/Shared', 'Sources/ShareExtension', 'Resources/ShareExtension']
    for directory in paths:
        for file in (APP/directory).rglob('*'):
            if file.is_file(): assert file.read_bytes() == (EXAMPLE/file.relative_to(APP)).read_bytes()
    for name in ('IncomingLinks.swift', 'IncomingLinkDelivery.swift', 'IncomingLinkHTTP.swift', 'Pairing.swift'):
        assert (APP/'Sources'/name).read_bytes() == (EXAMPLE/'Sources'/name).read_bytes()
    extension = '\n'.join(p.read_text() for d in ('Sources/Shared', 'Sources/ShareExtension')
                          for p in (APP/d).rglob('*.swift'))
    for forbidden in ('PairingStore', 'Keychain', 'URLSession', 'UIApplication.shared', 'openURL', 'performSelector'):
        assert forbidden not in extension
    controller = (APP/'Sources/ShareExtension/ShareViewController.swift').read_text()
    assert controller.index('.enqueue(sharedURL)') < controller.index('.completeRequest(')


def test_ios_host_and_extension_typecheck_only(tmp_path):
    sdk = subprocess.run(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], check=True,
                         capture_output=True, text=True).stdout.strip()
    for app, target in ((APP, 'host'), (APP, 'extension'), (EXAMPLE, 'host')):
        files = sorted((app/'Sources').rglob('*.swift'))
        files = [p for p in files if ('ShareExtension' in p.parts) == (target == 'extension') or
                 (target == 'extension' and 'Shared' in p.parts)] if target == 'extension' else [p for p in files if 'ShareExtension' not in p.parts]
        command = ['xcrun', 'swiftc', '-typecheck', '-parse-as-library', '-swift-version', '5',
                   '-strict-concurrency=complete', '-sdk', sdk, '-target', 'arm64-apple-ios17.0-simulator',
                   '-module-cache-path', str(tmp_path/'modules')]
        if target == 'extension': command += ['-application-extension']
        result = subprocess.run([*command, *map(str, files)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('push', [True, False])
def test_selected_share_build_is_conditional_and_entitlements_are_per_target(push_build, push, monkeypatch):
    root, source, settings, boundary = push_build
    settings['phone_push']['enabled'] = push
    settings['phone_share'] = dict(enabled=True, app_group_id='group.org.fixture.careerapp')
    write_json(root/'settings.json', settings)
    monkeypatch.setenv('CODE_SIGN_ENTITLEMENTS', 'ambient-push.entitlements')
    monkeypatch.setenv('CAREER_SHARE_APP_GROUP', 'group.unrelated')
    original = {p.relative_to(source): p.read_bytes() for p in source.rglob('*') if p.is_file()}
    selected = build_app.plan(root)
    assert selected['configuration']['selected_targets'] == ['Career', 'CareerShare']
    assert not (root/'.private').exists()
    result = build_app.build(root, run=boundary)
    capture = boundary.archives[0]
    assert capture['spec']['include'] == [dict(path='Sources/ShareExtension/project.yml', relativePaths=False)]
    assert capture['share_spec']['targets']['Career']['dependencies'] == [dict(target='CareerShare', embed=True, link=False)]
    assert 'CODE_SIGN_ENTITLEMENTS' not in capture['env'] and 'CAREER_SHARE_APP_GROUP' not in capture['env']
    assert not any(arg.startswith('CODE_SIGN_ENTITLEMENTS=') for arg in capture['argv'])
    groups = {'com.apple.security.application-groups': ['group.org.fixture.careerapp']}
    assert capture['share_entitlement'] == groups
    assert capture['host_entitlement'] == {**groups, **({'aps-environment':'development'} if push else {})}
    assert capture['share_spec']['targets']['CareerShare']['settings']['base']['CAREER_SHARE_APP_GROUP'] == 'group.org.fixture.careerapp'
    assert result['build']['build_configuration_hash'] == selected['build_configuration_hash']
    assert {p.relative_to(source): p.read_bytes() for p in source.rglob('*') if p.is_file()} == original
    assert not build_app.plan(root)['requires_build']


@pytest.mark.parametrize('policy', [None, {'enabled':False}, {'enabled':False,'app_group_id':'unselected'}])
def test_share_absent_or_disabled_needs_no_group_and_generates_only_host(push_build, policy):
    root, source, settings, boundary = push_build
    if policy is not None: settings['phone_share'] = policy
    write_json(root/'settings.json', settings)
    selected = build_app.plan(root)
    assert selected['configuration']['phone_share'] == {'enabled':False}
    assert selected['configuration']['selected_targets'] == ['Career']
    build_app.build(root,run=boundary)
    capture = boundary.archives[0]
    assert 'include' not in capture['spec'] and set(capture['spec']['targets']) == {'Career'}
    assert 'CareerShareAppGroup' not in capture['info']
    settings['phone_share'] = {'enabled':False};write_json(root/'settings.json',settings)
    assert build_app.plan(root)['build_configuration_hash'] == selected['build_configuration_hash']


@pytest.mark.parametrize('policy', [{'enabled':True}, {'enabled':True,'app_group_id':'group.another'}, {'enabled':'true'}])
def test_bad_share_configuration_never_runs_xcode_and_only_holds_phone(push_build, policy):
    root, source, settings, boundary = push_build
    settings['phone_share']=policy;write_json(root/'settings.json',settings)
    with pytest.raises(Refused): build_app.build(root,run=boundary)
    assert not boundary.calls and not (root/'.private/phone/build-number').exists()
    ready = screens.readiness(root,require_phone=False)
    assert ready['ready'] and ready['web_ready'] and not ready['phone_ready']
    assert ready['build_configuration_error'] == 'PHONE_SHARE_BUILD'


def test_configuration_only_change_invalidates_readiness_before_build_and_until_install(push_build):
    root,source,settings,boundary=push_build
    first=build_app.build(root,run=boundary)
    shell=first['build']['shell_hash']
    write_json(root/'.private/phone/deploy-state.json',dict(installed_build=1,installed_shell_hash=shell))
    assert screens.readiness(root)['phone_ready']
    settings['phone_share']=dict(enabled=True,app_group_id='group.org.fixture.careerapp')
    write_json(root/'settings.json',settings)
    ready=screens.readiness(root)
    assert not ready['phone_ready'] and ready['configuration_changed'] and not ready['shell_changed']
    assert ready['requires_shell_install'] and ready['build_configuration_error'] is None
    assert screens.readiness(root,require_phone=False)['ready']
    second=build_app.build(root,run=boundary)
    assert second['build']['shell_hash']==shell
    assert not screens.readiness(root)['phone_ready']
    write_json(root/'.private/phone/deploy-state.json',dict(installed_build=2,installed_shell_hash=shell))
    assert screens.readiness(root)['phone_ready']
    assert not screens.readiness(root)['configuration_changed']


def test_legacy_no_identity_host_receipt_compatible_but_partial_identity_never_waived(tmp_path):
    shell=screens.shell_hash()
    write_json(tmp_path/'data/ota/info.json',dict(build='7',shell_hash=shell))
    write_json(tmp_path/'.private/phone/deploy-state.json',dict(installed_build=7,installed_shell_hash=shell))
    assert screens.readiness(tmp_path)['phone_ready']
    assert screens.readiness(tmp_path)['build_configuration_hash'] is None
    write_json(tmp_path/'settings.json',dict(phone_share={'enabled':False, 'app_group_id':'unselected'}))
    assert screens.readiness(tmp_path)['phone_ready']
    write_json(tmp_path/'settings.json',dict(bundle_id_prefix='org.partial'))
    ready=screens.readiness(tmp_path,require_phone=False)
    assert ready['ready'] and not ready['phone_ready'] and ready['build_configuration_error']=='APPLE_SIGNING'
