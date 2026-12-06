# Owned native button learning journey

`test_company_button_learning.py` exercises one bounded unread widget through
the real company-work CLI: native observation, local reader/notes publication,
an intentional new engine nonce, actual filled readback and a comparison-only
dry run of the shared native final guard. The full company agent retains one
named Ask session, one exact scope, one owned browser context and its active
durable admission reservation throughout.

## Source and contract

The fixture preserves the synthetic bare native button case from
`test_native_application_forms.py::test_unread_native_and_custom_questions_refuse`:
one visible sponsorship question, two native `type=button` Yes/No answers with
`aria-pressed`, and no checkbox proxy. The public recorded Ashby excerpt provides
structural support for the pressed-button anatomy but includes a hidden proxy.
The bare case is not a new captured employer DOM. Its stable IDs, event handlers
and counters are local test instrumentation. It is not produced by deleting the
proxy from an already supported captured form. No helper is retired and no live
employer acceptance is implied.

The core reader requires the checkbox proxy for its automatic button-answer
discovery, so it initially reports both bare buttons as unknown/unreadable.
The learned fixture reader represents only this exact light-DOM group:

```json
{
  "name": "Do you require sponsorship?",
  "selector": "#sponsorship",
  "form": "#application",
  "type": "radio",
  "required": false,
  "options": ["Yes", "No"],
  "option_selectors": {"Yes": "#sponsorship-yes", "No": "#sponsorship-no"},
  "write": {"command": "choose-option", "option": true},
  "compare": {"mode": "exact"}
}
```

The value is read from the actual native pressed states: none is empty, exactly
one is that button's label, and multiple/invalid states preserve the native hold.
Requiredness remains false because the bare fixture provides no required marker.
The fictional person's No answer is explicitly saved before dispatch; the reader
does not supply an answer or infer a person's employment facts.

The reader checks exact group/form membership, prompt, button labels/types,
unique light-DOM selectors, current native unknown identities and availability.
It accounts for only those two selectors in `handled_selectors`, naming the
actual emitted field. It removes only their explained unreadable reasons.
The existing wrapper preserves every unhandled native unknown, omitted field,
native safety fact, error, blocker and submission term. Extra unknown widgets,
password controls, ambiguity and label/selector drift remain holds. This is not
a generic custom-widget protocol or support for a bare ARIA slider.

## Observable effects

The fixture uses actual CompanyWorkers/Agents, WorkerQueue durable admission,
CompanyWork/Workflow and the stock browser parser/CDP backend. Named Ask
acceptance and sign-in proof replies are synthetic external boundaries. The
fixture's configured workflow classifier/reviewer returns confirmed local data;
no provider agent, real account or recruiter action runs.

1. The original engine nonce writes an actual `FORM_UNREADABLE` held receipt and
   a technical Questions/Q6 stop. The fixture does not call that completion.
2. `career.main` routes `company-work --operation observe` to the actual owned
   observation method. Its native inventory matches the neutral reader exactly.
3. CLI learning-preview/publish/inspect installs only a digest-bound reader and
   notes in the exact configured application layer. The installed generation is
   selected through SiteAdapters. Existing command descriptors remain in place.
   Observation/publication cause zero DOM mutation, input, click or Submit and
   preserve the original Questions/Q6, request and private lease. Publication
   neither clears a question nor grants a browser operation.
4. Reusing the original nonce returns its original held receipt. A new intentional
   nonce goes through the guarded engine and actually fills the form. The existing
   choose-option writer performs one native answer-button click; ordinary engine
   readback verifies No. Fill/review coverage is complete, actual stored materials
   verify, the source/material digest is current, and CurrentRequests.snapshot
   matches the actual engine receipt. The parent actual-receipt verifier accepts
   the latest nonce. Any technical-question resolution belongs to the normal
   complete engine fill, not to local code/notes publication.
5. The exact saved final-step rows and page contract enter the existing
   `preflight_submit(..., context=None)`. The shared native guard independently
   checks live button labels/pressed states and returns `career_preflight` before
   its Submit click branch. No Submit event, HTTP post, submit intent or request
   claim occurs. Scope, session, browser identity and active reservation persist.

The test hashes the native writer/guard sources before and after publication;
the publication does not edit those files. It adds no arbitrary JS write action,
new writer, SourceActionPlan, registration, installation or final guard.

## Proof boundary

The current request remains a pending **fill** selection. The fresh snapshot and
material checks prove the rebuilt fill; they do not make it a submission request.
The test explicitly expects CurrentRequests.validate to reject that fill request
as submission authority. The context-free dry run is native comparison only;
it does not claim request-aware approval, a successful Workflow submission gate,
or permission to send an application. No fresh submit request is issued by this
journey. A separately authorized request-aware preflight would need its own
person review/current-request proof and must not be described as this same fill
scope.

Negative cases preserve an unrelated unknown slider, password privacy and a
blocking notice, and refuse ambiguous pressed states or changed labels/selectors
without further writes. The final-guard cases change the selected native answer
before preflight and after the reader has already computed its final snapshot.
Both refuse without Submit. The latter reuses the existing late-reader mutation
test seam; it does not add a production write protocol. These are bounded local
observations, not a claim to detect arbitrary transient overlays or complete all
unknown widgets.

## Run

Use the declared development requirements and a pinned OpenCLI test dependency
with its Commander dependency. For an offline run, supply an existing disposable
test package so the test dependency resolver needs no npm download:

```sh
CAREER_TEST_OPENCLI=/path/to/pinned/opencli \
  python -m pytest -q plugins/career/tools/test_company_button_learning.py
```

The reader-only preview case can run without launching Chrome:

```sh
CAREER_TEST_OPENCLI=/path/to/pinned/opencli \
  python -m pytest -q plugins/career/tools/test_company_button_learning.py \
  -k reader_only_preview
```

Coordinate one serial Chrome reservation before the remaining native cases. The
existing reader fixture uses a disposable headless profile, TLS loopback pages,
mock keychain/basic password store, and blocked external browser networking; its
teardown terminates Chrome and closes the local server. The fixture's Submit
counter and HTTP post list must stay zero. No original Career harness source is
executed or cataloged.
