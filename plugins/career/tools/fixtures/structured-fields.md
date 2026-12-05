These are synthetic structural reductions, not captured DOM or live verification.
No personal values, source screenshots, job URLs or application records are included.

`recorded-structured-fields.html` reflects the split month/year inputs documented
in `harness/tools/workday_page.py` (FIELD and set_date), and repeated numbered
education/work entries with Add Another shown by the read-only NVIDIA and Thales
records. Local provenance under `~/Documents/Career/applications/`:

- `nvidia/2026-10_phd-research-intern-generalist-embodied/form_fill.json`
  records repeated jobs with start/end dates, repeated schools, catalog choices.
- `thales-alenia-space/2026-11_internship-closed-loop-orbital-rendezvou/`
  `form_fill.json` and `workday-step-2.png` show repeated Education entries,
  separate year-only From/To fields, Field of Study chips and Add Another.

The fixture retains dateSectionMonth-input/dateSectionYear-input as provenance
markers only. Discovery never uses those attributes. Grouping markup and ARIA
labels are synthetic, explicitly named semantic equivalents: the recorded JSON
and screenshot do not prove the original DOM's accessible labels or ancestry.
Year-only pairs deliberately remain native fields. The source's automation-ID
recipes are not copied into the core. Its historical live-verification statements
are not verification of these helpers.

Entry Save is a separate invented test contract. Neither screenshot nor button
wording establishes non-submission. Tests grant evidence only after inspection
of their own local event handlers. No Workday or SmartRecruiters live checks
were performed; final-review verification remains deferred to switch-over day.

Integration contract:

- Evaluate `structured-page.js` as a function within the native reader, before
  iterating native fields. Pass `queryAll(css, scope)`, `visible(element)`,
  `selector(element)` and `label(element)`. `root` defaults to document.
  `humanOnly(element)` can supply native/persisted human stops; additionally
  union native human stops for every consumed part and context into its field.
- The return is `{fields, handled, repeaters}`. `handled` is an array of actual
  DOM elements, so consume only those identities. Preserve native unknowns,
  safety fields, unrelated inputs, labels and guarded-submit comparisons.
  Run the native reader's duplicate-name section qualification after merging.
  Date values are exactly YYYY-MM/YYYY-MM-DD, empty string
  when empty, and null with `date_parts_valid:false` when partial/invalid.
  Do not coerce partial values to a valid date or infer a person's date facts.
- Call `write_date_parts(browser, field, value)` from the core fill dispatch for
  `write.command === 'date-parts'`. It uses `_field`, `_command`, `wait_settled`
  and the core exact comparison policy. The parent must extend guarded submit
  to re-read the same composite contract before enabling final submission.
- Repeaters have selector/name, entries with selector/name/field_selectors and
  optional save_control, plus add_control. Discovery marks every candidate
  `non_submitting:false,evidence:''`. A reviewed observed contract must provide
  exact `non_submitting:true` and nonempty evidence. `act_repeater(browser,
  repeater, 'add')` or `act_repeater(browser, repeater, 'save', entry=selector)`
  re-reads the exact contract, verifies native button scope, clicks once and
  settles through the core. Add must create exactly one entry; Save must retain
  its entry and remove/disable its Save. Other entries must remain unchanged.

Prompt/search extension needed in the existing `_inspect_choice` entrance:
the recorded source documents search-only lists, hierarchical prompt options,
and Enter automatically creating a single selected chip. The current entrance
refuses an active search and selects a flat exact catalog option. A faithful
extension needs an observed `search_selector`, selected chip identities separate
from search text, `search_commit` (explicitly observed Enter or button), query
readiness/loading/no-results, and per-option stable identity, selector, parent
identity and whether it is a branch or selectable leaf. Cascades must re-inspect
after each branch click; an automatically created chip must match an exact
inspected identity before counting as an answer. No second prompt implementation
is included. Stock keys/clicks and the core safety/choice URL checks stay in use.
