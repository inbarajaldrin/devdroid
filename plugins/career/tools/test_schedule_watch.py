"""Service loop deadlines use chosen cadences, with a controllable real scheduler clock."""
import environment
from datetime import datetime, timedelta, timezone
import plistlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from threading import Event

import pytest

from runtime import Refused, read_json, write_json
from schedule import due, next_due, next_wake, watch
from setup import prepare
from test_workflow import system

AT = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)


def configure(system, **choice):
    settings = read_json(system.root / 'settings.json')
    settings['daily_run'] = dict(enabled=True, **choice)
    write_json(system.root / 'settings.json', settings)


def test_daily_deadline_is_selected_minute_not_an_hourly_poll():
    before = datetime(2027, 1, 1, 14, 36, 59, tzinfo=timezone.utc)
    assert next_due({'at':'07:37','timezone':'America/Phoenix'}, None, before) == before + timedelta(seconds=1)


def test_dst_gap_uses_first_valid_instant_and_fold_runs_only_once():
    config = {'at':'02:30', 'timezone':'America/New_York'}
    before = datetime(2027, 3, 14, 6, 55, tzinfo=timezone.utc)
    assert next_due(config, None, before) == datetime(2027, 3, 14, 7, tzinfo=timezone.utc)
    config['at'] = '01:30'
    first = datetime(2027, 11, 7, 5, 30, tzinfo=timezone.utc)
    assert next_due(config, None, first - timedelta(minutes=30)) == first
    assert next_due(config, first.isoformat(), first + timedelta(minutes=30)) == datetime(2027, 11, 8, 6, 30, tzinfo=timezone.utc)
    wake = first + timedelta(minutes=30)
    missed = (first - timedelta(minutes=15)).isoformat()
    assert due(config, missed, wake) and next_due(config, missed, wake) == wake


def test_watch_refreshes_clock_after_computation_instead_of_waiting_past_deadline(system, monkeypatch):
    import schedule
    clock=[AT + timedelta(seconds=.9)]
    stop=Event();waits=[];calls=[]
    def deadline(root, *, instant):
        clock[0] += timedelta(seconds=.2)
        return AT + timedelta(seconds=1)
    def tick(root, *, instant, **kwargs):
        calls.append(instant);stop.set()
    monkeypatch.setattr(schedule,'next_wake',deadline)
    monkeypatch.setattr(schedule,'tick',tick)
    watch(system.root,clock=lambda:clock[0],stop_event=stop,waiter=waits.append)
    assert calls == [AT + timedelta(seconds=1.1)]
    assert waits == [0]


def test_chosen_short_interval_has_no_hour_or_minute_floor_and_restart_preserves_it(system):
    configure(system, interval_seconds=7)
    instants, waits, stop = [], [], Event()
    clock = [AT]
    def day(root, *, instant):
        instants.append(instant)
        if len(instants) == 3:
            stop.set()
        return {}
    def wait(seconds):
        waits.append(seconds)
        clock[0] += timedelta(seconds=seconds)
    watch(system.root, clock=lambda:clock[0], waiter=wait, stop_event=stop, daily=day)
    assert instants == [AT, AT + timedelta(seconds=7), AT + timedelta(seconds=14)]
    assert all(0 < seconds <= 1 for seconds in waits)
    assert next_wake(system.root, instant=AT + timedelta(seconds=15)) == AT + timedelta(seconds=21)
    assert not system.browser.opened and not system.browser.writes and not system.browser.clicks


def test_watch_reloads_changed_interval_without_service_restart(system):
    configure(system, interval_seconds=3600)
    clock, instants, stop = [AT], [], Event()
    def day(root, *, instant):
        instants.append(instant)
        if len(instants) == 2:
            stop.set()
        return {}
    def wait(seconds):
        clock[0] += timedelta(seconds=seconds)
        if clock[0] == AT + timedelta(seconds=1):
            configure(system, interval_seconds=3)
    watch(system.root, clock=lambda:clock[0], waiter=wait, stop_event=stop, daily=day)
    assert instants == [AT, AT + timedelta(seconds=3)]


def test_watch_retries_at_exact_chosen_short_retry_then_recovers(system):
    configure(system, interval_seconds=37, retry_seconds=3)
    clock, calls, stop = [AT], [], Event()
    def day(root, *, instant):
        calls.append(instant)
        if len(calls) == 1:
            raise Refused('FIXTURE_DAILY', 'Temporary fixture failure')
        stop.set()
        return {}
    def wait(seconds):
        clock[0] += timedelta(seconds=seconds)
    watch(system.root, clock=lambda:clock[0], waiter=wait, stop_event=stop, daily=day)
    assert calls == [AT, AT + timedelta(seconds=3)]
    assert not read_json(system.root / 'data/schedule.json')['daily'].get('failed_at')


def test_disabled_watch_only_observes_configuration(system):
    settings = read_json(system.root / 'settings.json'); settings['daily_run']={'enabled':False}
    write_json(system.root / 'settings.json', settings)
    stop = Event()
    def wait(seconds):
        assert seconds == 1
        stop.set()
    watch(system.root, stop_event=stop, waiter=wait, clock=lambda:AT,
          daily=lambda *a, **k:pytest.fail('Disabled schedule executed'))
    assert not (system.root / 'data/schedule.json').exists()
    assert read_json(system.root / '.private/scheduler.json')['state']=='disabled'


def test_independent_mail_and_daily_choose_earliest_due_instant(system):
    configure(system, interval_seconds=7200)
    settings=read_json(system.root / 'settings.json');settings['mail']={'enabled':True,'interval_seconds':37}
    write_json(system.root / 'settings.json',settings)
    write_json(system.root / 'data/schedule.json', {name:{'attempted_at':AT.isoformat(),'completed_at':AT.isoformat()} for name in ('daily','mail')})
    write_json(system.root / '.private/mail.json', {'seen':[],'events':[],'last_completed_at':AT.isoformat()})
    assert next_wake(system.root, instant=AT + timedelta(seconds=1)) == AT + timedelta(seconds=37)


@pytest.mark.parametrize('platform',['darwin','linux'])
def test_inactive_service_templates_run_dynamic_deadline_watcher(tmp_path, platform):
    result=prepare(tmp_path,platform=platform)
    assert result['activated'] is False
    services=tmp_path/'.private/services'
    if platform=='darwin':
        spec=plistlib.loads((services/'dev.career.scan.plist').read_bytes())
        assert spec['ProgramArguments'][-1]=='--watch' and spec['KeepAlive'] is True
        assert 'StartCalendarInterval' not in spec and 'StartInterval' not in spec
    else:
        spec=(services/'career-scan.service').read_text()
        assert 'Type=simple' in spec and '"--watch"' in spec and 'Restart=on-failure' in spec
        assert not (services/'career-scan.timer').exists()


def test_actual_generated_service_process_observes_choice_and_runs_only_due_scan(tmp_path, monkeypatch):
    binary=tmp_path/'bin';binary.mkdir()
    log=tmp_path/'scan-calls.jsonl'
    node=binary/'node'
    node.write_text('#!'+sys.executable+'\nimport json,os,sys\nwith open(os.environ["FIXTURE_SCAN_LOG"],"a") as f:f.write(json.dumps(sys.argv[1:])+"\\n")\n')
    node.chmod(0o700)
    monkeypatch.setenv('PATH', str(binary)+os.pathsep+os.environ['PATH'])
    monkeypatch.setenv('CAREER_PYTHON',sys.executable)
    root=tmp_path/'workspace'
    prepare(root,platform='darwin')
    spec=plistlib.loads((root/'.private/services/dev.career.scan.plist').read_bytes())
    env=dict(os.environ,**spec['EnvironmentVariables'],FIXTURE_SCAN_LOG=str(log))
    process=subprocess.Popen(spec['ProgramArguments'],cwd=spec['WorkingDirectory'],env=env,
                             stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    def until(predicate):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            assert process.poll() is None, process.stderr.read() if process.poll() is not None else ''
            if predicate():return
            time.sleep(.02)
        pytest.fail('The generated service did not observe its schedule before the fixture deadline')
    try:
        until(lambda:(root/'.private/scheduler.json').exists())
        assert not log.exists()
        settings=read_json(root/'settings.json');settings.update(scheduled_scans='Enabled',scan={'interval_seconds':1})
        write_json(root/'settings.json',settings)
        until(lambda:log.exists() and len(log.read_text().splitlines())>=2)
        calls=[json.loads(line) for line in log.read_text().splitlines()]
        assert all(len(argv)==1 and Path(argv[0]).name=='scan.mjs' for argv in calls)
        assert read_json(root/'data/schedule.json')['jobs']['completed_at']
    finally:
        process.terminate()
        process.communicate(timeout=5)
