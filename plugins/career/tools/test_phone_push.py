"""Actual provider HTTP2/TLS/ES256 on loopback; only the process/network boundary is injected."""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import uuid

import pytest

from phone_push import PhonePush
from runtime import Refused, read_json, write_json

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent / 'fixtures/phone-push/provider.mjs'
PRINCIPAL = hashlib.sha256(b'synthetic-paired-bearer').hexdigest()


@pytest.fixture
def configured(tmp_path):
    private = tmp_path / '.private'; private.mkdir(mode=0o700)
    key = private / 'provider.p8'
    subprocess.run(['openssl','genpkey','-algorithm','EC','-pkeyopt','ec_paramgen_curve:P-256','-out',str(key)],check=True,capture_output=True)
    key.chmod(0o600)
    cert, tls_key = tmp_path/'server.crt', tmp_path/'server.key'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(tls_key),
        '-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,capture_output=True)
    write_json(tmp_path/'settings.json',dict(apple_team_id='TEAMTEST01',bundle_id_prefix='org.fixture',
        notifications='Disabled', phone_push=dict(enabled=True,kinds=['question','daily-summary'],sound=False,
        environment='development',topic='org.fixture.careerapp')))
    write_json(private/'apns.json',dict(team_id='TEAMTEST01',key_id='KEYTEST001',private_key_path=str(key)))
    class Boundary:
        def __init__(self):self.calls=[];self.replies=[];self.mode='accepted';self.lose=False
        def __call__(self,argv,**kwargs):
            command=json.loads(kwargs['input']);self.calls.append(command)
            event=next(path for path in (private/'phone-push').glob('event-*.json')
                if set(read_json(path)['deliveries'])=={row['id'] for row in command['requests']})
            assert all(row['state']=='attempting' for row in read_json(event)['deliveries'].values())
            assert argv==['node',str(HERE/'phone-push.mjs')]
            result=subprocess.run(['node',str(FIXTURE),argv[1],str(cert),str(tls_key),self.mode],**kwargs)
            self.replies.append(json.loads(result.stdout))
            if self.lose:raise subprocess.TimeoutExpired(argv,65)
            return result
    boundary=Boundary()
    return PhonePush(tmp_path,run=boundary),boundary


def enrollment(**values):
    return dict(version=1,installation_id=str(uuid.uuid4()),generation=1,device_token='ab'*32,
                topic='org.fixture.careerapp',environment='development',authorization='authorized',**values)


def test_actual_http2_signed_private_generic_alert_and_stable_provider_token_cache(configured):
    service,boundary=configured;body=enrollment()
    public=service.enroll(body,principal=PRINCIPAL)
    assert public['state']=='enrolled' and 'device_token' not in public
    first=service.deliver('event-one','question','questions',principal=PRINCIPAL)
    assert first['state']=='accepted' and first['accepted']==1
    request=boundary.replies[0]['fixture']['requests'][0]
    assert request['protocol']=='h2' and request['signature_verified']
    assert request['authority']=='api.sandbox.push.apple.com' and request['path']=='/3/device/'+body['device_token']
    assert request['payload']==dict(aps=dict(alert=dict(title='Career',body='Career has updates. Open the app to view them.')),
        career=dict(version=1,route='questions',enrollment_id=public['enrollment_id']))
    assert not any(value in json.dumps(request['payload']) for value in (PRINCIPAL,body['device_token'],'event-one'))
    service.deliver('event-two','question','home',principal=PRINCIPAL)
    assert boundary.replies[1]['fixture']['requests'][0]['authorization_sha256']==request['authorization_sha256']
    assert boundary.replies[1]['fixture']['requests'][0]['payload']['career']['route']=='today'
    assert service.deliver('event-one','question','questions',principal=PRINCIPAL)==first
    assert len(boundary.calls)==2


@pytest.mark.parametrize('mode', ['drop','wrong-id','lost-process-reply'])
def test_uncertain_provider_never_replays_same_event(configured,mode):
    service,boundary=configured;service.enroll(enrollment(),principal=PRINCIPAL)
    boundary.mode='accepted' if mode=='lost-process-reply' else mode
    boundary.lose=mode=='lost-process-reply'
    report=service.deliver('uncertain','question','questions',principal=PRINCIPAL)
    assert report['state']=='unconfirmed' and report['unconfirmed']==1
    assert len(boundary.replies[0]['fixture']['requests'])==1
    assert service.deliver('uncertain','question','questions',principal=PRINCIPAL)==report
    assert len(boundary.calls)==1


def test_token_rotation_disable_tombstone_and_stale_enrollment_cannot_reenable(configured):
    service,boundary=configured;body=enrollment()
    first=service.enroll(body,principal=PRINCIPAL)
    assert service.enroll(body,principal=PRINCIPAL)==first
    service.disable(body['installation_id'],generation=2,principal=PRINCIPAL)
    with pytest.raises(Refused) as error:service.enroll(body,principal=PRINCIPAL)
    assert error.value.code=='PHONE_PUSH_STALE'
    assert service.deliver('disabled','question','questions',principal=PRINCIPAL)['state']=='no-devices'
    body.update(generation=3,device_token='cd'*40)
    renewed=service.enroll(body,principal=PRINCIPAL)
    assert renewed['enrollment_id']!=first['enrollment_id']
    with pytest.raises(Refused):service.disable(body['installation_id'],generation=2,principal=PRINCIPAL)
    assert not boundary.calls


def test_apns_unregister_retires_only_current_token(configured):
    service,boundary=configured;body=enrollment();service.enroll(body,principal=PRINCIPAL)
    boundary.mode='unregistered'
    assert service.deliver('invalid','question','questions',principal=PRINCIPAL)['state']=='rejected'
    row=read_json(service.registry)['devices'][body['installation_id']]
    assert not row['active'] and 'device_token' not in row
    assert service.deliver('after-invalid','question','questions',principal=PRINCIPAL)['state']=='no-devices'
    assert len(boundary.calls)==1


@pytest.mark.parametrize('change', ['missing','disabled','filtered','different-principal'])
def test_preferences_and_principal_filter_before_any_provider_call(configured,change):
    service,boundary=configured;service.enroll(enrollment(),principal=PRINCIPAL)
    settings=read_json(service.root/'settings.json')
    if change=='missing':settings.pop('phone_push')
    elif change=='disabled':settings['phone_push']['enabled']=False
    write_json(service.root/'settings.json',settings)
    report=service.deliver('filtered','notice' if change=='filtered' else 'question','questions',
        principal='0'*64 if change=='different-principal' else PRINCIPAL)
    assert report['state'] in ('not-configured','disabled','filtered','no-devices') and not boundary.calls


@pytest.mark.parametrize('change', ['principal','topic','environment','authorization','generation','extra'])
def test_invalid_enrollment_cannot_change_registry(configured,change):
    service,boundary=configured;body=enrollment();principal=PRINCIPAL
    if change=='principal':principal='supplied-by-client'
    elif change=='generation':body['generation']=True
    elif change=='extra':body['principal']=PRINCIPAL
    else:body[change]='invalid'
    with pytest.raises(Refused):service.enroll(body,principal=principal)
    assert not service.registry.exists() and not boundary.calls


@pytest.mark.parametrize('change', ['symlink', 'public-mode', 'corrupt'])
def test_private_registry_failure_cannot_dispatch(configured, change):
    service,boundary=configured;service.enroll(enrollment(),principal=PRINCIPAL)
    if change=='symlink':
        other=service.root/'other.json';other.write_bytes(service.registry.read_bytes())
        service.registry.unlink();service.registry.symlink_to(other)
    elif change=='public-mode':service.registry.chmod(0o644)
    else:service.registry.write_text('{malformed')
    with pytest.raises(Refused):service.deliver('private-failure','question','questions',principal=PRINCIPAL)
    assert not boundary.calls


def test_unknown_disable_is_durable_tombstone_and_equal_generation_cannot_disable(configured):
    service,boundary=configured;body=enrollment()
    service.disable(body['installation_id'],generation=2,principal=PRINCIPAL)
    with pytest.raises(Refused):service.enroll(body,principal=PRINCIPAL)
    body['generation']=3;service.enroll(body,principal=PRINCIPAL)
    before=service.registry.read_bytes()
    with pytest.raises(Refused):service.disable(body['installation_id'],generation=3,principal=PRINCIPAL)
    assert service.registry.read_bytes()==before and not boundary.calls


@pytest.mark.parametrize('change', ['team','sound','topic','environment','key-permission'])
def test_configuration_requires_explicit_existing_identity_and_preferences(configured,change):
    service,boundary=configured;settings=read_json(service.root/'settings.json')
    if change=='team':settings['apple_team_id']='OTHERTEAM1'
    elif change=='sound':settings['phone_push'].pop('sound')
    elif change=='key-permission':(service.root/'.private/provider.p8').chmod(0o644)
    else:settings['phone_push'][change]='invented'
    write_json(service.root/'settings.json',settings)
    with pytest.raises(Refused):service.configuration()
    assert not boundary.calls and not service.registry.exists()


def test_actual_two_device_fanout_deduplicates_rotated_token(configured):
    service,boundary=configured;first=enrollment();second=enrollment();second['device_token']='cd'*32
    service.enroll(first,principal=PRINCIPAL);service.enroll(second,principal=PRINCIPAL)
    report=service.deliver('two-phones','question','questions',principal=PRINCIPAL)
    assert report['accepted']==2 and len(boundary.replies[0]['fixture']['requests'])==2
    third=enrollment();service.enroll(third,principal=PRINCIPAL)
    assert not read_json(service.registry)['devices'][first['installation_id']]['active']
    assert service.deliver('rotated-phones','question','questions',principal=PRINCIPAL)['accepted']==2


def test_provider_cannot_claim_acceptance_without_matching_native_apns_receipt(configured):
    service,boundary=configured;service.enroll(enrollment(),principal=PRINCIPAL)
    def malformed(argv,**kwargs):
        command=json.loads(kwargs['input'])
        return subprocess.CompletedProcess(argv,0,json.dumps(dict(version=1,results=[
            dict(id=row['id'],state='accepted',status=200,apns_id='foreign') for row in command['requests']])),'')
    service.run=malformed
    report=service.deliver('bad-ack','question','questions',principal=PRINCIPAL)
    assert report['state']=='unconfirmed' and report['accepted']==0
    service.run=boundary
    assert service.deliver('bad-ack','question','questions',principal=PRINCIPAL)==report
    assert not boundary.calls
