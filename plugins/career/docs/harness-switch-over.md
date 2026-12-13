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
| `Career/harness/profile.yml`, `settings.json`, `companies.yml` | Files of the same name in `~/.devdroid/career/` (`companies.yml` rewritten with each company's `login`, `adapter` and `adapter_company`) |
| `Career/base/cv/`, `_templates/` | `resume/legacy/`, `resume/templates/` |
| `Career/harness/answers/`, screening rules, application answer index | `answers/` |
| `Career/harness/narrative.md` (claims), `harness/tools/cv-facts.forbidden.yml` (banned phrases) | `answers/narrative.md`, `answers/forbidden-phrases.yml` |
| `Career/harness/WRITING.md`, `STATE.md` | `writing.md`, `rulings.md` |
| `Career/harness/daily-run/prompt.md` (the old run agent's brief) | `roles/harness/daily-run-prompt.md` (reference only; not a role override) |
| `Career/harness/data/` (except competition projects), `Career/applications/`, `harness/sources/` | `data/`, `data/applications/`, `data/sources/` |
| Job postings in `harness/data/postings/` | `data/postings/`, each with `site`, `login`, `adapter` (and `adapter_company`); competition records stay behind |
| Completed `harness/data/chat/thread.jsonl` messages | `data/chat.json`; raw bytes, including any torn tail, also backed up |
| `harness/data/gmail-watch-state.json` (mail watcher) | `.private/mail.json`: announced IDs, `last_ok`, `last_run` (Q16) |
| `Career/harness/.private/` | `.private/`; imported service templates retained in `.private/imported-services/` |
| Personal `roles/`, `mods/` | User home `roles/`, `mods/` |
| Harness site code: `tools/apply*.py`, `tools/*_page.py`, `tools/opencli_adapters/`, `companies.yml`, `platforms.yml` | Private staging, then `~/.opencli/clis/<site>/`: commands, help text, `NOTES.md` |
| Harness site guides `tools/apply.md`, `tools/apply_<site>.md` | `~/.opencli/clis/<site>/harness-apply*.md`, read with the adapter's notes |
| `harness/volume.yml`, the launchd agents that ran `daily-run/run.sh` and `run_gmail_watch.sh` | `settings.json`: `daily_target`, `daily_run`, `mail` (see below) |
| Every original file, including unknown evidence and non-job projects | `.private/backups/<attempt>/source/` |

Competitions (`competitions.yml`, competition records and assets), the portfolio
(`base/portfolio`, `base/content-library`), the GitHub profile project, YouTube tools
and LinkedIn profile tools remain in `~/Documents/Career` (Q13). The old harness
code, web app, iPhone app, tests, caches and launchd definitions are retired: the
installed plugin replaces them, and they stay in the source and in the backup.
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
- `review_mode`: `one_tap` when the harness's own daily-list tool (`harness/tools/daily.py`)
  says its list was approved with one tap. A moved user keeps the tap mode they chose;
  the two-tap learning start is for new users. Without that evidence nothing is
  proposed. Onboarding's learning state starts from the saved mode, so it never moves
  a moved user back to two taps or offers one tap to someone already on it.
- `daily_run` (`at`, `timezone`, `interval_seconds`): from the launchd agent in
  `~/Library/LaunchAgents/` whose program runs the source's `harness/daily-run/run.sh`
  (read only, never loaded or changed). Its `StartCalendarInterval` gives `at`;
  launchd uses this computer's time zone, so that is the `timezone`; the interval is
  86400. Without `at` the new scheduler counts 24 hours from its first run instead
  of keeping the clock time. The import never turns the run on: `enabled` and the
  stage switches stay as they are until the person turns them on in Settings (or
  names them in the choice).
- `mail` (`interval_seconds`): from the launchd agent that ran the source's
  `harness/tools/run_gmail_watch.sh` (`StartInterval`). The person's own choice
  replaces it.

`--choices FILE` (updater `CAREER_MIGRATION_CHOICES`; review copies take the same flag)
is a JSON object with any of `daily_target`, `resume_pdf`, `resume` (paths inside the
source folder), `resume_mode`, `review_mode`, `daily_run` (`at`, `timezone`,
`interval_seconds`, `retry_seconds`, `enabled` and the stage switches), `mail` (`at`,
`timezone`, `interval_seconds`, `retry_seconds`, `enabled`, `query`,
`immediate_categories`), `locations` (`{posting id: location text}`) and `answers`
(below). A value overrides the derived one (for `daily_run` and `mail`, key by key);
`null` declines it. The object is part of the plan digest. The mail account is
`--mail-account` (below), not a choice key.

`answers` is a list of saved answers the person already gave, each
`{question, value, scope, company | posting_id, given}`: `question` is the form's exact
question text, `scope` is `person` (every application with that question), `employer`
(with `company`, as the source records name it) or `application` (with `posting_id`), and
`given` says where and when he gave it. Work-authorization questions are refused here,
since their answer depends on the job's country. The preview lists each under
`settings_choices.answers.effects` with who it applies to, the source questions it
settles, and whether it adds an answer or replaces one the move would carry. The import
saves them after the harvested answers and before the re-check, as `answers/saved.json`
entries (`answer_source: "import choice"`, `imported_from.given`) with a person label rule
in `answers/labels.json`, so the re-check uses them and Questions does not ask them again.
The receipt lists them under `chosen_answers`.

`record_transformations.locations` lists postings whose saved location is only a
degree's fields of study in the posting text (for example "Robotics, Computer
Science" taken from "pursuing a degree in Robotics, Computer Science"). The import
removes that location, so the app shows none, unless `locations` supplies the real
one. The old value stays in the record's `career_import.legacy_location`.

`record_transformations.questions` counts the old questions by kind. Old questions are
not carried over as they are (Aldrin, 2026-12-08); `tools/question_recheck.py` runs as
the last step of the import:

- Answers move. The answers index's submitted and approved texts become
  `answers/earlier.json` (approved wording). A short answer he gave himself (a question
  he answered, a review box he approved or edited) becomes an `answers/saved.json` entry
  with its meaning, scope (employer, or country for work authorization) and provenance,
  plus its label rule in `answers/labels.json`. Consents, quiz answers, files, wording,
  answers true only for a time window and conflicting answers are not moved; the receipt
  lists each with its reason. A harness profile mapping that reproduces the filled value
  becomes a classifier label rule. `profile.yml` and `answers/screening_rules.yaml` are
  copied as they are.
- Every old question moves to `.private/history/imported-questions/<digest>/` with a
  manifest. Nothing in it is asked again.
- Each live application (picked or queued, filled, never submitted, not closed) is
  re-checked: its stored form (the archived harness review boxes) runs through
  `Workflow._fill_page` on a planning browser, with no site, agent or submit. Questions
  are made by `Workflow.missing_questions` only for required fields nothing covers; an
  identical question at one company is asked once and its answer is kept for that company.
  Drafts need approval only in two-tap mode. Optional fields stay empty; uploads come
  from the CV step; a bot check or code field is left to him at fill. A job's country is
  set from its location (or, with none, from posting text naming only US places).
- The receipt, with the before and after, is `.private/history/question-move.json`.
  `question_recheck.py --home WS --recheck` re-runs the re-check on a workspace.

Aldrin's choices for the switch-over (the eleven locations are read from each
posting's saved page header; one tap and mail once a day are his choices, Q7a and
Q10). The daily run is at 21:00 (9 PM) Phoenix time, once a day: his choice in the review copy
on 2026-12-11 (the old launchd time was 07:00; a Settings bug had saved his 9 PM as 09:00); the time zone is written out so it does
not depend on the machine's zone, and the run stays off until he turns it on. The
answers are the ones he gave in the review copy on 2026-12-09 and 2026-12-12. "Do you have reliable
transportation?" is Yes for every employer (his decision of 2026-12-13: he can arrange a commute, no car yet), so it
is a `person` answer; the Symbotic question names that office's commuter rail station, so it stays with Symbotic.
"Do you have published code?" is a fact about him, so `person`. MERL's "available time frame" keeps all of 2027
for every MERL application (`employer`). His "No" to MERL's "Do you have the Required Specific Experience listedin
the description of this position?" (the form's own spelling) is kept per application, since each posting lists
different experience. Both Bosch internship start/end-date questions are Summer 2027, "05/27 – 08/27", per
application: neither posting offers CPT or another term, and his profile's availability is not changed by it.
His legal name is an answer to the Waymo form's exact question: the engine cannot take
it from `profile.yml`, because no label rule maps that question to
`name.legal_name_passport` (the harness left the box empty) and the engine drops any
profile value still marked `confirm: true`, as the source copy stores it. `daily_target`
is 30, his decision of 2026-12-13 (the import alone would propose 100 from volume.yml). His other 2026-12-13 decisions ride
in the same file: `one_tap_drafts: "person"` (a long drafted answer is held for him in one tap) and `roles`
(coordinator, run agent, worker, drafter and curator on Claude Opus; the reviewer on Codex gpt-5.5; effort high
for worker, drafter, reviewer and coordinator, medium for run agent and curator). The import saves each role through
the role catalog as his confirmed choice (Q19a); without `roles` it leaves them unchosen. He skipped
both Neuralink postings ("No need to submit to Neuralink"); that is recorded in the live
records, not as a choice: the import keeps a record's `status: "skipped"` and its ruling,
and only resets an unattempted `queued` or `approved` record to `new`.

```json
{
 "resume_mode": "as-is",
 "review_mode": "one_tap",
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
  "toyota-research-institute--robotics-intern-world-action-models-for-robot-policy--20261117": "Cambridge, MA"
 },
 "daily_run": {
  "at": "21:00",
  "timezone": "America/Phoenix",
  "interval_seconds": 86400
 },
 "mail": {
  "enabled": true,
  "interval_seconds": 86400
 },
 "answers": [
  {
   "question": "Do you have reliable transportation?",
   "value": "Yes",
   "scope": "person",
   "given": "2026-12-09 in the review copy (Bosch Group)"
  },
  {
   "question": "Will you require a mode of transportation during the timeframe of this internship? *Note- the closest commuter rail station is 5 miles from the office, so a car is the preferred method.",
   "value": "Yes",
   "scope": "employer",
   "company": "Symbotic",
   "given": "2026-12-09 in the review copy (Symbotic)"
  },
  {
   "question": "Please provide your full legal name as it appears on your government ID",
   "value": "Aldrin Inbaraj Augustin Ponraj",
   "scope": "person",
   "given": "2026-12-09 in the review copy (Waymo)"
  },
  {
   "question": "Do you have published code?",
   "value": "Yes",
   "scope": "person",
   "given": "2026-12-12 in the review copy (round 4) (MERL)"
  },
  {
   "question": "What is your available time frame (from Month/Year to Month/Year)?",
   "value": "January 2027 to December 2027",
   "scope": "employer",
   "company": "Mitsubishi Electric Research Laboratories",
   "given": "2026-12-12 in the review copy (round 4) (MERL; all of 2027, as he accepted)"
  },
  {
   "question": "Do you have the Required Specific Experience listedin the description of this position?",
   "value": "No",
   "scope": "application",
   "posting_id": "mitsubishi-electric-research-laboratorie--internship-3d-reconstruction-of-dynamic-scenes--20261114",
   "given": "2026-12-12 in the review copy (round 4) (MERL 3D Reconstruction of Dynamic Scenes)"
  },
  {
   "question": "Do you have the Required Specific Experience listedin the description of this position?",
   "value": "No",
   "scope": "application",
   "posting_id": "mitsubishi-electric-research-laboratorie--internship-embodied-multi-agent-cooperation--20261123",
   "given": "2026-12-12 in the review copy (round 4) (MERL Embodied Multi-Agent Cooperation)"
  },
  {
   "question": "What would be your anticipated start and end dates if selected for this internship? (MM/YY)",
   "value": "05/27 – 08/27",
   "scope": "application",
   "posting_id": "bosch-group--robot-learning-research-intern-pittsburgh-pa-15222-indeed-com--20261117",
   "given": "2026-12-12 in the review copy (round 4) (Bosch Group: Summer 2027, the posting offers no CPT or other term)"
  },
  {
   "question": "What would be your anticipated start and end dates if selected for this internship? (MM/YY)",
   "value": "05/27 – 08/27",
   "scope": "application",
   "posting_id": "bosch-usa--robotics-research-intern--20261031",
   "given": "2026-12-12 in the review copy (round 4) (Bosch USA: Summer 2027, the posting offers no CPT or other term)"
  }
 ],
 "daily_target": 30,
 "one_tap_drafts": "person",
 "roles": {
  "coordinator": {
   "app": "claude",
   "model": "opus",
   "reasoning_effort": "high"
  },
  "run-agent": {
   "app": "claude",
   "model": "opus",
   "reasoning_effort": "medium"
  },
  "worker": {
   "app": "claude",
   "model": "opus",
   "reasoning_effort": "high"
  },
  "drafter": {
   "app": "claude",
   "model": "opus",
   "reasoning_effort": "high"
  },
  "curator": {
   "app": "claude",
   "model": "opus",
   "reasoning_effort": "medium"
  },
  "reviewer": {
   "app": "codex",
   "model": "gpt-5.5",
   "reasoning_effort": "high"
  }
 }
}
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
safety evidence, with deferred readability; it does not establish operability.
Bindings not yet proved `operable` are listed in the preview's
`adapters.deferred_live_checks` and carried in the receipt. They do not hold the data
move: they are the proving run's work (Q15), done with the person after the move,
while the old daily run stays the fallback. No check is ever marked proved by the
import.

After the person confirms the exact standalone preview, apply with its digest:

```sh
"$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" apply \
  --plan "$CAREER_PLAN" --confirm REVIEWED_DIGEST
```

`/devdroid:update apply --plan FILE --yes` calls the same transaction after runtime
health. A changed source or changed operations file requires a fresh preview.
This maintenance confirmation never approves an application or a mail send.

## Aldrin's move, step by step

Follow this on the switch-over day, with Aldrin present. Do not edit the plugin while
a preview or apply runs: the plan records the core code's hashes, so an edit between
preview and apply ends in `MIGRATION_STALE` (start again with a fresh preview).

1. Keep the harness daily run paused (`com.aldrin.career-daily-run` was unloaded on
   2026-12-08). Install the release, then set the paths. `SIGN_IN_SCRIPT` must name
   the installed sign-in entry: the converter reads the harness's OpenCLI JavaScript
   with sign-in's syntax parser (it never runs it).

   ```sh
   umask 077
   CAREER_TOOLS="$HOME/.claude/plugins/.../career/tools"     # the installed release
   CAREER_PYTHON="/absolute/python-with-career-requirements"
   export SIGN_IN_SCRIPT="$HOME/.devdroid/browser/runtime/scripts/sign-in.mjs"
   CAREER_SOURCE="$HOME/Documents/Career"
   PRIVATE="$HOME/.devdroid/career-switch-over"   # private, outside the new home
   mkdir -p "$PRIVATE"
   ```

2. Write `$PRIVATE/choices.json` with Aldrin's choices above, and
   `$PRIVATE/operations.json` with the reviewed commands. Each command prints one
   JSON object (`{"ok": true}` on verified success); `{source}`, `{home}`,
   `{attempt}`, `{evidence}` and `{registration_needs}` are replaced as literal
   argv text. `carry` must echo `registrations` equal to the preview's
   `registration_needs`. The placeholders below are the scripts the updating agent
   writes and Aldrin reviews; none exists in the plugin.

   ```json
   {"quiesce":  ["/bin/bash", "PRIVATE/quiesce.sh", "{source}"],
    "carry":    ["/bin/bash", "PRIVATE/carry.sh", "{registration_needs}"],
    "switch":   ["/bin/bash", "PRIVATE/switch.sh", "{home}"],
    "health":   ["/bin/bash", "PRIVATE/health.sh", "{home}"],
    "rollback": ["/bin/bash", "PRIVATE/rollback.sh", "{attempt}"]}
   ```

   `quiesce.sh` boots out `com.aldrin.career-serve`, `-gmail-watch` and
   `-phone-deploy`, checks all four labels are gone and no harness browser or
   writer is running. `carry.sh` runs the sign-in `migrate` and `carry --offline`
   commands below for the `jobs` login and prints the registrations it proved.
   `switch.sh` bootstraps the new server, scheduler and phone services from the
   installed plugin; `health.sh` checks them without final actions; `rollback.sh`
   boots out the new labels and keeps all new evidence. Readiness uses the plugin's
   `screens.readiness` unless a `readiness` command is given.

3. Preview, read it with Aldrin, then gate and apply:

   ```sh
   "$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" preview --source "$CAREER_SOURCE" \
     --operations "$PRIVATE/operations.json" --choices "$PRIVATE/choices.json" \
     --mail-account MAIL_ACCOUNT > "$PRIVATE/plan.json"
   "$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" ready --plan "$PRIVATE/plan.json"
   "$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" apply --plan "$PRIVATE/plan.json" \
     --confirm "$(jq -r .digest "$PRIVATE/plan.json")"
   ```

   `MAIL_ACCOUNT` is the sign-in Google account connected for Gmail reads
   (`sign-in list`); the harness watcher read the same mailbox through `gws`.

4. What the preview and the new home should show (from the full run on a copy of his
   data, 2026-12-08; differences mean the source changed since, so read them):

   | What | Harness | New home |
   | --- | --- | --- |
   | Job postings | 355 (+121 competition records, which stay) | 355 in `data/postings/` |
   | Postings with `site` and `adapter` | 0 | 355: 176 from `companies.yml`, 137 by the harness routing rules, 14 by `apply_ats`, 28 on 24 new starter adapters |
   | Questions (open) | 321 (73) | 321 (73); 16 "Approve this answer?" questions become drafts |
   | Application folders, files | 128 folders in 65 company folders, 1313 files | same; old form schemas move to each folder's `history/imported/` |
   | Chat messages | 97 | 97 in `data/chat.json` |
   | Mail watcher | 38 handled messages, `last_ok` 2026-12-08T11:30:59Z | `.private/mail.json`: same 38 IDs, window starts at that `last_ok` |
   | CV (`base/cv`), templates | 72 files, 2 templates | `resume/legacy/`, `resume/templates/`, plus `resume/imported/two-page.tex` |
   | Companies | 73 (`ats` only) | 73, each with `login`, `adapter`, `adapter_company` |
   | OpenCLI adapters | harness `tools/` | 59 folders, 602 files in `~/.opencli/clis/` (35 converted, 24 starters) |
   | Helpers kept as notes | | 18 items (`adapters.notes_only`) |
   | Live checks for the proving run | | 44 (`adapters.deferred_live_checks`): Workday 21, Lever 5, SmartRecruiters 4, two each for Amazon, Jobtoolz, LinkedIn, Meta, RealHand, Workable, one each for BambooHR and Indeed |
   | `jobs` login registrations | | 21 site keys with exact domains |
   | Settings | none | `daily_target` 30, `review_mode` one_tap, `resume_mode` as-is, `daily_run` 21:00 America/Phoenix (off until turned on), `mail` on, once a day; 3 saved answers he gave (transportation, Symbotic transportation, legal name) |

   Every one of the 3,864 source files is accounted for: 2,329 copied or imported,
   50 converted into adapter code or notes, 1 into settings, 630 stay in
   `~/Documents/Career` (non-job projects and competition records), 649 retired
   (harness code, apps, tests, caches, service definitions), 205 old form schemas
   kept in application history. All 3,864 are byte-identical in the backup. The app
   then shows Home "73 questions to answer", "237 new jobs to approve", sent 43
   (waiting 37, active 1, closed 5), matching the harness records.

5. After `apply` reports `ok`:
   - `"$CAREER_PYTHON" "$CAREER_TOOLS/schedule.py" --home ~/.devdroid/career --deadlines`
     shows mail at its next daily time, and the daily run once it is turned on.
   - In Settings > Agents, Aldrin chooses app, model and reasoning effort for each
     role (Q19a). With his `roles` choice the import saves all six
     roles; without it an Apply is held with `ROLE_INCOMPLETE` until he chooses them.
   - The daily run stays off until he turns it on (Settings > Schedule); it then
     runs at 21:00 (9 PM) Phoenix time.
   - Postings bound to a starter adapter (`origin: "new adapter"`) apply through the
     shared engine; their worker writes what it learns into that adapter.

6. The proving run (Q15), fill only, headed real Chrome in the `jobs` login: the
   preview's `adapters.deferred_live_checks` lists each unproved read/fill/guard
   check by site. Prove Workday, SmartRecruiters, Figure Greenhouse, LinkedIn and
   Indeed first. The harness stays the fallback until the checklist is met.

### Rehearsing the move on a copy

The full transaction can run on a copy without touching the real home, OpenCLI
folder or services. `migration.py` finds the home (`~/.devdroid/career`), the
pointer, `~/.opencli/clis` and `~/Library/LaunchAgents` through `HOME`, so a scratch
`HOME` holds all of them. Keep the real sign-in runtime for the syntax parser:

```sh
SCRATCH=/absolute/scratch                    # becomes HOME for the run
mkdir -p "$SCRATCH/Library/LaunchAgents"     # copies of the old agents, paths pointed at the copy
export SIGN_IN_SCRIPT="$HOME/.devdroid/browser/runtime/scripts/sign-in.mjs"
export SIGN_IN_HOME="$HOME/.devdroid/browser"
HOME="$SCRATCH" "$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" preview --source /copy/of/Career ...
```

Use stand-in operations that only record their call and print `{"ok": true}`
(`carry` echoes `{registration_needs}` back as `registrations`; a `readiness`
command prints `{"ok": true, "ready": true, "protocol": 1, "web_ready": true,
"phone_ready": true}`). To rehearse rollback, make `health` print `{"ok": false}`
once: the receipt ends `rolled_back`, the published home moves to
`<attempt>/retained-home`, the published adapters move to `<attempt>/adapters-after`,
and the source keeps every byte and mode. To look at the result, copy the new home,
add a `.private/review-copy.json` marker naming the copy, and serve it with
`--review-copy` and the same scratch `HOME` (so the app reads the published adapters).
`review_workspace.py` copies are quicker but convert no adapters and bind no sites,
so their Apply is held with `WORKER_APPLICATION`.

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
changed personal adapter files require a fresh preview. A harness helper the
converter cannot turn into a command is kept as knowledge (Q13b): it is listed under
"Not ported from the harness" in its adapter's `NOTES.md`, with its source file and
reason, and in the preview's `adapters.notes_only`. The worker reads those notes with
the adapter and does that step in the form itself. Other pending conversion items
(failed code conversion, a missing browser origin, a site guide with no adapter)
stop the switch. Existing OpenCLI files are backed up
before publication; failure retains the published versions and restores originals.

Each job posting is bound to its adapter in the preview's
`record_transformations.sites` (`bound`: `{posting id: {site, adapter,
adapter_company, origin}}`), and the import writes `site`, `login`, `adapter` and
`adapter_company` into the record. In order: the posting's application address
(`posting.apply_url`, else `url`) is routed by the harness's own rules, read as data
from `detect_ats` in `harness/tools/apply.py` (only literal `in` and `re.search`
tests that return a literal name; no harness code runs), else by the posting's saved
`apply_ats`, when an adapter of that name was converted. A posting whose company has
a `companies.yml` row takes that row's login, adapter and company layer when the row
agrees with the route (or there is no route). A route to a search platform (LinkedIn,
Indeed, Handshake) uses that platform's login. Otherwise the site is the company's
slug. A posting no harness adapter routes gets a new adapter named after its company
(`new_adapters` lists them): the import stages an empty starter adapter
(`career.json`, `NOTES.md`) so the engine reads and fills its form and the worker
learns the site into that folder (Q21). Without a site every application request is
held with `WORKER_APPLICATION`.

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
and the real OS HOME. The import writes 21:00 and its timezone into
`settings.daily_run` (`"at": "21:00", "timezone": "America/Phoenix",
"interval_seconds": 86400`; his choices file replaces the old launchd agent's 07:00) and his
mail choice, once a day (`settings.mail`: `enabled: true`, `interval_seconds: 86400`,
the `--mail-account` and the watcher's position). Before bootstrapping, check
`python3 tools/schedule.py --home "$CAREER_HOME" --deadlines` shows the next
21:00 once the run is on; the watcher computes that deadline and the independent mail/scan deadlines.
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
