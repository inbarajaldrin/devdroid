The prompt fixture is a synthetic structural reduction, not captured DOM or live
verification. Read-only provenance: `~/Documents/Career/harness/tools/workday_page.py`
PRELUDE/FIELD/OPTIONS, `_after_search` and `pick_multiselect`, plus the NVIDIA and
Thales application records identified in structured-fields.md. The source records
an external options overlay, nested promptOption/menuItem/promptLeafNode wrappers,
searchBox, selectedItem chips, cascading prompts, and Enter creating a single chip
without showing options. No source algorithm or site selector is copied into the
helpers. All values in this fixture are synthetic. ARIA ownership, stable data-key
identities, data-kind and observable data-path are invented instrumentation; the
recorded source does not prove those relationships or metadata on actual boards.

`prompt-page.js` is a pure function over a binding to observed DOM nodes:

```
({root, search, popup=null, chips, options, path, commit=null,
  noResults=null, ownershipEvidence='', visible, selector, label,
  humanOnly=()=>false, context=''}) => ({field, handled, unknown})
```

The root must be the named widget, not the whole form. The search must belong to
it. chips, options and path are required arrays representing complete observations
(an empty array means observed empty, not unknown). The external popup needs aria-controls ownership or explicit reviewed
ownershipEvidence. chips are `{element,key?}`; options are
`{element,key?,kind:'branch'|'leaf',non_submitting,evidence,human_only?}`.
Only actual click targets belong in options; ancestor wrappers and selected chips
are not extra options. Duplicate visible labels/keys/targets refuse discovery.
`path` is an independently observed list of `{label,key?}` branch identities;
never manufacture a child path just because a click was attempted. Unknown kind,
ownership, identity or child ancestry requires a reader extension before action.
Hidden IDs are optional: null means only an exact unique visible label is known,
and null must match null at chip readback. Do not invent hidden catalog keys.

The returned field uses `write.command:'inspect-prompt'`, `compare.mode:'exact'`
and ordinary choice.search/search_selector/live/ready/loading metadata.
Top-level `choice_identity` is the selected `{label,key}` array, identical to
`choice.prompt.chips`; persist and verify this stable readback in rows and submit.
`choice.inspected:true` keeps it out of automatic flat `_inspect_choice` reads;
the parent must dispatch its explicit command and keep flat searching in
`search_choices`. `choice.prompt` supplies root/popup selectors, page_url,
observed path, chips, ownership_evidence, no_results, and optional commit.
`handled` contains actual DOM elements, including the root, search, owned popup,
option and chip nodes. Preserve all unrelated native fields and unknowns, and
union native/persisted human stops for the root, search and every consumed node.
Consume identities, not descendants: including the root lets composition replace
an existing composite with the same selector instead of appending a duplicate.

`choose_prompt_option(browser,field,option)` requires the exact freshly read
option object with explicit `non_submitting:true,evidence`. It clicks once through
`_command`, settles through the core and re-reads through `_field`. Branches must
extend the observed path by exactly one identity without changing chips; leaves
must append exactly one expected chip and clear the search buffer. Each branch
needs a fresh read before the next choice. No label splitting or fuzzy matching.

`commit_prompt_search(browser,field,expected_chip)` takes a field after core has
filled its search buffer. commit must be
`{command:'keys',key:'Enter',search_selector,non_submitting:true,evidence}`.
It verifies focus and ownership, presses Enter exactly once, settles and requires
exact chip readback. `verify_prompt_commit(browser,before,expected_chip)` only
verifies an automatic chip after the parent's search; before is the pre-search
field snapshot. expected_chip is `{label,key?}` from an approved exact answer.
The pinned stock fillText backend internally attempts a fallback when native
input verification fails. An input-triggered auto-commit can therefore produce
duplicate chips; the reader refuses those rather than claiming success. The
successful fixture follows the recorded source's Enter-triggered chip behavior.
Neither helper fills, searches, inspects a flat catalog, deletes chips, retries a
failed action, or treats a query as an answer. Wrong/multiple/autocommitted chips
cause refusal and remain visible for review; no compensating delete is attempted.

The helpers rely on the existing browser `_field`, `_safe`, `_command`, `read`
and `wait_settled` boundaries. Core safety observations and guarded submit remain
authoritative. Actual Workday and SmartRecruiters final-review checks remain
explicitly deferred to switch-over day.
Final review and guarded submit must compare the exact chip identity array as well
as the field value; the semicolon-joined display value alone does not establish
which chips are selected.
