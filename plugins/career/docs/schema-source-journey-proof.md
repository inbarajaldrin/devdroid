# Source schema journey effects

`tools/test_schema_source_journey.py` exercises enabled source policies through
`Workflow.dispatch('fill')`, `ApplicationSchema`, `SiteAdapters`, the public
OpenCLI command and the owned stock native browser. Full source functions are
captured as bytes under `tools/fixtures/schema-source-journey/source/` and read
as AST data. Their import-time tripwire must never execute. The capture receipt
records original module hashes, snapshot closure hashes and exact node byte
hashes. Emitted provenance uses the running Python's SHA256 of `ast.unparse`.

The HTML and public JSON responses are synthetic, declared test data. The
public HTTP boundary returns those JSON bytes unchanged and records their
hashes, request URL, method, body and status. CDP fulfills only the declared
documents in the disposable Chrome target; every other browser request is
blocked and audited. Runtime discovery, identity/grant delivery and model
responses are external fixtures. No personal identity or live site behavior is
proved by these tests.

## Verified stages

| Stage | Greenhouse | Ashby | Workable |
| --- | --- | --- | --- |
| Source policy selection | Exact current full `greenhouse_prefill(*more_urls)` AST | Exact full `ashby_prefill` AST | Exact full `prepare` AST |
| Prefill reference | Current native URL first, raw record parse fallback before one fetch | Current native URL only | Current native URL only |
| Native key | Actual DOM `id` | Exact single-control ancestor `data-field-path` | Actual native `name`, deliberately different from DOM id and data-ui |
| Required metadata | API requirement remains separate from native required; native-only required field stays required and fills | Same | Same |
| Missing optional definition | Explicit API-only inventory with mode `report` | Explicit API-only inventory with mode `unknown` | Explicit API-only inventory with mode `report` |
| Current journey readback | Fresh final definition and native readback, verified values, exact key/locator binding | Same | Same |
| Final native comparison | Dry-run guard passes matching readback and rejects changed actual key | Same | Same |

API-only inventory is not inserted into native `fields` or an invented native
unknown-control inventory. Required API-only fields without observed native
coverage prevent a complete fill. An unavailable prefill can prepare native
fields, but only a successful fresh definition and bound readback can finish.
An unavailable final definition holds. These refusal cases test the boundary;
they do not count as successful operation of the missing field or unavailable
source helper.

The Greenhouse dropdown fixture advertises an API option that is absent from
the actual native list. Only the native inspected North/South options become
the write contract; selecting South is verified without free typing or Submit.
This proves the native inspection/selection outcome with advisory API metadata.
It does not prove the source's API-first planning, `greenhouse_api_misses`,
option clearing and retry sequence.

Positive native tests write an `effect-proof.json` to their temporary test
directory. Each stage retains the full original wrapper AST hash and capture
receipt, emitted closure hashes, public response hashes and actual native
binding. Its `scope:'schema-journey-effects'` and nonempty `subset` identify
the precise observed effect. This is nonretiring evidence, not a whole-symbol
replacement receipt.

## Remaining effects

| Source | Effects still pending |
| --- | --- |
| `greenhouse_prefill` and its caller | Arbitrary additional `more_urls`; automatic company/alias board resolution in the journey; blank source label repair; complete API-first option planning, native probing and answer-miss retry; exact source log formatting |
| `ashby_prefill` and its caller | Original unknown-row append/planning behavior beyond explicit API inventory; blank label repair; Date hint consumption by `as_date` and calendar Escape; multi-control field-path groups and their writers; exact source log formatting |
| `apply_workable.prepare` | Supplied `ctx.api_fields` reuse, including an explicitly empty list; fetch only when context is absent and `live` is true; the non-live branch and its context updates |
| Workable `fill_form` / `extra` | The native data-ui fallback of AID; required and optional Add groups; extra/API summary and missing-field rows; complete file, consent and pacing behavior |
| `form_definition` | All ATS branches, conditional source `form_url` routing and all URL fallback combinations across restore and preflight |
| `required_gaps` / `definition_blockers` | Complete original diagnostic/status/value behavior across every branch; duplicate key/label source behavior is deliberately not adopted as native binding authority |

The actual native successes are single-control application effects. They do
not retire any of these high wrappers, establish complete site operability,
authorize Submit, stamp a catalog, or complete Q11/Q15 migration acceptance.
The standalone whole `greenhouse_board_for` snapshot proof is separate.

Run the bounded suite with the installed pinned public OpenCLI:

```sh
CAREER_TEST_OPENCLI=/path/to/@jackwener/opencli python -m pytest -q \
  plugins/career/tools/test_schema_source_journey.py --tb=short
```

Reserve the serial Chrome slot with the parent before running it. The browser
uses a disposable profile, real OS HOME, mock keychain/basic password store,
and blocked external networking. The tests never execute an original module,
send Submit or write outside their fixture workspaces.
