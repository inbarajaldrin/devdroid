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
