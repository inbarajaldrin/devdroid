# Owned company observation and local adapter learning

A full company agent can observe an unsupported form, preview and publish local
source/notes, inspect the actual publication, and intentionally try the guarded
engine again. Learning does not mark an application complete, clear a question,
register a browser command, install a dependency, grant a browser action or
submit. Existing engine/finish receipt and nonce rules still apply.

## Entrances

The same owned assignment tool exposes observation and learning:

```sh
python career.py --home WORKSPACE company-work DISPATCH_ID --operation observe
python career.py --home WORKSPACE company-work DISPATCH_ID --operation learning-preview --input-file edit.json
python career.py --home WORKSPACE company-work DISPATCH_ID --operation learning-publish --input-file plan.json
python career.py --home WORKSPACE company-work DISPATCH_ID --operation learning-inspect --input-file plan.json
```

`edit.json` contains exactly `layer`, `edit` and `expected_revision`, as in the
Python call below. Save the returned complete plan as `plan.json` for publication
or inspection. There is no caller-supplied site, browser context or grant.
Observation accepts no input file. Only completion accepts `--result-file`.

```python
observed = broker.observe(dispatch_id)  # {scope, observation: unchanged native page}
plan = broker.learning_preview(dispatch_id, layer, edit, expected_revision=revision)
receipt = broker.learning_publish(dispatch_id, plan)
status = broker.learning_inspect(dispatch_id, plan)
```

`CompanyWork.observe`, preview and publish require the exact active company scope,
active durable reservation, current request selection/action and application
context. They share the engine-attempt gate, so they cannot overlap an engine
attempt or assignment finish. They never consume an engine nonce or synthesize
an engine result. Inactive and transport-uncertain assignments refuse new work.

The adapter root comes from the owned `SiteAdapters` instance; site and layer
keys come from current company/application metadata. Neither root nor namespace
is a caller routing parameter. Explicit `platform` learning is allowed. A company
layer must be exactly `companies/<configured adapter_company>` and an application
layer exactly `applications/<record adapter_application>`. Missing keys are not
created from company names, URLs or hostnames. Browser command domains must match
the current owned HTTPS origin's hostname. Runtime grants remain checked by the
existing writers and final engine when a browser operation is actually used.
`registration_needs` is proposed metadata, including after successful publication.

Published notes and commands are read back automatically: the next assignment
for any application using that adapter carries the adapter's folder, command
help and layer notes in its message ([company workers](company-workers.md)),
and the engine reads the same layers through `SiteAdapters.describe`.

## Native observation

`Workflow.observe(pid)` factors the same active application identity check used
by normal `active`. `OpenCLIBrowser.observe(handle=None)` attaches/proves the
owned private lease independently of the normal strict reader. Normal bind still
calls normal strict read; `_safe`, readers, writers and final submission guards
are unchanged. The observation path cannot use an account-assets tab, pending
reservation, guest context, another posting's private lease or another origin.

Observation uses the exact shared `native_reader_source()(false,{})`; no file
hashing, site reader, choice inspection or browser action runs. It brackets that
read with `dismiss_controls.observer_source()` using `:not(*)` surface/control
selectors. The shared observer's `fields` carry type/name/context/options and
credential evidence without input values. The shared `credential_control`
classifier checks both probes and native fields; actual password/OTP controls
and native challenge/sign-out evidence refuse before returning the observation.
No authentication regex or DOM helper is copied into this path.

Unknowns, unreadability, blocking facts, values of ordinary observed fields and
all other native page data are returned unchanged. A blocker does not become
safe or disappear because an agent can now inspect it. Configurable human-only
policy is preserved as data. Existing Questions/Q6, current requests, approvals
and grants are not resolved or rewritten by observation or local publication.

The owned browser's `_lease_view` is reused for before/after IO capture checks.
The workflow's active identity and private lease are checked against the owned
posting/account/proof-site/origin. The actual native URL is checked before and
after observation; no arbitrary navigation fallback is used. These are bounded
observations, not a promise to detect every transient overlay or adversarial DOM
change between checks. A later engine/browser write must still pass its normal
fresh guards.

## Captured local publication

Preview uses the existing `adapter_learning.preview` API and persists the exact
plan, scope, target metadata, private lease, application identity and observed URL
under `.private/company-work/<dispatch_id>/learning/<plan_digest>.json`. It does
not execute candidate source or change the installed generation. The caller must
supply the same expected source revision used by the adapter API.

Publish requires the exact saved plan and uses the existing
`adapter_learning.publish(..., context=opaque, execute=callback)`. The opaque
object is created by this invocation; a caller cannot supply a grant, boolean or
another context. The callback checks active scope/reservation/current selection,
target metadata and private capture before native IO, rechecks fresh owned
observation, and then commits. Adapter CAS and its site publication lock serialize
source selection even when Q18 permits more than one worker on that site.

The actual publication receipt is persisted immediately after commit, before
post-IO capture checks. If ownership drifts afterward, the method refuses with
`COMPANY_LEARNING_UNCERTAIN` and retains that actual receipt in the private
outcome record. It does not claim the browser and filesystem changed atomically,
roll back a successful generation, clear an old approval or retry a commit.
A recorded publication outcome requires inspection on subsequent calls.

`learning_inspect` uses the exact saved plan and `workers.receipt`, including
uncertain or closed assignments. It verifies the current owned company ID and
original request membership/action, and the owned adapter root. It performs only
local `adapter_learning.inspect` and private outcome reads: no native IO, fresh
observation, publication, grant or engine attempt. Its `publication` field retains
actual committed/uncertain outcome evidence; the adapter's `selected` and receipt
fields report the actual current source selection.

Company identity revisions bind only the stable company key, name and optional
`company.identity_revision`. Different ATS sites, login proofs and layer sources
are action/metadata checks, not different company agent identities. Each scope
still has its exact site; Workflow enforces active account/proof-site/origin,
settings remain in execution preference digests, and CurrentRequests apply/submit
checks still hash full company/source material. Learning cannot bypass them.

## Proof and limits

`test_company_learning.py` uses actual CompanyWork/Workflow, durable queue
admission, named Agents argv/receipts, pinned public OpenCLI discovery, adapter CAS
publication and disposable loopback-only native Chrome fixtures. It checks exact
unknown/blocker preservation, zero DOM mutation/input/click/submit, credential
sentinel refusal, current scope/reservation/layer/origin/private-capture guards,
public source/notes effects, metadata-only registration proposals and historical
inspection with native IO disabled. A late post-commit private-origin drift keeps
the actual selected source and receipt for inspection.

The thin learning fixture publishes a real public detail command and notes. A
new explicit engine nonce still holds the unsupported native widget in the same
owned context with one Ask launch and zero Submit. That proves local learning
and continued guarded work; it does not claim a complete new widget writer or an
arbitrary unknown-helper staging/publication workflow. Existing strict browser
and dismissal tests remain relevant to future browser actions.
