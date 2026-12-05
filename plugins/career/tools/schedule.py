"""Hourly wake checks for enabled fixed daily work and company scans."""
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from runtime import HOME, Refused, locked, now, read_json, write_json


def tick(root=HOME, run=subprocess.run, instant=None, daily=None):
    root = Path(root).expanduser().resolve()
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
            tasks.append(('daily', None))
        if settings.get("scheduled_scans") == "Enabled" and not (config.get('enabled') and config.get('scan')):
            tasks.append(('jobs', ["node", str(root / "tools/scan.mjs")]))
        for name, command in tasks:
            interval = 86400
            if state.get(name, {}).get("failed_at"):
                interval = 3600  # Retry on the next scheduled wake, rather than losing a day.
            last = state.get(name, {}).get("attempted_at") or state.get(name, {}).get("completed_at")
            if last and (instant - datetime.fromisoformat(last)).total_seconds() < interval:
                continue
            try:
                if name == 'daily':
                    (daily or run_daily)(root, instant=instant)
                    failed = False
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
            raise Refused("SCHEDULE_FAILED" if 'daily' in failures else "SCAN_FAILED", "Scheduled work failed: " + ", ".join(failures) + "; completion was not advanced.")
        return state


if __name__ == "__main__":
    tick()
