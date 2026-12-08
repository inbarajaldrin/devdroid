# Requested answer previews from observed forms

A proposed answer preview shows concrete answers, upload bytes and consent terms
before the user taps. One tap does not need it: the tap fills and sends, and what
is sent is the filled form the reviewer passed (see "Today tap and actual
execution"). `proposals.propose` produces that preview from a
previously observed form schema and current user material. It never visits a job
site, opens a live application, runs a reviewer, grants approval, delivers a
message or submits anything. Call it only when the user or their agent requests
an answer preview. Scheduled discovery, curation, mail and reminders do not call
it.

```python
from proposals import propose

result = propose(workflow, posting_id, template_id=None)
```

The standalone requested command uses the same entrance:

```sh
python3 tools/proposals.py --home WORKSPACE POSTING_ID --template-id OBSERVED_APPLICATION_ID
```

`--template-id` is optional. The parent CLI and HTTP can expose the same Python
entrance. The producer does not create a submission request or invoke a queue.

## Observed schema and current answers

Automatic template selection requires an exact adapter, company layer and proof
site match. An explicit template ID allows the user to choose a schema across
those layers. Either way, the source must have a genuine complete
`form_fill.json`, verified rows, every observed step, original terms, and a
complete enabled final submit control. An incomplete fill, a previous proposal,
an unverified field or a missing control/terms contract cannot become a template.
No field or legal statement is inferred from another site's usual behavior.

A posting-relative step URL can be rebased from the observed posting root to the
requested posting root. Other redirects and query-dependent role identifiers
require a real preview. Labels, headings, options, comparison rules, exact choice
identities, terms and controls are retained as observed; the producer cannot
claim that another posting has the same form. A difference in the actual form
must hold execution after the tap.

The production `PlanningBrowser` holds controls in memory. `PlanningWorkflow`
redirects application artifacts into scratch storage and calls the real
`Workflow._fill_page` for profile lookup, saved answer scope, earlier approved
wording, chosen classifier and drafter, grounding, options and uploads. It does
not duplicate the filling decision engine. Current facts are resolved again;
answers and completed personal actions from the source application are discarded.
Missing facts, reserved controls, unavailable files or incomplete role choices
produce an explicit `needs_preview` result.

Core classification may learn missing meanings through its normal
`answers/labels.json` entrance. The producer does not change profile facts, saved
answers or earlier approved wording. Classification choices are part of the
resulting material digest. If profile facts, saved answers, wording, settings,
posting data or the source template change during generation, the result cannot
publish concrete approval content.

## Receipt and storage

The requested application's `plan.json` contains:

```json
{
  "version": 1,
  "id": "posting-id",
  "state": "proposed",
  "live_verified": false,
  "material_digest": "current-material-digest",
  "source_template": {
    "id": "observed-application-id",
    "fill_digest": "observed-fill-digest",
    "layer": ["adapter", "company-layer", "proof-site"],
    "explicit": false
  },
  "rows": [],
  "steps": [],
  "uploads": [],
  "approved_content": {},
  "questions": []
}
```

The arrays above are abbreviated. Real proposed content contains every exact
planned value, uploaded filename/hash and complete step/control/terms contract,
using `Workflow.approval_content`. Upload preview files preserve the exact bytes
under that application's `uploads/` directory. Planned rows carry
`verified: false`, `status: "planned"`, and `verification: "memory-only"`.
No synthetic `form_fill.json`, reviewer receipt or active browser session is
published. The planning browser's public read-back has
`identity_verified: false`; the core's field parser is used privately to validate
the previously verified schema, never to attest to a live identity. Memory
comparison is not live read-back.

A normal incomplete outcome is:

```json
{
  "state": "needs_preview",
  "approved_content": null,
  "code": "MISSING_FACT",
  "questions": [{"name":"Field name","question":"Supply or confirm the answer for this application.","reason":"No current fact or saved answer covers this field."}]
}
```

`PROPOSAL_TEMPLATE` asks for an observed form, `PROPOSAL_SCHEMA` asks for a complete
usable step/control contract, and other codes identify the dependency or material
that needs attention. These questions are returned to the caller without sending
messages or answering on the user's behalf. The caller can route them through
Questions or request a live preview. Existing fills, active applications and
attempted submissions use their actual application preview instead of this
fresh-posting producer.

A refresh invalidates the prior concrete plan before starting. Failed or
interrupted generation cannot leave old `approved_content` available for a new
tap. The previous live application and observed source are untouched.

## Today tap and actual execution

After a successful proposal, `tap_actions.preview(workflow, [posting_id])` reads
its concrete content and material digest, and Today shows it. The user's current
Today tap passes the returned `seen` token into `tap_actions.today`, which issues
the current `apply` request in one-tap mode whether or not a plan exists. The plan
grants nothing: the work-request executor, worker queue and Workflow fill the real
form, read it back and run the reviewer, and the request is then bound to that
filled and reviewed form (`CurrentRequests.bind`), not to the plan.

Before that tap, Today shows every proposed answer, the application destination,
and submission terms, including distinct terms and destinations from individual
steps. Files with an approved artifact link offer Preview, Open and Download
through the same authenticated file viewer used for application materials. The
display uses the upload's filename and optional material role, without exposing
local filesystem paths. A file without an artifact link shows that its preview
is unavailable; the client never constructs a link from its local value.
Inspecting or downloading a file creates no application request. Preparing a
missing preview and applying remain separate explicit actions.

A new question, reviewer flag, pending answer or personal step holds that
request, and any change after the review to an answer, the review or the material
refuses its submit. A plan is never evidence that a form was visited or
permission to bypass that equality check. `needs_preview` exposes no concrete
content; Today then shows no proposed answers.

## Fixture checks

```sh
python -m pytest -q plugins/career/tools/test_proposals.py
python -m pytest -q plugins/career/tools/test_today_proposals_web.py
```

Tests import the shared isolated-home guard and inject external browser/agent IO.
They create observed schemas by running the real Workflow, and create proposed
content only by calling this producer. The successful fixture traverses the real
Today preview/tap, CurrentRequests, work-request executor, worker queue and
Workflow. Mismatch fixtures hold without a fake click. No actual account, job
site, service, phone, mail or coordinator transport is used.
The web fixtures exercise the shipped client and real HTTP routes. They check
token refusal, authenticated preview bytes, and a real download into a temporary
directory before the separate Today tap receives its 202 request receipt.
