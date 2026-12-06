# Assessment binding and request entrances

Native assessments use the same authenticated listeners and Followups journal as
mail followups. A binding names the actual assessment assistance ID, explicit
company identity, browser account, adapter/proof sites, HTTPS URL and source
context digest. It creates no posting record or browser permission.

The command entrance is `career.py --home WORKSPACE assessments OPERATION ID`:

| Operation | Input and effect |
| --- | --- |
| `bind` | `--input-file binding.json`, containing the exact binding object from [assessment-native.md](assessment-native.md); stores local target data |
| `read` | Read the validated immutable binding |
| `fill` | Read the stored fill evidence |
| `snapshot` | Validate current local facts and saved file evidence without browser execution |
| `preview-fill` | Store a canonical source/target-bound fill plan |
| `preview-submit` | Store a canonical final plan containing the captured answers, steps, files and context |
| `request-fill` | `--request-nonce PERSON_ACTION_NONCE`; show the fill plan and require personal terminal `yes` |
| `request-submit` | `--request-nonce PERSON_ACTION_NONCE`; show the final plan and require a fresh personal terminal `yes` |

`followups record-assessment --input-file source.json` records local source data
with `{observation,request,context}`. It starts no model and needs no initial
profile. Recording a source or binding is preparation, not a native fill request.
The initial fill request is confirmed once, after its actual binding is shown.
Both request commands invoke the existing `Followups.request` with the canonical
plan digest; they do not issue another kind of authority. Their JSON result holds
`request` and its opaque `work_request_id`, prefixed `assessment-fill:` or
`assessment-submit:`. Internal Followups IDs remain unchanged. Reusing the same
person nonce returns that exact original request.

For either listener, authenticated HTTP routes are:

- `POST /followups/record-assessment` with `{observation,request,context}`.
- `GET /assessments/ID`, `GET /assessments/ID/fill` and
  `GET /assessments/ID/snapshot` for local inspection.
- `POST /assessments/ID/bind` with `{binding: EXACT_BINDING}`.
- `POST /assessments/ID/preview-fill` or `/preview-submit` with `{}`.
- Existing `POST /followups/request` with
  `{plan_id,displayed_digest,request_nonce}` issues the person's exact request.

Web uses `/web/api` and native phone uses `/api`. The original mount supplies the
caller identity; contradictory JSON `by` values refuse. Authentication precedes
body parsing and owner construction. Preview and GET do not launch a browser,
model, queue, mail service or native action. Unknown input fields, caller rows and
`complete` flags are refused.

Execute an issued request with `career.py --home WORKSPACE followups execute
RAW_REQUEST_ID` or authenticated `POST /followups/requests/RAW_REQUEST_ID/execute`
with `{}`. Both use the same closed router. Native fill/final requests go through
the company queue, durable admission and persistent company agent. Mail and
calendar retain their Followups executor. The ledger component alone refuses
native execution; it cannot fall through to Google.

The agent uses `company-work ... --operation observe` to read native page facts.
For assessments, the result also supplies `assessment_task` containing the actual
source-defined `step_id`, definition identity and `reasoning_fields`. The neutral
page's pathname/heading ID is not an answer step ID. Unsupported coverage returns
only a typed `assessment_task_error`; ownership, source and credential failures
refuse the read. Task metadata grants no action or completion authority.

A final request always follows an actual captured fill and previews its exact
answers; the initial help request does not authorize final submission. Separate
tool invocations reattach the recorded assessment lease for fill verification
and final execution. A missing lease never creates a replacement tab.

`test_assessment_public_journey.py` exercises the default broker through these
CLI/HTTP entrances with a disposable source-declared one-page reasoning fixture.
Its external Ask and browser process boundaries are fixtures; the queue, owners,
reader, native writer, person request and final guard are real. This establishes
the bounded local journey, not general assessment-provider, file or multipage
support. Run native cases serially with a reserved disposable Chrome slot.
