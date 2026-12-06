# Optional links reader parts

`site_entry_bindings.link_reader_parts(source, site)` returns `observation_transform`, `reader_extension`, `evidence` and `pending`. Both parts are absent for a nonapplicable site or an unrecognized/unsupported reader closure. Malformed source files also retain the shared source parser's typed refusals. A caller must inspect pending rather than install a fallback.

This is a reader/DATA interface. It does not install an adapter descriptor, register a converter call site, activate Workflow, resolve person answers, perform Add/fill or change request/grant authority. `render_link_bindings` retains its existing DATA behavior; the original fixture and source-proof files remain byte-identical.

## Source and composition

Both interfaces use the same fresh full-module/stdlib-shadow/pure-closure gate. Reader parts additionally require the exact original `STATE` and the complete `_page_program` lexical closure. The old DATA-only inert fixture has no STATE and cannot supply reader parts. The separate `fixtures/link-reader-parts/workday_page.py.txt` adds that original literal under a separately recognized structural environment. It is parsed only, never imported or run. Reader-specific pins record STATE in addition to the original six JavaScript literal references, with original-source and reduced-fixture identities distinguished.

The observation transform invokes the gated literal ADDS and OPTIONS expressions exactly once inside the existing PRELUDE scope. Existing STATE/FIELDS remain the existing program's reads. Raw results, including open options, order and all reference facts, appear at:

    page.site_state.entry_observations.links = {
      version: 1, adds: [...], options: {...}, evidence: {...}, holds: []
    }

No missing/open observation becomes an empty list. A conflicting carrier raises a typed observation refusal. Original state properties, including raw `form_fields`, are not rewritten.

Composition uses existing private functions only, explicitly and without a default call site:

    parts = link_reader_parts(source, 'workday')
    # Check parts['pending'] and require both parts before composing.
    observation = _page_program(source, 'workday_page',
        _observation_transform=parts['observation_transform'])
    reader = _extension(observation, reader_extensions(parts['reader_extension']))

No importer file changes are included. A future production composition/installation requires its own coordinated integration.

## What the extension attests

The extension reuses the shared DOM-root utilities, structured discovery and value-free native observer. Its input native inventory is GIVEN by the caller. It checks that the current DOM agrees with that inventory; its output never supplies a missing repeater. The first supported shape requires:

- One named, already-discovered, nonempty document-root group in one native form, with uniquely named existing entries.
- Every row completely owned by one supported scalar input; source, native and DOM values/references agree. The current DOM tag and normalized `.type` must exactly match the given scalar kind: textarea/textarea or input/text|url. A source `widget: text` cannot turn an email/tel/number input into a native text contract. Extra rows/fields are not trimmed.
- The first source-matching Add is exactly the existing unique enabled native button, belongs to that form/group, is not final/submitting/formaction/personal/inactive, and is present in the full native control inventory.
- Each existing row explicitly has a null Save control, and actual shared discovery agrees. No extra in-group action or Save is inferred away.

On success, only that existing group's `observed_complete` and Add's `non_submitting/evidence` observation annotations are set. The carrier records exact group/entry selectors and source-proven inline mode. `observed_complete` concerns inventory, not entered facts. Inline mode still requires actual native readback from a future consumer. These are not permissions, readiness or actual mutation receipts.

Absent/mixed/zero-entry/ambiguous/unowned/unsupported observations append typed `ADAPTER_LINK_OBSERVATION` holds to the carrier, leaving native groups/actions unchanged. The future consumer must honor these holds even if input metadata already claimed completeness. All fields, controls, entries, unknown/authentication flags, text and existing raw state remain intact. Credential values are not copied into attestation metadata. Raw ADDS/OPTIONS remain available when structural attestation is held.

## Frozen execution boundaries

There is no configurable read-mirror/path evaluator or counter/transition-valid status. Raw STATE.form_fields remains an observation. Two independent read captures are not an accepted Add transition. Any future count exception requires two actual complete observations, matching full inventories and an independently verified exactly-one-row effect; otherwise it holds. This interface accepts no body/state delta.

`structured_fields.act_repeater` has a separate eval-boolean then stock-click boundary. Reader attestation does not make Add atomic or remove that DOM TOCTOU. Strengthening the same generic action method and proving it is required before a links Add journey. Populated dedicated-field policy, person precedence, Workflow integration, close_lists, zero-entry Add, multiple growth, source failure continuation and whole-fill_links retirement remain outside this milestone.

## Pure proof only

The three explicit nodes manually compose the actual importer hooks and normalizer, then evaluate admitted read-only JavaScript in a Node DOM-API stand-in. Native inventories are supplied fixture DATA, not a claim of actual browser discovery or an employer DOM capture. The stand-in has no browser, driver, network or writer; attempted DOM mutations fail. The shard bans reader/journey fixtures, including dynamic getfixturevalue, and permits child processes only for its fixed Node VM script. Original Python source modules/initializers/drivers/writers never execute.

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_link_reader_parts_data.py::test_exact_source_gate_and_existing_composition \
  plugins/career/tools/test_link_reader_parts_data.py::test_raw_observation_contract \
  plugins/career/tools/test_link_reader_parts_data.py::test_attest_existing_inventory_only \
  --tb=short
```

The first node checks source/current-AST/stdlib/late-build drift and pristine old DATA output/file identities. The second checks literal raw captures and read counts with empty/open options and independent supplied row inventories. The third checks exact ownership and preservation, typed unsupported cases, visibility/ancestor/form changes and the private credential sentinel. No native operability, actual site coverage, mutation safety or whole helper completion is credited by these tests.

The focused scalar-kind matrix can be run separately with the same hard fixture/process bans:

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_link_reader_parts_data.py::test_scalar_dom_kind_matches_given_contract --tb=short
```

It distinguishes current textarea/input properties, default input.type from an absent attribute, and email/tel/number mismatches. Input[type=url] remains held by the existing pinned source FIELD contract; the kind check does not add that source capability.
