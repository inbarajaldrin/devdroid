# Company full agents (Q21/Q21a)

`company_workers.CompanyWorkers` gives each **explicit owned company key** one
persistent named full agent. All applications/roles at that company run
sequentially in that session so learning persists. A shared ATS hostname never
identifies a company. The parent supplies company identity and revision from the
owned posting. A changed company, role, model, effort, prompt, context policy or
workspace preference holds work for an explicit transition; the module never
starts a replacement session silently.

The guarded fill engine is an agent tool for known fields. The full agent handles
unknown controls and questions and supplies user OpenCLI commands and notes for
the same Q6 line and current-request final. It cannot verify its own completion
or change authority. It can use the guarded public observation and local learning
operations described in [company learning](company-learning.md). Parent
integration owns the public tools, Q6 projection, current-request final,
scheduler, UI and publication policy.

## Parent API

```python
workers = CompanyWorkers(
    root,
    validate_scope=validate_scope,
    verify_result=verify_result,
    journal=journal,
    # agents=Agents(settings, root=root),  # optional dependency injection
    # settings=settings,                 # fallback when settings.json is absent
)
receipt = workers.dispatch(application, current_request_id=request_id, action='fill')
scope = workers.scope(receipt['scope']['dispatch_id'])
# Parent executes its public guarded work entrance, then checks its actual receipt:
final = workers.record_result(scope, result)
```

`validate_scope(request_id, application_id, action)` returns the current owned
record with nonempty string `id`, `company_key`, `company_revision`, and explicit
adapter `site`. It validates actual CurrentRequests membership and action and
posting ownership. It must permit ownership validation after the guarded action
finishes; it must not reject solely because the actual request completed.
IDs are opaque and are preserved exactly. They are hashed only for local
filenames, never stripped, slugged or parsed to infer company identity.

`scope(dispatch_id)` revalidates the active scope and returns its exact saved
fields: `dispatch_id`, `current_request_id`, `application_id`, `action`,
`company_key`, `company_revision`, `site`, `selection`. Held, uncertain and closed
scopes cannot launch guarded work. `receipt(dispatch_id)` reads saved evidence
without sending input or replaying callbacks, including after a process restart.

Each assignment message also carries the site's OpenCLI adapter as read for that
application: its folder under `~/.opencli/clis/<site>/`, layer versions, command
names with their help text, and the notes of the platform, company and application
layers (capped at 24,000 characters). `CompanyWork.dispatch` reads it with
`SiteAdapters.describe` and passes it as `dispatch(..., adapter=...)`. This is how
notes and commands an earlier assignment published reach the next one, including
on a later day. A missing or unreadable adapter is reported by its code
(`ADAPTER_MISSING` and so on) so the agent can create or repair it. Assessments
get no adapter briefing.

The agent receives this argument list, with the opaque dispatch ID as **one**
final argument:

```text
[sys.executable, CODE/tools/career.py, '--home', ROOT, 'company-work', dispatch_id]
```

The parent implements `company-work`, looks up `scope(dispatch_id)`, revalidates
the real request and posting immediately before its guarded work-item action,
and records the result from the actual work receipt. Optional `tool_argv` accepts
only the identical prefix; it cannot replace it with an unguarded command.

`verify_result(scope, result)` checks actual parent-owned work evidence for that
exact scope and returns that receipt with a terminal `state`: `filled`,
`submitted`, `completed`, `held`, `cancelled`, or `uncertain`. Returning `True`, a
model's completion claim, or an unverified result does not close work. The
callback must validate receipt identity, request/action correspondence and actual
completion; the sidecar cannot independently inspect the parent's work format.
Results may carry `notes` and `opencli_commands` as untrusted suggestions. A result
with different scope fields is refused. A verified duplicate result is read
idempotently; a different duplicate is refused. Actual verified work can reconcile
an uncertain transport acknowledgement without resending input.

Actual guarded work can finish while a dispatch is still `dispatching`, before
Agents reads the transport acknowledgement. Its verified result remains final.
Late transport events still persist that dispatch's session and company binding,
including when the next role has already been admitted. They preserve the newer
active pointer and never resend the completed work or turn ACK into completion
authority.

`journal(event)` receives persisted `dispatch`, `transport`, `accepted`,
`delivery-failed` and `result` events with their exact `scope`. Transport events
contain the original named transport event; result events include the input
`result` and verified `work_receipt`. Parent projection writes notes and commands
under the **same Q6 line** and the **current-request final**, preserving request
and application attribution. An event is persisted before the callback; failed
callback delivery holds the company and is not automatically replayed. All
callbacks are synchronous and must not reenter CompanyWorkers: its journal gate
is held while callbacks validate, verify or project an event.

## Scheduling and recovery

Q18 remains the parent's `WorkerQueue` admission: default three across the
workspace, configurable count, default one per explicit adapter site shared
across companies. This module creates no second capacity pool. The parent uses
[durable company admission](company-admission.md) to retain ownership across FD
loss and to reconcile interrupted dispatches. The parent holds
workspace/site admission through the actual verified result. **A queued /ask ACK
does not release admission.** Poll `receipt(dispatch_id)` on checked receipt
changes/cancellation; no polling path may redispatch. A receipt's `verified`
field distinguishes a terminal actual work receipt from a transport hold.
Cancellation stops new admission and cooperates with active work; it cannot
synthesize completion or replay an uncertain action.

Worker `count` and `per_site`, including on a merged worker role, are admission
settings. The legacy workspace `workers` and `same_site_workers` settings are
also admission settings. Changing only these values preserves active scopes and
the persistent company session. The parent retains its captured admission policy
and applies changed limits after active owners finish; it stores that reservation
policy outside the execution capability. No sidecar capacity barrier is added.

`count: 0` pauses new admission. Already owned scopes can continue guarded work
and persist the parent's verified result while the explicit role `enabled` flag
remains true. Active lookup uses the same role validation and merged-role
resolution with count-derived disabling removed. Explicit `enabled: false`
still stops owned work, and incomplete model choices still refuse. New dispatches,
named launches and queues retain the normal `ROLE_DISABLED` refusal at zero;
resuming a positive count reuses the saved company session.

`selection.choices.editable_settings` retains the captured role limits unchanged
for each scope. New dispatches capture the new limits. Execution comparisons
exclude only those worker-role limits, and `selection.preference_digest` hashes
workspace settings after removing those worker admission fields and legacy
aliases. Other roles' counts and all other preferences still participate. The
named transport fingerprints model, app, effort, prompt and context rather than
admission limits. The original scope must still be supplied exactly to
`record_result`; scheduling changes never rewrite an active scope.

When `application_materials` exists, its contribution uses the existing
`application_materials.semantic_choices` projection. Re-extracting the same PDF
with different attempt argv or proof evidence preserves the exact active scope
and the company session for the next role. Source, mode, scope, instructions,
recipe, toolchain and extraction input choices still participate. The settings
file is not rewritten, and an absent key remains distinct from an explicit empty
configuration. Malformed material objects or extraction evidence that cannot be
normalized refuse with `MATERIAL_CONFIG` before dispatch or result verification.
No other preference is excluded by this projection. An existing actor with an
opaque prior digest remains stale when its digest differs; it is neither
automatically migrated nor given a replacement session.

A durable company active pointer rejects overlapping dispatches across threads,
objects and processes (`COMPANY_BUSY`). The same request/application/action
returns its original receipt. Lost ACK, missing/malformed evidence and interrupted
startup retain ownership. An uncertain verified work receipt also retains the
active pointer. A verified final result is journaled before the pointer clears.
Callback failure, stale scope/preferences and journal corruption conservatively
hold the company. No automatic retry, fresh agent, reset, cancellation grant or
submission authority is created by this API. The trusted parent can use
[historical result recovery](company-recovery.md) with fresh actual terminal
verification; public recovery routes and admission closure remain parent-owned.

Private files live under `.private/company-workers/`: companies, agents,
dispatches, request indexes and session bindings. All paths and lock files refuse
symlinks/traversal. Do not remove these files to clear busy work. A partial write
can retain an active pointer without a full dispatch; inspection is required,
never an assumed non-delivery. Workspace settings use semantic material choices
and otherwise remain fingerprinted apart from worker admission limits.
Model, app, effort, prompt, context,
company identity and other preference changes retain their stale holds.

New company records include a semantic preference snapshot and unique actor
epoch. [Explicit actor transitions](company-transitions.md) support local
unchanged-native reuse or replacement after exact person confirmation verified
by the parent. Existing opaque actors are not migrated. The public scope's eight
fields and its captured selection remain unchanged.

## Shared transport and context

`Agents.named_message(message, *, role, identity, context_env=None, journal=None)`
is the same `_message` path as the coordinator. `identity` is exactly
`{'state_path': '.private/...json', 'name': 'chosen-name'}`. Named receipts include
`ok`, `state`, `app`, `session`, `name`, `model`, `effort`, `reasoning_effort`,
`acceptance` and role/context fingerprints. Legacy `message(message)` preserves
its two-key receipt. Company names use the user's chosen role name as a base,
with a stable company suffix to prevent ambiguous addresses.

Named transport uses stock `/ask` with explicit model/effort and separate
metadata/outcome files. A new named Claude session starts in its own private
folder whose project settings carry the chosen effort and the 400k window, because
`claude --bg` sessions do not reliably see exported variables and /ask passes
`--effort` only to Codex; see [context and effort](company-worker-context.md). Existing identities use exact session addressing. A
known session is persisted before post-call errors, and journal callbacks receive
`session-known`, `acceptance` or `unknown`, and `error` events. Custom message
command templates cannot supply stock acceptance evidence and are refused for
named workers. No `/ask` logic is cloned.

`Agents(settings, root=None, *, message_runner=None)` accepts an optional
`subprocess.run`-compatible runner for the stock `/ask` command only. It receives
the real argv with `text=True, capture_output=True` and returns a
`subprocess.CompletedProcess`; metadata/outcome files still determine delivery.
The default uses the existing dependency wrapper around `subprocess.run`. Task
transport and custom message templates keep their existing runner. Fixtures can
inject this boundary while exercising real CompanyWorkers and Agents code.

[Q21a context evidence](company-worker-context.md) documents the Claude settings
used and what was and was not checked. `context_configuration(selected_role)` is the public pure
configuration validator. Parent explicit role configuration should call it
before saving a candidate. Optional `model_context_tokens` records provider
capacity evidence: known capacity below 400000 raises `ROLE_CONTEXT_CAPACITY`;
unknown custom models retain `availability='unknown'` and keep the exact user
model choice. No catalog inference or model change occurs.

`requested_auto_compact_tokens` and `configured_auto_compact_tokens` describe the
requested launch configuration. `effective_auto_compact_tokens=None` and
`effective_availability='unobserved'` explicitly report that this sidecar has not
observed a live session's effective setting. A known capacity reports supported
capacity, not observed runtime enforcement. Active sessions cannot gain a new
context policy just by receiving a message: changed context fingerprints hold.
Codex gets no extra cap; named launches remove inherited Claude context overrides
before applying the whitelisted Claude window, and new Claude sessions also get it
from their launch folder's settings. Output token limits are never
used as context limits.

## Fixture proof

```sh
.venv/bin/python -m pytest -q plugins/career/tools/test_company_workers.py \
  plugins/career/tools/test_company_material_preferences.py \
  plugins/career/tools/test_orchestration.py plugins/career/tools/test_worker_queue.py \
  plugins/career/tools/test_work_requests.py plugins/career/tools/test_roles.py
```

The suite calls real CompanyWorkers and Agents code with the dependency runner
replaced at the CLI boundary. Synthetic fixtures emulate stock `/ask` metadata,
versioned acceptance, missing ACKs and failures. No real agent, account, network,
Chrome or recruiter action runs in these tests. They verify the sidecar and shared
transport, not the parent-owned public CLI/scheduler integration or live provider
context capacity.

The material preference fixture builds a local PDF using an explicitly pinned
TeX recipe and extracts it twice using pinned Poppler. It checks the actual
receipts through CompanyWorkers and the same Agents transport, including active
scope/result verification and the next role's exact session. It also checks
stale holds for meaningful material changes and refuses opaque legacy digest
migration. These local build/extraction tools must be available for that fixture;
it does not execute a source Career installation or launch a browser.
