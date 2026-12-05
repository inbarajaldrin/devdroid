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

The engine supplies `context={site, account, proof}` with three nonempty strings.
`proof` is the current opaque sign-in/browser context, not a timestamp invented
by an adapter or page. A carry, new account or new proof requires a new upload.
Copied legacy registry records remain data; they cannot create upload receipts.

The engine supplies a trusted adapter boundary with these methods:

* `context()` returns the actual current engine/sign-in-owned context. It must
  not read authority from CLI arguments, page text or migrated registry data.
* `observe()` returns `{cards: [{id, name, when, selected, ref}]}`. `id` is an
  immutable server asset identity, or null when unavailable. `ref` is the fresh
  observed native control locator. Names, dates, list order and DOM ids alone
  cannot establish byte identity. Duplicate asset identities refuse selection.
* `upload(path)` performs one permitted native upload and returns
  `{native: {name, size, sha256}, card_id}` from the actual browser File bytes
  and uniquely new server asset. An uncertain result is never retried.
* `select(card)` selects only that freshly observed card through sign-in's
  native click/check methods. The engine rechecks context before the mutation
  and verifies a single exact selected asset afterward.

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
