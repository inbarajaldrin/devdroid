# Explicit local company actor transitions

A company actor keeps its session until the person explicitly chooses reuse or
replacement. Ordinary dispatch and tools retain all stale preference gates.
Transitions do not launch an agent, call a provider, prepare materials, execute
an engine attempt, release admission or change request/approval/Q6 state. The
personal entrances below use the same sidecar methods. These are not company-work
agent tool operations.

## Personal entrances

```sh
python career.py --home WORKSPACE company-agent transition-preview COMPANY_KEY --choice reuse
python career.py --home WORKSPACE company-agent transition --plan-file plan.json
```

Save the complete preview JSON as `plan.json`. The transition displays that exact
plan and requires the person's terminal `yes`; piped input cannot confirm it.
Choose `replace` explicitly in preview when a new native identity is wanted.
Reuse cannot silently change a provider, model, effort, prompt or context.

Authenticated web and native clients POST to `/company-agents/transition-preview`
with exactly `{company_key, choice}`, then `/company-agents/transition` with
exactly `{plan}`. The web mount is `/web/api`; the native mount is `/api`. The
server derives `web` or `phone` from the original mount, and refuses contradictory
`by` data. GET never applies a transition. As elsewhere, a UI bearer token is
trusted by the server; it is not cryptographic proof of a physical person.

`CompanyAdmin` retains a digest-bound local confirmation recording the actual
personal surface. Its trusted sidecar callback rereads that record and checks
the exact plan. A repeated already-applied plan returns its original receipt
without another confirmation or agent launch.

Personal transition, new dispatch and new current-request issuance share one
company gate. Different companies retain separate gates. The parent checks for
active durable reservations and pending, claimed, dispatching or uncertain latest
requests in both CurrentRequests and native Followups before adopting preferences.
Historical native membership remains unsettled when the source mailbox changes;
that identity check grants no new work. Resolve actual outcomes first. Native
request issuance acquires the company gate before the Followups journal lock,
so a new person request cannot cross a transition confirmation or dispatch for
that company. Other companies retain separate gates. No journal lock is held
while acquiring a company gate or the sidecar company lock. This does not claim
a transaction across arbitrary external data edits.

```python
plan = workers.transition_preview(company_key, choice='reuse')  # or 'replace'
# Parent displays the exact plan and records the person's explicit choice.
receipt = workers.transition_apply(plan, authorize_transition=verify_person_plan)
```

Preview resolves current explicit RoleCatalog choices, validates the original
owned company identity/request membership and requires an idle actor. It returns
a versioned exact plan with canonical root, company key/revision, actor
epoch/revision, old/current preference and native-identity digests, owned-record
and last-scope digests, changed key paths, explicit choice and plan digest. It
does not return snapshot values, native model/context values, scope contents or
session data. It does not change the actor or its transport files. Structural
refusals include `COMPANY_TRANSITION_PLAN`, active/uncertain ownership gives
`COMPANY_TRANSITION_ACTIVE`, changed company identity gives `COMPANY_SCOPE_STALE`.

`authorize_transition(plan)` is a trusted parent callback. It must look up the
person's actual confirmation of this exact plan digest and reuse/replace choice
in the parent's route/store, and return exactly:

```python
{'version': 1, 'kind': 'person-confirmed',
 'plan_digest': plan['digest'], 'company_key': plan['company_key'],
 'choice': plan['choice'], 'authorization_id': actual_confirmation_record_id}
```

The ID is an opaque nonempty string. A boolean, `by` string, mismatched receipt,
missing callback or malformed callback result refuses with
`COMPANY_TRANSITION_AUTHORITY`. This shape checks correspondence; it is not a
stand-alone proof that the person confirmed anything. The trusted callback and
parent route provide that proof. Never pass through a model-created receipt or
accept a callback selected by the company agent.

The parent verifier must ALSO establish no unmatched active durable reservation
and no unsettled current request remain before confirmation/application. An
actor's `active: null` alone does not prove result projection and reservation
closure completed. The sidecar deliberately adds no queue scanner or second
admission policy. Parent serialization must protect its own request/reservation
checks; the sidecar's company CAS is not a transaction across those systems.

Apply compares the entire plan under the existing company gate, releases that
gate for the verifier, then reacquires and recomputes the plan before writing.
The callback may read the sidecar without lock reentry. Changed actor, selection,
semantic preferences, known session, scope or ownership invalidate the plan;
`COMPANY_TRANSITION_STALE` reports a CAS mismatch. A callback refusal or failure
does not change the actor. Both concurrent previews cannot apply to the same
actor revision. The latest already-applied exact plan returns its saved receipt
without invoking the authorizer again. Older plans after another transition
remain stale.

New company records use version 2, a unique epoch from their first launch, a
private versioned semantic preference snapshot, and an actor revision.
Snapshots use the existing material semantic projection and worker admission
exclusions; every other setting remains represented. Snapshots remain private.
The snapshot digest must match the captured selection for a transition.
Version 1 actors have opaque old hashes: `COMPANY_TRANSITION_LEGACY` refuses both
reuse and replacement. No snapshot is fabricated and no legacy path is migrated.

Reuse requires identical resolved native choices, prompt and context policy,
excluding only admission limits. It updates the semantic preference snapshot
and actor revision while retaining the epoch, name, exact session and state
file bytes. Material/request proofs remain separate and are still checked by
their existing tools; a preference transition does not make them current.
Notification/planning changes can be explicitly adopted without a provider
operation. Unknown preference keys remain in the snapshot and diff. Ordinary
work never adopts them automatically. Changed native choices give
`COMPANY_TRANSITION_NATIVE`; reuse cannot reconfigure a model/app/effort/prompt
or context until provider capability is separately researched and implemented.
Missing explicit model choices and unsupported context configuration retain
their ordinary typed refusals. Count zero still pauses new admission.

Replacement keeps the retired epoch's metadata in the company record and assigns
a new unique epoch, name and private state path with no session yet. It does not
copy, edit or overwrite the old Agents state file. A later admitted dispatch
uses the same stock Agents transport, with the exact current explicit model and
effort. Q18 still owns capacity and company serialization. Dispatch records keep
their epoch privately; the frozen public scope and captured selection are never
rewritten by a transition.

The actor change and the parent's authorization receipt are written in the SAME
atomic company-file update as `last_transition`. There is no separate transition
scheduler or ledger. A write failure before replacement leaves the old actor; a
lost response after replacement leaves the actual receipt inspectable and the
latest exact apply idempotent. This local atomic update does not promise atomic
provider/filesystem/request/admission effects or power-loss behavior beyond the
existing private journal writer.

Actual guarded work can finish before Agents reads the ACK. A late transport
event must still match its saved company, epoch and native choices. After
ownership ends, only an actually verified terminal dispatch may reconcile its
session. Same-epoch reuse permits that reconciliation despite an explicitly
adopted new preference snapshot. Replacement routes it to retired metadata and
the old state path. A late event cannot replace the current epoch/session or
clear a newer active dispatch. Session indexes bind both company and epoch for
new actors. Unknown ACK without an actual terminal result remains owned and
cannot transition. Old inactive scopes remain unusable by public tools.

## Fixture proof

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_company_transitions.py \
  plugins/career/tools/test_company_workers.py \
  plugins/career/tools/test_company_material_preferences.py
```

Use a disposable Python environment with the declared requirements; the named
path above is a test environment, not a product dependency. The material fixture
also needs the declared local Poppler/TeX tools described in company-workers.md.
The transition fixture uses actual CompanyWorkers/Agents and an external stock
CLI-shaped process, pausing metadata/outcome writes with pipes. Both providers
exercise verified completion, explicit reuse/replacement and newer dispatch
admission before old readback. It also checks parent confirmation/CAS failures,
legacy refusal, native-change holds, real durable admission still active after
an actor finishes, and interrupted atomic updates. No Chrome, provider agent,
account, network or source Career installation is used. `test_company_admin.py`
also exercises both authenticated listeners, the actual personal terminal CLI,
same-session next-role dispatch and refusal of new same-company requests during
confirmation. `test_company_native_admin.py` adds actual native pending/final
lifecycle membership, stale-source identity, cancellation, nonce retries and
issuance during a transition while another company can progress. All use local
component evidence without browser execution. Broker terminal recovery has its
own proof requirements.
