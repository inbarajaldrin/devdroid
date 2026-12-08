"""Actual two-listener HTTP -> outbox -> local TLS/HTTP2 provider; no real account or push."""
import environment
import hashlib
import http.client
from http.server import ThreadingHTTPServer
import json
import os
import subprocess
from pathlib import Path
import threading

import pytest

import api_token
import notifications
import questions
import serve
from runtime import Refused, read_json, write_json
from test_phone_push import configured, enrollment
from workflow import Workflow

TOKEN = 'synthetic-current-phone-pairing'


@pytest.fixture
def public_phone(configured, monkeypatch):
    service, boundary = configured
    root = service.root
    monkeypatch.delenv('CAREER_TOKEN_PATH', raising=False)
    selected = root / '.private/api_token'
    selected.write_text(TOKEN + '\n'); selected.chmod(0o600)
    monkeypatch.setattr(serve, 'TOKEN_PATH', selected)
    class NoText:
        def send(self, *args, **kwargs): pytest.fail('WhatsApp is disabled; no transport may run')
    workflow = Workflow(root, browser=object(), agents=object(), text=NoText())
    (root/'data/postings').mkdir(parents=True)
    (root/'data/questions').mkdir(parents=True)
    store = serve.Store(root/'data/postings', root/'data/applications'); store._workflow = workflow
    attrs = dict(store=store, token=TOKEN, files_root=root, deliver=False,
                 qpaths=questions.Paths(root/'data/questions', root/'data/postings',root/'profile.yml',root/'data/applications'),
                 _auth_fails={})
    handlers = [type('PhoneAPI', (serve.Handler,), dict(attrs)), type('PhoneLink', (serve.LinkPageHandler,), dict(attrs))]
    servers = [ThreadingHTTPServer(('127.0.0.1',0), handler) for handler in handlers]
    threads = [threading.Thread(target=lambda server=server: server.serve_forever(poll_interval=.01),daemon=True) for server in servers]
    for thread in threads: thread.start()
    def request(method, path, body=None, *, listener=0, token=TOKEN, raw=None):
        connection = http.client.HTTPConnection('127.0.0.1',servers[listener].server_port,timeout=10)
        connection.request(method,path,body=raw if raw is not None else json.dumps(body) if body is not None else None,
                           headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        response=connection.getresponse();data=response.read();connection.close()
        return response.status,json.loads(data)
    def provider(argv, **kwargs):
        rows=read_json(root/'data/notifications.json')
        assert rows[-1]['phone']['state']=='attempting'
        assert rows[-1]['phone_event_id'] and rows[-1]['kind']
        return boundary(argv,**kwargs)
    monkeypatch.setattr(notifications,'provider_run',provider)
    yield root,service,boundary,workflow,request,handlers
    for server in servers: server.shutdown();server.server_close()
    for thread in threads: thread.join()


def snapshot(root):
    return {str(path.relative_to(root)):(path.read_bytes(),path.stat().st_mode,path.stat().st_mtime_ns,path.stat().st_ino)
            for path in root.rglob('*') if path.is_file()}


def test_auth_first_two_listeners_exact_routes_get_readonly_and_no_provider_before_enroll(public_phone):
    root,service,boundary,workflow,request,handlers=public_phone
    before=snapshot(root)
    for listener in (0,1):
        for mount in ('/api','/web/api'):
            path=mount+'/phone/push/config'
            assert request('GET',path,listener=listener,token='wrong')[0]==401
            assert request('POST',mount+'/phone/push/enroll',{},listener=listener,token='wrong')[0]==401
            status,value=request('GET',path,listener=listener)
            assert status==200 and value['enabled'] and value['topic']=='org.fixture.careerapp'
    assert snapshot(root)==before and not boundary.calls
    row=workflow.receipt('Private job title and answer stay local.',kind='question')
    assert row['state']=='disabled' and row['phone']['state']=='no-devices'
    assert not boundary.calls and not (root/'.private'/api_token.REFERENCE).exists()


@pytest.mark.parametrize('custom', [False,True])
def test_public_enroll_to_real_provider_independent_of_whatsapp_and_current_server_path(public_phone,monkeypatch,custom):
    root,service,boundary,workflow,request,handlers=public_phone
    selected=root/'.private/api_token'
    if custom:
        selected=root/'custom-private-token';selected.write_text(TOKEN);selected.chmod(0o600)
        (root/'.private/api_token').unlink()
        monkeypatch.setattr(serve,'TOKEN_PATH',selected)
    body=enrollment()
    status,receipt=request('POST','/api/phone/push/enroll',body,listener=1)
    assert status==200 and receipt['generation']==1
    reference=read_json(root/'.private'/api_token.REFERENCE)
    assert reference==dict(version=1,path=str(selected)) and api_token.read(root)==TOKEN
    assert service.registry.stat().st_mode&0o077==0
    assert read_json(service.registry)['devices'][body['installation_id']]['principal']==hashlib.sha256(TOKEN.encode()).hexdigest()
    row=workflow.receipt('Sensitive company, person and CV details.',kind='question')
    assert row['state']=='disabled' and row['phone']['state']=='accepted'
    assert row['phone_event_id']==read_json(root/'data/notifications.json')[-1]['phone_event_id']
    actual=boundary.replies[0]['fixture']['requests'][0]
    assert actual['protocol']=='h2' and actual['signature_verified']
    assert actual['payload']['career']==dict(version=1,route='questions',enrollment_id=receipt['enrollment_id'])
    encoded=json.dumps(actual['payload'])
    assert all(secret not in encoded for secret in ('Sensitive','company',TOKEN,body['device_token'],row['phone_event_id']))
    before=snapshot(root);assert request('GET','/web/api/phone/push/config')[0]==200;assert snapshot(root)==before
    assert request('POST','/api/phone/push/disable',dict(version=1,installation_id=body['installation_id'],generation=2))[0]==200
    assert workflow.receipt('After disable.',kind='question')['phone']['state']=='no-devices'
    assert len(boundary.calls)==1


@pytest.mark.parametrize('change', ['principal','path','extra','bool-version','bool-generation','bad-authorization','not-object'])
def test_invalid_enrollment_never_binds_token_path_or_reaches_provider(public_phone,change):
    root,service,boundary,workflow,request,handlers=public_phone
    body=enrollment()
    if change in ('principal','path','extra'):body[change]='client-cannot-choose-authority'
    elif change=='bool-version':body['version']=True
    elif change=='bool-generation':body['generation']=True
    elif change=='bad-authorization':body['authorization']='denied'
    else:body=[]
    before=snapshot(root)
    assert request('POST','/web/api/phone/push/enroll',body)[0] in (400,409)
    assert snapshot(root)==before and not boundary.calls


def test_token_rotation_filters_old_principal_until_fresh_public_enrollment(public_phone):
    root,service,boundary,workflow,request,handlers=public_phone
    body=enrollment();first=request('POST','/api/phone/push/enroll',body)[1]
    assert workflow.receipt('Before rotation.',kind='question')['phone']['accepted']==1
    new_token='synthetic-rotated-pairing'
    (root/'.private/api_token').write_text(new_token)
    for handler in handlers:handler.token=new_token
    assert request('GET','/api/phone/push/config')[0]==401
    assert request('GET','/api/phone/push/config',token=new_token)[0]==200
    assert workflow.receipt('Old phone must not receive this.',kind='question')['phone']['state']=='no-devices'
    assert len(boundary.calls)==1
    body.update(generation=2,device_token='cd'*32)
    code,new=request('POST','/api/phone/push/enroll',body,token=new_token)
    assert code==200 and new['enrollment_id']!=first['enrollment_id']
    assert workflow.receipt('New pairing.',kind='question')['phone']['accepted']==1
    assert len(boundary.calls)==2


def test_uncertain_outbox_event_is_durable_and_never_replayed(public_phone):
    root,service,boundary,workflow,request,handlers=public_phone
    assert request('POST','/api/phone/push/enroll',enrollment())[0]==200
    boundary.lose=True
    row=workflow.receipt('Lost provider acknowledgment.',kind='question')
    assert row['phone']['state']=='unconfirmed' and row['phone_event_id']
    boundary.lose=False
    assert notifications.deliver_phone(root,read_json(root/'data/notifications.json')[-1])==row['phone']
    assert len(boundary.calls)==1 and len(boundary.replies[0]['fixture']['requests'])==1
    assert notifications.status(root)['phone']['issues']


@pytest.mark.parametrize('change', ['missing-target','unsafe-target','target-symlink','target-fifo','ref-symlink','corrupt-ref','extra-ref','bool-version','invalid-path'])
def test_selected_reference_failure_holds_without_fallback_or_token_creation(public_phone,monkeypatch,change):
    root,service,boundary,workflow,request,handlers=public_phone
    selected=root/'custom-token';selected.write_text(TOKEN);selected.chmod(0o600)
    monkeypatch.setattr(serve,'TOKEN_PATH',selected)
    assert request('POST','/api/phone/push/enroll',enrollment())[0]==200
    reference=root/'.private'/api_token.REFERENCE
    if change=='missing-target':selected.unlink()
    elif change=='unsafe-target':selected.chmod(0o644)
    elif change=='target-symlink':selected.unlink();selected.symlink_to(root/'.private/api_token')
    elif change=='target-fifo':selected.unlink();os.mkfifo(selected,0o600)
    elif change=='ref-symlink':reference.unlink();reference.symlink_to(root/'.private/apns.json')
    elif change=='corrupt-ref':reference.write_text('{broken')
    elif change=='bool-version':write_json(reference,dict(version=True,path=str(selected)))
    elif change=='invalid-path':write_json(reference,dict(version=1,path='/invalid\0token'))
    else:write_json(reference,dict(version=1,path=str(selected),principal='invented'))
    # The canonical token still matches. Falling back would incorrectly dispatch the enrolled phone.
    row=workflow.receipt('Must hold rather than use another token path.',kind='question')
    assert row['phone']['state']=='held' and row['phone']['code']=='PHONE_PUSH_TOKEN'
    assert not boundary.calls


def test_explicit_token_path_priority_and_binding_mismatch_never_creates_alternate(public_phone,monkeypatch):
    root,service,boundary,workflow,request,handlers=public_phone
    selected=root/'explicit-token';selected.write_text(TOKEN);selected.chmod(0o600)
    monkeypatch.setenv('CAREER_TOKEN_PATH',str(selected))
    before=snapshot(root)
    with pytest.raises(Refused):api_token.bind(root,serve.TOKEN_PATH,expected_token=TOKEN)
    assert snapshot(root)==before
    monkeypatch.setattr(serve,'TOKEN_PATH',selected)
    assert request('POST','/api/phone/push/enroll',enrollment())[0]==200
    assert api_token.path(root)==selected
    selected.unlink()
    assert workflow.receipt('Missing explicit token.',kind='question')['phone']['state']=='held'
    assert not selected.exists() and not boundary.calls


def test_wrong_current_token_file_cannot_bind_or_create_new_pairing(public_phone):
    root,service,boundary,workflow,request,handlers=public_phone
    (root/'.private/api_token').write_text('different-token')
    status,result=request('POST','/api/phone/push/enroll',enrollment())
    assert status==409 and result['code']=='PHONE_PUSH_TOKEN'
    assert not (root/'.private'/api_token.REFERENCE).exists() and not boundary.calls


def test_same_generation_enrollment_recovers_unconfirmed_path_binding_without_new_identity(public_phone):
    root,service,boundary,workflow,request,handlers=public_phone
    selected=root/'.private/api_token';selected.write_text('file-not-yet-matching-server')
    body=enrollment()
    assert request('POST','/api/phone/push/enroll',body)[0]==409
    pending=read_json(service.registry)['devices'][body['installation_id']]
    assert workflow.receipt('Unconfirmed path binding.',kind='question')['phone']['state']=='no-devices'
    selected.write_text(TOKEN)
    status,receipt=request('POST','/api/phone/push/enroll',body)
    assert status==200 and receipt['generation']==1 and receipt['enrollment_id']==pending['enrollment_id']
    assert request('POST','/api/phone/push/enroll',body)[1]==receipt
    assert api_token.read(root)==TOKEN and not boundary.calls


@pytest.mark.parametrize('change', ['extra-principal','extra-path','bool-generation','old-generation','bool-version'])
def test_invalid_disable_does_not_rebind_or_retire_valid_enrollment(public_phone,change):
    root,service,boundary,workflow,request,handlers=public_phone
    body=enrollment();assert request('POST','/api/phone/push/enroll',body)[0]==200
    disable=dict(version=1,installation_id=body['installation_id'],generation=2)
    if change=='extra-principal':disable['principal']='invented'
    elif change=='extra-path':disable['path']='/not/a/server/choice'
    elif change=='bool-generation':disable['generation']=True
    elif change=='old-generation':disable['generation']=1
    else:disable['version']=True
    before=snapshot(root)
    assert request('POST','/api/phone/push/disable',disable)[0] in (400,409)
    assert snapshot(root)==before and read_json(service.registry)['devices'][body['installation_id']]['active']
    assert not boundary.calls


def test_health_and_readiness_expose_pure_build_plan_without_claiming_os_delivery(public_phone):
    root,service,boundary,workflow,request,handlers=public_phone
    before=snapshot(root)
    health=request('GET','/api/health')[1]
    ready=request('GET','/web/api/screens/readiness',listener=1)[1]
    assert health['build_configuration']['requires_build'] is True
    assert ready['build_configuration']==health['build_configuration']
    assert ready['ready'] is False and ready['requires_shell_install'] is True
    assert snapshot(root)==before and not boundary.calls


def test_doctor_reports_same_build_mismatch_with_only_injected_processes(public_phone):
    import doctor
    root,service,boundary,workflow,request,handlers=public_phone
    before=snapshot(root);calls=[]
    def command(argv,**kwargs):
        calls.append(argv)
        output='v24.0.0' if argv==['node','--version'] else 'Xcode fixture' if argv==['xcodebuild','-version'] else ''
        return subprocess.CompletedProcess(argv,0,output,'')
    result=doctor.inspect(root,offline=True,run=command)
    row=next(row for row in result['checks'] if row['check']=='phone build configuration')
    assert row['ok'] is False and 'reviewed rebuild' in row['detail']
    assert not result['live_verified'] and snapshot(root)==before and not boundary.calls


@pytest.mark.parametrize('phone_outcome', ['accepted','uncertain','disabled'])
def test_whatsapp_choice_and_outcome_are_independent_of_phone(public_phone,monkeypatch,phone_outcome):
    from integrations import Text
    root,service,boundary,workflow,request,handlers=public_phone
    assert request('POST','/api/phone/push/enroll',enrollment())[0]==200
    settings=read_json(root/'settings.json');settings.update(notifications='Enabled',notification_group={'id':'synthetic-only@g.us'})
    if phone_outcome=='disabled':settings['phone_push']['enabled']=False
    write_json(root/'settings.json',settings)
    if phone_outcome=='uncertain':boundary.lose=True
    entry=root/'text-fixture.cjs';entry.write_text('// process boundary only; never executed')
    monkeypatch.setenv('TEXT_SCRIPT',str(entry))
    messages=[]
    def text_run(argv,**kwargs):
        messages.append(argv)
        assert argv[:4]==['node',str(entry),'send','synthetic-only@g.us']
        return json.dumps(dict(ok=True,id='synthetic-text-receipt'))
    workflow.text=Text(runner=text_run)
    row=workflow.receipt('Separate selected WhatsApp message.',kind='question')
    assert row['state']=='sent' and len(messages)==1
    assert row['phone']['state']==('unconfirmed' if phone_outcome=='uncertain' else phone_outcome)
    assert len(boundary.calls)==(0 if phone_outcome=='disabled' else 1)


def test_configured_kinds_keep_native_fixed_routes_and_question_entry_uses_question_kind(public_phone):
    root,service,boundary,workflow,request,handlers=public_phone
    settings=read_json(root/'settings.json')
    settings['phone_push']['kinds']=['question','daily-summary','application-review','submission']
    write_json(root/'settings.json',settings)
    assert request('POST','/api/phone/push/enroll',enrollment())[0]==200
    for kind in ('daily-summary','application-review','submission'):
        assert workflow.receipt('Private event detail.',kind=kind)['phone']['state']=='accepted'
    assert questions.notify('Question text stays local.',root=root)
    assert read_json(root/'data/notifications.json')[-1]['kind']=='question'
    assert [reply['fixture']['requests'][0]['payload']['career']['route'] for reply in boundary.replies]==['today','questions','applied','questions']
    assert workflow.receipt('Not selected by the user.',kind='chat')['phone']['state']=='filtered'
    assert len(boundary.calls)==4
