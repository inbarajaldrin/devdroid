# Entry planner fixture

Synthetic current-page observations, explicit profile facts and declarative
adapter bindings. No captured account, employer page or personal facts.

The fixture models two independently observed editable groups. The employment
entry order intentionally differs from profile order. End dates are bound by
their actual entry ownership, including a current job with no end-date field.
Neither source method names nor page labels identify profile paths in the core.

`plan_entries(page, profile, bindings, progress=None)` returns one `next` action.
The caller stores `{**result['progress'], 'after': result['next']}` before the
action, executes through its existing browser entrance, and passes the stored
progress with a fresh observation and fresh bindings. It must retain every
returned saved record; uncertainty is a hold, never an automatic retry.

Bindings need version 1, empty holds, and exact observed group/entry/field
selectors. Each group asserts `observed_complete: true`, a profile array path,
and an explicit item index per current entry. Paths are dotted; item paths and
predicate paths are relative to that indexed item. Predicates have only
`{path, equals}`. Prefix projections have only `{op: prefix, length: N}` and
nonempty field evidence. Other transformations stay with the adapter or hold.

Pending action hashes cover the selected source array. Saved records hash one
source item so unrelated profile answers and other groups can change without
invalidating unchanged saved values. Every saved entry must remain fully
readable. A disappeared Save is supported only after its observed completion;
collapsed saved cards and zero-entry groups are deliberately unsupported.

For a source-proven inline entry, the binding may declare
`completion: {mode: inline, evidence: <nonempty source/hash proof string>}`.
The current native entry must explicitly contain `save_control: null`. Once all
its fields match their declared facts, the planner adds a virtual saved record
containing item hash, visible readback and that completion declaration, without
emitting a browser action. The declaration must remain present and unchanged
on subsequent reads. An actual Save control conflicts with inline completion;
missing Save alone never implies inline behavior or any application approval.

A boolean checkbox that conditionally writes its own item path only when true
can retain canonical native `No` as confirmed false readback. This exception
does not apply to other false predicates and never clears a native `Yes`.
For known true with native `No`, the explicitly bound controller is planned
before blank dependent fields with the same predicate path. Each still needs
complete native coverage and action/completion proof. After that single fill,
fresh observation and bindings must resolve the dependent field state; stale
required dependencies hold instead of replaying the controller action.

This fixture proves the pure planner only. It does not certify a Workday
application flow, browser containment, submission, uploads, skills or links.
