# Import an existing career workspace

The release home is `~/.devdroid/career`. Existing folders are import sources.
Neither a saved workspace pointer nor `career-writers.json` enables in-place harness
writes. `switch_over.py enable` refuses with `MIGRATION_REQUIRED`; its backup and
disable commands remain available. No plugin code is copied into the user home.

This is a runbook for an explicitly requested switch-over. Development and fixture
tests do not authorize migration of the person's actual Career folder, browser
carry, service changes, shell installation, employer calls or final submissions.

## Paths and preservation

| Source | Destination |
| --- | --- |
| `Career/harness/profile.yml`, `settings.json`, `companies.yml` | Files of the same name in `~/.devdroid/career/` |
| `Career/base/cv/`, `_templates/` | `resume/legacy/`, `resume/templates/` |
| `Career/harness/answers/`, screening rules, application answer index | `answers/` |
| `Career/harness/WRITING.md`, `STATE.md` | `writing.md`, `rulings.md` |
| `Career/harness/data/` (except competition projects), `Career/applications/` | `data/`, `data/applications/` |
| Completed `harness/data/chat/thread.jsonl` messages | `data/chat.json`; raw bytes, including any torn tail, also backed up |
| `Career/harness/.private/` | `.private/`; imported service templates retained in `.private/imported-services/` |
| Personal `roles/`, `mods/` | User home `roles/`, `mods/` |
| Converted site knowledge | Private staging, then `~/.opencli/clis/<site>/` |
| Every original file, including unknown evidence and non-job projects | `.private/backups/<attempt>/source/` |

Competitions, portfolio and LinkedIn profile projects remain in `~/Documents/Career`.
After verified health, only mapped job data, the retired jobs code/clients, and
`applications/` become read-only archives. Competition data inside the harness
retains its original permissions. Nothing is deleted. Opaque dependency symlinks are retained as link metadata in
the raw backup without reading their targets; links in active job data require
resolution before import. Special files and linked migration roots refuse. The original CV and other non-job directories
retain their permissions. Existing users whose default home contains copied
`tools/`, `app/` or `web/` get the same transaction: their old home is retained at
`~/.devdroid/career-migrations/<attempt>/original-home`, then the verified data-only
home replaces it. A failed switch restores that original home while retaining any
new data separately. User overrides stay outside the installed plugin; updates
replace its neutral defaults, web base and phone shell.

## Release integration prerequisite

- [ ] Before Aldrin's switch-over, reconcile the Career integration with reviewed
  `dev` containing `signin-keystore`, including its sign-in changes and regenerated
  runtime checksums.

That branch
owns controlled-browser display provisioning and Linux saved-sign-in protection.
Retain Career's shared jobs login, offline carry, disposable-probe isolation and
native grant/request protections during reconciliation. Career's browser
delegation and diagnostic handling must follow sign-in's receipts; Career does
not provision a separate display or browser. Display validation belongs to
sign-in's checklist.

Career reads sign-in's public `list` and `display LOGIN --site SITE` entrances;
neither diagnostic opens a browser. It matches the account, registered site,
holder and active context before using display evidence. It never infers the
holder's display from the client machine's `DISPLAY` variable. Sign-in supplies
the real or owned virtual display and controls its launch and saved-sign-in
protection choices.

Scheduled runs retain the account diagnostic in `data/daily-run.json` and their
daily summary. A stopped browser is reported with no active display evidence;
the diagnostic does not start it. A headless fallback is reported with
`CHROME_HEADLESS_FALLBACK` and the possibility of additional human checks. On a
matching active-context `CHROME_NO_DISPLAY` receipt, Career refuses navigation or
the next fill/upload before its native command. Filling also retains
`browser-display.json` with the application and returns the diagnostic to its
caller. These reports confer no
site grant, sign-in claim or submission authority and are separate from the
approved application content. Final sending checks the owned display again before
dispatch; the person's current exact request remains its authority. Disposable probes retain their isolated headless
setup. Reconciliation of overlapping sign-in files is performed by the devdroid
merge owner before joint validation.

## Preview and confirm once

`/devdroid:update` discovers the old `CAREER_HOME` or saved pointer. If neither
selects a legacy folder and the standard home is absent, it detects
`~/Documents/Career/harness/data/postings`. The concrete importer preview includes
every source path, size and SHA-256, collection counts, path mappings, coordinated
phone choice, adapter conversion plan and reviewed operation commands. Show that
preview with the release notes before confirmation. There is no keep-custom-folder
setup choice.

For a standalone preview, use the installed release's importer and a private plan:

```sh
CAREER_TOOLS='/absolute/installed/career/tools'
CAREER_PYTHON='/absolute/python-with-career-requirements'
CAREER_SOURCE="$HOME/Documents/Career"
CAREER_PLAN='/absolute/private/career-import-plan.json'
CAREER_OPERATIONS='/absolute/private/career-import-operations.json'
umask 077
"$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" preview \
  --source "$CAREER_SOURCE" --operations "$CAREER_OPERATIONS" > "$CAREER_PLAN"
```

Use `--mail-account ACCOUNT` and optionally `--mail-query QUERY` for an existing
watcher when its sign-in account is not already in settings. Missing account is a
hold. `mail.import_watcher` carries the announced-message map, `last_ok`, `last_run`
and auth alert into the private watcher state. `last_ok` is a time, never a Gmail
page token. New users' initial mail window is configured by the mail workflow.

### Settings, locations and draft questions

A harness has no `settings.json`, so the preview's `settings_choices` shows what the
import writes and where each value came from. Confirming the plan digest confirms them.

- `daily_target` (and `daily_run.target`) from `harness/volume.yml`: the sum of every
  channel's `max`. volume.yml ramps each channel from `start` by `step` a day up to
  `max`; /jobs has one fixed target and no ramp, so it takes the total the ramp
  reaches. This rule holds for any harness volume.yml.
- `resume_pdf`: the CV file every harness application that records
  `materials.resume_source` used, only when they all name the same file.
- `resume` (the UTF-8 text the drafter reads): the LaTeX document named in the
  pdflatex log beside that PDF. Its `\input` files are written in place into
  `resume/imported/<name>.tex`; the originals stay in `resume/legacy/`.
- `resume_mode` is never derived; it is the person's CV strategy.

`--choices FILE` (updater `CAREER_MIGRATION_CHOICES`; review copies take the same flag)
is a JSON object with any of `daily_target`, `resume_pdf`, `resume` (paths inside the
source folder), `resume_mode` and `locations` (`{posting id: location text}`). A value
overrides the derived one; `null` declines it. The object is part of the plan digest.

`record_transformations.locations` lists postings whose saved location is only a
degree's fields of study in the posting text (for example "Robotics, Computer
Science" taken from "pursuing a degree in Robotics, Computer Science"). The import
removes that location, so the app shows none, unless `locations` supplies the real
one. The old value stays in the record's `career_import.legacy_location`.

`record_transformations.questions` lists open "Approve as written / Change it"
questions converted to agent drafts: one review box, whose value is the draft the
question showed. The draft becomes a `confirm` question with the form label as its
question, the box value as its context and `applies_to.form_question` set, so an
untouched Send writes that exact text to the application's answers file and an edit
writes the edit. Originals move to `.private/history/imported-questions/`; the
reviewer's note stays in `career_import.agent_note` and the question thread.
Questions that answer several boxes, show a draft that differs from the box, or
belong to other families ("Leave it empty / Fill it", "Change to: ...") stay as
they were, as do answered and dismissed ones.

Aldrin's choices for the switch-over (the eleven locations are read from each
posting's saved page header):

```json
{"resume_mode": "as-is",
 "locations": {
  "akoncagua-ai--ai-ml-engineer-intern-winter-spring-2027-masters-or-phd--20261114": "Lakeland, FL",
  "bosch-group--robot-learning-research-intern-pittsburgh-pa-15222-indeed-com--20261117": "Pittsburgh, PA",
  "dematic-corp--we-offer--20261117": "Grand Rapids, MI (hybrid)",
  "falcomm--ai-ml-software-engineer-graduate-intern-ai-cad-integration--20261117": "Atlanta, GA",
  "kiewit--machine-learning-intern-kiewit-data-services-summer-2027--20261114": "Omaha, NE",
  "mitsubishi-electric-research-laboratorie--internship-humanoid-dexterous-manipulation--20261117": "Cambridge, MA",
  "roboforce--machine-learning-engineer-intern-ai-robotics-milpitas-ca-indeed-com--20261117": "Milpitas, CA",
  "robonex-88-technologies--grad-engineering-intern--20261117": "Atlanta, GA",
  "tetramem--us-2026-software-machine-learning-intern--20261114": "San Jose, CA",
  "toyota-research-institute--robotics-intern-teleoperation-and-spatial-computing--20261117": "Cambridge, MA",
  "toyota-research-institute--robotics-intern-world-action-models-for-robot-policy--20261117": "Cambridge, MA"}}
```

For an existing paired phone, readiness requires both clients. Aldrin's switch-over
waits until the new shell is installed; there is no compatibility layer. A general
web-only user can explicitly choose `--web-only`; it is never inferred from missing
phone evidence. `screens.readiness(root, require_phone=...)` checks protocol 1,
the shipped shell hash, published `data/ota/info.json` hash/build and the installed
receipt in `.private/phone/deploy-state.json`. An unchanged shell needs no rebuild.
Phone deployment and OTA installation are separately performed only when requested;
the importer never fabricates an installed receipt.

For `/devdroid:update`, set `CAREER_MIGRATION_OPERATIONS` before planning. Optional
`CAREER_MIGRATION_MAIL_ACCOUNT`, `CAREER_MIGRATION_MAIL_QUERY`, and explicit
`CAREER_MIGRATION_WEB_ONLY=confirmed` become part of the reviewed plan. Missing
operation commands hold the update before plugin/runtime mutations.

Optional `--company-templates FILE` and `--site-mapping FILE` accept reviewed JSON
objects; the updater exposes these as `CAREER_MIGRATION_COMPANY_TEMPLATES` and
`CAREER_MIGRATION_SITE_MAPPING`. Their exact values participate in the preview
digest. Explicit application hosts can be bound per company through
`site_mapping[name].domains`; careers/feed API hosts never stand in for an
unproved application origin. Observed company/posting application URLs may propose
bindings only with their exact source path, raw SHA-256, row and field value in the
receipt. Explicit caller domains take precedence over these proposals.

Use `--binding-catalog FILE` (updater `CAREER_MIGRATION_BINDING_CATALOG`) for an
explicitly reviewed JSON fixture-proof catalog. The importer embeds the exact
object in the plan digest and forwards it unchanged to conversion during preview,
freshness checks and staged application. Changing a saved catalog requires a new
confirmation; changed source, reader or core fingerprints invalidate stale proof.
Omitting the option retains the converter's default catalog lookup. No catalog
records are generated by migration. Exact safe-refusal evidence remains valid
safety evidence, with deferred readability; it does not establish operability or
permit cutover. Each required binding must be verified with capability `operable`.

After the person confirms the exact standalone preview, apply with its digest:

```sh
"$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" apply \
  --plan "$CAREER_PLAN" --confirm REVIEWED_DIGEST
```

`/devdroid:update apply --plan FILE --yes` calls the same transaction after runtime
health. A changed source or changed operations file requires a fresh preview.
This maintenance confirmation never approves an application or a mail send.

## Operations interface

`MigrationOperations(quiesce, carry, switch, health, rollback, readiness=None)` uses
callbacks receiving a context with `source`, `destination`, `home`, `attempt`,
`evidence`, `require_phone`, `registration_needs`, and `company_mapping`. Before
creating an attempt, readiness receives source/destination/home/require_phone and
registration needs. Each effect returns `{ "ok": true }` on
verified success. Readiness returns the `screens.readiness` contract. The default
readiness implementation is that function; tests inject fixture operations.

The CLI operations file contains reviewed argv arrays named `quiesce`, `carry`,
`switch`, `health`, `rollback`, optionally `readiness`. Placeholders such as `{home}`
and `{source}` are replaced as literal argv text; no shell is invoked. Commands
must emit one JSON result. There is no implicit production service or browser
command: the updating agent supplies and reviews operations for that user's actual
service configuration, schedule, proxy and account ownership.

- `quiesce` proves old daily, app, mail, manual and browser writers stopped. For
  Aldrin, retain `com.aldrin.career-daily-run`, `com.aldrin.career-serve` and
  `com.aldrin.career-gmail-watch` definitions. Preserve the existing 07:00 local
  schedule and timezone; an unavailable service manager is unproven absence.
- `carry` uses sign-in's latest runtime and the shared `jobs` login. Record source
  browser ownership and sites first; offline carry visits no employer. Retain its
  rollback evidence. No credentials, codes or CAPTCHAs are handled by agents.
  It also returns `registrations` matching the preview's exact
  `[{account:"jobs",site,domains,required_for}]`. These are effective sign-in keys
  and declared browser hosts, including platform searches and company overrides.
  Public feeds require no registrations. This proves registration configuration;
  it does not claim signed-in identity or application approval.
- `switch` activates the installed plugin's server and swaps web/proxy, mail and
  background jobs together with the ready phone. New service commands use installed
  `CODE/tools`, standard home data and real OS `HOME`. Inactive templates created by
  setup do not start services. Honor the person's frequency and notification choices.
- `health` verifies the actual clients, data, tokens, watcher continuation and
  services without final actions. Employer checks deferred to Aldrin's requested
  proving run are Workday, SmartRecruiters, Figure Greenhouse, LinkedIn and Indeed.
- `rollback` stops new writers and reverses service/browser/proxy effects while
  retaining new submit, mail and notification evidence. Do not restart old writers
  until uncertain effects and post-switch data have been reconciled.

The updater runs the read-only `migration.py ready --plan FILE` gate before
plugin/runtime changes. The importer checks readiness again before quiescence,
after copying, and after switching.

The importer journals each effect before invoking it. It copies all evidence,
verifies source and backup bytes and native material bytes, compares collection
counts, invokes AST-only `site_adapter_import.convert` into private staging, checks
its complete file/hash receipt, and gates readiness before carry and switch.
The preview includes conversion receipts and existing OpenCLI target hashes/modes;
changed personal adapter files require a fresh preview. Pending conversion items
stop the switch. Existing OpenCLI files are backed up
before publication; failure retains the published versions and restores originals.

Site and company converters share one private staging root. Their combined receipt
hashes the final file union; company layers may update an existing platform
manifest. Canonical company rows retain personal focus `domain`, `require_domain`,
tier, referrals and enabled choices. Executable feed/parser/page configuration,
saved searches and site notes live in OpenCLI layers, with all raw source bytes in
the private backup. General settings stay in Career. Unsupported manual targets
remain visible with nonblocking capability limitations; failed configured code
conversion and unknown browser origins hold the switch. Exact per-company reader
proofs can resolve matching base missing-domain items only when every required
company binding is proved. The original base pending receipt is retained.

When original `settings.sources` is absent, included legacy platforms become
`{name,adapter,enabled,channel}` source selections. Inclusion preserves the legacy
default selection; explicit `enabled:false` remains false. Existing sources,
including an empty list, are preserved exactly. An advertised optional anonymous
backend never adds a selected source. Saved query choices remain in the adapter
and receipt. For an imported enabled source with implemented search, the preview
also proposes enabling its missing intake channel under the original method name.
Confirmed import materializes these read/intake choices. Existing intake choices,
including disabled channels and quotas, remain unchanged; `source_channel_holds`
names selections waiting for an explicit intake choice. Disabled and manual sources
do not enable channels. Fresh setup defaults remain off.
Exact legacy cadence mappings become `settings.source_cadence`;
conflicting choices require review instead of an invented interval or reset.

Unattempted harness `queued` and `approved` records become `new` in Jobs. Their
old selection, rulings and status remain in `career_import` history, while a fresh
personal Apply tap is required before filling. Attempted and terminal records and
submission tombstones retain their no-replay protection. Incompatible fill/review
schemas and old navigation plans move to application
`history/imported/<digest>/`; material links point to that evidence. Old browser
contexts and current requests move to `.private/history/imported-browser/` after
quiescence. They cannot resume authority in the new engine. No submit-intent file
is moved or cleared, and every original artifact also remains in the raw backup.

## Failure and recovery

Receipts live in `~/.devdroid/career-migrations/<attempt>/receipt.json`; successful
homes also retain the receipt under `.private/backups/<attempt>/`. A failure invokes rollback, then keeps the staged home or moves the published
home to `<attempt>/retained-home` and restores the saved pointer/source permissions.
If external writer shutdown is unproven, the published home stays in place with
`.private/migration-hold.json`; the old source is never swapped under a running
writer. The updater leaves runtimes stopped and reports recovery. A clean pre-switch
rollback permits a new attempt with a new directory. Failed rollback, a hard
interruption, or changed post-switch bytes blocks new attempts for reconciliation.
Do not erase that receipt or overwrite retained homes to bypass the hold.

Compare the retained home with the receipt's `verified_home` inventory. Preserve
all new submit intents and confirmations, reconcile mail IDs/cursors and notification
attempts, and resolve uncertain browser outcomes before authorizing recovery. Never
replay Submit, a mail send or another final action because a transaction rolled back.
An interrupted process requires inspecting the effect journal and proving external
ownership before any manual recovery; the importer does not blindly resume it.

Fixture validation proves storage and rollback logic only. It does not establish
live account identity, install the phone shell, switch the actual website, or
verify the deferred employer flows.

## Login and 07:00 commands for the proving run

Keep these operations inside the reviewed transaction. `SIGN_IN_ENTRY` is the
installed sign-in CLI, `EXT_BRIDGE` is the confirmed source ext-bridge directory,
`JOB_SITES` is the reviewed sites JSON, and `SOURCE_CHROME` is its installed
Chrome for Testing executable. Keep all job sites in the one `jobs` login.
Inspect an existing `jobs` record instead of overwriting it. Import only when
that login is absent:

```sh
node "$SIGN_IN_ENTRY" migrate --registry "$EXT_BRIDGE/registry.json" \
  --sites-from "$JOB_SITES" --login jobs
node "$SIGN_IN_ENTRY" carry jobs --source-browser "$SOURCE_CHROME" --offline
```

For Aldrin, the retained review list has 11 job/SSO sites and excludes `claude-ai`.
Review the company import's additional registration needs as part of the same
plan. Recording a site does not grant form writes or assert employer sign-in.
Use sign-in's explicit per-site grant when the person chooses filling; the
current application tap remains the only submission request.

The old launchd daily label is `com.aldrin.career-daily-run`, with
`StartCalendarInterval = {Hour: 7, Minute: 0}`. Its old program invokes
`Career/harness/daily-run/run.sh`. The other live labels to quiesce are
`com.aldrin.career-serve`, `com.aldrin.career-gmail-watch`, and
`com.aldrin.career-phone-deploy`. Preserve their definitions and verify absence
before switching. The new scheduler invokes the installed Python environment
and installed `tools/schedule.py --watch`, with `CAREER_HOME=$HOME/.devdroid/career`
and the real OS HOME. Retain 07:00 and its timezone in `settings.daily_run`
(`"at": "07:00", "timezone": "America/Phoenix", "interval_seconds": 86400`; the
imported settings carry neither, and a daily run without `at` counts 24 hours from
its first run instead of keeping 07:00). Aldrin's mail choice is once a day
(`settings.mail.interval_seconds: 86400`). Before bootstrapping, check
`python3 tools/schedule.py --home "$CAREER_HOME" --deadlines` shows the next
07:00; the watcher computes that deadline and the independent mail/scan deadlines.
Its launchd `RunAtLoad`/`KeepAlive` start the watcher rather than an unconditional
daily run. On Linux install the watcher service and stop any old hourly timer.
See [scheduler service](scheduler-service.md) for catch-up and restart semantics. The scheduler
finds, filters, curates, checks mail and reminds; no schedule setting can enable
filling or submitting.

```sh
launchctl bootout "gui/$(id -u)/com.aldrin.career-daily-run"
launchctl bootout "gui/$(id -u)/com.aldrin.career-serve"
launchctl bootout "gui/$(id -u)/com.aldrin.career-gmail-watch"
launchctl bootout "gui/$(id -u)/com.aldrin.career-phone-deploy"
```

The reviewed switch operation bootstraps the new server, daily and phone
service plists only after the importer publishes verified data and the shell
receipt is ready. Record each new label in transaction evidence. Rollback
boots out those new labels, retains all new request/submit/mail evidence, and
restores the original definitions only after confirming new writers stopped.
Restore the old 07:00 job last. A shutdown that cannot be proven leaves the
migration hold in place instead of restarting old writers.
