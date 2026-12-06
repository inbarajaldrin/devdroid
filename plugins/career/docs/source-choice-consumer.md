# Source choices in application fill

An enabled field resolver with `choice_resolver` can resolve a source answer
against current native options. The Workflow planner retains the full source
decision and choice receipt on the fill row and review box. The existing full
fill, review and material digests bind these data to the current request; native
`choice_identity` is retained exactly as observed.

Explicit person mappings, application replies, personal saved answers, Ask Every
Time, prior user edits, human-completed controls and chosen documents take
precedence. A distinct observed value mapping also suppresses source queries.
Absent or disabled choice metadata keeps ordinary answer resolution unchanged.
Missing source facts continue through the existing Questions flow.

For an observed searchable native choice, fill uses the existing
`search_choices` primitive, reads the current page, and asks the same public data
helper to recompute the source decision and select an exact current label. The
raw decision must remain identical. The native `fill` selects that label and
clears the search buffer immediately, before another field can be queried. This
selection is not repeated by the ordinary write loop.

Before the query and after its fresh read, fill rechecks verified documents,
current material, Questions, saved personal answers, the prior review and the
helper's hashed closure. A new personal answer holds the old source selection;
resuming then plans with that current personal input. After the public matcher
returns, another whole-page native read must equal its input observation before
selection. These checks also run before selection. Fill requires the same owned
lease, URL, controls, terms and native field inventory. Only the target field's
search observations and options can change during the query. Selection may also
change its own selected value and identity; readback must prove the exact value
with an empty search buffer. Unknown controls, authentication, changed fields or
terms, duplicate normalized options, missing options, changed source decisions
and unsupported controls hold rather than inventing personal facts or labels.
The helper chooses using its ported matcher; Workflow contains no platform or
country matcher.

The target's raw `safety_fields` mirror receives the same narrow search/selection
projection only when its observed selector is exactly identical. All other
mirror properties and entries remain fixed, and native safety checks still run.
The reader's eight persisted semantic-rule keys can appear after classification;
comparison fills only missing keys from that invocation's captured rules.
Present semantic values remain part of the comparison, and raw safety mirrors
are never annotated with those meanings. The rules remain bound by the current
material digest.

A query is an actual native write. A helper-file or material change discovered
after it can leave one query and zero selections. This is not an atomic overlay
or rollback. The existing write grants, Q6 observations and final submit guard
remain the only native authority. Preview never issues final authority.

The supported search contract is a string native locator with
`write.command: inspect-choice`, `choice.requires_search` and a string
`choice.search_selector`. Plain text queries, root-bound searches, grouped
writer effects and missing search contracts remain technical holds. In-memory
proposal planning cannot perform a native search. The source's complete writer,
retry, polling, close and fallback behavior remains pending; no whole writer is
retired by this consumer.

Component proof (no Chrome):

```sh
python -m pytest -q plugins/career/tools/test_source_choice_consumer.py
```

After an exclusive fixture browser allocation, native proof uses only the
existing code-only cache and pinned OpenCLI:

```sh
CAREER_TEST_OPENCLI=/path/to/existing/pinned/opencli \
CAREER_CHOICE_CACHE_ROOT=/path/to/existing/code-only-proof \
  python -m pytest -q plugins/career/tools/test_source_choice_native.py
```

The native fixture uses the cached source port and original `form_page` field
references, an explicitly synthetic single-input searchable control with a real
placeholder, and synthetic local options. It is not an employer capture. A
separate negative retains the recorded multi-input proxy shape: the untouched
source rows contain an ungrounded `nth` reference and remain refused. Neither
source rows nor ownership checks are weakened to make these shapes agree.
Its positive case creates a fresh fixture-person current request and invokes the
existing request-aware final guard in dry-run mode, leaving the request pending
and dispatching zero Submit actions. Mutation cases check one query and zero
selection or Submit. No original Python source is executed, and no employer,
account, service or nonlocal site is contacted.

Public command arguments are persisted before execution in each test workspace's
`public-data-attempts.json`; exit status and full stdout/stderr are appended.
`native-io.json` similarly retains native arguments, results and errors.
`native-proof.json` records the final observed effects, source receipt, saved fill
and review. These are fixture records, not live-account evidence.
