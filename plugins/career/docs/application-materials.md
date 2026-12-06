# Application documents

Fill and requested answer previews prepare selected documents before browser writes. Files selected in `record.materials.resume_pdf`, `portfolio_pdf` or `cover_letter_pdf` take precedence over ready choices in `settings.application_materials`; `settings.resume_pdf` is the final resume fallback. No selected roles means no preparation.

Upload fields use an explicit `material_role` of `resume`, `portfolio` or `cover_letter` from their observed mapping or field classification. A resume classification also supplies the resume role. Other uploads retain their explicit profile or Questions mapping; the engine does not infer document roles from labels.

The canonical `as-is` strategy can use a selected ready PDF. Tailoring, changed instructions, updates or conversion require current matching preparation evidence or a configured generation recipe. A generation recipe uses the chosen drafter app, model and effort, then an explicitly pinned text-to-PDF renderer. Unsupported formats and missing configuration hold before opening the form. Generated documents appear in the same file preview as ready documents; preparation evidence does not approve their content.

Prepared files have stable paths under the application's `materials/prepared/<role>/<policy digest>/<file digest>/` directory. Attempt receipts and logs remain separate. The record retains per-role receipt references and source/generation evidence. Reuse validates current selections, policy, source bytes and generated-document inputs. Approved restoration only verifies these receipts; it never invokes a model or rebuilds stale files.

To prepare files explicitly without filling or approving:

```sh
career.py --home WORKSPACE prepare-materials POSTING_ID --roles resume portfolio
```

The authenticated HTTP equivalent is `POST /postings/POSTING_ID/prepare-materials` with `{"roles":["resume","portfolio"]}`. Both use saved choices. File preparation creates no submission request or browser action.

`settings.application_materials` optionally declares per-role `{mode:"ready",source:PATH}` or `{mode:"generate",source:TEXT_PATH,recipe:NAME,instructions:TEXT}`. Its `recipes` object pins an absolute executable, static dependency hashes, an argv list containing `{source}` and `{output}`, a bounded timeout and a PDF output filename. The module's docstring documents the complete recipe and configurable source-policy schema. Model output is document text, never a generated command.

An explicitly installed source selector can supply an existing resume or portfolio
with `{mode:"source-policy",inputs:{...}}`. The inputs are the selector's explicit
`resume_arg`, `generic` and `resume` data; no host path defaults are added.
`settings.application_materials.source_policy` must contain the complete reviewed
[source descriptor and private binding](source-materials.md). A converter proposal
alone does not activate it. Rewriting and conversion still use the chosen
generation recipe; this selection mode copies an existing PDF under the source's
submission filename.

The same preparation entrance calls the public selector, obtains current bytes
through `BoundSource.read_verified()` and publishes into the existing immutable
material directory. Missing or excluded files hold without trying another ready
source. The receipt binds the descriptor, original declared record inputs, read
trace, current file proof and source-owned name into its policy fingerprint.
Repeated preparation restores a replaced record input only through that exact
owned receipt and its canonical byte/policy path, when the source actually reads
that fallback. An explicit argument fast path does not open an unused old
receipt. History and status edits do not
become source inputs. A changed original file permits fresh preparation and
invalidates prior verification; old prepared bytes remain unchanged.

Portfolio selection receives the resume actually selected by the current source
policy, including an explicit resume argument override. An explicit comparison
input must identify that same admitted origin. The source's exclusion therefore
compares against the file selected for upload as well as its record references.
This backend currently requires the resume to use the same source-policy
selection; another resume backend holds until an owned comparison can be proved.

Reuse and `Workflow.material_digest` re-run the same source owner against current
inputs. Verification never prepares a replacement, builds a document or starts a
browser. This proves selection and immutable byte publication. It does not prove
legacy stage-copy metadata or source-refresh effects, or retire those helpers.
