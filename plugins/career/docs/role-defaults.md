# Changes to shipped role defaults

Role settings and prompts still resolve through `RoleCatalog`: user role files
override workspace selections and shipped recommendations. Updating the plugin
does not replace those user files.

A newly prepared workspace uses the installed role prompts without copying them
into user files or adding workspace prompt-path overrides. Its app, model and
effort choices remain incomplete until explicitly confirmed. Existing workspace
prompt mappings remain unchanged, including a missing path that requires repair.

Confirmed role configuration and the reviewed onboarding configuration transaction
record the current shipped prompt fingerprints in `.private/role-defaults.json`
when that file is absent. Read-only role inspection creates no baseline. The
updater also initializes an absent baseline for an existing configured workspace
and includes change notices in its `careerReview.roleDefaults` result. This first
baseline cannot reconstruct changes from releases that were never recorded.

Once a baseline exists, setup and updates preserve it. A changed shipped default
for an overridden role produces `ROLE_DEFAULT_CHANGED` in `GET /roles`, the role
settings view and the updater report. The user's prompt and execution settings
stay unchanged. Updates do not acknowledge or hide those notices. A malformed
history is preserved for repair; the updater reports `ROLE_DEFAULTS_UNAVAILABLE`
without undoing an already completed migration.

`GET /roles` includes `defaults_token`, binding the current shipped fingerprints.
An authenticated client can acknowledge the changes it inspected with
`POST /roles/defaults/acknowledge` and `{seen: defaults_token}`. A changed token
refuses. Acknowledgement advances only the observation baseline, not role files,
settings, model choices, browser grants or application requests.

The same entrances are available to scripts:

```sh
python tools/career.py --home WORKSPACE roles
python tools/career.py --home WORKSPACE roles --record-defaults
python tools/career.py --home WORKSPACE roles --acknowledge-defaults TOKEN
```

`--record-defaults` initializes an absent baseline and returns the current catalog;
it never advances an existing baseline. `--acknowledge-defaults` requires the token
from the inspected catalog. These operations do not invoke a model or select
execution choices. The existing role settings view displays notices; this
contract adds no screen layout.
