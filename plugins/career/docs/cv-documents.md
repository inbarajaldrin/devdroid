# CV sources and output choices

`cv_documents` supplies extraction, source-backed profile proposals and guided
settings proposals. It does not write profile facts, change settings, start a
browser or approve an application. A front end presents the proposals and applies
only the user's confirmed choices through its normal configuration entrance.

The public Python interfaces are:

```python
import cv_documents as cv

tools = cv.toolchain_proposal(
    pdf_extractor="/chosen/bin/pdftotext",
    latex_compiler="/chosen/bin/pdflatex",
    resource_roots=["/chosen/texlive"],
    template="/chosen/resume-template.tex",
    source_files={"parts/work.tex": "/chosen/original/work.tex"},  # If needed.
)
# Present tools; save/use them only after the user selects them.
extracted = cv.extract(
    source, destination=home / "resume/extractions",
    toolchain=tools["toolchain"],
)
facts = cv.propose_profile(workflow, extracted)
# facts.requires_confirmation is true. This call never updates profile.yml.
proposal = cv.guided_choices(
    strategy=chosen_strategy, source=source, extraction=extracted,
    recipe=chosen_recipe, instructions=chosen_instructions,
    update_resume=chosen_update, convert_latex=chosen_conversion,
    role_key=chosen_role_key, role_context=chosen_role_context,
)
# Present proposal.settings and proposal.needed_choices; do not auto-apply them.
```

`toolchain_proposal(discover=True)` can offer available `pdftotext` and `pdflatex`
paths and compute their hashes. It executes nothing, installs nothing and saves
no choices. TeX resource roots and a rendering template remain explicit inputs.
There is no dependency on an auxiliary setup document.

| Choice | Result and trade-off |
| --- | --- |
| `as-is` with a ready PDF | Preserves its exact bytes, with no model or new configuration gate. An explicit record file keeps precedence over a global selection. |
| `as-is` with an existing LaTeX source | Uses the actual compiled PDF rendition from its declared extraction toolchain, preserving the supplied document rather than rewriting it. No model is needed. |
| `as-is` with text | Uses the selected drafter and renderer; the drafter must return the exact source text. Changed text holds instead of silently rewriting it. |
| `latex`, or `convert_latex=True` | Builds an actual PDF through the selected LaTeX compiler and pinned template. LaTeX conversion alone uses source context, preserving exact text unless revisions were requested. A conversion flag on a separately chosen master/role/application strategy preserves that strategy's context. Literal drafted text is escaped into the template; model output is never a command or executable TeX. |
| `master` | Drafts from common material, excluding the current posting and its adapter data. Reuses a built artifact only for the same complete generation context. |
| `per-role` | Requires an explicit role key and role context. Keeps that role version separate from other keys or contexts. |
| `per-application` | Drafts against the current canonical application target, including its employer and role facts. |
| Any other nonempty strategy | Remains a user-defined strategy. It requires a chosen recipe or current matching evidence; it never silently falls back to an old PDF. |

Instructions, update flags, conversion flags, drafter app/model/effort and build
recipes remain explicit choices. A missing tool, unselected recipe or incomplete
role returns a typed hold. Preparation evidence proves provenance and bytes;
it does not prove that drafted claims are correct or confer submission authority.

## Extraction receipt

`extract` accepts UTF-8 text and Word `.docx` directly (paragraph text read from
`word/document.xml` with the standard library, tabs kept). PDF extraction needs a declared Poppler
recipe, and LaTeX extraction needs both a compiler and a PDF extractor. A LaTeX
source can declare `toolchain.files` as `{safe_relative_name: original_path}` for
its supplied source closure. Originals are read and hashed, then copied into a
private build directory. Paths cannot escape that snapshot.

For public technical proposals, pass `source_files` to `toolchain_proposal` (or
`cv_setup.tools`). Values must name explicit absolute originals. The proposal
produces the existing `toolchain.files` mapping plus `toolchain.source_files`:

```text
{ "parts/work.tex": {selected_path: "/chosen/original/work.tex",
                     path: "/resolved/original/work.tex", sha256: "..."} }
```

`verify_source_files(toolchain)` is pure and shared by tool receipts, extraction
and extraction verification. It binds the declared alias, resolved path and bytes
and rejects drift even before the first extraction. Snapshot names must be safe,
distinct relative paths; `source.tex`, build outputs and `pdf-text` are reserved.
The closure is entirely supplied by the caller, without scanning the original
directory or inferring sibling files. An omitted dependency holds at compile time.
Legacy raw `toolchain.files` remains accepted without proposal pins; extraction
still records and rechecks its original hashes and selected paths. The extraction
receipt's top-level `source_files` is the existing absolute-path-to-hash inventory,
distinct from the proposal's relative-name pin records.

The returned version-1 receipt contains:

- `source`: original absolute path, SHA256 and `text`, `pdf` or `latex` format.
- `text`: stable extracted-text path and SHA256.
- `pdf`, when available: the original PDF or a stable compiled LaTeX rendition,
  with SHA256, usable as-is without drafting a replacement.
- `source_files`: original source/closure paths and hashes.
- `source_choices`: selected lexical paths and their resolved identities, so a
  retargeted source symlink cannot leave a stale extraction valid.
- `material`: the existing `{complete, texts, files}` snapshot protocol, with the
  extracted text under `source.txt`.
- `toolchain` and `builds`: selected tool recipes, actual argv and used input hashes.

Extraction attempts retain their receipts and logs. Extracted text is published
at an immutable content address. Repeating extraction does not change prepared
upload identities merely because its private build directory changed.
Guidance accepts an extraction only for the selected original CV: its declared
original alias or canonical path must still resolve to that original and match
its hash. A different file with identical bytes, an undeclared alias or a
declared dependency file cannot stand in for the chosen original.
`verify_extraction(receipt)` reads originals, text and used tools/resources to
check freshness. It never starts a process. Scanned PDFs with no usable text,
encrypted inputs requiring a password and unavailable dependencies hold for an
explicit alternative source; this module does not guess credentials or invoke OCR.

`propose_profile` calls the configured `Agents.task('drafter', ...)` and returns
`proposals: [{path, value, evidence: [{quote, source_sha256}]}]`. Every quote must
occur in the extracted text and carry the original source hash. It also returns
the chosen role's app/model/effort and `requires_confirmation: true`. A separate
confirmed apply is required before these proposals become profile facts.

## Pinned rendering and dependencies

Text renderer recipes retain the existing `application_materials` contract:
an absolute executable and SHA256, pinned static dependencies, literal argv
placeholders `{source}`, `{output}`, `{workdir}`, a 1–120 second timeout and a PDF
output filename. A script interpreter must execute a separately pinned static
renderer. Generated document text is never used as its program.

A PDF extractor uses `source_format: "pdf"`, a `.txt` output name and a pinned
`pdftotext` argv, for example `-enc UTF-8 -nopgbrk {source} {output}`.
A LaTeX recipe uses `source_format: "latex"`, `output_name: "source.pdf"`, explicit
`resource_roots`, and exactly these arguments after the chosen
`pdflatex`, `xelatex` or `lualatex` executable:

```text
-no-shell-escape -halt-on-error -interaction=nonstopmode
-recorder -output-directory={workdir} {source}
```

Rendering drafted text also needs `template: {path, sha256}`. The chosen template
has exactly one literal `%%CAREER_BODY%%` marker. Formatting belongs to that
template; the module escapes literal text rather than asking a model to write
executable TeX. Reading an existing LaTeX source uses its supplied closure instead.

The compiler runs inside its scratch on relative names (`source.tex`,
`-output-directory=.`): TeX's paranoid file rules refuse absolute paths through a
hidden folder such as `~/.devdroid/career`. The build evidence records `cwd`.
It runs in fresh scratch with shell escape disabled, `openin_any=p`,
`openout_any=p`, private TeX configuration/cache directories and explicitly
restricted input searches. Automatic format/font generation is disabled; there
is no package installation or network step. The recorder supplies hashes for
the actual installed TeX resources used. Build output, source closure and pinned
tools are rechecked before publication. User source files are never overwritten.

No Python packages are needed beyond Career's existing requirements. Runtime
dependencies for these operations are the user's selected Poppler and TeX
installation. The proof fixtures execute Poppler 25.06.0 and TeX Live 2025 on this
host, using synthetic sources and a synthetic configured drafter transport.
They are not evidence about personal CVs or live model output.

Primary references: [Poppler](https://poppler.freedesktop.org/),
[Web2C invocation and file security](https://www.tug.org/texinfohtml/web2c.html),
and the [TeX Live guide](https://www.tug.org/texlive/doc/texlive-en/texlive-en.html).

## Prepared-file integration

The guided proposal uses `settings.resume_mode`, `resume_strategy` and the
existing `settings.application_materials` object. A generated role choice adds
`extraction`, optional `scope` (`source`, `master`, `per-role`, `per-application`),
and, for a role version, `role_key`/`role_context`.
When a raw generation choice omits `scope`, the saved CV strategy determines it:
`as-is`/`latex` use source context, `master` uses master context, and `per-role`
requires the explicit role key/context. Other strategies retain application
context. The same effective scope controls drafting, cache reuse and policy
evidence; it does not depend on using the guidance entrance first.
Callers hashing that configuration use `application_materials.semantic_choices`
to retain semantic selections while excluding extraction attempt argv and proof
fields. Original source/closure hashes and used resource hashes remain included.
`application_materials.prepare/choose/verify` remain the single prepared-file
entrance. Per-application immutable paths and policy proofs still bind the full
current canonical target even when a master/role artifact is reused.

The shared-scope cache key includes the complete source snapshot, profile/common
material, instructions/strategy, drafter choices and prompt, template, recipe and
explicit role context. Used toolchain files are checked on reuse. A cache hit
retains its originating generation evidence; it never authorizes a different
target or stale input.

Generated entries additionally contain `build` (actual used file hashes),
`latex_source` when relevant, `document_scope` and `generation_context_digest`.
Front ends persist those fields with the existing originating generation data,
per-role receipt reference and logical source provenance. A ready reuse keeps
that evidence and `content_review_required`. Pure `verify` never regenerates,
rerenders, repairs stale evidence or changes the chosen record paths.

For the fixture proof on a host with declared tools:

```sh
python -m pytest -q -ra tools/test_cv_documents.py tools/test_application_materials.py
```

Fixture tool locations can be declared with `CAREER_TEST_PDFTOTEXT`,
`CAREER_TEST_PDFLATEX` and `CAREER_TEST_TEX_RESOURCES`. Missing real dependencies
are reported as skips in this suite; the release proof must report those skips.
