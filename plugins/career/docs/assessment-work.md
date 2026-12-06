# Company-owned native assessment work

`work_request_store.route_native_request(root, raw_request_id)` reads an existing
person-issued Followups request, its canonical native plan, source and explicit
binding. It returns `assessment-fill:<raw-id>` or `assessment-submit:<raw-id>`
from the actual plan action. It does not issue or consume a request. Call
`work_requests.execute(root, routed_id)` through the same entrance as application
work. Followups remains the sole assessment request authority; the execution
receipt is a projection, not another request journal.

## Historical membership and current source

`Followups.read_assessment_record(aid)` validates the immutable saved assessment
envelope and its embedded Gmail observation, including the observation's own
digest and correspondence with its full raw message. It reads no latest-cache
authority and changes no stamps. `NativeAssessments.ownership(aid)` shares the
binding validator, checking the exact saved assistance, context and source
version plus the current explicit company identity of any owned application.
`WorkRequestStore.owned` uses that exact request/plan/binding membership view.

These methods report historical identity only. Label/history changes, or even
a changed message body, do not rewrite the saved source or its company. Existing
`read_assessment_source`, `NativeAssessments.read`, `_native`, selection, new
engine work and final authority still require the current cached source. Native
`CompanyWork.dispatch` checks current selection before dispatch. The broker also
supplies the trusted `CompanyWorkers.validate_live_scope(scope)` callback, which
checks exact current selection again after durable dispatch publication and
immediately before a new Ask. Historical
membership supplies no new-work permission, source normalization, rebind, legacy
migration or ready-state claim.

That optional callback must raise on stale permission; its return value is not
authority. Only new dispatch's final pre-transport validation invokes it. Ordinary
terminal verification and delayed-session reconciliation keep their own checks:
an actual submitted request can already be completed when its result arrives.
These are bounded validation points, not an atomic transaction with future mail
changes. A publication-time source refresh, person cancellation or superseding
request denies Ask without replay or automatic reservation release.

An actual filled attempt followed by source-cache drift still holds at ordinary
result verification, preserving its old evidence and active reservation. This
identity view does not implement native recovery or person cancellation. A
verified result completed before delayed Ask readback can still reconcile its
saved session; the transport journal already checks its persisted actor/epoch
directly rather than the current mail cache.

The company broker derives company identity, revision and Q18 adapter site from
the exact native binding. The target ID is an assessment ID, never a fabricated
posting. The existing WorkerQueue acquires admission; the broker reserves its
exact scope before Ask. The existing company actor/session, nonce journal,
verified result projection and durable admission close path apply to both types.
Transport ACK does not release capacity. Browser account/proof site are the
explicit binding choices, distinct from the Q18 adapter site.

## Engine input and coverage

`CompanyWork.engine(dispatch_id, *, assessment_answers=None, ...)` accepts this
optional value data only for assessment fill:

```json
{"version":1,"step_id":"actual-source-step","values":{"Actual field name":"Answer text"}}
```

The module entrance `company_work.run(..., operation='engine', payload=value)`
uses the same argument. Application and submit payloads refuse before browser
IO. A nonce binds the exact input digest before IO: repeat the same nonce and
input to inspect its immutable receipt, or use `receipt` without an engine input.
Changed answers require a new intentional nonce. An uncertain attempt cannot be
repeated under a new nonce. No answer data supplies selectors, JavaScript,
completion flags, expected future pages or submit authority.

The installed platform reader must expose actual current source task bytes as
`assessment_definition` with exactly these fields:

- `version: 1`, `raw` (JSON text), and `raw_sha256` of its UTF-8 bytes;
- `source_version` and the complete `step_ids` from those bytes;
- `context_digest` of the source-bound assessment context.

The recorded source context must contain the same `source_version` and
`definition_sha256`. The JSON task contains `version:1`, `source_version`,
`step_ids`, and optional `reasoning_fields` mapping actual step IDs to field-name
lists. A final button or caller answers cannot invent the task definition. The
engine binds the installed reader digest into observed definition identity.

This controller executes one explicitly declared step with existing named native
writers. More than one declared step, an observed next control, uploads and saved
file proxies hold. Empty `files` and `navigation_receipts` mean no file workflow
or multipage execution was proven. The underlying component's richer evidence
contract is not a claim that this controller implements those workflows.

Reasoning fields accept answer data without a CV quotation. Other fields need
an existing explicit label-to-profile mapping and an exact confirmed profile
value. Unknown personal facts create an existing Questions record scoped to the
assessment and hold; no posting, inferred personal fact or new Ask is created.

## Browser and final authority

`AssessmentWork` owns a real `OpenCLIBrowser`. Its closed BrowserOwner binds the
saved assessment ID, binding digest, account, proof site, exact URL and private
lease. The existing reader wrapper preserves native unknown and safety facts;
the same native writer, sign-in grants, `native_final` capability and
`submit-page.js` final DOM guard perform browser actions. No source code callback
can register another BrowserOwner. Local observation records are evidence, not
permission.

The public observation adds a separate `assessment_task` DATA object with the
source-defined step ID, definition identity and reasoning field names. It keeps
the native observation unchanged. Use that source step ID in the engine answer
payload, never the neutral reader's pathname/heading ID. Unsupported coverage
can return a sanitized task error alongside native facts. Private lease, source,
current request and credential failures still refuse the whole observation;
credentials are checked again after the task read.

Fill records actual observed current-page fields and readback through
`NativeAssessments.record_fill`. Finishing verifies the fresh actual snapshot
before projecting Followups completion and closing durable admission. A failed
projection remains held with actual evidence and reservation; ordinary duplicate
finish never retries its callback. Lost mutation acknowledgement makes the
actual Followups resource uncertain and blocks new nonce replay.

Each mutation has a durable `io.running` observation before dispatch. Raw process
output does not clear it: malformed JSON, a negative/missing envelope, or failed
writer readback retains uncertainty. Only successful return from the existing
writer, after its protocol and readback checks, permits durable `io.verified`
and clears the in-memory uncertainty flag. Engine-owned root-field eval uses the
same boundary, identified by the existing root action source. A grant or read
refusal before mutation dispatch has no mutation intent or effect.

A final requires a fresh canonical `preview_submit` and person-issued
`Followups.request` after fill. Request-aware preflight does not consume it. The
same guard claims/consumes that exact request once at actual dispatch. Completion
needs the guard's actual receipt and a fresh owned confirmation page. A filled
scope, agent prose, final-button label or `complete` boolean grants no final
authority. The component's exact resource slot continues to serialize native
fill/submit across regenerated aids and revisions.

Lease/source/request checks bound observed IO. Browser mutation and filesystem
projection are not a single atomic transaction: a crash, late source change or
lost receipt retains uncertainty/evidence rather than manufacturing rollback,
replaying an action or asserting an arbitrary overlay cannot race the DOM guard.

## Isolated evidence

`test_assessment_work.py` exercises request routing, historical read-only
ownership, answer DATA validation, exact private lease checks and existing
Questions without Chrome. `test_assessment_mutation.py` runs the actual shared
writer/parser/lease and broker paths against emulated process replies and typed
component reads; it proves mutation certainty and no replay without a DOM claim.
`test_assessment_ownership.py` covers immutable membership, tampering, current
source holds, no-Ask stale dispatch and successful delayed-session controls.
`test_assessment_dispatch.py` exercises current permission after dispatch
publication, separately from historical result and ACK validation.
`test_assessment_journey.py` uses the real queue,
company broker, Agents Ask argv/stock metadata contract, engine-owned browser,
reader, writer and final guard against a disposable TLS loopback fixture. The
synthetic task definition is actual DOM metadata; it is not employer source
capture. The test replaces only external Ask/sign-in/OpenCLI process boundaries,
uses no accounts/services and authorizes one local fixture Submit only after a
fresh exact person final request. The [public entrances](assessments-public.md)
route issued requests through that same default broker. Their native journey
also exercises separate tool invocations: fill verification and final execution
bind only the saved private assessment lease, with no replacement-tab fallback.

Run the isolated checks from the repository root (use a Python environment outside
the real Career home):

```sh
python -m pytest -q plugins/career/tools/test_assessment_work.py plugins/career/tools/test_assessment_mutation.py plugins/career/tools/test_assessment_ownership.py
CAREER_TEST_OPENCLI=/path/to/pinned/@jackwener/opencli python -m pytest -q plugins/career/tools/test_assessment_journey.py
```

The native command needs the pinned sign-in OpenCLI package and a disposable
Chrome slot. Run it serially after reserving that slot; release only after fixture
cleanup. The fixture blocks external host resolution and uses a loopback TLS page.
