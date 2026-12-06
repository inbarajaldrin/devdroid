# Links reader DATA fixture

`workday_page.py.txt` is inert parser input: the existing reduced Workday DATA fixture plus the exact original STATE from the frozen e413 cache. It has its own structural/raw fingerprint. The original DATA fixture and its symbol/literal proof files are not changed. `source-pins.json` separately binds original source, reduced reader fixture and seven literal references; `data-identity.json` retains the pristine base DATA result and original fixture file hashes.

The three-node test copies this file and the old inert apply/apply_workday files into an isolated parsing directory. No original Python module, initializer, Page driver or writer executes. Only gated read-only JS and existing product reader composition are evaluated.

`dom.mjs` models the small DOM API/selector grammar actually used by those readers. Unsupported operations fail, and mutation APIs throw. `observe.mjs` supplies a complete core inventory as explicit input to the actual normalizer/reader extension. The shared structured reader checks that GIVEN inventory against the stand-in tree; the fixture is not actual core/browser discovery, a real Workday capture, an engine or an Add executor.

No Chrome, account, provider, request issuance or network service is used. See `docs/link-reader-parts.md` for the typed holds and deferred execution boundary.

The kind matrix constructs a real stand-in textarea tag with its constant `type: textarea` property, or an input with its actual type/default. This is DOM-property reflection only; it adds no source-reader branch or production fallback. Pinned source FIELD still does not expose input[type=url], so that variant remains held even when given kind and DOM type both say url.
