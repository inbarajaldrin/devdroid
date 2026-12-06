# Source information policy consumer

Field resolver version 2 is an explicit DATA opt-in with exactly:

```json
{"version":2,"arguments":["--helper","resolve-field-policy"]}
```

The descriptor also retains its selected company layer, hashed helper files and
context schema. Version 2 applies only to `field_resolver`, not entry/schema
resolvers. Unknown descriptor fields and other argv prefixes refuse. Version 1
resolvers remain unchanged. Shipped Workday descriptors still select version 1;
installing this consumer does not activate a policy or request a browser action.

`Workflow.adapter_answer` uses the classified field for scoped personal-answer
projection but sends the exact untouched target from the current `page.fields`
to the strict helper. Classification metadata is not substituted for native
observations. The helper must return version 2 with the complete typed
`write_policy: {version:1, spec:...}`. Raw wanted value, alternatives, confirmation,
source and other spec metadata stay together; they do not authorize a writer.

Explicit person mappings, Questions replies, cached choices, Ask Each, prior
edits, human-completed values and chosen materials suppress this source policy.
Their ordinary existing paths remain available. Source confirmation or missing
facts remain missing rows and Questions, including the unconfirmed Mobile phone
default. A technical checkpoint cannot confirm a missing source fact. Source
preferences do not become immutable safety restrictions.

The first supported native operation is plaintext (`text`, `textarea`, `email`,
`tel`, `url`, `search`) with exactly `write.command: "fill"`. Cascade, `type`,
choice controls and compound writers refuse with
`ADAPTER_INFORMATION_UNSUPPORTED`; they never flatten into a generic selection.

For `only_if_empty`:

- Any nonblank observed string causes zero writes. A documented core comparison
  against the known wanted answer establishes sourced readback. No source
  matcher, alternative guessing or platform formatter is copied into Workflow.
- An unmatched or unexplained retained value stays in `row.value`, with the raw
  source value in `row.wanted`. It remains missing and unverified, has no claimed
  profile provenance, and reaches Questions even if the field is optional.
- A blank or whitespace value calls the SAME browser entrance with
  `only_if_empty=True`, then reads fresh native evidence. Conditional behavior
  requires the separately reviewed conditional-text-fill API; no fallback writer
  is installed here. An ordinary source text spec without this flag uses the
  existing default fill API.

The full response, native before/after observations and material fingerprint are
retained on `row.source_information`. Existing whole-fill and whole-review
digests include that receipt. Approval projection and request-ledger code are
unchanged; no receipt creates approval or submission authority.

Coverage and policy helper calls fall inside the same source/material/person,
application and browser-lease freeze. Fresh full-page reads are compared after
helpers and immediately before writing. Only the existing eight known missing
reader semantics may be supplied from the frozen classification rules: scope,
meaning, profile_key, disposition, resume, material_role, subject and value_map.
Present semantics stay authoritative. Safety fields, source fields, unknowns,
terms, controls and all other observed page data remain in the comparison.
Late personal answers, helper-byte changes, altered values, unsafe observations
or lease changes hold before the write. Post-write source/context and native
readback are checked; an unknown native outcome is not retried.

After a source write, the complete page must match the frozen pre-write frame
with only that exact native value and its proven existing safety/source mirrors
updated. The source mirror is the unique container AID already proved by the
policy helper. All IDs, locators, roots, references, unknown properties, terms,
controls and other fields remain unchanged. A conditional write also retains
its exact verified locator/type/value receipt. Unconditional source text writes
use one existing captured browser lease view for both fill and fresh readback.

The final read remains bound to the last verified whole frame and context.
While a source-information receipt is active, ordinary mixed writes support
only simple plaintext fills, with their exact native/safety and literal observed
source-locator value mirrors accounted for through the same comparison. No
label matching or inferred source ownership is used. Compound mixed operations
hold before their dispatch; ordinary version 1 paths remain unchanged. All
fresh reads recheck material, source, personal answers, record and parent lease
before producing verified rows.

## Component proof

```sh
CAREER_TEST_OPENCLI=/path/to/@jackwener/opencli \
python -m pytest -q plugins/career/tools/test_source_information_consumer.py
```

Tests execute the real pinned public helper, Workflow, Questions and existing
CurrentRequests snapshot/digest code. The conditional browser is explicitly a
Python component model. It models the pending API and negative/unknown outcomes;
it does not prove actual DOM resolution, native expected-value CAS, site grants
or native atomicity. No Chrome is launched. Native CAS and an actual guarded
application journey require a later explicit browser allocation. No original
program executes, default resolver changes, catalog stamp or whole My Information
step retirement follows from this component slice.
