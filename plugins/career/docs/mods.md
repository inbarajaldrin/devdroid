# User client mods

The installed base remains the client for web and the phone's WKWebView. Keep
customizations in `mods/web/` under the career workspace, with optional additions
in `mods/phone/`. Updating the plugin never rewrites those files.

The line between base and mods: DATA and ACTIONS belong to the base, RENDERING
(layout, grouping, style, wording) is moddable. A mod can reword screens, recolour
the base look, add panels, regroup rows and offer another view of a list screen. It
cannot invent an action, and it cannot change the wording of Apply, Skip, Send,
approval, submission or consent: those buttons keep the base's labels and guards.

Version 1 JSON tabs, panels, columns, links and field grouping remain supported.
Version 2 adds user JavaScript that computes presentation data. It never runs in
the paired page or receives a bearer token, raw HTTP function, private file path,
file bytes, grant, approval digest or current request ID. Version 3 adds to
version 2: wording for every current screen, a `theme` hook for the base colours,
panel placement (before, after, on one posting's page, in Settings, or as a view),
the `job` and `deck` blocks and the `posting.apply` action. Each mod is checked
against the version its manifest declares, so a version 2 mod keeps running
unchanged and a version 2 mod that uses version 3 vocabulary is switched off with
a reason.

## Swipe mode (example)

Swipe mode for Jobs ships as a mod in `skills/jobs/examples/mods/web/` and is not
active until it is installed. To install it, copy `swipe.json` and `swipe.js` into
`<career home>/mods/web/`; to remove it, delete them. Jobs then shows a List /
Swipe switch (the choice is remembered on that device) and the Swipe view shows
one new job at a time: the posting page's own card (Role, Location, Start, Pay;
Open link before Full description; The job; Required) with Skip and Apply.
Swiping left or right, or the arrows, moves between cards; it never decides
anything. Skip asks for its reason as on the posting page. Apply opens the same
Apply panel as the posting page, and nothing starts until the user taps it there.
A job that waits on the user's answer shows its status line instead of Skip and
Apply, exactly as its posting page does.

## Install

Save `mods/web/personal.json`:

```json
{
  "api_version": 3,
  "id": "personal",
  "label": "Personal view",
  "module": "personal.js",
  "tabs": [{"id": "focus", "label": "My focus"}]
}
```

Save its sibling `personal.js`:

```js
CareerMod.register({api_version: 3, hooks: {
  grouping({DATA}) {
    const locations = [...new Set(DATA.postings.map(p => p.location || 'Unspecified'))];
    return locations.map((location, i) => ({id: 'region-' + i, label: location,
      posting_ids: DATA.postings.filter(p => (p.location || 'Unspecified') === location).map(p => p.id)}));
  },
  wording() { return {'listings.search': 'Find my opportunities', 'tabs.jobs': 'Roles'}; },
  style() { return {color: '#123456', padding: 12, gap: 8}; },
  theme() { return {accent: '#7a3fd1', 'stage-sent': '#0b5d5a', 'stage-sent-fill': '#d9f3f1'}; },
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

- `DATA.version` is the mod's own `api_version` (`2` or `3`); `client` is `web` or `phone`.
- `DATA.postings` contains `id`, `company`, `title`, `status`, `location`,
  `first_seen`, the base's `fit`, `application_state`, and `materials` (available
  material slot names only, such as `resume_pdf`; never their paths or bytes).
- `DATA.questions` contains `id`, `title`, `topic`, `status`, `kind` and
  `posting_id`.
- `ACTIONS.version` matches too. Its `names` array describes the base operations
  below (version 3 adds `posting.apply`). It contains no callable functions or
  authority tokens.

The base refreshes presentation after changed server data, user modules or
pairing context. Hooks may return promises. They run in one dedicated worker per
mod, with no DOM or localStorage and a worker-specific CSP denying connections,
imports and child workers. A hook cannot alter the base snapshot or call an app
action. The paired page's ordinary CSP and authenticated API stay unchanged.

## Hooks

All hooks are optional; register at least one, with the same `api_version` as the
manifest. Unknown hooks or output properties disable that mod as a whole.

| Hook | Result |
| --- | --- |
| `grouping` | Ordered `[{id,label,posting_ids}]`, partitioning **all** current posting IDs exactly once. IDs stay distinct even if group labels match. Listings uses these groups within its existing status sections. The base renders every original row. |
| `wording` | Text map using `listings.search` (the Jobs search box), `listings.empty` (an empty Jobs list), `listings.review` (the New for you switch), or `listings.approved`, `listings.skipped`, `listings.applied`, `listings.other`. Approval, consent and submission wording is base-owned. |
| `theme` (3) | The base colours, for every screen: `accent` (links, Apply, the current tab), `on-accent`, `background`, `surface` (cards), `text`, `muted-text`, `separator`, and the status line pills `stage-new`, `stage-filling`, `stage-waiting`, `stage-sent`, `stage-reply` (text) with `stage-<name>-fill` (background). Values are colors only. An optional `dark` object holds the same keys for dark mode. The last mod to set a colour wins. |
| `style` | A style map for this mod's own panels only. Colors: `color`, `backgroundColor`, `borderColor`. Numbers: `fontSize` 12–28, `gap`/`padding` 0–32, `borderRadius` 0–24 (pixels), `fontWeight` 400/500/600/700. No arbitrary CSS, URLs or selectors. |
| `layout` | Ordered `[{id,tab,title,blocks}]`. `tab` is an existing extension slot (`today`, `inbox`, `questions`, `applied`) or `mod/<declared-tab-id>`. Custom tab URLs are `#/mod/<mod-id>--<tab-id>`. Version 3 adds the slots below and an optional `placement`. |

Version 3 wording keys (the `listings.*` keys above still word Jobs' search box,
empty list and New for you switch):

| Screen | Keys |
| --- | --- |
| Tab bar | `tabs.home`, `tabs.jobs`, `tabs.questions`, `tabs.applied`, `tabs.settings` |
| Home | `home.title`, `home.paste` (paste bar hint), `home.latest`, `home.needs`, `home.today`, `home.stats` |
| Jobs | `jobs.title`, `jobs.all`, `views.list` (the List side of a view switch) |
| Posting page | `posting.role`, `posting.location`, `posting.start`, `posting.pay`, `posting.open-link`, `posting.full-description`, `posting.the-job`, `posting.required` |
| Questions | `questions.title`, `questions.ready`, `questions.waiting`, `questions.empty` |
| Applied | `applied.title`, `applied.waiting`, `applied.active`, `applied.closed`, `applied.empty` |
| Settings | `settings.title` |

Version 3 layout slots and placement:

| Field | Meaning |
| --- | --- |
| `tab: 'home'` / `'jobs'` | The same screens as `today` / `inbox`, by their current names. |
| `tab: 'posting'` with `posting_id` | A panel on that one posting's page, below Required. `posting_id` must be a current posting. |
| `tab: 'settings'` | A panel on the Settings screen. |
| `placement: 'after'` | The default: after the screen's own content. |
| `placement: 'before'` | Under the screen's title, before its content. |
| `placement: 'view'` | Another view of a list screen (Home, Jobs, Questions, Applied). The screen shows a switch between List and each view; the panel `title` names the view. The choice is remembered on the device and the List stays one tap away. |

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
| `job` (3) | `{type:'job',id}`; the posting page's own card for that posting: company, title, status line, facts, Open link, Full description, The job, Required. |
| `deck` (3) | `{type:'deck',posting_ids,empty?}`; one of the listed postings at a time, as a `job` card with the base's Skip and Apply. Swipes and arrows move between cards; `empty` is the text shown when the list is empty. |

## Actions and personal intent

`posting.open`, `posting.preview`, `posting.approve`, `posting.skip` and (version 3)
`posting.apply` take a known posting ID. `posting.apply` opens the posting page's
own Apply panel for that job (the current-request preview); it shows only while the
posting can be applied to, and otherwise opens the posting. `question.open` takes a known question ID. `refresh` takes no ID.
Buttons have base-owned action labels. The first two posting actions navigate to
the current ordinary record or preview; approve/skip reuse the existing personal
confirmation dialog and authenticated ruling API. They do not approve submission.
Material preview also uses the existing base helper and token-checked file API.

Only a trusted click on the base-owned action button can invoke its handler.
Loading a module, returning an action block, posting worker messages or calling
a synthetic `.click()` does not act on an application. There is no mod `fetch`,
`submit`, `apply`, raw-command or arbitrary-route action. To fill or submit, open
the base Apply panel or preview: its displayed answer/file evidence, current request
and server guards remain mandatory. A mod cannot supply `seen`, approval or
request IDs. The server remains the authority for every operation.

## Ordering, failure and reload

The loader sorts manifest filenames in `web/`, then adds `phone/` for that client.
Module execution follows that order; hooks run grouping, wording, style, theme, layout.
The last active contribution wins for a grouping/text key, including existing
version 1 grouping precedence. Panels preserve module/output order. Legacy tabs
precede version 2 tabs; both preserve their own filename/declaration order.

Syntax/registration errors, unsupported versions (a manifest asking for a version
this base does not know, or a module registering a different version from its
manifest), output validation failures,
crashed workers and a 2.5 second response deadline disable only that mod. Its
partial output is discarded; other mods and the unmodified base continue. Home
shows the existing disabled-mod diagnostic panel. The read-only
`window.CareerMods.status()` reports runtime states, hashes and reasons; the base
also emits `career:mods-status` with `{api_version:3,status}` after an update.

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
