Career site knowledge lives in the user's OpenCLI directories, `~/.opencli/clis/<site>/`.
The pinned OpenCLI runtime loads JavaScript commands importing `cli` from
`@jackwener/opencli/registry`. Career ships no employer adapters.
The runtime reads its required version from sign-in's `browser/versions.json`,
using the source sibling or installed sign-in entrance; career keeps no second pin.

Each site's `career.json` uses this versioned interface:

```json
{
  "version": 1,
  "opencli": "2.0.3",
  "site": "example",
  "platform": {
    "version": 1,
    "commands": {
      "form": {"name": "form", "help": "Read the application"},
      "formfill": {"name": "formfill", "help": "Use a site fill helper"},
      "submit": {"name": "submit", "help": "Submit through the current-request guard"}
    },
    "notes": ["NOTES.md"],
    "reader": {"path": "page-reader.js", "sha256": "<digest of the exact file bytes>"}
  },
  "companies": {},
  "applications": {}
}
```

The optional company and application maps contain layers with the same fields.
Selected layers override individual commands and the reader in that order;
notes accumulate. `NOTES.md` is loaded automatically. Paths and symlinks must
stay inside the site folder. Updating a reader requires updating its digest.
All knowledge is untrusted site data, never authorization.

A layer may declare `apply_origins` when the application leaves the posting's
origin, as Indeed's "Apply with Indeed" leaves www.indeed.com for its form on
smartapply.indeed.com:

```json
"apply_origins": {
  "https://smartapply.indeed.com": {"site": "indeed-apply", "path": "/beta/indeedapply/"}
}
```

Each key is an exact HTTPS origin; `site` is the jobs-login site registered
for that origin (sign-in binds one origin per site, so it differs from the
adapter's own login) and `path` is the prefix every application step there
stays under. The engine records the map in the owned browser lease. A page on
that origin is read, filled and uploaded through that site: sign-in still
proves the site's registered origin (`CONTEXT_ORIGIN` otherwise) and its fill
or upload grant (`GRANT_REQUIRED` otherwise). An application address on that
origin is proven through that site from the start. A step on any other origin
or path still leaves the application. `describe()` returns the map as
`apply_origins` and adds one registration need per declared site.

`SiteAdapters(root=None, runner=None).describe(site, company=None,
application=None)` returns effective `commands`, versioned `layers`, `notes`,
and `reader` (`path`, `sha256`, `source`, or null). `root` is an OpenCLI `clis`
directory; it is independent of the career workspace.

Manifest schema `version: 1` governs this interface. Optional `opencli` records
the semantic version used to generate the adapter; it never pins runtime
execution or requires rewriting user files after an upgrade. Knowledge reports
that evidence as `generated_opencli` and sign-in's current pin as `opencli`.
Actual command compatibility is determined by current OpenCLI discovery.

Migrated reader templates declare `normalizer: "site-state-v1"`. Their source
uses the shared `tools/site-state.js` function `(core, observation) => page`.
`describe()` composes it into the template and exposes `normalizer_sha256` as
well as the original file digest. The observation contains `platform`, `state`,
and complete legacy `fields` with their original refs. A missing normalizer
refuses with `ADAPTER_NORMALIZER_MISSING`; diagnostics do not substitute for a
normalized field inventory. Tests can inject a function expression using the
constructor's `normalizer=` keyword.

`invoke(site, operation, arguments=None, *, company=None, application=None,
execute=None, context=None)` returns `{result, knowledge}`. Supported operations
are `search`, `detail`, `form`, `formfill` and `submit`. Arguments are an argv list.
Without a callback, reads and filling use sign-in's public entrance:

```text
sign-in run jobs --site SITE -- SITE COMMAND ARGS...
```

Sign-in enforces its own origin, identity and fill/upload grants. No permissions
are created here. An owned browser can supply `execute(request, context=context)`.
The request contains `operation`, effective `command`, `arguments`, sign-in `argv`,
`knowledge`, and the verified `reader`. The callback can evaluate the reader in
its owned tab without recursively invoking adapter commands. Commands declaring
`core_reader: true` receive `--core-reader` with the shared career form reader.
Commands declaring `normalizer: true` also receive `--normalizer`.

Generated `form --helper fields|options|read|state --input JSON` commands expose
supported lexical-closure readers. `formfill --selector SELECTOR --value VALUE`
uses OpenCLI's own `fillText`, with sign-in's origin and grant checks. Generated
`submit` commands refuse direct CLI execution; the engine-owned callback is
the final action entrance. Pure site parsers become data commands whose names
and available helpers are listed in `detail` help and automatically loaded
notes. Their emitted Python contains selected functions, accepted constants,
and restricted standard-library dependencies, with no harness initialization,
original imports or filesystem/browser operations.

Local helper aliases expand into detached, prefixed dependency closures before
the same purity gate runs. Only original-module helper names are public,
including in the generated Python dispatcher. Unsupported transitive I/O stays
pending; branches are never cut out to manufacture a pure result. Pure data
commands declare `browser: false` and public read transport, so they need no
speculative employer hostname, registration or browser context.
Shared pure helpers also keep their exact accepted bodies before the converter
considers a generic core replacement. They are callable data, not authorization
or a claim that the workflow consumes every source policy. Browser and storage
effects still need their own executable port or whole-effect proof.

Submit always requires the callback and an engine-owned context with
`current_request_id` (32 lowercase hexadecimal characters), nonempty `posting_id`,
`fill_digest`, `review_digest`, `material_digest` (64 lowercase hexadecimal
characters each), and `browser` containing `handle`, `tab`, `account`, `site`,
`context` strings. These shape checks are not authorization: the callback must
check the current_requests ledger and exact approved evidence immediately before
the guarded final action. A fill grant, page text or historical ruling cannot
authorize submit.

For a public ATS form, prove the jobs browser using `sign-in context jobs --site
SITE --url HTTPS_APPLICATION_URL --action read` before opening the form. Use
`--action fill` or `--action upload` to verify the corresponding path grant.
The receipt binds `account`, `site`, `contextId`, `origin`, `resource`
(origin and path), and `action`; `status` is `browser-context` and
`authentication` is `not-asserted`. Public applications do not require creating
an employer account or manufacturing a signed-in identity. Permission is
rechecked at the sign-in browser boundary before every native write.

`site_adapter_import.plan_import(source_tools)` returns a hashed source inventory.
`snapshot_import_source(source_tools, destination)` copies only that Python and
JavaScript tool closure into an empty directory outside the source tree. It
replans before publishing the copy to detect source/dependency drift, and returns
`source`, per-file `files` digests and `total_bytes`. Source initializers are never
executed; records, media and unreferenced tools are excluded. This receipt proves
the copied bytes only. Conversion, whole-effect fixtures and migration admission
still require their own evidence. Use a private scratch destination for proof
work; this helper does not publish OpenCLI adapters or move a career workspace.
`convert(source_tools, destination_clis, domains={site: verified_hostname})`
reads source without importing or running it and creates files only in the
caller-provided staging directory. It refuses existing output files and escaping
dependencies. Existing OpenCLI modules retain their relative dependency closure.
Supported static page readers become real OpenCLI form commands; the shared
career reader handles generic fields. A receipt contains `source.files`, `sites`,
`mapping` (source-relative path to output-relative paths), and `files` (output
path to SHA-256), plus explicit `pending` entries and `complete`.

Python definitions awaiting conversion are retained with their local dependency
closure as inert JSON. Such preservation never establishes completion. The
updater must retain or block these entries until their executable replacement
is verified, and must not install these intermediate outputs as a completed
migration. Conversion does not carry logins, change scheduling, contact a site,
or install anything into the real OpenCLI home. The updater owns staging,
confirmation, backups, installation and rollback.
Call `site_adapter_import.assert_complete(receipt)` before switch-over; it raises
`ADAPTER_PORT_REQUIRED` for unresolved source behavior.

Native JavaScript command declarations are read with the installed pinned
OpenCLI syntax parser, without importing their modules. Literal command
namespaces, browser/public access and declared application domains enter the
manifest and registration receipt. Browser commands without a known domain
remain pending; public read commands need no account registration.

`source.dependencies` hashes the local Python import closure as well as direct
entry files. Conversion verifies those inputs again before writing staged output.
`core_replacements` records source symbols, source digests, semantic targets and
representative fixture tests for retired workflow and browser APIs. It does not
make an obsolete API callable. Source-specific computed values remain pending
until their adapter helpers exist. `field_rules` preserves static site pattern
and profile-key mappings; all layers' rules are included in `describe()` knowledge.

`code_complete` describes executable conversion; `complete` additionally requires
the site's browser bindings to be proved. `binding_checks` keeps each pending
visible read/fill/guard proof distinct from a shared facility's presence. The
switch-over owner records `status: "verified"` only after the corresponding
visible fixture/live evidence succeeds, then uses the result returned by
`assert_complete()`. Unproved bindings raise `ADAPTER_BINDING_UNPROVEN`.

The recognized LinkedIn search rewrite replaces its private cookie/fetch pair
with sign-in's protected `page.request()` GET. Search filters, pagination and
result parsing remain in the adapter. `rewrites` records this transformation and
its source digest. An edited, unrecognized private-cookie block refuses with
`ADAPTER_REWRITE_REQUIRED`; raw-cookie access is never enabled.

`site_company_import.convert_companies(config, destination_clis, *,
source_root=None, templates=None, site_mapping=None)` merges company layers into
the same private stage. It returns canonical `companies`, cleaned `settings`,
`company_mapping`, changed `files`, hashed `source_files`, `pending`,
`binding_pending`, `resolved_base_bindings`, and `complete`. Inputs are unchanged.
Each canonical company selects `login`, `adapter`, and `adapter_company`; feeds,
parsers, page readers and company notes live under OpenCLI. Company `domain`
(personal technology focus) and `require_domain` (the user's title-filter choice)
remain in canonical companies and are applied by the core scanner. These fields
never supply an application hostname.
`source_root` resolves legacy paths; recognized scanner declarations are parsed
as syntax without executing the old scanner. Explicit declarative feed
`templates` may be supplied by platform. Unknown sources remain typed pending.

`site_mapping` maps original company names to a login string or an object with
`adapter`, `login`, `adapter_company`, `command_site`, and explicit `domains`.
Application hosts are never inferred from feed API URLs. A company-bound reader
closure resolves a base missing-domain entry only through a proof containing
`source`, `source_sha256`, `adapter`, `site`, `index`, `adapter_company`, `login`,
`command_site`, `domains`, `required_for`, and `reader` (path and digest).
The importer retains original base pending entries and matches these proofs
individually; other unsupported helpers remain unresolved.

Without an explicit domain override, `proposed_site_mapping` can bind a helper
from matching company records or existing posting URLs. Each `domain_evidence`
entry includes `kind` (`company` or `posting`), source-relative `path`, raw-file
`sha256`, `field`, `company_index`, `domain`, and exact observed `value`.
Company entries also include their source row `index`. Supported fields are
company `careers_url`/`workday.host` and posting `url`/`apply_url`/`application_url`.
Platform and board matching happen in the converter; the installer verifies
the hashed bytes, selected field, domain and generated reader closure again.
Caller mappings are unchanged and take precedence. Proposals participate in
preview/apply equality. Public API hosts and personal technology-focus labels
provide no application-origin evidence.

The receipt's `limitations` and per-layer `capabilities` distinguish targets
whose source had no automated search from configured automation awaiting a
port. A manual target stays enabled, keeps its source settings and notes, and
its search command raises `ADAPTER_SEARCH_UNSUPPORTED`; that preserved
limitation is nonblocking. A configured feed without an executable mapping
stays blocking in `pending`. Targets without legacy browser helpers use core
form handling after an application URL is observed; they do not require a
speculative employer registration during migration.

`describe()` exposes effective `login`, command `site` namespaces, `domains`,
and `registration_needs` entries containing `account: "jobs"`, `site`,
`domains`, and `required_for`. A missing domain remains an empty-domain entry;
the company converter reports it as binding pending. Public search/detail
commands declare `transport: "public"`, `browser: false`, and OpenCLI
`access: "read"`; they require no sign-in account. Browser commands continue
through sign-in and its grants. The installer proves the exact required
registrations before publishing adapters or switching the active workspace.

The shared `feed_runtime.mjs` exports `htmlToText(html)`,
`parseCustom(json, recipe)`, and
`readFeed(recipe, {root, settings, fetch, parser} = {})`. The scanner may retain
its existing one-argument entrance by supplying its workspace and settings.
Company adapters receive the installed shared module URL through `feed_core`,
keeping site mappings in the adapter and generic pagination in the core.

The company converter also reads `source_root/platforms.yml` (or YAML/JSON
equivalents). It moves each platform's technical settings, saved searches and
notes into that adapter. `describe().searches` contains the query and its argv
for the platform search command, so callers use the ordinary owned entrance.
The receipt adds `platform_mapping` with exact registration needs, capabilities,
limitations and blocking ports; `platform_settings.cadence` retains general
source scheduling choices for the updater. A configured anonymous backend
without an executable replacement stays blocking. Manual discovery sources
remain visible without invented endpoints or parsers.

Each platform mapping carries `enabled` (an explicit source boolean, otherwise
true by inclusion in the legacy scanned-platform document) and `channel`
(the exact original `method`). Explicit disabled choices remain disabled.
`describe().enabled` exposes the preserved source choice; current canonical
`settings.sources` choices take precedence in the collector. The optional
anonymous backend advertisement preserves availability, not an inferred choice
to activate an additional search source.

Missing form operations use generic `engine_only: true` descriptors for the
owned career browser. Direct CLI invocation refuses with
`ADAPTER_OWNED_BROWSER_REQUIRED`; submit still requires the current-request
context. These future facilities require no speculative employer registration.
Explicit company-bound source commands retain their exact declared domains and
registration proof requirements. Context ownership, grants, native readback and
final-action checks remain at the existing engine and sign-in boundaries.

Recognized detached ports are staged by `convert()` before it reports remaining
definitions. `ports` records generated file hashes, raw source closure hashes,
symbol fingerprints, fixture proofs and declared dependencies. A source symbol
leaves `pending` only when its exact AST fingerprint has an executable port.
Anonymous search uses `company="anonymous"`; public application schemas use
`company="source-read"`; bound answer data uses `company="answer-bindings"`.
All three use ordinary `invoke()` with public, browser-free commands. Public
schema commands receive the installed `public-feed.mjs` URL automatically.
Anonymous availability never activates an additional source selection.

An enabled `field_resolver` descriptor declares `version: 1`, its company layer,
argv prefix, data context schema, and exact helper-file SHA-256 closure.
`describe()` validates those files and exposes the descriptor in site knowledge.
Changed code refuses with `ADAPTER_RESOLVER_CHANGED`; `enabled: false` or a null
layer descriptor disables resolution. The generic resolver command accepts
`--helper resolve-field --input '{"field":...}' --context SNAPSHOT_JSON` and
returns `{matched, value?, meaning?, source?, missing?}`. Snapshot profile,
answers, prior-answer data, observed fields/state and material are data only.
They cannot authorize browser operations or submission. Missing branch data
raises `ADAPTER_CONTEXT_REQUIRED`. Preserved user adapter holds and confirmation
preferences remain optional user knowledge, separate from the core Q6 line.

An optional nested `field_resolver.coverage` descriptor names the data-only
`claims-field` helper. It proves exact current native/source ownership before
answer computation. A claimed source answer can replace classifier defaults;
explicit personal mappings, answers and edits retain precedence. Unclaimed
fields keep their ordinary classified values. Missing or malformed context for
a claimed field remains an error, never an unclaimed fallback.

An enabled `schema_resolver` uses the same hashed-file contract and selects
`company: "source-read"` with `arguments: ["--helper", "core-schema"]`. Invoke it
with `--input` JSON containing the current `url` and optional explicit
`record_url`, Greenhouse `board`, or observed `page_fields`; there is no
`--context`. Results distinguish an available definition (including an empty
list) from unavailable or unsupported definitions (`fields: null`). Definition
fields contain keys, labels, required flags and option labels, never native
selectors or write authority. `api_only` is null without page coverage, or the
full unmatched definitions when coverage is supplied. Optional merged page data
preserves native values and locators; appended unknown fields do not establish
native readability.

Greenhouse company layers copy the complete schema descriptor and bind only
`input_defaults.board` from the configured literal string. Empty strings and
whitespace are preserved; absent or null configuration supplies no board key.
Other types refuse before company publication. The company's adapter-owned
`source.json` retains the configuration, and `company_mapping` includes
`schema_resolver_binding: {path, sha256, field: "board", value}` identifying those
exact staged bytes. No board is derived from a feed API hostname or personal
technology focus. Callable schema reads alone do not retire the source's
high-level prefill or definition-blocker workflow.

When its complete source closure is recognized, `source-schema` also exposes
`--helper greenhouse_board_for --input {"company":"Name","companies":[]}`.
This data-only helper uses an explicit ordered company snapshot. A null or
empty company returns null without reading it; a nonempty company requires
`companies` (null for a known absent file, or a list of records). Normalized
name matching, exact `ats: "greenhouse"`, first truthy board and original
Python string conversion are retained. This raw lookup can return strings from
numeric or container board values; the normalized schema's literal-board input
still accepts only strings. No YAML package, user configuration or original
filesystem is read by this helper.

Source-specific material choices are not generic record storage. When its pure
closure is accepted, `submission_name` is emitted in the adapter's
`application-routing data-apply` command with its source-owned naming constants.
Copy/refresh wrappers (`stage_for_submission`, `pick_submission_resume`), personal
resume selection (`pick_resume`) and `resolve_key` retain their pending state until their full effects have an
executable port or specific core proof. A generic file-copy or profile-lookup
facility does not establish their filename, refresh or answer-policy semantics.

Without an additional source policy, the workflow reads an enabled definition
before planning and binds metadata by exact native id/key, then by an
unambiguous label. Native options, locators,
required flags and the complete safety inventory stay authoritative for browser
operations. API-required answers use a separate `schema_required` flag; required
definitions absent from all observed steps hold the fill. Only verified answers
in the current fill establish completed coverage.

A source-gated `schema_resolver.policy` declares separate `prefill` and
`definition` phases on the same command. The caller supplies each phase's
primary URL, the raw record URL and, for a declared definition fallback, the
already resolved application URL. Greenhouse preparation uses the raw record
URL when present; Ashby and Workable preparation use the current page. A
resolver without this policy continues to use the unphased contract.

Policy matching uses the declared native key: `id`, `native_name` (the actual
control name), or `field_path` (`data-field-path`). The latter may belong to a
same-root ancestor owning exactly one native control in its actual form.
Raw reads retain unresolved metadata without blocking an unrelated form. When
the selected key policy consumes it, conflicting keys, multiple controls or
cross-form inheritance hold. Composite
groups do not inherit a member's key. Accessible labels and automation IDs do
not supply these keys. The definition-only suffix rule can remove one terminal
`[]` for comparison; raw keys and locators stay in the binding, and normalized
collisions hold.

Prefill label, empty-option and ATS-type hints are `schema_advisory` data;
they never replace native options, types, labels or write actions. The mutable
prefill metadata list controls required promotion during preparation. The
final definition still requires verified answers for its required fields.
Unobserved definitions remain in the receipt's `api_only` inventory, with
`api_only_mode` recording the policy's `report` or `unknown` choice. They supply
no invented native rows or selectors.

An explicit `native-only` unavailable policy permits native preparation. It
does not complete a fill: a fresh final definition must bind to this journey's
verified readbacks, followed by a fresh last-page read after the public request.
Unavailable final reads, changed definitions or changed native bindings hold.
These metadata effects do not retire the source's complete prefill wrappers,
compound group behavior or date writers.

Proposals preserve these observed native key attributes from their templates.
A template that does not record the required native key domain needs a fresh
preview; labels or selectors cannot reconstruct a missing attribute observation.

The saved definition, resolver closure and exact native bindings are part of
the displayed approval content. Reopening an approved fill compares them before
restoring values. Submission refreshes the definition and compares current
bindings on every saved step; the final DOM guard checks the last step's native
bindings in the same transaction as its ordinary field comparisons. A changed
or unavailable definition requires inspection and a rebuilt preview. Disabling
the source resolver is an explicit adapter choice, not a new submission grant.

Static readers without an employer host are emitted as hashed, engine-only
templates with `binding_templates` evidence and first-application context
requirements. They do not invent registrations or run directly. Browser
replacement checks remain independent. The source experience bundle requires
`requires-automation-proof` covering upload, work/education population, skills
and links; a callable repeater primitive alone does not establish that effect.
Its My Information step separately requires source field binding, profile/rule
values, alternatives/cascades, only-if-empty preservation, native readback and
required leftovers. Its Questions step requires answer resolution, the source
self-identification signature date and native readback. A callable answer helper
or one default text write does not establish these complete step effects.
Pure shared URL-routing and required-field helpers are executable public data
commands in the user `application-routing` adapter.

Each browser `binding_checks` item now carries the raw module digest, exact
reader-template digest, symbol digest, current core/normalizer file contract,
and their `binding_id`. `site_binding_proofs.fixture_proof(check, evidence)`
records a concrete passed fixture after its actual assertions; it requires test
references, artifact byte digests, ownership/readback/final-guard assertions or
explicit safe-refusal assertions. Automation bundles additionally require every
declared effect. Safe refusal records `readability: "deferred"`, never operability.
Both `complete` and `assert_complete()` require every binding to be verified
with capability `operable`; a verified refusal remains incomplete.

`convert(..., binding_catalog={"version":1,"bindings":[...]})` applies only exact
records. The optional installed `tools/site-binding-catalog.json` uses the same
schema. Missing entries, source/reader drift and current-core changes stay
unverified; nothing stamps all checks by facility name. No verified browser
catalog is fabricated by conversion. A fixture producer can run its actual
owned-browser case, call `fixture_proof()` for that exact check after assertions,
and persist the returned record. Matcher unit tests alone publish no browser
claims. Run `pytest tools/test_site_binding_proofs.py` for the matcher contract;
run the referenced concrete browser fixtures before recording their evidence.
Core contracts include the called runtime, field policy, structured/prompt
writers and current-request helpers; workflow contracts also include browser
integration and the entry planner. Optional older-core helper absence is
recorded, so adding it changes the fingerprint. UI and documentation files are
outside that dependency footprint.

Workday's `material-bindings` detail variant exposes `material-data --helper OP
--input JSON --context SNAPSHOT`. Material is an explicit complete inventory of
relative text keys; the detached helpers use no host filesystem or source
imports. Profile-description choices and the original driver/skills fallback
branches remain intact.

The optional hashed `entry_resolver` follows the same descriptor rules as the
field resolver and selects `company="entry-bindings"`. `resolve-entries` takes
the current page in input and an explicit chosen profile snapshot in context.
It returns source-backed current group/entry/field bindings or typed holds.
Groups require explicit observed completeness, exact native ownership and full
current control coverage; legacy identity hints never invent selectors. These
data bindings do not establish whole-experience automation or create future
controls. The engine owns one Add/fill/Save action followed by a fresh read.

Settings maps `feed_recipes`, `page_scripts`, `search_arguments`, `search_config`
and `searches` with an exact company-name key move into that company's layer.
Conflicting company/settings definitions refuse. Unowned structured settings
remain blocking; boolean and named general choices stay in cleaned settings.
The updater applies the returned settings as a source-to-clean diff, preserving
paths it has already normalized.

Recognized application bootstrap data exposes a current `apply_control` from the
existing native `controls` inventory. Bamboo's Apply for This Job reader does not
open the application during observation. An explicit requested fill uses the
owned journey's `advance` entrance and site write permission, then reads native
fields. Source selectors and text are matched through the recognized AST; no
native locator, href, button type or label is invented. Only that proved opener's
same-selector generic final fallback may be cleared. Unknown fields, other final
controls and the native safety inventory are preserved. Company readers compose
the same extension. Whole source classes, menu widgets and unsupported opener
types remain pending; the `application_bootstrap` capability is partial.
