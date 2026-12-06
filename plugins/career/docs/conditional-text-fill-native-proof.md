# Conditional fill native fixture

`tools/test_conditional_fill_native.py` tests the public
`OpenCLIBrowser.fill(..., only_if_empty=True)` entrance on one owned lease.
It reuses `test_form_reader.reader`: the stock OpenCLI parser and CDP transport,
a disposable headless Chrome profile and an HTTPS loopback fixture. Sign-in
grant and display responses remain explicit fakes. It neither proves account
authorization nor submits a form.

The fixture requires a separately allocated browser batch. Collection and syntax
checks do not establish native behavior; native proof requires the allocated
run's retained command, tested commit, result receipts and cleanup record.

```sh
python -m pytest --collect-only -q plugins/career/tools/test_conditional_fill_native.py
```

The ten collected cases cover CSS and shadow-root blank writes, populated and
BOM observations with no action dispatch, late occupied/BOM values rejected by
exact native CAS, Python-blank Unicode retained byte for byte, a structured lost
ACK after one actual setter, an authentication change and an owned-lease change.
Expected setter/event counts and error codes are asserted explicitly. A form
submit counter and the loopback server's POST list must remain zero.

After independent fixture review and explicit browser allocation, the runner
sets `CAREER_CONDITIONAL_NATIVE_PROOF` to a fresh retained directory and selects
only this module or the exact allocated node IDs. With that variable absent,
the module skips before fixture setup. Reusing an evidence directory refuses
rather than overwriting its prior case receipts.

Each case retains HTML, the initial actual page/lease, full native command argv
before dispatch, returned envelopes or transport exceptions, exact action
payloads, mutation snapshots and final value/effect counters. The native
prototype setter is instrumented while delegating to its retained original;
the production Root action still resolves and validates its actual control.
Deliberate fixture stimuli use the retained original setter separately, so
the counter measures action setter attempts rather than stimulus writes.
Neither the reader nor the Root writer is replaced. Diagnostic observations
and stimuli operate only on this fixture's existing owned loopback target.

The CSS/root positive cases require a verified public receipt, one action
setter and the actual `input`, `change`, `blur` events. A late CAS refusal must
retain the injected value with zero action setter attempts. Lost structured
ACK requires one effect and `ROOT_ACTION_FAILED`, without another action.
Lease drift must cause zero Root actions and zero foreign-tab argv. These are
proof requirements, not claims of results before the allocated run.
