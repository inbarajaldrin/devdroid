"""Wake checks for the user's independent run, mail and scan cadences."""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from runtime import CODE, HOME, Refused, locked, material_root, read_json, write_json


def cadence(config):
    if not isinstance(config, dict):
        raise Refused('SCHEDULE_CONFIG', 'Cadence settings must be an object.')
    interval = config.get('interval_seconds', 86400)
    retry = config.get('retry_seconds', min(3600, interval) if type(interval) is int else 3600)
    zone, at = config.get('timezone', 'UTC'), config.get('at')
    if (type(interval) is not int or interval <= 0 or type(retry) is not int or retry <= 0
            or not isinstance(zone, str) or at is not None and
            (not isinstance(at, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', at) or interval != 86400)):
        raise Refused('SCHEDULE_CONFIG', 'Choose positive interval/retry seconds, a timezone, and optional daily HH:MM time.')
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise Refused('SCHEDULE_CONFIG', 'Choose an IANA timezone.') from error
    return dict(interval_seconds=interval, retry_seconds=retry, timezone=zone, at=at)


def due(config, last, instant, *, failed=False):
    selected = cadence(config)
    if instant.tzinfo is None:
        raise Refused('SCHEDULE_TIME', 'Use a timezone-aware scheduling instant.')
    try:
        previous = datetime.fromisoformat(last) if last else None
        if previous and previous.tzinfo is None:
            raise ValueError()
    except (ValueError, TypeError) as error:
        raise Refused('SCHEDULE_STATE', 'The saved scheduling timestamp is invalid.') from error
    if failed or not selected['at']:
        interval = selected['retry_seconds'] if failed else selected['interval_seconds']
        return previous is None or (instant - previous).total_seconds() >= interval
    zone = ZoneInfo(selected['timezone'])
    local = instant.astimezone(zone)
    hour, minute = map(int, selected['at'].split(':'))
    slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    # A wake after the chosen time catches up once, including after sleep.
    if local < slot:
        if previous is None:
            return False
        slot -= timedelta(days=1)
    return previous is None or previous.astimezone(zone) < slot


def mail_due(config, state, instant):
    incomplete = bool(state.get('cursor') or state.get('error') or
                      state.get('attempted_at') and state.get('attempted_at') != state.get('last_completed_at'))
    last = (state.get('attempted_at') or state.get('last_polled_at')) if incomplete else state.get('last_completed_at')
    return due(config, last, instant, failed=incomplete)


def tick(root=HOME, run=subprocess.run, instant=None, daily=None, mail_poll=None):
    root = material_root(root)
    instant = instant or datetime.now(timezone.utc)
    with locked(root / ".schedule", blocking=False):
        path = root / "data/schedule.json"
        state = read_json(path, {})
        settings = read_json(root / "settings.json", {})
        from daily_run import configuration, run_daily
        config = configuration(root)
        failures = []
        tasks = []
        if config.get('enabled'):
            tasks.append(('daily', None, config))
        mail_config = settings.get('mail', {})
        if not isinstance(mail_config, dict):
            raise Refused('MAIL_CONFIG', 'Mail settings must be an object.')
        if mail_config.get('enabled') is True:
            task = ('mail', None, mail_config)
            if config.get('enabled') and not config.get('mail'):
                tasks.insert(0, task)  # Independent mail still precedes that wake's summary.
            else:
                tasks.append(task)
        if settings.get("scheduled_scans") == "Enabled" and not (config.get('enabled') and config.get('scan')):
            tasks.append(('jobs', ["node", str(CODE / "tools/scan.mjs")], settings.get('scan', {})))
        for name, command, options in tasks:
            last = state.get(name, {}).get("attempted_at") or state.get(name, {}).get("completed_at")
            if name == 'mail':
                from mail import status
                mail_state = status(root)
                # The daily stage may already have checked mail during this wake.
                if mail_state.get('attempted_at') == instant.isoformat():
                    if mail_state.get('last_completed_at') == instant.isoformat():
                        state[name] = dict(completed_at=instant.isoformat(), attempted_at=instant.isoformat())
                        write_json(path, state)
                    continue
                if not mail_due(options, mail_state, instant):
                    continue
            if not due(options, last, instant, failed=bool(state.get(name, {}).get('failed_at'))):
                continue
            try:
                if name == 'daily':
                    receipt = (daily or run_daily)(root, instant=instant)
                    failed = isinstance(receipt, dict) and (receipt.get('ok') is False or bool(receipt.get('error')))
                elif name == 'mail':
                    from mail import poll
                    receipt = (mail_poll or poll)(root, instant=instant)
                    failed = not isinstance(receipt, dict) or receipt.get('state') != 'complete'
                else:
                    result = run(command, cwd=root, env=dict(os.environ, CAREER_HOME=str(root), CAREER_PYTHON=sys.executable), check=False, timeout=300)
                    failed = bool(result.returncode)
                error = None
            except (subprocess.TimeoutExpired, OSError, Refused) as caught:
                failed = True
                error = {'code': getattr(caught, 'code', 'SCHEDULE_FAILED'), 'error': str(caught)}
            if failed:
                state[name] = dict(state.get(name, {}), failed_at=instant.isoformat(), attempted_at=instant.isoformat())
                if error:
                    state[name]['error'] = error
                write_json(path, state)
                failures.append(name)
                continue
            state[name] = {"completed_at": instant.isoformat(), "attempted_at": instant.isoformat()}
            write_json(path, state)
        if failures:
            raise Refused("SCAN_FAILED" if failures == ['jobs'] else "SCHEDULE_FAILED", "Scheduled work failed: " + ", ".join(failures) + "; completion was not advanced.")
        return state


if __name__ == "__main__":
    tick()
