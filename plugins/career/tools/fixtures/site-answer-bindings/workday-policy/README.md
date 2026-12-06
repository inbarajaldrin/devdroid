# Workday My Information policy data

`resolve-field-policy` is a public, data-only Workday helper. It accepts the same
`--context` snapshot and `--input {"field": <current native field>}` as the answer
resolver. It returns the legacy resolution keys, `version: 2`, and, for a matched
My Information spec, `write_policy: {version: 1, spec: <complete source spec>}`.
Missing values and confirmation requirements retain their full spec.

The source container AID comes from the existing exact native/source reference
mapper, with one source row and an integer `aidNth: 0`. The entire supplied native
field must equal its current snapshot, including JSON types. Repeated, hidden,
unowned, stale, and numeric-nth references are refused; no selector is invented.
Alternatives use the existing observed-option chooser while the spec stays raw.

The helper is available only when every emitted source module and both complete
Workday modules match their admitted structural ASTs and the shared import
environment guard finds no local stdlib shadow. Unknown modules are not pruned.
The two full-module fixtures preserve the cached source AST and full `FIELDS`
expression, with an additional fatal initializer. They are parsed, never imported.
`source.json` records the original raw file hashes and full `FIELDS` string hash.

The tests supply source/native arrays as component data. Different container AIDs
and native input IDs, hidden-first `aidNth`, duplicates, options, and stale native
contracts are exercised through the detached program; four cases also use pinned
OpenCLI discovery and public execution. These arrays are not a claim that the
source `FIELDS` expression ran against a native DOM.

The optional `CAREER_INFORMATION_CACHE_ROOT` test selects the existing code-only
snapshot by its pinned snapshot hash and all declared raw file hashes. It renders
the same purity-gated data closure and executes `resolve-field-policy` through
pinned public OpenCLI with explicit native/source arrays and differing AIDs/IDs.
Only generated detached pure code runs; no original Python module/program or
browser writer is executed. The cached bytes are checked before and after.

No descriptor activates this helper: `field_resolver` remains version 1 and still
calls `resolve-field`; version 2 is currently rejected by core validation. A future
policy consumer must explicitly choose this entrance and validate its required
policy response before enabling a version 2 descriptor.

`only_if_empty` is data: the source writer preserves any nonempty email, even if it
differs from the profile. The helper reports the intended spec; it does not write,
approve, explain that retained value, or certify readiness. Likewise phone-type
confirmation and hierarchy/alternative choices remain data. Multiple-button
implicit cascade routing and button-only cascade execution still need native
proof. Person precedence, current requests, grants, Questions, required leftovers,
readback, and the complete `fill_my_information` effect remain consumer/proof work.

Additional receipts have both `subset` and `scope: write-policy-metadata` and do
not retire writer symbols. The existing pure operation receipts remain separate.

Proof command (no Chrome):

```sh
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
  /tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_source_information_policy.py
```

To include the actual cached-source data case, add
`CAREER_INFORMATION_CACHE_ROOT=/path/to/existing-code-only-cache` to that command.
The test never searches for or recopies the original source.
