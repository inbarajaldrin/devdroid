# Workable preparation context

The account-free `source-schema` command accepts an explicit preparation packet
only for Workable, only with the recognized source closure, and only in the
prefill phase:

```json
{
  "url": "https://apply.workable.com/example/j/ABC123/apply/",
  "phase": "prefill",
  "prepare": {"version": 1, "ctx": {"live": true}}
}
```

Pass that JSON as `--input` with `--helper core-schema` through the existing public
OpenCLI command. The same detached shortcode helper, public `api_fields` parser
and public request transport perform the read. No second fetcher is installed.
Without `prepare`, existing command inputs, results and fetch behavior continue
unchanged. Other sites and phases cannot use this packet.

The source's context transitions are preserved within the declared DATA domain:

| Input context | Fetch | Post-context |
| --- | --- | --- |
| Missing/null `api_fields`, absent or Python-falsy `live` | None | Preserve missing versus null; assign empty `api_required` |
| Supplied `api_fields: []` | None | Preserve the supplied list; assign empty `api_required` |
| Supplied normalized fields | None | Preserve fields and compute required IDs |
| Missing/null fields, Python-truthy `live`, recognized shortcode | One public read | Assign the returned fields or null, then required IDs |
| Missing/null fields, Python-truthy `live`, no shortcode | None | Assign null fields, then empty required IDs |

Python truthiness includes empty arrays and objects as false; nonempty arrays,
objects, nonzero numbers and nonempty strings as true. A string `"false"` is
truthy. There is no unconditional fetch or URL fallback. Unavailable responses
do not trigger a retry.

The result keeps the existing definition shape and adds:

```json
{
  "prepare": {
    "version": 1,
    "ctx": {"live": true, "api_fields": null, "api_required": []},
    "assigned_keys": ["api_fields", "api_required"],
    "api_required_encoding": "unordered-set"
  }
}
```

`assigned_keys` means source assignments, including an assignment whose value is
already equal. It does not mean value differences. `api_required` is a unique,
deterministically ordered JSON array encoding the source set. Unrelated context
keys and nested data are retained. Input objects are never mutated by the API.
`evidence.preparation.definition_origin` is `caller-supplied`, `public-fetch`, or
`none`; `evidence.attempts` records exact public requests. A failed public read
still has `public-fetch` origin. A supplied empty list is an available empty
definition. Missing/null context without a successful read has unavailable
`fields:null`, rather than an invented empty definition.

The supported context is finite JSON with string object keys, without cycles or
native objects. Integer-valued numbers must remain within JavaScript's exact
integer range, ±9007199254740991; unsupported values refuse before any public
request rather than silently rounding context. JSON number spellings such as
`0.0` and `0` have the same numeric value. Supplied `api_fields` must be null or a
normalized array: unique nonempty string `id`, boolean `required`, optional
string `label`, string-list `options`, and string/null `type`. Other row metadata
is retained. Unsupported supplied shapes refuse before fetching, including
otherwise falsy scalar fields. Those native-Python cases are outside this DATA
domain, so this slice does not retire the arbitrary-domain source function.

## Consumer

```python
schema = ApplicationSchema(knowledge, record, observed_url,
    phase='prefill', prepare_context=context, adapters=adapters)
post_context = schema.prepared_context
page = schema.observe(observed_page)
```

The optional keyword forwards the exact context and exposes a detached
`prepared_context` with `api_required` restored as an actual local Python set.
The opt-in binding/signature includes a digest of exact preparation inputs and
the complete post-context. Changing unrelated context or missing/null presence
cannot reuse an older capture. Ordinary calls have no preparation binding and
keep their existing identity. Preparation cannot be supplied implicitly through
resolver input defaults.

The consumer derives the expected assignment branch from the original context;
returned assignment labels cannot exempt supplied fields from comparison. The
post-context, normalized definition, availability, read count, provenance and
required ID set must agree. Only the recognized Workable descriptor advertises
the closed preparation packet, conditional on `phase: "prefill"`; other schema
descriptors retain their existing input schema.

The existing consumer alone binds definition requirements to actual native
names, retains native requiredness/locators/options, and checks coverage and
verified values. Its unavailable and `require_coverage` behavior is unchanged.
Caller context proves no browser readiness, native completion, user approval,
grant or current request. No Workflow, browser writer or final guard is changed.

## Bounded proof

```sh
CAREER_TEST_OPENCLI=/path/to/@jackwener/opencli \
CAREER_WORKABLE_CACHE_ROOT=/path/to/existing/cached43 \
python -m pytest -q tools/test_workable_preparation.py
```

Fixtures invoke the actual pinned public runner with only the external HTTP
response injected. The actual SiteAdapters and ApplicationSchema consumer bind
synthetic current-page dictionaries; no browser is started. The optional cached
case reads only the existing source AST/text and does not import originals.
These tests are DATA/context and requiredness proof, not native Workable
operability, whole questions/upload/Add-group/pacing proof, or catalog evidence.
