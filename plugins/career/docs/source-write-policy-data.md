# Source write prediction DATA

The LinkedIn answer renderer can emit this optional nested field descriptor:

```json
{"write_policy_resolver":{"version":1,"arguments":["--helper","resolve-write-policy"]}}
```

It uses the same browser-free public `bound-answers` command and hashed emitted
closure. The descriptor is additive; ordinary answers, source choices and the
Workday version 2 `write_policy.spec` response keep their existing contracts.
There is no default Workflow activation or native writer integration.

Pass `--helper resolve-write-policy --input '{"field": CURRENT_NATIVE_FIELD}'`
and `--context` with the complete explicit snapshot. Input permits only `field`,
which must equal its full current native inventory entry. The existing ownership
matcher returns one exact source row; label/fid/nth guesses cannot establish it.
Complete context requires `profile`, `answers`, `reuse_answers`, `fields`,
`state`, `rules`, `step_fields`, `step_labels`, `channel`, `company`,
`posting_text` and `found_on`. Known absence is explicit empty/null data, never
an omitted default. Other existing branch inputs remain explicit when required.

The helper recomputes full source `decide → fit → plan`. Its closed packets are:

```text
{version:1, matched:false}

{version:1, matched:true, raw_decision:FULL_DICT, fitted_decision:FULL_DICT,
 maxlen_observation:OBSERVATION, missing:REASON}

{version:1, matched:true, raw_decision:FULL_DICT, fitted_decision:FULL_DICT,
 maxlen_observation:OBSERVATION, value:SCALAR,
 source_plan:{ok:BOOLEAN, note:STRING}}
```

`needs` or absent/null fitted value produces missing with no top-level value or
plan. Present `false`, `0` and empty strings are retained. Full source dictionaries
preserve alternatives, query, strict, confirmation, notes and profile provenance.
The original fit chooses the first fitting candidate; its source note is retained
even though it calls that candidate the “shortest fitting form.”

`maxlen_observation` always includes `source_widget` and literal `present`.
Absent key has no value member; present key retains null or its finite nonnegative
number. Booleans are not numbers. This is a source observation, not native length
or counter ownership proof. Malformed context/ownership produces typed
`ADAPTER_CONTEXT_REQUIRED`, not an unclaimed result or a fabricated answer.

Complete module/import-environment recognition gates the helper, including the
whole FP `BASE`/`MAXLEN`/`FIELDS` closure. The existing pure Expansion and verifier
emit only computational dependencies. Unknown captures, rebinding, imports or
counter-source changes withhold the opt-in. Source initialization, reader
JavaScript and browser functions never execute.

`source_plan` preserves exact prediction differences: strict select/radio planning
can reject a label accepted by the actual relaxed writer matcher; group planning
can be false while another source group writer exists. Its `ok` is neither
permission nor evidence of native operability.

Only the existing `decide` replacement is declared. The fit/plan proof rows are
DATA subsets and retire no additional helper. Full writer effects, retry history,
six-round same-step recovery, plain-input fallback, polling, closing, group
effects, navigation and native maxlength ownership remain separate work.

The focused suite uses emitted pure programs and existing pinned public OpenCLI:

```sh
CAREER_TEST_OPENCLI=/path/to/existing/pinned/opencli \
CAREER_CHOICE_CACHE_ROOT=/path/to/existing/e413/code-only-cache \
python -m pytest -q plugins/career/tools/test_source_write_policy_data.py
```

It installs no dependency and starts no Chrome, account, service or browser
writer. Context observations are synthetic, including when the compiler reads
the actual cached source AST. Separate native ownership proof is required before
a consumer may treat a counter or maxlength observation as a native fact.
