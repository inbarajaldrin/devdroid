# Source choice data

The answer renderer can opt into this closed descriptor under `field_resolver`:

```json
{"choice_resolver":{"version":1,"arguments":["--helper","resolve-choice"]}}
```

It uses the same public, browser-free `bound-answers` command and the parent's
hashed emitted-file closure. `SiteAdapters` validates the closed nested shape.
Setting the outer resolver's `enabled:false` retains the existing opt-out.
This is a data API. The [Workflow consumer](source-choice-consumer.md) uses its
bounded native selection contract while retaining the source's wider effects as
pending.

## Input and output

`--helper resolve-field` retains its ordinary contract. When the optional source
choice closure is recognized, a choice-relevant result can additionally retain:

```text
choice: {version:1, query, strict, source_widget, alternatives,
         source_decision: FULL_ORIGINAL_RESULT, writer_route}
```

`writer_route` describes the recognized source routing: `linkedin-typeahead`,
`form-field`, or `checkbox-group`. It is data, not an action instruction or a
browser command. The original value, alternatives, confirmation, note, profile
and provenance fields remain intact in `source_decision`.

`--helper resolve-choice --input '{"field": CURRENT_NATIVE_FIELD}' --context DATA`
uses the same explicit profile/answers/reuse/observations snapshot as the ordinary
resolver. Native/source ownership uses its existing exact selector/ref matcher.
The input field's native name, type, value, options, write, choice and ID must
equal the current native inventory. Options must be explicitly observed; `[]`
means observed absence. A caller-supplied decision is refused. The helper
recomputes the full original decision from that current context and returns:

```text
{version:1, matched:bool, value?: EXACT_CURRENT_OPTION_LABEL,
 missing?: reason, source_decision?: FULL_ORIGINAL_RESULT}
```

An unclaimed observed field returns `matched:false`. Missing or contradictory
context is `ADAPTER_CONTEXT_REQUIRED`. A claimed missing answer, no matching
option or duplicate normalized option labels returns `missing`, never an invented
label or disambiguation. Duplicate checking uses the chosen source matcher's
normalization, including trailing dial-code removal on `choose_option` paths.
Source confirmation remains missing. Person mappings,
current replies and explicit personal choices retain precedence in the caller.
No locator, callback, JavaScript, grant or final request is returned or accepted
as execution authority.

## Exact source policy

`linkedin_page.pick_typeahead` always uses `form_page.exact_index`, regardless of
the source `strict` flag. It tries the desired value and alternatives in order,
using the source's whole-name `apply.norm`: lowercase, quote/NBSP cleanup,
punctuation-to-spaces, required/optional-marker removal and space collapse.
This is not raw string equality or a partial location match.

The generic source combobox path uses that matcher for `strict:true` and the
complete original `apply.choose_option` otherwise. Source select/radio paths use
`choose_option` even when the decision carries `strict:true`. Generic field
routing preserves pipe-separated alternatives; typeahead preserves its original
unsplit desired value and ordered alternatives. The helper returns the selected
native label verbatim after source matching.

Eligibility checks complete parsed-module AST shapes, covering original imports,
globals, constants, defaults, decorators, aliases, captures and initialization.
Local standard-library shadows also withhold the helper: source, sourceless
bytecode and native-extension module/package paths are checked using the running
interpreter's importable suffixes. Candidates are never loaded or executed.
Unknown shapes withhold the optional choice helper. Ordinary answer resolution
retains its existing dependency/purity checks. The complete decorated matcher
and its driver-error wrapper are recognized before emitting the pure string-only
matcher body through the shared compiler. No original module is imported or run.
This conservative gate can withhold the helper after unrelated source edits.
Scoped proofs retain original-node unparse SHA-256 and raw source-module SHA-256;
the existing cache receipt is not regenerated or modified.

## Pending effects

The source writer and retry helper remain pending. This subset does not retire
`apply_linkedin.write`, `retry_format`, or their wider callers. It does not perform:

- Query writes, source polling/settling, opening/closing menus or selection clicks.
- The plain-query text field's no-list fallback to full-text fill.
- Source already-selected shortcuts, selected-marker/prefix readback variants,
  text/phone rewrite retries or checkbox-group add-only effects.
- Maxlength fitting, format-error alternative history, row/note mutation or the
  caller's bounded Next/review retry and error-recording loop.

The Workflow consumer owns existing `search_choices`, fresh observation,
exact native selection/readback, person precedence, preview and current-request
comparison. Data output grants no permission to change those guards. No Chrome
or native-consumer operability is proved by the data-only tests below.

## Public data fixture

```sh
CAREER_TEST_OPENCLI=/path/to/existing/pinned/opencli \
CAREER_CHOICE_CACHE_ROOT=/path/to/existing/code-only-proof \
  python -m pytest -q plugins/career/tools/test_source_choice_data.py
```

The optional cache path names the existing immutable snapshot, not the original
Career folder. Fixtures parse cached raw bytes/AST and execute only emitted data
programs through pinned public OpenCLI. They cover route/matcher differences,
alternatives, duplicate/no-option holds, current observation drift, binding and
capture changes, descriptor file hashes and unchanged ordinary answers. They
install nothing and launch no Chrome, account, service, writer or final action.
