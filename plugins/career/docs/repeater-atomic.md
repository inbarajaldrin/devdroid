# Bounded repeater invocation

`OpenCLIBrowser.repeater(name, 'add')` and
`OpenCLIBrowser.repeater(name, 'save', entry=EXACT_SELECTOR)` use the existing
observed repeater contract. Discovery supplies no permission: the control still
needs explicit `non_submitting: true`, reviewed evidence, its current native
button/type/name/accessibility facts, and an observed form locator or null.
Invalid actions and entry arguments refuse before browser reads or grants.

The public entrance borrows one existing `_lease_view` before reading. An
instance-bound command implementation is rebound to that view. Reads, the
current grant, invocation, and settled readback retain that owned destination;
only successful completion with unchanged parent state hands choice caches and
pending-human observations back. No new sign-in permission or final authority
is created.

`structured_fields.act_repeater` validates the fresh observation, then requests
the current write grant explicitly: an `eval` does not acquire one implicitly.
Its existing DOM guard now validates and invokes in one synchronous evaluation.
Exact scope/entry/control ownership, native form association, field containment,
current text/accessibility/type, availability, ancestor inert/disabled state,
autocomplete and absence of `formaction` are checked immediately before
`HTMLElement.prototype.click.call(control)`. There is no await, intervening
process reply, or subsequent bare stock click.

The private invocation receipt has exactly:

```text
{version:1, kind:'repeater', invoked:true,
 action:'add'|'save', scope:EXACT_SELECTOR, entry:null|EXACT_SELECTOR,
 control:EXACT_SELECTOR}
```

A known no-invocation receipt has `invoked:false` and additionally
`code:'REPEATER_CONTRACT'`. Booleans, extra fields, wrong identities or versions,
lost replies and after-effect errors cannot establish completion. They hold as
`REPEATER_UNCERTAIN` with no retry, cleanup action, or parent cache handoff.

An invocation receipt proves only that the native method was invoked. The
existing settled completion rules remain mandatory: same URL/step, no
confirmation, unchanged previously observed outside fields and other entries,
exactly one new Add entry, or a retained Save entry whose Save disappeared or
became disabled. Failed or unknown readback after invocation is uncertain.
These rules do not establish a full-page/text delta policy for an Add consumer.

The focused component tests evaluate the actual production expression in Node
against explicitly modeled DOM objects. Their native-method stand-in records
invocations before ACK processing; ACKs cannot manufacture effects. Grant, read,
layout and process boundaries remain fixtures. This proves no native browser,
account, whole source helper or full links journey.

```sh
CAREER_TEST_OPENCLI=/path/to/existing/pinned/opencli \
python -m pytest -q plugins/career/tools/test_repeater_atomic.py
```

The acceptance matrix and DOM fixture were frozen before production edits. The
original `6a58fe10…`/`33ca09ee…` fault/control packet remains the immutable red
boolean-plus-stock-command baseline. Its stock-command control is incompatible
with this typed atomic protocol, so these tests do not claim unchanged-probe
closure. Existing native repeater fixtures need explicit effect/protocol
adaptation and a separately allocated browser run.
