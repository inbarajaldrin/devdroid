# Site state normalization

`tools/site-state.js` is a read-only JavaScript function expression:

```js
(core, observation) => page
```

`core` is the current native reader result. `observation` contains `platform`
(the adapter slug), `state` (the legacy STATE result, or SmartRecruiters FIELDS
array), and optional `fields` (the legacy FIELDS result). The function reads
the current DOM to bind selector references; it performs no DOM writes,
navigation, keyboard actions, network calls, or permission decisions.

The adapter loader composes these exact shared implementations before embedding
the expression in `reader.source` or passing it to OpenCLI `form --normalizer`:

| Placeholder | Shared implementation |
| --- | --- |
| `__DOM_ROOTS__` | `root_actions.root_source()` |
| `__STRUCTURED_FIELDS__` | `tools/structured-page.js` |
| `__PROMPT_READER__` | `tools/prompt-page.js` |

The returned page retains native fields and their write, comparison, query,
upload digest and shadow locator contracts. Native safety fields, controls,
inventory, flags, errors and unexplained unreadable controls survive. Additional
provider errors and observed challenge/loading flags can make the page less
ready. Provider text never grants permission to submit or certifies navigation,
repeater Add/Save, or prompt actions as non-submitting. Password and code values
in legacy field observations are redacted.

Workday month/year and month/day/year references are resolved against their
observed selector and index. Their bounded labelled group and complete calendar
value are read by the shared structured reader. This produces the core
`date-parts` write contract with exact comparison. Repeated question names use
their observed section where available. Year-only or unbounded date groups stay
unreadable. Core repeaters survive with their original action evidence.

Each consumed native control has a `handled_selectors` entry of the form
`{selector, field}` naming a returned field. Only unknown reasons for those
consumed selectors are removed. Missing selectors, unsupported widgets,
ambiguous fields and missing prompt observations add an unknown with code
`SITE_STATE_UNREADABLE` and a corresponding `unreadable` reason. An invalid
top-level input throws an error with the same code.

## Observed prompts

Legacy Workday FIELDS separates search buffers from selected chips, but it does
not observe branch paths, option kinds or non-submission proof for Enter.
Those observations alone remain unreadable. An adapter that independently
observes the missing relationships can supply `observation.prompt_bindings`:

```js
[{root, search, popup, chips: [{ref, key}], path: [{label, key}],
  options: [{ref, key, kind, non_submitting, evidence}],
  commit, ownership_evidence, no_results}]
```

References accept legacy `{sel, nth, facts}`, exact document CSS, or the core's
explicit shadow-root locator. `kind` is an observed `branch` or `leaf`. `path`,
`chips` and `options` must be explicit arrays, including when empty. The shared
prompt reader checks the DOM ownership and identities. `commit` is the core's
optional exact Enter contract, including its `search_selector`,
`non_submitting` and `evidence`. Missing action evidence does not authorize a
click or keypress. Search and selection use the existing `OpenCLIBrowser`
entrances; the normalizer never executes them.

## Verification

Run the focused checks from the repository root:

```sh
PATH=/tmp/career-day-test-venv/bin:$PATH /tmp/career-day-test-venv/bin/python -m pytest plugins/career/tools/test_site_state.py -q
```

The tests use the shared isolated-home guard and disposable headless Chrome
against a loopback fixture. Chrome keeps its real OS HOME with mock keychain
and basic password storage. They exercise the native reader, workspace reader
composition, actual OpenCLI commands, core fill, prompt and preflight entrances.
They never submit. Workday live verification remains deferred.

`tools/fixtures/site-state/*.json` contains only declarative JavaScript constants
from the anonymous provider import fixtures, parsed as literals without running
their Python modules, with source comments removed. The recorded prompt fixture supplies explicit reviewed
bindings for its local handler; those bindings are not claims about a live
Workday tenant.
