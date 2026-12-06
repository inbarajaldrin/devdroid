# Explicit source material selection

`SourceMaterials(root, policy, *, adapters)` owns host reads for an explicitly
activated source policy. `adapters` is required and must be a real `SiteAdapters`
instance; tests inject its process runner at the installed public OpenCLI
boundary. There is no settings lookup, ATS inference, browser or importer call.

`record_input(record, role)` returns a copied semantic input: record identity,
company naming data and only the material references declared by that operation's
validated source readset. A caller can use this before `select` so status/history
or unrelated document changes do not masquerade as selector inputs. It does not
normalize paths, choose a branch or omit declared source references. The material
consumer still binds the full current application target separately.

`record_input(record, role, observed=chosen.evidence)` narrows that projection to
the material dictionary reads actually reported by this source execution. The
observation must match this exact record, operation and current policy identity.
The generated VM observes dictionary access around the unchanged source bodies;
the host does not reproduce their branch decisions. The consumer then reselects
with that projection before comparing prior evidence. A value never read by an
argument fast path therefore cannot become a dependency just because preparation
later added its output path to the record.

```
owner = SourceMaterials(career_root, reviewed_policy, adapters=adapters)
chosen = owner.select(record, 'resume', {'resume_arg': explicit_path})
# chosen.evidence is copied JSON; it is never current-request authority.
bytes_for_existing_preparer = chosen.read_verified()
```

Roles are `resume` and `portfolio`. Inputs permit only `resume_arg`, `generic`,
and the explicit `resume` comparison path. `previous=chosen.evidence` requires
exactly the captured current selection, including complete queried membership,
negative observations, byte metadata and policy identity. `unavailable` is a
verified result, not permission to invoke another selector. Its `read_verified`
raises `SOURCE_MATERIAL_UNAVAILABLE`.

Selected evidence includes its exact admitted canonical `virtual_path`, so a
consumer can pass the actual selected resume back to the same portfolio
selector without reversing a host path. Optional `deferred_paths` only adds a
hold: when the source actually requests such a record value, `select` raises
`SourceInputRequired` with that path before host lookup. The material preparer
then validates the corresponding owned receipt, restores its original input and
runs the same selector again. Unused fallbacks require no receipt access. This
data mechanism grants no new path admission and supplies no callback or branch
policy to the source.

The owner runs the compiled source selector through the actual public detail
command. It answers one FSv2 demand at a time, intersecting the source readset
with the private registry. It does not implement a second path selector or
MemoryPath. Enumerating the permitted reference expressions is an admission
check; only the compiled source decides the branch/order. Unused virtual CWD and
HOME labels need no host mapping or observation.

## Frozen binding version 1

The reviewed policy is the converter's `proposed_source_policy` plus
`binding: {path: '.private/material-source-bindings/ID.json', sha256: RAW_SHA}`.
Its file closure, notes and readset are mandatory. Commands remain public,
`browser:false`, `access:read`. The installed manifest and current OpenCLI pin
also participate in selection identity. A stock compiled discovery cache is a
typed hold; this module never edits it.

The private binding has exactly these fields:

```
{
  version: 1,
  id: 'import-id',
  provenance: {
    kind: 'reviewed-import', plan_digest: SHA,
    source_index_digest: SHA_OF_RAW_INDEX
  },
  source_index: {
    path: '.private/backups/import-id/source-index.json',
    sha256: SHA_OF_RAW_INDEX
  },
  roots: {
    career:  {namespace: '/old/Career', state: 'bound'},
    harness: {namespace: '/old/Career/harness', state: 'bound'},
    cwd:     {namespace: '/unbound-original-cwd', state: 'unbound'},
    home:    {namespace: '/unbound-original-home', state: 'unbound'}
  },
  mounts: [{
    id: 'cv', virtual_prefix: '/old/Career/base/cv',
    source_prefix: 'base/cv', logical_prefix: 'resume/legacy',
    lookup: true, glob_patterns: ['*.pdf']
  }],
  origins: [{
    id: 'cv-file', original_relative: 'base/cv/file.pdf',
    virtual_path: '/old/Career/base/cv/file.pdf',
    logical_path: 'resume/legacy/file.pdf', mapping_id: 'cv',
    canonical_origin: 'cv-file', imported: {sha256: INITIAL_SHA, size: N}
  }],
  record_links: [{
    posting_id: 'posting-id', fields: [{
      field: 'materials.resume_pdf', source_literal: 'base/cv/file.pdf',
      active_value: 'resume/legacy/file.pdf', origin_id: 'cv-file'
    }]
  }],
  negative_capabilities: [{
    id: 'old-copy', virtual_prefix: '/old/Career', source_prefix: '',
    logical_prefix: '.private/backups/import-id/raw'
  }]
}
```

The pinned source index is:

```
{version:1, root_namespace:'/old/Career',
 files:{'base/cv/file.pdf':{sha256:INITIAL_SHA,size:N}},
 directories:['','base','base/cv']}
```

Index version 2 adds a mandatory `opaque` object retaining original link metadata,
for example `{'alias.pdf': {kind:'symlink', target:'../raw-target', mode:511}}`.
Version 1 retains its exact schema. Opaque paths are distinct from regular files
and directories and require their original parents in the index. Targets remain
literal metadata and are never traversed. An exact opaque path or descendant
cannot certify a positive lookup or absence even after its backup entry vanishes.
Possible case/Unicode aliases are conservatively held as well; the index does
not certify native name distinctions for them.

Glob coverage holds when a known opaque path equals, contains or lies under the
queried root. Raw path components are checked before parent normalization, so
`opaque/../file.pdf` cannot erase the opaque identity. Other parent traversals
require an actually admitted directory; a regular file or missing directory
cannot normalize into a selected file. These are observation/admission checks,
not a second source path selector.

`validate_binding(value, source_index)` is the pure shared builder validator.
The parent importer owns building this registry once from its existing reviewed
plan, mappings, source inventory and verified copy. This module does not invent
that evidence. Every positive origin's initial metadata must equal its exact
original index entry. Destinations are checked forward through the referenced
mapping; no inverse-prefix, equal-filename or equal-hash inference is allowed.
Two original files cannot own one logical path, including an overlapping
`resume`/`resume/legacy` destination. Record linkage retains original literals
only while the current active field still equals its declared value and the
selected origin agrees. Supported linked fields are `materials.resume_pdf`,
`materials.portfolio_pdf` and `materials.resume_source`.

The three index hashes in binding/provenance must agree on actual raw bytes.
Negative capabilities use this same index, not a separate implicit namespace.
Their copies and the index must remain under `.private/backups`; all registry
host paths are root-relative, with no directory symlink traversal. A backup can
answer only an exact queried absence or directory observation. An indexed
positive there cannot become an upload source; indexed-missing, unexpected
positive, linked or unreadable paths hold. No HOME or backup tree scan occurs.

## Current data and freshness

Initial import hashes establish the original association. They do not freeze a
user's CV forever: a fresh `select(previous=None)` can bind current bytes at the
same admitted logical origin. New unowned files require explicit admission.
A captured selection or `previous` requires unchanged current SHA/size, file
identity, mtime, alias association and the complete ordered observations.
Canonical aliases require an actual explicit file symlink to the declared
canonical origin; identical hashes or hardlinks do not establish aliases.

Only the demanded source glob traverses recursively. It uses native per-directory
enumeration order, matching the source's mtime tie behavior. Directory links or
unowned matching candidates conservatively hold the query. This is an explicit
compatibility limit, not a claim that linked-directory traversal was ported.
All queries are repeated before consumption. `read_verified` ends with a fresh
selected-byte read after policy and query checks. Its bytes feed the existing
material preparer; this owner creates no copies, staging files, ready PDFs,
record changes, approvals, grants, current requests or browser actions.

Evidence separates initial provenance from current selected bytes, includes the
full source input/context digest and ordered trace, and binds policy/readset,
registry, manifest, runtime pin and exact observations. It is selection evidence
only. Legacy `stage_for_submission`, `pick_submission_resume`, source refresh,
and complete staging effects remain pending. Nothing here retires a source
symbol or produces catalog records.

The source index includes every original parent directory, including `''` for
its root. Exact negative queries also verify indexed backup ancestors; a partial
copy cannot manufacture absence by dropping a known directory. A glob whose
pattern matches a directory is held rather than silently treating the directory
as a verified file or omitting a legacy candidate. These holds are visible
compatibility limits. A changed unused record alias is left as explicit current
data, so it cannot block the source's argument fast path or be projected back
to an obsolete literal.
