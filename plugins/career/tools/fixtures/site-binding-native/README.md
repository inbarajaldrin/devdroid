# Native text binding fixture

`test_site_binding_native.py` runs the captured Workday reader through the real
SiteAdapters and owned browser on disposable headless Chrome. It fills one
ordinary text input, verifies native readback, checks the final guard without
clicking Submit, rejects drift and missing current-request context, and retains
an unaccounted contenteditable control as an unreadable hold before another
write. No source Python function is imported, compiled or executed.

The test records evidence only for the exact `workday_page.py:set_text` AST,
raw module, generated reader and current core fingerprints. It makes no claim
about Page classes, dropdowns, cascades, repeated entries or experience macros.
An older core without the current-request browser boundary skips this fixture;
a skip never creates proof.

Run against the core whose dependency bytes will be installed:

```sh
CAREER_TEST_OPENCLI=/path/to/owned/opencli \
  python -m pytest -q plugins/career/tools/test_site_binding_native.py
```

By default this checks the captured code in this directory and emits no catalog.
For an explicit migration check, first take a read-only byte-for-byte snapshot
of the source reader's Python dependency closure outside pytest. Supply that
**temporary snapshot**, not a real workspace, as `CAREER_BINDING_SOURCE`.
The shared test home guard continues to prohibit access to real user state.
The source operation AST must match the reviewed fixture. Set
`CAREER_BINDING_CATALOG_OUTPUT` to a disposable JSON path to retain the single
proof after all browser assertions pass. Independently compare its raw source
hash and generated-reader hash to the migration receipt. The catalog does not
publish adapters or waive other pending bindings. Any changed core dependency
requires rerunning the fixture; a proof from another core is stale.
