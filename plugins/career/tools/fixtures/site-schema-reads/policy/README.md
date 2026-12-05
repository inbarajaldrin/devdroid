# Source schema policy metadata

The Greenhouse, Ashby and Workable fixtures recognize full source AST nodes but
emit only a DATA subset. The import-time tripwire must never execute. Generated
parsers contain only the already recognized pure parser functions. High wrappers
remain pending: their provenance has both `scope` and `subset` equal to
`schema-policy-metadata`, and they have no replacement entries.

The optional `schema_resolver.policy` has version 1, a `prefill` object and
`definition_fallback`. `prefill` names the match rule, actual native key source,
metadata hints, API-only inventory rule, primary URL selection and unavailable
behavior. Policy gates are independent of raw helpers and the existing normalized
reader gates. Missing or changed policy-only definitions omit policy metadata.
An explicit phase without recognized policy is unsupported, with `fields:null`
and no request. Existing parser recognition gates still apply independently.

`definition_key_transform:{op:"strip-suffix",suffix:"[]"}` is emitted only under
the exact `required_gaps` AST gate, including its local key lambda. It permits
definition/coverage comparison to strip exactly one terminal literal `[]` from
STRING keys on both sides. It does not rewrite source fields or native keys,
locators, prefill matching or legacy merge behavior. The core must reject
normalized collisions such as `x` and `x[]`. There is no separately invented
`field_key` helper, and the scoped/subset provenance does not retire the wrapper.

Use the same public command with `--helper core-schema --input JSON`. The optional
`phase` is `prefill` or `definition`; `application_url` requires a phase. The
caller selects the primary `url` before invoking the command:

| Phase | Greenhouse | Ashby | Workable |
| --- | --- | --- | --- |
| Prefill primary | Raw record URL, or current native URL if absent | Current native URL | Current native URL |
| Definition primary | Saved fill URL, or resolved application URL if absent | Saved fill URL, or resolved application URL if absent | Saved fill URL, or resolved application URL if absent |
| Definition fallback | Parse RAW `record_url` if primary has no board/job reference, then fetch once | After a failed primary read, fetch explicit resolved `application_url` | None |

Prefill never uses fallback inputs. Greenhouse does not retry another reference
after a valid primary reference fails to fetch. Ashby preserves a second attempt
even if an explicitly supplied application URL equals the primary. Without phase,
the existing `record_url` fallback behavior is unchanged. Phase is returned in
evidence, not added to the definition's source identity.

The separate byte-captured `greenhouse-current.py` recognizes the full Greenhouse
wrapper with `*more_urls`. Only that exact additional AST gate changes its
prefill policy to `url:"current",fallback:"record"`. It parses the current URL,
then the explicit raw record URL if no reference was found, before one fetch.
An HTTP failure for a valid current reference never causes a record retry. The
older gate, definition phase and no-phase reads keep their declared behavior.
This two-reference application effect remains scoped metadata; arbitrary extra
wrapper URLs and the complete wrapper are not retired by its recognition.

Greenhouse native keys are actual DOM ids; Ashby keys are actual field paths;
Workable keys use actual native names. Accessible labels and arbitrary AIDs are
not native key proof. Workable's data-ui fallback needs a separately proven
source-reference association with the current native field. The caller retains
unique owned locators, readable inventory and authentication stops.

Hints can advise required flags, blank labels, empty option lists or ATS types;
they never supply native names, options, types, selectors or write actions.
Existing `page_fields` results remain legacy merge copies for diagnostics, not
native page observations. Ashby unknown inventory includes optional definitions;
it is separate from the required-field gate. A Date hint does not prove a date
writer. Board/company alias lookup, native option probing and retry planning,
Workable supplied-context/live-fetch scheduling and group semantics remain
outside this subset.

An unavailable native-only prefill has `fields:null`, remains pending/noncomplete,
and still requires a fresh definition and exact native binding before completion
or submission. The renderer describes this source policy; the parent core owns
its implementation and final guards. No high wrapper is retired by these tests.

The separate company snapshot tests port the complete `greenhouse_board_for`
lookup, including its exact `norm` dependency. `source-schema-company.py`
contains those selected functions; only the local YAML import binds a fixed
JSON shim and file reads consume the explicit snapshot. No YAML package, host
file or original initializer is loaded. A falsey company short-circuits before
reading data; truthy company requires `companies`, where null means a known
absent file and a list means the known present inventory. Lookup keeps ordered
first match, exact ATS, original board truthiness and Python string conversion.
The full lookup proof can retire only `greenhouse_board_for`; normalization is
dependency evidence, while prefill/definition wrappers remain nonretiring.
