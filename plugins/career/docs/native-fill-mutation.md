# Native fill mutation admission

A native fill request stays source-bound and pending while the engine reasons,
asks Questions, reads the page and refills. Actual field mutation has a separate
state in that same Followups request. It is not a final claim, submit intent,
engine nonce, new issuer or browser grant.

`AssessmentWork.perform` passes its exact parsed raw request ID through `_fill`
to `_write(..., request_id=raw)`. The writer never substitutes the latest request.
The fill body is the existing engine implementation factored from `perform`;
there is no alternative writer. Before replacing an observation, `_fill` checks
unresolved resource history. This is read-only admission checking, not a durable
mutation intent. Browser pre-reads, grants and the existing guarded writer stay
in their normal path.

At the first actual mutation dispatch callback, after those pre-dispatch checks,
`Followups.begin_native_fill_mutation(rawrid, aid, *, binding_digest, field,
observation)` validates the exact pending current request, canonical plan and
binding under the existing Followups lock. It writes `fill_mutation.running` to
the request first, then the existing native observation's `io.running`, before
allowing external dispatch. Partial writes retain a conservative hold. There is
no transaction or rollback promise across files.

The method returns a private frozen Python `_NativeFillMutation` handle. The
handle includes the exact workspace, request, assessment, binding, field and an
internal mutation ID. It is not a JSON capability and has no public command or
request payload representation. A whole existing writer operation, including
its subcommands and readback, retains that one handle. Each later operation gets
a different internal ID; an old end cannot clear a newer operation.

`end_native_fill_mutation(handle, *, observation)` runs only after the shared
writer accepts its protocol and complete readback. Under the same lock it
revalidates the handle and exact current request, writes `io.verified`, and then
writes `fill_mutation.verified`. Only after both succeed does the engine clear
its uncertainty flag. Raw stdout alone never verifies a mutation.

An exception after admission calls `uncertain_native_fill_mutation(handle, *,
error_code)`. It records an uncertain mutation and an uncertain outer request,
keeping the observation unverified. The existing engine then records its actual
uncertain attempt; its usual freeze sees the already uncertain request. There
is no automatic resend, new nonce or retry. If persistence itself fails, the
running marker still denies new work. A pre-dispatch failure before admission
creates no mutation intent and makes no field write.

The request's optional native-only field is:

```text
fill_mutation: {
  version: 1, id: internal_id, assessment_id, binding_digest, field,
  state: running | verified | uncertain, started_at,
  finished_at?, error?: {code}
}
```

Running and verified mutations leave the outer request pending. No
`claimed_at`, `execution_started_at`, `intent` or standing permission is created.
A verified marker remains as history and permits the usual facts, Questions,
next fill operation or new personal request. Running/uncertain state has no PID,
TTL, transport ACK or descriptor-loss release.

## Cancel and request ordering

Native cancellation and native request issuance inspect unresolved mutations
under the same Followups lock. If cancellation wins first, the writer's exact
request admission refuses before effect. If the writer wins, cancellation and
new requests for that exact resource refuse while it is unresolved. The lock is
released before external IO, so callers can receive a typed hold while a browser
operation is waiting.

The guard uses the existing literal resource slot:
`{company_key, account, adapter_site, proof_site, url}`. It does not normalize URLs
or include aid, revision, action or context version. A new assessment ID cannot
hide an unknown operation on the same resource. The guard reads the existing
request journal and canonical plans, not only the latest pointer, and reuses
NativeAssessments' factored saved request/membership validators. No scheduler,
CompanyWork, CompanyWorkers, WorkerQueue, resource registry or extra ledger is
involved.

Well-defined mail/calendar and other native resources are filtered before owned
assessment/source proof. Malformed or unassociable metadata holds. Only matching
resources load historical ownership and observations. Within one scan, each
matching aid/binding observation is read once; current profile, writing, facts,
files and DOM are not scanned. The focused six-record fixture measures seven
status reads and seven plan reads (including the matching membership re-read),
one owned proof and one observation read for one matching native request, three
unrelated native resources and two mail requests. This is a linear metadata
inventory, not an indexed or constant-time claim. Canonical plan reads include
their embedded source snapshots and digest checks; unrelated resources cause no
additional owned assessment/source or material reload. It runs at mutation admission,
native cancellation/request issuance and native fill outcome publication, not
on every native read. New guard reads use the shared scoped `RegularReader`.

Native routing and subsequent metadata reopens use that decoder too. The existing
`plan(plan_id, *, reader=None)` and `status(request_id, *, reader=None)` methods
keep the same parser and validators. Omitting the argument preserves the
instance's configured reader or its ordinary default IO. Request and cancellation
decode initial metadata with the scoped reader before learning its domain. Native
plan rechecks, nonce retries, post-guard prior reads, nested source/snapshot
validation and native outcome reads continue through a scoped reader at each
actual open. Native claim/begin instantiate the same component with that reader;
their authority checks and final action semantics are unchanged. Mail/calendar
authority and execution behavior are unchanged. A completed safe scan or earlier
stat cannot protect a later reopen; there is no fallback to an unsafe native read.

An old cancelled request with saved unverified IO still blocks the exact resource,
even when its latest pointer already names another assessment. The existing
native fill freeze may record uncertainty after that old cancellation; it
preserves `cancelled_by` and the original timestamp as `cancelled_at`. It does
not rewrite the newer request or latest pointer. Mail/calendar, application and
final-action claim/begin behavior is unchanged. Known cancellation reconciliation
is a separate backend milestone; this protocol does not implement it.

## Isolated proof

`test_native_fill_mutation.py` freezes both lock order outcomes, known/unknown
ACKs, same/new assessment IDs, literal resource history, partial persistence,
late handles, malformed/FIFO records, multi-command use of the existing core
writer, and the inventory read counts. The fixtures emulate process responses
and typed browser readback; these tests launch no Chrome and prove no real
service or employer behavior.

`test_native_fill_read_boundaries.py` checks initial routing, repeated plans,
idempotent nonce reads, post-guard prior replacement, nested native source reads,
cancellation and native outcome/claim/begin metadata. Its bounded forks replace
the actual next-open target with a FIFO, including replacement after a successful
regular stat. Regular reads and normal retry/cancel outcomes remain controls.

The original two-case ACK probe calls the private `_write` method directly. Its
original file is preserved. An explicitly adapted copy adds only
`request_id=request['id']` from its actual fixture request. Both malformed and
`ok:false` cases must still apply one emulated field write, raise the core parser
error and retain uncertainty. A missing private argument or zero-effect refusal
is not counted as that probe passing. The existing mutation fixture's private
call receives the same exact request ID; no parser or runner assertion changes.
