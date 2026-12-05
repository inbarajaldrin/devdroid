"""Wake checks for the user's independent run, mail and scan cadences."""
import os
import argparse
import subprocess
import sys
from datetime import datetime, timedelta, timezone
import re
from threading import Event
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


def _calendar_instant(date, at, zone):
    hour, minute = map(int, at.split(':'))
    wall = datetime(date.year, date.month, date.day, hour, minute)
    variants = [wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc) for fold in (0, 1)]
    valid = [candidate for candidate in variants if candidate.astimezone(zone).replace(tzinfo=None) == wall]
    if valid:
        return min(valid)  # One slot on a repeated day, at its first occurrence.
    low, high = min(variants), max(variants)
    while (high - low).total_seconds() > 1:
        middle = low + timedelta(seconds=int((high - low).total_seconds() // 2))
        if middle.astimezone(zone).replace(tzinfo=None) < wall:
            low = middle
        else:
            high = middle
    return high  # First valid instant after a skipped wall time.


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
    slot = _calendar_instant(local.date(), selected['at'], zone)
    # A wake after the chosen time catches up once, including after sleep.
    if instant.astimezone(timezone.utc) < slot:
        if previous is None:
            return False
        slot = _calendar_instant(local.date() - timedelta(days=1), selected['at'], zone)
    return previous is None or previous.astimezone(timezone.utc) < slot


def mail_due(config, state, instant):
    incomplete = bool(state.get('cursor') or state.get('error') or
                      state.get('attempted_at') and state.get('attempted_at') != state.get('last_completed_at'))
    last = (state.get('attempted_at') or state.get('last_polled_at')) if incomplete else state.get('last_completed_at')
    return due(config, last, instant, failed=incomplete)


def next_due(config, last, instant, *, failed=False):
    """First due instant, using the same cadence and catch-up rule as tick."""
    if due(config, last, instant, failed=failed):
        return instant
    selected = cadence(config)
    previous = datetime.fromisoformat(last) if last else None
    if failed or not selected['at']:
        return previous + timedelta(seconds=selected['retry_seconds'] if failed else selected['interval_seconds'])
    zone = ZoneInfo(selected['timezone'])
    day = max(instant.astimezone(zone).date(), previous.astimezone(zone).date() if previous else instant.astimezone(zone).date())
    for offset in range(3):
        date = day + timedelta(days=offset)
        candidate = _calendar_instant(date, selected['at'], zone)
        if candidate >= instant and due(config, last, candidate):
            return candidate
    raise Refused('SCHEDULE_STATE', 'No next calendar slot could be established.')


def _tasks(settings, config):
    tasks = [('daily', None, config)] if config.get('enabled') else []
    mail_config = settings.get('mail', {})
    if not isinstance(mail_config, dict):
        raise Refused('MAIL_CONFIG', 'Mail settings must be an object.')
    if mail_config.get('enabled') is True:
        task = ('mail', None, mail_config)
        if config.get('enabled') and not config.get('mail'):
            tasks.insert(0, task)
        else:
            tasks.append(task)
    if settings.get('scheduled_scans') == 'Enabled' and not (config.get('enabled') and config.get('scan')):
        tasks.append(('jobs', ['node', str(CODE / 'tools/scan.mjs')], settings.get('scan', {})))
    return tasks


def next_wake(root=HOME, *, instant=None):
    """Read only; no provider calls, jobs, browser opening or state advancement."""
    root = material_root(root)
    instant = instant or datetime.now(timezone.utc)
    settings = read_json(root / 'settings.json', {})
    from daily_run import configuration
    config = configuration(root, settings=settings)
    state = read_json(root / 'data/schedule.json', {})
    if not isinstance(state, dict):
        raise Refused('SCHEDULE_STATE', 'The scheduler progress must be an object.')
    deadlines = []
    for name, _, options in _tasks(settings, config):
        saved = state.get(name, {})
        if not isinstance(saved, dict):
            raise Refused('SCHEDULE_STATE', 'The saved task progress must be an object.')
        last = saved.get('attempted_at') or saved.get('completed_at')
        deadline = next_due(options, last, instant, failed=bool(saved.get('failed_at')))
        if name == 'mail':
            from mail import status
            mail_state = status(root)
            incomplete = bool(mail_state.get('cursor') or mail_state.get('error') or
                mail_state.get('attempted_at') and mail_state.get('attempted_at') != mail_state.get('last_completed_at'))
            mail_last = (mail_state.get('attempted_at') or mail_state.get('last_polled_at')) if incomplete else mail_state.get('last_completed_at')
            deadline = max(deadline, next_due(options, mail_last, instant, failed=incomplete))
        deadlines.append(deadline)
    return min(deadlines) if deadlines else None


def watch(root=HOME, *, stop_event=None, clock=None, waiter=None, run=subprocess.run, daily=None, mail_poll=None):
    """Wait for actual due instants; re-read preferences while idle, without a frequency floor."""
    root = material_root(root)
    stop_event = stop_event or Event()
    clock = clock or (lambda: datetime.now(timezone.utc))
    waiter = waiter or stop_event.wait
    previous = None
    with locked(root / '.schedule-watch', blocking=False):
        while not stop_event.is_set():
            error = None
            try:
                instant = clock()
                deadline = next_wake(root, instant=instant)
                instant = clock()
                if deadline is not None and deadline <= instant:
                    tick(root, run=run, instant=instant, daily=daily, mail_poll=mail_poll)
                    instant = clock()
                    deadline = next_wake(root, instant=instant)
                report = dict(version=1, state='waiting' if deadline is not None else 'disabled',
                              next_wake=deadline.isoformat() if deadline else None)
                delay = max(0, (deadline - instant).total_seconds()) if deadline else 1
            except (Refused, OSError, ValueError) as caught:
                error = dict(code=getattr(caught, 'code', 'SCHEDULE_FAILED'), message=str(caught))
                report = dict(version=1, state='held', next_wake=None, error=error)
                delay = 1
            if report != previous:
                write_json(root / '.private/scheduler.json', report)
                previous = report
            # Short settings checks do not execute scheduled tasks. The final
            # wait can be subsecond; a changed timezone/interval needs no reload.
            if not error and deadline is not None:
                delay = max(0, (deadline - clock()).total_seconds())
            waiter(min(delay, 1) if not error else 1)
    return previous


def tick(root=HOME, run=subprocess.run, instant=None, daily=None, mail_poll=None):
    root = material_root(root)
    instant = instant or datetime.now(timezone.utc)
    with locked(root / ".schedule", blocking=False):
        path = root / "data/schedule.json"
        state = read_json(path, {})
        settings = read_json(root / "settings.json", {})
        from daily_run import configuration, run_daily
        config = configuration(root, settings=settings)
        failures = []
        for name, command, options in _tasks(settings, config):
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--home', default=HOME)
    args = parser.parse_args()
    if args.watch:
        try:
            watch(args.home)
        except KeyboardInterrupt:
            pass
    else:
        tick(args.home)
