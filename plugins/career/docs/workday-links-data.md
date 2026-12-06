# Ordered links as DATA

`site_entry_bindings.render_link_bindings(source, 'workday')` emits an opt-in public OpenCLI `link-bindings` read command. It derives the ordered scalar-link subset of the reviewed Workday `fill_links` AST. It does not install an entry resolver, activate a Workflow consumer, dispatch a browser action, or establish application readiness.

The generated command and `entry_plans.plan_entries(..., collection=packet)` are the same entrances used by the protocol tests. `collection=None` retains the ordinary work/education branch. The existing `_after` implementation is unchanged and validates repeated-row Add/fill effects. Neither module performs browser IO. The caller must journal `{**result['progress'], after: result['next']}` before an external action and pass a fresh complete observation on return. An unobserved effect holds; its action is never proposed again.

## Inputs and output

The public command accepts `--helper resolve-links --context JSON --input JSON`. Context contains:

- `profile`: the actual profile object, retaining original `contact.linkedin`, `contact.github`, and `contact.website` paths.
- `effective` (optional): already-resolved person value DATA keyed by those original paths. Values may be scalars or the existing `{value, confirm, ...}` fact objects. This is not an authorization receipt. The later consumer is responsible for actually resolving person answers, explicit mappings and reservations before invoking the projection. Confirmation-bearing or `Ask me every time` effective facts hold before allocation.

Input contains:

- `page`: the complete current native page, including `fields`, `site_fields` and `repeaters`. `site_fields` retain the source FIELDS observation order, values and actual input refs. Each source FIELD value must agree with the matching native value; missing/stale source values hold. Native controls/unknowns must not be removed to manufacture coverage.
- `adds`: explicit source ADDS observation data, including exact `ctx` and `ref`; an observed empty list is distinct from missing data.
- `options` (optional): source OPTIONS observation containing the actual `options` list. Add needs an explicitly observed empty list. Missing/open list data holds at the Add boundary; this slice does not close it.

The returned packet is `version:1, kind:'ordered-scalars'` with:

- `sources`: ordered `{id, label, source_ref, value, meta}` records;
- `dedicated`: exact `{source_id, selector}` standalone bindings;
- `rows`: every source URL row as `{selector, group_selector, entry_selector}`, including rows whose values are unrelated to any profile fact;
- `groups`: complete native group references, explicit inline evidence and the first source-matching Add reference;
- `eligible`: the source's website/link entry guard, `list_state`, source/closure `evidence`, and typed `holds`.

The packet contains associations, not actions or callbacks. A complete original page is still required separately by the planner. The generated adapter resolves only unique document-root input references in this slice; nth-only, rooted and ambiguous references remain holds. No URL host or label guesses select a profile value.

Call the pure planner with `plan_entries(page, profile, {}, collection=packet, progress=previous)`. It returns the existing `version/status/next/progress` envelope plus `reason` and `coverage`. `coverage.scope` is always `collection-only`; associations retain semantic source IDs, exact physical ownership, values and whether they were filled or already set. Several semantic IDs may reference one physical row after exact-value reuse. Preserve-only rows remain explicitly listed; their observed values are not new profile facts or a readiness claim. The supplied profile is never rewritten and no `profile.links` array is invented.

`next` is at most one existing `fill` or `add` action. A standalone dedicated fill has `group_selector: null`. Actions retain original scalar `profile_key/profile_path`, source ID, raw-source digest and full effective-source digest. Repeated effects use the existing `_after` Add/fill postconditions; the nongroup fill check requires exact readback and unchanged other fields/repeaters. Caller progress uses the existing `saved/after` envelope with an explicit collection digest/retained associations. There is no new ledger. The raw source and effective choices cannot change during a pending effect; retained associations cannot migrate between physical entries.

`status:'complete'` means only that the nonempty collection's represented semantic values have exact current readback. It does not mean the form, request or application is complete. `status:'noop'` with `no-desired-values` or `section-absent` explicitly preserves the source's absence semantics without inventing completion. Typed `ENTRY_PLAN_HOLD` is never a successful unsupported effect.

## Source binding and precedence

Literal order is LinkedIn, GitHub, Website from `fill_links`; values use the SAME purity-gated detached `pval -> apply.pget -> apply.pnode` operation. The generic `@links` URL resolver is a different single-value operation and is not substituted. AIDs, original source paths, entry-context guard and Add context list are extracted only after recognizing the complete parsed environments. Fresh `Source` instances prevent a previously cached AST from blessing later file changes. The existing module-binding, stdlib-shadow and pure-closure gates are reused. No original module, initializer, browser helper or source program is executed. The generated Python process emits only the three reviewed pure value helpers plus product DATA projection code.

`fixtures/workday-links/source-pins.json` records raw e413 source module hashes, selected canonical AST/source-line pins, literal JS hashes, and the inert fixture hashes. Production recognition admits the exact reviewed structural module shapes; fixture recognition admits the explicitly separate inert reduced shapes. Original and reduced raw module hashes are not presented as identical. The reduced `.py.txt` fixtures retain the exact relevant source function/literal ASTs; tests copy them as parser input, never import them.

The dedicated LinkedIn branch produces a fill only for a blank, supported native field. A populated field, equal or conflicting, holds pending the separate source-write-policy consumer. This does not install a new unconditional-write default or override a person choice. Repeated rows use source-order exact URL reuse first, otherwise first-empty in observed source order, otherwise one proven Add. Physical rows are never assigned merely by profile index. No URL normalization or input trimming changes allocation. Multiple exact matches establish presence but this bounded identity contract refuses to invent one association.

## Evidence and limits

`test_workday_links_data.py` exercises the actual public `SiteAdapters.invoke` -> installed OpenCLI command -> generated DATA operation -> real planner. Its controlled snapshots follow this sequence: blank dedicated LinkedIn, early Website exact match, unrelated populated row, missing GitHub requiring one Add. Expected actions are LinkedIn fill, one Add, GitHub fill, then Website reuse with zero rewrite. Every unrelated field and the original profile remain unchanged. The fixture transitions are supplied observations, not a replacement browser executor or employer DOM capture.

Other cases cover aliases/effective person values before allocation, first-empty order, omitted/absent semantics, full-inventory unknown/authentication stops, reference/ownership ambiguity, source module/closure changes, cached-AST drift, stdlib shadowing, pending readback and outside-field changes, single-row Add growth, and retained owner identity. An AST control pins the unchanged ordinary branch and `_after`; existing pure entry tests cover their behavior.

Still unsupported: zero-entry Add, multiple-row growth, newly added nonblank rows, open-list Escape/outside-heading closure, source failure continuation, populated dedicated write-policy effects, source refs without exact native identity, and mixed/partial/unowned/unknown row structures. These produce holds, not whole-helper retirement. Native filling, grants, current-request checks, Workflow dispatch, final comparison/submission, and policy consumers are not implemented or proven by this DATA slice.

Run the pure/public proof and existing pure entry controls without Chrome:

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_workday_links_data.py plugins/career/tools/test_entry_plans.py plugins/career/tools/test_site_entry_bindings.py -k 'not generated_ and not actual_journey' --tb=short
```

No source catalog or audit status changes accompany this feature.
