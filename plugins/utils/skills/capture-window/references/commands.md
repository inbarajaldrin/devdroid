# Command contract

The entrance is `scripts/capture`, using Python 3 standard library. Mac capture uses
Swift and ScreenCaptureKit; Linux capture uses X11 tools. `check` normally only reads and
reports dependencies, actual helper permission, display/session state, and saved policy. It never installs packages or requests permission. Any invocation first completes
a pending Stage Manager restoration left by a crashed run.

```sh
scripts/capture setup --show
scripts/capture setup --set stage_manager=report
scripts/capture list
scripts/capture shot 'literal title or app' -o still.png
scripts/capture step 'literal title or app' frames/
scripts/capture encode frames/ -o steps.mp4 --fps 6
scripts/capture record 'literal title or app' -o live.mp4 --seconds 5 --fps 30
scripts/capture --display :123 shot 'literal title or class' -o still.png
```

## Setup

`setup`, `setup --show` and `check` detect the current platform's prerequisites and
ask nothing. Healthy machines have empty `unanswered` / `setup_unanswered` arrays.
Missing Mac Screen Recording access is named once with System Settings → Privacy &
Security → Screen & System Audio Recording, for the invoking terminal. Missing
command line tools are reported with `xcode-select --install`. No permission prompt
is requested. Mac setup contains no Linux prerequisites.

Linux checks X11 tools, ImageMagick and ffmpeg. Missing packages are reported with
`sudo apt-get install x11-utils imagemagick ffmpeg xvfb` (Debian/Ubuntu; use equivalent
packages on other distributions). Nothing is installed automatically.
An existing owned private display selected by `--display` or `CAPTURE_WINDOW_DISPLAY`
is used without a question; otherwise use `DISPLAY`. A new empty display cannot
capture an app already running on another display. Launch the app on the owned
display first; the tool never relocates the person's windows.

Optional policies are saved atomically in `~/.devdroid/capture-window/settings.json`
with `setup --set feature=choice`. `stage_manager` accepts `switch` (default) or
`report` (refuse thumbnail capture without changing the preference). Old saved
`bring-forward`, `wait` and `ask` policies resolve to `switch`. Per-run overrides use
`--decision stage_manager=report`. No policy asks a question during capture.
Linux `private_display=require` requires explicit `--display`; `prefer` and `shared`
remain available for existing callers. Permission/package answers are legacy data
and do not control prerequisite detection.

## Temporary Stage Manager switch

Still error `-3811`, stream `contentScale < 1`, shrunk geometry, and windows listed
by ScreenCaptureKit but omitted by CG and outside active displays while Stage
Manager is on trigger the switch. Offscreen windows whose frames remain on a
display are refused as another Space or minimization, without switching.
CG visibility and active-display intersection support selection; SCK `isOnScreen`
alone is never a filter. Small dimensions alone do not mean a thumbnail.
A missing CG row is not evidence of closure. Offscreen metadata cannot reliably
distinguish a minimized window from another Space without Accessibility access;
errors state that uncertainty. The tool requests no Accessibility permission.

When the wanted window needs full-size content, the tool acquires a capture lock,
saves the exact original preference value and type to
`~/.devdroid/capture-window/stage-manager-restore.json`, flushes it to disk, then
switches Stage Manager off. It retries against compositor metadata until pixels
are ready. Visible captures never write the preference. Uniform blank pixels alone
do not trigger a switch. Focus is never changed.

Restoration runs in `finally`, including failed captures and SIGINT/SIGTERM, and
verifies the original value before removing the journal. A restoration failure
fails the command and retains the journal. Every Mac capture first restores any
journal left by a crashed run. Captures serialize so one cannot restore another's
active switch. SIGKILL or power loss needs the next capture to perform recovery.
The receipt states `Stage Manager was off for N seconds` and restoration status.

`record` holds one switch for the whole recording. `step --count 3 --interval 1`
holds one switch for all three frames; separate invocations each restore before
returning. There is no arbitrary-command film wrapper. The tool captures directly
without bringing apps forward. App activation cannot meet the background-focus
contract, so there is no bring-forward policy.

Source hashes select cached Swift builds outside the skill. `codesign` checks
cache integrity; invalid binaries are rebuilt. No Python packages are required.

## Matching and outputs

Title and app/class matching is literal and case-insensitive, including punctuation.
Capturable matches rank first, then Stage Manager strip candidates, then largest
area and stable id. This keeps a full-size unavailable utility window from hiding
the wanted app window shrunk in the strip. The receipt reports
match counts and how many unavailable ones were skipped. `--exact` requires exactly
one matching row, including unavailable matches; it does not change substring syntax.
`list` includes `capturable` and `capture_state`; those are metadata checks, with
pixel availability still validated during capture. Closed windows fail distinctly.

Without `-o`, `shot` chooses a unique `capture-<random>.png`. `step` serializes writers
and saves consecutive `frame-000001.png` files with receipt sidecars. `encode` requires
a contiguous sequence with consistent dimensions, pads odd dimensions by one row or
column, and defaults to 6 fps. It warns about mixed/missing identities and about window
id reuse; it never claims provenance is verified. This is checkpoint pacing, not real time.

`record` requires a positive `--seconds` up to 3600 and defaults to 30 fps; allowed
rates are 1–120. It requires meaningful source-pixel change as well as decoded frame
change. Static content fails early in long runs and points to `step`. A brief dark
frame is allowed; uniformly blank output or a sustained blank interval is refused.
Full-resolution variation preserves sparse dark content; sampled spread is diagnostic.
Mac repeats valid frames across idle gaps and refuses thumbnails, unavailable windows,
and a writer that cannot keep real time. Receipts include capture elapsed time.
No output replaces an existing file until its capture/encoding has succeeded.

## Linux display limits

`--display` works before or after the verb and selects an existing X11 display; it
does not create one or prove ownership. Leave login displays alone. Wayland session
variables are reported explicitly: only X11/Xwayland windows are visible here;
native Wayland capture is unsupported. A missing native window is not a missing app.

X11 captures the absolute client rectangle, including related popups within that
rectangle; popup portions outside it are clipped. InputOnly windows are ignored.
Unrelated visual overlap is refused. Live desktop recording polls stacking and
geometry, so a brief occluder appearing between checks can be filmed. **Every Linux
recording receipt warns about this and recommends an owned private display** for
isolation from the person's desktop. `occlusion_guarantee` is always `polled only`.
The tool makes no stronger claim for an arbitrary display argument.

## JSON and exit codes

Each capture prints one JSON object: `tool`, `verb`, `window_title`, `app`, `id`
(string), `pixel_size`, `front_app_before`/`after` (`{app,id}` or null), `frame_spread`,
`output_path`, `warnings`, `ok`, and `exit_code`. Unknown values are null. Foreground
changes made elsewhere remain in the receipt. The tool never changes or restores focus.
Mac recordings also sample foreground identities during capture. Keep receipts
private: actual titles and foreground app names belong to the run, not public evidence.

| Exit | Meaning |
| --- | --- |
| 0 | Success |
| 2 | Invalid arguments, invalid policy |
| 3 | Mac Screen Recording grant absent; no prompt requested |
| 4 | No match, or the selected window closed |
| 5 | Ambiguous `--exact` match |
| 6 | Unavailable, thumbnail, or uniformly blank pixels |
| 7 | Capture, dependency, static live content, timing, encoding, or interrupted run |
| 8 | Unsupported/unavailable X11 display or a required private-display selection missing |

`CAPTURE_WINDOW_HOME` and `CAPTURE_WINDOW_SETTINGS` provide isolated test locations;
normal use needs neither. [Tests](../tests/README.md) describe verified coverage and
the remaining person-run live checks. A still alone cannot prove arbitrary freshness.
