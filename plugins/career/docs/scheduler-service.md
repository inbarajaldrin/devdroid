# Scheduler service

The generated service runs installed `tools/schedule.py --watch` with the selected
workspace. It waits for the next actual run, mail or scan deadline; there is no
hourly or minute scheduling floor. Without `--watch`, the script remains the
one-wake entrance.

Both entrances use the same cadence validation, due checks, task ordering,
checkpoints and callbacks. Mail and daily choices have independent intervals and
retries. Daily `HH:MM` uses the selected IANA timezone, or this computer's zone
when none is saved. Missed slots catch up once at the next available wake. A
spring clock gap runs at its first valid instant; the repeated autumn hour does
not run the same day's slot twice.

A newly chosen daily time counts from the moment it is saved: turning the run on,
or picking a time that has already passed today, schedules the next occurrence
instead of running straight away. `.private/schedule-choices.json` records when
each task's current choice was first seen (the app records it on save, the watcher
within a second of any other edit). A schedule first seen with earlier runs keeps
its catch-up, so restarts and imports do not lose a missed slot. Every-N cadences
count from the last attempt; a first check runs straight away.

Home's "next run" and each Settings row's "Next" come from `schedule.deadlines`,
the same function the watcher waits on; `.private/scheduler.json` lists the
watcher's own per-task times under `tasks`.

While idle, the watcher checks changed settings at most one second apart. These
checks run no jobs, models, browsers or mail reads. The final wait uses the exact
remaining time, including a fraction of a second. Changed time, timezone or
interval choices need no service reload. Sleep, startup and task duration can
delay execution; OS scheduling is not a hard real-time guarantee. The service
does not wake hardware or provision Chrome's display.

`--dry-run` runs the same watcher, or one wake, with the run, mail check and scan
replaced by a recorder: each firing is a line in `.private/scheduler-dry-run.jsonl`,
progress is kept in `.private/schedule-dry-run.json` and the report in
`.private/scheduler-dry-run.json`, so the real schedule is unchanged.
`--deadlines` prints each enabled task's next time. On a marked review copy the
script installs the review containment first, so it can start no agent, mail
check, website or scan.

`.private/scheduler.json` records the last deadline, disabled state or typed hold;
it does not prove that a service is alive. `data/schedule.json` and the mail
checkpoint remain execution records. Invalid configuration stays observable and
is checked for repair without enabling stages or replacing a missing account.
Cancellation stops further waits. One watcher owns `.schedule-watch`; each
one-wake execution serializes through `.schedule`.

Setup creates inactive templates. macOS `KeepAlive` and `RunAtLoad` start the
watcher; its due check decides whether work runs. Neither template carries a time
of its own (no `StartCalendarInterval` or timer): the time lives only in
`settings.json`. Linux uses a restarting simple service instead of an hourly
timer; `WorkingDirectory=` is written unquoted because systemd does not remove
quotes from it. Setup activates neither. Existing personal
templates are preserved. The reviewed switch must install the watcher and stop
old hourly timers, retaining their backups.

The scheduler finds, filters, curates, reads mail and reminds through enabled
stages. It never fills or submits applications; named current requests and browser
guards remain unchanged.

`test_schedule_watch.py` checks deadlines, short intervals/retries, DST, preference
changes and restart state. It also launches an actual generated service command
in scratch with an external scan-process fixture, without installing services or
contacting accounts.
