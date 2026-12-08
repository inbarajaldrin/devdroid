"""Independent selected notification channels; the local outbox retains every outcome."""
import os
from subprocess import run as provider_run

from integrations import Text, script
from runtime import Refused, now, read_json, write_json

# Waiting on you and Ready to send both live under Questions; mail replies belong to Applied.
KIND_ROUTES = {'question': 'questions', 'daily-summary': 'today', 'application-review': 'questions',
               'submission': 'applied', 'mail': 'applied', 'chat': 'today', 'notice': 'today'}


def save_outbox(path, rows):
    write_json(path, rows)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def deliver_phone(root, row):
    """Only event/kind/route reach the generic provider, never the private message text."""
    policy = read_json(root / 'settings.json', {}).get('phone_push')
    if policy is None:
        return dict(version=1, state='not-configured')
    if isinstance(policy, dict) and policy.get('enabled') is False:
        return dict(version=1, state='disabled')
    try:
        import api_token
        from phone_push import PhonePush
        return PhonePush(root, run=provider_run).deliver(row['phone_event_id'], row['kind'],
            KIND_ROUTES.get(row['kind'], 'today'), principal=api_token.principal(root))
    except Refused as error:
        return dict(version=1, state='held', code=error.code, error=str(error))
    except (OSError, ValueError, TypeError):
        return dict(version=1, state='unconfirmed', code='PHONE_PUSH_OUTCOME',
                    error='Phone notification outcome is unconfirmed; preserve the existing event and do not replay it.')


def phone_build_status(root):
    """Selected build data only; no build, OS entitlement, installation or delivery probe."""
    from build_app import plan
    try:
        value = plan(root)
        return dict(state='requires-build' if value['requires_build'] else 'built',
                    requires_build=value['requires_build'], build_configuration_hash=value['build_configuration_hash'])
    except Refused as error:
        return dict(state='configuration-required', requires_build=None if error.code == 'APPLE_SIGNING' else True,
                    code=error.code, error=str(error))


def configure(root, choice, *, name='Career updates', text=None):
    if choice not in ('Enabled', 'Disabled'):
        raise Refused('BAD_DECISION', 'Choose Enabled or Disabled for WhatsApp notifications.')
    settings = read_json(root / 'settings.json', {})
    settings['notifications'] = choice
    write_json(root / 'settings.json', settings)
    if choice == 'Enabled' and not settings.get('notification_group') and not settings.get('notification_group_attempt'):
        # Persist before the external request. An uncertain group creation must never create duplicates on replay.
        settings['notification_group_attempt'] = now()
        write_json(root / 'settings.json', settings)
        try:
            settings['notification_group'] = (text or Text()).create_group(name)
            write_json(root / 'settings.json', settings)
            (text or Text()).add_owners(settings['notification_group']['id'])
            settings.pop('notification_error', None)
        except Refused as error:
            settings['notification_error'] = {'code':error.code, 'error':str(error)}
            if error.code == 'DEPENDENCY_MISSING':
                settings.pop('notification_group_attempt', None)  # No request reached a transport.
        write_json(root / 'settings.json', settings)
        return status(root)
    if choice == 'Enabled' and settings.get('notification_group'):
        try:
            (text or Text()).check_destination(settings['notification_group']['id'])
            settings.pop('notification_error',None)
        except Refused as error:
            settings['notification_error'] = {'code':error.code,'error':str(error)}
        write_json(root / 'settings.json',settings)
    return status(root)


def status(root):
    settings = read_json(root / 'settings.json', {})
    enabled = settings.get('notifications') == 'Enabled'
    issues = []
    if enabled:
        try:
            Text.destination((settings.get('notification_group') or {}).get('id'))
            script('TEXT_SCRIPT','scripts/text.cjs','.devdroid/text/runtime/scripts/text.cjs')
        except Refused as error:
            issues.append(str(error))
        if settings.get('notification_error'):
            issues.append(settings['notification_error']['error'])
    rows = read_json(root / 'data/notifications.json', [])
    ota = read_json(root / 'data/ota/notification.json')
    if ota:
        rows = [*rows, ota]
    if enabled:
        issues.extend(row.get('error') or 'Notification delivery is unconfirmed.' for row in rows[-20:]
                      if row.get('state') in ('unconfirmed', 'pending'))
    phone_issues = [row['phone'].get('error') or 'Phone notification delivery is unconfirmed.' for row in rows[-20:]
                    if isinstance(row.get('phone'), dict) and row['phone'].get('state') in ('held','unconfirmed','attempting')]
    return {'enabled':enabled, 'choice':settings.get('notifications'), 'group':settings.get('notification_group'),
            'phone':{'choice':(settings.get('phone_push') or {}).get('enabled') if isinstance(settings.get('phone_push'),dict) else None,
                     'issues':list(dict.fromkeys(phone_issues)), 'build':phone_build_status(root)},
            'issues':list(dict.fromkeys(issues)), 'messages':rows[-20:]}
