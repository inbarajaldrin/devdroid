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

### 1.1 The reconciled release is installed

The runbook's "Release integration prerequisite" is not met today. Checked on
2026-12-08 with read-only git and a trial merge in a throwaway worktree (since removed):

- `dev` contains `signin-keystore`: merge `d481b57` (2026-12-05), and the branch tip
  `9421046` is an ancestor of `dev`.
- `career-update-path` does not contain it. Their merge base is `43ab3d5`
  (2026-12-04); `dev` is 38 commits ahead of it, `career-update-path` 520.
- Merging `dev` into `career-update-path` conflicts in six files:

| File | Conflict | Keep |
| --- | --- | --- |
| `plugins/sign-in/scripts/sign-in.mjs` | 2 hunks: the command table and dispatch | Both sides: `migrate --login` and `context` (career) and `display` (keystore). Also add `--login`, `--source-browser` and `--offline` to the help text, which lists none of them today |
| `plugins/sign-in/browser/ext-bridge.mjs` | 1 hunk: when Chrome runs headless | Keystore's `!!b.disposable` (Chrome always gets a real or owned virtual display) |
| `plugins/sign-in/browser/runtime.sha256.json` | 4 hunks | Neither: regenerate with `node plugins/sign-in/scripts/runtime-check.mjs --update` |
| `plugins/devdroid/scripts/update.mjs` | 2 hunks: career migration and docs migrations | Both |
| `plugins/devdroid/tests/update.test.cjs` | 1 hunk | Both |
| `onboarding.md` | add/add, 6 hunks | Reconcile by hand |

`plugins/sign-in/lib/carry.mjs`, the sign-in README, SKILL.md, operations.md and
`plugins/career/dependencies.json` merged without conflict.

Career needs both sign-in entrances: `context` (owned browser and site grant, in
`tools/integrations.py` `_proof`) and `display` (display receipt, in
`tools/browser_display.py`). Today the installed runtime has `display` but not
`context`, `migrate --login` or `carry --source-browser/--offline`; the career branch
has the reverse. So step 2 and every fill fail with `USAGE` until the merge owner
reconciles and releases, and `/devdroid:update` installs it.

Check on the day:

```sh
git -C "$DEVDROID" merge-base --is-ancestor signin-keystore dev && echo keystore-in-dev
grep -o "migrate:\[0,\[[^]]*\]\]" "$SIGN_IN_ENTRY"
grep -o "carry:\[1,\[[^]]*\]\]" "$SIGN_IN_ENTRY"
grep -c "context:\[1,\['site','url','action'\]\]" "$SIGN_IN_ENTRY"
grep -c "display:\[1,\['site'\]\]" "$SIGN_IN_ENTRY"
test -f "$CAREER_TOOLS/migration.py" && test -f "$CAREER_TOOLS/review_workspace.py" && echo career-release-installed
```

Expected: `keystore-in-dev`; the migrate line includes `'login'`; the carry line
includes `'source-browser','offline'`; both counts are `1`; `career-release-installed`.
Stop if any is missing. (Today the installed career `1.0.0` has neither
`migration.py` nor `review_workspace.py`.)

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

The kit was prepared and checked in `~/.local/share/career-lead-switchprep/`. Copy
the reviewed files to their fixed place (the operations file names this path):

```sh
mkdir -p "$KIT" && chmod 700 "$KIT"
cp -p ~/.local/share/career-lead-switchprep/switch-over/{job-sites.base.json,make_job_sites.py,jobs-registry.json,career_switch_ops.py,operations.json} "$KIT/"
cp -p ~/.local/share/career-lead-switchprep/choices.json "$KIT/"
```

| File | Purpose |
| --- | --- |
| `choices.json` | Aldrin's import choices from the runbook (`resume_mode: as-is`, eleven location fixes) |
| `job-sites.base.json` | Hand-reviewed sites the preview does not list (section 2.2) |
| `make_job_sites.py` | Builds `job-sites.json` from the base list and the preview's registration needs |
| `jobs-registry.json` | One-bridge registry for `migrate --login jobs` (section 2.1) |
| `career_switch_ops.py`, `operations.json` | The five operations the importer runs (section 5) |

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
and every write under the standard home refuses with `MIGRATION_REQUIRED`. Before
step 5, and only with Aldrin's yes, set it aside (nothing is deleted):

```sh
mv ~/.devdroid/career ~/.devdroid/career-trial-20261103
```

`~/.devdroid/career-migrations` must be absent or hold only `rolled_back` or
`complete` receipts.

### 1.5 The importer preview is complete

Run the preview with the operations file (step 5.1 shows the full command). Today, on
a copy of the harness, it reports `adapters.complete: false` with 19 unresolved
conversion items (shared `apply.py` helpers and the amazon, bamboohr, indeed, lever,
linkedin, meta, smartrecruiters and workable ports), and `migration.py ready` stops
with `MIGRATION_ADAPTERS`. The importer owner must clear these before step 5. Steps
2 to 4 do not depend on them.

Also confirm in the preview's `settings_choices` and resulting settings:

- `daily_run` keeps `"at": "07:00"`, `"timezone": "America/Phoenix"`,
  `"interval_seconds": 86400` (the operations script refuses to switch without them);
- `mail.interval_seconds: 86400` (once a day);
- `review_mode`: the import currently writes `two_tap`; Aldrin chose one tap and a
  moved user keeps his mode (2026-12-08). Set it after the switch on his request, or
  have the importer carry it;
- `daily_target`: the preview derives 100 from `volume.yml`. Aldrin's number.

## 2. Import the `jobs` login and carry it offline

### 2.1 Where the new login's browser profile lives

The runbook's command imports `EXT_BRIDGE/registry.json` directly. That converts the
harness's own profile in place: after the carry, Google Chrome owns
`ext-bridge/profiles/jobs` and the harness's Chrome for Testing can no longer read its
sign-ins, so the harness loses its logins on the day of the carry, not at the final
switch. The profile also sits under `~/Documents`, which launchd-started processes
cannot read without a privacy prompt.

The kit therefore imports a clone (recommended; Aldrin's decision):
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
from the importer preview (21 site keys, one per company login or search site, each
with exactly the previewed domain) plus the hand-reviewed base list:

| Site key | Origin | Why |
| --- | --- | --- |
| `linkedin` (primary) | www.linkedin.com | harness login site; search and Easy Apply |
| `indeed` | www.indeed.com | harness login site; search and Indeed postings |
| `indeed-apply` | smartapply.indeed.com | Indeed's own apply form |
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

If Aldrin picks NVIDIA for the Workday check (4.2), use site `nvidia` and resource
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
assert settings["account"] == "jobs" and settings["review_mode"] == "two_tap", settings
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
only read by `serve.py --review-copy`, which is not used here. `review_mode` stays
`two_tap` in the proving home on purpose: there, an Apply tap fills and stops.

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

The fills run from the terminal. The app's Apply tap goes through the coordinator,
whose six roles (app, model, reasoning effort) are not configured in the imported
settings and are Aldrin's explicit choice; that path is checked after the switch
(section 7). The terminal path drives the same engine, sign-in proof, display check
and guards.

### 4.2 Which posting for each check

Candidates are open, unapplied records in the harness data (status `queued`,
`enriched` or `approved` in the source; no submission attempt). "Open" is only what
the data says: Aldrin opens the link first and confirms the posting still takes
applications. **Aldrin picks one per site.**

| Check | Site key | Posting id | Notes |
| --- | --- | --- | --- |
| Workday | `analog-devices` | `analog-devices--robot-learning-engineer-intern--20261123` | Robot Learning Engineer Intern, closes 2027-03-23. A new Workday tenant: he may need to create an account there himself |
| Workday (alt) | `nvidia` | `nvidia--hardware-applications-engineering-intern-physical-ai-summer-2027--20261204` | NVIDIA tenant where he already has an account (8 earlier applications); closes 2027-04-23 |
| SmartRecruiters | `smartrecruiters` | `bosch-usa--robotics-research-intern--20261031` | Bosch USA; the only SmartRecruiters postings are from 2026-10-31 and may have closed |
| SmartRecruiters (alt) | `smartrecruiters` | `bosch-usa--agentic-ai-r-and-d-intern--20261031` | same caveat |
| Greenhouse (Figure) | `figure` | `figure--middleware-intern-winter-2027--20261204` | Middleware Intern [Winter 2027], the only open Figure posting |
| LinkedIn Easy Apply | `linkedin` | `pivotal--internship-autonomy-path-planning-summer-2027--20261123` | Saved page shows "Easy Apply" |
| LinkedIn (alt) | `linkedin` | `lila-sciences--co-op-robot-perception-state-estimation--20261123` | Saved page shows "Easy Apply" |
| Indeed | `indeed` | `flexion-robotics--research-intern-world-representations--20261204` | Must show "Apply now" (Indeed's own form), not "Apply on company site" |
| Indeed (alt) | `indeed` | `roboforce--machine-learning-engineer-intern-ai-robotics-milpitas-ca-indeed-com--20261117` | same |

Avoid LinkedIn postings from Toyota Research Institute: the import gives TRI the
Lever login, whose origin is not LinkedIn's, so the fill would refuse with
`CONTEXT_ORIGIN`.

### 4.3 Procedure for each check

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
   | `CONTEXT_ORIGIN` or `IDENTITY_OR_PAGE` | The form left the site's origin | Record as a failed check (see 4.4, Indeed) |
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

### 4.4 What each check exercises, and known risks

| Check | Exercises | Known risk |
| --- | --- | --- |
| Workday | Multi-step form, account sign-in per tenant, upload, step navigation | Sign-in or account creation is Aldrin's step (`HUMAN_SIGN_IN`) |
| SmartRecruiters | One-page form behind "I'm interested" | The harness's SmartRecruiters helpers are still pending conversion (1.5): expect holds, record them |
| Greenhouse (Figure) | Single-page public form, custom questions, upload | Free-text answers need a drafter role; unconfigured, they appear as questions |
| LinkedIn Easy Apply | Dialog steps on www.linkedin.com | LinkedIn helpers pending conversion (1.5) |
| Indeed | Indeed Apply | "Apply now" opens smartapply.indeed.com, another origin than the posting; one application lease holds one origin, so expect `CONTEXT_ORIGIN` or `IDENTITY_OR_PAGE`. That is a real finding for the engine, not something to work around on the day |

Results table for the day's notes:

| Check | Posting | Result | Error code or note | Aldrin's sign-off |
| --- | --- | --- | --- | --- |
| Workday | | | | |
| SmartRecruiters | | | | |
| Greenhouse (Figure) | | | | |
| LinkedIn Easy Apply | | | | |
| Indeed | | | | |

### 4.5 Why nothing in this path can submit (Q6)

- The terminal `fill` runs `Workflow.start` (`tools/workflow.py` line 1168), which
  fills and stops; it never calls `submit`.
- The only form controls the engine clicks are navigation controls with explicit
  non-submitting evidence; anything else refuses `STEP_CONTROL`
  (`tools/integrations.py` lines 1746 to 1755).
- The browser's submit entrance requires the approved rows
  (`tools/integrations.py` line 1794 onward), and `Workflow.submit` first validates a
  current request (`tools/workflow.py` lines 2659 to 2663).
- A current request whose intent is `fill` never authorizes submission
  (`tools/current_requests.py` line 110); a fill work request ends at `filled`
  (`tools/work_requests.py` lines 103 to 107).
- One tap turns an Apply tap into fill and submit only when `review_mode` is
  `one_tap` (`tools/tap_actions.py` line 102); the proving home is `two_tap`.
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
| `switch` | after the verified home is published | Refuse unless `settings.daily_run` keeps 07:00 America/Phoenix and port 7490 is free. Copy the importer's inactive templates `dev.career.server`, `dev.career.scan` (the `schedule.py --watch` watcher) and, with the phone, `dev.career.phone-deploy` from `~/.devdroid/career/.private/services/` to `~/Library/LaunchAgents/` and `launchctl bootstrap` them. Wait for `http://127.0.0.1:7490/web/`. Point Funnel `:8443` `/api`, `/app`, `/web` and tailnet `/app`, `/web` at 7490. `/agentos` and `/` are untouched |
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
(new shell), Home's next run at 07:00, and `"$CAREER_PYTHON"
"$CAREER_TOOLS/schedule.py" --home ~/.devdroid/career --deadlines` printing `"daily":
"<next date>T14:00:00+00:00"` (07:00 in Phoenix).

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
      (4.4) as acceptable for now.
- [ ] The importer completed: receipt `status: complete`, `health` ok, data counts
      equal the preview, harness job data archived read-only, nothing deleted.
- [ ] Web and phone switched together and work through the Funnel address (Q17).
- [ ] The six roles have Aldrin's explicit app, model and reasoning effort, and
      `career.py check --offline` passes.
- [ ] `review_mode` is `one_tap` (his choice) and `daily_target` is his number.
- [ ] The first 07:00 scheduled run under `dev.career.scan` ran and wrote its daily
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

- The importer preview (scratch `HOME`, copy of the source): 21 registration needs,
  `adapters.complete: false` with 19 pending items, settings choices as in 1.5; with
  `--operations`, the plan embeds the five operations; `migration.py ready` stops with
  `MIGRATION_ADAPTERS`.
- `job-sites.json` and `jobs-registry.json` pass sign-in's own `convert` and
  `validate` (28 sites, every identity on its sign-in origin, profile and port as
  above).
- Every operation dry-run through the importer's own invoker
  (`migration.command_operations`) against a scratch `HOME` with copies of the four
  plists, a scratch sign-in `accounts.json` built from the kit, and a home prepared by
  `setup.prepare`: all five return `ok`; `carry`'s registrations equal the preview's
  needs after the importer's normalization. Refusals checked: a missing registration
  site, a missing harness plist, and settings without 07:00.
- `schedule.py --deadlines` on a 07:00 America/Phoenix setting prints `T14:00:00+00:00`.
- `--help` for every sign-in and career command cited; sign-in's help omits
  `migrate --login` and `carry --source-browser/--offline`, though the career
  branch's code accepts them.
- Paths: everything above exists except what the release installs (`migration.py` and
  `review_workspace.py` under the installed career), the kit and proving folders, the
  Python environment and the profile clone, which the day creates.

Only the day can check: the reconciled runtime itself, the carry result, each grant
window, every live fill, Workday and Indeed sign-in behaviour, the real `launchctl`
and `tailscale` effects, the phone shell, and the first 07:00 run.
