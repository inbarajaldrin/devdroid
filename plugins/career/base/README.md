# Client base and mods

The server serves `base/web` directly from the installed plugin. The native
`base/app` shell pairs with that server and displays the same website in a
WKWebView. Setup never copies either base into the user's workspace. Source
updates replace the base; user files stay in their workspace.

`GET /screens?client=web|phone` returns screen `protocol: 1`, the shell hash and
the mod manifest. `GET /mods?client=web|phone` returns the mod manifest alone.
These routes use the existing bearer token on `/web/api` and `/api`. The phone
redeems the existing single-use `/pair` code and retains the existing Keychain
service and UserDefaults host keys. Tokens never go in URLs. External links
open outside the paired WKWebView. The shell supports sharing the web app link
and optional local question notifications while active; scheduled reminders
use the server's configured notification channels.

## Mod interface 1

Put JSON files in `mods/web/` under the user's career folder. The phone loads
these same mods, plus optional additions in `mods/phone/`. IDs must be unique
across the files each client loads. No user JavaScript or CSS executes through
this interface. All displayed strings are text. Example:

```json
{
  "api_version": 1,
  "id": "my-notes",
  "label": "My notes",
  "tabs": [{"id": "notes", "label": "Notes", "text": "My job search notes"}],
  "panels": [{"id": "focus", "label": "Focus", "text": "Check location", "tab": "today"}],
  "columns": [{"id": "location", "label": "Location", "field": "location"}],
  "actions": [{"id": "preview", "label": "Preview", "href": "#/preview/{id}"}],
  "grouping": {"field": "location"}
}
```

All extension lists are optional. Panels select `today`, `inbox`, `questions`
or `applied` (default `today`). Columns add labels to Today rows; actions appear
in application previews. Fields for columns and Listings grouping are `id`,
`company`, `title`, `status`, `location`, `first_seen`. The last enabled mod in
filename order that supplies grouping selects Listings' grouping field.
Actions accept HTTPS links or app fragments and substitute `{id}` with the
encoded posting ID. A tab's address is `#/mod/<mod-id>--<tab-id>`.

Set `enabled: false` to disable a mod. An incompatible version, unknown property,
invalid schema or duplicate ID disables the file and reports its reason in
Today and the mod API. Files are never rewritten or deleted by loading or
updating the base. Each file is limited to 256 KB and each extension list to
50 entries. The loader refuses symlinks outside the mod directory.

## Current user actions

Today sends `POST /today/apply` with `{ids: [...], by: "web"|"phone"}`. Mode
comes from saved settings. Daily review reads `GET /daily?ids=...`, displays
the exact answers and attachments, then sends `POST /daily/submit` with
`{items: [{id, seen}], batch_digest, by}` from that displayed response. Actions
return `202 {request_id, applications, state}`; the client displays the request
state and refreshes application state through the ordinary API. These are
current user actions; loading screens or mods sends no application action.

## Build and joint switch

`screens.shell_hash()` covers only `base/app/{Sources,Resources}` and
`project.yml`. Web, mods and user data cannot change it. `build_app.build(root)`
builds a scratch copy of that source, reuses existing Apple signing settings
and returns `changed: false` without invoking Xcode when the published shell
hash and bundle ID match. Published artifacts and metadata stay in `data/ota`;
the counter is `.private/phone/build-number` and the install receipt is
`.private/phone/deploy-state.json`. Existing `data/ota/build_number` and
`data/ota/deploy_state.json` are read only as handover inputs.

`screens.readiness(root, require_phone=True)` is a pure local check returning
`ready`, `web_ready`, `phone_ready`, `shell_changed`, `shell_installed`,
`shell_hash`, `requires_shell_install`, `protocol`. Joint migration requires
the matching published shell hash and build in a successful installation
receipt. A published IPA alone cannot pass. Web-first onboarding explicitly
uses `require_phone=False`. The migration operation owns the actual joint
switch; the readiness probe neither starts services nor contacts devices.

From the repository root, `python3 plugins/career/tools/testing/check_shell.py`
builds the actual shipped source with the installed iOS SDK and warnings as
errors, in temporary storage with signing disabled. `--sdk iphonesimulator`
checks the simulator SDK instead. Neither command boots a simulator, contacts
a phone, signs or installs an app.
