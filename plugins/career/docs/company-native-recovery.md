# Native assessment terminal reconciliation backend

`CompanyWork.assessment_recovery_evidence(exact_scope, *, attempt_nonce)` returns
`(evidence, result, verified, entry)` for the parent's existing CompanyAdmin
recovery flow. It reads local actual receipts and validates the exact active
durable reservation. It neither closes work nor enters a CompanyWorkers gate,
binds/opens a browser, navigates, runs an engine, asks an agent or sends anything.
It works on a fresh broker without a workflow factory or in-memory browser.

The parent must hold the existing attempt gate, check the saved dispatch's active
company/epoch, unmatched unsettled requests/reservations and person-confirmed
exact plan, then recapture and compare evidence in its trusted `verify_recovery`
callback. The existing `recover_result` method independently revalidates the
saved scope, active pointer and actor epoch. Only after that method succeeds may
the parent close the exact durable reservation. Public CompanyAdmin/CLI/HTTP
switches are parent-owned; this backend is not a company-agent tool operation.

## Inputs and tuple

Scope is the exact saved eight-field object. The helper loads the latest nonce,
actual attempt, native request and canonical plan, immutable assistance/binding,
observations and relevant snapshot itself. Unknown, running, uncertain, absent,
mismatched or synthetic terminal data refuses without release. Cancellation is
not inferred from an older filled receipt.

- `evidence` contains version/kind, scope/attempt/settings and native evidence
  digests, `source_current_state`, and the current request correspondence. Its
  `latest_request` equals the exact existing routed scope ID only when the actual
  Followups resource-slot latest raw ID matches; otherwise it is null.
- `result` is exactly `{attempt_nonce: nonce}`.
- `verified` is the actual terminal receipt annotated with the captured company
  scope, notes fields and `recovery_evidence_digest = fingerprint(evidence)`.
  Evidence hashes the base actual work receipt, avoiding a circular stamp.
- `entry` is the actual raw Followups request for trusted internal validation.
  Public person previews must expose digests/states rather than full answer,
  preference, source or execution snapshots.

A filled result requires the exact current component snapshot, local confirmed
facts and file bytes, binding/context/definition/browser identity and current
source/task request. This is local verification of a saved actual fill, not a
fresh DOM or ready-to-submit claim. Source, facts, files or snapshot drift holds
with old evidence and reservation retained.

A submitted result requires the already completed raw request, consumed action,
exact frozen execution and intent, actual guarded-dom receipt/nonce and matching
saved final request/receipt. Completion authority comes from the component's
actual confirmation path. Later Gmail drift is historical status; it does not
create a new task or invalidate the fact of that confirmed completed action.
The saved owned private lease is checked with the component's existing validator
without reading a live browser. Changed local personal files are not substituted
for the files recorded in the consumed execution.

A held result requires an actual nonuncertain held receipt with an unconsumed
pending request and no unknown/running mutation. A pre-dispatch hold can reconcile
without any browser lease. Its recorded outcome stays held, never filled/ready.
Unknown acknowledgements with no confirmed terminal evidence stay reserved.

## Shared journal and local projection

Only the trusted `CompanyWorkers.recover_result` path adds the internal result
event marker `recovery: {version: 1, kind: 'actual-terminal'}`. Ordinary result
events retain their shape. The marker selects a closed native branch; it is not
authority and cannot be supplied through a company-agent operation.

Before native local projection, `CompanyWork.journal` re-derives the whole tuple
without sidecar gate reentry. Result, full verified receipt and evidence digest
must match. A marker or digest alone is insufficient. `WorkRequestStore` then
records the existing terminal outcome through the same Followups store. An
already completed submitted request is returned unchanged. A valid pending fill
records its existing component triple as completed; a known held receipt records
held. No ordinary engine/final validator or request issuer is relaxed.

The common result journal runs before pointer release. Callback or publication
failure keeps the actor and reservation, preserves actual evidence and prohibits
ordinary/recovery callback retry, including on a restarted broker. There is no
rollback claim across local projection and publication: a completed local record
can coexist with a failed publication and a retained reservation.

Native person cancellation and public recovery issuance are separate designs.
This backend does not rewrite a filled attempt into cancelled, close unknown
mutations, manufacture confirmation or grant any new work permission.

## Isolated proof

`test_assessment_recovery.py` exercises the actual broker, sidecar, component
capability/store and journal paths using typed component reads and emulated
external guard receipts. Recovery native IO/owner construction is forbidden in
the fixtures. These are pure local authority/receipt tests, not DOM, browser,
service or public-route proof. Existing application recovery, projection, worker
and source-current checks remain regression targets.
