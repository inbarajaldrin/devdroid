---
name: capture-window
description: Take a screenshot or recording of an app window on a Mac or Linux (X11) without interrupting what the person is doing. Use for “screenshot this app”, “show me the window”, “record the GUI”, “film this”, “what does the app look like now”, and whenever an agent needs to inspect its own UI work.
---

The person's screen is theirs. Never move, resize, minimize or focus their windows.
When Stage Manager shrinks a wanted window, temporarily switch Stage Manager off,
capture in the background, and restore its exact original preference. This is the
one permitted temporary settings change. Visible windows leave the setting alone.

Prefer the app's own export, then a background still, then checkpoint stills encoded
as a sequence, then live video. An owned private Linux display isolates the GUI from
the person's desktop. App-specific capture recipes belong with the app.

One entrance: `scripts/capture`. Read [the command contract](references/commands.md)
for setup, receipts, failures, and backend limits. Setup detects dependencies and
permissions and asks nothing. Report a missing prerequisite once, with its one
permission location or install command; never request a permission prompt.

Stage Manager restoration is journaled before changing the preference and runs on
success, failure and interruption. The next capture restores a journal left by a
crashed process before doing anything else. Use `step --count N` for several
checkpoints under one switch; recording also switches once for the entire run.
Receipts state how many seconds Stage Manager was off. `stage_manager=report`
opts out of the switch. Capture never changes focus.

Inspect both receipt and picture: still pixels alone cannot prove app freshness.
