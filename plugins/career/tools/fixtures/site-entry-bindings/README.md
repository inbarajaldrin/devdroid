These are isolated data fixtures. Python source is parsed as AST and must never
be imported or executed. `apply_workday.py` retains the entire original
`fill_my_experience` function as inert evidence, including uploads, skills and
links. The rendered command covers only current observed entry field bindings;
it claims no replacement for that whole function.

Render with `render_entry_bindings(Source(directory), 'workday')`. Install the
returned `files` under the adapter directory and expose its `entry_resolver`
descriptor at the platform layer. The hook owns rendered-file hashes and the
core owns consumption, chosen values and every browser action.

The public data command is `workday entry-bindings --helper resolve-entries
--context JSON --input JSON`. Context requires `profile` and explicit `answers`;
input is `{"page": CURRENT_OBSERVED_PAGE}`. The answer contains `version: 1`,
`groups` and `holds`. This command does not open a browser, fetch data, write a
DOM, or grant permission to fill or submit.

Exact site references must match complete native fields. Every field must have
exactly one current repeater-entry owner; every entry control must be covered.
Observed entries bind the chosen profile's prefix in source order; additional
profile items have no entry or field selectors until they are observed. An
explicit `observed_complete: true` on each current page repeater is required and
propagated to its binding. Equal profile and page entry counts never certify
completeness. An unknown control, missing entry, root ambiguity or legacy nth-only reference
holds the plan. An adapter maps source `company` to canonical `employer` with
explicit provenance. Conflicting values hold. Different supplied material jobs
require `entry_sources.work_history: "profile"` to select the chosen profile.

Source year slicing, scaled GPA and differing saved Field of Study answers
cannot be expressed by a scalar profile path. They hold until the caller
supplies an explicit projection supported by the core protocol. An end date or
current checkbox requires the chosen entry's explicit boolean `current` fact;
missing facts are never inferred. These holds do not alter the chosen profile.

Legacy ID/facts/root identity-hint variants are not currently bound, including
variants that also contain a selector.
They return `ADAPTER_ENTRY_REFERENCE_UNSUPPORTED` until an exact current native
locator is observed. The renderer never constructs a CSS ID selector or chooses
a root from those hints. These references are a conservative hold path, not a
claim that every legacy Workday page is operable.

The exact reviewed Workday `fill_my_experience` AST has no entry Save branch.
Only that canonical AST hash can produce `completion: {mode: "inline",
evidence: "...source and hash..."}`, and only for a current entry whose
`save_control` is explicitly null. This declares an inline completion contract;
the core must still read back every bound value before calling the entry
complete. A missing Save observation or a different source AST holds without
inferring inline behavior. A present Save keeps its actual observed descriptor
and receives no inline declaration. This proof applies only to the Workday
entry subset; it neither retires the whole function nor applies to another
provider.

Visible fields retain their source predicates even when the predicate is false.
The sole populated false-branch readback accepted by the renderer is native
checkbox `No` with write command `check`, a strict false profile boolean, and a
self-controller binding whose `item_path` equals `when.path` and `when.equals`
is true. A checked `Yes` is never cleared by an inferred rule. Other populated
inactive values return `ADAPTER_ENTRY_BRANCH_MISMATCH`.

Unknown or unconfirmed facts return `ADAPTER_ENTRY_FACT_REQUIRED` with their
exact `profile_key`, question `type`, observed `selector`, source `binding`,
native `field` and entry identity. Any hold prevents an actionable group plan;
the retained metadata lets the core ask a scoped question without inventing a
fact. Predicate facts are explicit booleans and use checkbox question type.

`native-work.html` is a loopback fixture for the generated public command and
the actual core Journey. It uses the original frozen Workday `FIELDS` reader.
The checkbox begins at native `No`; false facts retain an end date, and true
facts require one check followed by fresh observation after the fixture removes
the now-irrelevant date controls. No fixture constructs an entry mapping.

The missing-current Journey case starts without the profile leaf. A typed
boolean Questions target records a canonical phone `Yes`/`No` answer while
applying an actual bool to that leaf. Answering changes data only; a separate
explicit resume fills the corresponding branch. The fixture checks zero DOM
writes before that resume and no current-request creation throughout.

The source work loop reads `j['current']` for each work item, including the
compressed end-date branch. The renderer validates that required boolean for
all chosen work items before proposing an Add or fill. A later item's missing
fact identifies its profile path, index, observed group and source expression,
with no future entry or field selector. The lateral-unknown fixture verifies a
Questions hold with zero Add/fill activity and no pending action journal.

`entry_resolver.expected_steps` declares the original ordered `STEP_KINDS`
patterns, their source kinds and the entry aids. It is emitted only with a
recognized structural `page_kind` and the `FILLERS` link to
`fill_my_experience`; its evidence keeps the current unparser's source hash.
The first matching pattern decides the kind, so My Information takes precedence
over a later experience match. Only without a matching pattern may observed
entry aids establish the expectation. An expected experience step with no
observed groups holds, as does a collapsed or unreadable group.

Run `/tmp/career-schedule-test-venv/bin/python -m pytest -q
plugins/career/tools/test_site_entry_bindings.py` from the repository root.
The public-command proof uses the real pinned OpenCLI registry with fixture
data and a browser-free command. It makes no live account or site calls.
