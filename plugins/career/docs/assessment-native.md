# Native assessment state and final capability

`assessment_native.NativeAssessments(root, browser=None)` owns typed assessment
bindings and captured evidence. Final authority stays in the existing Followups
plans, requests, latest-target index, person nonce and uncertain journal. There
are no assessment posting files or second current-request ledger.

This is a component/state interface. The parent owns BrowserOwner routing,
CompanyWork/request-store adapters, Q18 admission and public commands. Native
browser assessment execution is not established by these component fixtures.

## Source and binding

`Followups.record_assessment(observation, request=..., by=..., context=...)`
records the explicit personal request without starting a model or requiring an
initial profile. Its `version:1, kind:'native-assessment-assistance'` identifies
the native source record. `Followups.assessment()` retains the legacy
`assessment-assistance` kind and its facts fingerprint for offline assistance.
`assessment_request(id)` reads both under their respective rules; the shared
`read_assessment_source(id)` checks person/source/version/digest without freezing
initial facts for native fill.

`bind(source_id, binding, by=...)` stores this exact explicit choice:

```json
{
  "version": 1,
  "company_key": "explicit-company-key",
  "company_name": "Explicit Company",
  "company_revision": "explicit-identity-revision",
  "account": "chosen-browser-login",
  "adapter_site": "assessment-provider",
  "proof_site": "chosen-sign-in-site",
  "url": "https://assessment.example.invalid/task",
  "context_digest": "SHA256_OF_SOURCE_ASSESSMENT_CONTEXT"
}
```

The assessment ID is the source's actual local 32-character assessment ID. An
optional `owned_application_id` must reference a real existing record and match
its company identity/name/revision. No record is fabricated. Company identity,
browser account and assessment provider are never inferred from a mail hostname.
Identical binds are idempotent; a different binding for that source refuses.

The initial personal action may combine bind, `preview_fill(id)` and the existing
`Followups.request(plan_id, by=..., displayed_digest=..., request_nonce=...)`.
No additional approval is required simply to fill an explicitly requested
assessment. The native plan actions are `fill-assessment` and `submit-assessment`.
Facts may change while the fill request is pending: answering Questions and
refilling does not invalidate the original source/target-bound fill authority.

## State API

| Method | Behavior |
| --- | --- |
| `read(id)` | Validate immutable binding and current requested source |
| `fill(id)` | Read the saved native evidence |
| `record_fill(id, fill_request_id)` | Capture engine-owned observed evidence; no caller rows or complete flag |
| `snapshot(id)` | Validate saved evidence, current facts fingerprint and exact file bytes |
| `preview_fill(id)` / `preview_submit(id)` | Persist an immutable plan in Followups; no dispatch |
| `pending(raw_request_id, id, action='fill'|'submit', state='pending'|'claimed')` | Validate current selection, target, source and applicable snapshot |
| `claim(raw_request_id, id, browser_lease=...)` | Freeze execution evidence and intent in that same Followups request |
| `begin_action(raw_request_id, id, browser_lease=...)` | Revalidate and consume exactly once before native dispatch |
| `finalize(raw_request_id, id, state=..., receipt=...)` | Persist verified completion, a hold or uncertainty in that same journal |

`assessment-fill:<raw32>` and `assessment-submit:<raw32>` are parent request-store
routing IDs only. Internal Followups IDs and native context IDs remain raw 32
characters. The sidecar's opaque `application_id` can name this real assessment
target; it does not imply a file under `data/postings`.

Final submit always needs a fresh personal request after the actual answers,
context, terms, files, coverage and browser have been previewed. A request to help
or a standing browser grant cannot substitute. Reasoning answers do not require
CV quotations. Current facts are bound at fill capture/final snapshot, not frozen
at the initial request. The display must exactly match the canonical binding and
saved answers, steps, context and files; lower-level plan data cannot substitute
a different preview. Changed final evidence holds. Native plans cannot enter
the Google executor: `Followups.execute` returns
`ASSESSMENT_NATIVE_EXECUTOR_REQUIRED` for either native action.

## Parent BrowserOwner interface

The browser is an engine-owned `OpenCLIBrowser`, not a callback from JSON. Its
persisted private state must exactly match its current state, with
`purpose='assessment'`, assessment ID, binding digest and ordinary
handle/tab/account/site/context/origin. `site` is the proof-site; `origin` is the
bound URL. Posting IDs, guest leases and other purposes refuse.

`browser.assessment_evidence()` returns:

```text
version: 1
assessment_id, binding_digest, context_digest
definition: {source_version, step_ids}
steps: [actual observed native page contracts]
current_page: actual current core page
files: [{step_id, field, path, name, sha256}]
navigation_receipts: [{from_step, to_step, browser, observed:true, control}]
```

The definition must be actual observed/source-bound metadata. Its step IDs cannot
be invented to certify completeness. A genuine single-page contract works;
multiple pages need the owned observed chain and matching explicit non-submitting
controls. `record_fill` compares a fresh browser read, derives rows/options/control,
and requires exact coverage. Unknowns, credentials/challenges, missing required
answers and unverified files hold. Native file bytes are captured and rechecked;
stored-file proxies require a further supported owned contract and currently hold.
Observed provider errors on any step or current page refuse with `FORM_ERRORS`;
they are never cleared to certify completion. Saved snapshots are also checked,
and a browser-bound snapshot/preview checks the owner's current evidence for
errors even when the earlier saved fill was valid.

For a completed fill, the receipt is exactly
`{assessment_id, snapshot_digest, browser}`. For a completed final, the evidence
must also expose `final_request_id` and the actual `final_receipt` returned by the
shared guard. The receipt must match this consumed request and owned lease;
fresh native confirmation on the bound origin is required. Model completion
prose or a caller `done` flag is insufficient. Lost/uncertain outcomes retain the
consumed record and cannot be retried with a new nonce.

Both native actions share one request slot for the exact explicit resource
`{company_key, account, adapter_site, proof_site, url}`. The literal URL is not
normalized or treated as an alias of another URL. A new assistance ID, company
revision, context version, answer set or action cannot release a dispatching or
uncertain resource. Each request still names its full immutable assessment ID,
binding and action. A pending selection can be superseded; cancelled requests and
confirmed completion permit a fresh personal action, including final submission
after a completed fill. Cross-URL aliases require provider-owned identity and
are outside this slot contract. Mail and calendar request slots are unchanged.

## One final guard

`native_final.validate_final_context` is the single closed structural validator
shared by SiteAdapters and the native resolver. Assessment context is exactly
`{kind:'assessment', assessment_id, current_request_id, binding_digest,
snapshot_digest, browser}`. Shape validation grants no authority.
`AssessmentFinalCapability` implements the existing four methods and validates
the real Followups record, current native evidence, frozen execution and one-time
consumption. It uses the same `submit-page.js` guard. No DOM script, authorizer
registration, arbitrary JavaScript action or parallel final guard is added.

`test_assessment_native.py` uses a typed engine evidence fixture with disposable
state. It verifies the lifecycle and refusals, not real provider execution or a
complete native assessment journey.
