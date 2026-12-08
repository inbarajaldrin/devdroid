# CV setup sidecar

`cv_setup` connects the CV document module to the existing eleven-step interview.
It produces technical receipts, profile suggestions and configuration proposals.
It adds no interview step, screen layout, profile writer or application authority.

The normal onboarding answer/configure calls own the derived `state.cv_documents`
selection. Extraction and model calls finish before that transaction; pure
validation runs again inside its existing lock. This internal configuration item
does not add an interview step.

## Public CLI and authenticated API

`career.py --home HOME cv-setup OPERATION --input-file input.json` supports
`tools`, `extract`, `suggest`, `guidance` and `select`. Input keys are the operation
arguments below. `verify RECEIPT_ID [--source PATH]` reads a stored receipt.
`select` takes `{revision, selection}`, where selection contains the receipt IDs,
exact `seen` map and `accepted_paths` shown below. It records the existing profile
confirmation, not a new approval step or application request.

The authenticated HTTP entrance is `POST /cv-setup/OPERATION`, with the same JSON
arguments; `GET /cv-setup/RECEIPT_ID` only verifies stored data. Both native and web
mounts authenticate before processing paths or invoking tools. Selection records
the actual client surface; a contradictory `by` value refuses.

Apply the confirmed `intake_resume` configuration before extraction so the
onboarding operations use its current copied source. Technical receipts for
another source remain inspectable, but cannot silently replace that intake.
`onboarding.select_cv` saves guidance alone or confirms quoted facts in the current
profile step. `onboarding.answer(..., 'profile', ..., cv_documents=selection,
by=...)` also accepts explicit personal edits in the same profile confirmation.
Neither writes the runtime profile or prepares a PDF.

The existing configuration proposal includes `profile` and internal
`cv_documents` changes. Its configure transaction rechecks current source,
profile, receipt references, model/command choices and any staged role changes
before writing. It sets the extracted resume text and selected material strategy,
preserves other material roles, and reports incomplete choices. It calls no model
or build. An already consumed configuration remains idempotent after its accepted
profile changes naturally make the old suggestion stale.

CV-derived profile facts retain their own receipt dependency. Applying only the
profile step still validates that dependency; choosing newer document guidance
does not remove it. Complete supplied recipes are installed under stable content
addresses, with the selected CV's recipe reference updated in the displayed
configuration proposal. Existing recipe names and other roles' references remain
unchanged, so an old dependency or another role's renderer cannot be silently
merged into the new CV recipe.

## Setup's CV step (web)

The "Start with your CV" step uploads a CV (`POST /cv-setup/upload`, raw bytes with
an `X-File-Name` header, kept in `resume/uploads/`), lists CVs already in `resume/`
(`candidates`), or takes a typed path. Saving it answers `intake_resume` and applies
only that step, so a copy of the CV lands in `resume/` and `settings.resume_source`
points at it. The page then runs `tools` (discovery), `extract`, `read` and, when the
person said yes to LaTeX, `convert`. `status` returns the newest complete receipt of
each kind for the current CV, so the page survives a reload. At Profile facts the
proposals are listed with their quotes; details that would replace a saved value
start unticked, and identical ones are folded away. Confirming sends the ticked
paths as the `cv_documents` selection of the profile answer. `profile.yml` changes
only when the person applies the saved setup.

- `read(home, *, extraction_id, source=None)` proposes name, contact, links,
  education and work entries from the extracted text with `cv_reader.read_facts`,
  without a model. Rows have the drafter's shape plus `matches_current`. The receipt
  kind is `suggestion` with only the profile hash as context; it needs no drafter,
  and configuring it does not check drafter choices.
- `convert(home, *, extraction_id, tools_id, source=None)` makes an editable LaTeX
  copy with `cv_latex.convert` and compiles it with the selected pinned LaTeX recipe.
  Outputs go to `resume/latex/<name>.tex` and `.pdf` (never replacing different
  bytes); scratch and logs stay in `resume/conversions/`. Receipt kind `conversion`.
  A LaTeX CV is refused ("already LaTeX"): use it as it is.
- `upload`, `candidates` and `status` are plain reads/writes inside `resume/` and
  `.private/cv-setup/`; none applies a choice.
- `tools` adds `missing`: the `documentTools` rows from `dependencies.json` for each
  tool not found, with what it is needed for and how to install it. Nothing is
  installed. `extract` refuses a PDF or LaTeX CV without pdftotext in plain words.

PDF layout for conversion comes from Poppler's `pdftohtml -xml` (fonts, positions,
links) and `pdftoppm` (rules under headings), found beside the pinned pdftotext and
hashed into the receipt. Word files are read from `word/document.xml` with the
standard library. The neutral template is `base/cv/converted-template.tex`; CV text
is always escaped, and only the template's fixed macros are TeX.

## Operations

```python
import cv_setup

technical = cv_setup.tools(home, discover=True, resource_roots=chosen_tex_roots,
                           template=chosen_template)
extracted = cv_setup.extract(home, tools_id=technical['id'])
suggested = cv_setup.suggest(workflow, extraction_id=extracted['id'])
guided = cv_setup.guidance(home, extraction_id=extracted['id'],
                          tools_id=technical['id'])
```

- `tools(home, *, source=None, **options)` delegates to
  `cv_documents.toolchain_proposal`. Discovery offers available paths and pins,
  and takes the TeX resource root from the compiler's own installation (the parent
  holding `texmf-dist`), by path only;
  it executes no tool, installs nothing and chooses no model or strategy. A
  caller selecting that technical receipt passes its id to `extract`/`guidance`.
  There is no separate final approval flow for technical configuration.
  Multi-file LaTeX inputs accept an explicit closure, for example
  `source_files={'parts/work.tex': '/chosen/original/work.tex'}`. Each key is a
  safe path inside the existing extraction snapshot; each value is an explicit
  absolute original path. The tool receipt retains `toolchain.files` for the
  existing copier and `toolchain.source_files` pins containing each dependency's
  `selected_path`, resolved `path` and `sha256`. The shared pure
  `cv_documents.verify_source_files` checks them before extraction and on every
  later receipt verification. Editing bytes or retargeting an alias requires a
  fresh technical receipt. No source directory is scanned for dependencies.
- `extract(home, *, tools_id=None, source=None, run=None)` delegates to the
  existing extraction module. UTF-8 text needs no binary. PDF/LaTeX needs the
  selected pinned tools. Outputs remain under `resume/extractions`; originals
  are read and hashed. The result must match the captured selected source.
- `suggest(workflow, *, extraction_id, source=None)` first requires a complete,
  enabled drafter through `RoleCatalog`, and validates its configured command
  through the existing model command API. It calls the configured drafter through
  `cv_documents.propose_profile`. No auxiliary setup document or default model,
  effort or provider is used. Configure missing choices through the existing
  role API before trying again.
- `guidance(home, *, extraction_id, tools_id=None, source=None, recipe=None,
  strategy=None, instructions=None, update_resume=None, convert_latex=None,
  role_key=None, role_context=None)` returns a saved-settings proposal. Omitted
  strategy/instructions come from the saved `cv_curation` answer, then current
  settings. Update/conversion flags come from the saved intake answer, then
  current strategy settings. Explicit arguments remain explicit choices.
  A selected tools receipt can supply its LaTeX recipe; `recipe` can instead
  name an explicitly supplied pinned recipe object.

`source=None` always reads **current** `settings.resume_source`, the confirmed
intake copy. An unanswered or unapplied intake file is not a default. An explicit
`source` is allowed, but subsequent calls must pass that current explicit choice
again, or have the same source selected in settings. The sidecar never falls back
to an old receipt's path. Tools may be proposed without a source before intake.
The intake copy remains the main source even when the original TeX file uses
companions. Supplying `source_files` does not replace that source or copy its
parent directory. `source.tex` and extraction output paths are reserved; include
the complete closure under distinct relative names such as `parts/work.tex`.

## Receipt protocol

Each operation returns a version-1 envelope stored at
`.private/cv-setup/receipts/<id>.json`:

```text
{version, id, kind, state, root, created_at,
 source_binding: {origin, selected_path, path, sha256} | null,
 context, references: {kind: {id, seen}}, result, seen}
```

`kind` is `tools`, `extraction`, `suggestion` or `guidance`. `id` is a local
32-character hexadecimal receipt id. `seen` hashes the complete envelope except
itself; it identifies the inspected data, not an approval or capability.
Incomplete, changed, foreign-workspace or cyclic receipts refuse. Referenced
receipts and selected tool pins must still match.

The extraction result is the ordinary `cv_documents.extract` receipt, including
its existing complete text snapshot and optional PDF rendition. A suggestion
result retains `proposals: [{path, value, evidence}]` with original source hashes
and exact extracted quotes. Each row adds `current_present` and `current_value`
for the profile fact it would replace. These rows do not become profile facts
merely because a model produced them.

Guidance returns the ordinary settings proposal plus `needed_choices` and
`ready: false`. Missing strategy, renderer, template, role context or explicit
drafter configuration remains pending. This operation does not render a CV or
claim that a file is ready; the material engine must still prepare and verify it.
The parent reports pending choices and must not interpret them as permission to
reuse an old PDF silently.

## Freshness and locking

Operations capture the selected source and any applicable profile/role/choice
context under the existing workspace lock. Long extraction and model calls run
after releasing that lock. Before publishing a complete receipt, the sidecar
rechecks:

- Actual selected lexical path, resolved file identity and SHA256.
- Original source/closure hashes and extraction/tool receipts.
- Current profile bytes for suggestions and guidance.
- Resolved drafter choices/prompt and a digest of its configured command.
- Saved intake/curation answers and current semantic CV settings for guidance.

A concurrent edit produces a typed refusal and a retained failed receipt. The
sidecar never rolls back or overwrites that edit. Failed receipts cannot be
attached. Extraction remains reusable across unrelated profile edits; suggestions
and guidance must be refreshed against the new profile or role choices.

`verify(home, receipt_id, *, source=None)` performs these relevant checks
transitively without locks, writes, tool execution, models or recovery actions.
The caller may invoke it under its existing transaction lock. Command contents
are not copied into receipts; their digest supplies the freshness check.

## Confirm through the existing interview

The existing personal confirmation action can call:

```python
packet = cv_setup.attachment(
    home,
    suggestion_id=suggested['id'], guidance_id=guided['id'],
    accepted_paths=['work_history.0.summary'],
    expected_revision=current_onboarding_revision,
    seen={'suggestion': suggested['seen'], 'guidance': guided['seen']},
    by='web',
)
```

`attachment` is pure. The parent calls it inside the existing onboarding root
lock when saving the answer/derived selection, and validates the receipt
references again before preview/configuration writes. It does not acquire a
second lock, apply settings, run models or start a build.

The `seen` object must contain exactly all requested kinds. One ambiguous token
cannot cover two receipts. `accepted_paths` must be an explicit list of distinct
observed suggestion paths. Container/descendant selections must agree; scalar
and container conflicts refuse. Existing list neighbors and unrelated facts
inside touched containers are retained. Missing list entries are not invented
to bridge a gap. If a touched container contains a native YAML value that cannot
survive the existing JSON answer protocol, attachment holds rather than silently
converting an unrelated fact; this includes nested numeric, boolean or null
mapping keys that JSON encoders would turn into strings. Only affected selected
containers hold; native keys outside the patch remain in the original profile.
Review an affected container explicitly. A guidance-only attachment accepts `[]` and returns no
`profile_answer`.

The returned packet is:

```text
{profile_answer?: {facts: selected profile patch},
 cv_documents: {version: 1, receipts: {kind: {id, seen}}, source_binding,
                accepted_paths, settings: guided settings, pending: needed choices},
 submission_authority: false, services_started: false}
```

Feed `profile_answer` into the existing `onboarding.answer(..., 'profile', ...)`.
Store the derived `cv_documents` selection through the parent's existing state
operation. Its reviewed proposal/configure transaction owns the resulting
profile and settings writes. Do not write those files from the sidecar, add a
parallel configuration ledger, or treat these receipt ids as application grants.
After accepted profile facts have been applied, old suggestion/profile hashes
are intentionally stale; the transaction ledger owns idempotence of the already
consumed choice.

Fixture proof:

```sh
python -m pytest -q -ra tools/test_cv_setup.py
```

The flow tests use the actual interview and profile transaction, existing role
configuration API and configured synthetic drafter transport. PDF and LaTeX
cases execute declared Poppler/TeX tools only on synthetic scratch files. They
perform no personal CV, account, browser, service or submission actions. A parent
integration fixture separately owns the complete public guided-first-application
route after attaching the derived configuration step.
