"""Private APNs enrollment and durable delivery for the paired native shell.

The HTTP owner authenticates before calling configuration/enroll/disable and
supplies principal=SHA256(current authenticated bearer token), never a JSON field.
Only explicitly enabled phone_push policy authorizes delivery. Existing WhatsApp
preferences are independent. APNs acceptance is not evidence of device delivery.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import uuid

from runtime import Refused, assert_writable, locked, now, read_json, write_json

ROUTES = {'today', 'questions', 'applied'}
MAX_BYTES = 1024 * 1024


def hold(code, message):
    raise Refused('PHONE_PUSH_' + code, message)


def _hex(value, count):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{'+str(count)+'}', value) is not None


def _installation(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _private(path, limit=MAX_BYTES, *, directory=False):
    if path.is_symlink():
        hold('PRIVATE', 'Phone notification state cannot follow symbolic links.')
    if path.exists():
        info = path.stat()
        valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
        if not valid or info.st_uid != os.getuid() or info.st_mode & 0o077 or not directory and info.st_size > limit:
            hold('PRIVATE', 'Phone notification state must be bounded and private to its owner.')


def _read(path, default=None, limit=MAX_BYTES):
    _private(path, limit)
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return deepcopy(default)
    except (OSError, ValueError) as error:
        raise Refused('PHONE_PUSH_STATE', 'Preserve the unreadable private phone notification state for repair.') from error


class PhonePush:
    def __init__(self, root, *, run=subprocess.run):
        self.root = Path(root).absolute()
        self.directory = self.root / '.private/phone-push'
        self.registry = self.directory / 'devices.json'
        self.run = run

    def _policy(self):
        settings = read_json(self.root / 'settings.json', {})
        value = settings.get('phone_push')
        if value is None:
            return settings, None, 'not-configured'
        if not isinstance(value, dict) or type(value.get('enabled')) is not bool:
            hold('CONFIGURATION', 'Choose phone notifications explicitly in settings.phone_push.')
        if not value['enabled']:
            return settings, None, 'disabled'
        if (set(value) != {'enabled', 'kinds', 'sound', 'environment', 'topic'} or
                type(value['sound']) is not bool or value['environment'] not in ('development', 'production') or
                not isinstance(value['kinds'], list) or not value['kinds'] or len(value['kinds']) > 32 or
                any(not isinstance(kind, str) or not re.fullmatch('[a-z][a-z0-9-]{0,63}', kind) for kind in value['kinds']) or
                len(set(value['kinds'])) != len(value['kinds']) or
                not isinstance(settings.get('apple_team_id'), str) or not re.fullmatch('[A-Z0-9]{10}', settings['apple_team_id']) or
                not isinstance(settings.get('bundle_id_prefix'), str) or
                value['topic'] != settings['bundle_id_prefix'] + '.careerapp' or
                not re.fullmatch(r'(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+', value['topic'])):
            hold('CONFIGURATION', 'Choose phone kinds, sound, APNs environment and the existing Apple app identity explicitly.')
        return settings, deepcopy(value), 'ready'

    def _provider(self, settings):
        if self.root.is_symlink() or (self.root / '.private').is_symlink():
            hold('PRIVATE', 'Private APNs configuration cannot follow workspace links.')
        data = _read(self.root / '.private/apns.json', limit=16384)
        if (not isinstance(data, dict) or set(data) != {'team_id', 'key_id', 'private_key_path'} or
                data['team_id'] != settings['apple_team_id'] or not isinstance(data['key_id'], str) or
                not re.fullmatch('[A-Z0-9]{10}', data['key_id']) or
                not isinstance(data['private_key_path'], str) or not Path(data['private_key_path']).is_absolute()):
            hold('CONFIGURATION', 'Configure an APNs key for the existing Apple team in private apns.json.')
        key = Path(data['private_key_path'])
        _private(key, 16384)
        if not key.is_file():
            hold('CONFIGURATION', 'The explicitly selected private APNs key is unavailable.')
        return data

    def configuration(self):
        settings, policy, state = self._policy()
        result = dict(version=1, enabled=policy is not None, state=state, routes=sorted(ROUTES))
        if policy is not None:
            self._provider(settings)
            result.update({key:policy[key] for key in ('topic', 'environment', 'kinds', 'sound')})
        return result

    def _safe(self):
        assert_writable(self.directory)
        if self.root.is_symlink():
            hold('PRIVATE', 'The phone notification root cannot be a symbolic link.')
        private = self.root / '.private'
        if private.is_symlink():
            hold('PRIVATE', 'The private workspace cannot be a symbolic link.')
        private.mkdir(mode=0o700, exist_ok=True)
        info = private.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            hold('PRIVATE', 'The private workspace cannot be writable by other users.')
        _private(self.directory, directory=True)
        self.directory.mkdir(mode=0o700, exist_ok=True)
        # Retain newly created directory entries before any delivery intent can dispatch.
        for parent in (private, self.root):
            fd = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        for path in (self.registry, self.directory / '.workflow.lock'):
            _private(path)
        try:
            fd = os.open(self.directory / '.workflow.lock', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)

    @staticmethod
    def _save(path, value):
        write_json(path, value)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _devices(self):
        value = _read(self.registry, dict(version=1, devices={}))
        if (not isinstance(value, dict) or set(value) != {'version', 'devices'} or type(value['version']) is not int or value['version'] != 1 or
                not isinstance(value['devices'], dict) or len(value['devices']) > 64):
            hold('STATE', 'The phone enrollment registry is malformed or full.')
        for installation, row in value['devices'].items():
            if (not _installation(installation) or not isinstance(row, dict) or
                    not _hex(row.get('principal'), 64) or not _hex(row.get('enrollment_id'), 48) or
                    type(row.get('active')) is not bool or
                    type(row.get('generation')) is not int or not 0 < row['generation'] <= 2**53-1 or
                    row['active'] and (row.get('authorization') not in ('authorized', 'provisional') or
                        row.get('environment') not in ('development', 'production') or not isinstance(row.get('topic'), str) or
                        not isinstance(row.get('device_token'), str) or
                        not re.fullmatch(r'(?:[a-f0-9]{2}){1,512}', row['device_token']))):
                hold('STATE', 'A private phone enrollment is malformed.')
        return value

    @staticmethod
    def _principal(principal):
        if not _hex(principal, 64):
            hold('PRINCIPAL', 'The authenticated server must supply its current pairing principal.')

    def enroll(self, payload, *, principal):
        self._principal(principal)
        config = self.configuration()
        if not config['enabled']:
            hold('DISABLED', 'Phone notifications are not enabled on this server.')
        if (not isinstance(payload, dict) or set(payload) != {'version', 'installation_id', 'generation', 'device_token', 'topic', 'environment', 'authorization'} or
                type(payload['version']) is not int or payload['version'] != 1 or not _installation(payload['installation_id']) or
                type(payload['generation']) is not int or not 0 < payload['generation'] <= 2**53-1 or
                not isinstance(payload['device_token'], str) or not re.fullmatch(r'(?:[a-f0-9]{2}){1,512}', payload['device_token']) or
                payload['authorization'] not in ('authorized', 'provisional') or
                payload['topic'] != config['topic'] or payload['environment'] != config['environment']):
            hold('ENROLLMENT', 'Enroll the current token with the configured app identity and explicit client notification preference.')
        self._safe()
        with locked(self.directory, blocking=False):
            data = self._devices()
            installation = payload['installation_id']
            if installation not in data['devices'] and len(data['devices']) >= 64:
                hold('FULL', 'Archive retired phone registrations explicitly before enrolling another installation.')
            active = [key for key, row in data['devices'].items() if row['active'] and row['principal'] == principal and key != installation]
            if len(active) >= 16:
                hold('FULL', 'Disable an old phone before enrolling more than sixteen devices.')
            previous = data['devices'].get(installation, {})
            if payload['generation'] < previous.get('generation', 0) or payload['generation'] == previous.get('generation') and not (previous.get('active') and previous.get('principal') == principal and all(previous.get(key) == payload[key] for key in ('device_token','topic','environment','authorization'))):
                hold('STALE', 'A newer native notification preference already replaced this enrollment.')
            same = previous.get('active') and previous.get('principal') == principal and all(
                previous.get(key) == payload[key] for key in ('device_token', 'topic', 'environment'))
            row = {key:payload[key] for key in ('device_token', 'topic', 'environment', 'authorization', 'generation')}
            row.update(principal=principal, active=True, updated_at=now(),
                       enrollment_id=previous['enrollment_id'] if same else secrets.token_hex(24))
            for key, old in data['devices'].items():
                if key != installation and old.get('device_token') == payload['device_token']:
                    old['active'] = False
                    old.pop('device_token', None)
            data['devices'][installation] = row
            self._save(self.registry, data)
            return dict(version=1, state='enrolled', installation_id=installation, enrollment_id=row['enrollment_id'], generation=row['generation'])

    def disable(self, installation_id, *, generation, principal):
        self._principal(principal)
        if not _installation(installation_id) or type(generation) is not int or not 0 < generation <= 2**53-1:
            hold('ENROLLMENT', 'Supply this native installation identifier.')
        self._safe()
        with locked(self.directory, blocking=False):
            data = self._devices()
            row = data['devices'].get(installation_id)
            if row and (generation < row['generation'] or generation == row['generation'] and row['active']):
                hold('STALE', 'A newer native notification preference already replaced this disable request.')
            if row is None:
                if len(data['devices']) >= 64:
                    hold('FULL', 'The private registration registry needs explicit archival.')
                row = dict(principal=principal, enrollment_id=secrets.token_hex(24))
                data['devices'][installation_id] = row
            row.update(active=False, updated_at=now(), generation=generation)
            row.pop('device_token', None)
            self._save(self.registry, data)
        return dict(version=1, state='disabled', installation_id=installation_id, generation=generation)

    @staticmethod
    def _report(event):
        counts = {state:sum(row['state'] == state for row in event['deliveries'].values())
                  for state in ('accepted', 'rejected', 'unconfirmed', 'attempting')}
        state = 'unconfirmed' if counts['unconfirmed'] or counts['attempting'] else 'accepted' if counts['accepted'] and not counts['rejected'] else 'partial' if counts['accepted'] else 'rejected'
        return dict(version=1, event_id=event['event_id'], state=state, accepted=counts['accepted'],
                    rejected=counts['rejected'], unconfirmed=counts['unconfirmed']+counts['attempting'])

    def deliver(self, event_id, kind, route, *, principal):
        self._principal(principal)
        settings, policy, state = self._policy()
        if policy is None:
            return dict(version=1, state=state, accepted=0, rejected=0, unconfirmed=0)
        if kind not in policy['kinds']:
            return dict(version=1, state='filtered', accepted=0, rejected=0, unconfirmed=0)
        route = {'home':'today', 'jobs':'today'}.get(route, route)
        if (not isinstance(event_id, str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}', event_id) or route not in ROUTES):
            hold('EVENT', 'Use an opaque stable event id and a supported navigation route, never an action URL.')
        provider = self._provider(settings)
        self._safe()
        with locked(self.directory, blocking=False):
            event_path = self.directory / ('event-'+hashlib.sha256((principal+':'+event_id).encode()).hexdigest()+'.json')
            previous = _read(event_path)
            if previous is not None:
                if (not isinstance(previous, dict) or type(previous.get('version')) is not int or previous['version'] != 1 or
                        (previous.get('event_id'), previous.get('principal'), previous.get('kind'), previous.get('route')) != (event_id, principal, kind, route) or
                        not isinstance(previous.get('deliveries'), dict) or not previous['deliveries'] or
                        any(not isinstance(row, dict) or row.get('state') not in ('attempting', 'accepted', 'rejected', 'unconfirmed') for row in previous['deliveries'].values())):
                    hold('EVENT', 'The retained phone delivery does not match this event; do not replay it.')
                return self._report(previous)
            if len(list(self.directory.glob('event-*.json'))) >= 10000:
                hold('FULL', 'Archive old phone delivery journals explicitly before creating another event.')
            registry = self._devices()
            selected = {key:row for key,row in registry['devices'].items() if row['active'] and row['principal'] == principal
                        and row['topic'] == policy['topic'] and row['environment'] == policy['environment']}
            if not selected:
                return dict(version=1, state='no-devices', accepted=0, rejected=0, unconfirmed=0)
            event = dict(version=1, event_id=event_id, principal=principal, kind=kind, route=route,
                         at=now(), deliveries={})
            requests = []
            for key, row in selected.items():
                identity = str(uuid.uuid4())
                event['deliveries'][identity] = dict(installation_id=key, enrollment_id=row['enrollment_id'],
                    token_sha256=hashlib.sha256(row['device_token'].encode()).hexdigest(), state='attempting')
                requests.append(dict(id=identity, device_token=row['device_token'], route=route, kind=kind,
                                     enrollment_id=row['enrollment_id']))
            self._save(event_path, event)  # Durable BEFORE the provider process can dispatch.
            command = dict(version=1, environment=policy['environment'], topic=policy['topic'], sound=policy['sound'],
                           team_id=provider['team_id'], key_id=provider['key_id'], key_path=provider['private_key_path'],
                           cache_path=str(self.directory / 'provider-token.json'), requests=requests)
            try:
                result = self.run(['node', str(Path(__file__).with_name('phone-push.mjs'))], input=json.dumps(command),
                                  text=True, capture_output=True, timeout=65, check=False)
                response = json.loads(result.stdout)
                if result.returncode or response.get('version') != 1:
                    raise ValueError('provider protocol')
                if response.get('state') == 'not-sent':
                    results = [dict(id=identity, state='rejected', code='APNS_CONFIGURATION') for identity in event['deliveries']]
                else:
                    results = response['results']
                if (not isinstance(results, list) or len(results) != len(requests) or
                        {row.get('id') for row in results} != set(event['deliveries']) or
                        any(row.get('state') not in ('accepted', 'rejected', 'unconfirmed') or
                            row['state'] == 'accepted' and (type(row.get('status')) is not int or row['status'] != 200 or row.get('apns_id') != row['id'])
                            for row in results)):
                    raise ValueError('provider protocol')
            except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError, AttributeError):
                results = [dict(id=identity, state='unconfirmed', code='PHONE_PUSH_TRANSPORT') for identity in event['deliveries']]
            for result in results:
                row = event['deliveries'][result['id']]
                row['state'] = result['state']
                if result.get('code') in ('BadDeviceToken', 'Unregistered', 'DeviceTokenNotForTopic'):
                    registered = registry['devices'][row['installation_id']]
                    if hashlib.sha256(registered.get('device_token', '').encode()).hexdigest() == row['token_sha256']:
                        registered['active'] = False
                        registered.pop('device_token', None)
                row['code'] = result.get('code') if isinstance(result.get('code'), str) and re.fullmatch('[A-ZA-Za-z_]{1,64}', result['code']) else None
                if type(result.get('status')) is int:
                    row['status'] = result['status']
            self._save(self.registry, registry)
            self._save(event_path, event)
            return self._report(event)
