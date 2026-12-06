# Importer-built material bindings

`source_material_bindings` proposes the frozen registry used by
[`SourceMaterials`](source-materials.md). It consumes the reviewed migration
plan and the importer's existing copy observations. It performs no copies,
directory scans, source execution, policy activation, settings writes or
application preparation.

```python
import source_material_bindings as bindings

# source_and_backup is the existing migration._verify return value;
# mapped_copies is the existing migration._native return value.
observed = bindings.verified_copy(
    plan,
    backup_path='.private/backups/ATTEMPT/source',
    **source_and_backup,
    mapped_observations=mapped_copies,
)
proposal = bindings.preview(
    transaction_root, plan,
    copy_observation=observed,
    source_module='harness/tools/apply.py',  # Native layout: tools/apply.py.
    policy=plan['adapters']['conversion']['proposed_source_policy'],
    readset=raw_reviewed_readset,
    records=[{'source': 'harness/data/postings/ID.json',
              'active': 'data/postings/ID.json'}],
)
```

The source and backup observations are the inventory lists already computed by
`migration._verify`. Both must equal `plan.files`. Each mapped observation is:

```text
{source: mapping.source, target: mapping.target,
 source_row: exact original plan.files row,
 files: actual target observations}
```

For a directory, `files` is the existing `inventory(copied)` list, with paths
relative to that copied directory. For a singleton, it is one row with
`path: ''`, `kind: 'file'`, and the actual target's `mode`, `size` and raw
`sha256`. The importer can reuse its existing checksum and stat the target for
size/mode. A source-row hash alone is not a target observation. Directory
observations can contain prior merged mappings; those extra entries do not
gain origins. Every admitted file is derived forward from its own original row.

`verified_copy` is pure. It calls the importer's shared destination-collision
checker and validates these observations without reading any paths. Its frozen
`CopyObservation` holds a copied serialized snapshot, so caller mutations do not
change it. This proves correspondence of the supplied observations, not an
independent filesystem attestation. The trusted importer remains responsible
for capturing actual observations at its copy boundary. Neither a JSON marker
nor this receipt grants application authority.

## Bounded evidence reads

`preview` reads only the backed-up source module and the explicitly listed raw
and normalized records. It reuses the host owner's guarded relative-file reader.
It does not rehash current material payloads or scan a multi-gigabyte backup.
Runtime `SourceMaterials` checks current bytes when selection is demanded.

The module's raw bytes must match both `plan.files` and the reviewed policy's
`source_files['apply.py']`. The policy must equal the proposal already covered
by `plan.digest`. The readset raw hash must match both its reference and the
policy's artifact closure. AST inspection verifies the gated root assignments
and exact symbol hashes without executing the original module.

The recognized roots are `HERE = source-module.parent`, `HARNESS = HERE.parent`
and `CAREER = HARNESS.parent`. In a harness import, CAREER equals `plan.source`.
In a native import, CAREER equals `plan.source.parent`; index keys therefore
include `plan.source.name/`. The native index's structural parent directory
does not prove anything about siblings outside the copy. Negative lookup
coverage is limited to the copied source namespace and its private backup.
Original CWD and HOME remain explicit unbound labels, with no host defaults.

The builder emits source index version 2 with exactly `version`, `root_namespace`,
`files`, `directories` and `opaque`. Each opaque entry retains its original
relative identity and `{kind: 'symlink', target: RAW_LITERAL, mode: INTEGER}`
from `plan.files`; native entries include the source-directory prefix. Targets
are not traversed. The shared host guards these identities before positive or
negative lookup, even after a backup link is deleted. Raw parent traversals,
possible case/Unicode aliases and globs overlapping opaque identities hold.
The copied-source negative capability remains available for unrelated exact
negative queries; an opaque entry does not disable all negative coverage.
The private evidence also retains every opaque inventory row. An opaque entry
inside an active mapping is a typed refusal before mount admission, consistent
with importer preflight. Unknown original entry kinds are a typed refusal.
The host continues to accept existing exact version-1 indexes.

The complete raw source inventory supplies initial hashes and directory
identities. Reviewed mappings supply active destinations forward through the
existing importer mapping helper. No destination-prefix reversal, filename
matching or equal-hash identity inference is used. The completed registry and
index pass the public shared `validate_binding` validator.

## Record provenance and unresolved inputs

Each record reference identifies the original input path and the actual
normalized `data/postings/*.json` path. That path must be the input's reviewed
forward destination. Both records are read, the backup bytes are checked against
the plan, and posting IDs must agree. Evidence retains the raw input path,
SHA256, size and version, actual active record SHA256, and links for every present
`materials.resume_pdf`, `materials.portfolio_pdf` and `materials.resume_source`.

An absolute original literal can link to its exact indexed origin. Its current
active value must still equal that literal or the origin's forward logical path.
The harness importer's existing `applications/...` workspace alias is also
accepted, only for the exact reviewed `applications` → `data/applications`
mapping and the same absolute original's `applications/...` relative identity.
It is derived forward from that original, without reversing destination prefixes.
Otherwise it stays unresolved. Relative original paths and home references stay
unresolved: the builder does not reproduce the source's CAREER/HARNESS/CWD
selection order. They retain `origin_id: null` and a typed pending entry. The
current host holds if such a record branch selects an origin without proof.
An unused unresolved field does not manufacture a positive link or prevent the
compiled source from taking an explicit independent argument branch.

## Proposal artifacts

The return value is:

```text
{files: {root-relative-path: raw-SHA256},
 artifacts: {root-relative-path: UTF8-JSON},
 proposed_binding: {path, sha256}, pending: [...]}
```

Artifacts are the source index and record/copy evidence under
`.private/backups/ATTEMPT/`, plus the binding under
`.private/material-source-bindings/`. The index reference hashes its exact raw
serialized bytes. Preview returns their contents without creating files.
The importer owns publication inside its existing transaction and a separate
reviewed decision to use the proposed binding; this module enables nothing.

## Migration transaction

The confirmed migration transaction captures the existing `_verify` and `_native`
return values. After adapter conversion exactly matches the reviewed receipt,
it uses them to build metadata for a recognized `proposed_source_policy`. The
module path comes from the reviewed material-relative `source_tools` declaration:
`harness/` is prepended only for a harness layout. There is no inferred source
module when the converter proposes no policy. A claimed policy with a missing
original module declaration refuses before carry.

Record references come forward from the reviewed original inventory and mappings
to `data/postings/*.json`. The builder reads only the backed-up module, staged
readset and explicit original/current records. Copy observations are reused;
this step adds no source inventory scan or material-payload hash pass.

The journal's optional `source_material_bindings` field contains:

```text
{status: 'staging' | 'proposed', files, proposed_binding, pending}
```

Artifact paths must be new private paths and their UTF-8 bytes must match the
declared raw SHA256. `staging` is saved before artifact writes and `proposed`
after the stored metadata verifies, before carry. The existing transaction owns
retention on rollback and promotion of the home; inspect its current `home` and
artifact references in the journal. A receipt mismatch creates no proposal.

The adapter-completeness gate still follows metadata generation. Pending helpers
retain their proposal in the failed attempt but cannot carry, publish adapters
or switch. Binding `pending` entries remain explicit proposal data. Neither these
artifacts nor migration completion install `application_materials.source_policy`,
select a material mode, prepare an application or waive any pending retirement.

```sh
python -m pytest -q -ra tools/test_migration_source_materials.py
```

These migration fixtures execute the real confirmed transaction in synthetic
homes. Converter completeness is a controlled protocol fixture; the source AST
renderer, pinned public data policy and builder are actual. This proves proposal
retention and gate ordering, not retirement of original source effects.

The synthetic proof runs the actual importer normalization, this builder and
the existing pinned public material-policy command. It covers the default
selection, absolute record origins, a held relative record, native namespace
limits, malformed observations and exact source/readset freshness. It does not
retire legacy staging wrappers or prove a complete real import.

```sh
python -m pytest -q -ra tools/test_source_material_bindings.py
```
