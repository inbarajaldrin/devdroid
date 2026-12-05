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
Profile entries and observed entries must have the same count and order. An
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

Run `/tmp/career-schedule-test-venv/bin/python -m pytest -q
plugins/career/tools/test_site_entry_bindings.py` from the repository root.
The public-command proof uses the real pinned OpenCLI registry with fixture
data and a browser-free command. It makes no live account or site calls.
