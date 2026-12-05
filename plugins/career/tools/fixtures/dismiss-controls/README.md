# Dismiss fixtures

Synthetic loopback pages only. Four native button/input variants exercise the
generic helper without a provider name, cookie-label heuristic or default policy.
The fixture reader embeds the exact `observer_source()` export; production
adapters can receive that same synchronous function as `helpers.dismiss_observer`.
Only the source adapter adds policy, non-submission evidence and a source hash.

`dismiss(browser, action)` accepts a captured item from `page.dismiss_controls`:
version 1, source/policy `id`, exact `url`, native `surface` observation,
native button `control` with `non_submitting: true` and nonempty `evidence`, and
`completion: {visible: false, timeout_seconds: N}`. Surface fields are selector,
tag, role, text and visible. Control fields include selector, name, visible_name,
accessible_name, tag, native type and enabled. CSS strings only; anchors, rooted
locators and native browser JS dialogs are deliberately unsupported.

If the page is blocked, `blocking_surfaces` must contain exactly one CSS selector
resolving uniquely to the captured surface node. Equivalent CSS spellings are
compared by native identity, not string equality. The observer accepts optional
`blocking_selectors` and returns `blocking_matches` for this check.
A separate native DOM observation still rejects unrelated blocking
dialogs and visible authentication fields. Normal native safety/unreadable
observations remain authoritative. Readability is never waived for a banner.

The parent journals before invoking the helper. One stock click is issued at
most, after fresh source/native checks and the site grant. Polling is read-only;
the reader may omit a removed surface instead of inventing retained text. The
helper keeps its captured action locally, without changing browser state. Lost
click replies can complete only through native hidden-surface observation;
unresolved effects hold and never cause a second click or application approval.

For a pending or uncertain journal intent, call the same public helper with
`allow_click=False`. This strict boolean option performs only the owned/native
read checks: a hidden settled surface returns `already-hidden`; a visible or
unsettled surface raises `DISMISS_OUTCOME_UNCERTAIN` without a write-grant call
or click. It does not require the old action to be re-emitted by a fresh reader.

Every exception raised by the public helper carries `dismiss_click_attempted`.
It is false until immediately before the native click command is invoked, and
true thereafter. A denied initial site grant is therefore distinguishable from
an attempted click with an uncertain effect. Read-only reconciliation failures
report false for that invocation; callers must preserve any earlier uncertainty.
