# Source information native consumer packet

This test-only packet contains six cases and seven explicit Workflow fill
attempts. Collection and syntax/metadata assembly do not execute a case. Chrome
execution requires a separate allocation, the pinned OpenCLI installation, the
existing e413 code-only cache, and a fresh retained proof directory.

The synthetic loopback form has Email Address and First Name. Source container
AIDs differ from native input IDs and native automation IDs. The installed
reader uses the cached Workday `PRELUDE`, `STATE`, and `FIELDS` constants intact;
it adds source observations to the core page without trimming fields, safety
inventory, controls or STATE properties. Source Python is only read as AST.
The existing detached compiler supplies the actual public DATA helper. Its
hashed descriptor is explicitly opted into field resolver v2 only in temporary
adapter HOME. Product defaults and production files are unchanged.

| Exact test name | Required boundary and outcome |
| --- | --- |
| `test_blank_source_fields_reach_pending_person_dry_preflight` | One conditional email Root action/setter/verified receipt and one stock unconditional name fill. Full source receipts and unchanged STATE reach actual person box approval, a fresh pending CurrentRequest, and the actual dry final guard. |
| `test_retained_email_questions_then_explicit_person_resume` | First fill retains the mismatched email with zero email actions, a missing/unverified row and an actual Question. Answering changes no DOM. A separate explicit fill refreshes material normally and honors the person answer without another email policy query. |
| `test_postwrite_native_identity_replacement_holds_without_replay` | After the real conditional API returns a verified receipt, replace the input ID/selector while preserving name/type/value. Consumer holds `FORM_CHANGED` after exactly one original-target effect. |
| `test_final_tail_terms_change_holds_after_verified_native_effects` | Let both writes and the unconditional post-read complete; mutate visible submission terms before the next actual final read. Hold `FORM_CHANGED`, with no replay. |
| `test_unconditional_source_read_reply_lease_drift_never_dispatches_foreign` | After the actual name field read returns, change parent tab state. The captured writer refuses before name fill dispatch; the earlier email effect remains recorded. Zero foreign dispatches. |
| `test_person_answer_during_actual_policy_query_holds_before_native_write` | After the real public helper computes its email policy, persist a scoped person answer. The old plan holds before any native writer. |

All cases require zero Submit events, POSTs, submission intents and recorded
submission attempts. A request issued by the positive case remains pending;
dry preflight does not begin or consume its final action. The Questions case
does not infer submission readiness from the record's display status: its
missing/unverified row and public fill refusal are the evidence.

The harness delegates production methods and their results. Sign-in
grant/context/display replies and the classification/reviewer transport are
explicit fixtures. No positive field-policy response, native write receipt,
page observation or final-guard result is fabricated. Mutation hooks run only
at named boundaries and retain before/after evidence. Native setter counters
call the original setter; stimulus setters use that retained original directly
and are logged separately. Stock unconditional CSS fill may use native CDP
input, so its JavaScript setter count is reported rather than forced to one.
It must have exactly one actual stock fill command, verified native value and
observed events. Conditional email requires its actual Root setter and exact
typed acknowledgement.

## Commands and fixture boundary

Run from the repository root. Collection is safe without native allocation:

```sh
/tmp/career-day-test-venv/bin/python -m pytest --collect-only -q \
  plugins/career/tools/test_source_information_native.py
node --check plugins/career/tools/fixtures/source-information-native/behavior.js
/tmp/career-day-test-venv/bin/python -m py_compile \
  plugins/career/tools/test_source_information_native.py
```

The original full-packet command below requires an allocation for all six
cases. The next correction retry is restricted to the Questions node, using
the separate targeted command below. Always use a new private output directory.

```sh
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
CAREER_INFORMATION_CACHE_ROOT=/var/folders/4m/48csv7m92998kk4bs8x9r3p00000gn/T/career-current-code-proof-1yebu1zg \
CAREER_INFORMATION_NATIVE_PROOF=/absolute/fresh/private/proof-directory \
/tmp/career-day-test-venv/bin/python -m pytest -q --tb=short \
  plugins/career/tools/test_source_information_native.py::test_blank_source_fields_reach_pending_person_dry_preflight \
  plugins/career/tools/test_source_information_native.py::test_retained_email_questions_then_explicit_person_resume \
  plugins/career/tools/test_source_information_native.py::test_postwrite_native_identity_replacement_holds_without_replay \
  plugins/career/tools/test_source_information_native.py::test_final_tail_terms_change_holds_after_verified_native_effects \
  plugins/career/tools/test_source_information_native.py::test_unconditional_source_read_reply_lease_drift_never_dispatches_foreign \
  plugins/career/tools/test_source_information_native.py::test_person_answer_during_actual_policy_query_holds_before_native_write
```

Dependency closure: `native` → `reader` + `public_runtime`;
`reader` → `browser_dependencies`. Collection invokes none of them.
`public_runtime` only installs pinned package symlinks in temporary HOME.
The existing module-scoped `test_form_reader.reader` is the sole browser/server
owner. Its `finally` terminates/waits for owned Chrome and closes/joins the
loopback server. The allocating runner must verify cleanup after pytest exits;
per-case teardown is not a claim that the module-scoped browser already exited.
No other test module is collected by the exact command above.

## Retained evidence and limits

Each case writes to a new `cases/<nodeid-sha256-prefix>` directory and refuses
to overwrite it. It retains fixture HTML, source snapshot/module/constant and
generated helper/reader hashes, installed metadata, public argv/stdout/stderr,
native argv/results/errors, Root action payloads, fill calls/receipts, exact
field-read replies, full pages and owned lease states, mutations, fill/review
and Questions records, final DOM/effects, unchanged production-file hashes,
and artifact hashes. Public and native commands are recorded before dispatch.
The positive case retains the actual pending request and dry preflight result.

The initial allocated `91cdeba` batch exited with six fixture setup errors and
zero of seven planned fill attempts. Its hash assignments used the plugin
directory (`CODE`) for files in the tools directory. No consumer assertion was
reached. The original raw log, JUnit and artifacts remain unchanged; their
artifact manifest SHA-256 is
`49484a402feda90a0c01daae55d0cde43e726cfc753eb9ec520389b38cb99c5d`.
The correction changes only the two hash expressions to the existing `TOOLS`
path. Offline evaluation of those exact assignment AST nodes reads all ten
named files before and after, with identical hashes; the original expression
still reproduces `FileNotFoundError`. Six cases collect with fixture setup,
process creation and socket binding forbidden. Native execution still requires
a new explicit allocation after static review; these offline checks do not
prove the consumer.

The allocated `f8645407` run passed five cases and failed the Questions case
before its expected missing-fact hold: six of seven planned fill attempts ran.
The pre-call DOM had the retained email, but the actual Workflow open reloaded
the empty initial HTML. Both the first native read and the actual helper input
then contained an empty string; the Root action correctly used
`expected_value: ""`. No Question, answer or second fill was reached. Its
immutable artifact manifest SHA-256 is
`b0f181b4b58d2081e527baef8c5f574b10b66f421f16142b16402f9347c9f7d0`.

The Questions fixture now supplies the retained email as an initial input
`value` attribute in that case's served HTML, before the first browser read.
The same HTML survives the real Workflow open. It uses no delayed helper hook
or setter stimulus; the other five cases retain the unchanged empty template.
Assertions require a typed nonblank actual helper target, zero first-attempt
email writes, an actual Question, no DOM change from answering, and a separate
explicit resume with person precedence and no email policy query. Offline HTML
parsing and collection do not prove this native retry. After static review and
an explicit slot, run only:

```sh
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
CAREER_INFORMATION_CACHE_ROOT=/var/folders/4m/48csv7m92998kk4bs8x9r3p00000gn/T/career-current-code-proof-1yebu1zg \
CAREER_INFORMATION_NATIVE_PROOF=/absolute/fresh/private/questions-proof \
/tmp/career-day-test-venv/bin/python -m pytest -q --tb=short \
  plugins/career/tools/test_source_information_native.py::test_retained_email_questions_then_explicit_person_resume
```

Even a later passing allocated run would prove only these two visible
plaintext fields on synthetic DOM. It
would not prove a captured employer application, all My Information effects,
arbitrary source mirrors, cascade/nontext writers, account authentication,
source writer retirement, or actual final submission. Native conditional API
tests and earlier pure consumer results remain separate evidence.
