# Source material stage predictions

`material-policy --helper plan-material --input JSON --context JSON` predicts
source staging calls. It performs no native filesystem writes or publication.
This helper shares the existing MemoryPath/FSv2 VM with `select-material`; the
selection helper still accepts its unchanged v1 and v2 data contexts.

The stage capability requires exact complete ASTs for `stage_for_submission`,
`pick_submission_resume`, `app_dir`, `slug`, `rel_career`, and the existing
selection/naming dependencies. It requires their unique unmodified symbol
bindings, recognized imports/root assignments, and source naming constants.
Missing/changed bodies, duplicate/default-IO definitions, rebinding, captured
stage primitive aliases, mutated imports or shadowing local modules omit the
capability. The old selector remains available when its own closure is intact.
No original module, initializer or imported user source executes.

The emitted `material-stage-plan.json` contains version-one capability data:
helper/arguments, operations, input/context schemas, full dynamic source symbol
fingerprints and scope `material-stage-effect-plan`. The renderer and prepared
port expose its raw-hashed `material_stage_plan` reference. The existing
seven-key material resolver remains unchanged. There is no converter hook,
settings activation, new host consumer, symbol retirement or catalog stamp.
The artifact and all runtime bytes are in the existing file-hash closure.

Inputs are either:

```
{operation:'stage_for_submission',src:VIRTUAL_PATH,record:RECORD,
 kind:'resume'|'portfolio'|'cover_letter',adir:null|VIRTUAL_PATH,generic:BOOLEAN}
{operation:'pick_submission_resume',resume_arg:null|STRING,record:RECORD,
 adir:null|VIRTUAL_PATH,generic:BOOLEAN}
```

Defaults retain the source defaults. Generic naming is explicit input and
source-owned naming data, never a site-name inference. Returned paths remain
exact source values, including relative paths; they are not host paths.

Stage contexts require `filesystem.version:2` plus:

```
effect_observations: {
 version:1,
 resolutions:[{path,canonical,kind:'file'|'directory'|'absent'}],
 contents:[{path,ref,sha256,size}],
 metadata:[{path,ref,digest,profile:'python-shutil-copy2'}],
 clock:null|{local_datetime:'2027-03-04T05:06:07',ref}
}
```

Paths are explicit virtual POSIX labels. Resolutions are non-strict and may
represent missing destinations and directories, not fabricated file entries.
Content/metadata facts require an existing positive FSv2 file, exact matching
size/hash, unique references and consistent aliases/canonical identities.
Directory and negative lookup facts cannot contradict resolutions. Local clock
data is explicit, naive ISO datetime data; the VM never reads host time.
Metadata profile/digest is declared data, not a native copystat attestation.
Byte tokens model the recognized comparison by observed SHA/size; the host must
later establish actual bytes/equality, not trust an adapter declaration.

Missing branch data produces `status:'needs-observation'`, one request and
input/context digests plus an ordered read trace. Requests can be existing
is_file/rglob or resolve(strict:false), read-bytes, copy2-metadata, clock. No
partial effects or result are returned, even if the pure run already predicted
mkdir before reaching its next demand. Reruns start a fresh prediction overlay.

A completed result has `status:'planned'`, operation, digests, read_trace, scope,
ordered `effects` and the exact source result. Effects are:

```
{id:'e1',op:'mkdir',path,parents:true,exist_ok:true}
{id:'e2',op:'copy2',src,destination_argument,actual_destination,
 follow_symlinks:true,content_ref,metadata_ref}
```

For standalone stage, result is `{path}`. For pick-submission it is
`{path,how,source}`, including exact nulls and explanation strings. Predicted
copy/mkdir state is explicitly separate from observed native state. It creates
no owned file receipt, SHA assertion for an output file, grant or approval.

The full source bodies preserve these behaviors:

* Same canonical source/destination returns before mkdir or content reads.
* Otherwise mkdir is recorded even if destination bytes already match.
* Existing destination bytes are read before source bytes. Equal tokens skip
  copy2 and do not refresh destination metadata.
* Copy2 records source content and metadata references. A directory
  destination copies under `src.name`, while the source returns the original
  directory argument; these remain distinct. Invalid overwrite/same-file cases
  refuse without exposing a partial prefix.
* Truthy explicit resume arguments skip source refresh. Otherwise resume_source
  resolves before the company/generic submission-basename test. Its returned
  source string can be raw record data, not verified source lineage.
* app_dir preserves source id/month/title slug, explicit first_seen versus
  branch-lazy clock, and absolute/CAREER-relative override semantics. An override
  beginning `~` stays literal: app_dir does not call expanduser.
* rel_career preserves relative output or its original raw-path fallback.

The parent host must intersect every request with private admission, recheck
current bytes and tokens, destination CAS, metadata snapshots and source path
associations, then apply permitted work through the existing immutable publisher
and explicit versioned destination projection. Current publication is not proof
of copy2 metadata preservation. Stage-copy, source-refresh and complete helper
effects stay pending until the actual host consumer and whole-effect fixtures
are implemented and independently verified.

Fixture proof uses exact detached source ASTs and a fatal original initializer.
The real pinned public OpenCLI entrance exercises copy, equality, same-path,
refresh, directory-target and missing-clock branches without Chrome or network.
Generated-program tests cover malformed data, ordering and source drift.

```
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
/tmp/career-day-test-venv/bin/python -m pytest -q \
plugins/career/tools/test_site_material_policy.py \
plugins/career/tools/test_site_material_stage_plan.py \
plugins/career/tools/test_site_ports.py -k 'material_policy or stage_plan'
```

Stage binding checks include helper references captured through annotated,
container, tuple and default-expression aliases, including shared selection
helpers. A matching FunctionDef alone is insufficient when a captured function
object can have its defaults changed. Resolution kind checks also consult exact
negative observations at both the requested path and its canonical endpoint;
an alias cannot turn an observed absent endpoint into an observed directory.
