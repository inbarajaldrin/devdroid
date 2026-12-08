# User client mods

The installed base remains the client for web and the phone's WKWebView. Keep
customizations in `mods/web/` under the career workspace, with optional additions
in `mods/phone/`. Updating the plugin never rewrites those files. This interface
does not choose a new base screen layout.

Version 1 JSON tabs, panels, columns, links and field grouping remain supported.
Version 2 adds user JavaScript that computes presentation data. It never runs in
the paired page or receives a bearer token, raw HTTP function, private file path,
file bytes, grant, approval digest or current request ID.

## Install

Save `mods/web/personal.json`:

```json
{
  "api_version": 2,
  "id": "personal",
  "label": "Personal view",
  "module": "personal.js",
  "tabs": [{"id": "focus", "label": "My focus"}]
}
```

Save its sibling `personal.js`:

```js
CareerMod.register({api_version: 2, hooks: {
  grouping({DATA}) {
    const locations = [...new Set(DATA.postings.map(p => p.location || 'Unspecified'))];
    return locations.map((location, i) => ({id: 'region-' + i, label: location,
      posting_ids: DATA.postings.filter(p => (p.location || 'Unspecified') === location).map(p => p.id)}));
  },
  wording() { return {'listings.search': 'Find my opportunities'}; },
  style() { return {color: '#123456', padding: 12, gap: 8}; },
  layout({DATA}) {
    return [{id: 'focus', tab: 'mod/focus', title: 'My shortlist', blocks: [
      {type: 'text', text: 'Choose an application to review.'},
      {type: 'stack', children: DATA.postings.map(p =>
        ({type: 'action', name: 'posting.preview', id: p.id}))}
    ]}];
  }
}});
```

Modules are self-contained UTF-8 scripts, not ES modules or packages; imports
and network calls are unavailable. A manifest/module is limited to 256 KB each.
Relative module paths stay within their manifest directory without symlinks.
The authenticated `/mods?client=web|phone` and `/screens` responses contain the
exact module source, its SHA-256 and its manifest filename. Reading them does
not execute code. Disabled or incompatible manifests are reported rather than
rewritten or silently ignored.
Duplicate IDs or tab addresses disable the later manifest with a visible reason.

## DATA and ACTIONS version 2

Each hook receives the same deeply frozen `{DATA, ACTIONS}` snapshot:

- `DATA.version` is `2`; `client` is `web` or `phone`.
- `DATA.postings` contains `id`, `company`, `title`, `status`, `location`,
  `first_seen`, the base's `fit`, `application_state`, and `materials` (available
  material slot names only, such as `resume_pdf`; never their paths or bytes).
- `DATA.questions` contains `id`, `title`, `topic`, `status`, `kind` and
  `posting_id`.
- `ACTIONS.version` is `2`. Its `names` array describes the base operations
  below. It contains no callable functions or authority tokens.

The base refreshes presentation after changed server data, user modules or
pairing context. Hooks may return promises. They run in one dedicated worker per
mod, with no DOM or localStorage and a worker-specific CSP denying connections,
imports and child workers. A hook cannot alter the base snapshot or call an app
action. The paired page's ordinary CSP and authenticated API stay unchanged.

## Hooks

All four hooks are optional; register at least one. Unknown hooks or output
properties disable that mod as a whole.

| Hook | Result |
| --- | --- |
| `grouping` | Ordered `[{id,label,posting_ids}]`, partitioning **all** current posting IDs exactly once. IDs stay distinct even if group labels match. Listings uses these groups within its existing status sections. The base renders every original row. |
| `wording` | Text map using `listings.search` (the Jobs search box), `listings.empty` (an empty Jobs list), `listings.review` (the New for you switch), or `listings.approved`, `listings.skipped`, `listings.applied`, `listings.other`. Approval, consent and submission wording is base-owned. |
| `style` | A style map for this mod's own panels only. Colors: `color`, `backgroundColor`, `borderColor`. Numbers: `fontSize` 12–28, `gap`/`padding` 0–32, `borderRadius` 0–24 (pixels), `fontWeight` 400/500/600/700. No arbitrary CSS, URLs or selectors. |
| `layout` | Ordered `[{id,tab,title,blocks}]`. `tab` is an existing extension slot (`today`, `inbox`, `questions`, `applied`) or `mod/<declared-tab-id>`. Custom tab URLs are `#/mod/<mod-id>--<tab-id>`. |

IDs use lowercase letters/digits/hyphens, start with a letter, and are at most
64 characters. All strings render as text, never HTML. Layout permits up to 50
panels, 500 blocks in total and eight levels of nesting:

| Block | Fields and behavior |
| --- | --- |
| `text` | `{type:'text',text}` |
| `row` / `stack` | `{type,children:[blocks]}`; arrange only mod-owned contents. |
| `posting` | `{type:'posting',id}`; reuse the existing posting renderer. |
| `materials` | `{type:'materials',id}`; reuse the base materials renderer, authenticated file fetch and preview controls. The module supplies no file link or path. |
| `action` | `{type:'action',name,id?}`; render a base-owned button for the operation below. |

## Actions and personal intent

`posting.open`, `posting.preview`, `posting.approve`, `posting.skip` take a known
posting ID. `question.open` takes a known question ID. `refresh` takes no ID.
Buttons have base-owned action labels. The first two posting actions navigate to
the current ordinary record or preview; approve/skip reuse the existing personal
confirmation dialog and authenticated ruling API. They do not approve submission.
Material preview also uses the existing base helper and token-checked file API.

Only a trusted click on the base-owned action button can invoke its handler.
Loading a module, returning an action block, posting worker messages or calling
a synthetic `.click()` does not act on an application. There is no mod `fetch`,
`submit`, `apply`, raw-command or arbitrary-route action. To fill or submit, open
the base preview/Today flow: its displayed answer/file evidence, current request
and server guards remain mandatory. A mod cannot supply `seen`, approval or
request IDs. The server remains the authority for every operation.

## Ordering, failure and reload

The loader sorts manifest filenames in `web/`, then adds `phone/` for that client.
Module execution follows that order; hooks run grouping, wording, style, layout.
The last active contribution wins for a grouping/text key, including existing
version 1 grouping precedence. Panels preserve module/output order. Legacy tabs
precede version 2 tabs; both preserve their own filename/declaration order.

Syntax/registration errors, unsupported versions, output validation failures,
crashed workers and a 2.5 second response deadline disable only that mod. Its
partial output is discarded; other mods and the unmodified base continue. Today
shows the existing disabled-mod diagnostic panel. The read-only
`window.CareerMods.status()` reports runtime states, hashes and reasons; the base
also emits `career:mods-status` with `{api_version:2,status}` after an update.

Edit a module or manifest and use the ordinary Refresh button. The authenticated
manifest/stamp includes source bytes, so the base terminates the old worker and
loads the changed hash. Removing/disabling a module disposes its worker. A failed
unchanged module stays disabled until a source/manifest change or a full page
reload; a data poll does not retry failing code. Unpairing disposes the runtime.

The fixture checks exercise the actual served client, installed user modules,
worker response CSP, literal wording, computed grouping, bounded styles,
authenticated file preview and a confirmed base ruling action. They use
disposable loopback clients, not real accounts or phone hardware. WKWebView
support follows its shared web runtime; actual hardware is not claimed.
