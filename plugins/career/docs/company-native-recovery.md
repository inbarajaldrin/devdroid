# Native assessment terminal reconciliation backend

`CompanyWork.assessment_recovery_evidence(exact_scope, *, attempt_nonce)` returns
`(evidence, result, verified, entry)` for the parent's existing CompanyAdmin
recovery flow. It reads local actual receipts and validates the exact active
durable reservation. It neither closes work nor enters a CompanyWorkers gate,
binds/opens a browser, navigates, runs an engine, asks an agent or sends anything.
It works on a fresh broker without a workflow factory or in-memory browser.

`CompanyAdmin` holds the company gate and existing attempt gate, checks the saved
dispatch's active company/epoch, unmatched unsettled requests/reservations and
person-confirmed exact plan, then recaptures and compares evidence in its trusted
`verify_recovery` callback. The existing `recover_result` method independently revalidates the
saved scope, active pointer and actor epoch. Only after that method succeeds may
the parent close the exact durable reservation. This backend is not a
company-agent tool operation.

## Personal recovery entrances

Use the existing `company-agent recovery-preview DISPATCH_ID` command, then
`company-agent recover --plan-file FILE` with the exact saved plan. Applying it
requires the person's terminal confirmation. The authenticated HTTP entrances
are `POST /api/company-agents/recovery-preview` with `{dispatch_id}` and
`POST /api/company-agents/recover` with `{plan}`; `/web/api` exposes the same
operations. The mount supplies the person origin. A contradictory origin refuses.

An assessment plan adds `target_kind: "assessment"` and the historical
`source_current_state`. It exposes states and digests, not answer snapshots.
For an actual personally cancelled fill, it also names
`reconciliation_kind: "person-cancelled-native-fill"` and the existing
`prior_work_state` (`filled` or `held`). Both the displayed state and
`request_state` are `cancelled`; these fields are bound by the plan digest.
Preview does not complete work or release admission. Apply recaptures the exact
plan, records the personal confirmation, and uses the shared result journal before
releasing the actor and closing its exact reservation. A durable outcome makes an
identical retry return the saved result without replaying the journal.

The native branch selects its domain before constructing any application
Workflow. The company gate serializes same-company request issuance through
confirmation and projection. Other unsettled requests or active reservations for
that company hold recovery; the exact pending fill being reconciled is allowed.
Application recovery retains its existing request behavior. Historical confirmed
submission is completion evidence; a stale filled task remains held.

Native capture, membership inventory, sidecar reads and result revalidation use
the same scoped `RegularReader`. Optional decoder arguments carry IO checks into
the existing validators; they do not change request authority. Replaced FIFO or
linked records refuse at the actual read. Ordinary callers retain their default
IO path. There is no browser read, engine run, agent request or final action in
these recovery entrances. Publication failure retains the actor and admission,
and its callback cannot be retried through recovery.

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
source/task request. The saved observed task declaration is revalidated against
current installed adapter knowledge by the same `assessment_definition` and
`assessment_knowledge` functions used by `AssessmentBrowserOwner`. An installed
reader generation change holds the fill. No reader is executed during recovery.
This is local verification of a saved actual fill, not a
fresh DOM or ready-to-submit claim. Source, facts, files or snapshot drift holds
with old evidence and reservation retained.

A submitted result requires the already completed raw request, consumed action,
exact frozen execution and intent, actual guarded-dom receipt/nonce and matching
saved final request/receipt. Completion authority comes from the component's
actual confirmation path. Later Gmail drift is historical status; it does not
create a new task or invalidate the fact of that confirmed completed action.
Current installed adapter metadata is not read for confirmed submitted history.
The saved owned private lease is checked with the component's existing validator
without reading a live browser. Changed local personal files are not substituted
for the files recorded in the consumed execution.

A held result requires an actual nonuncertain held receipt with an unconsumed
pending request and no unknown/running mutation. A pre-dispatch hold can reconcile
without any browser lease. Its recorded outcome stays held, never filled/ready.
Unknown acknowledgements with no confirmed terminal evidence stay reserved.

## Known work after personal fill cancellation

The same four-tuple helper can reconcile an already person-cancelled native fill
request after known nonuncertain filled or held engine work. It does not issue a
cancellation. The raw request must still be the exact latest entry for the
existing literal resource slot, with a valid `cancelled_by` person origin and
timestamp, and no claim, consumed action, intent, execution or receipt. Submit
requests do not enter this branch. The parent retains its company/attempt gates,
current private actor epoch, exact active pointer and admission, unmatched-work
checks and exact person-plan comparison.

The latest nonce must name an actual known filled/held attempt for every saved
scope field. All prior attempt stamps and terminal work correspondence are
checked; running, uncertain, malformed or consumed-final evidence holds. An
existing `fill_mutation` must pass the same Followups marker validator and be
verified, even if observation IO already says verified. This prevents a partial
begin/end from being mistaken for settled work. Missing markers remain compatible
with known historical work; a present null or malformed marker is not absence.
Unverified IO holds. Known pre-dispatch held work may have no mutation or browser
lease. Queued/no-attempt assignments remain a typed unverified/stale hold, not an
invented cancelled engine result.

For a prior fill, the saved stamped fill must still match the immutable attempt,
receipt triple, binding, source context and observed definition. Current facts,
writing/files, installed reader metadata or browser state are not substituted for
that history. Personal cancellation can therefore reconcile after current
readiness drift while reporting cancelled. It neither validates fresh readiness
nor constructs, attaches or reads a browser. Historical source/envelope/proof
tampering still refuses.

Cancellation evidence has `kind: 'native-assessment-cancellation'`,
`reconciliation_kind: 'person-cancelled-native-fill'`, `prior_work_state`, and the
actual `source_current_state`. Its `prior_attempts` digest binds all captured prior
records sorted by nonce digest for the parent's compare-and-apply check.
`result` remains exactly `{attempt_nonce: existing_nonce}`. `verified` is a
derived reconciliation receipt with state cancelled and a `cancellation` object
containing version/kind, raw request ID/digest, prior attempt digest and prior
work state/digest. It carries the captured company scope and evidence digest;
it contains no pretend new fill receipt or snapshot. The engine attempt, work,
saved fill, observations and actual cancelled request remain byte-identical.

The trusted recovery marker and callback API stay unchanged. The journal
rederives the full tuple and verified digest through this actual-record branch.
Cancelled projection checks current request/slot/marker correspondence again and
returns the already-cancelled raw record unchanged; it never calls
`finish_native` to manufacture cancellation. Only the reconciliation projection
and existing sidecar result journal are written. Publication precedes actor
release, and the parent closes only the exact reservation after success. Failed
publication remains held without callback replay. The public plan reports that
actual cancellation and its prior work state through the same personal recovery
entrances; neither preview nor apply issues a cancellation or creates work
authority.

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

This backend never rewrites a filled attempt into cancelled, closes unknown
mutations, manufactures confirmation or grants new work permission. Ordinary
finish and application cancellation/recovery behavior remain unchanged.

## Scoped local reads

`runtime.RegularReader(root)` is the shared opt-in filesystem decoder. Its
`json(path, default=None)` delegates to the existing JSON parser; the equivalent
entry is `read_json(path, default=None, reader=reader)`. `text`, `bytes` and
`is_file` support the nested component reads. Paths must remain inside the
explicit normalized allowed root. Callers such as CompanyAdmin must use the same
decoder for their direct latest-pointer and recovery-outcome reads before or
after the helper. Safe decoding grants no action or ownership authority.

Directory and file opens use `O_NONBLOCK | O_NOFOLLOW`, with regular-file `fstat`,
named inode association before and after the read, and descriptor metadata checks.
Directory associations are checked too. A successful earlier stat does not make
the later open safe; a replacement with a FIFO or symlink refuses rather than
blocking or following it. Missing JSON files return the supplied default;
unsafe filesystem evidence raises `LOCAL_RECORD`, while malformed JSON retains
the existing parser error. The broker translates malformed terminal data to its
typed unverified hold.

The recovery helper passes this decoder through WorkRequestStore,
NativeAssessments and Followups to current attempt/pointer/observation, immutable
assistance/plan/request/binding, source-cache/latest, fill snapshot, private lease,
owned posting/company configuration, settings, profile, saved/earlier answers,
writing and artifact bytes. Workflow changes are limited to constructor settings,
profile and earlier-answer IO; Workspace changes only the company-record read.
For a filled result, a separate adapter-root decoder reaches the genuine
SiteAdapters manifest, reader, notes, searches, field rules, observer descriptor
and resolver closure reads. These are optional trusted Python reader parameters,
defaulting to `None`; ordinary callers retain their existing IO behavior. No
global reader patch, separate JSON parser or duplicated authority validator is
installed. Product-owned source files used by SiteAdapters itself are unchanged.

## Isolated proof

`test_assessment_recovery.py` exercises the actual broker, sidecar, component
capability/store and journal paths using typed component reads and emulated
external guard receipts. Recovery native IO/owner construction is forbidden in
the fixtures. These are pure local authority/receipt tests, not DOM, browser,
service or public-route proof. Existing application recovery, projection, worker
and source-current checks remain regression targets.

`test_regular_reader.py` checks actual descriptor behavior and races, and
`test_assessment_capture_io.py` replaces nested current evidence with FIFOs,
exercises genuine installed-reader drift, and preserves confirmed submitted
history even when current reader metadata becomes unreadable. Its artifact-byte
case proves the local decoder seam, not a native file-upload workflow.

`test_assessment_cancellation.py` uses actual broker/queue/stock transport fixtures
and real Followups personal cancellation with emulated process/typed native
readback. It freezes known filled/held outcomes, drift before/after cancellation,
immutable history, saved unresolved markers, malformed/FIFO proof, current
resource and epoch guards, whole-tuple comparison, late projection changes,
publisher failure/restart, old nonce history, and cancellation before stock ACK
reconciliation of the same session. It forbids new browser construction, facts/
file readiness checks and adapter metadata loading in cancellation capture. These
are local pure contracts, not a new browser, file-upload or provider journey.

`test_company_assessment_cancel.py` checks the personal plan and both authenticated
mounts, unchanged cancelled-request and engine history, exact replay, capture
changes before and during confirmation, and same-company issuance while the
confirmation gate is held. Recovery performs no native IO in these fixtures.
