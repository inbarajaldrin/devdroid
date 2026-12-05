# Scheduler service

The generated service runs installed `tools/schedule.py --watch` with the selected
workspace. It waits for the next actual run, mail or scan deadline; there is no
hourly or minute scheduling floor. Without `--watch`, the script remains the
one-wake entrance.

Both entrances use the same cadence validation, due checks, task ordering,
checkpoints and callbacks. Mail and daily choices have independent intervals and
retries. Daily `HH:MM` uses the selected IANA timezone. Missed slots catch up once
at the next available wake. A spring clock gap runs at its first valid instant;
the repeated autumn hour does not run the same day's slot twice.

While idle, the watcher checks changed settings at most one second apart. These
checks run no jobs, models, browsers or mail reads. The final wait uses the exact
remaining time, including a fraction of a second. Changed time, timezone or
interval choices need no service reload. Sleep, startup and task duration can
delay execution; OS scheduling is not a hard real-time guarantee. The service
does not wake hardware or provision Chrome's display.

`.private/scheduler.json` records the last deadline, disabled state or typed hold;
it does not prove that a service is alive. `data/schedule.json` and the mail
checkpoint remain execution records. Invalid configuration stays observable and
is checked for repair without enabling stages or replacing a missing account.
Cancellation stops further waits. One watcher owns `.schedule-watch`; each
one-wake execution serializes through `.schedule`.

Setup creates inactive templates. macOS `KeepAlive` and `RunAtLoad` start the
watcher; its due check decides whether work runs. Linux uses a restarting simple
service instead of an hourly timer. Setup activates neither. Existing personal
templates are preserved. The reviewed switch must install the watcher and stop
old hourly timers, retaining their backups.

The scheduler finds, filters, curates, reads mail and reminds through enabled
stages. It never fills or submits applications; named current requests and browser
guards remain unchanged.

`test_schedule_watch.py` checks deadlines, short intervals/retries, DST, preference
changes and restart state. It also launches an actual generated service command
in scratch with an external scan-process fixture, without installing services or
contacting accounts.
