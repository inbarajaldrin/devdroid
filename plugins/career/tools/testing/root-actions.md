# Native actions across open shadow roots

`dom-roots.js` is a pure function expression. Evaluate `const dom=(SOURCE)(document)`
inside the existing OpenCLI eval expression; it installs no page globals. The
reader and guarded submit can share the same source with `root_actions.root_source()`.

- `dom.all(css, scope=document)` enumerates matching descendants through open
  shadow roots, including a scope element's own open shadow root.
- `dom.locator(element)` returns `{roots: [hostSelector, ...], selector: leafSelector}`.
  Each selector is local to its root. Light DOM elements have `roots: []`.
- `dom.resolve(locatorOrCss, scope=document)` requires exactly one match at every
  segment. A string is ordinary CSS in the selected root. A root segment must
  select a host with an accessible open shadow root.
- `dom.parent`, `dom.closest`, and `dom.contains` follow composed host ancestry;
  `dom.root` returns the native `getRootNode()`.

For example, a host and input sharing an ID are represented as
`{roots: ['demo-field#same'], selector: 'input#same'}`. Further nested hosts add
segments to `roots`. The locator generator uses a unique tag/ID selector where
available and a structural path otherwise. Reordering a page can invalidate a
structural locator: callers obtain fields from a fresh core read and compare the
full contract after each action.

`write_root_field(browser, field, value, kind=None)` calls only
`browser._command('eval', expression)`. `RootActionsMixin._root_write` exposes the
same function as a method. Callers first validate `_field` and `personal_control`,
then use this function, then re-read through the core reader. The helper repeats
personal-control checks using both the supplied field and actual native DOM
labels, visible labels, autocomplete, fieldset context and composed host ancestry.
It accepts native text inputs, textarea, single select, radio/checkbox groups,
ordinary checkbox and file inputs. It never clicks buttons or submits.

The field supplies `type` and `locator` (or `selector`). Native select supplies
`options`; radio and grouped checkboxes supply `options` and `option_selectors`,
an ordered mapping of exact labels to locators. Whole native choice groups must
be recorded before a member is changed. `multiselect` accepts exact labels
separated by semicolons or a list; a checkbox accepts `Yes` or `No`.

Success returns `{verified: true, locator, type, value}`. Files additionally return
`name`, `size` and `sha256`. The selected local path is read once. A real native
File and DataTransfer carry those exact bytes; browser-side SHA-256 is checked
before and after attaching, and file identity is checked across events and
hashing. No File object is replaced after successful attachment. Receipts never
contain bytes or base64. Failure raises `runtime.Refused` with a typed code and
never retries. Event handlers can mutate the page before a readback refusal;
refusal does not claim a rollback.

Closed roots cannot be enumerated or identified generically from outside. An
explicit locator segment selecting an inaccessible root refuses; the reader must
continue to report unexplained custom controls as unreadable. Iframe traversal,
including same-origin frames, is unconfirmed and unsupported: enumeration never
enters frames and a frame used as a root segment refuses. Custom nonnative
comboboxes and contenteditable widgets need an independently observed contract.

## Recorded anatomy and fixture provenance

The synthetic fixture in `test_root_actions.py` derives its *structure* from the
read-only Career harness `tools/smartrecruiters_page.py` header and field/action
source, and saved Bosch SmartRecruiters `form_fill.json`/`review.txt` artifacts.
The harness records the 2026-11-17 form observation: custom text, phone, textarea,
autocomplete and dropzone hosts hold native controls in open shadow roots; host
and input may share an ID. Stock state could read them while action selectors
could not reach them. Native setters plus composed input/change events were the
recorded action mechanism. Saved form rows include text, textarea, file, radio,
select, typeahead and checkbox types. No applicant answers, assets, URLs, account
state or source files are copied into the fixture. The fixture adds nested roots,
duplicate hosts, a closed root and safety controls with entirely synthetic facts.
The generic helper contains no employer selectors or constants.

## Verification

Run `python -m pytest -q plugins/career/tools/test_root_actions.py` from the repo.
The suite reuses the disposable TLS-loopback fixture from `test_form_reader` and
the pinned stock OpenCLI parser/CDP backend. Chrome runs headless with a temporary
profile, mock keychain, basic password store, real OS HOME and external network
blocked. Test command injection is confined to that owned loopback target.

This verifies local native DOM behavior, native File bytes, composed events,
readback and refusal boundaries. It does not verify employer acceptance of
synthetic events, server upload completion or SmartRecruiters final review.
Those live checks remain deferred to switch-over day.
