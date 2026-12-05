# Saved site files

`tools/stored_files.py` owns data in `<career>/.private/stored-files.json`.
`StoredFiles(root).ensure(path, context, adapter)` uploads once to an account
when no current owned receipt exists. `choose(path, context, adapter,
allow_upload=False, receipt_id=None)` selects an exact verified asset and returns
its upload receipt plus fresh selection evidence. `verify_selection(receipt,
path, context, adapter)` rechecks ownership, local bytes, context and current
selected card without mutating the page. The caller must run its own current
request and exact application guard before submitting; this module has no submit
or approval entrance.

`owned_upload(receipt, path, context)` validates the private registry record and
current local bytes without browser IO. `owned_selection` additionally validates
the stored selection scope returned by `choose`. These read-only checks do not
attest to current DOM selection; use `verify_selection` or the engine's same-DOM
saved-file guard for that. Remote observations are followed by another local
byte check before returning live selection proof.

The engine supplies `context={site, account, proof}` with three nonempty strings.
`proof` is the current opaque sign-in/browser context, not a timestamp invented
by an adapter or page. A carry, new account or new proof requires a new upload.
Copied legacy registry records remain data; they cannot create upload receipts.

The engine supplies a trusted adapter boundary with these methods:

* `context()` returns the actual current engine/sign-in-owned context. It must
  not read authority from CLI arguments, page text or migrated registry data.
* `observe()` returns `{scope, cards: [{id, name, when, selected, ref}]}`. Scope is
  `account`, `application` or `dialog`; `ensure` requires `account`. A truncated
  observation refuses until the engine explicitly expands the list. `id` is an
  immutable server asset identity, or null when unavailable. `ref` is the fresh
  observed native control locator. Names, dates, list order and DOM ids alone
  cannot establish byte identity. Duplicate asset identities refuse selection.
* `upload(path)` performs one permitted native upload and returns
  `{native: {name, size, sha256}, card_id}` from the actual browser File bytes
  and uniquely new server asset. An uncertain result is never retried.
* `select(card)` selects only that freshly observed card through sign-in's
  native click/check methods. The engine rechecks context before the mutation
  and verifies a single exact selected asset and unchanged scope afterward.

`choose` returns `selection={card, context, scope, observed_at}` alongside the
owned upload receipt. Preserve this selection evidence in the application record.
`verify_selection` requires it and freshly compares the observation's scope as
well as the selected asset. Missing selection evidence refuses; a changed scope
returns `STORED_FILE_CONTEXT_CHANGED` and requires a new `choose` on the current
surface. Its return value is the owned upload receipt; keep the original
selection evidence for later checks.

An account upload receipt can be chosen in a dialog or application without
another upload. Scope binds each selection, not the reusable upload receipt.
The scope strings classify surfaces; they do not identify a particular job or
dialog instance. The parent's current application guard must own that actual
surface identity and preserve the chosen evidence; an adapter CLI argument is
not authority to rebind it.

Receipts are owner-only and bind the absolute material path, name, byte count,
SHA-256, site/account/proof, asset identity and observed date text. The registry
refuses corruption instead of overwriting it. No saved file is deleted. Inputs
are bounded to 32 MiB, 1,000 observed cards and 10,000 receipts. If multiple owned
assets match, pass their exact receipt id; list order never decides.

`load_registry(path)`, `save_registry(channel, entry, path)` and `_sha(path)`
preserve legacy JSON/channel/hash semantics with an explicit path. The default
legacy harness data directory is not used. Writes use the existing atomic core
persistence boundary. These helpers do not verify bytes on a site.

Run the initial fixture behavior from the repository root:

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_stored_files.py
```

The fixture uses synthetic local PDF bytes and an injected external browser
boundary. It proves upload, repeat ensure without upload, exact selection and
fresh guard readback; wrong selected assets, wrong native bytes, missing asset
identity and changed context produce typed `STORED_FILE_*` refusals.

`tools/site_stored_files.py` exports `render_stored_files(source, site)`. It
parses recognized LinkedIn source through `source.module` and returns adapter
relative `files`, `commands`, `source_modules`, `proof`, `replacements` and
`pending`. The commands are browser commands with `transport: sign-in`:

| Role | Command | Access |
| --- | --- | --- |
| form | `stored-file-state --scope dialog\|account` | read |
| formfill | `stored-file-action --action select --scope dialog --card JSON` | write |
| formfill | `stored-file-action --action upload --scope account --path PATH` | write |

The engine navigates to account application settings through sign-in separately.
State reads never navigate, expand lists or open choosers. Selection uses
`page.click` for a label or `page.setChecked` for a radio; upload uses
`page.uploadFiles` on the single observed settings input. The engine's protected
sign-in wrapper must enforce fill/upload grants and its actual current context.
These CLI commands accept no authentication proof or submission request.

After one upload, the action returns the retained browser File's exact
`{name,size,sha256}` and the uniquely new immutable card asset id. The core then
reobserves through the same trusted boundary before storing its own receipt.
No command output supplied independently by a page or caller can mint a receipt.

Only `load_registry`, `save_registry`, `_sha` and `select_card` have exact
per-symbol replacement proofs. Whole `ensure_account_resume` and `choose_resume`
effects remain pending; the engine integration below covers the declared native
account/dialog subset rather than retiring those whole routines. The
commands run; the emitted result is not an archived copy of the harness.

`site_adapter_import.convert` stages these commands in the `stored-files`
company layer of the LinkedIn adapter. Use
`SiteAdapters.describe('linkedin', company='stored-files')` for its notes,
partial capability and exact `www.linkedin.com` registration needs. Invoking
the commands uses sign-in's jobs route, or the engine's owned execute hook.
The public data-port entrance rejects these browser commands. The receipt
keeps both whole routines pending even though the four primitives have
matching source and fixture proofs.

The legacy snapshots contain no proved immutable saved-file identity. The local
fixture demonstrates a server asset exposed on `data-file-id`. Live LinkedIn
must establish that capability before reuse can work; snapshots with only a
filename, date, radio value or DOM id produce a typed hold/reupload. Missing
retained native input, duplicate/new-card ambiguity, collapsed hidden lists,
Indeed preview cards, employer-question attachments and dynamic chooser hooks
are unsupported. LinkedIn dialog uploads are refused because discarding that
dialog can discard the asset. None of those cases is claimed retired.

Run the whole fixture proof:

```sh
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
  /tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_stored_files.py \
  plugins/career/tools/test_site_stored_files.py
```

The Chrome tests use the real pinned OpenCLI 2.0.3 registry and execution
entrance, stock native methods and a loopback-only synthetic page. Chrome runs
headless with its real OS HOME, a disposable profile, `--use-mock-keychain` and
`--password-store=basic`. Node configuration stays in a temporary home. No real
Career tools, profiles, logins, account carry, service, messages or submission
requests are used. This proves local behavior; it does not prove live LinkedIn,
real sign-in grants or live submission behavior. The engine integration tests
exercise the additional local request and final-guard path described below.

## Application reservations

The installed adapter's validated observer describes saved cards. An explicitly enabled `stored_file_binding` gives their semantic document role and display name. The owned reader projects a complete native radio group into one file field, preserving the raw authentication and safety inventory. Missing ownership, truncated lists and changed reader contracts hold. The observation alone carries no verified file hash or upload receipt.

Account upload receipts belong to `StoredFiles`, scoped to the exact site, account and browser context. `StoredFileAssets` journals a separate account tab before creation and any possible upload. Lost upload acknowledgements remain uncertain; historical matching files cannot resolve them. Inspection performs no upload, selection or close.

The browser offers a reservation lifecycle for preparing account files before an application's initial load:

```python
browser.reserve_application(target_url, account, registered_site, handle)
# The engine completes account preparation through a separate owned surface.
browser.load_application()
```

Reservation creates one native `about:blank` tab while proving the intended HTTPS target and context separately. `bind_reserved_application(handle)` only reattaches its exact blank tab. Normal form reads, writes and `open` reject pending reservations. The explicit loader navigates that same tab once, then runs the ordinary form reader. Creation and navigation intents retain separate uncertainty states. This API cannot recover a lost navigation acknowledgement by loading again; retain the known tab and journal for inspection.

## Engine file binding

For an enabled adapter and a selected document role, fresh fill reserves the
application tab, prepares its account asset, closes only the confirmed account
surface and then loads the application. A pending upload acknowledgement holds
the reservation blank. Dialog selection never falls back to a late account
upload or to a filename match.

Ready-copy preparation may reuse its declared logical source path after both
the original and per-application staged file have matching names, sizes and
SHA-256 hashes. The native upload receipt retains that original path. The filled
row separately records the exact staged file, receipt, observer hash and native
selection binding. Generated document inputs are never treated as PDF aliases.

The reader supplies an upload hash only after read-only registry/local-file
validation and the same-DOM saved-file predicate accept the current selected
native asset. The original raw safety inventory is retained. Before final
submission, the engine freshly verifies the selection and both local files;
the final DOM transaction checks the exact selected asset and native form again.
A private captured lease fixes the final native route across runtime IO.

Displayed application content names the document role, filename, bytes and
prepared path. Internal native proof is retained in the full fill/review, and
the request ledger freezes those full live digests when claiming the final
action. Thus a requested proposal can acquire live upload evidence, while a
claimed final action cannot swap that evidence afterward.

A filename-only final review with no verifiable selected native attachment
remains unsupported. Missing cards, changed identities and native form/lease
drift hold. A filename, source observer or legacy registry cannot establish
uploaded bytes or submission authority. Live immutable asset identity and the
whole legacy account/chooser effects remain unproved.

The fixture integration uses the installed source metadata and captured field
reader, actual pinned native methods, a local account/app server and an explicit
fixture confirmation signal. It covers preparation before the first application
load, reuse across two prepared applications, one current-request final DOM
click and selected-asset/source-byte changes before or during the final guard:

```sh
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
  /tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_saved_file_workflow.py
```
