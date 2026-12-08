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

## Guided setup

Open the **Setup** tab (`#/setup`) in the paired app. Enter an existing CV path,
then answer the current interview fields returned by `GET /onboarding`.
Booleans and choices start unanswered; recommendations are hints rather than
selected values. Objects, role settings and lists use JSON with a readable
preview. For roles, explicitly provide app, model, reasoning effort, count and
confirmation for each role named by the question.

**Save answers and continue** saves only the current interview answer with its
displayed revision. **Preview saved changes** reads
`GET /onboarding/proposal?revision=...` and shows the concrete saved choices,
affected files and pending work. **Apply saved setup** sends that proposal's
revision and digest to `POST /onboarding/configure`. Changed revisions or input
bytes refuse the old proposal; reload or preview again before applying.

The interview can pause for a guided application. **Open Today** returns to the
ordinary current-request flow. Saving a tour answer or applying configuration
does not fill or submit an application. Later review-mode or learning-window
choices under **Review preferences** are explicit actions that immediately
apply the chosen preference and show a configuration receipt. Interview
review-policy answers still follow Save, Preview and Apply.

The paired **Pair** screen also shows all six **Agent roles** from `GET /roles`.
Each JSON editor uses that role's `editable_settings`, including explicit app,
model, reasoning effort, count, enabled state and any merge target. Merged roles
show their own source settings and `source_prompt` separately from the resolved
target. Edit the settings, check confirmation, then **Apply confirmed role**;
this sends `{settings, confirmed: true}` to `POST /roles/<requested_role>`.
Editing clears confirmation. No model-only setting is saved through this screen.

Prompt replacement is optional and starts unchecked. Check it and enter the
complete replacement to include `prompt` in the request; otherwise the source
prompt stays unchanged. The response displays the actual resolved role and
updates the source editor. Configuring roles does not execute models or apply
to jobs.

## Mod interface 1 (compatible)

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

Version 2 also accepts a manifest with a local JavaScript `module`. Its isolated
worker computes grouping, wording, bounded styles and mod-owned layouts from
versioned DATA/ACTIONS snapshots. The base renders those results and owns every
authenticated action, preview and file link. See the [user mod interface](../docs/mods.md)
for the exact contract, examples, failure reporting and reload behavior. This
extension interface does not select a different base screen layout.

## Current user actions

Chat unread state is shared by the server across paired clients. Opening a
visible conversation acknowledges only its rendered replies; polling or fetching
messages leaves them unread. See [the chat read-state contract](../docs/chat-read-state.md).

Today reads `GET /today?ids=...` and sends `POST /today/apply` with
`{ids: [...], seen, by: "web"|"phone"}`. Mode comes from saved settings,
defaulting to `two_tap`. Daily review reads `GET /daily?ids=...`, displays
the exact answers and attachments, then sends `POST /daily/submit` with
`{items: [{id, seen}], batch_digest, by}` from that displayed response. Actions
return `202 {request_id, applications, state}`; the client displays the request
state and refreshes application state through the ordinary API. These are
current user actions; loading screens or mods sends no application action.

In one-tap mode, Today's **Apply to N** and Home's **Apply to these N** fill and
send each named application. Proposed answer plans (`POST /postings/<id>/propose`)
are shown when they exist, as a guide only; they are not needed and are never the
content that is sent.

The single application's `POST /postings/<id>/approve-submit` sends the displayed
`fill_digest` and `seen` token and returns the same request receipt. CLI `submit`
and `daily submit --preview-file <file>` display the exact application before
asking the person to type `yes` in a terminal. `daily approve` uses the same
current-submit entrance. Agent execution uses the opaque current request ID;
a saved ruling or earlier approval does not dispatch a submission.

Today issues a `fill` request in two-tap mode, picks exactly those IDs and
immediately delivers `apply-request`. In one-tap mode (saved `review_mode`
`one_tap`, and the tap sends the `seen` token of the screen it was made on) it
issues an `apply` request instead. What authorizes each submit:

- Two taps: the second tap (`POST /daily/submit` or the single application's
  `approve-submit`) issues a `submit` request holding the exact fill, review and
  material digests the person was shown.
- One tap: the tap's `apply` request names the applications before they are filled.
  For each one, after its fill the engine (`work_requests._perform`) submits only if
  no question is open for it, the reviewer raised no warning or block, no answer is
  still pending the person's decision, the agent ticked no consent box on its own,
  no personal step (password, code, CAPTCHA, sign-in) is open and no comment waits
  in chat. The posting's own notes shown with it at the tap (pay, deadline,
  authorization notes) are covered by the tap; a note added later holds. If a
  proposed plan was shown at the tap, its consent terms and material must also
  still match. It then fixes the request entry,
  once, to that exact filled and reviewed form (`CurrentRequests.bind`); from there it
  is checked like a `submit` request. Anything held stays filled and waits in
  Questions or under Ready to send.

Either way the claim, the guarded final page check and the click compare the live
fill, review and material with the request entry, and the page with the reviewed
rows and terms, so any change after the review refuses the submit. A changed seen
token is refused. A fill request, a saved ruling, an earlier approval or a standing
grant never submits; each batch needs its own tap.

`tap_actions.today`, `tap_actions.submit`, `tap_actions.single` and `daily.submit`
take an optional `dispatcher(event, payload, *, current_request_id)` callable.
The default uses the configured named coordinator through
`orchestration.Orchestrator.event`; missing, incomplete or disabled role choices
refuse before creating a request. An explicit dispatcher supports a user's
alternate route without choosing a provider for them. The HTTP server exposes
this seam as `Handler.action_dispatcher`; `career.main` accepts
`action_dispatcher` for the same purpose.

Delivery is synchronous acceptance of `apply-request` or `submit-request`,
with `{ids, applications: [{id, site, url}], intent}` and the opaque
`current_request_id`. It does not execute workers inside the HTTP request.
Only a confirmed queued receipt reports `queued`; unconfirmed delivery holds
the ledger entries and reports `delivery_failed` without retrying. Submit
requests snapshot the exact fill, review and material after the daily preview's
box decisions validate. The coordinator can pass the ID to worker execution;
the request ledger remains the authority for each named application.

Worker count and per-site limits are shared across all request queues and CLI
processes in the workspace. A changed limit takes effect after current owners
finish. See `docs/application-workers.md` in the plugin for admission and recovery.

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
