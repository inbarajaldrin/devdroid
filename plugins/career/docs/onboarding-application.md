# Apply confirmed onboarding choices

The interview and runtime configuration have separate entrances. `onboarding.plan`
reads the interview. `onboarding.answer` saves a proposal and advances its revision.
Neither changes runtime profile/settings, starts agents, installs services, or
requests an application submission. An explicit front-end Apply action calls
`onboarding_apply.configure` after displaying `proposal`.

```python
import onboarding
import onboarding_apply

view = onboarding.plan(home)
preview = onboarding_apply.proposal(
    home, expected_revision=view['revision'], by='terminal-person')
# Present preview. The person's explicit Apply action calls:
result = onboarding_apply.configure(
    home, expected_revision=preview['revision'], expected_digest=preview['digest'],
    by='terminal-person')
```

An authenticated website or phone uses `by='web'` or `by='phone'`. The caller must
establish the person's request; `by` records its origin, not authentication. A
configuration request never grants fill/submit/mail authority.

`proposal(home, *, expected_revision, steps=None, by=None)` creates no files. When
the selected mail preferences include `followups.calendar`, `by` must name the
actual personal surface: `terminal-person`, `web` or `phone`. Use that same surface
for `configure`; changing surfaces requires a fresh proposal because the origin
participates in the displayed settings digest. Without a selected calendar
preference, `by` may be omitted. The proposal returns
`version`, `revision`, `digest`, `steps`, `choices`, `changes`, `settings`, `pending`,
`submission_authority: false` and `services_started: false`. Every change names a
relative path, its previous SHA-256 (null when absent), and proposed SHA-256.
The digest binds choices, the current affected files and the selected CV bytes.

`configure(home, *, expected_revision, by, steps=None, expected_digest=None)`
returns `ok`, `revision`, `applied_steps`, `paths`, `pending`, `receipt`,
`submission_authority: false`, `services_started: false`. Exact revision is
required; front ends should also pass the displayed digest. Applying does not
advance the interview revision. Stale revisions/digests refuse before changing
configuration. `steps`, when provided, is a list of already answered interview
step IDs; it permits applying through Targets before the tour, then applying the
tour's confirmed role choices. Unanswered choices are never filled in.

## Applied data

| Interview choice | Runtime data |
| --- | --- |
| Intake resume | Content-addressed original bytes in `resume/`; selection history in `resume/selection.json`; absolute `settings.resume_source`, extracted-text `resume` or upload `resume_pdf` |
| CV curation | Exact strategy string in `settings.resume_mode`; strategy and instructions in `resume_strategy` and selection metadata |
| Profile facts | Recursive merge into `profile.yml`; null remains unknown; unrelated facts retained |
| Voice and claims | Managed section in `writing.md`, retaining other personal text |
| Roles/companies/targets/sources | Confirmed settings fields and explicit Targets fields in `companies.yml`; existing other metadata retained |
| Volume | `daily_target` and `daily_run.target`, including an explicitly selected null |
| Review policy | Explicit six-role settings, worker/per-site counts, learning window and review preferences |
| Notifications | Preferences plus explicit Enabled/Disabled choice; no group creation or messages |
| Daily run/mail | Actual `interval_seconds`, daily `at`, timezone and explicit enabled/stage settings; no service registration or execution |
| Phone | Preference only; no build, signing, pairing or installation |
| Explicit later review-mode/window request | The saved requested preference; no submission request |

PDFs remain PDFs, and Word files stay as they are. Selecting either does not
fabricate extracted text. When no
existing UTF-8 CV material is configured, `pending` contains
`RESUME_TEXT_REQUIRED`. Obtain and confirm extracted material separately. Apply
never runs LaTeX, tailoring, conversion, a model, or arbitrary source tools.

The six roles require explicitly confirmed app, model, reasoning effort and count.
Settings land in `settings.roles`. Existing role front matter is adjusted only as
needed for those choices to win over settings; prompt bodies and other options
are retained. Prompt-only overrides remain byte-identical; no shipped default
prompt is copied into a user override. A role with count zero stays disabled.
An existing custom app command is preserved; Claude/Codex command templates can
come from the installed plugin once the person selects that app. Unsupported app
commands and conflicting worker counts refuse instead of choosing silently.

The latest answered role-choice step wins when applying both review policy and a
later tour selection. Applying a subset uses that subset's choices. Existing
additional roles, coordinator session identity, model command templates, mail
position, user mods and unrelated files are retained.

Canonical answer banks are `answers/saved.json`, `answers/labels.json` and
`answers/earlier.json`. Apply preserves them and initializes absent banks from
legacy records or empty containers. Confirmed `profile.standard_answers` remain
profile facts: the application does not invent application IDs, scopes, meanings,
or cache keys. Form-specific learning uses the actual application workflow.

## Scheduler choices

For example, a confirmed `daily_run` answer can be:

```json
{"schedule":{"enabled":true,"frequency":"daily","time":"09:00","timezone":"America/Phoenix","stages":{"gather":true,"intake":true,"filter":true,"curate":true,"remind":true}}}
```

This maps to the real scheduler's daily interval of 86400 seconds and `at=09:00`.
Hourly/weekly frequencies map to their intervals; other cadences need explicit
positive `interval_seconds`. Time and interval choices must agree with the
scheduler contract. A daily clock time needs an explicit or retained timezone.
Existing retry and other choices remain. Explicit `stages` are booleans from
`gather`, `intake`, `scan`, `filter`, `curate`, `mail`, `remind`; absent stage choices
are preserved, never silently enabled. An enabled run with no enabled stage
reports `DAILY_STAGES_REQUIRED`. An enabled mail choice without an account reports
`MAIL_ACCOUNT_REQUIRED`. These are configuration tasks; Apply starts nothing.

## Retry and recovery

`.private/onboarding-applied.json` records applied per-step digests and the receipt.
Repeating an unchanged Apply is a no-op, including a retry using the last accepted
digest. Later manual edits are retained when unchanged interview answers are
applied again. A later explicit review-mode/window request applies only that new
choice. A dated record is appended to `rulings.md` for an actual application.

Multi-file writes use a private journal in
`.private/onboarding-apply/<attempt>/receipt.json`. All destinations validate before
writes; overwritten bytes are retained under `before/`. Failure restores earlier
files and retains new bytes under `retained-new/`. An interrupted or failed
rollback holds subsequent Apply calls for reconciliation. Source CVs, personal
files and historical answer evidence are never deleted. Links escaping or
redirecting configuration paths refuse. Legacy harnesses remain read-only import
sources.

## Install dependencies

Run the installed `scripts/setup.sh` with explicit `CAREER_HOME` and optional
`CAREER_PYTHON`. It creates data directories and a user `.venv`. Pip uses the
installed `ROOT/requirements.txt`; npm uses installed `ROOT/tools` with install
scripts disabled. No tools, app, web, prompts, requirements or other plugin sources
are copied into the user home. It writes no profile/settings, initializes no
services, and performs no interview Apply.

Fixture checks exercise the actual role catalog, daily configuration and scheduler
cadence, with injected external-work callbacks and fake dependency installers:

```sh
python -m pytest -q plugins/career/tools/test_onboarding_apply.py plugins/career/tools/test_onboarding.py plugins/career/tools/test_roles.py plugins/career/tools/test_setup_script.py
```
