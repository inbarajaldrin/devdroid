# Conditional text fill

Use the existing owned browser entrance:

```python
receipt = browser.fill(name, value, kind, only_if_empty=True)
```

The flag is a strict boolean. Conditional writes require `text`, `textarea`,
`email`, `tel`, `url` or `search`, an observed `write.command == 'fill'`, and
string desired/current values. Saved-file and option-action contracts are not
conditional text controls. Existing authorization, field/type and personal-action
checks run first. Python `current_value.strip()` decides blankness. A populated
observation raises `FIELD_NOT_EMPTY` before dispatch.

A blank observation uses the same `root_actions.write_root_field` and `_ACTION`
for CSS and root locators, passing `expected_value` as the exact raw observed
string. The native action validates the actual control and its safety/type before
comparing `target.value === request.expected_value` synchronously immediately
before its native setter. It does not trim or classify whitespace in JavaScript.
A late changed value, even another blank string, refuses with zero setter calls.
A reader reporting a false blank value cannot satisfy the actual DOM comparison.

Success retains the existing receipt:

```text
{verified:true, locator: EXACT_LOCATOR, type: KIND, value: EXACT_RETAINED_VALUE}
```

`FIELD_NOT_EMPTY` is accepted as a negative native ACK only when an exact
precondition was requested. It means this action did not call its setter.
Post-setter readback failure and a lost reply are different outcomes: they may
have changed the field and are never retried here. A setter exception carrying
`FIELD_NOT_EMPTY` after the attempt is reported as `ROOT_ACTION_FAILED`, preserving
that uncertainty. No TTL, automatic retry, clearing or stock-fill fallback is
introduced. These predicates neither create write permission nor final authority.

Only a parsed negative native-action receipt establishes `FIELD_NOT_EMPTY` for
a dispatched conditional write. A transport exception carrying that code cannot
certify zero effects and becomes `ROOT_ACTION_FAILED`; the setter may already
have run before its structured reply was lost. Default unconditional transport
error handling is unchanged.

The public conditional call borrows one existing owned lease before adapter,
grant, read, action and readback IO. Its runner checks the original owner's lease
before and after every call; an owned read reply cannot redirect the next write
to a newly selected tab. Instance-bound command methods run against that borrowed
view. Only successful readback with the unchanged parent state hands observed
choice caches and pending-human data back to the owner. A lease change after a
setter remains an uncertain write and is never retried. The private `_fill`
implementation is not an independent public lease entrance.

Omitted or explicit `only_if_empty=False` keeps the existing adapter and writer
paths. Direct private `write_root_field(..., expected_value=raw_string)` supports
an exact text CAS; omitting the argument retains its original behavior. Passing
`None` is not omission. The public browser API adds the Python blankness rule.

Component proof:

```sh
python -m pytest -q plugins/career/tools/test_conditional_text_fill.py
```

The matrix executes the production `_ACTION` through synthetic native-element
APIs and checks its actual payload, setter/event counts and receipts. It launches
Node only; it does not prove real DOM resolution, native browser CAS or account
permissions. Those require a separately allocated disposable browser fixture.
