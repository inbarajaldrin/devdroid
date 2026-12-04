# Running the tests

From the repository root:

```sh
python3 -B -m unittest discover -s plugins/utils/skills/capture-window/tests -v
```

Use `-B` so Python does not cache test bytecode beside the relocated skill. All
fixture files, images, movies, setup answers and temporary builds use cache-owned
test directories. The public entrance disables library bytecode writes itself.
`CAPTURE_WINDOW_HOME` and `CAPTURE_WINDOW_SETTINGS` isolate test state. On a remote
Linux run, set the home override to a directory inside the private run folder;
pass the SSH destination through your own environment variable, never this skill.

Unit tests cover parsing, matching, geometry, failures, quality signals, provenance
and receipts. Stage Manager regression tests inject only the preference command
and window pixels, with journals in disposable homes. They verify restoration on
failure, recovery before a capture after a crash, and the shrunk-window switch.
All three were observed failing against the old orchestration. Native policy tests
use generated pixels and metadata.

Mac live tests compile an owned AppKit fixture with activation prohibited. They
capture only that fixture, including sparse dark content and brief dark gaps;
closure, hiding, minimization and resizing affect owned fixture windows only. They
check that neither the fixture nor helper becomes front; unrelated activity is
allowed and remains in receipts. Three concurrent first builds and cache repair
run in an isolated cache. A missing grant fails without a permission prompt.

Linux live tests need Xvfb, Openbox, xterm, glxgears, X11 utilities, ImageMagick,
ffmpeg and ffprobe. They create a private display with `-displayfd` and software
rendering. Owned Xlib overlays use ctypes and the system Xlib, not Python packages.
Coverage includes absolute nonzero geometry, sparse dark content, dark-gap movies,
closure, unrelated occlusion, InputOnly/related overlays, percent paths, concurrent
steps, odd dimensions, static early exit, and SIGTERM child/staging cleanup.

Only an absent platform or private display is skipped, with a reason. Other missing
prerequisites fail. Use `gtimeout` on Mac and `timeout` on Linux for an outer guard.

Live Stage Manager checks use already-open background windows. Verify full-size
pixels, identical foreground identities before/after, the off-time receipt, and
that the final preference value and type match the initial ones. Use `step --count`
to check that a batch holds one switch. Never change focus to prepare a target.
