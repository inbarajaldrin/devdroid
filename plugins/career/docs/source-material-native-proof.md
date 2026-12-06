# Source material native consumer proof

This bounded fixture connects the public source-policy material selector and
immutable PDF preparer to the actual owned native upload and request-aware
final preflight. It starts from committed consumer
`97f9c4e7802e438ff577c72db9a1395cd0415a91` and records the current core's raw
closure after source-consumer correction
`3c909d1cf148a241ef259fa7c14e0adc78f1ca82` for each case. The older checkbox
proof's closure is historical and is not reused as evidence for this consumer.

## Concrete entrance and reuse

`test_source_material_native.py` reuses the existing
`test_source_material_preparation.selected`/`test_source_materials.world`
fixture. Its synthetic source module has an import-time execution tripwire.
The reviewed generated public data policy executes through actual
`SiteAdapters` and public OpenCLI; no original harness module is imported or
executed. Its admitted temporary PDF bytes, original index, forward binding and
source-owned submission filename feed:

1. Actual `career.main --home ROOT prepare-materials job-one --roles resume`.
2. Existing `Workflow.dispatch('pick')` and `dispatch('fill')` with a real
   `OpenCLIBrowser` on the shared local HTTPS/native fixture.
3. Stock OpenCLI native file upload, current core file hashing/readback and the
   saved material-role row. The native filename must equal the selector's
   `submission_name`; the bytes must equal the selected source and immutable
   prepared file.
4. The normal fixture-person box and submission-approval gates, a fresh pending
   `CurrentRequests` entry and `workflow.submit_context`.
5. `browser.preflight_submit(..., context=context)` using the exact saved last
   step rows/contract. This resolves the existing application final capability,
   validates pending request/approval/material state and runs the unchanged
   native guard with `dry_run:true`.

No reader, writer, guard, preparer, source owner or gate is duplicated or
overridden. Existing model replies and sign-in context/grant delivery remain
external fixtures. The shared browser harness runs pinned stock OpenCLI against
one disposable headless Chrome target, real OS HOME, basic/mock keychain and
loopback-only HTTPS. The application page is not loaded before the explicit
CLI preparation.

This is additional consumer coverage. The earlier public source preparation
test uses a fake browser. Existing native upload, shadow-file guard and saved
asset tests start from different ready/prepared inputs; they do not connect
this public source-policy filename and byte proof to the native file.

## Four cases

| Case | Required observation |
| --- | --- |
| Positive | Public selector evidence, immutable receipt, native File metadata/hash and verified upload row agree; pending-request-aware preflight passes |
| Original byte drift | Current request and request-aware preflight refuse; prepared and native bytes remain unchanged; no second upload |
| Original alias drift | Replace the admitted logical source with a symlink to equal bytes; existing owner refuses it and invalidates request reuse; no fallback or prepared-file rewrite |
| Native File identity drift | A declared fixture-only `File.arrayBuffer` fault replaces the native File during guard hashing, preserving bytes/name/metadata; the unchanged guard refuses despite matching hashes |

The identity fault delegates the actual native byte read and changes only the
test document's file object. It is not an alternative upload implementation.
Normal writes use the existing stock upload command. All cases require one
upload, zero submit clicks/form submissions/HTTP POSTs, no submit intent and a
still-pending request without `execution_started_at`. No request is claimed,
consumed or represented as a real user authorization outside this local test.

## Retained evidence and limits

Set `CAREER_SOURCE_NATIVE_PROOF_DIR` to a new directory outside pytest's managed
temporary roots. Otherwise the suite creates a persistent
`career-source-material-native-*` directory without automatic deletion. Each
case records the public command/response hashes, preparation receipt and source
context, immutable and native byte evidence, verified row, pending request and
preflight mode, refusal where applicable, and current core/fixture/harness raw
hashes. `run-manifest.json` indexes the case files; overall pytest outcome is
separate. This evidence does not create an installed capability or authority.

The retained local run passed all four cases in 562.32 seconds using stock
OpenCLI 2.0.3. The byte-drift refusal was `STALE_REQUEST`; alias drift was
`SOURCE_MATERIAL_SCOPE`; native File identity drift was `FORM_CHANGED`. Each
case retained one upload, a pending request and zero final clicks or posts.
Chrome and the local server were closed after the run.

The evidence directory is `/tmp/career-source-material-native-proof-SpWJJm`.
Its four case files are indexed by `run-manifest.json`, SHA-256
`3874870f3d338ac278a5d8911d6f20dc5d736d3f2a2d25af0d2780df88a7436b`.
The measured 111-file core closure is
`d0a227a614a70bd27bb817ae3cf927d733af16928fcb6a26983e078bcb9b557a`.
These hashes identify the baseline plus the stated correction, rather than
certifying changes made after that snapshot.

Run only after explicit exclusive Chrome coordination with the parent:

```sh
CAREER_SOURCE_NATIVE_PROOF_DIR=/absolute/new/retained-source-native-proof \
  CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
  /tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_source_material_native.py --tb=short
```

The fixture proves this consumer connection and these refusal boundaries. It
does not prove source stage-copy2, source-refresh effects, rendering or content
quality, complete source/helper operability, checkbox eligibility, real account
identity, live-site behavior, actual submission or Q11/Q15 migration acceptance.
No core, mod, converter, catalog, preparer or source-material implementation is
changed by the proof.
