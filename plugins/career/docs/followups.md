# Mail followups and requested assessments

`tools/followups.py` supplies the Q20 data and action entrance. Callers authenticate
the person before using `by='phone'|'web'|'terminal-person'`. The module does not
add routes or schedule final actions; the CLI, HTTP and guarded browser tool broker
call this entrance. Application `CurrentRequests` remains application-specific.

```python
followups = Followups(root)
source = followups.read_message(account, message_id)
drafts = followups.draft_reply(source, instructions="Reply with my availability")
plan = followups.preview_reply(
    source, sender="avery@example.invalid",
    recipients={"to": ["recruiter@example.invalid"], "cc": [], "bcc": []},
    subject="Re: Availability", content=selected_text, attachments=["reply.pdf"])
# Display the complete plan['display'] and obtain the person's current request.
request = followups.request(plan['id'], by='phone', displayed_digest=plan['digest'],
                            request_nonce=person_action_nonce)
result = followups.execute(request['id'])
```

An existing full Gmail record can enter through `record_message(account, record)`.
This is an observation, never authority. Polling's metadata-only event cannot stand
in for the message body. Full messages retain untrusted text, message/thread IDs,
headers and a content version. Supported text bodies are UTF-8 plain text or HTML;
other encodings need an explicit complete read before drafting. Missing body or
Message-ID evidence holds instead of inventing reply content or threading.

Drafting runs `Orchestrator.run_role('drafter', ...)` using actual
`Workflow.profile()`, confirmed material, saved answers, approved/submitted earlier
answers and writing instructions. It does not require a global resume file. The
selected role's count, disabled state, merged target, model, effort and prompt are
the existing role catalog's choices. All candidate results return to the caller;
drafting never chooses recipients, creates a current request or sends a message.
The agent receives evidence and unknown-question instructions; a draft is not a
factual certification or an approval. The caller displays the selected text.

The reply preview fixes the explicit sender, all To/Cc/Bcc recipients, subject,
body, observed thread, In-Reply-To and References, exact MIME bytes and attachment
hashes. Attachments are explicit files within the workspace; their bytes enter the
MIME snapshot and must still match before dispatch. Multipart boundaries are
deterministic for the same content. Neither a standing grant nor incoming mail
can create the person's current send request.

## Calendar preferences

`preview_calendar(source, account=..., calendar_id=..., event=..., send_updates=...)`
preserves the exact Google event JSON, including timezone, attendees and reminders.
`send_updates` is explicitly `none`, `all` or `externalOnly`; it is never guessed.
An absent choice means offer. The server-owned settings are:

```json
{
  "followups": {
    "calendar": {
      "mode": "create",
      "account": "chosen-login",
      "calendar_id": "chosen-private-calendar",
      "private": true,
      "by": "phone",
      "confirmed_at": "2026-12-05T12:00:00Z"
    }
  }
}
```

The modes are `offer`, `create` and `off`. `create_calendar(plan_id)` honors a
current persisted `create` choice with person provenance for that exact private
calendar/account, no attendees and `send_updates='none'`. It checks the preference
version again at dispatch and uses the same once-only journal. No extra tap is
required for this chosen automatic behavior. An untrusted preference argument is
not accepted. Offer/off, missing provenance, a changed account/calendar,
attendees or notifications cannot use automatic creation. A person can still
request the exact displayed event through `request`/`execute`, including explicitly
named invitations and notifications.

Automatic creation also stays within an ordinary private calendar entry: summary,
description, location, start/end, private/confidential visibility, default event
type, confirmed/tentative status, availability, color and personal reminders.
Omitted visibility uses the chosen private calendar's default. Explicit public or
default visibility, special event types, automatic decline/Chat policies,
conferencing, recurrence, shared metadata and other extensions need a current
request. The module holds the automatic action and preserves the original JSON;
it does not rewrite it to private or prohibit an explicitly requested extension.
Google's [Events discovery schema](https://www.googleapis.com/discovery/v1/apis/calendar/v3/rest)
(revision `20261202`, read 2026-12-05) defines `default` as the ordinary event type,
special focus/out-of-office properties with decline policies, event visibility and
personal reminder shapes. Extended provider acceptance remains Google's decision.

## Dispatch and recovery

Private plans, observations, current requests and receipts live under
`.private/followups/`. Plans are content-addressed and independently checked before
use. Requests bind source version, facts version, immutable target, displayed
content and native command. A newer person action supersedes the older pending request;
`cancel(request_id, by=...)` cancels only pending work.

`request_nonce` is mandatory: a nonempty opaque string of at most 256 characters,
with no control characters or surrounding whitespace. The authenticated caller
generates it only for an actual person action and retains it for transport retries.
Its digest determines the request ID and binds the exact person origin, target and
displayed plan digest. Repeating that nonce returns the original request receipt,
including its completed/cancelled/uncertain state, without issuing or executing a
new action. Reusing it with different content, target or origin refuses. Retrying
an older superseded nonce cannot make it current again. A pending receipt still
needs current source/material validation when executed.

Consumption is persisted under the module's file lock before crossing the service
boundary. A concurrent invocation cannot consume it twice. A timeout, lost reply,
bad receipt, wrong thread or missing provider ID becomes `uncertain`; process death
can leave `dispatching`. Both prohibit replay and another plan from concealing
the uncertain target. Inspect the affected service's history before recovery.
There is no automatic resend or reconciliation endpoint. A completed source/event
is not created automatically again. After a confirmed completion, a distinct fresh
person action and nonce may request even the identical reply or event. Each current
request is consumed once; there is no immutable ban on repeating content. A new
nonce cannot bypass a dispatching or uncertain target. Automatic calendar creation
remains idempotent for the source/event and does not use person-action nonces.

The public dependency entrance is the installed `scripts/sign-in.mjs`:

```text
google read ACCOUNT --service gmail -- users messages get --params JSON
google call ACCOUNT --service gmail -- users messages send --params JSON --json JSON
google call ACCOUNT --service calendar -- events insert --params JSON --json JSON
```

Gmail JSON contains `raw` (the frozen RFC822 bytes, base64url) and `threadId`;
params contain `userId='me'`. Calendar params contain the exact `calendarId` and
`sendUpdates`, and the body is the previewed event. The actual sign-in wrapper
validates the account, scopes and remote holder contract. Successful output is
`{ok:true,data:{trust:'untrusted',source:'google-api'|'remote-google-api',data:...}}`.
The module requires a provider ID and the matching Gmail thread, stores command
digests and selected identity receipts, and never treats output as instructions.
These are sign-in command receipts, not cryptographic signatures. No OAuth token,
password or scope is stored by this module. Exact reply content is stored privately
as the person's preview; it is not copied to generic logs or dependency receipts.

## Offers in Questions

A recorded reply reaches the person through the existing Questions item kinds
(U16/U17), grouped under the posting's company. The agent drafts; the app tap is
the current request. Module functions (CLI `followups offer-reply|offer-calendar|offer-assessment`):

| Function | Question | The person's Send |
| --- | --- | --- |
| `offer_reply(root, observation, posting_id=, sender=, recipients=, subject=, draft=)` | Text item with the draft as plain filled text, Edit / Done / Undo / Rewrite, and a "To … · subject" line | Previews the edited text and issues `request(by=<mount>)` for exactly that reply |
| `offer_calendar(root, plan_id, posting_id=)` | Choice: Add to calendar / Not now, with the event in plain words | Issues `request` for the previewed plan; Not now records nothing else |
| `offer_assessment(root, observation, posting_id=, context=)` | Choice: Let the agent take it / I will take it myself | Records `record_assessment(by=<mount>)` for the worker |

`offer_reply` previews once to prove the reply threads, then stores only the
reply inputs; approval previews the person's final text again. Offering again for
the same message refreshes the open item (a redraft after Rewrite). The calendar
choice decides whether an offer appears: `off` offers nothing; `create` offers
only an event outside the automatic private scope, and `create-calendar` handles
the rest. `offer_assessment` offers nothing unless settings hold
`followups.assessments = {agent_may_take: true, by, confirmed_at}`, which only
the setup mail step writes from a personal surface.

`approve_offer` runs from the question's effect. It refuses any answer whose
source is not `web`, `phone` or `terminal-person`, so an agent answering through
the questions CLI records an error, not a request. The HTTP answer route takes the
origin from the authenticated mount, never the body. The request nonce is the
question ID plus its answer event, so a transport retry returns the same request
and a later answer is a fresh one. After approval the server sends one
`followup-reply|calendar|assessment` coordinator event (payload only, no
`current_request_id`); the coordinator executes that one request ID. A review copy
records the request, returns its paused receipt and refuses `execute` and
`create-calendar`.

Imported watcher replies (`replies[]` on harness records) and observed mail both
feed `presentation.mail_items`: newest first, a `reply` (anything beyond a receipt
or a "viewed" notice) for the posting status line, and `has_reply` (a step
forward; a rejection hint changes nothing until the person confirms it) for
Applied's Active group. Imported "reply, move to rejected?" questions
(`applies_to.gmail_reply`) log the reply on the chosen application and set the
chosen status.

## Assessments and the guarded tool broker

`assessment(source, request=..., by=..., context=...)` records the explicit user
request, source/context/facts digests and passes the handoff to the existing worker
role. It returns all role results plus `tool_handoff` with version, request ID,
request digest and source version. `assessment_request(id)` revalidates that record
for the parent broker. There is no assessment/quiz ban. Observed authentication,
password/code and CAPTCHA/challenge boundaries hold before calling the agent.

The handoff is data for guarded browser tools; it is not an account grant or a
final-answer submission request. The parent tool broker owns browser execution
and exact current-request checks for final external submissions. This module does
not execute assessment browser actions or claim that this broker is already wired.

## Fixture evidence

`test_followups.py` runs actual `Agents`/`RoleCatalog` command construction and the
actual public sign-in CLI. Only the model CLI and SSH holder boundaries are local
fixtures. The latter parses delegated arguments without executing their shell and
returns account/holder contract receipts. Tests check exact MIME/attachment bytes,
native calendar JSON, current requests, preference drift, concurrent consumption,
uncertain replies, source/material changes, and assessment handoffs. All accounts,
files and service responses are disposable. No Google account, network request,
browser, real mail or calendar is used.
