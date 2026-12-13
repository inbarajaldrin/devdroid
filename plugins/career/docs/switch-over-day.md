# Switch-over day (Aldrin)

The ordered checklist for moving Aldrin's harness (`~/Documents/Career`) onto the
released `/jobs` engine, run by the lead with Aldrin present. The importer, its
transaction and its recovery rules are in [the import runbook](harness-switch-over.md);
this file adds the exact commands, expected output, stop conditions and rollback for
Aldrin's machine, and the five live fill checks.

Nothing here submits an application. Submitting needs Aldrin's current request (Q6),
and the live checks stop before Submit by design.

Order of the day:

1. Preconditions (release, Python, kit, ports)
2. Import the `jobs` login and carry it offline
3. Fill grants for the five check sites (Aldrin approves each)
4. The five live checks, fill only, in the proving home
5. The final switch: preview, confirm, apply
6. Rollback, if any step fails
7. Checklist met: retiring the harness

Stop at the first failed step. Every "stop" below means: do not go on, keep all
output, and decide with Aldrin.

## Names used below

Paste this block into the terminal first. Every later command uses these names.

```sh
export DEVDROID="/Users/aldrininbaraj/Documents/Projects/untitled folder/agents/dev/plugins/devdroid"
export SIGN_IN_ENTRY="$HOME/.devdroid/browser/runtime/scripts/sign-in.mjs"
export CAREER_CODE="$HOME/.claude/plugins/cache/devdroid/career/1.0.0"
export CAREER_TOOLS="$CAREER_CODE/tools"
export CAREER_PYTHON="$HOME/.devdroid/career-venv/bin/python"
export CAREER_SOURCE="$HOME/Documents/Career"
export EXT_BRIDGE="/Users/aldrininbaraj/Documents/Projects/untitled folder/agents/dev/browser-extensions/_shared/ext-bridge"
export SOURCE_CHROME="$EXT_BRIDGE/.cache/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
export KIT="$HOME/.local/share/career-switch-over"
export JOB_SITES="$KIT/job-sites.json"
export PROVE="$HOME/.local/share/career-proving/home"
```

| Name | What it is |
| --- | --- |
| `SIGN_IN_ENTRY` | Sign-in's installed runtime CLI (the copy every login uses) |
| `CAREER_CODE` | The installed career plugin (stable path `.../career/1.0.0`) |
| `CAREER_PYTHON` | A Python 3.13 environment with career's requirements, outside the career home |
| `EXT_BRIDGE` | The harness's browser bridge folder; `registry.json` there lists the `jobs` bridge (profile `profiles/jobs`, port 19226) |
| `SOURCE_CHROME` | The Chrome for Testing 149.0.7827.22 that last opened the harness `jobs` profile |
| `KIT` | The reviewed switch-over kit (sites list, registry, operations file and script) |
| `PROVE` | The proving home: a private, writable import of the harness used only for the live checks |

## 1. Preconditions

### 1.0 Private trial install (his choice, 2026-12-13)

Instead of waiting for a `dev` release, the move runs from a pinned checkout of
`career-update-path` (a private trial on this Mac). Nothing here touches the devdroid
marketplace checkout (`$DEVDROID`, another session's working tree): `tools/deploy.mjs`
is not used, because its local mode checks out the deployed commit inside that
marketplace folder.

```sh
export TRIAL="/Users/aldrininbaraj/Documents/Projects/untitled folder/agents/dev/plugins/devdroid-career-trial"
git -C "$DEVDROID" worktree add --detach "$TRIAL" career-update-path   # pin today's tip; never move it during the trial
export CAREER_CODE="$TRIAL/plugins/career"
export CAREER_TOOLS="$CAREER_CODE/tools"
node "$TRIAL/plugins/sign-in/scripts/runtime-check.mjs"                 # Runtime checksums and file list match.
node "$TRIAL/plugins/sign-in/scripts/sign-in.mjs" setup --sites none --google no
```

- The worktree add only creates the new folder (git metadata is shared with the other
  worktrees). Use these `CAREER_CODE`/`CAREER_TOOLS` values instead of the plugin cache
  path in "Names used below"; the service plists written at the switch point here, so the
  trial folder must stay at that commit until a real release replaces it.
- `sign-in.mjs setup` upgrades the one installed sign-in runtime
  (`~/.devdroid/browser/runtime`, `install.json`) to this branch's code, which contains
  `dev` plus career's `context`, `migrate --login` and `carry --offline`. Login profiles
  and accounts are kept; every login on this Mac then uses the new runtime. Run it with
  Aldrin present (it can ask for the keychain); then `SIGN_IN_ENTRY` below is that runtime.
- The Claude Code `/jobs` skill stays the installed plugin from the marketplace; the
  app, importer, scheduler and agents run from `$CAREER_TOOLS` and need no plugin install.

### 1.1 The reconciled release is installed

The reconciliation is done on `career-update-path`; the release is not. Checked on
2026-12-08 with read-only git:

- `dev` was merged into `career-update-path`: `2eca003` ("Merge dev into
  career-lead-reconcile"), then `1afeb03` into `career-update-path`. The tips of
  `dev` (`5bfb511`) and `signin-keystore` (`9421046`) are ancestors of
  `career-update-path`.
- Both sign-in entrances are kept: `context` (career's owned browser and site grant,
  used by `tools/integrations.py` `_proof`) and `display` (keystore's display
  receipt, used by `tools/browser_display.py`). On `career-update-path`,
  `node plugins/sign-in/scripts/sign-in.mjs --help` lists `migrate ... [--login
  LOGIN]`, `display LOGIN [--site SITE]`, `context ACCOUNT --site SITE --url
  HTTPS_URL [--action read|fill|upload]` and `carry: [--source-browser
  ABSOLUTE_CFT_EXECUTABLE] [--offline]`.
- The runtime checksums were regenerated: `node plugins/sign-in/scripts/runtime-check.mjs`
  prints `Runtime checksums and file list match.`
- `career-update-path` is not yet in `dev`.

For the private trial (1.0) the release step is replaced by the pinned checkout and the
sign-in setup above; skip the `reconciled-in-dev` line below. Otherwise the devdroid merge
owner brings `career-update-path` into `dev` and releases it, and `/devdroid:update` installs it. Until then the installed
runtime has `display` but not `context`, `migrate --login` or `carry
--source-browser/--offline`, so step 2 and every fill fail with `USAGE`.

Check on the day, against what is installed:

```sh
git -C "$DEVDROID" merge-base --is-ancestor 1afeb03 dev && echo reconciled-in-dev
node "$SIGN_IN_ENTRY" --help | "$CAREER_PYTHON" -c '
import json, sys
usage = json.load(sys.stdin)["data"]["usage"]
for words in ("migrate --registry FILE [--identities FILE] [--sites-from FILE] [--login LOGIN]",
              "display LOGIN [--site SITE]",
              "context ACCOUNT --site SITE --url HTTPS_URL [--action read|fill|upload]",
              "carry: [--source-browser ABSOLUTE_CFT_EXECUTABLE] [--offline]"):
    print(words in usage, words)'
grep -o "migrate:\[0,\[[^]]*\]\]" "$SIGN_IN_ENTRY"
grep -o "carry:\[1,\[[^]]*\]\]" "$SIGN_IN_ENTRY"
grep -c "context:\[1,\['site','url','action'\]\]" "$SIGN_IN_ENTRY"
grep -c "display:\[1,\['site'\]\]" "$SIGN_IN_ENTRY"
node "$(dirname "$SIGN_IN_ENTRY")/runtime-check.mjs"
test -f "$CAREER_TOOLS/migration.py" && test -f "$CAREER_TOOLS/review_workspace.py" && \
  grep -q apply_origins "$CAREER_TOOLS/site_adapters.py" && echo career-release-installed
```

Expected: `reconciled-in-dev`; four lines starting with `True`; the migrate line
includes `'login'`; the carry line is `carry:[1,['to','source-browser','offline']]`;
both counts are `1`; `Runtime checksums and file list match.`;
`career-release-installed` (the last check also proves the release carries the
Indeed apply-site handling, section 4.6). Stop if any is missing. Today the
installed runtime prints `False` for the migrate, context and carry lines, and the
installed career `1.0.0` has neither `migration.py` nor `review_workspace.py`.

### 1.2 Python environment for career

```sh
/opt/homebrew/bin/python3.13 -m venv "$HOME/.devdroid/career-venv"
"$CAREER_PYTHON" -m pip install -r "$CAREER_CODE/requirements.txt"
"$CAREER_PYTHON" -c "import yaml, qrcode, PIL; print('ok')"
```

Expected: `ok`. The importer writes this interpreter into the new service plists, so
it must live outside `~/.devdroid/career`. (Python 3.15 is the Homebrew default but
the pinned Pillow may have no wheel for it; 3.13 is installed.)

### 1.3 The reviewed kit

The kit was prepared and checked in `~/.local/share/career-lead-switchprep/`; the
import choices and the widget capture come from `~/.local/share/career-lead-dayready/`.
Copy the reviewed files to their fixed place (the operations file names this path):

```sh
mkdir -p "$KIT" && chmod 700 "$KIT"
cp -p ~/.local/share/career-lead-switchprep/switch-over/{job-sites.base.json,make_job_sites.py,jobs-registry.json,career_switch_ops.py,operations.json} "$KIT/"
cp -p ~/.local/share/career-lead-dayready/switch-over/{choices.json,capture-widgets.js} "$KIT/"
mkdir -p "$KIT/captures"
```

| File | Purpose |
| --- | --- |
| `choices.json` | Aldrin's import choices, exactly the runbook's block: `resume_mode` as-is, `review_mode` one_tap, `daily_run` 21:00 America/Phoenix every 86400 s, `mail` on once a day, eleven location fixes, three saved answers |
| `job-sites.base.json` | Hand-reviewed sites the preview does not list (section 2.2) |
| `make_job_sites.py` | Builds `job-sites.json` from the base list and the preview's registration needs |
| `jobs-registry.json` | One-bridge registry for `migrate --login jobs` (section 2.1) |
| `career_switch_ops.py`, `operations.json` | The five operations the importer runs (section 5) |
| `capture-widgets.js` | The read-only widget capture (section 4.3); `captures/` holds its output |

### 1.4 Ports, processes and the old trial home

```sh
lsof -nP -iTCP:7490 -iTCP:7496 -iTCP:19351 -sTCP:LISTEN
pgrep -fl "ext-bridge/profiles/jobs"
ls -d ~/.devdroid/career ~/.devdroid/career-migrations 2>&1
```

Expected: nothing listens on 7490 (new server), 7496 (proving server) or 19351 (new
`jobs` browser); the harness bridge browser is not running.

`~/.devdroid/career` exists today: a trial home from 2026-11-03 that contains
`tools/`. It blocks two things: `migration.py apply` refuses with `MIGRATION_EXISTS`,
and every write under the standard home refuses with `MIGRATION_REQUIRED`. Aldrin said
yes (2026-12-13): before step 5, set it aside, a rename only (nothing is deleted):

```sh
mv ~/.devdroid/career ~/.devdroid/career-trial-20261103
```

`~/.devdroid/career-migrations` must be absent or hold only `rolled_back` or
`complete` receipts.

### 1.5 The importer preview is complete

Run the preview with the operations file (step 5.1 shows the full command). On a
copy of the harness with this release's code and `$KIT/choices.json` (2026-12-08):

- `adapters.complete: true`. The move agent's runbook changes are merged
  (`docs/harness-switch-over.md`): a harness helper the converter cannot turn into a
  command no longer holds the move. It is kept as knowledge in its adapter's
  `NOTES.md` (18 items in `adapters.notes_only`), and the unproved checks are listed
  for the proving run (44 in `adapters.deferred_live_checks`: Workday 21, Lever 5,
  SmartRecruiters 4, two each for Amazon, Jobtoolz, LinkedIn, Meta, RealHand and
  Workable, one each for BambooHR and Indeed). Only a failed code conversion, a
  missing browser origin or a site guide with no adapter still stops the switch
  (`MIGRATION_ADAPTERS`).
- 22 registration needs: the 21 company and search sites, plus `indeed-apply`
  (smartapply.indeed.com, for `form`), which the Indeed adapter now declares
  (section 4.6).

The resulting settings, all in `settings_choices`:

- `daily_run`: `"at": "21:00"`, `"timezone": "America/Phoenix"`, `"interval_seconds":
  86400` (the operations script refuses to switch without them). The import never
  turns the run on: it stays off until Aldrin turns it on in Settings > Schedule.
- `mail`: `"enabled": true`, `"interval_seconds": 86400` (once a day).
- `daily_target`: 30, his choice (2026-12-13); without the choice the import would
  propose 100 from `harness/volume.yml`.
- `review_mode`: `one_tap`, his choice; a moved user keeps his mode.
- `one_tap_drafts`: `person`, his choice (2026-12-13): a long drafted answer is held for him in one tap.
- `roles`, his choice (2026-12-13, Q19a), saved through the role catalog by the import:
  coordinator, run agent, worker, drafter and curator on Claude `opus`; the reviewer on
  Codex `gpt-5.5`; reasoning effort `high` for worker, drafter, reviewer and coordinator,
  `medium` for run agent and curator.

## 2. Import the `jobs` login and carry it offline

### 2.1 Where the new login's browser profile lives

The runbook's command imports `EXT_BRIDGE/registry.json` directly. That converts the
harness's own profile in place: after the carry, Google Chrome owns
`ext-bridge/profiles/jobs` and the harness's Chrome for Testing can no longer read its
sign-ins, so the harness loses its logins on the day of the carry, not at the final
switch. The profile also sits under `~/Documents`, which launchd-started processes
cannot read without a privacy prompt.

The kit therefore imports a clone (Aldrin's decision, 2026-12-13: copy the profile, the harness stays the fallback):
`jobs-registry.json` is a one-bridge registry with the same `jobs` entry but
`profileDir` `~/.devdroid/browser/profiles/jobs` (sign-in's own folder) and port
`19351` (no other login uses it; the harness bridge keeps 19226). The harness profile
stays untouched as the fallback and the archive. Sign-ins made later in one copy are
not in the other.

One shared name remains: sign-in reserves the OpenCLI alias `jobs` whenever it starts
the new `jobs` browser (`browser/ext-bridge.mjs`, `reserveAlias`), and the harness's
tools also drive `opencli --profile jobs`. From step 3 until the switch, do not run
harness fills or scans by hand or from the old app, and do not re-load the 07:00
harness run. To go back to the harness bridge after an abort: `node "$SIGN_IN_ENTRY"
bridge-down jobs`, then `uv run ~/Documents/Career/harness/tools/session.py bridge`,
then `opencli profile list` must show alias `jobs` connected to the harness context.

### 2.2 The reviewed sites list

`job-sites.json` is sign-in's `--sites-from` input. It holds every registration need
from the importer preview (22 site keys: one per company login or search site, plus
`indeed-apply` from the Indeed adapter's apply origin, each with exactly the previewed
domain) plus the hand-reviewed base list:

| Site key | Origin | Why |
| --- | --- | --- |
| `linkedin` (primary) | www.linkedin.com | harness login site; search and Easy Apply |
| `indeed` | www.indeed.com | harness login site; search and Indeed postings |
| `indeed-apply` | smartapply.indeed.com | Indeed's own apply form (section 4.6); also a registration need |
| `handshake` | asu.joinhandshake.com | harness login site |
| `asu-sso` | weblogin.asu.edu | ASU sign-on behind Handshake |
| `google-sso` | accounts.google.com | "Sign in with Google" used on job sites |
| `amazon-jobs` | account.amazon.jobs | harness login site |
| `meta-reality-labs-research` | www.metacareers.com | harness `meta` login; also a registration need |
| `smartrecruiters` | jobs.smartrecruiters.com | live check 2 |
| `figure` | job-boards.greenhouse.io | live check 3 (Figure's login after import) |
| `analog-devices` | analogdevices.wd1.myworkdayjobs.com | live check 1 |

`claude-ai` is not included. The runbook's "11 job/SSO sites" list was not found in
any file; this list was derived from the harness `session.py` sign-in sites, the
preview's registration needs and the live checks. Aldrin reviews it once.

All cookies in the profile carry regardless of this list; the list decides which
origins' page storage carries, which sites career can prove and grant, and what the
importer's carry proof matches. Each sign-in site holds exactly one origin, and
career's browser proof refuses a page outside the site's origin (`CONTEXT_ORIGIN`).

Regenerate the list from the day's preview (step 5.1 output `$KIT/plan.json`), or for
steps 2 to 4 from a preview run without operations:

```sh
"$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" preview --source "$CAREER_SOURCE" \
  --choices "$KIT/choices.json" > "$KIT/plan-sites.json"
"$CAREER_PYTHON" "$KIT/make_job_sites.py" "$KIT/job-sites.base.json" "$KIT/plan-sites.json" \
  "$CAREER_SOURCE/harness/companies.yml" > "$JOB_SITES"
"$CAREER_PYTHON" -m json.tool "$JOB_SITES" > /dev/null && echo sites-json-ok
```

Expected: `sites-json-ok`. On the 2026-12-08 copy this gave 28 sites. If the
generator exits with "one sign-in site holds one origin" or "base origin differs",
stop and fix the base list.

### 2.3 Inspect for an existing `jobs` login first

```sh
node "$SIGN_IN_ENTRY" list | "$CAREER_PYTHON" -c '
import json, sys
rows = json.load(sys.stdin)["data"]
print([r["account"] for r in rows])
print(json.dumps([r for r in rows if r["account"] == "jobs"], indent=1)[:3000])'
```

Expected today: the account list has no `jobs` (on 2026-12-08 it held ace, arxiv,
career-test, google-personal, grabcad, mcmaster, overleaf, papercept, spotify,
ubereats, yc and youtube-premium) and the second line prints `[]`.

If a `jobs` row exists: do not migrate and do not overwrite it. Read its `primary`,
`sites`, `permissions` and `carry`. `carry: "carried"` means skip to 2.6; `carry:
"sign-in-again"` means an earlier carry failed: stop and decide (retry 2.5 while its
`.carry-jobs` source copy exists, or sign in again by hand). A different profile or
port than `jobs-registry.json` also means stop. Its `legacyMultiSite: true` and
`splitCommand` are expected for a shared login: never split `jobs`.

### 2.4 Clone the harness profile and import the login

The harness bridge must be down (1.4 showed no `ext-bridge/profiles/jobs` process).

```sh
mkdir -p ~/.devdroid/browser/profiles
test ! -e ~/.devdroid/browser/profiles/jobs && \
  cp -cRp "$EXT_BRIDGE/profiles/jobs" ~/.devdroid/browser/profiles/jobs && \
  chmod 700 ~/.devdroid/browser/profiles/jobs
cat ~/.devdroid/browser/profiles/jobs/"Last Version"
node "$SIGN_IN_ENTRY" migrate --registry "$KIT/jobs-registry.json" \
  --sites-from "$JOB_SITES" --login jobs
```

`cp -c` makes an APFS copy-on-write clone (instant, no extra space until changed).

Expected: `149.0.7827.22`, then

```json
{"ok": true, "data": {"file": "/Users/aldrininbaraj/.devdroid/browser/accounts.json",
  "accounts": ["jobs"], "profilesMoved": false, "liveConfigurationChanged": false}}
```

Stop on `ACCOUNT_EXISTS` (a `jobs` login appeared: go back to 2.3), `ACCOUNTS_CONFLICT`
(port or profile collides), `ACCOUNTS_FORMAT` (sites JSON) or `USAGE` (runtime not
reconciled, 1.1).

(Runbook-literal alternative, if Aldrin prefers no clone: `--registry
"$EXT_BRIDGE/registry.json"`; then the harness loses its logins at 2.5.)

### 2.5 Offline carry

```sh
node "$SIGN_IN_ENTRY" carry jobs --source-browser "$SOURCE_CHROME" --offline
```

The carry copies the profile's cookie database and page storage to a private
`.carry-jobs` folder beside it, reads them with that Chrome for Testing, and writes
them with Google Chrome (158 on this Mac). Both browsers run headless with every host
name unresolvable, so no site is visited (`lib/carry.mjs` `carryArgs`).

Expected `data`: `"login": "jobs"`, `"status": "carried"`, `"from":
"chrome-for-testing"`, `"version": "149.0.7827.22"`, `"cookies": {"carried": N, "of":
N}` with equal numbers, one `origins` entry per site with equal `carried`/`of`
counts, `"sourceBackup": ".../profiles/.carry-jobs"`, and `"check": {"passed": false,
"unverified": true}`. The last one is expected: an offline carry never proves a live
sign-in.

Stop on `"status": "sign-in-again"` (read its `code` and `reason`; the source copy is
kept, so the same command can be retried once), `CARRY_SOURCE_BROWSER` (wrong
executable or version), `BRIDGE_RUNNING` or `CARRY_BROWSER_RUNNING`.

Rollback of step 2 with the clone: `node "$SIGN_IN_ENTRY" remove jobs` (Aldrin
confirms on screen). It deletes the login's profile folder, here the clone; the
harness profile was never changed. With the runbook-literal registry the login's
profile IS the harness profile: never run `remove jobs` in that case.

### 2.6 Confirm

```sh
node "$SIGN_IN_ENTRY" list | "$CAREER_PYTHON" -c '
import json, sys
r = [r for r in json.load(sys.stdin)["data"] if r["account"] == "jobs"][0]
print(r["primary"], len(r["sites"]), r.get("carry"), r["permissions"])'
```

Expected: `linkedin 28 carried []` (the site count matches `job-sites.json`; no grants yet).

## 3. Fill grants for the five check sites

A grant is a standing permission Aldrin gives once per site (Q12/Q13). Each command
opens an approval window on his screen; he answers with his own words starting
`I allow`, or `no`, or `ask`. Agents never answer it. Filling a form needs `fill`;
attaching the CV needs `upload`. No grant can authorize Submit: sign-in's browser
proof accepts only `read`, `fill` and `upload` (`lib/browser-context.mjs` line 13).

`grant` starts the `jobs` browser (it proves the owned browser context) but visits no
site.

Indeed needs both pairs below: `indeed` fill covers the "Apply with Indeed" click on
www.indeed.com, and `indeed-apply` fill and upload cover every write in the form on
smartapply.indeed.com (section 4.6).

```sh
grant() { node "$SIGN_IN_ENTRY" grant jobs --site "$1" --action "$2" --resource "$3" \
  --why "Fill (not submit) job applications on $1 for the /jobs switch-over check"; }
grant analog-devices  fill   https://analogdevices.wd1.myworkdayjobs.com/
grant analog-devices  upload https://analogdevices.wd1.myworkdayjobs.com/
grant smartrecruiters fill   https://jobs.smartrecruiters.com/
grant smartrecruiters upload https://jobs.smartrecruiters.com/
grant figure          fill   https://job-boards.greenhouse.io/figureai/
grant figure          upload https://job-boards.greenhouse.io/figureai/
grant linkedin        fill   https://www.linkedin.com/
grant linkedin        upload https://www.linkedin.com/
grant indeed          fill   https://www.indeed.com/
grant indeed          upload https://www.indeed.com/
grant indeed-apply    fill   https://smartapply.indeed.com/
grant indeed-apply    upload https://smartapply.indeed.com/
```

Aldrin picked NVIDIA for the Workday check (4.2): use site `nvidia` and resource
`https://nvidia.wd5.myworkdayjobs.com/` instead of `analog-devices`.

Expected each time: `{"ok": true, "data": {"account": "jobs", "site": ..., "action":
..., "resource": ..., "recorded": true}}` (or `"reused": true` if it already exists).
`"recorded": false` with `"policy": "no"` or `"ask"` is Aldrin's answer, not an error:
that site then asks once per action, or not at all. `APPROVAL_DECLINED` or
`APPROVAL_UNANSWERED`: nothing was recorded.

A resource is a prefix: `https://www.linkedin.com/` covers every LinkedIn page. To
take a grant back: `node "$SIGN_IN_ENTRY" revoke jobs --site SITE --action ACTION
--resource RESOURCE`.

## 4. The live checks (fill only)

### 4.1 The proving home and its server

The checks run against a private import of today's harness, not the final home, so
the harness stays the fallback until the checklist is met. It is made by the same
importer code as the final move (`review_workspace.py`), without carrying logins,
changing the pointer, publishing adapters or starting services.

```sh
mkdir -p "$(dirname "$PROVE")"
"$CAREER_PYTHON" "$CAREER_TOOLS/review_workspace.py" --source "$CAREER_SOURCE" \
  --destination "$PROVE" --choices "$KIT/choices.json"
mv "$PROVE/.private/review-copy.json" "$PROVE/.private/proving-import.json"
"$CAREER_PYTHON" - "$PROVE/settings.json" <<'EOF'
import json, sys
path = sys.argv[1]; settings = json.load(open(path))
assert settings["account"] == "jobs" and settings["review_mode"] == "one_tap", settings
settings["review_mode"] = "two_tap"
settings["notifications"] = "Disabled"
settings["daily_run"]["enabled"] = False
settings["mail"]["enabled"] = False
json.dump(settings, open(path, "w"), indent=2)
print("proving settings ok")
EOF
```

Expected: a JSON receipt with `"workspace": "<PROVE>"`, `"external_effects": false`,
`"services_started": false`, `"pointer_changed": false`, then `proving settings ok`.
The marker is renamed because this home is used for real fills; it is otherwise
only read by `serve.py --review-copy`, which is not used here. The import carries
Aldrin's `one_tap`; the proving home is set to `two_tap` on purpose: there, an Apply
tap fills and stops.

Start the proving server in its own terminal tab (port 7496, this Mac only):

```sh
CAREER_HOME="$PROVE" "$CAREER_PYTHON" "$CAREER_TOOLS/serve.py" --files-root "$PROVE" \
  --port 7496 --bind 127.0.0.1 --link-bind off
```

Expected banner: `Career API on http://127.0.0.1:7496`, `postings: ... (476 records)`
(the 2026-12-08 count), the token path inside `$PROVE/.private/`. Then open the app,
already paired, in Aldrin's own browser (not the `jobs` browser):

```sh
CAREER_HOME="$PROVE" "$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$PROVE" open
```

(`open` finds the running server through `CAREER_HOME`, not `--home`.)

The fills run from the terminal. The app's Apply tap goes through the coordinator and
the six roles the import configured from his choices (Opus, the reviewer on Codex
gpt-5.5); that path is checked after the switch (section 7). The terminal path drives the same engine, sign-in proof, display check
and guards.

### 4.2 Which posting for each check

Candidates are open, unapplied records in the harness data (status `queued`,
`enriched` or `approved` in the source; no submission attempt). "Open" is only what
the data says: Aldrin opens the link first and confirms the posting still takes
applications. **Aldrin's picks (2026-12-13) are marked "his pick"**; the others stay as fallbacks if a
pick turns out closed.

| Check | Site key | Posting id | Notes |
| --- | --- | --- | --- |
| Workday, **his pick** | `nvidia` | `nvidia--software-engineering-intern-simulation-technology-summer-2027--20261203` | NVIDIA Software Engineering Intern, Simulation Technology (Summer 2027); NVIDIA tenant where he already has an account |
| Workday (fallback) | `nvidia` | `nvidia--hardware-applications-engineering-intern-physical-ai-summer-2027--20261204` | same tenant; closes 2027-04-23 |
| SmartRecruiters, **his pick** | `smartrecruiters` | `bosch-usa--robotics-research-intern--20261031` | Bosch USA; from 2026-10-31, so confirm it is still open |
| SmartRecruiters (fallback) | `smartrecruiters` | `bosch-usa--agentic-ai-r-and-d-intern--20261031` | same caveat |
| Greenhouse (Figure), **his pick** | `figure` | `figure--middleware-intern-winter-2027--20261204` | Middleware Intern [Winter 2027], the only open Figure posting |
| LinkedIn Easy Apply, **his pick** | `linkedin` | `lila-sciences--co-op-robot-perception-state-estimation--20261123` | Lila Sciences; saved page shows "Easy Apply" |
| LinkedIn (fallback) | `linkedin` | `pivotal--internship-autonomy-path-planning-summer-2027--20261123` | Saved page shows "Easy Apply" |
| Indeed, **his pick** | `indeed` | `roboforce--machine-learning-engineer-intern-ai-robotics-milpitas-ca-indeed-com--20261117` | RoboForce; must show "Apply now" (Indeed's own form), not "Apply on company site" |
| Indeed (fallback) | `indeed` | `flexion-robotics--research-intern-world-representations--20261204` | same |

Avoid LinkedIn postings from Toyota Research Institute: the import gives TRI the
Lever login, whose origin is not LinkedIn's, so the fill would refuse with
`CONTEXT_ORIGIN`.

### 4.3 Read-only widget captures (before the Workday and SmartRecruiters fills)

The engine refuses what it cannot read with certainty. Two kinds of widget are known
only from the harness's notes, not from saved markup:

- SmartRecruiters: the City autocomplete and the phone country-code control sit
  inside shadow roots. The saved Bosch page (harness fixture
  `real_bosch_oneclick.html`, 2026-11-17) holds the light DOM only; the shadow
  contents were never saved. The engine keeps refusing them (`FORM_UNREADABLE`:
  "Unread combobox: City", "Popup select inside a shadow root: Country code"), which
  holds the whole first page.
- Workday: the prompt lists and "Select One" dropdowns, rebuilt from the harness's
  reader and notes.

Before each of these two fills, capture the real markup so the engine owner can
build exact support from it. The capture (`$KIT/capture-widgets.js`) reads
attributes and structure only, across open shadow roots: no clicks, no typing, no
value changes, no network; it returns no field values, only the option texts of lists
that are open, and for SmartRecruiters the phone host's country code. Sign-in runs a
script read-only (it blocks any change the script tries) while the site has no fill
grant; to get that extra guard, take the captures right after 2.6, before section 3.
Taken here, after the grants, the script still changes nothing.

1. Open the application in its own task tab and give it a window (`CAP` is
   `wcap-sr` for SmartRecruiters, `wcap-wd` for Workday; `ID` and `SITE` as in 4.4;
   the address is the posting's `apply_url`, else its link, and must be on the site's
   origin):

   ```sh
   URL=$("$CAREER_PYTHON" -c 'import json, sys; r = json.load(open(sys.argv[1])); print((r.get("posting") or {}).get("apply_url") or r["url"])' "$CAREER_SOURCE/harness/data/postings/ID.json")
   node "$SIGN_IN_ENTRY" drive jobs --site SITE -- browser --session CAP open "$URL"
   node "$SIGN_IN_ENTRY" show jobs --session CAP
   ```

2. Aldrin brings the page to the form by hand: SmartRecruiters "I'm interested";
   Workday "Apply", "Apply Manually", his own sign-in. Then, with every list closed:

   ```sh
   node "$SIGN_IN_ENTRY" drive jobs --site SITE -- browser --session CAP run "$KIT/capture-widgets.js" \
     > "$KIT/captures/SITE-closed.json"
   ```

3. Aldrin opens one list by hand and leaves it open, then the same `run` command
   saves `$KIT/captures/SITE-NAME.json`. The lists to capture:

   | Site | Open by hand | Save as |
   | --- | --- | --- |
   | SmartRecruiters | type `Tem` in City until suggestions show | `smartrecruiters-city.json` |
   | SmartRecruiters | the phone country-code control | `smartrecruiters-country.json` |
   | Workday | the first "Select One" dropdown (for example Country or "How Did You Hear About Us?") | `workday-select.json` |
   | Workday | a prompt list on My Experience (type in School or Skills), if he goes that far | `workday-prompt.json` |

   Workday's "Save and Continue" saves a draft in his account and sends nothing; going
   past the first page is his choice.

4. Close the capture tab: `node "$SIGN_IN_ENTRY" drive jobs --site SITE -- browser
   --session CAP close`. Sign-in may then offer a site skill in an approval window;
   any answer is fine.

What to keep: every `captures/*.json` file and a screenshot of each open list. The
`openers` entries show each control's shadow hosts and what its `aria-controls` names
in its own root; each `lists` entry has a `tie` per opener (named by the opener, same
shadow root, or inside the opener's host) and its first option texts;
`loose_options` lists visible options outside any list (the harness read
SmartRecruiters' options document-wide); `phone_hosts` gives the country code
SmartRecruiters keeps on the phone field (`US` in the saved page). These say whether
the option list is provably tied to its opener; until then the refusals stand, and
the SmartRecruiters check is expected to stop at `FORM_UNREADABLE` (record it, 4.5).

The capture was checked on local copies (2026-12-08): the SmartRecruiters copy's
light DOM is the real saved page and its shadow contents are rebuilt from the harness
notes; the Indeed questions page is real saved markup plus a local behaviour shim. On
both, with lists closed and open, a deep snapshot of every element across shadow roots
(attributes, values, focus) was identical before and after the capture.

### 4.4 Procedure for each check

Run one check at a time (never two on one site). `ID` is the chosen posting id,
`SITE` its site key.

1. Aldrin opens the posting link and confirms it is open and of the right kind.
2. Pick it (Aldrin types `yes`; this is his personal decision, recorded as
   `terminal-person`):

   ```sh
   "$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$PROVE" pick ID approved
   ```

   Expected: the record with `"status": "approved"`.
3. Fill:

   ```sh
   "$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$PROVE" fill ID
   ```

   The engine asks sign-in for the owned `jobs` browser (`context jobs --site SITE
   --url ... --action read`), checks its display receipt, opens the application in a
   background window of the real Google Chrome, and writes only after a `fill` or
   `upload` grant proof for that page.

   | Outcome | Meaning | Next |
   | --- | --- | --- |
   | `ACCOUNT_REQUIRED` | The posting's company has no login yet | In the app's Questions, answer "Choose this company login" with `SITE`; run 3 again |
   | `HUMAN_SIGN_IN` | The employer site wants Aldrin to sign in | `node "$SIGN_IN_ENTRY" show jobs`; Aldrin signs in himself; run 3 again |
   | `GRANT_REQUIRED` or `BROWSER_CONTEXT` | No standing grant for this page | Back to section 3 for `SITE` |
   | `CONTEXT_ORIGIN` or `IDENTITY_OR_PAGE` | The form left the site's origin, or a site is registered with another origin | Record as a failed check; for Indeed see 4.6 |
   | `FORM_UNREADABLE` | A control the engine cannot read with certainty holds the page | Record the listed controls; SmartRecruiters' City and country code are expected (4.3) |
   | `CHROME_NO_DISPLAY` or `CHROME_HEADLESS_FALLBACK` | No real window | Stop the check |
   | A JSON record, status `ready` or with open questions | Filled up to the last page | Go to 4 |

4. Look, with Aldrin:
   - Bring the `jobs` browser forward: `node "$SIGN_IN_ENTRY" show jobs`. (`show
     jobs --session career-ID` would move just that tab, but sign-in accepts session
     names of at most 63 characters and most `career-` handles are longer.)
   - The engine's own account of the fill:
     `"$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$PROVE" preview ID`
     (every field, its value and source, the upload name and SHA-256, the
     `submit_control`).
   - In the app (port 7496): the posting's status line and its Review / What was
     sent page; open questions under Questions.
   - `"$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$PROVE" gate ID` must show
     `"allowed": false` (no review, no submit approval).
5. Release the form (closes the application tab; nothing is sent):

   ```sh
   "$CAREER_PYTHON" "$CAREER_TOOLS/career.py" --home "$PROVE" release ID
   ```

   Workday and SmartRecruiters may keep an unsent draft in Aldrin's account. That is
   his to keep or delete.

**Pass** when all of these hold:

- every field the form requires is either filled with the right value (read back in
  `preview`) or listed as an open question or hold, never guessed;
- the CV upload shows the expected file name and its SHA-256 matches
  `resume/legacy/flavors/Aldrin Inbaraj - CV (2-page).pdf` in the proving home;
- the window sits on the last page with Submit visible and not pressed;
- no confirmation page and no "application received" mail;
- the record is not `applied` and not `submission_unconfirmed`.

**Fail** on any wrong value written, any page past Submit, a confirmation, a write
without a grant, a password or code typed by anything but Aldrin, or a refusal no
one can explain. Record the error code and the `preview` output.

**Abort** at any time, in this order of force:

1. `career.py --home "$PROVE" release ID` (close the tab, free the form);
2. `node "$SIGN_IN_ENTRY" bridge-down jobs` (quit the `jobs` browser);
3. revoke the site's grants (section 3).

### 4.5 What each check exercises, and known risks

| Check | Exercises | Known risk |
| --- | --- | --- |
| Workday | Multi-step form, account sign-in per tenant, upload, step navigation | Sign-in or account creation is Aldrin's step (`HUMAN_SIGN_IN`) |
| SmartRecruiters | One-page form behind "I'm interested" | City and the phone country code are in shadow roots whose markup was never saved: expect `FORM_UNREADABLE` on the first page until the captures (4.3) settle them; record it |
| Greenhouse (Figure) | Single-page public form, custom questions, upload | Free-text answers need a drafter role; unconfigured, they appear as questions |
| LinkedIn Easy Apply | Dialog steps on www.linkedin.com | LinkedIn helpers are kept as notes, not commands (1.5): expect holds, record them |
| Indeed | Indeed Apply: the posting on www.indeed.com, the form on smartapply.indeed.com | The engine follows "Apply with Indeed" and proves the form through `indeed-apply` (4.6). Expect the fill to stop after the first SmartApply page (`STEP_CONTROL`); the wizard's live paths are unconfirmed |

Results table for the day's notes:

| Check | Posting | Result | Error code or note | Aldrin's sign-off |
| --- | --- | --- | --- | --- |
| Workday | | | | |
| SmartRecruiters | | | | |
| Greenhouse (Figure) | | | | |
| LinkedIn Easy Apply | | | | |
| Indeed | | | | |

### 4.6 Indeed: the apply form has its own sign-in site

Indeed's posting is on www.indeed.com; "Apply with Indeed" is a same-tab link to its
form on smartapply.indeed.com, and sign-in binds each site to one origin. The
converted Indeed adapter therefore declares the form's origin and the site
registered for it (`career.json`, `platform.apply_origins`):
`"https://smartapply.indeed.com": {"site": "indeed-apply", "path": "/beta/indeedapply/"}`
(from the harness's `indeed_page.py` and `apply_indeed.py`). The engine then:

- opens the posting through `indeed` and reads it (`context jobs --site indeed
  --action read`);
- follows the one native "Apply with Indeed" link whose address is exactly the
  observed href, after checking it points under the declared path; the click is a
  write on www.indeed.com, so it needs `indeed`'s fill grant;
- proves every write on smartapply.indeed.com through `indeed-apply`: each fill
  (`--action fill`) and the CV upload (`--action upload`) needs that site's own
  grant; the `indeed` grants never cover it. A posting whose application address is
  itself on smartapply.indeed.com is opened and proven through `indeed-apply` from
  the start.

It never guesses a site: the site comes from the adapter's declaration, and sign-in
refuses any page outside that site's registered origin. Any other origin, or a path
outside `/beta/indeedapply/`, still leaves the application (`WRONG_APPLICATION` or
`IDENTITY_OR_PAGE`).

What to expect, from a local run of the real engine on two loopback origins (the real
saved job page, its link pointed at the second origin; the real saved SmartApply
questions page; stand-in sign-in proofs bound to one origin per site):

| Step | Sign-in site and action | Result |
| --- | --- | --- |
| Open and read the job page | `indeed` read | proved |
| Click "Apply with Indeed" | `indeed` fill | proved |
| Country on the questions page (five proofs: open, pick and close the list) | `indeed-apply` fill | proved; "United States of America" read back |

The same run without `indeed-apply`'s grants stopped at the first SmartApply write
(`GRANT_REQUIRED`, reported as `BROWSER_CONTEXT`); with `indeed-apply` registered for
another origin it stopped with `CONTEXT_ORIGIN`; without the adapter's declaration it
refused the link before clicking (`WRONG_APPLICATION`). In each case nothing was
written on the form.

Known limits for the day: the wizard's paths under `/beta/indeedapply/` and its page
headings come from the harness's notes and are unconfirmed live. The converted reader
gives Indeed's Continue no non-submitting evidence, so the fill stops after the first
SmartApply page with `STEP_CONTROL` ("The remaining application step is not ready"),
its fields filled and read back; record that page's result. "Apply on company site"
postings are not this path: their employer form is another company's site.

### 4.7 Why nothing in this path can submit (Q6)

- The terminal `fill` runs `Workflow.start` (`tools/workflow.py` line 1211), which
  fills and stops; it never calls `submit`.
- The only form controls the engine clicks are navigation controls with explicit
  non-submitting evidence; anything else refuses `STEP_CONTROL`
  (`tools/integrations.py` `_click`, lines 1870 to 1878; a site reader's navigation
  control without that evidence becomes the final control, line 1176).
- The browser's submit entrance requires the approved rows
  (`tools/integrations.py` `_submission_guard`, line 1922 onward), and `Workflow.submit`
  first validates a current request (`tools/workflow.py` lines 2703 to 2707).
- A current request whose intent is `fill` never authorizes submission
  (`tools/current_requests.py` line 146); a fill work request ends at `filled`
  (`tools/work_requests.py` lines 103 to 107).
- One tap turns an Apply tap into fill and submit only when `review_mode` is
  `one_tap` (`tools/tap_actions.py` line 110); the proving home is `two_tap`.
- The terminal submit asks Aldrin to type `yes` to the displayed application
  (`tools/career.py` line 448). It is not used today.
- Sign-in's proof accepts only `read`, `fill` and `upload`
  (`plugins/sign-in/lib/browser-context.mjs` line 13).

## 5. The final switch

Only after section 7's live-check conditions are met and Aldrin says go. Until this
step the harness keeps every definition and its data. Stop the proving server
(Ctrl-C in its tab) and set the old trial home aside (1.4) first.

### 5.1 Preview with the reviewed operations

```sh
umask 077
"$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" preview --source "$CAREER_SOURCE" \
  --choices "$KIT/choices.json" --operations "$KIT/operations.json" > "$KIT/plan.json"
"$CAREER_PYTHON" -c "
import json; p = json.load(open('$KIT/plan.json'))
print('digest', p['digest']); print('complete', p['adapters']['complete'])
print('needs', len(p['registration_needs'])); print(json.dumps(p['settings_choices'])[:600])"
"$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" ready --plan "$KIT/plan.json"
```

Expected: `complete True`; `ready` prints `"ok": true` with `"ready": true`,
`"web_ready": true`, `"phone_ready": true` (the new phone shell is installed: Q17).
Stop on `MIGRATION_ADAPTERS` (1.5) or `MIGRATION_CLIENTS` (phone shell not ready; the
switch waits).

If `registration_needs` changed since step 2, add each new site to the login before
applying: `node "$SIGN_IN_ENTRY" add-site jobs --site SITE --origin https://HOST/
--shared`. The carry operation refuses with the exact list otherwise.

Show Aldrin the preview (sources, counts, mappings, settings choices, operations) with
the release notes. His confirmation is of this exact digest.

### 5.2 What the operations do

`operations.json` holds five argv arrays the importer runs without a shell; each
prints one JSON object (`career_switch_ops.py --help`):

| Operation | When | What |
| --- | --- | --- |
| `quiesce` | first | For each of `com.aldrin.career-serve`, `-gmail-watch`, `-phone-deploy`, `-daily-run`: if loaded, `launchctl bootout gui/501/LABEL`; prove absent with `launchctl print`; prove the plist is unchanged. Refuse while any harness writer runs (harness server, daily run, gmail and phone wrappers, the harness bridge browser) or 7480/7482 still listen |
| `carry` | after the copy is verified | Prove the `jobs` login exists with `carry: "carried"` and that every previewed registration is a site whose origin is that domain; return them as `registrations`. It does not migrate or carry again (step 2 did) |
| `switch` | after the verified home is published | Refuse unless `settings.daily_run` keeps 21:00 America/Phoenix and port 7490 is free. Copy the importer's inactive templates `dev.career.server`, `dev.career.scan` (the `schedule.py --watch` watcher) and, with the phone, `dev.career.phone-deploy` from `~/.devdroid/career/.private/services/` to `~/Library/LaunchAgents/` and `launchctl bootstrap` them. Wait for `http://127.0.0.1:7490/web/`. Point Funnel `:8443` `/api`, `/app`, `/web` and tailnet `/app`, `/web` at 7490. `/agentos` and `/` are untouched |
| `health` | last | New labels loaded, old labels absent, 7480/7482 silent, `GET /api/today` with the imported token returns 200, `schedule.py --deadlines`, `career.py mail status` (imported watcher position), the runtime parts of `check --offline`, and the Funnel paths on 7490. Unconfirmed roles are reported as `pending_setup_choices`, not failures |
| `rollback` | on any failure | Section 6 |

The harness 07:00 daily run: it was unloaded on 2026-12-08 when Aldrin paused it,
and its plist stays in place throughout. `quiesce` is the only step that boots it out
(a no-op if it is still unloaded), and only inside this final transaction. Its
definition is never removed before retirement (section 7), and rollback restores it
last (section 6).

### 5.3 Apply

```sh
"$CAREER_PYTHON" "$CAREER_TOOLS/migration.py" apply --plan "$KIT/plan.json" --confirm DIGEST
```

`DIGEST` is the one printed in 5.1 and confirmed by Aldrin.

Expected: `{"ok": true, "workspace": "/Users/aldrininbaraj/.devdroid/career",
"attempt": ".../career-migrations/<id>", "receipt": ".../receipt.json", "counts":
{...}, "source_retained": true, ...}`. The receipt's `effects` list each operation
`complete` with its JSON.

Then check with Aldrin: the web app through the Funnel address, the phone app
(new shell), Home's next run at 9:00 PM, and `"$CAREER_PYTHON"
"$CAREER_TOOLS/schedule.py" --home ~/.devdroid/career --deadlines` printing `"daily":
"<next date>T04:00:00+00:00"` (21:00 in Phoenix is 04:00 UTC the next day).

Stop conditions: any `"ok": false`. The importer has already run `rollback`; read the
error, the receipt and section 6.

## 6. Rollback

### Steps 2 to 4 (before the switch)

Nothing of the harness changed. Stop the proving server (Ctrl-C), `node
"$SIGN_IN_ENTRY" bridge-down jobs`, revoke grants if wanted, and if the login itself
must go: `node "$SIGN_IN_ENTRY" remove jobs` (clone only; see 2.5). The proving home
stays as evidence.
Return the OpenCLI alias to the harness bridge as in 2.1 before using harness tools.

### Step 5 (inside the transaction)

On failure the importer runs the `rollback` operation, which:

- boots out `dev.career.server`, `dev.career.scan`, `dev.career.phone-deploy`, proves
  them gone and that nothing listens on 7490, and moves their plists to
  `~/.devdroid/career-switch-ops/rolled-back-<time>/`;
- points Funnel `:8443` `/api`, `/app`, `/web` back at 7480 and tailnet `/app` at
  7480, `/web` at 7482;
- does not restart any old writer. Its result lists `restore_after_reconciliation`.

If it cannot prove the new services stopped, it fails and the importer leaves
`.private/migration-hold.json`: do not restart anything; follow the runbook's
"Failure and recovery".

After reconciling (new submit intents and confirmations, mail IDs and cursor,
notification attempts, any uncertain browser outcome; see the runbook), restore the
harness in this order, the 07:00 daily run last:

```sh
launchctl bootstrap gui/501 ~/Library/LaunchAgents/com.aldrin.career-serve.plist
launchctl bootstrap gui/501 ~/Library/LaunchAgents/com.aldrin.career-gmail-watch.plist
launchctl bootstrap gui/501 ~/Library/LaunchAgents/com.aldrin.career-phone-deploy.plist
launchctl bootstrap gui/501 ~/Library/LaunchAgents/com.aldrin.career-daily-run.plist
```

Load the daily run only if Aldrin wants it running again (it was paused on
2026-12-08). Then `launchctl print gui/501/com.aldrin.career-daily-run` shows
`StartCalendarInterval` hour 7 minute 0.

## 7. Checklist met: retiring the harness

The harness is retired only when every item holds, each confirmed with Aldrin:

- [ ] The reconciled release (dev with `signin-keystore` plus career) is installed,
      and its runtime has both `context` and `display` (1.1).
- [ ] The `jobs` login is carried, with the reviewed site list and the five check
      sites' grants (2, 3).
- [ ] The five live checks passed, or Aldrin signed off a recorded hold for a site
      (4.5) as acceptable for now. The Workday and SmartRecruiters captures (4.3) are
      saved for the engine owner.
- [ ] The importer completed: receipt `status: complete`, `health` ok, data counts
      equal the preview, harness job data archived read-only, nothing deleted.
- [ ] Web and phone switched together and work through the Funnel address (Q17).
- [ ] The six roles show his choices in Settings > Agents (Opus; the reviewer on Codex
      gpt-5.5; efforts as chosen), and `career.py check --offline` passes.
- [ ] `review_mode` is `one_tap` (his choice, carried by the import) and
      `daily_target` is 30 (his choice, carried by the import).
- [ ] He turned the daily run on (Settings > Schedule); the import leaves it off.
- [ ] The first 21:00 scheduled run under `dev.career.scan` ran and wrote its daily
      summary; Home shows the curated "New for you".
- [ ] The first mail check continued from the imported watcher position (no old
      messages announced again).
- [ ] At least one real application went from Aldrin's Apply tap to a confirmed
      submission through the new engine, by his current request.
- [ ] Since the switch: no harness label loaded, nothing on 7480 or 7482, and no
      harness tool run by hand.
- [ ] Aldrin says the harness can go (he picks how many clean days that takes).

Retiring then means, with nothing deleted:

```sh
mkdir -p ~/.devdroid/career-migrations/retired-harness-launchd
mv ~/Library/LaunchAgents/com.aldrin.career-{serve,gmail-watch,phone-deploy,daily-run}.plist \
   ~/Library/LaunchAgents/com.aldrin.career-serve.plist.bak-20261101 \
   ~/.devdroid/career-migrations/retired-harness-launchd/
```

The harness folder, its read-only job data and the harness `jobs` bridge profile stay
where they are as the archive. Competitions, portfolio and LinkedIn profile projects
in `~/Documents/Career` are unaffected.

## Checked before the day, and what only the day can check

Checked on 2026-12-08 without effects, on a copy of the harness:

- The importer preview with this release's code and `$KIT/choices.json` (copy of the
  source; a private `TMPDIR`): `adapters.complete: true`, 18 helpers kept as notes, 44
  deferred live checks, 22 registration needs including `indeed-apply`
  (smartapply.indeed.com), settings as in 1.5. `make_job_sites.py` on that preview
  still gives 28 sites, `indeed-apply` on `https://smartapply.indeed.com/`. (An
  earlier preview, before the move agent's changes and the Indeed apply origin, had
  21 needs and 19 pending items, and `ready` stopped with `MIGRATION_ADAPTERS`; with
  `--operations` the plan embeds the five operations.)
- The Indeed apply-site path (4.6): the real engine through `OpenCLIBrowser` and the
  pinned OpenCLI on two loopback origins, with the real saved job page and SmartApply
  questions page and stand-in sign-in proofs; the site chosen for every step, and the
  three refusals, are as in 4.6.
- The widget capture (4.3) is read-only on local copies of SmartRecruiters (real light
  DOM, rebuilt shadow contents) and Indeed (real markup plus a behaviour shim), with
  lists closed and open.
- `job-sites.json` and `jobs-registry.json` pass sign-in's own `convert` and
  `validate` (28 sites, every identity on its sign-in origin, profile and port as
  above).
- Every operation dry-run through the importer's own invoker
  (`migration.command_operations`) against a scratch `HOME` with copies of the four
  plists, a scratch sign-in `accounts.json` built from the kit, and a home prepared by
  `setup.prepare`: all five return `ok`; `carry`'s registrations equal the preview's
  needs after the importer's normalization. Refusals checked: a missing registration
  site, a missing harness plist, and settings without 21:00.
- `schedule.py --deadlines` on a 21:00 America/Phoenix setting prints `T04:00:00+00:00` (next day).
- `--help` for every sign-in and career command cited. On `career-update-path`
  sign-in's help lists `migrate --login`, `context`, `display` and `carry
  --source-browser/--offline`; the installed runtime's help lacks all but `display`.
- Paths: everything above exists except what the release installs (`migration.py` and
  `review_workspace.py` under the installed career), the kit, captures and proving
  folders, the Python environment and the profile clone, which the day creates.

Only the day can check: the reconciled runtime itself, the carry result, each grant
window, every live fill, the real widget markup (4.3), Indeed's live SmartApply paths,
Workday and Indeed sign-in behaviour, the real `launchctl` and `tailscale` effects,
the phone shell, and the first 21:00 run.
