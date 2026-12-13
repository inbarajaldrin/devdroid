"""The app's local read model and explicitly saved personal preferences.

Reading this module never contacts a provider or starts scheduled work. Preference
changes do not create application requests, enroll sites or enable fill permission.
"""
from copy import deepcopy
import hashlib
import json
from datetime import date, datetime

import yaml
import onboarding

from runtime import Refused, locked, read_json, write_json, write_text


KEYS = ('review_mode', 'daily_target', 'learning_window', 'workers', 'daily_run',
        'mail', 'target_roles', 'targets', 'account', 'resume', 'resume_pdf', 'resume_mode',
        'notification_preferences', 'notifications')


def _revision(settings, profile, setup):
    return hashlib.sha256(json.dumps([settings, profile, setup], sort_keys=True, default=str).encode()).hexdigest()


def _profile(root):
    path = root / 'profile.yml'
    value = yaml.safe_load(path.read_text()) if path.exists() else {}
    if not isinstance(value, dict):
        raise Refused('PROFILE_FORMAT', 'Personal info must be an object.')
    return value


def _display_profile(value):
    def scalar(item):
        if isinstance(item, (date, datetime)):
            return item.isoformat()
        raise Refused('PROFILE_FORMAT', 'This personal info needs a supported value before it can be edited here.')
    return json.loads(json.dumps(value, default=scalar))


def _preserve_dates(original, edited):
    if isinstance(original, (date, datetime)) and edited == original.isoformat():
        return original
    if isinstance(original, dict) and isinstance(edited, dict):
        return {key: _preserve_dates(original.get(key), value) for key, value in edited.items()}
    if isinstance(original, list) and isinstance(edited, list):
        return [_preserve_dates(original[index] if index < len(original) else None, value)
                for index, value in enumerate(edited)]
    return edited


def snapshot(root):
    settings = read_json(root / 'settings.json', {})
    profile = _profile(root)
    _, setup_path = onboarding._path(root)
    setup = onboarding._load(setup_path)
    out = dict(revision=_revision(settings, profile, setup),
               settings={key: deepcopy(settings[key]) for key in KEYS if key in settings}, profile=_display_profile(profile))
    try:
        # Show the worker count the queue actually uses (a role file can set it).
        from roles import RoleCatalog
        out['settings']['workers'] = RoleCatalog(root, settings).get('worker')['count']
    except (Refused, OSError, ValueError):
        pass
    # An installation receipt is distinct from this browser having a pairing token.
    phone = read_json(root / '.private/phone/deploy-state.json', {})
    out['phone'] = dict(installed=bool(phone.get('installed_shell_hash') and phone.get('installed_build')))
    from review_workspace import marker
    out['review_copy'] = marker(root)
    # A review copy's chat reaches a registered owner session (chat_owner.py); everything else stays paused.
    from chat_owner import owners as chat_owners
    out['chat_live'] = bool(out['review_copy'] and chat_owners(root))
    out['run'] = read_json(root / 'data/daily-summary.json', {})
    # The same deadlines the watcher waits for: the run's next time, and mail's.
    out['next_run'] = None
    from schedule import local_zone
    out['schedule'] = dict(timezone=local_zone(), daily=None, mail=None)
    try:
        from schedule import deadlines
        found = deadlines(root)
        out['schedule'].update({name: found[name].isoformat() for name in ('daily', 'mail') if name in found})
        out['next_run'] = out['schedule']['daily']
    except (Refused, ValueError, TypeError, OSError) as error:
        out['schedule_error'] = str(error)
    return out


def save(root, body):
    if (not isinstance(body, dict) or set(body) != {'revision', 'section', 'values'}
            or body['section'] not in ('applying', 'schedule', 'preferences', 'personal')
            or not isinstance(body['values'], dict) or not body['values']):
        raise Refused('APP_SETTINGS', 'Choose the settings to save.')
    with locked(root, blocking=False):
        settings = read_json(root / 'settings.json', {})
        profile = _profile(root)
        _, setup_path = onboarding._path(root)
        setup = onboarding._load(setup_path)
        if body['revision'] != _revision(settings, profile, setup):
            raise Refused('APP_SETTINGS_CHANGED', 'Your info changed on another device. Reload before saving.')
        values = deepcopy(body['values'])
        section = body['section']
        if section == 'personal':
            # The whole displayed profile is bound by the revision; no inferred facts.
            if set(values) != {'profile'} or not isinstance(values['profile'], dict) or not values['profile']:
                raise Refused('PROFILE_FORMAT', 'Save the displayed personal info.')
            # Only the changed values' lines are edited; the file's notes and order stay.
            from profile_yaml import rewrite
            path = root / 'profile.yml'
            write_text(path, rewrite(path.read_text() if path.exists() else '', _preserve_dates(profile, values['profile'])))
        else:
            allowed = {'applying': {'review_mode', 'daily_target', 'learning_window', 'workers'},
                       'schedule': {'daily_run', 'mail', 'summary_on_whatsapp'}, 'preferences': {'target_roles', 'targets'}}[section]
            if set(values) - allowed:
                raise Refused('APP_SETTINGS', 'These settings belong on a different page.')
            for key, value in values.items():
                if key == 'review_mode' and value not in ('one_tap', 'two_tap'):
                    raise Refused('REVIEW_MODE', 'Choose one tap or two taps.')
                if key in ('daily_target', 'learning_window', 'workers') and not (
                        key == 'daily_target' and value is None) and (type(value) is not int or value < 1):
                    raise Refused('APP_SETTINGS', 'Choose a positive whole number, or leave the target unset.')
                if key == 'target_roles' and (not isinstance(value, list) or
                        any(not isinstance(item, str) or not item.strip() for item in value)):
                    raise Refused('APP_SETTINGS', 'Enter one role per line.')
                if key == 'targets' and not isinstance(value, dict):
                    raise Refused('APP_SETTINGS', 'Job preferences must be an object.')
                if key == 'summary_on_whatsapp' and type(value) is not bool:
                    raise Refused('APP_SETTINGS', 'Choose on or off for WhatsApp summaries.')
                if key in ('daily_run', 'mail'):
                    if not isinstance(value, dict) or set(value) - {'enabled', 'at', 'timezone', 'interval_seconds'}:
                        raise Refused('SCHEDULE_CONFIG', 'Choose a time, frequency, time zone and on/off setting.')
                    if 'enabled' in value and type(value['enabled']) is not bool:
                        raise Refused('SCHEDULE_CONFIG', 'Choose on or off.')
                    from schedule import cadence
                    cadence({**settings.get(key, {}), **value})
                    # Keep the existing stages, mail account, cursor and query.
                    values[key] = {**settings.get(key, {}), **value}
            if 'summary_on_whatsapp' in values:
                settings['notification_preferences'] = {**settings.get('notification_preferences', {}),
                    'daily_summary_whatsapp': values.pop('summary_on_whatsapp')}
            preferences = {key: values[key] for key in ('review_mode', 'learning_window') if key in values}
            if preferences:
                onboarding._review_preferences(setup, preferences, requested_by_user=True)
            settings.update(values)
            if 'workers' in values:
                # Workers at once is the worker role's count, which the queue reads.
                roles = settings.setdefault('roles', {})
                if not isinstance(roles, dict) or not isinstance(roles.setdefault('worker', {}), dict):
                    raise Refused('ROLE_CONFIG', 'Role settings must be objects.')
                roles['worker']['count'] = values['workers']
            if 'daily_target' in values:
                settings['daily_run'] = {**settings.get('daily_run', {}), 'target': values['daily_target']}
            settings_path = root / 'settings.json'
            before = settings_path.read_text() if settings_path.exists() else None
            write_json(settings_path, settings)
            if section == 'schedule':
                # A saved time counts from now: an earlier time today is not a missed run.
                from schedule import note_choices
                note_choices(root)
            if preferences:
                try:
                    onboarding._save(setup_path, setup)
                except Exception:
                    if before is None:
                        settings_path.unlink(missing_ok=True)
                    else:
                        write_text(settings_path, before)
                    raise
    return snapshot(root)


def signins(root, *, runner=None):
    """Fresh public sign-in inventory, without starting a browser or checking a site."""
    from integrations import run, script
    runner = runner or run
    account = read_json(root / 'settings.json', {}).get('account')
    if not isinstance(account, str) or not account.strip():
        raise Refused('ACCOUNT_REQUIRED', 'Choose your jobs login in setup.')
    entry = script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs', '.devdroid/browser/runtime/scripts/sign-in.mjs')
    def invoke(*args):
        try:
            envelope = json.loads(runner(['node', entry, *args]))
        except (TypeError, ValueError) as error:
            raise Refused('SIGN_IN_RECEIPT', 'Reload the sign-in list before continuing.') from error
        if not isinstance(envelope, dict) or envelope.get('ok') is not True:
            raise Refused('SIGN_IN_RECEIPT', 'Sign-in did not confirm this request.')
        return envelope.get('data')
    rows = invoke('list')
    matches = [row for row in rows if isinstance(row, dict) and row.get('account') == account] if isinstance(rows, list) else []
    if len(matches) != 1 or not isinstance(matches[0].get('sites'), list):
        raise Refused('ACCOUNT_REQUIRED', 'Your jobs login is absent or ambiguous. Ask your agent to check it.')
    selected = matches[0]
    # Never return cookies, credentials, learned identity values or another login.
    return dict(account=account, sites=[{key: site[key] for key in ('site', 'identityRecorded', 'identityEnrolled') if key in site}
        for site in selected['sites'] if isinstance(site, dict)],
        permissions=[{key: permission[key] for key in ('site', 'action', 'resource', 'userWords') if key in permission}
            for permission in selected.get('permissions', []) if isinstance(permission, dict)])


def open_signin(root, body, *, runner=None):
    """The person's click opens the registered site's existing login, never a form writer."""
    from integrations import run, script
    import re
    if (not isinstance(body, dict) or set(body) != {'site'} or not isinstance(body['site'], str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,200}', body['site'])):
        raise Refused('SIGN_IN_SITE', 'Choose a registered site in your jobs login.')
    current = signins(root, runner=runner)
    if sum(site.get('site') == body['site'] for site in current['sites']) != 1:
        raise Refused('SIGN_IN_SITE', 'This site is absent or ambiguous in your jobs login.')
    entry = script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs', '.devdroid/browser/runtime/scripts/sign-in.mjs')
    try:
        result = json.loads((runner or run)(['node', entry, 'open', current['account'], '--site', body['site']]))
    except (ValueError, TypeError) as error:
        raise Refused('SIGN_IN_OUTCOME', 'The sign-in window could not be confirmed. Check your jobs browser before trying again.') from error
    if not isinstance(result, dict) or result.get('ok') is not True:
        raise Refused('SIGN_IN_OUTCOME', 'The sign-in window could not be confirmed. Check your jobs browser.')
    return dict(opened=True, site=body['site'])
