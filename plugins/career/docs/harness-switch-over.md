# Existing harness: planned writer switch

This is a future, personal maintenance action on the chosen switch-over day. Until then, the harness remains the sole writer and `/jobs` refuses all harness mutations. Installing or updating the plugin, choosing a workspace, importing a login, and carrying a browser profile do not enable the career writer. No shared lock coordinates the two systems. They must never run as concurrent writers.

This procedure operates in place. `/devdroid:update` must also support an explicitly approved, reversible reorganisation of existing harness users onto `/jobs`, with personal extensions outside plugin code. The destination layout and extension locations are pending decisions. This writer adapter does not choose or execute that migration. Do not infer a migration layout from this procedure, move user extensions, or run `setup.prepare` against an existing harness. The migration needs its own reviewed mapping, extension destinations, backup and rollback.

## Record the maintenance plan

Choose a day and a quiet period away from 07:00 local time. Record the person responsible, installed plugin revision, exact Python executable with the plugin requirements installed, sign-in entry, source browser executable, any extra agents/services, and current app and mail configuration. Keep a copy of the installed launchd plists and relevant private career/sign-in configuration in a private maintenance folder outside Career. Tokens and browser state belong in that private backup, never in the plugin repository or a chat transcript.

The current harness jobs are:

| Writer | launchd label | Existing entry |
| --- | --- | --- |
| Daily run, 07:00 | `com.aldrin.career-daily-run` | `Career/harness/daily-run/run.sh` |
| App API | `com.aldrin.career-serve` | `Career/harness/tools/run_serve.sh` |
| Mail watcher | `com.aldrin.career-gmail-watch` | `Career/harness/tools/run_gmail_watch.sh` |

The existing app and watcher use port **7480**. Their endpoint, token contract and client compatibility must remain unchanged unless the person explicitly approves an upgrade. Whether to preserve the verified existing contract or upgrade the server, token/pairing flow and clients together is a pending migration decision. Port 7490 is the plugin default, not an authorized replacement for 7480. Record the verified token file path, bind/proxy configuration, watcher endpoint and installed client versions without printing token contents.

Also inspect `com.aldrin.career-phone-deploy`, manual shells, coordinator sessions, cron and other hosts. Stop any that could launch old writers or alter the app installation during maintenance. The enable check can verify only the supplied launchd labels; `--quiesced` is the person's attestation about all other writers and browser callers.

Fill these values with reviewed absolute paths in the person's terminal. `CAREER_TOOLS` points at the installed plugin, not `Career/harness/tools`.

```sh
CAREER_ROOT='/Users/aldrininbaraj/Documents/Career'
CAREER_TOOLS='/absolute/installed/career/tools'
CAREER_PYTHON='/absolute/python-with-career-requirements'
CAREER_MAINTENANCE='/absolute/private/maintenance-folder'
CAREER_BACKUP="$CAREER_MAINTENANCE/Career-before-switch.tar.gz"
SIGN_IN_ENTRY='/absolute/installed/sign-in/scripts/sign-in.mjs'
CAREER_SOURCE_BROWSER='/absolute/Chrome-for-Testing/executable'
```

Use a fresh maintenance directory. Check the saved daily plist still says `Hour: 7`, `Minute: 0` and record the machine timezone. Do not silently change the run's local-time meaning.

## Quiesce, then back up

Finish or stop all application work. For every possible submit, record whether there is positive confirmation, explicit non-submission evidence, or an uncertain outcome. Preserve `submission.clicked_at`, `attempted_at`, `submitted_at`, confirmation files, `submit-intent.json`, browser handles and navigation journals. An uncertain submit must not be replayed, including after rollback.

Unload the old writers. Run each command separately; investigate errors rather than treating them as proof the job stopped.

```sh
launchctl bootout "gui/$(id -u)/com.aldrin.career-daily-run"
launchctl bootout "gui/$(id -u)/com.aldrin.career-serve"
launchctl bootout "gui/$(id -u)/com.aldrin.career-gmail-watch"
```

Verify each with `launchctl print gui/UID/LABEL`: it must fail with “Could not find service”. A permission error or unreachable launchd domain does not prove absence. Verify there are no surviving manual child processes or remote writers, and stop the old browser callers before any carry. Keep the installed old plists available for rollback; do not bootstrap them during the switch.

Create the data backup only after quiescence:

```sh
"$CAREER_PYTHON" "$CAREER_TOOLS/switch_over.py" backup \
  --workspace "$CAREER_ROOT" --backup "$CAREER_BACKUP"
tar -tzf "$CAREER_BACKUP"
```

The command reads the source and creates a mode-0600 archive plus a SHA-256 manifest outside Career. It refuses to replace a backup. The archive includes the entire Career tree: applications, profile, rules, chat, Questions, submission evidence and user extensions. Preserve the matching `.tar.gz.json` manifest. Verify that the listing includes `Career/harness/data`, `Career/harness/profile.yml`, `Career/harness/STATE.md`, `Career/harness/WRITING.md` and `Career/applications`. If anything writes again after this backup, quiesce and create a new backup with a new filename before proceeding. The enable command verifies archive identity and bytes, not whether an external writer changed the source after backup.

## Carry, separately authorized

An imported nonempty sign-in login remains blocked until the person explicitly chooses carry after the old browser callers have stopped. Preserve the selected shared login and all reviewed employer/SSO origins; never create, split or replace accounts as part of this switch. If a login import is required, review its registry and complete sites mapping first, using sign-in's documented `migrate --registry FILE --sites-from FILE --login LOGIN` operation. Import does not copy the profile or prove signed-in identity.

For an already imported login named `jobs`, the separately authorized offline carry command is:

```sh
node "$SIGN_IN_ENTRY" carry jobs --source-browser "$CAREER_SOURCE_BROWSER" --offline
```

Read the result and preserve its rollback instructions and retained source state. Offline carry contacts no employer website and leaves identity checks unverified. Failed or incomplete encrypted-state carry is a stop, not permission to open the profile or reset the keychain. Later employer checks require their own authorization and `check jobs --site SITE` for each reviewed origin. Do not start the old harness bridge against a profile now owned by sign-in.

## Enable the writer

Only the person runs this in an interactive terminal after the data backup and any separately approved carry have succeeded:

```sh
"$CAREER_PYTHON" "$CAREER_TOOLS/switch_over.py" enable \
  --workspace "$CAREER_ROOT" --backup "$CAREER_BACKUP" --quiesced \
  --retired-job com.aldrin.career-daily-run \
  --retired-job com.aldrin.career-serve \
  --retired-job com.aldrin.career-gmail-watch
```

Add `--retired-job LABEL` for every other stopped launchd writer. Type `enable` at the prompt. Piped input is refused. The command verifies all three mandatory labels are unloaded and records ownership in `~/.devdroid/career-writers.json`; it starts no service and writes no Career data. It refuses unknown launchd state, absent/corrupt backups, malformed writer registry and repeated enable.

Check the public read entrance and offline health before any writes:

```sh
"$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$CAREER_ROOT" list postings
"$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$CAREER_ROOT" check --offline
```

`Workflow(Career)` and `Workflow(Career/harness)` now use `Career/harness` for settings, profile, rules and data. Artifacts remain under `Career/applications/<company>/<YYYY-MM>_<slug>`; recorded `materials` paths win. Chat remains `harness/data/chat/thread.jsonl`, retaining app delivery and resolution fields. Writer enable neither changes settings nor grants submit approval. The harness health result checks storage shape and ownership only; `live_verified: false` is not proof that sign-in, models, mail or scans work. Resolve those capabilities separately before enabling their features.

## Existing forms require review

Old harness form fills and per-box reviews may have incompatible schemas. `/jobs` explicitly refuses them with `HARNESS_REVIEW_REQUIRED`; it does not copy their approvals. Before rebuilding an individual application, inspect its saved submission evidence and active browser state. Do not rebuild or replay any attempted or uncertain application. The reader treats old `clicked_at`/`submitted_at`/confirmation evidence and historical outcomes as attempts for the no-replay guard.

For a verified never-attempted application only, archive its old fill/review and dependent plan/step checkpoints together in a private application-local archive, preserve its drafts and original record, and release any current active form through the normal public entrance. Review that archive operation with the person first; this switch command performs no such conversion. Then use `/jobs` to rebuild the current form, review its warnings and boxes, and obtain a new personal approval tied to the exact fill digest. Do not remove submission evidence, repurpose old approvals, or edit a record's status to bypass a refusal. A torn chat line likewise requires preserving and repairing the saved thread before any chat write.

## Move the app, mail and 07:00 run

Do not generate or start the replacement app service until its endpoint/token/client decision has been made. Set `CAREER_API_PORT`, `CAREER_TOKEN_PATH` and `CAREER_APP_CONTRACT` to the reviewed values. The contract must be `preserve-verified` only after verifying current clients and watcher against the replacement API, or `upgrade-approved` after the person approves the coordinated upgrade and rollback. Preserving a port alone does not establish protocol compatibility. Keep the existing 7480 configuration and token in place while that decision is pending.

Use the merged plugin's documented daily/mail entrances. Keep all optional stages disabled until their settings and read-only account routes have been reviewed. No scheduler approves an application. The old mail cursor and new mail cursor have different contracts: retain the old one in the backup and choose an explicit bounded read window/deduplication policy before enabling new mail reads; do not guess a cursor conversion or replay the old watcher.

Prepare inactive new plists in the private maintenance folder with these exact properties:

| Property | App | Daily |
| --- | --- | --- |
| Label | `dev.career.server` | `dev.career.daily` |
| ProgramArguments | `[CAREER_PYTHON, CAREER_TOOLS/serve.py, --bind, 127.0.0.1, --port, CAREER_API_PORT, --link-bind, off]` | `[CAREER_PYTHON, CAREER_TOOLS/daily_run.py, --home, CAREER_ROOT]` |
| WorkingDirectory | `CAREER_ROOT/harness` | `CAREER_ROOT/harness` |
| EnvironmentVariables | `CAREER_HOME=CAREER_ROOT/harness`, real `HOME`, reviewed `PATH` and dependency entries | Same |
| KeepAlive | `true` | Absent |
| RunAtLoad | `true` | `false` |
| StartCalendarInterval | Absent | `{Hour: 7, Minute: 0}` |
| StandardOutPath / StandardErrorPath | Private logs outside Documents | Private logs outside Documents |

Use absolute values in plist strings; launchd does not expand shell variables. Generate the inactive files after reviewing the values above:

```sh
export CAREER_ROOT CAREER_TOOLS CAREER_PYTHON CAREER_MAINTENANCE
export CAREER_API_PORT CAREER_TOKEN_PATH CAREER_APP_CONTRACT
"$CAREER_PYTHON" - <<'PY'
import os
from pathlib import Path
import plistlib

root = Path(os.environ['CAREER_ROOT']).resolve()
tools = Path(os.environ['CAREER_TOOLS']).resolve()
python = Path(os.environ['CAREER_PYTHON']).resolve()
staging = Path(os.environ['CAREER_MAINTENANCE']).resolve()
port = int(os.environ['CAREER_API_PORT'])
token = Path(os.environ['CAREER_TOKEN_PATH']).expanduser()
contract = os.environ['CAREER_APP_CONTRACT']
assert 1 <= port <= 65535 and token.is_absolute(), 'Review the endpoint and token path first'
assert contract in ('preserve-verified', 'upgrade-approved'), 'Endpoint/token/client decision is pending'
if contract == 'preserve-verified':
    assert token.is_file() and token.stat().st_size > 0, 'Retain the verified existing token; do not generate a replacement'
logs = Path.home() / 'Library/Logs/Career/jobs'
logs.mkdir(parents=True, exist_ok=True, mode=0o700)
environment = {'CAREER_HOME': str(root / 'harness'), 'HOME': str(Path.home()),
               'PATH': '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin'}
# Add only reviewed dependency-location variables needed by the installed plugin.
for name, arguments in (
    ('server', [str(python), str(tools / 'serve.py'), '--bind', '127.0.0.1',
                '--port', str(port), '--link-bind', 'off']),
    ('daily', [str(python), str(tools / 'daily_run.py'), '--home', str(root)]),
):
    label = 'dev.career.' + name
    content = {'Label': label, 'ProgramArguments': arguments,
               'WorkingDirectory': str(root / 'harness'),
               'EnvironmentVariables': dict(environment, **({'CAREER_TOKEN_PATH': str(token)} if name == 'server' else {})), 'RunAtLoad': name == 'server',
               'StandardOutPath': str(logs / (name + '.log')),
               'StandardErrorPath': str(logs / (name + '.log'))}
    if name == 'server':
        content['KeepAlive'] = True
    else:
        content['StartCalendarInterval'] = {'Hour': 7, 'Minute': 0}
    with (staging / (label + '.plist')).open('xb') as stream:
        plistlib.dump(content, stream)
PY
plutil -lint "$CAREER_MAINTENANCE/dev.career.server.plist"
plutil -lint "$CAREER_MAINTENANCE/dev.career.daily.plist"
plutil -p "$CAREER_MAINTENANCE/dev.career.server.plist"
plutil -p "$CAREER_MAINTENANCE/dev.career.daily.plist"
```

Do not use `setup.prepare` or an hourly scan template to regenerate this existing workspace. Retain the new plists in the maintenance record, and copy the reviewed files to `~/Library/LaunchAgents/dev.career.server.plist` and `dev.career.daily.plist` only when ready. If either destination already exists, inspect and retain it before deciding whether to replace it.

Start the app first:

```sh
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/dev.career.server.plist"
```

Execute only the approved endpoint/token/client plan. In preservation mode, verify the existing token remains unchanged and that current clients, watcher and proxy still use the verified 7480 endpoint; do not trigger a new pairing flow or rotate the token. In upgrade mode, upgrade and pair clients using the reviewed contract, verifying Questions/chat/application views, watcher behavior and file links before changing any proxy. Retain the old token, clients and proxy settings for rollback. Do not reuse old autopair flags, repoint a proxy, or expose a public listener by assumption. Keep the old writer services unloaded until rollback is chosen.

Have the person review the private `harness/settings.json` changes, retaining all existing keys. `daily_run` stages are explicit booleans: `enabled`, `gather`, `intake`, `scan`, `mail`, `prepare`, `submit`. Initially leave `enabled: false` and all stages false; leave existing `scheduled_scans` disabled to avoid an independent overlapping scan. Once the merged daily and mail configuration is reviewed, enable only the chosen stages. `submit` must remain off until fresh personal approvals and the ordinary exact-digest gate have been verified. Review notifications separately; do not enable or send a message just because the writer changed.

After reviewing the fixed daily plan, bootstrap its 07:00 service:

Daily approval staging retains the complete workspace, including arbitrary extension inputs, rather than guessing which `site`, `portfolio`, `.git`, `.venv` or `node_modules` trees are irrelevant. It performs a metadata-only inventory before copying and refuses above **256 MiB or 20,000 entries**. The copy enforces those limits again if inputs grow. Lock files are the only excluded inputs. Cyclic links, special files and unreadable inputs also refuse staging. No file is silently dropped to make approval fit.

These are capacity guards, not a measured latency claim. Before enabling daily approvals, measure the actual workspace with this read-only entrance; it creates no backup, copy or writer grant:

```sh
export CAREER_ROOT CAREER_TOOLS
"$CAREER_PYTHON" - <<'PY'
import json
import os
import sys
sys.path.insert(0, os.environ['CAREER_TOOLS'])
from runtime import measure_snapshot
print(json.dumps(measure_snapshot(os.environ['CAREER_ROOT']), indent=2))
PY
```

If it refuses the budget, keep daily batch approval disabled until the person reviews a bounded snapshot scope that explicitly retains all extension dependencies, or reviews measured copying cost and explicitly changes the limits at the integration call. Do not automatically retry with larger limits or exclude trees by name. Individual existing workflow decisions and the one-time full maintenance backup are separate from this bounded staging operation.

```sh
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/dev.career.daily.plist"
launchctl print "gui/$(id -u)/dev.career.daily"
```

Verify the next run is 07:00 in the recorded timezone. Do not `kickstart` or manually invoke an enabled daily run as a harmless health check: enabled stages can write or submit. Observe the first scheduled run's durable result and failed stage, verify mail/notification outcomes without replay, and advance no failed completion cursor manually. A failed stage or human-only action needs a visible stop, not a blanket retry of uncertain effects.

## Roll back without replay

Stop and unload the new daily service and API, plus any new manual writer. Verify processes have exited and retain their logs, latest records, notification attempts, submit intents and browser evidence. Then the person runs:

```sh
launchctl bootout "gui/$(id -u)/dev.career.daily"
launchctl bootout "gui/$(id -u)/dev.career.server"
"$CAREER_PYTHON" "$CAREER_TOOLS/switch_over.py" disable --workspace "$CAREER_ROOT"
```

Type `disable`. This restores `/jobs` read-only refusal and starts no old service. Preserve a second private backup of the post-switch tree before reconciling it. If there were no post-switch writes, the original data can stay in place. Otherwise compare a restored copy of the pre-switch archive in an empty staging folder with the latest data and reconcile the differences explicitly; do not overwrite new submission evidence with an old snapshot. Transfer `attempted_at` back into the old harness's `clicked_at` guard where necessary, retain original approval invalidations, reconcile completed mail IDs without replay, and keep all uncertain effects unresolved until inspected. Do not bootstrap old writers until that compatibility review is complete.

Browser rollback is a separate sign-in operation using the carry result's documented retained source state. Disabling the career writer does not reverse carry or make concurrent profile access safe. Restore the chosen browser ownership and app proxy configuration before restarting their old callers.

When data and browser ownership have been reconciled, bootstrap the saved old app and mail plists, verify them, and restore the saved daily plist with its original 07:00 schedule last. Confirm that the new daily job remains unloaded. Never repeat Submit, uncertain mail effects, notification publication or failed account actions merely because a service changed.
