# Public followup commands and routes

All operations use `Followups` from `tools/followups.py`. The application
`CurrentRequests` ledger is separate. The [module contract](followups.md) describes
source versions, exact MIME/attachments, immutable previews, configurable roles,
calendar preferences, uncertain outcomes and assessment tool handoffs.

## CLI

Use the installed `tools/career.py --home WORKSPACE followups OPERATION`.

| Operation | Arguments |
| --- | --- |
| `read` | `--input-file` with `{account,message_id}`: explicitly fetch one complete message |
| `record` | `--input-file` with `{account,message}`: record an explicitly supplied full Gmail record |
| `draft` | `--input-file` with `{observation,instructions}` |
| `preview-reply` | `--input-file` with `{observation,sender,recipients,subject,content,attachments?}` |
| `preview-calendar` | `--input-file` with `{observation,account,calendar_id,event,send_updates}` |
| `plan` | exact plan ID |
| `request` | plan ID, `--digest DISPLAYED_DIGEST`, `--request-nonce PERSON_ACTION_NONCE` |
| `execute` | exact previously issued request ID |
| `status` | exact request ID |
| `cancel` | exact pending request ID |
| `create-calendar` | exact plan ID; only the current recorded private-calendar preference can authorize automatic creation |
| `assessment` | `--input-file` with `{observation,request,context}` |
| `assessment-request` | exact assessment assistance request ID |
| `offer-reply` | `--input-file` with `{observation,posting_id,sender,recipients,subject,draft,attachments?}`: the agent's draft becomes a Questions item |
| `offer-calendar` | `--input-file` with `{plan_id,posting_id}`: ask to add a previewed event, as the calendar choice allows |
| `offer-assessment` | `--input-file` with `{observation,posting_id,context}`: offered only when the person allowed the agent to take assessments |

`recipients` explicitly contains the `to`, `cc` and `bcc` lists. `observation` is the
complete returned record, including its source version. The input files supply
data, not `by` authority. Unknown arguments refuse. Mail reads and models run only
when explicitly requested through their corresponding operation.

`request`, `cancel` and `assessment` show the exact selected data and require the
person to type `yes` in a terminal. A flag or JSON `by` field cannot replace this
confirmation. `request` creates a pending request and does not execute it. An
agent may subsequently execute only that exact issued ID. The same nonce returns
the same request receipt; an uncertain/dispatching target cannot be retried by
inventing a new nonce. A distinct person action may resend confirmed content.

## Authenticated HTTP

The same routes are available under `/web/api` and `/api` on both API listeners.
The existing bearer authentication runs before reading followup bodies, records,
models or services. Bare API routes on the native listener retain its existing
behavior; the public proxy listener accepts only its configured prefixes.

| Method | Path after the prefix | Input |
| --- | --- | --- |
| GET | `/followups/plans/PLAN_ID` | Stored immutable preview |
| GET | `/followups/requests/REQUEST_ID` | Stored action receipt |
| GET | `/followups/assessments/REQUEST_ID` | Validated assessment handoff record |
| POST | `/followups/read` | `{account,message_id}` |
| POST | `/followups/record` | `{account,message}` |
| POST | `/followups/draft` | `{observation,instructions}` |
| POST | `/followups/preview-reply` | Same reply input as CLI |
| POST | `/followups/preview-calendar` | Same calendar input as CLI |
| POST | `/followups/request` | `{plan_id,displayed_digest,request_nonce}` |
| POST | `/followups/requests/REQUEST_ID/execute` | `{}` |
| POST | `/followups/requests/REQUEST_ID/cancel` | `{}` |
| POST | `/followups/create-calendar` | `{plan_id}` |
| POST | `/followups/assessment` | `{observation,request,context}` |

GET never fetches mail, runs a model or dispatches an action. Preview POSTs never
execute. The person origin is recorded from the original mount before path
normalization: `/web/api` means `web`; `/api` or a native bare route means `phone`.
If a body supplies `by`, it must match that origin. `agent`, `terminal-person` and
contradictory labels refuse. This uses the existing authenticated client boundary;
it does not claim cryptographic proof of an OS person behind a shared bearer.

Create a fresh `request_nonce` only for an actual person action. HTTP transport
retries reuse it and inspect the returned request state. An already completed
receipt needs no execute call. Refusals return HTTP 409 with a typed code; malformed
arguments return 400. Authentication failures return 401 before operation dispatch.

## Private calendar configuration

Use the existing onboarding mail answer and configuration transaction, never a
followup preview argument or a direct calendar settings writer:

```json
{"preferences":{"enabled":false,"followups":{"calendar":{
  "mode":"create","account":"chosen-login","calendar_id":"chosen-calendar","private":true
}}}}
```

Submit that answer at its displayed onboarding revision. Preview
`GET /web/api/onboarding/proposal?revision=REVISION&step=mail` (or `/api` for the
phone); the CLI uses `onboarding proposal --revision REVISION --steps mail`.
The proposal records the actual surface and stable reviewed revision time in the
exact settings bytes. Apply it through existing `onboarding configure` with the
same revision, selected mail step and proposal digest. Another device needs a
fresh proposal for its own surface. Client input cannot supply `by` or
`confirmed_at` inside the calendar choice. No operation starts a service.

An absent choice offers calendar entries. A current recorded `create` preference
can authorize the explicit `create-calendar` operation for an ordinary private
event without attendees or notifications. Extended/public events and invitations
remain available through an exact current person request. The automatic operation
remains idempotent; previewing or polling does not invoke it.

## Assessment handoff and fixture proof

Assessment assistance requires an explicit person request and uses the chosen
worker role. Authentication, password/code and CAPTCHA boundaries hold. The public
response exposes the source/request-bound tool handoff for the parent guarded
browser broker; these routes do not implement that broker or authorize a final
external answer submission.

`test_followups_public.py` exercises both real HTTP listeners and actual CLI
subprocesses, including TTY confirmation. Production `Agents` and `RoleCatalog`
select the configured model, effort, count and merged role. The actual public
sign-in Google CLI validates fixture holder/contract receipts; only its SSH holder
and model command are fake. Tests use disposable records, not real accounts,
OAuth capabilities, mail, calendars, services or browsers.
