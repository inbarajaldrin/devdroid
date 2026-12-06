# Workday checkbox body effects

This proof exercises `OpenCLIBrowser.fill` through the real pinned OpenCLI
parser and native checkbox implementation on a synthetic local application.
It is nonretiring evidence for `workday_page.set_checkbox`, not a converter,
catalog, whole-site or Q11/Q15 switch-over acceptance stamp. The parent decides
whether this evidence makes any binding eligible for replacement.

## Exact source and input domain

The source comes from the same cached 43-file current-source snapshot. Its
snapshot receipt SHA-256 is
`e4137aecdeb151e8e2d65024356514c2d7ea924d5daf48957b9fd932aa9cc0aa`.
All 43 original file hashes were verified before capture. The original
`workday_page.py` hash is
`3e9f5c353bec7b10b6236cf952ebd0823af300ebf0e8f31deb089209d8976f6c`.
The full decorated `set_checkbox` AST SHA-256 is
`2cf452bf63b042b12184b9ba39605651ffbd94d65d15fcdbe6514a356e392957`.

Exact selected source bytes and a capture receipt live under
`tools/fixtures/native-checkbox-proof/`. They are `.txt` AST data, never imported,
compiled or executed. The capture preserves the complete function, its driver
wrapper and page/field observation definitions, plus the complete source caller
`apply_workday.fill_field`. Raw selected-node hashes include decorators; the
AST hash uses `ast.unparse` with the test interpreter. Original file hashes
remain separate from the captured excerpt hashes.

The source field producer emits `widget:checkbox` only for one native checkbox.
It supplies `refs.box`, the same reference in its option entry, and a checked
label (or `checked`) versus an empty string as the value. The caller invokes
this helper only for that widget and supplies a Boolean. Checkbox groups use
another helper. The defensive first-option reference fallback is represented
as data pointing to that same single native checkbox; it does not authorize
the first checkbox of an arbitrary group.

`ref-data.json` declares source-format fixture data, not an output recorded by
running the old code. Every reference has the actual `{sel,nth,facts}` shape;
the retained proof includes the full source field, chosen reference and the
selector/optional `--nth` argv implied by the captured `Page._target` AST. The
unique-ID, data-automation-ID/ordinal and tag/ordinal cases use the captured
`REF` rules. Ordinal fixtures put a real decoy input before the intended input
in a footer form (outside the core's application-form inventory). The old selector is not sent as a write command: the test
proves its DOM target equals the current core command's target.

`ref-observer.js` is an independent, test-only read-only validator of this data.
It is not generated from or evaluated out of the original source, not adapter
code, and not a production normalizer. In one native evaluation it requires the
source selector/ordinal and unique current core locator to resolve to the same
connected document-local input, form and single-checkbox source container. It
checks every fresh `FACTS` field, source option/value data, the limited source
field/read domain and the precise REF selector rule. Before each native
mutation dispatch the test rechecks that binding and the actual core argv.

Guard equivalence is limited to the observed authored `input[type=checkbox]`
shape, non-clickable role and source names without the source Submit word.
The captured `Page.guard`, `SUBMIT_WORD`, `apply._clickable`, `guard_names` and
`is_submit_control` ASTs support that structural conclusion; none executes.
Current core context/grant/type/credential guards remain the write authority.
Other facts, malformed references, invalid indices, unresolved forms and
out-of-domain fields are `unsupported-source-binding-data`. Those tests make
no product write attempt and do not pretend core produced a safe hold.

The observer is wrapped by a MutationObserver and before/after native checkbox
and event-counter snapshots. Every publication requires zero DOM mutation
records and unchanged native state. This is observation-only fixture evidence,
not permission to turn the observer into a ported source normalizer later.

## Effects under test

| Source body effect | Owned public facility and observation |
| --- | --- |
| Prefer `refs.box`, otherwise first option reference | Assert the declared reference and freshly observed core selector resolve to the same actual input |
| Missing reference produces no write | Missing field is a typed hold with zero native mutation dispatches |
| One `check(ref,on)` | Public `fill(name,Yes/No,checkbox)` dispatches one stock check/uncheck to the owned tab |
| Check or uncheck, including an already matching state | Observe actual `HTMLInputElement.checked`; a matching state needs no DOM click |
| Fresh `p.read(f)` and Boolean comparison | Fresh core readback must retain the named field contract and requested checkbox value |
| Driver failure does not retry | Inject failure or lost acknowledgment at the native process boundary; count one mutation attempt and preserve observed DOM outcome |

The fixture counts real checkbox click/change events and application submits.
Successful cases require the exact checked state and zero submits/HTTP POSTs.
Fault cases include a native write whose acknowledgment is lost and a successful
native command followed by a declared fixture reversion before fresh readback.
No product mutation uses eval; the test's explicit fault stimulus is separate
from its audited core mutation commands.

## Safe holds are not source semantic operability

The source uses `bool((p.read(f) or {}).get('value'))`. When an unchecked field
disappears, this can incorrectly report success. The fixture removes it after
one real uncheck and requires a core refusal. Likewise, passing a group-shaped
field to the source helper can mistake another checked box for the target's
state. The native group fixture must hold before writing and retain both actual
states. Neither case is counted as successful source behavior or generalized
group support.

The grouped safe-hold fixture has a real fieldset legend and two labelled native
choices, so the core observes a multiselect and refuses the checkbox contract.
An initial fixture without that group label was observed as two independent
named checkboxes: filling the first was permitted. Workday's source producer
uses container checkbox count even without such a label. That unlabelled
container layout remains an unsupported source-domain binding case; it is not
counted as a core safe hold or whole-helper operability. No production grouping
rule is changed by this proof.

The source's Boolean/note return convention becomes a current typed result or
refusal; exact legacy note formatting is not claimed. The suite also requires
zero writes for credentials, a submit-type replacement target, revoked fill
grant and changed owned lease. No password or verification code is entered,
no challenge is solved, and no submit authority or CurrentRequest is created.
These stops do not extend the source helper's allowed domain.

## Proof binding and limits

Every native case writes a unique `case-*.json` outside pytest's managed
temporary directories. Set `CAREER_CHECKBOX_PROOF_DIR` to a new retained output
directory; without it the suite creates a persistent `career-checkbox-proof-*`
directory with `mkdtemp`, without automatic teardown deletion. A run manifest
indexes artifact hashes, and source captures plus mapping fixtures are copied
beside them. The pytest result/log is separate from this nonretiring manifest.
It binds the full source AST/capture, current production-core raw file hashes,
fixture and harness hashes, pinned stock package version/raw hashes, owned
lease, actual before/after DOM observations, mutation commands and refusal code.
Positive artifacts also retain `source_field`, `chosen_ref`,
`source_target_argv`, `core_locator`, `guard_domain`, the binding at dispatch
and fresh post-action binding. Sharing a native state-effect path between
primary/fallback cases alone is not source-binding proof.
The conservative core closure includes all local production Python/JS/JSON
modules; its bytes must remain unchanged during each case. This is stronger
provenance than naming a generic facility, and still is not a retirement grant.

The shared reader harness owns one disposable headless Chrome target, uses the
real OS HOME with `--use-mock-keychain --password-store=basic`, and restricts
networking to its local HTTPS fixture. Context, display and site-grant delivery
are external fixtures. Browser parsing and checkbox commands execute the pinned
OpenCLI 2.0.3 implementation. No original source code, personal browser/account,
live Workday page or other service runs. No live identity, site operability,
submission or migration completion is proved.

Run only after reserving the serial Chrome slot:

```sh
CAREER_CHECKBOX_PROOF_DIR=/absolute/new/retained-checkbox-proof-directory \
  CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
  /tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_source_checkbox_effects.py --tb=short
```
