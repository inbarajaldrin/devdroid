"""Wake checks for the user's independent run, mail and scan cadences."""
import os
import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from threading import Event
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from runtime import CODE, HOME, Refused, locked, material_root, read_json, write_json


def local_zone():
    """This machine's IANA time zone: a daily time without a saved zone uses it."""
    names = [os.environ.get('TZ', '').lstrip(':')]
    try:
        link = os.path.realpath('/etc/localtime')
        names.append(link.split('/zoneinfo/', 1)[1] if '/zoneinfo/' in link else '')
        names.append(Path('/etc/timezone').read_text().strip() if Path('/etc/timezone').is_file() else '')
    except OSError:
        pass
    for name in names:
        try:
            if name:
                ZoneInfo(name)
                return name
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return 'UTC'


def cadence(config):
    if not isinstance(config, dict):
        raise Refused('SCHEDULE_CONFIG', 'Cadence settings must be an object.')
    interval = config.get('interval_seconds', 86400)
    retry = config.get('retry_seconds', min(3600, interval) if type(interval) is int else 3600)
    zone, at = config.get('timezone') or local_zone(), config.get('at')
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


def due(config, last, instant, *, failed=False, since=None):
    """Whether a task is due. For a daily time, `since` is when that time was chosen: earlier slots were not missed."""
    selected = cadence(config)
    if instant.tzinfo is None:
        raise Refused('SCHEDULE_TIME', 'Use a timezone-aware scheduling instant.')
    try:
        previous = datetime.fromisoformat(last) if last else None
        if previous and previous.tzinfo is None:
            raise ValueError()
    except (ValueError, TypeError) as error:
        raise Refused('SCHEDULE_STATE', 'The saved scheduling timestamp is invalid.') from error
    if selected['at'] and failed and since and previous and since > previous:
        failed = False  # A newly saved daily time replaces the pending retry.
    if failed or not selected['at']:
        # Every N seconds counts from the last attempt; a first check runs straight away.
        interval = selected['retry_seconds'] if failed else selected['interval_seconds']
        return previous is None or (instant - previous).total_seconds() >= interval
    zone = ZoneInfo(selected['timezone'])
    local = instant.astimezone(zone)
    slot = _calendar_instant(local.date(), selected['at'], zone)
    # A wake after the chosen time catches up once, including after sleep.
    if instant.astimezone(timezone.utc) < slot:
        if previous is None and since is None:
            return False
        slot = _calendar_instant(local.date() - timedelta(days=1), selected['at'], zone)
    if since is not None and slot < since:
        return False
    return previous is None or previous.astimezone(timezone.utc) < slot


def _mail_progress(state):
    incomplete = bool(state.get('cursor') or state.get('error') or
                      state.get('attempted_at') and state.get('attempted_at') != state.get('last_completed_at'))
    last = (state.get('attempted_at') or state.get('last_polled_at')) if incomplete else state.get('last_completed_at')
    return last, incomplete


def mail_due(config, state, instant, *, since=None):
    last, incomplete = _mail_progress(state)
    return due(config, last, instant, failed=incomplete, since=since)


def next_due(config, last, instant, *, failed=False, since=None):
    """First due instant, using the same cadence, catch-up and choice rules as tick."""
    if due(config, last, instant, failed=failed, since=since):
        return instant
    selected = cadence(config)
    previous = datetime.fromisoformat(last) if last else None
    if selected['at'] and failed and since and previous and since > previous:
        failed = False
    if failed or not selected['at']:
        return previous + timedelta(seconds=selected['retry_seconds'] if failed else selected['interval_seconds'])
    zone = ZoneInfo(selected['timezone'])
    day = max(instant.astimezone(zone).date(), previous.astimezone(zone).date() if previous else instant.astimezone(zone).date())
    for offset in range(3):
        date = day + timedelta(days=offset)
        candidate = _calendar_instant(date, selected['at'], zone)
        if candidate >= instant and due(config, last, candidate, since=since):
            return candidate
    raise Refused('SCHEDULE_STATE', 'No next calendar slot could be established.')


TASKS = ('daily', 'mail', 'jobs')
CHOICES = '.private/schedule-choices.json'
DRY_RUN = dict(state='.private/schedule-dry-run.json', report='.private/scheduler-dry-run.json',
               log='.private/scheduler-dry-run.jsonl')


def _state_path(root, dry_run):
    return root / (DRY_RUN['state'] if dry_run else 'data/schedule.json')


def _had_runs(root, name, state):
    saved = state.get(name) or {}
    if saved.get('attempted_at') or saved.get('completed_at'):
        return True
    if name == 'mail':
        from mail import status
        mail_state = status(root)
        return bool(mail_state.get('last_completed_at') or mail_state.get('last_polled_at') or mail_state.get('attempted_at'))
    return False


def choices(root, settings, config, state, instant, *, record=False):
    """When each task's current cadence was chosen, so a newly saved daily time is never a missed one.

    A changed time, frequency, zone or on/off counts from the moment it is first seen;
    only daily-time schedules use it (an every-N cadence counts from its last attempt).
    A schedule seen for the first time that already has runs keeps its catch-up (restart,
    import). Recording is a small write under its own lock; reading changes nothing.
    """
    current = {name: None for name in TASKS}
    for name, _, options in _tasks(settings, config):
        current[name] = cadence(options)
    path = root / CHOICES

    def merge(saved):
        saved = saved if isinstance(saved, dict) else {}
        out, changed = {}, False
        for name in TASKS:
            entry = saved.get(name)
            if isinstance(entry, dict) and entry.get('choice') == current[name]:
                out[name] = entry.get('since')
                continue
            since = None if entry is None and current[name] and _had_runs(root, name, state) else instant.isoformat()
            saved[name] = dict(choice=current[name], since=since)
            out[name], changed = since, True
        return saved, out, changed

    if record:
        with locked(root / '.schedule-choices'):
            saved, out, changed = merge(read_json(path, {}))
            if changed:
                write_json(path, saved)
    else:
        _, out, _ = merge(read_json(path, {}))
    try:
        return {name: datetime.fromisoformat(value) if value else None for name, value in out.items()}
    except (TypeError, ValueError) as error:
        raise Refused('SCHEDULE_STATE', 'The saved schedule choice time is invalid.') from error


def note_choices(root, *, instant=None):
    """Record a schedule change at the moment it is saved (the app calls this after saving)."""
    root = material_root(root)
    settings = read_json(root / 'settings.json', {})
    from daily_run import configuration
    state = read_json(root / 'data/schedule.json', {})
    return choices(root, settings, configuration(root, settings=settings), state if isinstance(state, dict) else {},
                   instant or datetime.now(timezone.utc), record=True)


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


def deadlines(root=HOME, *, instant=None, dry_run=False, record=False):
    """Each enabled task's next due instant. No provider calls, jobs, browsers or run state changes."""
    root = material_root(root)
    instant = instant or datetime.now(timezone.utc)
    settings = read_json(root / 'settings.json', {})
    from daily_run import configuration
    config = configuration(root, settings=settings)
    state = read_json(_state_path(root, dry_run), {})
    if not isinstance(state, dict):
        raise Refused('SCHEDULE_STATE', 'The scheduler progress must be an object.')
    chosen = choices(root, settings, config, state, instant, record=record)
    out = {}
    for name, _, options in _tasks(settings, config):
        saved = state.get(name, {})
        if not isinstance(saved, dict):
            raise Refused('SCHEDULE_STATE', 'The saved task progress must be an object.')
        last = saved.get('attempted_at') or saved.get('completed_at')
        deadline = next_due(options, last, instant, failed=bool(saved.get('failed_at')), since=chosen[name])
        if name == 'mail':
            from mail import status
            mail_last, incomplete = _mail_progress(status(root))
            deadline = max(deadline, next_due(options, mail_last, instant, failed=incomplete, since=chosen[name]))
        out[name] = deadline
    return out


def next_wake(root=HOME, *, instant=None, dry_run=False):
    """Read only; the earliest deadline of any enabled task."""
    found = deadlines(root, instant=instant, dry_run=dry_run)
    return min(found.values()) if found else None


def dry_run_recorder(root):
    """No-op stand-ins for the run, mail check and scan that only log what would have started."""
    log = root / DRY_RUN['log']

    def record(task, instant, **extra):
        log.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with log.open('a') as stream:
            stream.write(json.dumps(dict(task=task, at=instant.isoformat(),
                                         recorded_at=datetime.now(timezone.utc).isoformat(), **extra)) + '\n')

    def daily(root, *, instant):
        record('daily', instant)
        return dict(ok=True, dry_run=True)

    def mail_poll(root, *, instant):
        record('mail', instant)
        return dict(state='complete', dry_run=True, events=[])

    def run(command, **kwargs):
        record('jobs', datetime.now(timezone.utc), command=[Path(command[-1]).name])
        return subprocess.CompletedProcess(command, 0)

    return dict(daily=daily, mail_poll=mail_poll, run=run)


def watch(root=HOME, *, stop_event=None, clock=None, waiter=None, run=subprocess.run, daily=None, mail_poll=None,
          dry_run=False):
    """Wait for actual due instants; re-read preferences while idle, without a frequency floor.

    With dry_run, the run, mail check and scan are replaced by a recorder and progress is
    kept apart from the real schedule, so the real next run is unchanged.
    """
    root = material_root(root)
    stop_event = stop_event or Event()
    clock = clock or (lambda: datetime.now(timezone.utc))
    waiter = waiter or stop_event.wait
    if dry_run:
        stand_in = dry_run_recorder(root)
        run, daily, mail_poll = stand_in['run'], stand_in['daily'], stand_in['mail_poll']
    wake = (lambda folder, *, instant: next_wake(folder, instant=instant, dry_run=True)) if dry_run else next_wake
    report_path = root / (DRY_RUN['report'] if dry_run else '.private/scheduler.json')
    previous = None
    with locked(root / ('.schedule-watch-dry-run' if dry_run else '.schedule-watch'), blocking=False):
        while not stop_event.is_set():
            error = None
            try:
                instant = clock()
                # A change saved while the watcher runs counts from now, never as a missed time.
                note_choices(root, instant=instant)
                deadline = wake(root, instant=instant)
                instant = clock()
                if deadline is not None and deadline <= instant:
                    tick(root, run=run, instant=instant, daily=daily, mail_poll=mail_poll, dry_run=dry_run)
                    instant = clock()
                    deadline = wake(root, instant=instant)
                tasks = {name: value.isoformat() for name, value in deadlines(root, instant=instant, dry_run=dry_run).items()}
                report = dict(version=1, state='waiting' if deadline is not None else 'disabled',
                              next_wake=deadline.isoformat() if deadline else None, tasks=tasks, dry_run=dry_run)
                delay = max(0, (deadline - instant).total_seconds()) if deadline else 1
            except (Refused, OSError, ValueError) as caught:
                error = dict(code=getattr(caught, 'code', 'SCHEDULE_FAILED'), message=str(caught))
                report = dict(version=1, state='held', next_wake=None, error=error, dry_run=dry_run)
                delay = 1
            if report != previous:
                write_json(report_path, report)
                previous = report
            # Short settings checks do not execute scheduled tasks. The final
            # wait can be subsecond; a changed timezone/interval needs no reload.
            if not error and deadline is not None:
                delay = max(0, (deadline - clock()).total_seconds())
            waiter(min(delay, 1) if not error else 1)
    return previous


def tick(root=HOME, run=subprocess.run, instant=None, daily=None, mail_poll=None, dry_run=False):
    root = material_root(root)
    instant = instant or datetime.now(timezone.utc)
    if dry_run:
        stand_in = dry_run_recorder(root)
        run, daily, mail_poll = stand_in['run'], stand_in['daily'], stand_in['mail_poll']
    with locked(root / (".schedule-dry-run" if dry_run else ".schedule"), blocking=False):
        path = _state_path(root, dry_run)
        state = read_json(path, {})
        settings = read_json(root / "settings.json", {})
        from daily_run import configuration, run_daily
        config = configuration(root, settings=settings)
        chosen = choices(root, settings, config, state, instant, record=True)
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
                if not mail_due(options, mail_state, instant, since=chosen[name]):
                    continue
            if not due(options, last, instant, failed=bool(state.get(name, {}).get('failed_at')), since=chosen[name]):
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
    parser.add_argument('--dry-run', action='store_true',
                        help='Record when the run, mail check and scan would start, without starting them; '
                             'progress is kept apart from the real schedule')
    parser.add_argument('--deadlines', action='store_true', help='Print each enabled task\'s next time and exit')
    args = parser.parse_args()
    home = material_root(args.home)
    from review_workspace import contain, marker
    if marker(home):
        contain(home)  # A review copy can start no agent, mail check, website or scan.
    if args.deadlines:
        print(json.dumps({name: value.isoformat() for name, value in deadlines(home, dry_run=args.dry_run).items()}, indent=2))
    elif args.watch:
        try:
            watch(home, dry_run=args.dry_run)
        except KeyboardInterrupt:
            pass
    else:
        print(json.dumps(tick(home, dry_run=args.dry_run), indent=2))
