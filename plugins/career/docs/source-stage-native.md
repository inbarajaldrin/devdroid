# Explicit native source-stage tracer

Native staging is an explicit material choice. It is never activated by migration
or by discovering a stage capability:

```
application_materials: {
 source_policy: REVIEWED_EXISTING_SOURCE_POLICY,
 resume: {
   mode: 'source-stage',
   plan: {path:'material-stage-plan.json',sha256:RAW_ARTIFACT_SHA},
   operation:'pick_submission_resume',
   inputs:{adir:'/old/Career/applications/EXACT_APPLICATION',resume_arg:SOURCE_OR_NULL,generic:false}
 }
}
```

For an explicit admitted source, `stage_for_submission` also supports resume,
portfolio and cover_letter roles, with `inputs.src` and matching `inputs.kind`.
The first native profile requires an explicit absolute virtual adir. Default
app_dir/clock staging remains deferred. The virtual directory must map FORWARD
through exactly one reviewed private binding mount to this posting's canonical
application directory. An adir string or null object does not grant absence,
file access or publication. Existing source-policy mode and its seven-key
selector descriptor are unchanged.

Stage capability version 3 binds the source-owned readset plus an explicit
provenance contract under the same full AST gates. Legacy capabilities v1/v2
remain DATA helpers and are refused for native consumption. The shared VM
reports the actual full staging body's input argument even on no-copy paths.
Existing exclusion rules check that current input as well as the owned output.
The shared VM reports actual material record reads and separate source-derived
negative leaf facts when an empty/None container takes the literal `{}` fallback.
It preserves falsy-container behavior and lazy branches; it does not rewrite the
recognized bodies or turn every declared material reference into a read.
Negative facts require the exact recognized function code object and call/cache
offset matched to its source AST span. An unknown frame or offset is a typed
context refusal, rather than a guessed field read.
Native verification requires that versioned provenance on saved decisions;
old receipts cannot silently gain the newer freshness proof.
No host branch or filename selector is duplicated. No original source module,
initializer or live account executes.

`SourceMaterials.capture_stage(record,operation,inputs,projection=...)` returns a
private BoundStage context manager. Only the preparer constructs the required
_OwnedStageProjection; JSON dictionaries cannot supply it. The capsule owns
admitted regular source FDs, data, source observations and the complete public
VM plan. Native source opens use root-relative no-follow directory walks,
O_NOFOLLOW/O_NONBLOCK, and before/after FD plus named inode checks. Content,
stable metadata and admitted alias relations are rechecked before publication.

`application_materials.prepare` routes the explicit mode through that SAME
owner and SAME _publish. Predicted prefixes never execute while observations
are incomplete. Same-canonical paths produce zero stage effects; equal bytes
retain the prior owned immutable object and perform no copystat. Those no-copy
paths require a prior exact owned projection; an imported file cannot be
relabeled as a prepared object. Raw directory returns are not ready materials.
A source original-refresh is decided by the complete source AST using the
owned earlier STAGED virtual destination and the explicit resume_source. Raw
returned lineage stays DATA; this tracer does not add/mutate resume_source in
the record.

Copy effects decorate only a new unpublished FD. The first bounded native
profile is macOS mode/utime FD setters with flags exactly zero; nonzero flags,
including UF_NODUMP, hold rather than being cleared or silently dropped. The
prior scratch experiment supported benign FD flag operations, but this profile
does not promise them. Metadata is captured after payload reads, applied after
byte verification, and verified without a final payload reread that would alter
copied atime. Atime is historical publication metadata, not a perpetual freshness
key. Stable mode/mtime/flags and source identity remain guarded. No mutable
existing object is decorated. Link-no-replace collisions verify bytes/metadata
or hold. Named temporary/target checks bind publication to its held inode.
The publisher retains that inode's FD and its exact named parent association
through origin-receipt creation and projection commit. Replacing the target or
any ancestor cannot produce a ready receipt for a different lexical object.

Projection state is in the existing application's material receipt area,
protected by an advisory lock and whole-ledger CAS. Writes use held directory
FDs and an atomic replacement. Each successful decision advances its revision;
copy produces a new immutable object while retaining the previous one.
`stage-object.json` is the immutable origin receipt, raw-hashed by its projection.
The ordinary preparation receipt carries stage_context with the saved decision,
source evidence, before/after projection and object reference. Its
stage_policy_digest is distinct from the reused object's original policy_digest.
Old object identities/receipts are never relabeled. Private 0700 directories
are an explicit core projection boundary, not identical old umask permissions.

## Read-only parent integration

```
verify_source_stage(workflow,record,role,owned_stage_entry,config=None) -> fingerprint
stage_fingerprint(workflow,record,role) -> fingerprint
```

Both helpers live in application_materials.py and use the same owner. The first
verifies an already owned stage entry; the second resolves the current record's
exact owned receipt and calls that SAME verifier. Without a prepared stage
entry it returns `state:'unprepared'` configuration/target intent only: no native
source, projection or ready-material proof is implied. Supported roles are
resume, portfolio and cover_letter; pick_submission_resume is resume-only.

Prepared fingerprints verify the SAVED consumed decision, exact after-projection
and immutable object, current policy/semantic inputs and current source bytes,
metadata and aliases. They do not replan against the destination that the
transaction itself changed. Before-decision identity is computed before adding
publication references, avoiding policy/projection cycles. Status/history-only
changes do not enter the semantic record; actual VM material reads drive its
projection. Source byte/alias drift holds without applying or copying anything.
Consumed sources and negative observations inside the application directory
remain guarded; only the exact owned output supersedes its own earlier state.
Source checks run again after owned-object and projection reads.

Material exclusion checks obtain historical aliases from the same validated
immutable object/origin receipt and exact projection relation. They do not
whitelist the source-stage origin or require an old decision to match a new
choice. Original copy-source identity remains distinct from current decision
freshness: editing/removing an unread original does not invalidate that object's
historical lineage, while current BoundStage/verifier reads retain their guards.

Parent Workflow.material_digest must explicitly call this helper for source-stage
choices before claiming fill/current-request freshness. That bridge is outside
this slice. Existing source-policy fingerprint integration is unchanged. No
retirement/catalog claim follows from these filesystem fixtures; whole source
43/helper and 44/binding accountability remains separate.

Native-effect tests use the actual public OpenCLI helper and ordinary disposable
scratch files. Native means filesystem FD operations here: zero Chrome, employer
accounts, services, browser writes or original source execution.
